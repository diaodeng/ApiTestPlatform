"""服务端异常告警服务。

职责（监控域核心编排，采集点只落库，本服务负责"判定+发送"）：
- 扫描异常事件表中自上次告警后新增发生的指纹；
- 按 sys_config 配置判定：总开关（默认关闭）/ 黑白名单过滤 / 去重窗口 / 告警时段（静默时段不发送）；
- 发送：复用工单域通用通知服务 `TicketSyncNotifyService`（pushIds 推送配置 + 飞书应用直发群，
  文本正文 + 飞书卡片双通道）；电话加急走飞书 urgent_phone API（复用 token/request 封装）；
- 发送成功后回写 last_alert_at / alert_count；发送失败不回写，下轮自动重试（自愈）。

防自激约定：
- 本服务所有内部异常只落日志，绝不调用告警链路发"告警服务自身故障"；
- 告警链路自身的异常事件（module=exception_alert）在扫描时固定跳过，防止死循环。
"""

from __future__ import annotations

import json
from datetime import datetime
from datetime import time as datetime_time
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.monitor.entity.do.exception_event_do import ExceptionEvent

# sys_config 配置键（监控域独立键，与凭证提醒 credential.notify 同范式）
EXCEPTION_ALERT_CONFIG_KEY = "system.exceptionAlert"

# 告警链路自身的 module 标识：扫描时固定跳过，防止"告警故障→发告警→再故障"死循环
ALERT_SELF_MODULE = "exception_alert"

# 默认告警配置（配置缺失字段时的兜底值；默认关闭，需用户显式开启）
DEFAULT_ALERT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "filterMode": "blacklist",      # blacklist=全告警但排除; whitelist=只有列出的才告警
    "errorTypeBlacklist": [],       # 异常类型黑名单（精确匹配 error_type）
    "errorTypeWhitelist": [],       # 异常类型白名单（filterMode=whitelist 时生效）
    "moduleBlacklist": [],          # 模块黑名单（前缀匹配 module）
    "dedupWindowMinutes": 30,       # 去重窗口：同指纹 N 分钟内不重复发送
    "alertStartHour": 0,            # 告警时段开始小时（0-23，含）
    "alertEndHour": 24,             # 告警时段结束小时（1-24，不含，24=次日0点即全天）
    "sendMode": "push_config",      # push_config / feishu_app / hybrid（与工单通知同语义）
    "pushIds": [],                  # 推送配置 ID 列表
    "appChatIds": [],               # 飞书应用直发群 chatId
    "appId": "",
    "appSecret": "",
    # 电话加急：发送群卡片成功后对指定 open_ids 发 urgent_phone；次数阈值=0 表示不启用
    "phoneUrgent": {
        "enabled": False,
        "openIds": [],
        "occurThreshold": 1,        # 指纹累计发生次数达到该值才电话加急
    },
}


