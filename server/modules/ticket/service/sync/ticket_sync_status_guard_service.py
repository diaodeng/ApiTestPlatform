from dataclasses import dataclass
from typing import Any

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


@dataclass
class StatusGuardDecision:
    """SN 状态文本变更守卫判定结果。"""

    # True = 拦截本次状态写入（保留库内状态）；False = 放行（SN 状态确实变化或首次同步）
    keep_internal: bool
    # 拦截原因（仅 keep_internal=True 时有值）
    reason: str
    # 判定审计（写 external_sync.statusGuard，便于前端与排查还原口径）
    audit: dict[str, Any]


class TicketSyncStatusGuardService:
    """
    SN 状态文本变更守卫：只有 SN 侧状态文本相对上次同步发生变化时，才允许覆写内部状态。

    背景：SN 拉取的快照去重基于 17 字段白名单（标题/描述/人员/模块等），任一字段变化都会
    重新入库并把映射后的状态无条件覆写到工单上——即使 SN 的状态文本一个字都没变。
    内部人工改过状态后，一次无关字段的同步就会把内部状态打回 SN 映射值（复写）。

    判定依据（无需新建表/列，全部来自现库数据）：
    - 本次 SN 状态文本：sync_object.extra_data.external_field_mapping.ticketStatus
      （SN 拉取构建 sync_object 时原样写入，对账链路为 SN 记录的 state 字段）；
    - 上次 SN 状态文本：ticket.extra_data.external_field_mapping.ticketStatus
      （上次同步沉淀的原始文本；注意必须在本次 incoming 合并覆盖之前读取）；
    - 对账链路的 legacy 单上次文本来自 bitable 而非 SN，两者不可比，改由对账回刷时
      自行沉淀 snowReconcile.lastSnState 供下次比较（首次无记录时放行）。

    判定口径：
    - 两侧文本均非空且相等 → SN 状态没变 → 拦截状态写入，其他字段照常更新；
    - 任一侧为空（首次同步/老数据无快照/配置移除了 state 映射）→ 放行（保守，维持现状）；
    - 文本不等 → SN 状态真的变了（如关闭/取消）→ 放行，按 statusMappings 映射覆盖。

    适用范围：仅 snow_pull 场景的主链路 + 对账链路 legacy 回刷；external_sync 推送、
    bitable_pull、remote_pull 等其他同步场景不受守卫影响。
    """

    # SN 原始状态文本在 external_field_mapping 快照中的键（SN 拉取与 bitable 拉取同键名）
    STATUS_TEXT_SNAPSHOT_KEY = "ticketStatus"
    # 对账回刷沉淀"上次 SN state 文本"的键（位于 extra_data.snowReconcile）
    RECONCILE_LAST_STATE_KEY = "lastSnState"
    # 拦截原因常量
    REASON_STATUS_TEXT_UNCHANGED = "snow_status_text_unchanged"
    # 强制状态同步放行原因（任务参数 forceStatusSync）：绕过"文本未变化"拦截，
    # 内部状态与回写状态列都按最新外部文本正确映射写入（修复/订正场景用）
    REASON_FORCE_STATUS_SYNC = "force_status_sync"

    @classmethod
    def resolve_incoming_status_text(cls, sync_object: Any) -> str:
        """
        读取本次同步携带的 SN 原始状态文本。

        :param sync_object: 外部同步入参模型。
        :return: 状态原始文本，取不到返回空串。
        """
        extra_data = getattr(sync_object, "extra_data", None)
        if not isinstance(extra_data, dict):
            return ""
        mapping = extra_data.get("external_field_mapping")
        if not isinstance(mapping, dict):
            return ""
        return str(mapping.get(cls.STATUS_TEXT_SNAPSHOT_KEY) or "").strip()

    @classmethod
    def resolve_previous_status_text(cls, ticket: Ticket | None) -> str:
        """
        读取存量工单沉淀的上次 SN 原始状态文本。

        必须在本次 incoming extra_data 合并覆盖之前、基于 DAO 查出的存量实体读取。

        :param ticket: 存量工单实体，新建场景为 None。
        :return: 上次状态原始文本，取不到返回空串。
        """
        if ticket is None or not isinstance(ticket.extra_data, dict):
            return ""
        mapping = ticket.extra_data.get("external_field_mapping")
        if not isinstance(mapping, dict):
            return ""
        return str(mapping.get(cls.STATUS_TEXT_SNAPSHOT_KEY) or "").strip()

    @classmethod
    def evaluate_main_flow(
        cls,
        *,
        ticket: Ticket | None,
        sync_object: Any,
        incoming_mapped_status: str,
        sync_scene: str,
        force_status_sync: bool = False,
    ) -> StatusGuardDecision:
        """
        主同步链路（build_upsert_payload）守卫判定。

        仅 snow_pull / sg_pull 场景启用（两个外部拉取链路的状态文本都沉淀在
        external_field_mapping.ticketStatus 快照键，判定数据同构）；其余场景直接放行
        且不写审计，保持各链路口径独立。

        force_status_sync（任务参数 forceStatusSync）：强制放行状态写入，内部状态按
        本次映射结果落库（订正/修复场景）；审计 reason 记 force_status_sync 供回写
        状态列闸门联动打开（回写读审计 kept=false 即放行）。

        :param ticket: 存量工单实体（新建场景为 None）。
        :param sync_object: 本次外部同步入参。
        :param incoming_mapped_status: 本次映射后的内部状态码（detected.status，含规则复写后的值），
            仅用于审计记录，判定本身基于原始文本。
        :param sync_scene: 同步场景。
        :param force_status_sync: 是否强制状态同步（跳过"文本未变化"拦截）。
        :return: 判定结果。
        """
        incoming_text = cls.resolve_incoming_status_text(sync_object)
        previous_text = cls.resolve_previous_status_text(ticket)
        if sync_scene not in ("snow_pull", "sg_pull"):
            return StatusGuardDecision(
                keep_internal=False, reason="", audit={"kept": False, "scope": sync_scene or "-"}
            )
        if force_status_sync:
            audit = {
                "kept": False,
                "reason": cls.REASON_FORCE_STATUS_SYNC,
                "incomingStatusText": incoming_text,
                "previousStatusText": previous_text,
                "incomingMappedStatus": str(incoming_mapped_status or "").strip(),
                "internalStatus": str(getattr(ticket, "status", "") or "").strip(),
                "force": True,
                "decidedAt": SyncUtil.now_iso(),
            }
            logger.info(
                f"SN状态守卫强制放行: ticket_no={getattr(sync_object, 'ticket_no', '')}, "
                f"force_status_sync=true, SN状态文本({incoming_text!r}), "
                f"本次映射结果({audit['incomingMappedStatus']!r})强制写入"
            )
            return StatusGuardDecision(keep_internal=False, reason=cls.REASON_FORCE_STATUS_SYNC, audit=audit)
        keep, reason = cls._compare_status_text(incoming_text=incoming_text, previous_text=previous_text)
        audit = {
            "kept": keep,
            "reason": reason,
            "incomingStatusText": incoming_text,
            "previousStatusText": previous_text,
            "incomingMappedStatus": str(incoming_mapped_status or "").strip(),
            "internalStatus": str(getattr(ticket, "status", "") or "").strip(),
            "decidedAt": SyncUtil.now_iso(),
        }
        if keep:
            logger.info(
                f"SN状态守卫拦截状态复写: ticket_no={getattr(sync_object, 'ticket_no', '')}, "
                f"SN状态文本未变化({incoming_text!r}), 保留内部状态({audit['internalStatus']!r}), "
                f"本次映射结果({audit['incomingMappedStatus']!r})不写入"
            )
        return StatusGuardDecision(keep_internal=keep, reason=reason, audit=audit)

    @classmethod
    def evaluate_reconcile_flow(
        cls, *, ticket: Ticket | None, sn_state_text: str, force_status_sync: bool = False
    ) -> tuple[bool, str, str]:
        """
        对账链路 legacy 终态回刷守卫判定。

        legacy 单上次状态文本来自 bitable，与 SN state 不可比，改比较上次对账沉淀的
        snowReconcile.lastSnState；首次回刷（无沉淀）放行。
        force_status_sync（任务参数 forceStatusSync）：强制放行（订正/修复场景）。

        :param ticket: 存量工单实体（由调用方查询，None 时放行）。
        :param sn_state_text: 本次对账反查到的 SN state 文本。
        :param force_status_sync: 是否强制状态同步（跳过"文本未变化"拦截）。
        :return: (是否拦截, 拦截原因, 上次沉淀的 SN state 文本)。
        """
        previous_state = ""
        if ticket is not None and isinstance(ticket.extra_data, dict):
            reconcile_audit = ticket.extra_data.get("snowReconcile")
            if isinstance(reconcile_audit, dict):
                previous_state = str(reconcile_audit.get(cls.RECONCILE_LAST_STATE_KEY) or "").strip()
        if force_status_sync:
            return False, cls.REASON_FORCE_STATUS_SYNC, previous_state
        keep, reason = cls._compare_status_text(incoming_text=sn_state_text, previous_text=previous_state)
        return keep, reason, previous_state

    @classmethod
    def build_reconcile_audit_patch(
        cls,
        *,
        base_audit: dict[str, Any],
        sn_state_text: str,
        kept_internal: bool,
    ) -> dict[str, Any]:
        """
        构造对账审计块的增量补丁：沉淀本次 SN state 文本供下次守卫比较。

        :param base_audit: _apply_direct_status_update 已构造的 snowReconcile 审计块。
        :param sn_state_text: 本次对账读到的 SN state 文本。
        :param kept_internal: 本次守卫是否拦截（拦截时也要沉淀文本，保证口径连续）。
        :return: 追加 lastSnState 后的审计块。
        """
        return {
            **base_audit,
            cls.RECONCILE_LAST_STATE_KEY: str(sn_state_text or "").strip(),
            "statusGuardKept": bool(kept_internal),
        }

    @classmethod
    def _compare_status_text(cls, *, incoming_text: str, previous_text: str) -> tuple[bool, str]:
        """
        核心比较：两侧文本均非空且相等才拦截；任一侧为空放行（保守维持现状）。

        :param incoming_text: 本次外部状态原始文本。
        :param previous_text: 上次沉淀的外部状态原始文本。
        :return: (是否拦截, 拦截原因)。
        """
        incoming = str(incoming_text or "").strip()
        previous = str(previous_text or "").strip()
        if not incoming or not previous:
            return False, ""
        if incoming == previous:
            return True, cls.REASON_STATUS_TEXT_UNCHANGED
        return False, ""
