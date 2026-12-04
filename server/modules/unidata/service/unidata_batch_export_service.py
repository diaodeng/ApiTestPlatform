"""大数据批量导出任务编排服务：创建（校验+落库+调度）、我的任务、取消、下载、过期清理。

参数口径（2026-12-02 起配置化，见 UnidataBatchExportConfigService / sys_config 键 unidata.batchExport）：
- 单任务目标行数上限默认 10,000,000（可配置，硬边界 10,000 ~ 100,000,000）；分批 10,000 行/批（常量）
- 产物 ZIP 内按 100,000 行/文件拆分 CSV（独立表头 + BOM，常量）
- 全局并发 1（执行协程 Semaphore）；单用户同时 1 个进行中任务
- 产物与任务记录保留期默认 24 小时（可配置，创建/启动时惰性清理）
- 服务重启后遗留的进行中任务标记 FAILED
"""
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.dao.unidata_export_task_dao import FEISHU_OWNER_PREFIX, UnidataExportTaskDao
from modules.unidata.entity.vo.unidata_vo import (
    UnidataBatchExportCreateModel,
    UnidataExportTaskModel,
)
from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_batch_export_config_service import UnidataBatchExportConfigService
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.util.unidata_dialect_util import is_gateway_request_type
from modules.unidata.util.unidata_export_util import build_batch_export_download_filename
from modules.unidata.util.unidata_sql_guard import ensure_parseable_sql, ensure_single_readonly_statement
from utils.log_util import logger

# 单任务目标行数下限（常量，上限走 unidata.batchExport.maxTargetRows 配置）
MIN_TARGET_ROWS = 10000
_DOWNLOAD_NAME_PREFIX = "大数据导出"


