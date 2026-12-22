"""飞书指令的日志终态回帖，通知失败不改变日志任务状态。"""

from config.database import SessionLocal
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.feishu_card_util import is_chat_allowed
from utils.log_util import logger


def reply_log_pull_result(record_id: int) -> None:
    """只向原指令所在群回帖状态及记录号，不发送日志、存储地址或异常原文。"""
    try:
        with SessionLocal() as db:
            record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
            if not record or record.pull_source_scene != "feishu_command":
                return
            snapshot = (record.command_content or {}).get("_automation") or {}
            origin = snapshot.get("feishuLogPull") or {}
            if not origin.get("messageId"):
                return
            config = TicketSyncConfigService.load_sync_config_sync(db)
            allowed = (config.get("messageSync") or {}).get("allowedChatIds") or []
            chat = origin.get("chatId")
            if not is_chat_allowed(config, chat) or (allowed and chat not in allowed):
                logger.info(f"飞书拉日志结果不回帖，群授权已变更 record_id={record_id}")
                return
            status = record.status
            day = record.command_content.get("modifyTime")
        auth = {**(config.get("feishuAuth") or {}), **(config.get("groupPush") or {})}
        app_id, secret = TicketSyncNotifyService.resolve_feishu_auth(auth)
        label = {"success": "已完成", "cancelled": "已取消"}.get(status, "失败，请在平台查看原因")
        TicketSyncNotifyService.send_feishu_thread_reply(
            app_id=app_id,
            app_secret=secret,
            message_id=origin["messageId"],
            content=f"{day} 日志拉取{label}（记录 ID {record_id}）。",
            reply_in_thread=True,
        )
        logger.info(f"飞书拉日志终态回帖成功 record_id={record_id}, status={status}")
    except Exception as exc:
        logger.warning(f"飞书拉日志终态回帖失败 record_id={record_id}, error={exc}")
