"""飞书确认及取消回调，执行时仅使用服务端已展示的快照。"""

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from modules.ticket.dao.ticket_feishu_log_pull_pending_dao import TicketFeishuLogPullPendingDao as PendingDao
from modules.ticket.entity.do.ticket_feishu_log_pull_pending_do import TicketFeishuLogPullPending
from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import PREVIEW_ADAPTER, LogPullPreview
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel
from modules.ticket.service.collaboration.ticket_feishu_log_pull_resolve_service import resolve_target
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.util.feishu_log_pull_card_util import build_log_pull_card
from modules.ticket.util.feishu_log_pull_util import LogPullInputError, split_days
from utils.log_util import logger


def build_payloads(row: TicketFeishuLogPullPending, preview: LogPullPreview) -> list[TicketLogPullCreateModel]:
    """从零构建 POS 日志任务，禁止继承旧路径、数据类型、时间点和自动分析开关。"""
    snapshot = {"feishuLogPull": {"messageId": row.message_id, "chatId": row.chat_id, "pendingId": str(row.id)}}
    if preview.resume:
        snapshot["_pendingResumeCommand"] = {"instruction": row.instruction}
    return [
        TicketLogPullCreateModel(
            ticketId=row.ticket_id,
            environment=preview.target.environment,
            vendorId=int(preview.target.vendor),
            storeId=preview.target.org_no,
            posNo=preview.pos_no,
            commandDataType=1,
            modifyTime=start.date(),
            logBeginTime=start,
            logEndTime=end,
            autoAiEnabled=preview.resume,
            aiAgentCode=preview.agent,
            aiProviderCode=preview.provider,
            automationSnapshot=snapshot,
        )
        for start, end in split_days(preview.begin, preview.end)
    ]


def submit_request(db, row: TicketFeishuLogPullPending, preview: LogPullPreview, config: dict) -> str:
    """确认时复核权限、路由、编号映射和活动任务，变化时要求重新申请。"""
    settings = config.get("messageSync") or {}
    allowed = settings.get("allowedChatIds") or []
    if not settings.get("enabled") or not settings.get("aiCommandEnabled") or (allowed and row.chat_id not in allowed):
        raise LogPullInputError("指令已关闭或群授权已变更，请重新申请。")
    user = PendingDao.authorized_user(db, row.operator_open_id)
    if not user:
        raise LogPullInputError("当前账号没有拉取权限，请检查账号绑定和权限。")
    target = preview.target
    code = target.org_no if target.by_org else target.sap_org_no
    if resolve_target(db, target.environment, target.vendor, code, target.by_org) != target:
        raise LogPullInputError("门店或环境配置已变更，请重新申请并核对。")
    payloads = build_payloads(row, preview)
    if any(PendingDao.has_active(db, payload, TicketLogPullService.ACTIVE_STATUSES) for payload in payloads):
        raise LogPullInputError("相同参数的日志正在拉取，请勿重复申请。")
    current = CurrentUserModel(
        permissions=["ticket:logpull:add"],
        roles=[],
        user=UserInfoModel(userId=user.user_id, userName=user.user_name, nickName=user.nick_name),
    )
    # 先持久化领取状态。创建服务内部会提交事务，失败后不能自动重放已提交的任务。
    db.commit()
    for payload in payloads:
        result = TicketLogPullService.create_log_pull_services(
            db, row.ticket_id, payload, current, pull_source="manual", pull_source_scene="feishu_command"
        )
        if not result.is_success:
            raise LogPullInputError("创建任务失败，请检查工单及拉取配置。")
        row.record_ids = [*row.record_ids, str(result.result["id"])]
        db.commit()
    row.status = "submitted"
    return f"已提交日志拉取，记录 ID 为 {'、'.join(row.record_ids)}。"


def handle_log_pull_action(config: dict, value: dict, chat: str, card: str, operator: str) -> dict:
    """校验来源，原子领取待确认记录并返回无按钮的结果卡。"""
    raw_id = str(value.get("pendingId") or "")
    op = value.get("op")
    if (
        not raw_id.isascii()
        or not raw_id.isdigit()
        or len(raw_id) > 19
        or int(raw_id) > 2**63 - 1
        or op not in ("confirm", "cancel")
        or not all((operator, chat, card))
    ):
        logger.warning("飞书拉日志回调缺少合法身份或操作")
        return {"toast": {"type": "error", "content": "操作或卡片参数无效"}}
    pending_id = int(raw_id)
    with SessionLocal() as db:
        row = PendingDao.claim(db, pending_id, chat, operator, card, "cancelled" if op == "cancel" else "confirmed")
        if not row:
            logger.info(f"飞书拉日志拒绝回调，申请已处理、过期或来源不符 pending_id={pending_id}")
            return {"toast": {"type": "info", "content": "仅原发起人可操作，申请可能已处理或过期"}}
        preview = PREVIEW_ADAPTER.validate_python(row.snapshot)
        message, level = "已取消本次日志拉取。", "info"
        if op == "confirm":
            try:
                message = submit_request(db, row, preview, config)
                level = "success"
            except LogPullInputError as exc:
                message, level = str(exc), "error"
                row.status = "failed"
            except Exception:
                db.rollback()
                logger.exception(f"飞书日志任务提交异常 pending_id={pending_id}")
                message, level = "提交异常，请先在日志拉取管理核实任务状态。", "error"
                row.status = "failed"
            if level == "error" and row.record_ids:
                message += f" 已提交的记录为 {'、'.join(row.record_ids)}。"
        logger.info(f"飞书拉日志回调 pending_id={pending_id}, status={row.status}, result={message}")
        db.commit()
        return {
            "toast": {"type": level, "content": message},
            "card": {"type": "raw", "data": build_log_pull_card(preview, pending_id, message)},
        }
