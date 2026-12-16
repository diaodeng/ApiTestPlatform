"""工单通知圈人规则子服务。

提供"条件表达式 → 圈人目标（固定邮箱/姓名 或 工单人员字段）→ 兜底"的统一规则模型，
供两条链路复用：
1. 群消息推送圈人（groupPush.mentionRules）——规则决定消息里 @ 谁；
2. 按人催办收件人（personReminder.receiverRules / receivers）——规则决定催办发给谁。

规则语义（与方案设计一致）：
- 规则列表按顺序匹配，默认取第一条命中的规则（hitStrategy=all 时取所有命中规则的并集）；
- condition 留空表示匹配所有工单（用于兜底规则，建议放列表最后）；
- targets 允许为空：没配推送人时直接走 fallbacks；
- targets / fallbacks 的每一项解析成功即并入结果（并集去重）；
- 规则解析结果为空（targets+fallbacks 都没解析出人）时由调用方回退现状行为：
  群消息回退四角色，催办回退 person 模式。
- 飞书查询失败、字段无值等情况只记日志并跳过对应目标，不抛异常，不阻塞消息发送。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.user_do import SysUser
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition
from modules.ticket.util.ticket_assignment_identity_util import read_final_assignment_identity
from utils.log_util import logger

# 圈人目标类型：fixed=固定人员（邮箱或姓名）；field=工单人员字段（取值为人名或邮箱）。
TARGET_TYPE_FIXED = "fixed"
TARGET_TYPE_FIELD = "field"

# 命中策略：first=第一条命中规则生效；all=所有命中规则的结果并集。
HIT_STRATEGY_FIRST = "first"
HIT_STRATEGY_ALL = "all"


class TicketGroupMentionRuleService:
    """工单通知圈人规则服务：规则归一化、条件求值、人员解析与兜底管线。"""

    # ---------------- 配置归一化 ----------------

    @classmethod
    def normalize_rules(cls, value: Any, *, strict: bool = False) -> list[dict[str, Any]]:
        """
        归一化规则列表配置。

        :param value: 原始配置（可能为 None/字典/列表）。
        :param strict: 严格模式开关。False（默认）为历史行为：语法错误的规则剔除并记日志；
            True 为配置保存链路使用：任何一条规则条件语法错误直接抛 ValueError，
            避免用户输入被静默丢弃后误以为保存成功。
        :return: 规范化后的规则列表（strict=False 时非法规则被剔除）。
        :raises ValueError: strict=True 且存在条件语法错误的规则。
        """
        rules_raw = value if isinstance(value, list) else []
        normalized: list[dict[str, Any]] = []
        for index, item in enumerate(rules_raw):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            condition = str(item.get("condition") or "").strip()
            # 条件语法预编译检查：保存时即拦截语法错误，避免运行期才暴露。
            if condition:
                try:
                    evaluate_ticket_condition(condition, {})
                except SyntaxError as e:
                    if strict:
                        # 严格模式：指明第几条规则与错误详情，让用户知道改哪里。
                        name_suffix = f"（{name}）" if name else ""
                        raise ValueError(
                            f"第 {index + 1} 条圈人规则{name_suffix}的条件表达式语法错误：{e}"
                        ) from e
                    logger.warning(
                        f"圈人规则条件表达式语法错误，规则已跳过: index={index}, name={name or '-'}, error={e}"
                    )
                    continue
                except Exception as e:
                    # 空字段字典求值可能报字段缺失以外的异常，语法层面通过即保留，运行期再兜底。
                    if strict:
                        logger.info(
                            f"圈人规则条件表达式预编译异常（strict 下放行，运行期兜底）: "
                            f"index={index}, name={name or '-'}, error={e}"
                        )
                    else:
                        logger.warning(
                            f"圈人规则条件表达式预编译异常（保留，运行期兜底）: index={index}, "
                            f"name={name or '-'}, error={e}"
                        )
            targets = cls._normalize_targets(item.get("targets"))
            fallbacks = cls._normalize_targets(item.get("fallbacks"))
            # targets 与 fallbacks 都为空的规则没有意义，剔除。
            if not targets and not fallbacks:
                logger.warning(f"圈人规则未配置任何目标或兜底，规则已跳过: index={index}, name={name or '-'}")
                continue
            normalized.append(
                {
                    "name": name,
                    "condition": condition,
                    "targets": targets,
                    "fallbacks": fallbacks,
                }
            )
        return normalized

    @classmethod
    def normalize_hit_strategy(cls, value: Any) -> str:
        """
        归一化命中策略取值。

        :param value: 原始取值。
        :return: first / all。
        """
        strategy = str(value or "").strip().lower()
        return strategy if strategy in {HIT_STRATEGY_FIRST, HIT_STRATEGY_ALL} else HIT_STRATEGY_FIRST

    @classmethod
    def normalize_receivers(cls, value: Any) -> list[str]:
        """
        归一化固定收件人列表（催办任务级 receivers / 配置项）。

        :param value: 原始取值，支持列表或逗号分隔字符串。
        :return: 去重后的邮箱/姓名列表。
        """
        if isinstance(value, str):
            items: list[Any] = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            items = list(value)
        else:
            return []
        result: list[str] = []
        for item in items:
            text = str(item or "").strip()
            if text and text not in result:
                result.append(text)
        return result

    @classmethod
    def _normalize_targets(cls, value: Any) -> list[dict[str, Any]]:
        """
        归一化目标列表。

        :param value: 原始 targets/fallbacks 配置。
        :return: 规范化目标列表，每项为 {type, value}。
        """
        items = value if isinstance(value, list) else []
        normalized: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                # 容错：允许直接写 "xxx@x.com" 或 "internal_owner_name" 字符串，自动推断类型。
                text = str(item or "").strip()
                if not text:
                    continue
                target_type = TARGET_TYPE_FIXED if "@" in text else TARGET_TYPE_FIELD
                normalized.append({"type": target_type, "value": [text]})
                continue
            target_type = str(item.get("type") or "").strip().lower()
            if target_type not in {TARGET_TYPE_FIXED, TARGET_TYPE_FIELD}:
                target_type = TARGET_TYPE_FIXED if "emails" in item or "emails" in item else TARGET_TYPE_FIELD
            raw_values = item.get("value")
            if raw_values is None:
                # 兼容 emails/fields 键名的写法。
                raw_values = item.get("emails") if target_type == TARGET_TYPE_FIXED else item.get("fields")
            values: list[str] = []
            if isinstance(raw_values, str):
                values = [part.strip() for part in raw_values.split(",")]
            elif isinstance(raw_values, list):
                values = [str(part or "").strip() for part in raw_values]
            values = [v for v in values if v]
            if not values:
                continue
            normalized.append({"type": target_type, "value": values})
        return normalized

    # ---------------- 规则求值 ----------------

    @classmethod
    def match_rules(
        cls,
        rules: list[dict[str, Any]],
        *,
        ticket: Ticket,
        status_name: str = "",
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """
        对工单求值规则列表，返回命中的规则及求值明细。

        :param rules: 归一化后的规则列表。
        :param ticket: 工单 ORM 对象。
        :param status_name: 工作流状态显示名（条件表达式可用 status_name 引用）。
        :return: (命中规则列表, 求值明细列表)。命中规则按匹配顺序返回：
                 first 策略最多一条；all 策略为全部命中规则。
        """
        if not rules:
            return [], []
        # 字段字典构建已下沉到 util 层，条件引擎、群推送与圈人规则共用同一份实现。
        from modules.ticket.util.ticket_condition_fields_util import ticket_to_condition_fields

        ticket_fields = ticket_to_condition_fields(ticket, status_name=status_name)
        matched: list[dict[str, Any]] = []
        evaluation_details: list[dict[str, Any]] = []
        for rule in rules:
            condition = str(rule.get("condition") or "").strip()
            detail: dict[str, Any] = {"name": rule.get("name") or "", "condition": condition, "matched": False}
            if condition:
                try:
                    matched_flag = bool(evaluate_ticket_condition(condition, ticket_fields))
                except SyntaxError as e:
                    logger.warning(
                        f"圈人规则条件表达式语法错误，规则按不命中处理: name={rule.get('name') or '-'}, error={e}"
                    )
                    matched_flag = False
                    detail["error"] = str(e)
                except Exception as e:
                    logger.error(
                        f"圈人规则条件表达式求值异常，规则按不命中处理: name={rule.get('name') or '-'}, error={e}"
                    )
                    matched_flag = False
                    detail["error"] = str(e)
            else:
                matched_flag = True
            detail["matched"] = matched_flag
            evaluation_details.append(detail)
            if matched_flag:
                matched.append(rule)
        return matched, evaluation_details

    # ---------------- 人员解析（邮箱直达，群消息与催办共用） ----------------

    @classmethod
    def _resolve_name_email_from_ticket_payload(cls, ticket: Ticket, name: str) -> str:
        """
        从工单表格原始载荷（raw_payload.fields）中按姓名搜索人员对象并提取邮箱。

        飞书多维表格人员字段值为 [{"name":"张三","email":"foo@bar.com"}, ...]，
        规则目标"工单字段"解析出人名后，先走这里再查 sys_user——表格数据天然
        携带邮箱，不应依赖系统用户是否存在。

        :param ticket: 工单对象。
        :param name: 人员姓名。
        :return: 归一化邮箱；未命中返回空字符串。
        """
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        if not name:
            return ""
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        raw_payload = extra_data.get("raw_payload") if isinstance(extra_data.get("raw_payload"), dict) else {}
        raw_fields = raw_payload.get("fields") if isinstance(raw_payload.get("fields"), dict) else {}
        if not raw_fields:
            return ""
        return TicketSyncNotifyService._extract_email_from_raw_fields_by_name(raw_fields, name)

    @classmethod
    def resolve_rule_receivers_from_ticket(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        rules: list[dict[str, Any]],
        hit_strategy: str = HIT_STRATEGY_FIRST,
        status_name: str = "",
    ) -> dict[str, Any]:
        """
        对单条工单解析规则收件人（同步版本）。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param rules: 归一化规则列表。
        :param hit_strategy: 命中策略 first/all。
        :param status_name: 工作流状态显示名。
        :return: 解析结果字典：
            hit: 是否命中任何规则（false 表示调用方应回退现状行为）
            emails: 解析出的收件人邮箱集合（去重）
            names: 解析出的人员姓名集合（邮箱无法取得时的展示名）
            ruleName: 命中的规则名（first 策略）/ 逗号拼接（all 策略）
            details: 每个目标的解析明细（供预览接口与排障）
        """
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        matched, evaluation_details = cls.match_rules(rules, ticket=ticket, status_name=status_name)
        if not matched:
            return {"hit": False, "emails": [], "names": [], "ruleName": "", "details": evaluation_details}
        if cls.normalize_hit_strategy(hit_strategy) == HIT_STRATEGY_ALL:
            effective_rules = matched
            rule_name = "、".join(str(r.get("name") or f"规则{i + 1}") for i, r in enumerate(matched))
        else:
            effective_rules = matched[:1]
            rule_name = str(effective_rules[0].get("name") or "规则1")

        emails: list[str] = []
        names: list[str] = []
        target_details: list[dict[str, Any]] = []
        for rule in effective_rules:
            # targets 优先，解析结果为空再走 fallbacks（同规则内）；stage 名称仅用于语义，不参与逻辑。
            for _stage, stage_targets in (
                ("target", rule.get("targets") or []),
                ("fallback", rule.get("fallbacks") or []),
            ):
                stage_emails, stage_names, stage_details = cls._resolve_targets(
                    db,
                    ticket=ticket,
                    targets=stage_targets,
                    feishu_resolver=None,
                    email_extractor=TicketSyncNotifyService._extract_email_from_value,
                    sys_user_by_name=TicketSyncNotifyService._resolve_sys_user_by_name,
                )
                target_details.extend(stage_details)
                for email in stage_emails:
                    if email not in emails:
                        emails.append(email)
                for name in stage_names:
                    if name not in names:
                        names.append(name)
                if emails or names:
                    # 同一规则内 stage 有结果即不再尝试下一 stage（target 有结果不走 fallback）。
                    break
        return {
            "hit": True,
            "emails": emails,
            "names": names,
            "ruleName": rule_name,
            "details": evaluation_details + target_details,
        }

    @classmethod
    async def resolve_rule_receivers_from_ticket_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        rules: list[dict[str, Any]],
        hit_strategy: str = HIT_STRATEGY_FIRST,
        status_name: str = "",
    ) -> dict[str, Any]:
        """对单条工单解析规则收件人（异步版本，语义与同步版一致）。"""
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        matched, evaluation_details = cls.match_rules(rules, ticket=ticket, status_name=status_name)
        if not matched:
            return {"hit": False, "emails": [], "names": [], "ruleName": "", "details": evaluation_details}
        if cls.normalize_hit_strategy(hit_strategy) == HIT_STRATEGY_ALL:
            effective_rules = matched
            rule_name = "、".join(str(r.get("name") or f"规则{i + 1}") for i, r in enumerate(matched))
        else:
            effective_rules = matched[:1]
            rule_name = str(effective_rules[0].get("name") or "规则1")

        emails: list[str] = []
        names: list[str] = []
        target_details: list[dict[str, Any]] = []
        for rule in effective_rules:
            for _stage, stage_targets in (
                ("target", rule.get("targets") or []),
                ("fallback", rule.get("fallbacks") or []),
            ):
                stage_emails, stage_names, stage_details = await cls._resolve_targets_async(
                    db,
                    ticket=ticket,
                    targets=stage_targets,
                    email_extractor=TicketSyncNotifyService._extract_email_from_value,
                    sys_user_by_name=TicketSyncNotifyService._resolve_sys_user_by_name_async,
                )
                target_details.extend(stage_details)
                for email in stage_emails:
                    if email not in emails:
                        emails.append(email)
                for name in stage_names:
                    if name not in names:
                        names.append(name)
                if emails or names:
                    break
        return {
            "hit": True,
            "emails": emails,
            "names": names,
            "ruleName": rule_name,
            "details": evaluation_details + target_details,
        }

    # ---------------- 群消息 @ 解析（邮箱 → 飞书 open_id） ----------------

    @classmethod
    def resolve_group_mention_by_rules(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        rules: list[dict[str, Any]],
        hit_strategy: str,
        app_id: str,
        app_secret: str,
        status_name: str = "",
    ) -> tuple[list[str], list[dict[str, Any]], str]:
        """
        按规则解析群消息 @ 目标（同步版本）。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param rules: 归一化规则列表。
        :param hit_strategy: 命中策略。
        :param app_id: 飞书应用 appId。
        :param app_secret: 飞书应用 appSecret。
        :param status_name: 工作流状态显示名。
        :return: (open_id 列表, 解析明细列表, 命中规则名)。未命中任何规则或解析不出人时
                 返回空列表，由调用方回退四角色逻辑。
        """
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        resolution = cls.resolve_rule_receivers_from_ticket(
            db,
            ticket=ticket,
            rules=rules,
            hit_strategy=hit_strategy,
            status_name=status_name,
        )
        if not resolution.get("hit"):
            return [], [], ""
        open_ids: list[str] = []
        mention_targets: list[dict[str, Any]] = []
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        for email in resolution.get("emails") or []:
            role = f"rule:{resolution.get('ruleName') or '-'}"
            open_id = ""
            feishu_user = None
            if email and app_id and app_secret:
                if email not in feishu_user_cache:
                    feishu_user_cache[email] = TicketSyncNotifyService.query_feishu_user_by_email(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=email,
                    )
                feishu_user = feishu_user_cache.get(email)
                open_id = str((feishu_user or {}).get("openId") or "").strip()
            if open_id and open_id not in open_ids:
                open_ids.append(open_id)
            mention_targets.append(
                {
                    "role": role,
                    "name": str((feishu_user or {}).get("name") or "").strip() or None,
                    "email": email,
                    "openId": open_id or None,
                }
            )
        # 邮箱解析不出 open_id 的人员仅出现在明细里（names 集合），补充展示行。
        for name in resolution.get("names") or []:
            if any((item.get("name") or "") == name for item in mention_targets):
                continue
            mention_targets.append(
                {
                    "role": f"rule:{resolution.get('ruleName') or '-'}",
                    "name": name,
                    "email": None,
                    "openId": None,
                }
            )
        return open_ids, mention_targets, str(resolution.get("ruleName") or "")

    @classmethod
    async def resolve_group_mention_by_rules_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        rules: list[dict[str, Any]],
        hit_strategy: str,
        app_id: str,
        app_secret: str,
        status_name: str = "",
    ) -> tuple[list[str], list[dict[str, Any]], str]:
        """按规则解析群消息 @ 目标（异步版本，语义与同步版一致）。"""
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        resolution = await cls.resolve_rule_receivers_from_ticket_async(
            db,
            ticket=ticket,
            rules=rules,
            hit_strategy=hit_strategy,
            status_name=status_name,
        )
        if not resolution.get("hit"):
            return [], [], ""
        open_ids: list[str] = []
        mention_targets: list[dict[str, Any]] = []
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        for email in resolution.get("emails") or []:
            role = f"rule:{resolution.get('ruleName') or '-'}"
            open_id = ""
            feishu_user = None
            if email and app_id and app_secret:
                if email not in feishu_user_cache:
                    feishu_user_cache[email] = await TicketSyncNotifyService.query_feishu_user_by_email_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=email,
                    )
                feishu_user = feishu_user_cache.get(email)
                open_id = str((feishu_user or {}).get("openId") or "").strip()
            if open_id and open_id not in open_ids:
                open_ids.append(open_id)
            mention_targets.append(
                {
                    "role": role,
                    "name": str((feishu_user or {}).get("name") or "").strip() or None,
                    "email": email,
                    "openId": open_id or None,
                }
            )
        for name in resolution.get("names") or []:
            if any((item.get("name") or "") == name for item in mention_targets):
                continue
            mention_targets.append(
                {
                    "role": f"rule:{resolution.get('ruleName') or '-'}",
                    "name": name,
                    "email": None,
                    "openId": None,
                }
            )
        return open_ids, mention_targets, str(resolution.get("ruleName") or "")

    # ---------------- 内部目标解析 ----------------

    @classmethod
    def _resolve_targets(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        targets: list[dict[str, Any]],
        feishu_resolver: Any,
        email_extractor: Any,
        sys_user_by_name: Any,
    ) -> tuple[list[str], list[str], list[dict[str, Any]]]:
        """
        解析一组目标为人员集合（同步版本）。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param targets: 归一化目标列表。
        :param feishu_resolver: 邮箱→飞书用户查询函数（可 None，群消息场景必传）。
        :param email_extractor: 从任意值提取邮箱的函数。
        :param sys_user_by_name: 姓名查系统用户函数。
        :return: (邮箱列表, 姓名列表, 解析明细列表)。
        """
        emails: list[str] = []
        names: list[str] = []
        details: list[dict[str, Any]] = []
        for target in targets:
            target_type = str(target.get("type") or TARGET_TYPE_FIXED).strip().lower()
            for raw_value in target.get("value") or []:
                value = str(raw_value or "").strip()
                if not value:
                    continue
                if target_type == TARGET_TYPE_FIELD:
                    identity = read_final_assignment_identity(ticket, value)
                    if identity is not None:
                        # 内部角色只消费最终身份；缺失邮箱时仅按 ORM 当前 ID 补查。
                        email = cls._normalize_email(identity.email)
                        if not email and identity.user_id:
                            user = db.query(SysUser).filter(
                                SysUser.user_id == identity.user_id,
                                SysUser.del_flag == "0", SysUser.status == "0",
                            ).first()
                            email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                        cls._append_internal_identity_result(
                            emails, names, details, value=value, name=identity.name, email=email,
                            snapshot_matches=identity.snapshot_matches,
                        )
                        continue
                    field_value = cls._read_ticket_field_value(ticket, value)
                    detail = {
                        "type": "field",
                        "value": value,
                        "fieldRaw": None if field_value is None else str(field_value),
                    }
                    if field_value in (None, ""):
                        detail["resolved"] = None
                        detail["reason"] = "字段无值"
                        details.append(detail)
                        continue
                    # 字段值可能是邮箱、人名、或包含人名/邮箱的复合结构。
                    email = email_extractor(field_value)
                    name = cls._extract_person_display_name(field_value)
                    if email:
                        if email not in emails:
                            emails.append(email)
                        detail["resolved"] = email
                    elif name:
                        # 姓名解析三级兜底：表格 raw_payload 人员对象 → sys_user → 放弃。
                        resolved_email = cls._resolve_name_email_from_ticket_payload(
                            ticket, name
                        ) or cls._resolve_name_to_email(db, name, sys_user_by_name)
                        if resolved_email:
                            if resolved_email not in emails:
                                emails.append(resolved_email)
                            detail["resolved"] = resolved_email
                        else:
                            if name not in names:
                                names.append(name)
                            detail["resolved"] = None
                            detail["reason"] = "姓名未解析到邮箱"
                        detail["name"] = name
                    else:
                        detail["resolved"] = None
                        detail["reason"] = "字段值无法识别为人员"
                    details.append(detail)
                else:
                    # fixed 目标：值本身为邮箱或姓名。
                    detail: dict[str, Any] = {"type": "fixed", "value": value}
                    email = email_extractor(value)
                    if email:
                        if email not in emails:
                            emails.append(email)
                        detail["resolved"] = email
                    else:
                        resolved_email = cls._resolve_name_email_from_ticket_payload(
                            ticket, value
                        ) or cls._resolve_name_to_email(db, value, sys_user_by_name)
                        if resolved_email:
                            if resolved_email not in emails:
                                emails.append(resolved_email)
                            detail["resolved"] = resolved_email
                        else:
                            if value not in names:
                                names.append(value)
                            detail["resolved"] = None
                            detail["reason"] = "既非邮箱也未命中系统用户"
                    details.append(detail)
        return emails, names, details

    @classmethod
    async def _resolve_targets_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        targets: list[dict[str, Any]],
        email_extractor: Any,
        sys_user_by_name: Any,
    ) -> tuple[list[str], list[str], list[dict[str, Any]]]:
        """解析一组目标为人员集合（异步版本，语义与同步版一致）。"""
        emails: list[str] = []
        names: list[str] = []
        details: list[dict[str, Any]] = []
        for target in targets:
            target_type = str(target.get("type") or TARGET_TYPE_FIXED).strip().lower()
            for raw_value in target.get("value") or []:
                value = str(raw_value or "").strip()
                if not value:
                    continue
                if target_type == TARGET_TYPE_FIELD:
                    identity = read_final_assignment_identity(ticket, value)
                    if identity is not None:
                        # 异步链路与同步链路使用同一最终身份校验，不读取外部旧邮箱。
                        email = cls._normalize_email(identity.email)
                        if not email and identity.user_id:
                            user = (await db.execute(select(SysUser).where(
                                SysUser.user_id == identity.user_id,
                                SysUser.del_flag == "0", SysUser.status == "0",
                            ))).scalars().first()
                            email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                        cls._append_internal_identity_result(
                            emails, names, details, value=value, name=identity.name, email=email,
                            snapshot_matches=identity.snapshot_matches,
                        )
                        continue
                    field_value = cls._read_ticket_field_value(ticket, value)
                    detail = {
                        "type": "field",
                        "value": value,
                        "fieldRaw": None if field_value is None else str(field_value),
                    }
                    if field_value in (None, ""):
                        detail["resolved"] = None
                        detail["reason"] = "字段无值"
                        details.append(detail)
                        continue
                    email = email_extractor(field_value)
                    name = cls._extract_person_display_name(field_value)
                    if email:
                        if email not in emails:
                            emails.append(email)
                        detail["resolved"] = email
                    elif name:
                        # 姓名解析三级兜底：表格 raw_payload 人员对象 → sys_user → 放弃。
                        resolved_email = cls._resolve_name_email_from_ticket_payload(ticket, name)
                        if not resolved_email:
                            resolved_user = await sys_user_by_name(db, name)
                            resolved_email = (
                                cls._normalize_email(getattr(resolved_user, "email", "")) if resolved_user else ""
                            )
                        if resolved_email:
                            if resolved_email not in emails:
                                emails.append(resolved_email)
                            detail["resolved"] = resolved_email
                        else:
                            if name not in names:
                                names.append(name)
                            detail["resolved"] = None
                            detail["reason"] = "姓名未解析到邮箱"
                        detail["name"] = name
                    else:
                        detail["resolved"] = None
                        detail["reason"] = "字段值无法识别为人员"
                    details.append(detail)
                else:
                    detail: dict[str, Any] = {"type": "fixed", "value": value}
                    email = email_extractor(value)
                    if email:
                        if email not in emails:
                            emails.append(email)
                        detail["resolved"] = email
                    else:
                        resolved_email = cls._resolve_name_email_from_ticket_payload(ticket, value)
                        if not resolved_email:
                            user = await sys_user_by_name(db, value)
                            resolved_email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                        if resolved_email:
                            if resolved_email not in emails:
                                emails.append(resolved_email)
                            detail["resolved"] = resolved_email
                        else:
                            if value not in names:
                                names.append(value)
                            detail["resolved"] = None
                            detail["reason"] = "既非邮箱也未命中系统用户"
                    details.append(detail)
        return emails, names, details

    # ---------------- 工具方法 ----------------

    @staticmethod
    def _append_internal_identity_result(
        emails: list[str], names: list[str], details: list[dict[str, Any]], *, value: str,
        name: str, email: str, snapshot_matches: bool,
    ) -> None:
        """记录内部角色解析结果；缺邮箱仍可展示当前姓名，不借用来源人员邮箱。"""
        if email and email not in emails:
            emails.append(email)
        if not email and name and name not in names:
            names.append(name)
        details.append({
            "type": "field", "value": value, "fieldRaw": name or None,
            "name": name, "resolved": email or None, "source": "internal_assignment",
            "identityMatches": snapshot_matches,
            "reason": "" if email else "内部身份未解析到邮箱",
        })
        logger.info(
            f"圈人内部角色解析: field={value}, identity_matches={snapshot_matches}, resolved={bool(email)}"
        )

    @classmethod
    def _read_ticket_field_value(cls, ticket: Ticket, field_name: str) -> Any:
        """
        读取工单对象上的指定字段值，支持 ORM 属性与 extra_data 中的字段映射快照。

        :param ticket: 工单对象。
        :param field_name: 字段名，如 internal_owner_name。
        :return: 字段值；无值返回 None。
        """
        value = getattr(ticket, str(field_name).strip(), None)
        if value not in (None, ""):
            return value
        # 工单属性无值时，尝试外部字段映射快照（入库时映射落库的同名键）。
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        mapping = extra_data.get("external_field_mapping")
        if isinstance(mapping, dict):
            mapping_value = mapping.get(str(field_name).strip())
            if mapping_value not in (None, ""):
                return mapping_value
        return None

    @classmethod
    def _extract_person_display_name(cls, value: Any) -> str:
        """
        从任意字段值中提取人员展示名（非邮箱）。

        :param value: 字段值，可能是字符串、字典、列表。
        :return: 人员姓名；无法识别返回空字符串。
        """
        if value in (None, ""):
            return ""
        if isinstance(value, dict):
            for key in ("name", "text", "nickname", "en_name"):
                text = str(value.get(key) or "").strip()
                if text:
                    return text
            return ""
        if isinstance(value, list):
            for item in value:
                name = cls._extract_person_display_name(item)
                if name:
                    return name
            return ""
        text = str(value).strip()
        if "@" in text:
            return ""
        # 允许 "姓名 <xx@x.com>" 或 "姓名(说明)" 之类的复合写法，取主要部分。
        for split_char in ("<", "（", "(",):
            if split_char in text:
                text = text.split(split_char)[0].strip()
        return text

    @classmethod
    def _resolve_name_to_email(cls, db: Session, name: str, sys_user_by_name: Any) -> str:
        """
        按姓名解析系统用户邮箱。

        :param db: 数据库会话。
        :param name: 人员姓名。
        :param sys_user_by_name: 姓名查用户函数。
        :return: 归一化邮箱；未命中返回空字符串。
        """
        user = sys_user_by_name(db, name)
        email = str(getattr(user, "email", "") or "").strip() if user else ""
        return cls._normalize_email(email)

    @classmethod
    def _normalize_email(cls, value: Any) -> str:
        """
        归一化邮箱（小写去空白），无 @ 的输入原样返回空。

        :param value: 原始值。
        :return: 归一化邮箱。
        """
        text = str(value or "").strip().lower()
        if not text or "@" not in text:
            return ""
        return text

    @classmethod
    def build_preview(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        rules: list[dict[str, Any]],
        hit_strategy: str,
        status_name: str = "",
    ) -> dict[str, Any]:
        """
        预览规则解析结果（不查询飞书、不发送，供配置页调试验证）。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param rules: 归一化规则列表。
        :param hit_strategy: 命中策略。
        :param status_name: 工作流状态显示名。
        :return: 预览结果：命中规则、目标解析明细、最终收件人邮箱/姓名。
        """
        resolution = cls.resolve_rule_receivers_from_ticket(
            db,
            ticket=ticket,
            rules=rules,
            hit_strategy=hit_strategy,
            status_name=status_name,
        )
        return {
            "hit": bool(resolution.get("hit")),
            "ruleName": resolution.get("ruleName") or "",
            "emails": resolution.get("emails") or [],
            "names": resolution.get("names") or [],
            "fallbackToLegacy": not resolution.get("hit")
            or (not resolution.get("emails") and not resolution.get("names")),
            "details": resolution.get("details") or [],
        }
