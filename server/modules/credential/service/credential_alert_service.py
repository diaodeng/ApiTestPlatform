"""凭证通用提醒服务（临期提醒 + 刷新失败提醒）。

职责（凭证域通用能力，不绑定任何业务如后端日志探查）：
- 扫描凭证：按 `expire_time` 判定临期、按 `last_refresh_status=failed` 判定刷新失败；
- 配置：sys_config `credential.notify`（总开关/每类事件开关/提前量/推送渠道/模板/节流窗口）；
- 发送：复用工单域通用通知服务 `TicketSyncNotifyService.send_configured_notification_async`
  （pushIds 走推送配置管理中的渠道，sendMode 支持 push_config/feishu_app/hybrid）；
- 节流：同一凭证同一事件在节流窗口内只发一次，依据 `auth_credential_operation_log`
  （复用 `_log_auto_refresh_off_once` 的每日一条审计范式，operation_type=credential_alert）。

判定源说明：临期判定以 `expire_time` 字段为唯一来源（手动填写或回写链路维护）；
JWT 型凭证 exp 自动解析属后续增强，不在本服务范围。

线程模型：异步实现（AsyncSession），由定时任务直接 await 调用。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from string import Template
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.do.credential_do import AuthCredential, AuthCredentialOperationLog

# sys_config 配置键（前端凭证提醒配置卡读写同一键）
CREDENTIAL_NOTIFY_CONFIG_KEY = "credential.notify"

# 提醒事件的审计 operation_type（节流判定与审计追溯共用）
ALERT_OPERATION_TYPE = "credential_alert"

# 支持的提醒事件类型
ALERT_EVENT_EXPIRING = "expiring"      # 凭证临期
ALERT_EVENT_REFRESH_FAILED = "refresh_failed"  # 最近刷新失败

# 默认提醒配置（配置缺失字段时的兜底值）
DEFAULT_NOTIFY_CONFIG: dict[str, Any] = {
    "enabled": False,
    "expiringEnabled": True,
    "refreshFailedEnabled": True,
    "expiringAheadHours": 48,      # 临期提前量：expire_time 距 now 小于此值即提醒
    "throttleHours": 24,           # 节流窗口：同凭证同事件 N 小时内不重发
    "sendMode": "push_config",     # push_config / feishu_app / hybrid（与工单通知同语义）
    "pushIds": [],                 # 推送配置 ID 列表（推送配置管理中的数据选择）
    "appChatIds": [],              # 飞书应用直发群 chatId（sendMode 含 feishu_app 时生效）
    "appId": "",
    "appSecret": "",
    "messageTemplate": (
        "【凭证提醒】$event_label\n"
        "凭证：$credential_name\n"
        "事件：$event_detail\n"
        "时间：$now\n请及时到凭证管理处理。"
    ),
}

# 模板变量说明（前端配置卡展示）
TEMPLATE_VARIABLES = {
    "credential_name": "凭证名称",
    "credential_id": "凭证ID",
    "event_label": "事件标签（凭证临期 / 凭证刷新失败）",
    "event_detail": "事件详情（剩余小时数 / 刷新失败原因）",
    "expire_time": "凭证到期时间（临期事件才有值，否则为空串）",
    "remaining_hours": "距到期剩余小时数（临期事件才有值，整数）",
    "refresh_message": "最近刷新结果消息（失败事件才有值，否则为空串）",
    "last_refresh_time": "最近刷新时间（失败事件才有值，否则为空串）",
    "now": "当前时间",
}

# 事件标签
EVENT_LABELS = {
    ALERT_EVENT_EXPIRING: "凭证临期",
    ALERT_EVENT_REFRESH_FAILED: "凭证刷新失败",
}


class CredentialAlertService:
    """凭证通用提醒（扫描 → 节流判定 → 模板渲染 → 渠道发送 → 审计留痕）。"""

    # ---------- 配置 ----------

    @classmethod
    async def get_notify_config(cls, db: AsyncSession) -> dict[str, Any]:
        """读取提醒配置（缺失字段用默认值补齐；JSON 非法时返回默认配置）。"""
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        config_row = await TicketLogPullDao.get_config_row_async(db, CREDENTIAL_NOTIFY_CONFIG_KEY)
        raw = getattr(config_row, "config_value", None)
        config: dict[str, Any] = {}
        try:
            loaded = json.loads(raw) if raw else {}
            if isinstance(loaded, dict):
                config = loaded
        except (TypeError, json.JSONDecodeError):
            logger.warning(f"凭证提醒配置不是合法 JSON，使用默认配置: key={CREDENTIAL_NOTIFY_CONFIG_KEY}")
        merged = dict(DEFAULT_NOTIFY_CONFIG)
        merged.update(config)
        # pushIds/appChatIds 容错为列表
        if not isinstance(merged.get("pushIds"), list):
            merged["pushIds"] = []
        if not isinstance(merged.get("appChatIds"), list):
            merged["appChatIds"] = []
        return merged

    @classmethod
    async def save_notify_config(cls, db: AsyncSession, config: dict[str, Any], user_name: str) -> None:
        """校验并保存提醒配置。:raises ValueError: 校验失败原因。"""
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        if not isinstance(config, dict):
            raise ValueError("配置必须是 JSON 对象")
        ahead = config.get("expiringAheadHours", DEFAULT_NOTIFY_CONFIG["expiringAheadHours"])
        try:
            if not (1 <= int(ahead) <= 24 * 30):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("临期提前量必须是 1~720 之间的整数小时") from None
        throttle = config.get("throttleHours", DEFAULT_NOTIFY_CONFIG["throttleHours"])
        try:
            if not (1 <= int(throttle) <= 24 * 30):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("节流窗口必须是 1~720 之间的整数小时") from None
        # 开启时必须有可用渠道（sendMode 含 push_config 需要 pushIds；含 feishu_app 需要 chatIds+凭证）
        send_mode = str(config.get("sendMode") or "push_config")
        push_ids = config.get("pushIds") if isinstance(config.get("pushIds"), list) else []
        chat_ids = config.get("appChatIds") if isinstance(config.get("appChatIds"), list) else []
        if config.get("enabled"):
            if send_mode not in ("push_config", "feishu_app", "hybrid"):
                raise ValueError(f"不支持的发送方式: {send_mode}")
            need_push = send_mode in ("push_config", "hybrid")
            need_feishu = send_mode in ("feishu_app", "hybrid")
            if need_push and not push_ids:
                raise ValueError("发送方式包含推送配置渠道时，必须选择至少一个推送配置")
            if need_feishu and (not chat_ids or not str(config.get("appId") or "").strip()
                                or not str(config.get("appSecret") or "").strip()):
                raise ValueError("发送方式包含飞书应用直发时，必须填写群 chatId 与应用 appId/appSecret")
            if not str(config.get("messageTemplate") or "").strip():
                raise ValueError("提醒模板不能为空")
        await TicketLogPullDao.save_config_row_async(
            db,
            config_key=CREDENTIAL_NOTIFY_CONFIG_KEY,
            config_name="凭证提醒配置",
            config_value=json.dumps(config, ensure_ascii=False, indent=2),
            user_name=user_name,
            remark="凭证通用提醒（临期/刷新失败）：渠道、模板与节流配置",
        )

    # ---------- 扫描与发送 ----------

    @classmethod
    async def check_and_notify(cls, db: AsyncSession) -> dict[str, Any]:
        """定时任务入口：扫描全部凭证，按配置发送临期/刷新失败提醒。

        :return: 扫描摘要 {checked, expiringAlerts, refreshFailedAlerts, sent, throttled, sendFailed}
        """
        config = await cls.get_notify_config(db)
        summary = {
            "checked": 0, "expiringAlerts": 0, "refreshFailedAlerts": 0,
            "sent": 0, "throttled": 0, "sendFailed": 0,
        }
        if not config.get("enabled"):
            logger.info("凭证提醒未开启（credential.notify.enabled=false），跳过扫描")
            return summary
        now = datetime.now()
        credentials = await CredentialDao.list_credentials(db)
        for credential in credentials:
            summary["checked"] += 1
            for event, hit, detail_vars in cls._collect_alert_events(credential, config, now):
                if not hit:
                    continue
                if event == ALERT_EVENT_EXPIRING:
                    summary["expiringAlerts"] += 1
                else:
                    summary["refreshFailedAlerts"] += 1
                # 节流：同凭证同事件窗口内只发一次
                if await cls._throttled(db, credential, event, now, config):
                    summary["throttled"] += 1
                    continue
                content = cls._render_template(config, credential, event, detail_vars, now)
                send_result = await send_via_channels(db, config, content)
                if send_result.get("skipped"):
                    logger.warning(
                        f"凭证提醒发送被跳过: credential={credential.credential_name}, "
                        f"reason={send_result.get('skipReason')}"
                    )
                    summary["sendFailed"] += 1
                    continue
                sent_count = (
                    int(send_result.get("pushSuccessCount") or 0) + int(send_result.get("chatSuccessCount") or 0)
                )
                if sent_count > 0:
                    summary["sent"] += 1
                    await cls._record_alert_log(db, credential, event, content, now)
                else:
                    summary["sendFailed"] += 1
        logger.info(
            f"凭证提醒扫描完成 | checked={summary['checked']} | expiring={summary['expiringAlerts']} | "
            f"refreshFailed={summary['refreshFailedAlerts']} | sent={summary['sent']} | "
            f"throttled={summary['throttled']} | sendFailed={summary['sendFailed']}"
        )
        if db is not None:
            await db.commit()
        return summary

    @classmethod
    def _collect_alert_events(
        cls, credential: AuthCredential, config: dict[str, Any], now: datetime
    ) -> list[tuple[str, bool, dict[str, Any]]]:
        """收集单个凭证命中的提醒事件（返回 [(event, hit, 模板变量), ...]）。"""
        events: list[tuple[str, bool, dict[str, Any]]] = []
        expire_time = credential.expire_time
        remaining_hours: int | None = None
        expiring = False
        if expire_time:
            try:
                remaining_hours = int((expire_time - now).total_seconds() // 3600)
            except (TypeError, ValueError, OSError):
                remaining_hours = None
            ahead = int(config.get("expiringAheadHours") or 48)
            expiring = 0 <= (expire_time - now).total_seconds() <= ahead * 3600
        events.append((
            ALERT_EVENT_EXPIRING,
            bool(config.get("expiringEnabled", True)) and expiring,
            {
                "expire_time": str(expire_time) if expire_time else "",
                "remaining_hours": str(remaining_hours) if remaining_hours is not None else "",
                "event_detail": (
                    f"距到期仅剩约 {remaining_hours} 小时（到期时间 {expire_time}）"
                    if expiring and remaining_hours is not None else ""
                ),
            },
        ))
        refresh_failed = (
            bool(config.get("refreshFailedEnabled", True))
            and str(credential.last_refresh_status or "") == "failed"
        )
        events.append((
            ALERT_EVENT_REFRESH_FAILED,
            refresh_failed,
            {
                "refresh_message": str(credential.last_refresh_message or ""),
                "last_refresh_time": str(credential.last_refresh_time or ""),
                "event_detail": (
                    f"最近刷新失败（{credential.last_refresh_time or '时间未知'}）："
                    f"{credential.last_refresh_message or '原因未知'}"
                ),
            },
        ))
        return events

    @classmethod
    async def _throttled(
        cls, db: AsyncSession, credential: AuthCredential, event: str, now: datetime, config: dict[str, Any]
    ) -> bool:
        """节流判定：同凭证同事件在 throttleHours 窗口内已有成功提醒记录则跳过。"""
        window_start = now - timedelta(hours=int(config.get("throttleHours") or 24))
        stmt = select(AuthCredentialOperationLog.operation_id).where(
            AuthCredentialOperationLog.credential_id == credential.credential_id,
            AuthCredentialOperationLog.operation_type == ALERT_OPERATION_TYPE,
            AuthCredentialOperationLog.message.like(f"[{event}]%"),
            AuthCredentialOperationLog.create_time >= window_start,
        )
        recent = (await db.execute(stmt)).first()
        return recent is not None

    @classmethod
    def _render_template(
        cls, config: dict[str, Any], credential: AuthCredential, event: str, detail_vars: dict[str, Any], now: datetime
    ) -> str:
        """按模板渲染提醒正文（string.Template.safe_substitute，缺变量不炸）。"""
        template_text = str(config.get("messageTemplate") or "").strip() or DEFAULT_NOTIFY_CONFIG["messageTemplate"]
        variables = {
            "credential_name": credential.credential_name or "",
            "credential_id": str(credential.credential_id or ""),
            "event_label": EVENT_LABELS.get(event, event),
            "event_detail": str(detail_vars.get("event_detail") or ""),
            "expire_time": str(detail_vars.get("expire_time") or ""),
            "remaining_hours": str(detail_vars.get("remaining_hours") or ""),
            "refresh_message": str(detail_vars.get("refresh_message") or ""),
            "last_refresh_time": str(detail_vars.get("last_refresh_time") or ""),
            "now": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        return Template(template_text).safe_substitute(variables)

    @classmethod
    async def _record_alert_log(
        cls, db: AsyncSession, credential: AuthCredential, event: str, content: str, now: datetime
    ) -> None:
        """写提醒审计（message 前缀 [event] 供节流查询命中；同时是追溯依据）。"""
        await CredentialDao.add_operation_log(
            db,
            {
                "credential_id": credential.credential_id,
                "operation_type": ALERT_OPERATION_TYPE,
                "status": "success",
                "revision": credential.revision,
                # message 以 [event] 开头是节流查询的匹配约定（_throttled 的 like 前缀）
                "message": f"[{event}] {content[:800]}",
                "operator": "credential_scheduler",
            },
        )


async def send_via_channels(db: AsyncSession, config: dict[str, Any], content: str) -> dict[str, Any]:
    """渠道发送（复用工单域通用通知服务；独立函数便于测试打桩与依赖方向清晰）。"""
    from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

    return await TicketSyncNotifyService.send_configured_notification_async(db, config=config, content=content)