class ExceptionAlertService:
    """服务端异常告警（扫描 → 过滤/去重/时段判定 → 渲染 → 渠道发送 → 回写留痕）。"""

    # ---------- 配置 ----------

    @classmethod
    async def get_alert_config(cls, db: AsyncSession) -> dict[str, Any]:
        """读取告警配置（缺失字段用默认值补齐；JSON 非法时返回默认配置）。

        实现过程：复用 TicketLogPullDao.get_config_row_async 读 sys_config，
        JSON 解析失败回退默认配置（告警默认关闭，误配置不导致误发）。

        :param db: 异步数据库会话。
        :return: 合并默认值后的配置字典。
        """
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        config_row = await TicketLogPullDao.get_config_row_async(db, EXCEPTION_ALERT_CONFIG_KEY)
        raw = getattr(config_row, "config_value", None)
        config: dict[str, Any] = {}
        try:
            loaded = json.loads(raw) if raw else {}
            if isinstance(loaded, dict):
                config = loaded
        except (TypeError, json.JSONDecodeError):
            logger.warning(f"异常告警配置不是合法 JSON，使用默认配置: key={EXCEPTION_ALERT_CONFIG_KEY}")
        merged = dict(DEFAULT_ALERT_CONFIG)
        merged.update(config)
        phone = merged.get("phoneUrgent")
        if not isinstance(phone, dict):
            merged["phoneUrgent"] = dict(DEFAULT_ALERT_CONFIG["phoneUrgent"])
        # 列表字段容错
        for list_key in ("pushIds", "appChatIds", "errorTypeBlacklist", "errorTypeWhitelist", "moduleBlacklist"):
            if not isinstance(merged.get(list_key), list):
                merged[list_key] = []
        return merged

    @classmethod
    async def save_alert_config(cls, db: AsyncSession, config: dict[str, Any], user_name: str) -> None:
        """校验并保存告警配置（可视化配置卡专用，凭证提醒 save_notify_config 同范式）。

        校验规则：
        - 开启时渠道必须可用：sendMode 含 push_config 需要 pushIds；含 feishu_app 需要
          appChatIds + appId/appSecret（appSecret 空值沿用原配置防误清空，由 controller 处理）；
        - 去重窗口 1~1440 分钟；告警时段 0~23 / 1~24 且 start < end（start>=end 属配置错误，
          服务端拒绝而不是回退全天，避免用户误以为配置生效）；
        - 电话加急开启时必须有 openIds + 飞书凭证 + 群 chatId。

        :param db: 异步数据库会话。
        :param config: 待保存的配置字典。
        :param user_name: 操作用户名（审计留痕）。
        :raises ValueError: 校验失败原因。
        """
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        if not isinstance(config, dict):
            raise ValueError("配置必须是 JSON 对象")
        dedup = config.get("dedupWindowMinutes", DEFAULT_ALERT_CONFIG["dedupWindowMinutes"])
        try:
            if not (1 <= int(dedup) <= 1440):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("去重窗口必须是 1~1440 之间的整数分钟") from None
        start = config.get("alertStartHour", DEFAULT_ALERT_CONFIG["alertStartHour"])
        end = config.get("alertEndHour", DEFAULT_ALERT_CONFIG["alertEndHour"])
        try:
            start_val = int(start)
            end_val = int(end)
        except (TypeError, ValueError):
            raise ValueError("告警时段必须是整数小时") from None
        if not (0 <= start_val <= 23 and 1 <= end_val <= 24):
            raise ValueError("告警时段开始须为 0~23、结束须为 1~24 之间的整数小时")
        if start_val >= end_val:
            raise ValueError("告警时段开始小时必须小于结束小时（如 9~18 表示 9 点到 18 点前告警）")
        phone = config.get("phoneUrgent")
        if phone is not None and not isinstance(phone, dict):
            raise ValueError("phoneUrgent 必须是 JSON 对象")
        phone = phone or {}
        threshold = phone.get("occurThreshold", DEFAULT_ALERT_CONFIG["phoneUrgent"]["occurThreshold"])
        try:
            if not (1 <= int(threshold) <= 100000):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("电话加急阈值必须是 1~100000 之间的整数次数") from None
        send_mode = str(config.get("sendMode") or "push_config")
        push_ids = config.get("pushIds") if isinstance(config.get("pushIds"), list) else []
        chat_ids = config.get("appChatIds") if isinstance(config.get("appChatIds"), list) else []
        phone_open_ids = phone.get("openIds") if isinstance(phone.get("openIds"), list) else []
        if config.get("enabled"):
            if send_mode not in ("push_config", "feishu_app", "hybrid"):
                raise ValueError(f"不支持的发送方式: {send_mode}")
            need_push = send_mode in ("push_config", "hybrid")
            need_feishu = send_mode in ("feishu_app", "hybrid")
            if need_push and not push_ids:
                raise ValueError("发送方式包含推送配置渠道时，必须选择至少一个推送配置")
            if need_feishu and (not chat_ids or not str(config.get("appId") or "").strip()):
                raise ValueError("发送方式包含飞书应用直发时，必须填写群 chatId 与应用 appId")
            if phone.get("enabled"):
                if not phone_open_ids:
                    raise ValueError("启用电话加急时必须配置目标人员 openId 列表")
                if not need_feishu:
                    raise ValueError("电话加急依赖飞书应用渠道，发送方式必须包含飞书应用直发")
                if not str(config.get("appId") or "").strip() or not str(config.get("appSecret") or "").strip():
                    raise ValueError("启用电话加急时必须填写飞书应用 appId/appSecret")
        await TicketLogPullDao.save_config_row_async(
            db,
            config_key=EXCEPTION_ALERT_CONFIG_KEY,
            config_name="服务端异常告警配置",
            config_value=json.dumps(config, ensure_ascii=False, indent=2),
            user_name=user_name,
            remark="服务端异常监控告警：总开关/黑白名单/去重窗口/告警时段/渠道/电话加急",
        )

    # ---------- 扫描入口 ----------

    @classmethod
    async def scan_and_alert(cls, db: AsyncSession) -> dict[str, Any]:
        """定时任务入口：扫描待告警指纹，按配置发送。

        判定顺序（任一不过即跳过该指纹）：
        1. 总开关关闭 → 整轮直接返回；
        2. 自身链路指纹（module=exception_alert）固定跳过（防自激）；
        3. 黑白名单过滤；
        4. 去重窗口：last_alert_at 在窗口内 → 只累计不发送；
        5. 告警时段：当前小时不在 [alertStartHour, alertEndHour) → 静默跳过
           （事件保留，窗口过后下轮发送时统计里带上静默期累计）；
        6. last_seen_at <= last_alert_at（上次告警后无新增发生）→ 跳过。

        :param db: 异步数据库会话。
        :return: 扫描摘要 {scanned, sent, deduped, silent, filtered, phoneUrgent, sendFailed}。
        """
        summary = {
            "scanned": 0, "sent": 0, "deduped": 0,
            "silent": 0, "filtered": 0, "phoneUrgent": 0, "sendFailed": 0,
        }
        config = await cls.get_alert_config(db)
        if not config.get("enabled"):
            logger.info("异常告警未开启（system.exceptionAlert.enabled=false），跳过扫描")
            return summary
        now = datetime.now()
        if not cls._in_alert_window(now, config):
            logger.info(
                f"当前不在告警时段内[{config.get('alertStartHour')}~{config.get('alertEndHour')}]，"
                f"本轮静默跳过（事件保留待时段恢复后发送）"
            )
            return summary

        events = (await db.execute(select(ExceptionEvent))).scalars().all()
        dedup_minutes = cls._safe_int(config.get("dedupWindowMinutes"), 30)
        for event in events:
            summary["scanned"] += 1
            # 防自激：告警链路自身故障不发告警
            if str(event.module or "") == ALERT_SELF_MODULE:
                continue
            # 黑白名单过滤
            if not cls._match_filter(event, config):
                summary["filtered"] += 1
                continue
            # 上次告警后无新增发生 → 跳过
            if event.last_alert_at and event.last_seen_at <= event.last_alert_at:
                continue
            # 去重窗口：窗口内只累计不发送（事件保留，窗口过后统一发送并带统计）
            if event.last_alert_at and (now - event.last_alert_at).total_seconds() < dedup_minutes * 60:
                summary["deduped"] += 1
                continue
            # 首次发生即告警（last_alert_at 为空直接进入发送）
            sent = await cls._send_alert_for_event(db, event, config, now, dedup_minutes)
            if sent:
                summary["sent"] += 1
                if sent.get("phoneUrgent"):
                    summary["phoneUrgent"] += 1
            elif sent is not None:
                summary["sendFailed"] += 1
        try:
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.warning(f"异常告警扫描回写提交失败（下轮重试）: error={exc}")
        if summary["scanned"]:
            logger.info(f"异常告警扫描完成 | {summary}")
        return summary

    # ---------- 判定规则 ----------

    @classmethod
    def _in_alert_window(cls, now: datetime, config: dict[str, Any]) -> bool:
        """判断当前时间是否在告警时段内。

        实现过程：alertStartHour/alertEndHour 为小时数（end=24 表示到次日 0 点即全天），
        采用 [start, end) 左闭右开区间；start>=end 视为配置错误回退全天告警。

        :param now: 当前时间。
        :param config: 告警配置。
        :return: 是否在告警时段内。
        """
        start = cls._safe_int(config.get("alertStartHour"), 0)
        end = cls._safe_int(config.get("alertEndHour"), 24)
        start = min(max(start, 0), 23)
        end = min(max(end, 1), 24)
        if start >= end:
            return True
        hour = now.time().replace(minute=0, second=0, microsecond=0)
        lower = datetime_time(start, 0)
        upper = datetime_time(end % 24, 0)
        if end == 24:
            return now.time() >= lower
        return lower <= hour < upper

    @classmethod
    def _match_filter(cls, event: ExceptionEvent, config: dict[str, Any]) -> bool:
        """按黑白名单配置判定事件是否需要告警。

        实现过程：
        - blacklist 模式：error_type 命中黑名单或 module 前缀命中模块黑名单 → 不告警；
        - whitelist 模式：error_type 命中白名单才告警（模块黑名单仍然生效，双保险）；
        - 空黑名单=不排除任何；空白名单=whitelist 模式下全部不告警（显式配置才发）。

        :param event: 异常事件实体。
        :param config: 告警配置。
        :return: 是否需要告警。
        """
        error_type = str(event.error_type or "")
        module = str(event.module or "")
        type_blacklist = [str(item) for item in (config.get("errorTypeBlacklist") or [])]
        module_blacklist = [str(item) for item in (config.get("moduleBlacklist") or [])]
        type_whitelist = [str(item) for item in (config.get("errorTypeWhitelist") or [])]
        if any(module.startswith(prefix) for prefix in module_blacklist if prefix):
            return False
        filter_mode = str(config.get("filterMode") or "blacklist")
        if filter_mode == "whitelist":
            return error_type in type_whitelist
        return error_type not in type_blacklist

    # ---------- 渲染与发送 ----------

    @classmethod
    async def _send_alert_for_event(
        cls,
        db: AsyncSession,
        event: ExceptionEvent,
        config: dict[str, Any],
        now: datetime,
        dedup_minutes: int,
    ) -> dict[str, Any] | None:
        """渲染并发送单个指纹的告警，成功后回写事件留痕字段。

        实现过程：
        1. 统计窗口内发生次数（occur_count 中上次告警之后的增量口径：
          若无 last_alert_at 取首次发生到现在的全部次数）；
        2. 渲染文本正文与飞书卡片，调 send_configured_notification_async 发送；
        3. 发送成功（skipped=False 且至少一个渠道成功）→ 回写 last_alert_at/alert_count
          并按阈值触发电话加急；发送失败 → 不回写，下轮自动重试；
        4. 本方法自身异常全部吞掉（返回 None），不影响扫描主循环。

        :param db: 异步数据库会话。
        :param event: 异常事件实体。
        :param config: 告警配置。
        :param now: 当前时间。
        :param dedup_minutes: 去重窗口分钟数。
        :return: {"phoneUrgent": bool}；发送失败返回 None；内部异常返回 None。
        """
        try:
            # 统计口径说明：occur_count 是指纹维度的单调累计值，无法精确拆分"上次告警后新增"，
            # 因此告警正文统一展示累计发生次数（可靠且无歧义），配合首次/最近发生时间判断活跃度。
            recent_count = int(event.occur_count or 0)
            content = cls._render_text(event, config, now, dedup_minutes, recent_count)
            card = cls._render_card(event, config, now, dedup_minutes, recent_count)
            send_result = await cls._send_via_channels(db, config, content, card)
            if not send_result or send_result.get("skipped"):
                logger.warning(
                    f"异常告警发送被跳过 | fingerprint={event.fingerprint[:12]} | "
                    f"reason={(send_result or {}).get('skipReason')}"
                )
                return None
            success_count = int(send_result.get("pushSuccessCount") or 0) + int(
                send_result.get("chatSuccessCount") or 0
            )
            if success_count <= 0:
                return None
            event.last_alert_at = now
            event.alert_count = int(event.alert_count or 0) + 1
            event.update_time = now
            phone_triggered = await cls._try_phone_urgent(db, event, config, now)
            logger.info(
                f"异常告警已发送 | module={event.module} | error_type={event.error_type} | "
                f"occur={recent_count} | phoneUrgent={phone_triggered}"
            )
            return {"phoneUrgent": phone_triggered}
        except Exception as exc:
            # 发送/回写失败不回写 last_alert_at，下轮扫描自动重试（自愈）
            logger.warning(f"异常告警发送失败（下轮重试）| fingerprint={event.fingerprint[:12]} | error={exc}")
            return None

    @classmethod
    def _render_text(
        cls, event: ExceptionEvent, config: dict[str, Any], now: datetime, dedup_minutes: int, occur_count: int
    ) -> str:
        """渲染告警文本正文。

        :param event: 异常事件实体。
        :param config: 告警配置（此处未用模板化，正文固定结构，字段见实现）。
        :param now: 当前时间。
        :param dedup_minutes: 去重窗口分钟数。
        :param occur_count: 累计发生次数。
        :return: 文本正文。
        """
        lines = [
            "【服务端异常告警】",
            f"异常类型：{event.error_type}",
            f"来源模块：{event.module}",
            f"累计发生：{occur_count} 次",
            f"首次发生：{cls._fmt_time(event.first_seen_at)}",
            f"最近发生：{cls._fmt_time(event.last_seen_at)}",
            f"去重窗口：{dedup_minutes} 分钟内同指纹不重复告警",
            f"追踪ID：{event.last_trace_id or event.first_trace_id or '无'}",
        ]
        if config.get("filterMode") == "whitelist":
            lines.append("过滤模式：白名单（仅配置的异常类型会告警）")
        message_line = str(event.sample_message or "").strip().splitlines()
        if message_line:
            lines.append(f"消息样例：{message_line[0][:300]}")
        return "\n".join(lines)

    @classmethod
    def _render_card(
        cls, event: ExceptionEvent, config: dict[str, Any], now: datetime, dedup_minutes: int, occur_count: int
    ) -> dict[str, Any]:
        """渲染飞书交互卡片（卡片 2.0 schema，禁用已弃用的 note/action 标签）。

        :param event: 异常事件实体。
        :param config: 告警配置。
        :param now: 当前时间。
        :param dedup_minutes: 去重窗口分钟数。
        :param occur_count: 累计发生次数。
        :return: 飞书卡片 dict。
        """
        stack_head = str(event.sample_stack or "").strip().splitlines()
        stack_preview = "\n".join(stack_head[-6:])[:800] if stack_head else "（无堆栈）"
        elements = [
            {"tag": "markdown", "content": (
                f"**异常类型：** {event.error_type}\n"
                f"**来源模块：** {event.module}\n"
                f"**累计发生：** {occur_count} 次\n"
                f"**首次发生：** {cls._fmt_time(event.first_seen_at)}\n"
                f"**最近发生：** {cls._fmt_time(event.last_seen_at)}\n"
                f"**去重窗口：** {dedup_minutes} 分钟\n"
                f"**追踪ID：** {event.last_trace_id or event.first_trace_id or '无'}"
            )},
            {"tag": "hr"},
            {"tag": "markdown", "content": f"**消息样例：**\n{str(event.sample_message or '')[:300]}"},
            {"tag": "markdown", "content": f"**堆栈尾部预览：**\n```\n{stack_preview}\n```"},
        ]
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": "🔴 服务端异常告警"},
                "template": "red",
            },
            "body": {"elements": elements},
        }

    @classmethod
    async def _send_via_channels(
        cls, db: AsyncSession, config: dict[str, Any], content: str, card: dict[str, Any]
    ) -> dict[str, Any] | None:
        """按配置渠道发送（复用工单域通用通知服务；独立方法便于测试打桩）。

        :param db: 异步数据库会话。
        :param config: 告警配置（sendMode/pushIds/appChatIds/appId/appSecret）。
        :param content: 文本正文。
        :param card: 飞书卡片。
        :return: 渠道发送结果摘要；异常时返回 None。
        """
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        return await TicketSyncNotifyService.send_configured_notification_async(
            db, config=config, content=content, feishu_card=card
        )

    # ---------- 电话加急 ----------

    @classmethod
    async def _try_phone_urgent(
        cls, db: AsyncSession, event: ExceptionEvent, config: dict[str, Any], now: datetime
    ) -> bool:
        """按阈值对指定人员发起飞书电话加急。

        实现过程：
        1. phoneUrgent.enabled=false 或 occurThreshold 未达 → 跳过；
        2. 电话加急需要 message_id，而 send_configured_notification_async 不返回 message_id，
          因此加急单独重发一条轻量文本到第一个群拿 message_id，再调 urgent_phone API；
        3. 加急失败只 warning（群卡片已送达，电话属增强触达）。

        :param db: 异步数据库会话。
        :param event: 异常事件实体。
        :param config: 告警配置。
        :param now: 当前时间。
        :return: 是否触发了电话加急。
        """
        try:
            phone_config = config.get("phoneUrgent") or {}
            if not phone_config.get("enabled"):
                return False
            threshold = cls._safe_int(phone_config.get("occurThreshold"), 1)
            if int(event.occur_count or 0) < threshold:
                logger.info(
                    f"电话加急未达阈值跳过 | occur={event.occur_count} | threshold={threshold} | "
                    f"fingerprint={event.fingerprint[:12]}"
                )
                return False
            open_ids = [str(item).strip() for item in (phone_config.get("openIds") or []) if str(item).strip()]
            chat_ids = [str(item).strip() for item in (config.get("appChatIds") or []) if str(item).strip()]
            if not open_ids or not chat_ids:
                logger.warning("电话加急缺少 openIds 或 appChatIds 配置，跳过")
                return False
            from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

            app_id = str(config.get("appId") or "")
            app_secret = str(config.get("appSecret") or "")
            if not app_id or not app_secret:
                logger.warning("电话加急缺少飞书应用凭证（appId/appSecret），跳过")
                return False
            urgent_text = (
                f"【异常告警-电话加急】{event.error_type}\n"
                f"模块：{event.module}\n累计发生：{event.occur_count} 次\n"
                f"追踪ID：{event.last_trace_id or event.first_trace_id or '无'}"
            )
            details = TicketSyncNotifyService._send_feishu_text_messages_with_details(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type="chat_id",
                receive_ids=chat_ids[:1],
                content=urgent_text,
            )
            if not details:
                logger.warning("电话加急前导消息发送失败（无 message_id），跳过")
                return False
            token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            triggered = False
            for open_id in open_ids:
                for message_id in (details[0].get("messageId"),):
                    try:
                        await TicketSyncNotifyService._request_feishu_json_async(
                            method="PUT",
                            url=f"{TicketSyncNotifyService.FEISHU_BASE_URL}/im/v1/messages/{message_id}/urgent_phone",
                            tenant_access_token=token,
                            params={"user_id_type": "open_id"},
                            json_body={"user_ids": [open_id]},
                        )
                        triggered = True
                        logger.info(f"电话加急已发起 | open_id={open_id} | fingerprint={event.fingerprint[:12]}")
                    except Exception as exc:
                        logger.warning(f"电话加急发起失败 | open_id={open_id} | error={exc}")
            return triggered
        except Exception as exc:
            logger.warning(f"电话加急流程异常（不影响群告警）| fingerprint={event.fingerprint[:12]} | error={exc}")
            return False

    # ---------- util ----------

    @classmethod
    def _safe_int(cls, value: Any, default: int) -> int:
        """安全转 int（非法值回退默认）。"""
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @classmethod
    def _fmt_time(cls, value: Any) -> str:
        """时间字段统一展示格式（None 安全）。"""
        if not value:
            return "未知"
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return str(value)
