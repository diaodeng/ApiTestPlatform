"""模块补齐后的人员规则重放，统一身份快照、状态守卫与变更角色。"""
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import TicketStatusHistory
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketAssignmentReplayService:
    """仅重算当前规则的自动决策，保留无法证明来源的历史人员。"""

    @classmethod
    def replay_assignment_after_module_fill(
        cls,
        db: Session,
        ticket: Any,
        *,
        config: dict[str, Any] | None = None,
        full_recompute: bool = False,
    ) -> dict[str, Any] | None:
        """按补齐后的模块重放三槽位；状态通过守卫并维护状态历史，异常回滚。

        :param full_recompute: 覆盖模式（表格模块覆盖系统模块）触发的完整重求值——
            允许规则复写已有人员（模块变化可能命中完全不同的池/规则）；
            false 保持既有补空口径（模块是补出来的，不动已有处理人，只补空槽位）。
            实际语义由 _replay_locked 的锁内最新行判定承接，本开关只透传。
        """
        config = config if isinstance(config, dict) else TicketSyncConfigService.load_sync_config_sync(db)
        assignments = config.get("ticketAssignments") or {}
        previous_state = (getattr(ticket, "extra_data", None) or {}).get("rule_status_state") or {}
        if (not assignments.get("enabled") or not assignments.get("rules")) and not previous_state.get("active"):
            return None
        try:
            # 必须读取锁内最新 ORM，不能以调用方传入的旧 JSON 覆盖 SLA/ACK 等并发写入。
            latest_ticket = TicketDao.get_ticket_for_update_sync(db, ticket.ticket_id)
            if latest_ticket is None:
                db.rollback()
                logger.info(f"人员规则重放跳过已不存在工单: ticket_id={ticket.ticket_id}")
                return None
            result = cls._replay_locked(db, latest_ticket, config=config, full_recompute=full_recompute)
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise

    @classmethod
    def _replay_locked(
        cls, db: Session, ticket: Any, *, config: dict[str, Any], full_recompute: bool = False
    ) -> dict[str, Any] | None:
        """锁内基于最新行重新求值，仅合并人员身份与规则留痕两个本域 JSON 块。

        full_recompute=true（覆盖模式）时跳过"来源未知且已有处理人不重放"的守卫——
        表格覆盖模块是显式配置意志，即使工单人员是人工指派的也按新模块重求值。
        """
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        mark = extra.get("assignment_rule_mark") or {}
        current_id = SyncUtil.safe_int(getattr(ticket, "current_assignee_id", None)) or 0
        current_name = str(getattr(ticket, "current_assignee_name", "") or "")
        meta = extra.get("external_sync") or {}
        sync_state = meta.get("sync_state") or {}
        source = str(sync_state.get("sync_scene") or meta.get("system") or meta.get("sourceSystem") or "")
        if not source and "service_now_pull" in extra:
            source = "snow_pull"
        if not source and "sg_otrs_pull" in extra:
            source = "sg_pull"
        direct_pull = source in {"snow_pull", "sg_pull"}
        if not direct_pull and not mark and (current_id > 0 or not current_name) and not full_recompute:
            logger.info(f"人员规则重放跳过来源未知工单: ticket_id={ticket.ticket_id}, reason=assignment_origin_unknown")
            return None
        mapping = extra.get("external_field_mapping") or {}
        if (direct_pull and mapping.get("handlingReason") not in (None, "disabled")
                and mapping.get("handlingRequired") is not True):
            logger.info(f"跳过人员重放: id={ticket.ticket_id}, 原因=无需处理或范围未知")
            return None
        fields = {
            "module_id": getattr(ticket, "module_id", None),
            "module_name": str(getattr(ticket, "module_name", "") or ""),
            "module_code": str(getattr(ticket, "module_code", "") or ""),
            "project_id": getattr(ticket, "project_id", None),
            "merchant_name": str(getattr(ticket, "merchant_name", "") or ""),
            "status": str(getattr(ticket, "status", "") or ""),
            "sourceSystem": source,
            **mapping,
            **TicketExternalFactsService.from_mapping(mapping, source).condition_fields(),
        }
        for role, id_col in (
            ("current_assignee", "current_assignee_id"),
            ("first_line_assignee", "first_line_assignee_id"),
            ("internal_owner", "internal_owner_id"),
        ):
            fields[f"internal_{role}_id"] = SyncUtil.safe_int(getattr(ticket, id_col, None)) or None
        decision = TicketAssignmentDecisionService.decide(
            db,
            direct_pull=direct_pull,
            assignment_config=config.get("ticketAssignments") or {},
            condition_fields=fields,
            existing_ticket=ticket,
        )
        result = decision.assignment
        previous_rule_status = extra.get("rule_status_state")
        rule_status = TicketAssignmentDecisionService.resolve_rule_status(result, previous_rule_status)
        extra["rule_status_state"] = rule_status.state
        if not result and not (isinstance(previous_rule_status, dict) and previous_rule_status.get("active")):
            return None
        no_match = result is None
        result = result or {}
        identities = dict(extra.get("assignment_identity") or {})
        updates: dict[str, Any] = {}
        changed_roles = []
        emails = {}
        for role, id_col, name_col, email_key in (
            ("currentAssignee", "current_assignee_id", "current_assignee_name", "currentAssigneeEmail"),
            ("firstLine", "first_line_assignee_id", "first_line_assignee_name", "firstLineAssigneeEmail"),
            ("internalOwner", "internal_owner_id", "internal_owner_name", "internalOwnerEmail"),
        ):
            person = (result.get("roles") or {}).get(role)
            if not isinstance(person, dict):
                continue
            identity = {
                "ruleKey": (result.get("matchedRule") or {}).get("semanticKey"),
                "userId": SyncUtil.safe_int(person.get("userId")) or None,
                "name": str(person.get("name") or ""),
                "email": str(person.get("email") or ""),
            }
            old_identity = (
                getattr(ticket, id_col, None),
                str(getattr(ticket, name_col, "") or ""),
                (identities.get(role) or {}).get("email", ""),
            )
            new_identity = (identity["userId"], identity["name"], identity["email"])
            if old_identity != new_identity:
                changed_roles.append(role)
            updates[id_col] = identity["userId"]
            updates[name_col] = identity["name"]
            identities[role] = identity
            emails[email_key] = identity["email"]
        status = rule_status.status
        status_changed = bool(rule_status.apply and status != getattr(ticket, "status", ""))
        if status_changed:
            updates["status"] = status
        next_mark = {
            "rule": (result.get("matchedRule") or {}).get("name", ""),
            "semanticKey": (result.get("matchedRule") or {}).get("semanticKey", ""),
            "replayedAt": SyncUtil.now_iso(),
        }
        if result.get("roles"):
            extra["assignment_rule_mark"] = next_mark
        extra["assignment_identity"] = identities
        updates.update(extra_data=extra, update_by="system", update_time=datetime.now())
        TicketDao.update_ticket_sync(db, ticket.ticket_id, updates)
        if status_changed:
            now = datetime.now()
            TicketDao.close_open_status_history_sync(db, ticket.ticket_id, now)
            TicketDao.add_status_history_sync(
                db,
                TicketStatusHistory(
                    ticket_id=ticket.ticket_id,
                    from_status=ticket.status,
                    to_status=status,
                    operator_id=0,
                    operator_name="system",
                    started_at=now,
                    comment="模块补齐后人员规则重放",
                ),
            )
        if no_match:
            logger.info(f"规则状态退出: ticket_id={ticket.ticket_id}, active=False")
            return None
        result.update(
            changed=bool(changed_roles or status_changed),
            changedRoles=changed_roles,
            appliedEmails=emails,
            statusApplied=status_changed,
            guardRelaxed=bool(mark),
        )
        logger.info(
            f"模块补齐人员规则重放完成: ticket_id={ticket.ticket_id}, "
            f"changed_roles={changed_roles}, status_applied={status_changed}"
        )
        return result