class UnidataBatchExportService:
    """批量导出任务编排入口。"""

    @classmethod
    async def create_task(cls, db: AsyncSession, owner: str, model: UnidataBatchExportCreateModel) -> dict:
        """创建批量导出任务：本地预校验 -> 单任务约束 -> 落库 PENDING -> 调度执行协程。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        if model.format != "csv":
            raise ValueError("大批量导出当前仅支持 CSV 格式")
        max_target_rows = await UnidataBatchExportConfigService.get_max_target_rows_async(db)
        if not (MIN_TARGET_ROWS <= model.target_rows <= max_target_rows):
            raise ValueError(
                f"目标行数需在 {MIN_TARGET_ROWS:,} ~ {max_target_rows:,} 之间"
                f"（上限由 unidata.batchExport.maxTargetRows 配置控制）"
            )
        task_name = (model.task_name or "").strip() or _DOWNLOAD_NAME_PREFIX
        # 与在线查询同一套本地预校验（单条只读白名单 + Spark 方言语法解析），不合法直接拒绝
        ensure_sql_checks(model.sql)
        # 网关协议类型（unidata 服务端直连 / unidata_grid 执行节点代理）走同一套分批协议；
        # 直连数据库类型仍不支持（创建时提前失败并给指引）。
        source = await UnidataDatasourceService.get_enabled_datasource(db, model.source_code)
        if not is_gateway_request_type(source.source_type):
            raise ValueError(
                f"数据源 '{model.source_code}' 是 {source.source_type} 直连类型，"
                "大批量导出暂仅支持 Unidata 网关/执行节点类型；直连数据源请使用已加载结果导出"
            )
        if await UnidataExportTaskDao.count_active_by_owner(db, owner):
            raise ValueError("已有进行中的导出任务，请等待完成或取消后再试")
        await cls.purge_expired_artifacts(db)

        task = await UnidataExportTaskDao.add_task(
            db,
            {
                "create_by": owner,
                "task_name": task_name,
                "source_code": model.source_code,
                "engine": model.engine or "",
                "agent_code": (model.agent_code or "").strip(),
                "sql_text": model.sql,
                "export_format": model.format,
                "target_rows": model.target_rows,
                "truncate_when_over": "1" if model.truncate_when_over else "0",
                "status": "PENDING",
                "exported_rows": 0,
                "batch_no": 0,
                "total_batches": 0,
                "file_path": "",
                "file_rows": 0,
                "error_message": "",
            },
        )
        await db.commit()
        runner.schedule_task(int(task.task_id))
        logger.info(
            f"已创建批量导出任务: id={task.task_id} owner={owner} name={task_name} source={model.source_code} "
            f"targetRows={model.target_rows} truncate={model.truncate_when_over}"
        )
        return {"taskId": str(task.task_id)}

    @classmethod
    async def list_my_tasks(cls, db: AsyncSession, owner: str) -> list[UnidataExportTaskModel]:
        """可见任务列表（最近 100 条），附带自定义名称、下载名、产物状态与来源标注。

        可见性口径（2026-12-04 扩展）：本人任务 + 飞书统计指令链路任务（owner
        为 feishu:{open_id}，与平台登录名不同源，此前精确匹配后台永远查不到）。
        feishu 任务仅"可见"——取消/下载仍走 _get_owned_task 严格归属校验，
        前端按 origin=feishu 隐藏操作按钮。
        """
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        rows = await UnidataExportTaskDao.list_visible_tasks(db, owner)
        task_models = []
        for row in rows:
            task_name = getattr(row, "task_name", "") or _DOWNLOAD_NAME_PREFIX
            owner_value = str(row.create_by or "")
            is_feishu = owner_value.startswith(FEISHU_OWNER_PREFIX)
            task_models.append(
                UnidataExportTaskModel(
                    taskId=str(row.task_id),
                    status=row.status,
                    taskName=task_name,
                    sourceCode=row.source_code,
                    sql=row.sql_text,
                    targetRows=int(row.target_rows),
                    totalRows=int(row.total_rows) if row.total_rows is not None else None,
                    exportedRows=int(row.exported_rows),
                    batchNo=int(row.batch_no),
                    totalBatches=int(row.total_batches),
                    fileRows=int(row.file_rows),
                    errorMessage=row.error_message or "",
                    createTime=row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
                    finishTime=row.finish_time.strftime("%Y-%m-%d %H:%M:%S") if row.finish_time else "",
                    downloadAvailable=bool(row.file_path) and Path(row.file_path).exists(),
                    downloadFilename=build_batch_export_download_filename(task_name, int(row.task_id), row.create_time),
                    agentPersist=getattr(row, "agent_persist", None) or None,
                    origin="feishu" if is_feishu else "web",
                    owner=owner_value,
                )
            )
        return task_models

    @classmethod
    async def cancel_task(cls, db: AsyncSession, owner: str, task_id: int) -> None:
        """取消任务：仅创建人；进行中任务登记取消标志（协程在批次边界响应）并直接落 CANCELED。"""
        task = await cls._get_owned_task(db, owner, task_id)
        if task.status not in ("PENDING", "COUNTING", "RUNNING"):
            raise ValueError(f"任务当前状态为 {task.status}，无需取消")
        runner.request_cancel(task_id)
        await UnidataExportTaskDao.update_task(
            db, task_id, {"status": "CANCELED", "error_message": "用户取消", "finish_time": datetime.now()}
        )
        await db.commit()
        logger.info(f"批量导出任务已请求取消: id={task_id} owner={owner}")

    @classmethod
    async def get_download(cls, db: AsyncSession, owner: str, task_id: int) -> tuple[Path, str]:
        """获取已完成任务的产物文件路径与下载文件名（仅创建人）。"""
        task = await cls._get_owned_task(db, owner, task_id)
        if task.status != "COMPLETED" or not task.file_path:
            raise ValueError("任务尚未完成，暂无文件可下载")
        file_path = Path(task.file_path)
        if not file_path.exists():
            raise ValueError("产物文件已被清理（保留期 24 小时），请重新发起导出")
        task_name = getattr(task, "task_name", "") or _DOWNLOAD_NAME_PREFIX
        return file_path, build_batch_export_download_filename(task_name, task_id, task.create_time)

    @classmethod
    async def fail_stale_tasks(cls, db: AsyncSession) -> None:
        """服务重启钩子：把遗留的进行中任务标记失败（执行协程随进程丢失）。"""
        affected = await UnidataExportTaskDao.fail_stale_running(db, "服务重启导致导出中断，请重新发起")
        if affected:
            await db.commit()
            logger.warning(f"启动清理：已把 {affected} 个遗留批量导出任务标记为失败")

    @classmethod
    async def purge_expired_artifacts(cls, db: AsyncSession) -> None:
        """惰性清理：删除超过保留期（24h）的已结束任务记录与产物文件。"""
        retain_hours = await UnidataBatchExportConfigService.get_file_retain_hours_async(db)
        deadline = datetime.now() - timedelta(hours=retain_hours)
        expired_rows = await UnidataExportTaskDao.delete_expired_tasks(db, deadline)
        if not expired_rows:
            return
        await db.commit()
        for row in expired_rows:
            if row.file_path:
                try:
                    Path(row.file_path).unlink(missing_ok=True)
                except OSError:
                    logger.warning(f"清理导出产物失败: path={row.file_path}")
        logger.info(f"清理过期批量导出任务: count={len(expired_rows)}")

    @classmethod
    async def _get_owned_task(cls, db: AsyncSession, owner: str, task_id: int):
        """取任务并校验归属（仅创建人可操作）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        task = await UnidataExportTaskDao.get_task(db, task_id)
        if task is None:
            raise ValueError(f"导出任务不存在：{task_id}")
        if task.create_by != owner:
            raise ValueError("只能操作自己创建的导出任务")
        return task


def ensure_sql_checks(sql: str) -> None:
    """创建任务前的本地预校验（与在线查询同一套规则：单条只读白名单 + Spark 方言语法解析）。"""
    ensure_single_readonly_statement(sql)
    ensure_parseable_sql(sql)
