"""飞书统计指令确认后执行服务（创建大数据导数任务 → 完成回调把结果发话题）。

运行模型（2026-12-02 重构，原"桥接线程直跑 SQL 转 xlsx"方案废弃）：

- 卡片确认后，由同步回调线程经 `run_coroutine_threadsafe` 把**批量导数任务创建**
  提交回主服务事件循环执行（runner.schedule_task 必须在主循环内调度，桥接临时
  循环里的 asyncio.create_task 会随循环关闭而死亡）；
- 任务执行复用现成批量导出编排（预校验/COUNT/分批/ZIP），确认时按拍板口径
  `truncate_when_over=False`——超上限任务失败，失败原因发话题提示（不截断）；
- runner 终态触发完成回调（同一主循环内执行）：COMPLETED 且 ZIP ≤ 30MB 直接
  上传发文件到话题；超 30MB 回帖缩小范围提示；FAILED/CANCELED 发失败原因；
  全程异步方法，无桥接会话需求。

拍板口径（2026-12-02）：
- 统计指令超上限给提示不截断；
- 导数上限默认 1000 万（unidata.batchExport.maxTargetRows 可配）；
- ZIP 超飞书 30MB 单文件上限时回帖缩小范围提示（任务产物仍在服务端保留期内可查）。
"""

import asyncio
from pathlib import Path
from typing import Any

from config.database import loop_bound_session_factory
from modules.ticket.dao.ticket_feishu_stats_pending_dao import TicketFeishuStatsPendingDao
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.unidata.entity.vo.unidata_vo import UnidataBatchExportCreateModel
from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_batch_export_config_service import UnidataBatchExportConfigService
from modules.unidata.service.unidata_batch_export_service import UnidataBatchExportService
from utils.log_util import logger

# 飞书 im 文件上传单文件上限（字节）：超过则不发文件，回帖缩小范围提示
FEISHU_FILE_SIZE_LIMIT = 30 * 1024 * 1024


