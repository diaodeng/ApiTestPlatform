"""大数据批量导出执行协程：COUNT 统计 -> 分批查询 -> 流式写 CSV 分片 -> 打包 ZIP。

执行形态说明（探针结论）：
- UAT 引擎（老版本 Spark）不支持 OFFSET/Hive 双参 LIMIT，分批用「ROW_NUMBER() OVER
  (ORDER BY ...)」形态：有 `_unidata_id` 列时单列排序（代价小），否则全列排序；
- 每批都是一次独立的 Spark 作业（无会话/游标），基础查询会被重算，大表必须带过滤条件；
- 取数执行器按数据源分流：网关直连复用任务级 httpx 客户端；执行节点代理类型每批经
  在线 client_new 代执行（结果经 WebSocket 压缩分片回传，客户端不落盘）；
- 进度推进用独立的短会话（AsyncSessionLocal）。

并发与取消：模块级 Semaphore(1) 保证全局同时只有一个任务在跑，其余排队；
取消通过内存登记（cancel 端点置位），执行协程在批次边界检查。
"""
import asyncio
import csv
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path

from config.database import AsyncSessionLocal
from modules.unidata.dao.unidata_export_task_dao import UnidataExportTaskDao
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.util.unidata_dialect_util import uses_agent_proxy
from modules.unidata.util.unidata_export_util import (
    build_count_sql,
    build_first_batch_sql,
    build_paged_batch_sql,
    normalize_export_cell,
)
from utils.log_util import logger

# 与服务层常量保持一致（本文件是唯一消费方，避免循环导入）
BATCH_SIZE = 10000
PART_ROWS = 100000
COUNT_TIMEOUT_SECONDS = 300
BATCH_TIMEOUT_SECONDS = 600
_ERROR_MAX_LENGTH = 1000

# 导出产物根目录：{server}/data/unidata_export（与日志/上传等 data 目录惯例一致）
EXPORT_BASE_DIR = Path(__file__).resolve().parents[4] / "data" / "unidata_export"

# 全局串行执行（用户决策：并发 1）；排队中的任务在信号量上等待
_RUN_SEMAPHORE = asyncio.Semaphore(1)
# 后台任务引用集：防止 asyncio.create_task 的任务被垃圾回收
_BACKGROUND_TASKS: set = set()
# 取消登记：cancel 接口置位，执行协程在批次边界检查
_CANCELLED_TASK_IDS: set[int] = set()

# 主服务事件循环引用：供同步线程（如飞书卡片回调线程）经 run_coroutine_threadsafe
# 把任务创建/查询提交回主循环执行（server 启动时由 lifespan 调 set_main_loop 登记）
_MAIN_LOOP: asyncio.AbstractEventLoop | None = None

# 任务完成回调注册表：task_id -> [async 回调]；任务进入终态后依次调用并清空
# （飞书统计指令用它把 ZIP/失败原因发回话题）。回调在主循环内执行，异常互不影响。
_COMPLETION_CALLBACKS: dict[int, list] = {}


def set_main_loop(loop: "asyncio.AbstractEventLoop") -> None:
    """登记主服务事件循环（server 启动时调用）。"""
    global _MAIN_LOOP
    _MAIN_LOOP = loop


def get_main_loop() -> "asyncio.AbstractEventLoop | None":
    """取主服务事件循环；未登记（如单测环境）返回 None。"""
    return _MAIN_LOOP


def register_completion_callback(task_id: int, callback) -> None:
    """注册任务终态回调（async 可调用，签名见 _notify_completion）。"""
    _COMPLETION_CALLBACKS.setdefault(task_id, []).append(callback)


