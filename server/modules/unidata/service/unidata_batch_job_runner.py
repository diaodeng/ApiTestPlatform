"""大数据导数作业执行协程：逐实例 分批取数 -> 写 CSV -> 按渠道投递（local 打包 / sftp 上传）。

与批量导出 runner 的差异：
- 不做 COUNT 预统计（每实例都是独立 Spark 作业，COUNT 会额外 1/3 作业量；
  分页读到不足一批即自然结束，行数上限作为截断失败护栏）；
- 单实例失败只落实例 FAILED 并清理半成品，不中断作业；作业级「重试」只重跑未成功项；
- 产物按渠道投递：local 渠道作业末打包 ZIP（页面下载，保留 24h）；sftp 渠道
  逐文件上传成功后删除本地临时 CSV（Provider 先 .part 后 rename，重试同名幂等覆盖）。

并发与取消：模块级 Semaphore(1) 全局串行（与批量导出同口径，避免并发挤压网关/执行节点）；
取消经内存登记（cancel 端点置位），执行协程在实例边界检查。
进度推进用独立短会话（AsyncSessionLocal），执行协程不长期持有会话。
"""
import asyncio
import csv
import json
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi.concurrency import run_in_threadpool

from config.database import loop_bound_session_factory
from modules.storage.service.data_storage_service import DataStorageService
from modules.storage.util.sftp_provider import SftpConfig, SftpProvider, validate_object_key
from modules.unidata.dao.unidata_batch_job_dao import PENDING_ITEM_STATUSES, UnidataBatchJobDao
from modules.unidata.service.unidata_batch_export_runner import EXPORT_BASE_DIR
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_query_executor import AgentQueryExecutor, GatewayQueryExecutor
from modules.unidata.util.unidata_dialect_util import uses_agent_proxy
from modules.unidata.util.unidata_export_util import (
    build_first_batch_sql,
    build_paged_batch_sql,
    normalize_export_cell,
)
from modules.unidata.util.unidata_variable_util import render_template
from utils.log_util import logger

# 分批协议与批量导出一致（Unidata maxRows 上限）
BATCH_SIZE = 10000
# 单实例行数上限（超限判失败，防误配 SQL 全表拖垮网关）
MAX_ITEM_ROWS = 1_000_000
BATCH_TIMEOUT_SECONDS = 600
_ERROR_MAX_LENGTH = 1000

# 全局串行执行；排队中的作业在信号量上等待
_RUN_SEMAPHORE = asyncio.Semaphore(1)
# 后台任务引用集：防止 asyncio.create_task 的任务被垃圾回收
_BACKGROUND_TASKS: set = set()
# 取消登记：cancel 接口置位，执行协程在实例边界检查
_CANCELLED_JOB_IDS: set[int] = set()


def schedule_job(job_id: int) -> None:
    """调度作业执行协程（在事件循环内调用；排队由信号量控制）。"""
    background_task = asyncio.create_task(_guarded_run(job_id))
    _BACKGROUND_TASKS.add(background_task)
    background_task.add_done_callback(_BACKGROUND_TASKS.discard)


def request_cancel(job_id: int) -> None:
    """登记取消请求：执行协程在下一个实例边界退出。"""
    _CANCELLED_JOB_IDS.add(job_id)


def job_dir_of(job_id: int) -> Path:
    """作业产物工作目录（实例 CSV 都在这里，local 渠道 ZIP 与其同级）。"""
    return EXPORT_BASE_DIR / f"job_{job_id}"


def cleanup_job_dir(job_id: int, zip_path: str = "") -> None:
    """删除作业工作目录与 ZIP（重试/取消/过期清理入口复用；幂等）。"""
    shutil.rmtree(job_dir_of(job_id), ignore_errors=True)
    if zip_path:
        try:
            Path(zip_path).unlink(missing_ok=True)
        except OSError:
            pass


async def _guarded_run(job_id: int) -> None:
    async with _RUN_SEMAPHORE:
        await run_job(job_id)


async def _update_job(job_id: int, values: dict) -> None:
    """用独立短会话推进作业状态（执行协程不长期持有会话）。"""
    async with loop_bound_session_factory()() as db:
        await UnidataBatchJobDao.update_job(db, job_id, values)
        await db.commit()


async def _update_item(item_id: int, values: dict) -> None:
    """用独立短会话推进实例状态。"""
    async with loop_bound_session_factory()() as db:
        await UnidataBatchJobDao.update_item(db, item_id, values)
        await db.commit()


