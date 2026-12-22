"""飞书拉日志参数补全与配置核验。"""

import re

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_feishu_log_pull_pending_dao import TicketFeishuLogPullPendingDao as PendingDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import (
    LogPullIntent,
    LogPullMessage,
    LogPullPreview,
    LogPullTarget,
    LogPullWords,
)
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.util.feishu_log_pull_util import LogPullInputError, resolve_period, split_days, verify_words


def environment_names(value: str) -> set[str]:
    """精确匹配环境编码或展示名，通用同义词仅用于筛选已配置的环境。"""
    key = value.strip().casefold().removesuffix("环境")
    for synonyms in ({"生产", "正式", "线上", "prod", "production"}, {"测试", "test", "uat"}):
        if key in synonyms:
            return synonyms
    return {key}


def resolve_target(db: Session, environment: str, vendor: str, code: str, by_org: bool) -> LogPullTarget:
    """商家、分组、子环境和门店必须共同确定唯一的实际提交目标。"""
    options = TicketLogPullService.get_vendor_store_options_services(db)
    vendors = [v for v in options.vendors if vendor == v.vender_no or vendor.casefold() == v.vendor_name.casefold()]
    if len(vendors) != 1 or not vendors[0].vender_no.isdecimal():
        raise LogPullInputError("商家未配置或名称不唯一，请提供准确的商家编号。")
    merchant = vendors[0]
    group, _, item = environment.partition(":")
    groups = [g for g in options.environments if group.casefold() in (g.key.casefold(), g.label.casefold())]
    if not groups:
        names = environment_names(group)
        groups = [g for g in options.environments if names & (environment_names(g.key) | environment_names(g.label))]
    if len(groups) != 1:
        raise LogPullInputError("环境未配置或不唯一，请提供准确的环境分组编码。")
    candidates = TicketLogPullService.resolve_env_item_services(db, groups[0].key, merchant.vender_no)
    if item:
        candidates = [c for c in candidates if item.casefold() in (c.item_key.casefold(), c.item_label.casefold())]
    if not candidates:
        raise LogPullInputError("商家与环境不匹配，请检查环境和商家。")
    if len(candidates) != 1:
        choices = "、".join(f"{c.group_key}:{c.item_key}" for c in candidates[:8])
        raise LogPullInputError(f"商家对应多个子环境，请指定其中一个（{choices}）。")
    route = candidates[0]
    stores = PendingDao.stores(db, route.group_key, merchant.vender_no, code, by_org)
    if not stores:
        field = "org_no" if by_org else "sap_org_no"
        raise LogPullInputError(f"当前环境和商家下未找到 {field} 为 {code} 的门店，请核对后重发。")
    if any(not (s.org_no or "").strip() for s in stores):
        raise LogPullInputError("门店配置缺少 org_no，请先维护配置。")
    if len(stores) != 1:
        choices = "、".join(f"{s.org_name or '未命名'}（org_no={s.org_no}，SAP={s.sap_org_no}）" for s in stores[:5])
        raise LogPullInputError(f"匹配多个门店，请明确指定唯一编号后重发。候选有 {choices}")
    store = stores[0]
    return LogPullTarget(
        f"{route.group_key}:{route.item_key}",
        f"{route.group_label} / {route.item_label}",
        merchant.vender_no,
        merchant.vendor_name,
        store.org_no.strip(),
        (store.sap_org_no or "").strip(),
        store.org_name or "",
        by_org,
    )