class TicketFeishuStatsExecuteService:
    """统计指令确认后执行服务（主循环提交导数任务 + 终态回调发话题）。"""

    # ------------------------------------------------------------------
    # 同步入口（卡片回调线程）
    # ------------------------------------------------------------------

    @classmethod
    def submit_batch_export_sync(cls, pending_id: int) -> dict[str, Any]:
        """
        确认后创建批量导数任务（同步入口，卡片回调线程调用）。

        实现过程：
        1. 取待确认记录并二次校验状态（confirmed）；
        2. 取主循环引用（未登记说明服务未完成启动，直接报错）；
        3. run_coroutine_threadsafe 把 create_task 提交回主循环（含本地 SQL 预校验/
           数据源网关类型校验/单用户进行中约束，校验失败以 ValueError 抛回）；
        4. 注册任务终态回调（发 ZIP/失败原因到话题 + 回写待确认记录终态）；
        5. 回填待确认记录的 export_task_id。
        :return: {"taskId": str}
        :raises ValueError: 记录状态不对 / 主循环未就绪 / 任务创建校验失败（消息已可读）
        """
        record = TicketFeishuStatsPendingDao.get_pending_sync(pending_id)
        if record is None or record.status != "confirmed":
            raise ValueError("待确认统计记录不存在或状态已变化")
        loop = runner.get_main_loop()
        if loop is None or loop.is_closed():
            raise ValueError("服务尚未完成启动，请稍后重试")
        try:
            future = asyncio.run_coroutine_threadsafe(cls._create_task_async(record), loop)
            result = future.result(timeout=30)
        except ValueError:
            # 创建校验失败（只读校验/数据源类型/上限/进行中唯一）：原样抛给回调线程转 toast
            raise
        except Exception as exc:
            raise ValueError(f"创建导数任务失败：{exc}") from exc

        task_id = int(result.get("taskId") or 0)
        runner.register_completion_callback(task_id, cls._build_completion_callback(record))
        TicketFeishuStatsPendingDao.set_export_task_id_sync(pending_id, task_id)
        logger.info(
            f"飞书统计指令已创建导数任务: pending_id={pending_id}, task_id={task_id}, "
            f"snippet={record.snippet_name}, source={record.source_code}"
        )
        return {"taskId": str(task_id)}

    @classmethod
    async def _create_task_async(cls, record: Any) -> dict[str, Any]:
        """在主循环内创建批量导数任务（owner 记 feishu:{open_id} 口径）。"""
        async with loop_bound_session_factory()() as db:
            max_rows = await UnidataBatchExportConfigService.get_max_target_rows_async(db)
            model = UnidataBatchExportCreateModel(
                task_name=f"飞书统计_{record.snippet_name}"[:64],
                sql=record.sql_text,
                source_code=record.source_code,
                format="csv",
                target_rows=max_rows,
                truncate_when_over=False,
            )
            return await UnidataBatchExportService.create_task(
                db, owner=f"feishu:{record.operator_open_id}", model=model
            )

    # ------------------------------------------------------------------
    # 终态回调（主循环内执行）
    # ------------------------------------------------------------------

    @classmethod
    def _build_completion_callback(cls, record: Any):
        """构造任务终态回调（闭包持有待确认记录上下文）。"""

        async def _on_completion(
            *, task_id: int, status: str, error_message: str, file_path: str, file_rows: int
        ) -> None:
            try:
                await cls._notify_and_settle_async(
                    record=record,
                    task_id=task_id,
                    status=status,
                    error_message=error_message,
                    file_path=file_path,
                    file_rows=file_rows,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    f"飞书统计指令终态通知失败: pending_id={getattr(record, 'id', '-')}, "
                    f"task_id={task_id}, error={exc}"
                )

        return _on_completion

    @classmethod
    async def _notify_and_settle_async(
        cls,
        *,
        record: Any,
        task_id: int,
        status: str,
        error_message: str,
        file_path: str,
        file_rows: int,
    ) -> None:
        """终态处理：发话题（ZIP 文件/失败原因）+ 回写待确认记录终态。"""
        async with loop_bound_session_factory()() as db:
            sync_config = await TicketSyncConfigService.load_sync_config(db)
        app_id, app_secret = cls._resolve_feishu_auth(sync_config)
        if not app_id or not app_secret:
            logger.warning("飞书统计指令终态通知跳过: 飞书应用凭证未配置")
            return

        if status == "COMPLETED":
            file_message_id = await cls._send_result_file_async(
                app_id=app_id,
                app_secret=app_secret,
                record=record,
                task_id=task_id,
                file_path=file_path,
                file_rows=file_rows,
            )
            final_status, summary, error = "executed", f"{file_rows}行", ""
        else:
            reason = error_message or "未知原因"
            await TicketSyncNotifyService.send_feishu_thread_reply_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=record.message_id,
                content=f"⚠️ 统计「{record.snippet_name}」未完成（{status}）：{reason}",
                reply_in_thread=True,
            )
            file_message_id = ""
            final_status, summary, error = "failed", "", reason[:1000]
        await cls._settle_pending_async(
            record.id, final_status=final_status, summary=summary, error=error, file_message_id=file_message_id
        )

    @classmethod
    async def _send_result_file_async(
        cls, *, app_id: str, app_secret: str, record: Any, task_id: int, file_path: str, file_rows: int
    ) -> str:
        """COMPLETED 终态：ZIP ≤30MB 直接发文件；超限回帖缩小范围提示。返回文件消息 ID。"""
        file_size = Path(file_path).stat().st_size if file_path and Path(file_path).exists() else 0
        if file_size > FEISHU_FILE_SIZE_LIMIT:
            await TicketSyncNotifyService.send_feishu_thread_reply_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=record.message_id,
                content=(
                    f"📊 统计「{record.snippet_name}」完成：{file_rows} 行，产物 {file_size / 1024 / 1024:.1f}MB "
                    f"超过飞书单文件上限 30MB。\n请缩小统计范围（增加过滤条件）后重新发起；"
                    f"任务产物仍在服务端保留期内，可在平台按任务 #{task_id} 查询。"
                ),
                reply_in_thread=True,
            )
            return ""
        file_key = await TicketSyncNotifyService.upload_feishu_file_async(
            app_id=app_id,
            app_secret=app_secret,
            file_bytes=Path(file_path).read_bytes(),
            filename=Path(file_path).name,
            file_type="stream",
        )
        await TicketSyncNotifyService.send_feishu_thread_reply_async(
            app_id=app_id,
            app_secret=app_secret,
            message_id=record.message_id,
            content=f"📊 统计「{record.snippet_name}」完成：{file_rows} 行，结果见附件（ZIP）。",
            reply_in_thread=True,
        )
        file_reply = await TicketSyncNotifyService.send_feishu_file_reply_async(
            app_id=app_id,
            app_secret=app_secret,
            message_id=record.message_id,
            file_key=file_key,
            reply_in_thread=True,
        )
        logger.info(
            f"飞书统计指令结果文件已回帖: pending_id={record.id}, task_id={task_id}, "
            f"rows={file_rows}, size={file_size}"
        )
        return str(file_reply.get("messageId") or "")

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------

    @classmethod
    async def _settle_pending_async(
        cls, record_id: int, *, final_status: str, summary: str, error: str, file_message_id: str
    ) -> None:
        """回写待确认记录终态（主循环全局会话）。"""
        async with loop_bound_session_factory()() as db:
            await TicketFeishuStatsPendingDao.finish_pending_main_loop_async(
                db,
                record_id,
                final_status=final_status,
                summary=summary,
                error=error,
                file_message_id=file_message_id,
            )

    @staticmethod
    def _resolve_feishu_auth(sync_config: dict[str, Any]) -> tuple[str, str]:
        """解析飞书应用凭证（与群推送同源）。"""
        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        return TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})
