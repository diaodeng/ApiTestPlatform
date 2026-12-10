"""大数据导数作业编排服务：创建（校验+矩阵展开+落库+调度）、列表、实例、取消、重试、下载、清理。

一次创建 = N 个执行实例：实例数 = SQL 模板数 × 各变量取值数（笛卡尔积），
创建时即完成渲染与快照（sql_text / file_name 落实例表），后台 runner 串行执行、
单实例失败不中断，作业级「重试失败实例」只重跑未成功项。

参数（先以常量固化，需要运营调整时再参数化）：
- 单实例行数上限 1,000,000；实例数上限 1000（unidata_variable_util）；
- 全局并发 1（runner Semaphore）；单用户同时 1 个进行中作业；
- local 渠道 ZIP 与作业记录保留 24 小时（创建/启动时惰性清理）。
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from modules.storage.dao.data_storage_dao import DataStorageDao
from modules.unidata.dao.unidata_batch_job_dao import UnidataBatchJobDao
from modules.unidata.entity.vo.unidata_job_vo import (
    UnidataBatchJobCreateModel,
    UnidataBatchJobItemModel,
    UnidataBatchJobModel,
    UnidataBatchJobPreviewModel,
)
from modules.unidata.service import unidata_batch_job_runner as runner
from modules.unidata.service.unidata_batch_export_service import ensure_sql_checks
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.util.unidata_dialect_util import is_gateway_request_type
from modules.unidata.util.unidata_export_util import build_batch_export_download_filename
from modules.unidata.util.unidata_variable_util import (
    build_file_name,
    collect_placeholders,
    expand_matrix,
    expand_values,
    parse_variable_specs,
    preview_item_count,
    render_template,
)
from utils.log_util import logger

JOB_RETAIN_HOURS = 24
MAX_TEMPLATES = 20
# 内置占位符：template=SQL 模板名，seq=实例序号（SQL/目录/文件名模板均可引用）
BUILTIN_PLACEHOLDERS = {"template", "seq"}


class UnidataBatchJobService:
    """导数作业编排入口。"""

    # ---------- 创建 ----------

    @classmethod
    async def create_job(cls, db: AsyncSession, owner: str, model: UnidataBatchJobCreateModel) -> dict:
        """创建导数作业：校验 -> 矩阵展开 -> 实例快照落库 -> 调度后台执行。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        # 1. 模板校验：名称判重 + 单条只读 SQL（Spark 方言可解析性在渲染后的实例上校验）
        template_names = [t.name.strip() for t in model.templates]
        if len(template_names) != len(set(template_names)):
            raise ValueError("SQL 模板名称重复，请调整")
        if len(template_names) > MAX_TEMPLATES:
            raise ValueError(f"SQL 模板最多 {MAX_TEMPLATES} 条")
        # 2. 变量定义校验 + 笛卡尔积展开（template/seq 为内置占位符，不允许用户占用）
        specs = parse_variable_specs([v.model_dump() for v in model.variables])
        reserved = [spec.name for spec in specs if spec.name in BUILTIN_PLACEHOLDERS]
        if reserved:
            raise ValueError(f"变量名 {reserved[0]} 为系统内置占位符，请改用其他名称")
        combos = expand_matrix(specs)
        # 3. 占位符完整性：模板/目录/文件名引用的变量必须已定义（或为内置占位符）
        var_names = {spec.name for spec in specs} | BUILTIN_PLACEHOLDERS
        for tpl in model.templates:
            missing = collect_placeholders(tpl.sql) - var_names
            if missing:
                raise ValueError(f"模板「{tpl.name}」引用了未定义变量：{'、'.join(sorted(missing))}")
        for text, label in ((model.remote_dir, "SFTP 子目录"), (model.file_name_tpl, "文件名模板")):
            missing = collect_placeholders(text) - var_names
            if missing:
                raise ValueError(f"{label}引用了未定义变量：{'、'.join(sorted(missing))}")
        # 4. 数据源校验（与批量导出一致：仅网关/执行节点类型）
        source = await UnidataDatasourceService.get_enabled_datasource(db, model.source_code)
        if not is_gateway_request_type(source.source_type):
            raise ValueError(
                f"数据源 '{model.source_code}' 是 {source.source_type} 直连类型，"
                "导数作业仅支持 Unidata 网关/执行节点类型"
            )
        # 5. sftp 渠道校验存储配置存在且可用（连接信息在 runner 执行时再解析）
        storage_config_id: int | None = None
        if model.channel == "sftp":
            storage_config_id = await cls._resolve_storage_config(db, model.storage_config_id)
        # 6. 单用户进行中约束 + 惰性清理过期作业
        if await UnidataBatchJobDao.count_active_by_owner(db, owner):
            raise ValueError("已有进行中的导数作业，请等待完成/取消，或先处理后再试")
        await cls.purge_expired_jobs(db)
        # 7. 展开实例快照（渲染 SQL、预生成文件名并判重；取首组合做完整 SQL 预校验）
        items = cls.build_item_snapshots(model, combos)
        # 首实例渲染后的 SQL 走与在线查询同一套预校验（只读白名单 + 方言解析）
        ensure_sql_checks(items[0]["sql_text"])
        job = await UnidataBatchJobDao.add_job(
            db,
            {
                "job_name": model.job_name.strip(),
                "create_by": owner,
                "source_code": model.source_code,
                "engine": model.engine or "",
                "agent_code": (model.agent_code or "").strip(),
                "channel": model.channel,
                "storage_config_id": storage_config_id,
                "remote_dir": (model.remote_dir or "").strip(),
                "file_name_tpl": (model.file_name_tpl or "").strip(),
                "templates_json": json.dumps(
                    [{"name": t.name.strip(), "sql": t.sql} for t in model.templates], ensure_ascii=False
                ),
                "variables_json": json.dumps(
                    [v.model_dump() for v in model.variables], ensure_ascii=False
                ),
                "status": "PENDING",
                "total_items": len(items),
                "success_items": 0,
                "failed_items": 0,
                "zip_path": "",
                "error_message": "",
            },
        )
        for item in items:
            item["job_id"] = job.job_id
        await UnidataBatchJobDao.add_items(db, items)
        await db.commit()
        runner.schedule_job(int(job.job_id))
        logger.info(
            f"已创建导数作业: id={job.job_id} owner={owner} name={model.job_name} source={model.source_code} "
            f"channel={model.channel} templates={len(model.templates)} items={len(items)}"
        )
        return {"jobId": str(job.job_id), "totalItems": len(items)}

    @classmethod
    def build_item_snapshots(cls, model: UnidataBatchJobCreateModel, combos: list[dict[str, str]]) -> list[dict]:
        """展开实例快照：模板 × 变量组合逐条渲染 SQL 与文件名（文件名判重防互相覆盖）。"""
        items: list[dict] = []
        used_names: set[str] = set()
        seq = 0
        for tpl in model.templates:
            tpl_name = tpl.name.strip()
            for combo in combos:
                seq += 1
                mapping = {**combo, "template": tpl_name, "seq": str(seq)}
                rendered_sql = render_template(tpl.sql, mapping)
                file_name = build_file_name(model.file_name_tpl, mapping, tpl_name, seq)
                if file_name in used_names:
                    raise ValueError(f"文件名模板产生重名文件：{file_name}，请调整模板或变量取值")
                used_names.add(file_name)
                items.append(
                    {
                        "seq": seq,
                        "template_name": tpl_name,
                        "variables_json": json.dumps(combo, ensure_ascii=False),
                        "sql_text": rendered_sql,
                        "file_name": file_name,
                        "status": "PENDING",
                        "exported_rows": 0,
                        "local_path": "",
                        "remote_path": "",
                        "error_message": "",
                    }
                )
        return items

    @classmethod
    async def _resolve_storage_config(cls, db: AsyncSession, config_id_text: str) -> int:
        """校验 sftp 渠道引用的存储配置：存在、sftp 类型、已启用且已设密码。"""
        text = (config_id_text or "").strip()
        if not text:
            raise ValueError("SFTP 渠道必须选择数据存储配置")
        try:
            config_id = int(text)
        except ValueError:
            raise ValueError(f"数据存储配置 ID 不合法：{text}") from None
        row = await DataStorageDao.get_by_id(db, config_id)
        if row is None:
            raise ValueError(f"数据存储配置不存在：{text}")
        if row.storage_type != "sftp":
            raise ValueError(f"存储配置 {row.storage_name} 类型为 {row.storage_type}，不是 SFTP")
        if row.enabled != "1":
            raise ValueError(f"存储配置 {row.storage_name} 已停用，请先启用或更换")
        if not row.secret_cipher:
            raise ValueError(f"存储配置 {row.storage_name} 缺少密码，请编辑补齐")
        return config_id

    # ---------- 预览 ----------

    @classmethod
    def preview_count(cls, model: UnidataBatchJobPreviewModel) -> dict:
        """实例数预览（纯计算不落库）：模板数 × 变量组合数，附各变量取值数。"""
        specs = parse_variable_specs([v.model_dump() for v in model.variables])
        total = preview_item_count(specs, model.template_count)
        per_variable = {spec.name: len(expand_values(spec)) for spec in specs}
        return {"totalItems": total, "perVariable": per_variable}

    # ---------- 查询 ----------

    @classmethod
    async def list_my_jobs(cls, db: AsyncSession, owner: str) -> list[UnidataBatchJobModel]:
        """我的导数作业列表（最近 50 条，含进度计数与下载可用性）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        rows = await UnidataBatchJobDao.list_jobs_by_owner(db, owner)
        return [
            UnidataBatchJobModel(
                jobId=str(row.job_id),
                jobName=row.job_name,
                status=row.status,
                channel=row.channel,
                sourceCode=row.source_code,
                totalItems=int(row.total_items),
                successItems=int(row.success_items),
                failedItems=int(row.failed_items),
                errorMessage=row.error_message or "",
                createBy=row.create_by or "",
                createTime=row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
                finishTime=row.finish_time.strftime("%Y-%m-%d %H:%M:%S") if row.finish_time else "",
                zipAvailable=bool(row.zip_path) and Path(row.zip_path).exists(),
                downloadFilename=build_batch_export_download_filename(
                    row.job_name, int(row.job_id), row.create_time
                ),
            )
            for row in rows
        ]

    @classmethod
    async def list_job_items(
        cls, db: AsyncSession, owner: str, job_id: int, status: str = "", keyword: str = "", limit: int = 500
    ) -> list[UnidataBatchJobItemModel]:
        """作业实例明细（仅创建人可见；默认最近 limit 条，按 seq 升序）。"""
        await cls._get_owned_job(db, owner, job_id)
        statuses = (status,) if status else None
        rows = await UnidataBatchJobDao.list_items(db, job_id, statuses=statuses, keyword=keyword, limit=limit)
        result = []
        for row in rows:
            try:
                variables = json.loads(row.variables_json or "{}")
            except (TypeError, ValueError):
                variables = {}
            result.append(
                UnidataBatchJobItemModel(
                    itemId=str(row.item_id),
                    seq=int(row.seq),
                    templateName=row.template_name,
                    variables=variables,
                    fileName=row.file_name,
                    status=row.status,
                    exportedRows=int(row.exported_rows),
                    remotePath=row.remote_path or "",
                    errorMessage=row.error_message or "",
                    finishTime=row.finish_time.strftime("%Y-%m-%d %H:%M:%S") if row.finish_time else "",
                )
            )
        return result

    # ---------- 取消 / 重试 ----------

    @classmethod
    async def cancel_job(cls, db: AsyncSession, owner: str, job_id: int) -> None:
        """取消作业：仅创建人；runner 在实例边界退出，未完成实例保持 PENDING 可继续重试。"""
        job = await cls._get_owned_job(db, owner, job_id)
        if job.status not in ("PENDING", "RUNNING"):
            raise ValueError(f"作业当前状态为 {job.status}，无需取消")
        runner.request_cancel(job_id)
        await UnidataBatchJobDao.update_job(
            db, job_id, {"status": "CANCELED", "error_message": "用户取消", "finish_time": datetime.now()}
        )
        await db.commit()
        logger.info(f"导数作业已请求取消: id={job_id} owner={owner}")

    @classmethod
    async def retry_failed(cls, db: AsyncSession, owner: str, job_id: int) -> dict:
        """重试：把 FAILED 实例重置为 PENDING 并重新调度（SUCCESS 实例跳过，SFTP 同名幂等覆盖）。"""
        job = await cls._get_owned_job(db, owner, job_id)
        if job.status in ("PENDING", "RUNNING"):
            raise ValueError("作业进行中，请先等待结束或取消")
        if await UnidataBatchJobDao.count_active_by_owner(db, owner):
            raise ValueError("已有进行中的导数作业，请等待完成或取消后再重试")
        reset = await UnidataBatchJobDao.reset_failed_items(db, job_id)
        if not reset:
            raise ValueError("没有失败实例需要重试")
        await UnidataBatchJobDao.update_job(
            db, job_id, {"status": "PENDING", "error_message": "", "finish_time": None}
        )
        await db.commit()
        runner.schedule_job(job_id)
        logger.info(f"导数作业已重新调度: id={job_id} owner={owner} retriedItems={reset}")
        return {"retriedItems": reset}

    # ---------- 下载 / 清理 / 启动钩子 ----------

    @classmethod
    async def get_download(cls, db: AsyncSession, owner: str, job_id: int) -> tuple[Path, str]:
        """获取 local 渠道作业产物 ZIP（仅创建人；完成后保留 24 小时）。"""
        job = await cls._get_owned_job(db, owner, job_id)
        if job.channel != "local":
            raise ValueError("该作业产物已投递到存储渠道，无需页面下载")
        if job.status not in ("COMPLETED", "PARTIAL", "CANCELED", "FAILED") or not job.zip_path:
            raise ValueError("作业尚未结束，暂无产物可下载")
        file_path = Path(job.zip_path)
        if not file_path.exists():
            raise ValueError(f"产物文件已被清理（保留期 {JOB_RETAIN_HOURS} 小时），请重试或重新发起")
        return file_path, build_batch_export_download_filename(job.job_name, job_id, job.create_time)

    @classmethod
    async def fail_stale_jobs(cls, db: AsyncSession) -> None:
        """服务重启钩子：遗留进行中作业/实例标记失败（执行协程随进程丢失，可一键重试）。"""
        affected = await UnidataBatchJobDao.fail_stale_running(db, "服务重启导致导数中断，可重试失败实例")
        if affected:
            await db.commit()
            logger.warning(f"启动清理：已把 {affected} 个遗留导数作业标记为失败")

    @classmethod
    async def purge_expired_jobs(cls, db: AsyncSession) -> None:
        """惰性清理：删除超过保留期的已结束作业记录与产物目录。"""
        deadline = datetime.now() - timedelta(hours=JOB_RETAIN_HOURS)
        expired_rows = await UnidataBatchJobDao.delete_expired_jobs(db, deadline)
        if not expired_rows:
            return
        await db.commit()
        for row in expired_rows:
            runner.cleanup_job_dir(int(row.job_id), row.zip_path)
        logger.info(f"清理过期导数作业: count={len(expired_rows)}")

    @classmethod
    async def _get_owned_job(cls, db: AsyncSession, owner: str, job_id: int):
        """取作业并校验归属（仅创建人可操作）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        job = await UnidataBatchJobDao.get_job(db, job_id)
        if job is None:
            raise ValueError(f"导数作业不存在：{job_id}")
        if job.create_by != owner:
            raise ValueError("只能操作自己创建的导数作业")
        return job