def _notify_completion(*, task_id: int, status: str, error_message: str, file_path: str, file_rows: int) -> None:
    """任务进入终态后触发回调（在事件循环内调用）。

    实现过程：回调从注册表取出并清空（每个任务只通知一次）；逐个 await 执行，
    单个回调异常只记日志不中断其余回调；无回调时零开销直接返回。
    """
    callbacks = _COMPLETION_CALLBACKS.pop(task_id, [])
    if not callbacks:
        return
    task_ref = asyncio.current_task()

    async def _run_callbacks() -> None:
        for callback in callbacks:
            try:
                await callback(
                    task_id=task_id,
                    status=status,
                    error_message=error_message,
                    file_path=file_path,
                    file_rows=file_rows,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception(f"批量导出完成回调执行失败: task_id={task_id}, error={exc}")

    if task_ref is not None:
        notify_task = asyncio.create_task(_run_callbacks())
        _BACKGROUND_TASKS.add(notify_task)
        notify_task.add_done_callback(_BACKGROUND_TASKS.discard)


def schedule_task(task_id: int) -> None:
    """调度执行协程（在事件循环内调用；排队由信号量控制）。"""
    background_task = asyncio.create_task(_guarded_run(task_id))
    _BACKGROUND_TASKS.add(background_task)
    background_task.add_done_callback(_BACKGROUND_TASKS.discard)


class _GatewayQueryExecutor:
    """网关直连执行器：复用任务级 httpx 客户端，避免每批重复建连与凭证解析。"""

    def __init__(self, client, workbench_code: str):
        self._client = client
        self._workbench_code = workbench_code

    async def execute(self, sql: str, max_rows: int, timeout_seconds: int, engine: str | None) -> dict:
        return await UnidataGatewayService.execute_query(
            self._client, self._workbench_code, sql, max_rows, timeout_seconds, engine
        )


class _AgentQueryExecutor:
    """执行节点执行器：每批派发给在线 client_new 代执行，结果经 WebSocket 压缩分片回传。

    每次请求使用独立短会话：凭证投影与审计落表都在 request_gateway 内完成，
    避免长任务长期持有数据库会话。数据只在客户端内存中透传、不落盘，
    服务端仍负责写 CSV 分片与打包 ZIP。
    """

    def __init__(self, source, requester: str, agent_code: str = ""):
        self._source = source
        self._requester = requester
        self._agent_code = agent_code

    async def execute(self, sql: str, max_rows: int, timeout_seconds: int, engine: str | None) -> dict:
        async with AsyncSessionLocal() as db:
            data, _ = await UnidataGridAgentService.execute_query(
                db,
                self._source,
                self._requester,
                sql,
                max_rows,
                timeout_seconds,
                engine,
                self._agent_code,
                job_kind="batch_export",
            )
            return data


def request_cancel(task_id: int) -> None:
    """登记取消请求：执行协程在下一个批次边界退出。"""
    _CANCELLED_TASK_IDS.add(task_id)


async def _persist_to_agent(task_id: int) -> None:
    """触发产物向执行节点留档（延迟导入避免循环依赖；异常吞掉只留日志）。

    留档在完成回调之后执行：任务终态与飞书通知不受留档结果影响；留档进度/结果
    由子服务自行写任务表 agent_persist JSON 列。
    """
    try:
        from modules.unidata.service.unidata_batch_export_persist_service import (
            UnidataBatchExportPersistService,
        )

        await UnidataBatchExportPersistService.persist_completed_task_async(task_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"批量导出产物留档执行异常（不影响任务终态）: task={task_id}, error={exc}")


async def _update_task(task_id: int, values: dict) -> None:
    """用独立短会话推进任务进度/状态（执行协程不长期持有会话）。"""
    async with AsyncSessionLocal() as db:
        await UnidataExportTaskDao.update_task(db, task_id, values)
        await db.commit()


async def _guarded_run(task_id: int) -> None:
    async with _RUN_SEMAPHORE:
        await run_task(task_id)


async def run_task(task_id: int) -> None:
    """执行导出任务：COUNT -> 分批 -> 打包。所有异常都转成任务 FAILED，不向调用方抛出。"""
    parts_dir = EXPORT_BASE_DIR / f"task_{task_id}"
    zip_path = EXPORT_BASE_DIR / f"task_{task_id}.zip"
    client = None
    file_handle = None
    writer = None
    # 执行引擎：任务记录的页面选择优先，缺省回退数据源默认引擎（UAT 为 kyuubi；
    # 不传 engine 时 Unidata 会落到 StarRocks 导致 502，已踩坑）
    engine = None
    try:
        # 数据源与执行器每个任务只构建一次（网关客户端/凭证跨批复用）
        async with AsyncSessionLocal() as db:
            task = await UnidataExportTaskDao.get_task(db, task_id)
            if task is None or task.status != "PENDING":
                logger.warning(f"批量导出任务跳过执行: id={task_id} status={task.status if task else '不存在'}")
                return
            source = await UnidataDatasourceService.get_enabled_datasource(db, task.source_code)
            engine = task.engine or source.default_engine
            # 执行节点代理类型：每批经在线 client_new 代执行网关请求，结果经 WebSocket 回传；
            # 其余网关类型：服务端直连网关，复用同一 httpx 客户端。
            if uses_agent_proxy(source):
                executor = _AgentQueryExecutor(source, task.create_by or "", getattr(task, "agent_code", "") or "")
            else:
                client, source = await UnidataGatewayService.build_client_for_source(db, source)
                executor = _GatewayQueryExecutor(client, source.workbench_code)
        await _update_task(task_id, {"status": "COUNTING", "update_time": datetime.now()})

        # 阶段一：统计总行数（COUNT 也是一次 Spark 作业）
        count_result = await executor.execute(build_count_sql(task.sql_text), 1, COUNT_TIMEOUT_SECONDS, engine)
        count_rows = count_result.get("rows") or []
        if not count_rows:
            raise ValueError("总行数统计没有返回数据，无法确定分批方案")
        total_rows = int(count_rows[0].get("cnt") or 0)

        # 阶段二：按总行数决定分批策略（超上限默认失败，勾选截断时只导前 target_rows 行）
        effective_rows = total_rows
        if total_rows > task.target_rows:
            if task.truncate_when_over != "1":
                raise ValueError(
                    f"实际行数 {total_rows:,} 超过单任务上限 {task.target_rows:,}，"
                    "请在 SQL 中增加 LIMIT / 分区（dt）条件缩小范围；如只需前 N 行可勾选「超出上限时截断」"
                )
            effective_rows = task.target_rows
        if total_rows == 0:
            await _finalize_empty(task_id=task_id, zip_path=zip_path, parts_dir=parts_dir)
            return

        total_batches = (effective_rows + BATCH_SIZE - 1) // BATCH_SIZE
        # 首批取列：LIMIT 1 只为拿列清单（真实数据批统一走 ROW_NUMBER 分页，保证跨批确定性）
        schema_result = await executor.execute(
            build_first_batch_sql(task.sql_text, 1), 1, COUNT_TIMEOUT_SECONDS, engine
        )
        schema_rows = schema_result.get("rows") or []
        if not schema_rows:
            raise ValueError("首批取列没有返回数据，无法确定导出列")
        columns = [item.get("name") for item in (schema_result.get("columns") or []) if item.get("name")]
        if not columns:
            raise ValueError("查询结果没有可导出的列")

        await _update_task(
            task_id,
            {
                "status": "RUNNING",
                "total_rows": total_rows,
                "total_batches": total_batches,
                "exported_rows": 0,
                "batch_no": 0,
                "update_time": datetime.now(),
            },
        )

        # 阶段三：分批执行 + 流式写 CSV 分片（每分片 10 万行，独立表头 + BOM）
        parts_dir.mkdir(parents=True, exist_ok=True)
        exported_rows = 0
        part_index = 1
        part_rows = 0
        started_at = time.monotonic()
        for batch_no in range(1, total_batches + 1):
            if task_id in _CANCELLED_TASK_IDS:
                await _mark_cancelled(task_id, parts_dir, exported_rows)
                return
            offset = (batch_no - 1) * BATCH_SIZE
            batch_sql = build_paged_batch_sql(task.sql_text, columns, offset, BATCH_SIZE)
            batch_result = await executor.execute(batch_sql, BATCH_SIZE, BATCH_TIMEOUT_SECONDS, engine)
            rows = batch_result.get("rows") or []
            for row in rows:
                if part_rows % PART_ROWS == 0:
                    file_handle, writer = _open_part(parts_dir, part_index, columns)
                writer.writerow([normalize_export_cell(row.get(name)) for name in columns])
                part_rows += 1
                if part_rows >= PART_ROWS:
                    file_handle.close()
                    part_index += 1
                    part_rows = 0
            exported_rows += len(rows)
            await _update_task(
                task_id,
                {"exported_rows": exported_rows, "batch_no": batch_no, "update_time": datetime.now()},
            )
            if len(rows) < BATCH_SIZE:
                # 实际行数少于统计（数据在变化），提前自然结束
                break
        if file_handle is not None and not file_handle.closed:
            file_handle.close()

        # 阶段四：打包 ZIP 并清理分片目录
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for part_file in sorted(parts_dir.glob("part_*.csv")):
                archive.write(part_file, arcname=part_file.name)
        shutil.rmtree(parts_dir, ignore_errors=True)
        elapsed = int(time.monotonic() - started_at)
        await _update_task(
            task_id,
            {
                "status": "COMPLETED",
                "file_path": str(zip_path),
                "file_rows": exported_rows,
                "finish_time": datetime.now(),
                "update_time": datetime.now(),
            },
        )
        logger.info(
            f"批量导出任务完成: id={task_id} total={total_rows} exported={exported_rows} "
            f"batches={total_batches} elapsed={elapsed}s zip={zip_path.name}"
        )
        _notify_completion(
            task_id=task_id, status="COMPLETED", error_message="", file_path=str(zip_path), file_rows=exported_rows
        )
        # 执行节点代理类型：向承接数据的 client_new 留一份最终 ZIP（best-effort，
        # 失败只写任务表 agent_persist 状态，不影响任务 COMPLETED 终态）
        await _persist_to_agent(task_id)
    except Exception as exc:  # noqa: BLE001
        cancelled = task_id in _CANCELLED_TASK_IDS
        status = "CANCELED" if cancelled else "FAILED"
        message = "用户取消" if cancelled else str(exc)[:_ERROR_MAX_LENGTH]
        logger.warning(f"批量导出任务结束({status}): id={task_id} error={message}")
        await _update_task(
            task_id,
            {"status": status, "error_message": message, "finish_time": datetime.now(), "update_time": datetime.now()},
        )
        _notify_completion(task_id=task_id, status=status, error_message=message, file_path="", file_rows=0)
        _cleanup_artifacts(parts_dir, zip_path if not cancelled else None)
    finally:
        _CANCELLED_TASK_IDS.discard(task_id)
        if client is not None:
            await client.aclose()


def _open_part(parts_dir: Path, part_index: int, columns: list[str]) -> tuple:
    """打开一个 CSV 分片（独立表头 + BOM，Excel 可直接打开）。"""
    part_path = parts_dir / f"part_{part_index:03d}.csv"
    file_handle = part_path.open("w", newline="", encoding="utf-8-sig")
    writer = csv.writer(file_handle, lineterminator="\r\n")
    writer.writerow(columns)
    return file_handle, writer


async def _finalize_empty(*, task_id: int, zip_path: Path, parts_dir: Path) -> None:
    """COUNT 为 0：产出仅含空 CSV 的 ZIP 并完成任务。"""
    parts_dir.mkdir(parents=True, exist_ok=True)
    (parts_dir / "part_001.csv").write_bytes("".encode("utf-8-sig"))
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for part_file in sorted(parts_dir.glob("part_*.csv")):
            archive.write(part_file, arcname=part_file.name)
    shutil.rmtree(parts_dir, ignore_errors=True)
    await _update_task(
        task_id,
        {
            "status": "COMPLETED",
            "total_rows": 0,
            "file_path": str(zip_path),
            "file_rows": 0,
            "finish_time": datetime.now(),
            "update_time": datetime.now(),
        },
    )
    logger.info(f"批量导出任务完成(空结果): id={task_id}")
    _notify_completion(
        task_id=task_id, status="COMPLETED", error_message="", file_path=str(zip_path), file_rows=0
    )


async def _mark_cancelled(task_id: int, parts_dir: Path, exported_rows: int) -> None:
    """批次边界响应取消：清理半成品并落 CANCELED 状态。"""
    shutil.rmtree(parts_dir, ignore_errors=True)
    await _update_task(
        task_id,
        {
            "status": "CANCELED",
            "error_message": f"用户取消（已导出 {exported_rows} 行）",
            "finish_time": datetime.now(),
            "update_time": datetime.now(),
        },
    )
    logger.info(f"批量导出任务已取消: id={task_id} exported={exported_rows}")
    _notify_completion(
        task_id=task_id,
        status="CANCELED",
        error_message=f"用户取消（已导出 {exported_rows} 行）",
        file_path="",
        file_rows=exported_rows,
    )


def _cleanup_artifacts(parts_dir: Path, zip_path: Path | None) -> None:
    """失败时清理半成品分片；非取消场景同时删除不完整的 ZIP。"""
    shutil.rmtree(parts_dir, ignore_errors=True)
    if zip_path is not None:
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
