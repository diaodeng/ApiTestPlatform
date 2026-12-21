"""直连工单的局部更新，不经过人员路由、AI 和群推送。"""

import asyncio
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_resolution_service import TicketResolutionService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_external_sla_util import SN_SLA_KEYS
from utils.log_util import logger


class TicketPullSnapshotService:
    """对相同快照重算处理范围，避免配置变化、转回和 SLA 更新被哈希拦截。"""

    STATE_FIELDS = frozenset({"status", "handlingRequired", "resolved_at", "customerExternalStatus", "ticketStatus"})
    TYPE_FIELDS = frozenset({"externalTicketType", "externalTicketTypeName", "externalTicketTypeRaw"})
    CLOCK_FIELDS = frozenset({"slaCountdown", "slaRemainingSeconds", "slaOverdue", "slaFetchedAt"})

    @classmethod
    def refresh(
        cls,
        db: Session,
        ticket: Ticket,
        scene: str,
        incoming: dict,
        pull: dict,
    ) -> None:
        """仅更新本次确实观测到的值，写前核验来源和业务快照。"""
        ticket_id = ticket.ticket_id
        key = "sg_otrs_pull" if scene == "sg_pull" else "service_now_pull"
        new = incoming.get("external_field_mapping") or {}
        config = TicketSyncConfigService.load_sync_config_sync(db)
        latest = TicketDao.get_ticket_for_update_sync(db, ticket_id)
        extra = dict(getattr(latest, "extra_data", None) or {})
        stored = extra.get(key) or {}
        if (
            not latest
            or (extra.get("external_sync") or {}).get("sourceSystem") != scene
            or any(stored.get(k) != (incoming.get(key) or {}).get(k) for k in ("snapshotHash", "recordId"))
        ):
            db.rollback()
            logger.info(f"跳过过期工单快照: id={ticket_id}, scene={scene}")
            return
        previous = extra.get("external_field_mapping") or {}
        mapping = {**previous, **new}
        if scene == "snow_pull":
            for field in SN_SLA_KEYS:
                if field in previous:
                    mapping[field] = previous[field]
            mapping["externalGroupInScope"] = new.get("externalGroupInScope")
            # 上次按号未找到、本次已看见，不能继续沿用“不可见”派生出的转出。
            returned = (extra.get("snowReconcile") or {}).get("lastProbeFound") is False
            mapping = TicketExternalFactsService.refresh_customer_status(mapping, {} if returned else previous)
        updates: dict[str, Any] = {}
        extra["external_field_mapping"] = mapping
        updates["extra_data"] = extra
        config = {**config, "snowPull" if scene == "snow_pull" else "sgPull": pull}
        TicketStatusTransitionService.observe(
            db, latest, updates, config, scene, datetime.now(),
            source_record=(incoming.get("raw_payload") or {}).get("record"),
        )
        changed = {key for key in mapping if mapping.get(key) != previous.get(key)}
        lookup_time = TicketResolutionService.needs_lookup(mapping, extra)
        if not changed and len(updates) == 1 and extra == latest.extra_data:
            db.rollback()
            if lookup_time:
                cls.write_fields(db, latest, scene, frozenset({"resolved_at"}), pull)
            return
        if lookup_time:
            changed.add("resolved_at")
        extra["external_field_mapping"] = mapping
        TicketDao.update_ticket_sync(db, ticket_id, {**updates, "extra_data": extra})
        db.commit()
        writable = cls.STATE_FIELDS | cls.TYPE_FIELDS
        if scene == "sg_pull":
            writable |= cls.CLOCK_FIELDS | {"slaDueAt", "slaTimeBasis", "slaDueAtEstimated", "slaRawText"}
        fields = frozenset(changed | set(updates) | {"status"}) & writable
        if fields:
            cls.write_fields(db, latest, scene, fields, pull)

    @staticmethod
    def write_fields(db: Session, ticket: Ticket, scene: str, fields: frozenset[str], pull: dict) -> None:
        """只回写已配置的既有列，不新增记录或触发通知。"""
        wb = pull.get("bitableWriteback") or {}
        if not wb.get("enabled") or not any(m.get("ticketField") in fields for m in wb.get("fieldMappings") or []):
            return
        result = asyncio.run(
            TicketSnowBitableWritebackService.writeback_for_ticket_async(
                db,
                ticket,
                sync_scene=scene,
                only_fields=fields,
            )
        )
        logger.info(f"工单局部回写: id={ticket.ticket_id}, scene={scene}, reason={result.get('reason') or 'updated'}")