async def run_job(job_id: int) -> None:
    """执行导数作业：逐实例 取数->写文件->投递。作业级异常落 FAILED，不向调用方抛出。"""
    client = None
    try:
        async with loop_bound_session_factory()() as db:
            job = await UnidataBatchJobDao.get_job(db, job_id)
            if job is None or job.status != "PENDING":
                logger.warning(f"导数作业跳过执行: id={job_id} status={job.status if job else '不存在'}")
                return
            items = await UnidataBatchJobDao.list_items(db, job_id, statuses=PENDING_ITEM_STATUSES)
            source = await UnidataDatasourceService.get_enabled_datasource(db, job.source_code)
            engine = job.engine or source.default_engine
            sftp_config: SftpConfig | None = None
            if job.channel == "sftp":
                # 连接信息一次解析（密码只在内存驻留，作业期间配置改动不影响本轮）
                sftp_config = await DataStorageService.resolve_sftp_config_by_id(
                    db, int(job.storage_config_id or 0)
                )
            # 执行节点代理类型：每批经在线 client_new 代执行；其余网关类型服务端直连
            if uses_agent_proxy(source):
                executor = AgentQueryExecutor(source, job.create_by or "", job.agent_code or "")
            else:
                client, source = await UnidataGatewayService.build_client_for_source(db, source)
                executor = GatewayQueryExecutor(client, source.workbench_code)
        if not items:
            # 没有待执行实例（例如取消后已全部成功）：直接按实例现状收尾
            await _finalize(job_id)
            return
        await _update_job(job_id, {"status": "RUNNING"})

        work_dir = job_dir_of(job_id)
        work_dir.mkdir(parents=True, exist_ok=True)
        started_at = time.monotonic()
        for index, item in enumerate(items, start=1):
            if job_id in _CANCELLED_JOB_IDS:
                logger.info(f"导数作业在实例边界响应取消: id={job_id} done={index - 1}/{len(items)}")
                break
            await _run_item(job, item, executor, engine, work_dir, sftp_config)
        await _finalize(job_id)
        logger.info(f"导数作业执行完毕: id={job_id} items={len(items)} elapsed={int(time.monotonic() - started_at)}s")
    except Exception as exc:  # noqa: BLE001
        message = str(exc)[:_ERROR_MAX_LENGTH]
        logger.warning(f"导数作业执行异常: id={job_id} error={message}")
        await _update_job(job_id, {"status": "FAILED", "error_message": message, "finish_time": datetime.now()})
    finally:
        _CANCELLED_JOB_IDS.discard(job_id)
        if client is not None:
            await client.aclose()


async def _run_item(job, item, executor, engine, work_dir: Path, sftp_config: SftpConfig | None) -> None:
    """执行单个实例：分批取数写 CSV -> 按渠道投递；异常只影响本实例（失败隔离）。"""
    csv_path = work_dir / item.file_name
    try:
        await _update_item(item.item_id, {"status": "RUNNING", "error_message": "", "exported_rows": 0})
        rows_written = await _stream_item_to_csv(executor, engine, item, csv_path)
        if sftp_config is not None:
            remote_key = _build_remote_key(job, item)
            await run_in_threadpool(_upload_via_sftp, sftp_config, remote_key, csv_path)
            # 上传成功即删本地文件（sftp 渠道不在服务端留产物，磁盘友好；重试会重新取数）
            csv_path.unlink(missing_ok=True)
            await _update_item(
                item.item_id,
                {"status": "SUCCESS", "exported_rows": rows_written, "local_path": "", "remote_path": remote_key},
            )
            logger.info(
                f"导数实例完成(sftp): job={job.job_id} item={item.item_id} rows={rows_written} key={remote_key}"
            )
        else:
            await _update_item(
                item.item_id,
                {"status": "SUCCESS", "exported_rows": rows_written, "local_path": str(csv_path), "remote_path": ""},
            )
            logger.info(f"导数实例完成(local): job={job.job_id} item={item.item_id} rows={rows_written}")
    except Exception as exc:  # noqa: BLE001
        message = str(exc)[:_ERROR_MAX_LENGTH]
        logger.warning(f"导数实例失败: job={job.job_id} item={item.item_id} seq={item.seq} error={message}")
        _safe_unlink(csv_path)
        await _update_item(item.item_id, {"status": "FAILED", "error_message": message, "exported_rows": 0})


