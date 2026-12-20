"""人员规则解析与人员池粘性；不执行工单持久化。"""
import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.service.sync.ticket_assignment_identity_service import TicketAssignmentIdentityService
from modules.ticket.service.sync.ticket_assignment_pool_service import TicketAssignmentPoolService
from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketAssignmentRuleService:
    """按规则语义确定三槽位。"""

    # 三槽位 → 库内主表列映射（粘性守卫与人员所有权守卫共用）
    _ASSIGNMENT_SLOT_COLUMNS = {
        "currentAssignee": ("current_assignee_id", "current_assignee_name"),
        "firstLine": ("first_line_assignee_id", "first_line_assignee_name"),
        "internalOwner": ("internal_owner_id", "internal_owner_name"),
    }

    # --- 工单→人员映射（ticketAssignments）解析 ---

    @classmethod
    def resolve_ticket_assignment(
        cls,
        db: Session,
        *,
        condition_fields: dict[str, Any],
        rules: list[dict[str, Any]],
        existing_ticket: Any | None = None,
        role_policies: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        """
        工单→人员映射解析：按规则条件求值（首条命中即停），解析命中规则的三类人员槽位。

        条件表达式与群推送推送条件/圈人规则同引擎（evaluate_ticket_condition）；
        人员槽位支持系统人员库 userId 与纯邮箱两种来源（邮箱先反查人员库，未命中
        按外部人员处理：ID 置空、名称取邮箱前缀、邮箱保留供飞书圈人）。

        池槽位粘性守卫（2026-12-13 拍板口径）：库内留痕（extra_data.assignment_rule_mark.rule）
        与本次命中规则同名且库内槽位有系统用户(id>0)时，池形态槽位保留库内人员现值、
        不重新池选——池选人是负载分层随机的不确定结果，同规则反复命中反复选人会在
        reopen/无关字段更新时换人；不同规则命中不粘（保留规则切换后的纠错重算语义）。
        守卫在池选人执行前判定（粘住的槽位根本不触发池统计查询）；静态槽位不守卫
        （解析幂等且管理员改配置需生效）；状态槽位不守卫（每次命中照常应用）。

        :param db: 数据库会话。
        :param condition_fields: 条件求值字段字典（由调用方按工单上下文构建）。
        :param rules: ticketAssignments.rules 规则列表。
        :param existing_ticket: 库内存量工单（更新场景由调用方传入，新建为 None）；
            None 时粘性守卫天然不生效（首派正常池选）。
        :return: 命中结果 {"matchedRule": {...}, "roles": {角色: {"userId","name","email","source"}},
            "statusOverride": 状态槽位文本（可空）, "poolSelections": {角色: 池选人结果}（可空，审计用），
            "sharedSelection": 是否发生统一选人复用（可空）, "sharedSlots": 复用槽位列表（可空），
            "stickyKept": 是否发生粘性保留（可空）}；未命中返回 None。

        统一选人（2026-12-14 新增，池槽位 sharedSelection 开关）：同一规则内多个池槽位
        只做一次真实池选——首个触发池选的槽位为"首选槽位"，其选人结果直接复用到其余
        池槽位（三槽位人员一致，如 POS 单当前处理人/一线/内部负责人都是同一人）；
        关闭时各池槽位独立随机选人（原口径不变）。粘性保留优先于统一选人：粘住的槽位
        用库内现值不算首选，其余池槽位仍会触发一次池选并作为共享源。

        池满兜底无人向下流（2026-12-18 拍板口径）：命中规则的全部已配置人员槽位都解析
        失败（池满 cap 剔除光且未配兜底人/兜底人解析失败/静态人解析失败）且规则未配置
        status 时，本规则视作未产出人员，级联继续向下求值后续规则（只向下不回头）；
        任一槽位解析成功或规则配置了 status 仍按命中处理（部分成功不级联）。

        留痕规则优先（2026-12-18 拍板口径，仅拦截池重选）：库内留痕规则
        （assignment_rule_mark）的条件仍命中时，留痕规则前面的**含池槽位**的人员规则
        让位——防止级联落定到后面规则的单，下一轮同步又被前面的池规则重新选人洗牌
        （只有池重选是不确定结果）；前置纯静态规则确定性落人不拦截，模块回填等纠错
        场景仍可切换到更精确的前置规则。留痕规则本身正常求值（粘性保留继续生效）；
        留痕规则未产出人员时级联继续向下（不回头给前面的池规则）。留痕规则条件不再
        命中或规则已被删除/改动（semanticKey 失配）时不让位，按正常顺序求值（规则
        切换的纠错语义）；纯状态规则产生的留痕不触发让位。主链路与 replay 共用本
        方法，两链路语义天然一致。

        人员所有权守卫（2026-12-18 拍板口径）：留痕（assignment_rule_mark）是"当前
        人员由人员规则写入"的所有权凭证。库内槽位持有系统用户(id>0)且无有效留痕
        （人工编辑/指派/流转自动指派改人时清留痕，或历史单无留痕）→ 该槽位视为人工
        槽位，规则跳过不解析不写入（人工值不被同步规则覆写）；库内无人（人工清空）
        = 显式要求重新分配，规则正常选人补位；纯姓名值（外部邮箱人）不拦截（规则
        邮箱兜底纠错语义保留）；留痕有效 → 按既有语义求值（池粘性/静态幂等复写/
        异规则纠错重算）。
        """
        legacy_status = None
        # 留痕规则下标（含条件仍命中预判）：非 None 时其前面的池规则让位（静态规则不拦）
        marked_rule_index = (
            cls._resolve_marked_rule_index(rules, existing_ticket, condition_fields)
            if role_policies is None else None
        )
        for idx, rule in enumerate(rules or []):
            if not isinstance(rule, dict):
                continue
            condition = str(rule.get("condition") or "").strip()
            try:
                matched = bool(evaluate_ticket_condition(condition, condition_fields))
            except SyntaxError as exc:
                logger.warning(
                    f"工单人员映射规则条件语法错误，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            except Exception as exc:
                logger.error(
                    f"工单人员映射规则条件求值异常，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            if not matched:
                continue
            # 旧纯状态规则独立求值，继续寻找首条有效人员规则。
            if not any(
                cls.is_configured_slot(rule.get(key))
                for key in ("currentAssignee", "firstLine", "internalOwner")
            ):
                if legacy_status is None and str(rule.get("status") or "").strip():
                    legacy_status = {
                        "matchedRule": {
                            "name": str(rule.get("name") or "").strip(),
                            "condition": condition,
                            "semanticKey": cls.semantic_key(rule),
                        },
                        "roles": {}, "statusOverride": str(rule["status"]).strip(),
                    }
                continue
            # 留痕规则让位（2026-12-18 口径，仅拦截池重选）：库内留痕规则条件仍命中时，
            # 其前面含池槽位的人员规则不参与命中（池重选是不确定结果，防洗牌）；前置纯
            # 静态规则确定性落人不拦截（模块回填等纠错可切换到更精确的前置规则）
            if (
                marked_rule_index is not None
                and idx < marked_rule_index
                and cls._rule_has_pool_slot(rule)
            ):
                logger.info(
                    f"留痕规则条件仍命中，前置池规则让位: rule={rule.get('name') or '-'}, "
                    f"markedRuleIndex={marked_rule_index}"
                )
                continue
            roles: dict[str, dict[str, Any]] = {}
            pool_selections: dict[str, dict[str, Any]] = {}
            # 粘性槽位 = 库内留痕同名 + 库内有系统用户 + 规则实际配置了该池槽位。
            # 纯状态规则（无人员槽位）粘性集合为空 → 人员零改动且不写 mark（保证
            # "只改状态"的 R1 类规则不污染池规则留痕，同规则粘性判定不被打穿）
            sticky_slots = cls._resolve_pool_sticky_slots(
                existing_ticket,
                str(rule.get("name") or "").strip(),
                rule=rule,
            )
            # 统一选人（池槽位）：sharedSelection 开启时同一规则内多个池槽位只做一次
            # 真实池选（首个触发池选的槽位结果复用到其余池槽位），保证三槽位人员一致；
            # 粘性保留优先于统一选人（粘住的槽位不算"首选"，其余槽位仍可触发一次池选）
            shared_selection_used: dict[str, dict[str, Any]] | None = None
            pool_primary_slot = ""
            # 已保护的角色不是选人失败，禁止因保护而穿透到兜底规则。
            protected = False
            for role_key in ("currentAssignee", "firstLine", "internalOwner"):
                policy = role_policies.get(role_key, "fill_empty") if role_policies is not None else None
                if policy and cls.is_configured_slot(rule.get(role_key)):
                    sticky_slots.pop(role_key, None)
                    if cls._protect_role(existing_ticket, role_key, policy, rule):
                        protected = True
                        logger.info(f"人员分派保留: role={role_key}, policy={policy}, rule={rule.get('name')}")
                        continue
                # 池槽位粘性保留：命中规则与库内留痕同名且库内有系统用户 → 用库内现值
                # 替代池选人（不触发池统计查询），审计记 stickyKept/stickySlots 便于排查
                if role_key in sticky_slots:
                    kept = dict(sticky_slots[role_key])
                    kept["source"] = "pool_sticky_kept"
                    roles[role_key] = kept
                    logger.info(
                        f"人员池粘性守卫保留库内现值: rule={rule.get('name') or '-'}, "
                        f"slot={role_key}, keptUser={kept.get('userId')}({kept.get('name')})"
                    )
                    continue
                # 规则未配置该槽位（或归一化补齐的占位空槽位 userId=0/email=''）：完全跳过
                # （不解析不粘），保证纯状态规则不碰人员
                raw_slot = rule.get(role_key)
                if not isinstance(raw_slot, dict) or (
                    not TicketSyncConfigService._is_assignment_pool_slot(raw_slot)
                    and not (SyncUtil.safe_int(raw_slot.get("userId")) or str(raw_slot.get("email") or "").strip())
                ):
                    continue
                # 人员所有权守卫（2026-12-18 拍板口径）：库内该槽位有系统用户(id>0)且无
                # 有效规则留痕 → 人工/流转改过人员（改人时清留痕），人工值优先，规则跳过
                # 该槽位不解析不写入；库内无人（人工清空）= 显式要求重新分配，规则正常
                # 选人补位；纯姓名值（外部邮箱人）不拦截——规则邮箱兜底人的纠错复写
                # （固化治理）语义保留，人工换人主场景是系统用户互切（与粘性守卫
                # "库内有系统用户"判定口径一致）
                if policy is None and existing_ticket is not None and not cls._has_valid_assignment_mark(existing_ticket):
                    id_col, name_col = cls._ASSIGNMENT_SLOT_COLUMNS[role_key]
                    held_id = SyncUtil.safe_int(getattr(existing_ticket, id_col, None)) or 0
                    if held_id > 0:
                        held_name = str(getattr(existing_ticket, name_col, "") or "").strip()
                        logger.info(
                            f"人员所有权守卫跳过规则槽位: rule={rule.get('name') or '-'}, "
                            f"slot={role_key}, heldUser={held_id}({held_name})（库内系统用户且无规则留痕，不覆写）"
                        )
                        continue
                # 统一选人：本槽位是池形态、共享开关开启且已有首选结果 → 直接复用（不再池选）
                if (
                    TicketSyncConfigService._is_assignment_pool_slot(raw_slot)
                    and isinstance(shared_selection_used, dict)
                ):
                    roles[role_key] = dict(shared_selection_used[role_key])
                    logger.info(
                        f"人员池统一选人复用首槽位结果: rule={rule.get('name') or '-'}, "
                        f"slot={role_key}, reusedUser={shared_selection_used[role_key].get('userId')}"
                        f"({shared_selection_used[role_key].get('name')})"
                    )
                    continue
                person = cls.resolve_ticket_assignment_person(db, raw_slot)
                if person:
                    roles[role_key] = person
                    # 池槽位真实选人结果单独留档（与粘性保留区分，供审计还原真实派单依据）
                    if TicketSyncConfigService._is_assignment_pool_slot(rule.get(role_key)):
                        pool_selections[role_key] = person
                        # 统一选人：首个真实池选结果登记为共享源（后续池槽位复用，不再独立选人）
                        if shared_selection_used is None and bool((rule.get(role_key) or {}).get("sharedSelection")):
                            shared_selection_used = {
                                other: person
                                for other in ("currentAssignee", "firstLine", "internalOwner")
                                if TicketSyncConfigService._is_assignment_pool_slot(rule.get(other) or {})
                            }
                            pool_primary_slot = role_key
            # 状态槽位（可选）：命中规则且配置了 status 时由调用方覆盖状态映射结果；
            # 不做枚举硬校验，允许扩展状态码（与 statusMappings 透传口径一致）
            status_override = str(rule.get("status") or "").strip()
            if protected and not roles and not status_override:
                return legacy_status
            if not roles and not status_override:
                # 池满兜底无人向下流（2026-12-18 口径）：全部已配置槽位解析失败（池满
                # cap 剔除光且未配兜底/兜底人解析失败/静态人解析失败）→ 本规则视作未
                # 产出人员，级联继续向下求值；只向下不回头
                logger.info(
                    f"人员映射规则未产出任何人员，级联继续向下求值: rule={rule.get('name') or '-'}, "
                    f"reason=全部人员槽位解析失败(池满未配兜底或兜底/静态人解析失败)"
                )
                continue
            result = {
                "matchedRule": {
                    "name": str(rule.get("name") or "").strip(),
                    "condition": condition,
                    "semanticKey": cls.semantic_key(rule),
                },
                "roles": roles,
                "statusOverride": status_override,
            }
            if legacy_status:
                result["statusOverride"] = legacy_status["statusOverride"]
                result["legacyStatusRule"] = legacy_status["matchedRule"]
            if pool_selections:
                result["poolSelections"] = pool_selections
            if shared_selection_used:
                result["sharedSelection"] = True
                result["sharedSlots"] = [key for key in shared_selection_used if key != pool_primary_slot]
            if sticky_slots:
                result["stickyKept"] = True
                result["stickySlots"] = list(sticky_slots.keys())
            return result
        return legacy_status

    @classmethod
    def _protect_role(cls, ticket: Any, role: str, policy: str, rule: dict[str, Any]) -> bool:
        """直连单每个角色独立判断，人工及历史无来源值默认保留。"""
        if policy == "disabled":
            return True
        if ticket is None:
            return False
        if policy == "create_only":
            return True
        id_col, name_col = cls._ASSIGNMENT_SLOT_COLUMNS[role]
        extra = getattr(ticket, "extra_data", None) or {}
        identity = (extra.get("assignment_identity") or {}).get(role) or {}
        occupied = (
            SyncUtil.safe_int(getattr(ticket, id_col, None))
            or str(getattr(ticket, name_col, "") or "").strip()
            or str(identity.get("email") or "").strip()
        )
        if not occupied or policy == "always":
            return False
        if policy == "rule_changed":
            previous = identity.get("ruleKey")
            return not previous or previous == cls.semantic_key(rule)
        return True

    @staticmethod
    def _rule_has_pool_slot(rule: dict[str, Any]) -> bool:
        """判断规则是否配置了池形态槽位（含池规则才参与留痕让位，静态规则确定性不拦截）。"""
        return any(
            TicketSyncConfigService._is_assignment_pool_slot(rule.get(key))
            for key in ("currentAssignee", "firstLine", "internalOwner")
        )

    @staticmethod
    def _has_valid_assignment_mark(existing_ticket: Any) -> bool:
        """
        判断库内人员是否持有有效规则留痕（留痕=人员所有权凭证，2026-12-18 拍板口径）。

        留痕存在即视为"当前人员由人员规则写入"；人工编辑/指派/流转自动指派变更人员
        时会清除留痕（core 服务人员接管口径），此后规则不得覆写该单人员。
        """
        extra_data = getattr(existing_ticket, "extra_data", None)
        rule_mark = extra_data.get("assignment_rule_mark") if isinstance(extra_data, dict) else None
        if not isinstance(rule_mark, dict):
            return False
        return bool(str(rule_mark.get("rule") or "").strip() or str(rule_mark.get("semanticKey") or "").strip())

    @classmethod
    def _resolve_marked_rule_index(
        cls,
        rules: list[dict[str, Any]] | None,
        existing_ticket: Any,
        condition_fields: dict[str, Any],
    ) -> int | None:
        """
        解析留痕规则下标（留痕规则优先口径，2026-12-18 拍板）。

        库内留痕规则的条件仍命中时，其前面含池槽位的人员规则让位——防止级联落定到
        后面规则的单，下一轮同步又被前面的池规则重新选人洗牌（前置纯静态规则确定性
        落人不拦截）。匹配口径与粘性守卫一致：留痕含
        semanticKey 时按 semanticKey 精确匹配（显示名重名/改名不误配），无 semanticKey
        的历史留痕按规则名匹配；仅人员规则（至少一个真实槽位）参与让位，纯状态规则
        产生的留痕不触发。条件求值异常按不命中处理（不让位）。

        :param rules: 规则列表。
        :param existing_ticket: 库内存量工单（None 无留痕，返回 None）。
        :param condition_fields: 条件求值字段字典。
        :return: 留痕规则下标（条件仍命中）；未找到/条件不命中返回 None（正常顺序求值）。
        """
        if existing_ticket is None:
            return None
        extra_data = getattr(existing_ticket, "extra_data", None)
        rule_mark = extra_data.get("assignment_rule_mark") if isinstance(extra_data, dict) else None
        if not isinstance(rule_mark, dict):
            return None
        marked_semantic = str(rule_mark.get("semanticKey") or "").strip()
        marked_name = str(rule_mark.get("rule") or "").strip()
        if not marked_semantic and not marked_name:
            return None
        for idx, rule in enumerate(rules or []):
            if not isinstance(rule, dict):
                continue
            # 纯状态规则不参与让位（其留痕来自状态命中，与人员分派无关）
            if not any(
                cls.is_configured_slot(rule.get(key))
                for key in ("currentAssignee", "firstLine", "internalOwner")
            ):
                continue
            if marked_semantic:
                if cls.semantic_key(rule) != marked_semantic:
                    continue
            elif str(rule.get("name") or "").strip() != marked_name:
                continue
            # 找到留痕规则：条件仍命中才让位（条件不再命中走正常顺序=纠错语义）
            condition = str(rule.get("condition") or "").strip()
            try:
                if bool(evaluate_ticket_condition(condition, condition_fields)):
                    return idx
            except SyntaxError as exc:
                logger.warning(
                    f"留痕规则条件语法错误，按不命中处理不让位: rule={rule.get('name') or '-'}, error={exc}"
                )
                return None
            except Exception as exc:
                logger.error(
                    f"留痕规则条件求值异常，按不命中处理不让位: rule={rule.get('name') or '-'}, error={exc}"
                )
                return None
            return None
        return None

    @classmethod
    def _resolve_pool_sticky_slots(
        cls,
        existing_ticket: Any,
        matched_rule_name: str,
        *,
        rule: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """
        解析本次命中规则下的池槽位粘性保留集合（同规则粘性口径，主链路/replay 共用）。

        粘性槽位三条件取交集：① 库内留痕规则名与本次命中同名；② 库内该槽位有系统
        用户(id>0 且名称非空)；③ 规则实际配置了该槽位且为池形态（纯状态规则/静态
        槽位规则粘性集合为空，人员零改动且不写 mark）。

        :param existing_ticket: 库内存量工单（None 返回空 → 不粘）。
        :param matched_rule_name: 本次命中的规则名。
        :param rule: 本次命中的规则配置（用于限定只有规则配置的池槽位才参与粘性）。
        :return: {角色键: {"userId","name"}} 需要粘性保留的池槽位集合（空字典=不粘）。
        """
        if existing_ticket is None:
            return {}
        extra_data = getattr(existing_ticket, "extra_data", None)
        rule_mark = extra_data.get("assignment_rule_mark") if isinstance(extra_data, dict) else None
        marked_rule = str((rule_mark or {}).get("rule") or "").strip() if isinstance(rule_mark, dict) else ""
        # 留痕规则名与本次命中不同（或无留痕）→ 不粘：池正常重选（规则切换的纠错语义）
        marked_semantic = str((rule_mark or {}).get("semanticKey") or "")
        if marked_semantic:
            if marked_semantic != cls.semantic_key(rule or {}):
                return {}
        elif not marked_rule or marked_rule != matched_rule_name:
            return {}
        slot_columns = cls._ASSIGNMENT_SLOT_COLUMNS
        sticky: dict[str, dict[str, Any]] = {}
        for role_key, (id_col, name_col) in slot_columns.items():
            # 条件③：规则必须配置了该槽位且为池形态（静态槽位不守卫；未配置槽位不粘）
            if not TicketSyncConfigService._is_assignment_pool_slot((rule or {}).get(role_key)):
                continue
            # 条件②：库内无人（id=0 或名称空）不粘——池正常选人补位
            # （人工清空处理人=显式要求重新分配）
            person_id = SyncUtil.safe_int(getattr(existing_ticket, id_col, None)) or 0
            person_name = str(getattr(existing_ticket, name_col, "") or "").strip()
            if person_id <= 0 or not person_name:
                continue
            identity = (extra_data.get("assignment_identity") or {}).get(role_key) or {}
            sticky[role_key] = {"userId": person_id, "name": person_name, "email": str(identity.get("email") or "")}

        return sticky

    @classmethod
    def resolve_ticket_assignment_person(cls, db: Session, person: Any) -> dict[str, Any] | None:
        """
        解析单个人员槽位：userId 优先（系统人员库），否则邮箱（先反查人员库，未命中按外部邮箱人）。

        槽位双形态（2026-12-09 负载均衡改造）：{"mode":"pool",...} 池形态走人员池
        负载均衡选人（统计在手非终态工单数分层随机，cap/兜底人口径见池服务）；
        {"userId","email"} 静态形态走原有单人选人。两种形态输出结构一致，
        下游（入库链路/replay/分派通知）零改动。

        :param db: 数据库会话。
        :param person: 人员槽位配置（池形态或 {"userId": 数字, "email": 文本}）。
        :return: {"userId", "name", "email", "source"}；槽位为空返回 None。
        """
        if not isinstance(person, dict):
            return None
        # 池形态：委托人员池负载均衡服务选人
        if TicketSyncConfigService._is_assignment_pool_slot(person):
            return TicketAssignmentPoolService.pick_from_pool(db, pool=person)
        return TicketAssignmentIdentityService.resolve_person(db, person)

    @staticmethod
    def is_configured_slot(slot: Any) -> bool:
        """识别真实人员配置，归一化的空占位不是清空指令。"""
        return isinstance(slot, dict) and bool(
            TicketSyncConfigService._is_assignment_pool_slot(slot)
            or SyncUtil.safe_int(slot.get("userId")) or str(slot.get("email") or "").strip()
        )

    @staticmethod
    def semantic_key(rule: dict[str, Any]) -> str:
        """只摘要规则行为，显示名和稳定标识改动均不引发人员池重派。"""
        semantic = {
            key: rule.get(key)
            for key in ("condition", "status", "currentAssignee", "firstLine", "internalOwner")
        }
        return hashlib.sha256(json.dumps(semantic, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
