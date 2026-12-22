"""飞书拉日志指令的预检和待确认申请，禁止在消息入站时创建任务。"""

import asyncio
from datetime import datetime, timedelta

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from config.database import SessionLocal
from modules.ticket.dao.ticket_feishu_log_pull_pending_dao import TicketFeishuLogPullPendingDao as PendingDao
from modules.ticket.entity.do.ticket_feishu_log_pull_pending_do import TicketFeishuLogPullPending
from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import PREVIEW_ADAPTER, LogPullIntent, LogPullMessage
from modules.ticket.service.collaboration.ticket_feishu_log_pull_resolve_service import resolve_preview
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.feishu_card_util import is_chat_allowed
from modules.ticket.util.feishu_log_pull_card_util import EXPIRE_MINUTES, build_log_pull_card
from modules.ticket.util.feishu_log_pull_util import LogPullInputError
from utils.log_util import logger


def prepare_request(message: LogPullMessage, intent: LogPullIntent, config: dict) -> tuple[int, dict] | None:
    """在独立工作线程校验本次申请，先提交快照再发卡，唯一键拦截多进程重放。"""
    with SessionLocal() as db:
        if PendingDao.by_message(db, message.message_id):
            return None
        if not PendingDao.authorized_user(db, message.operator):
            raise LogPullInputError("请先绑定飞书账号，并确认平台账号具有日志拉取新增权限。")
        preview = resolve_preview(db, message, intent, config)
        row = TicketFeishuLogPullPending(
            ticket_id=message.ticket_id,
            chat_id=message.chat_id,
            thread_id=message.thread_id,
            message_id=message.message_id,
            operator_open_id=message.operator,
            instruction=message.instruction,
            snapshot=PREVIEW_ADAPTER.dump_python(preview, mode="json"),
            expire_time=datetime.now() + timedelta(minutes=EXPIRE_MINUTES),
        )
        try:
            PendingDao.insert(db, row)
            pending_id = row.id
            db.commit()
        except IntegrityError:
            db.rollback()
            if PendingDao.by_message(db, message.message_id):
                return None
            raise
        return pending_id, build_log_pull_card(preview, pending_id)


def bind_card(pending_id: int, card_id: str) -> None:
    """独立提交卡片消息 ID，发送失败时使申请失效。"""
    with SessionLocal() as db:
        PendingDao.bind_card(db, pending_id, card_id)
        db.commit()


async def request_confirmation(message: LogPullMessage, intent: dict, config: dict) -> dict:
    """验证机器人交互能力，发送确认卡并绑定回调来源。"""
    if not config.get("messageSync", {}).get("cardActionEnabled"):
        raise LogPullInputError("请先开启评论同步中的「卡片快捷操作」，未确认不会拉取日志。")
    if not message.operator or not is_chat_allowed(config, message.chat_id):
        raise LogPullInputError("当前群未授权或缺少发起人身份，无法申请日志拉取。")
    try:
        parsed = LogPullIntent.model_validate(intent)
    except ValidationError as exc:
        raise LogPullInputError("无法可靠提取日志参数，请明确环境、商家、门店、机台和时间后重发。") from exc
    prepared = await asyncio.to_thread(prepare_request, message, parsed, config)
    if not prepared:
        logger.info(f"飞书拉日志忽略重复消息 message_id={message.message_id}")
        return {"action": "logpull_command", "skipped": "duplicate_message"}
    pending_id, card = prepared
    card_id = ""
    try:
        auth = {**(config.get("feishuAuth") or {}), **(config.get("groupPush") or {})}
        app_id, secret = await TicketSyncNotifyService.resolve_feishu_auth_async(auth)
        reply = await TicketSyncNotifyService.send_feishu_thread_reply_async(
            app_id=app_id,
            app_secret=secret,
            message_id=message.message_id,
            content="",
            card=card,
            reply_in_thread=True,
        )
        card_id = str(reply.get("messageId") or "").strip()
        if not card_id:
            raise LogPullInputError("确认卡发送失败，请重新申请。")
    finally:
        await asyncio.to_thread(bind_card, pending_id, card_id)
    logger.info(f"飞书拉日志等待用户确认 pending_id={pending_id}, ticket_id={message.ticket_id}")
    return {"action": "logpull_command", "pendingId": str(pending_id), "status": "pending"}