async def _stream_item_to_csv(executor, engine, item, csv_path: Path) -> int:
    """分批取数流式写单个 CSV（独立表头 + BOM，Excel 直接打开）。

    :return: 写入行数（不含表头）
    :raises ValueError: 行数超过单实例上限（半成品由调用方删除）
    """
    # 首批 LIMIT 1 只为拿列清单（探针行只有 1 条，真实数据统一走 _pages 分页，保证跨批确定性）
    schema_result = await executor.execute(build_first_batch_sql(item.sql_text, 1), 1, BATCH_TIMEOUT_SECONDS, engine)
    columns = [entry.get("name") for entry in (schema_result.get("columns") or []) if entry.get("name")]
    if not columns:
        # 空结果也可能不带列元数据：产出仅 BOM 空文件（空月份同样是一份结果）
        csv_path.write_bytes(b"\xef\xbb\xbf")
        return 0
    written = 0
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, lineterminator="\r\n")
        writer.writerow(columns)
        async for rows in _pages(executor, engine, item.sql_text, columns):
            for row in rows:
                writer.writerow([normalize_export_cell(row.get(name)) for name in columns])
                written += 1
                if written > MAX_ITEM_ROWS:
                    raise ValueError(
                        f"结果行数超过单实例上限 {MAX_ITEM_ROWS:,}，请在 SQL 中收窄范围（如加分区条件）"
                    )
            await _update_item(item.item_id, {"exported_rows": written})
    return written


async def _pages(executor, engine, sql: str, columns: list[str]):
    """按 BATCH_SIZE 逐页取数的异步生成器，读到不足一页为止。"""
    offset = 0
    while True:
        result = await executor.execute(
            build_paged_batch_sql(sql, columns, offset, BATCH_SIZE), BATCH_SIZE, BATCH_TIMEOUT_SECONDS, engine
        )
        rows = result.get("rows") or []
        yield rows
        if len(rows) < BATCH_SIZE:
            return
        offset += BATCH_SIZE


def _build_remote_key(job, item) -> str:
    """实例的 SFTP 对象 key：作业级子目录（渲染 ${var}）+ 文件名；经 Provider 校验防穿越。"""
    mapping = {
        **json.loads(item.variables_json or "{}"),
        "template": item.template_name,
        "seq": str(item.seq),
    }
    rendered_dir = render_template(job.remote_dir or "", mapping).strip().strip("/")
    key = f"{rendered_dir}/{item.file_name}" if rendered_dir else item.file_name
    return validate_object_key(key)


def _upload_via_sftp(config: SftpConfig, remote_key: str, csv_path: Path) -> None:
    """线程池内执行：读文件上传 SFTP（paramiko 同步网络 IO）。"""
    content = csv_path.read_bytes()
    with SftpProvider(config) as provider:
        provider.upload(remote_key, content)


async def _finalize(job_id: int) -> None:
    """作业收尾：按实例现状统计 -> local 渠道打包 ZIP -> 落终态。"""
    async with loop_bound_session_factory()() as db:
        job = await UnidataBatchJobDao.get_job(db, job_id)
        counts = await UnidataBatchJobDao.count_items_by_status(db, job_id)
        work_dir = job_dir_of(job_id)
        canceled = job_id in _CANCELLED_JOB_IDS
        success = counts.get("SUCCESS", 0)
        failed = counts.get("FAILED", 0)
        unfinished = counts.get("PENDING", 0) + counts.get("RUNNING", 0)
        if canceled:
            status = "CANCELED"
        elif failed == 0 and unfinished == 0:
            status = "COMPLETED"
        elif success == 0:
            status = "FAILED"
        else:
            status = "PARTIAL"
        values = {
            "status": status,
            "success_items": success,
            "failed_items": failed,
            "finish_time": datetime.now(),
        }
        # local 渠道：把仍在的 CSV 产物打包 ZIP（取消场景也打包已完成部分，便于止损）
        if job.channel == "local":
            csv_files = sorted(work_dir.glob("*.csv"))
            if csv_files:
                zip_path = work_dir.with_suffix(".zip")
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
                    for csv_file in csv_files:
                        archive.write(csv_file, arcname=csv_file.name)
                shutil.rmtree(work_dir, ignore_errors=True)
                values["zip_path"] = str(zip_path)
        else:
            shutil.rmtree(work_dir, ignore_errors=True)
        await UnidataBatchJobDao.update_job(db, job_id, values)
        await db.commit()
    logger.info(f"导数作业收尾: id={job_id} status={status} success={success} failed={failed} unfinished={unfinished}")


def _safe_unlink(path: Path) -> None:
    """删除文件；失败只忽略（清理路径不存在/占用时不阻断主流程）。"""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