def resolve_preview(db: Session, message: LogPullMessage, intent: LogPullIntent, config: dict) -> LogPullPreview:
    """用户明示优先，只从本单的结构化提示、工单原文和成功记录补足缺项。"""
    words = intent.log_pull
    by_org = verify_words(words, message.instruction)
    ticket = history = None
    hints = {}
    ai = {}
    context = LogPullWords()
    context_org = False
    if message.ticket_id:
        ticket = TicketDao.get_ticket_by_id_sync(db, message.ticket_id)
        if not ticket:
            raise LogPullInputError("关联工单已不存在，请重新发起。")
        extra = ticket.extra_data or {}
        hints = extra.get("log_pull_hints") or extra.get("logPullHints") or {}
        if not isinstance(hints, dict):
            hints = {}
        extraction = extra.get("ai_sync_extract") or {}
        if isinstance(extraction, dict):
            meta = extraction.get("meta") or {}
            result = extraction.get("result")
            if isinstance(result, dict) and meta.get("success") is not False and not meta.get("error"):
                ai = result
        history = TicketLogPullDao.get_latest_success_record_by_ticket_id(db, message.ticket_id)
        if intent.ticket_log_pull and not all(
            (words.environment, words.vendor, words.store_code, words.pos_no, words.date_text)
        ):
            context = intent.ticket_log_pull
            original = "\n".join([ticket.title or "", ticket.description or "", ticket.merchant_name or ""])
            context_org = verify_words(context, original)
    elif intent.resume:
        raise LogPullInputError("未关联工单，无法续析。请在工单话题发起，或只申请拉取日志。")

    supplemented = []
    missing = []

    def choose(label: str, explicit: str | None, hint=None, extracted=None, previous=None) -> str:
        """记录补全字段的来源，显式错误值交给校验，不用其他来源替代。"""
        if explicit:
            return explicit
        for value, origin in ((hint, "工单字段"), (extracted, "工单原文"), (previous, "本单成功记录")):
            if value is not None and str(value).strip():
                supplemented.append(f"{label}（{origin}）")
                return str(value).strip()
        missing.append(label)
        return ""

    environment = choose(
        "环境",
        words.environment,
        hints.get("environment") or ai.get("environment"),
        context.environment,
        history and history.environment,
    )
    vendor = choose(
        "商家",
        words.vendor,
        hints.get("vendorId") or hints.get("vendor_id") or ai.get("vendorId"),
        context.vendor or (ticket and ticket.merchant_name),
        history and history.vendor_id,
    )
    # 门店配置保存的 storeId 及历史拉取记录已在 org_no 空间，用户给出的编号另行判断。
    internal = hints.get("storeId") or hints.get("store_id")
    source = hints.get("sourceStoreCode") or hints.get("source_store_code") or ai.get("store")
    code = choose("门店", words.store_code, internal or source, context.store_code, history and history.store_id)
    if not words.store_code:
        by_org = bool(internal) if internal or source else (context_org if context.store_code else True)
    pos = choose(
        "机台",
        words.pos_no,
        hints.get("posNo") or hints.get("scoNo") or hints.get("pos_no") or ai.get("posNo") or ai.get("scoNo"),
        context.pos_no,
        history and history.pos_no,
    )
    content = history.command_content if history and isinstance(history.command_content, dict) else {}
    relative = bool(words.time_text and words.time_text.startswith(("最近", "近", "过去")))
    day = (
        ""
        if relative
        else choose(
            "日志日期",
            words.date_text,
            hints.get("modifyTime") or hints.get("modify_time") or ai.get("logDate"),
            context.date_text,
            content.get("modifyTime"),
        )
    )
    interval = words.time_text or ""
    if not interval and not words.date_text and context.time_text and context.date_text == day:
        interval = context.time_text
        supplemented.append("时段（工单原文）")
    if missing:
        prefix = "当前工单无法补全" if ticket else "未关联工单，需要在同一条消息明确提供"
        raise LogPullInputError(f"{prefix}：{'、'.join(missing)}。请带齐环境、商家、门店、机台和时间重新发送。")
    if not re.fullmatch(r"[0-9]{1,10}", pos) or not 0 < int(pos) <= 2147483647:
        raise LogPullInputError("机台号请填写有效的正整数，例如 POS 02。")
    begin, end = resolve_period(day, interval, message.sent_at)
    target = resolve_target(db, environment, vendor, code, by_org)
    agent = provider = ""
    if intent.resume:
        if len(split_days(begin, end)) > 1:
            raise LogPullInputError("跨天拉取需要拆成两份日志，继续分析请分别按天发起。")
        defaults = config.get("logPullDefaults") or {}
        agent = str(defaults.get("aiAgentCode") or "").strip()
        provider = str(defaults.get("aiProviderCode") or "").strip()
        if not agent and not provider:
            raise LogPullInputError("续析需要在拉日志默认值中配置 Agent 或 Provider，也可以只申请拉日志。")
    return LogPullPreview(
        ticket.ticket_no if ticket else "",
        target,
        int(pos),
        begin,
        end,
        tuple(supplemented),
        intent.resume,
        agent,
        provider,
    )
