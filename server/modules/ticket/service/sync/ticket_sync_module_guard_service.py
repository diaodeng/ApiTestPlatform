from dataclasses import dataclass
from typing import Any

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


@dataclass
class ModuleGuardDecision:
    """拉取场景模块未命中守卫判定结果。"""

    # True = 本次映射未命中时保留库内定案模块（不执行清空+写源原文）；False = 放行（维持现状）
    keep_internal: bool
    # 拦截原因（仅 keep_internal=True 时有值）
    reason: str
    # 判定审计（写 external_sync.moduleGuard，便于前端与排查还原口径；放行轮也写）
    audit: dict[str, Any]


class TicketSyncModuleGuardService:
    """
    SN/SG 拉取场景模块未命中守卫：库内已有定案模块（module_id 非空）时，
    映射未命中不清空不覆写模块三字段。

    背景：模块映射未命中 + moduleNameKeepRawOnMiss=true（默认现状）时，
    每个实际更新轮都会把 payload 的 module_id 清空、module_name 写回源系统
    原文（SG 队列文本/SN ticketModle）——人工编辑、AI 分类、回填任务补出的
    定案模块被下一轮无关字段变化的同步冲掉（INC00002409715 同族），
    群推送 contains(module_name,'POS') 类条件路由随之不命中
    （工单 00012148 实锤：AI 归类 POS-促销被 SG 同步覆写回队列原文）。

    判定口径（与状态守卫 TicketSyncStatusGuardService 同构）：
    - 仅 snow_pull / sg_pull 场景启用；external_sync 推送、bitable_pull、
      remote_pull 等其他场景不受守卫影响（直接放行且不写审计）；
    - 库内 module_id 非空（定案模块：映射命中/AI 分类/回填任务/人工编辑产物）
      且本轮走映射未命中路径 → 保留库内三字段；
    - 库内 module_id 为空（新单/从未定案）→ 放行，维持"写源原文可见"现状，
      原文仍可被回填任务/AI/人工后续定案；
    - 映射命中（moduleMappings/字典精确匹配）不走守卫（配置意志照常覆盖）；
    - moduleNameKeepRawOnMiss=false 时未命中本就走保留分支，守卫判定与
      分支行为天然一致，无需额外处理。

    审计说明：meta.source.moduleName 保持现状继续记录源原文（排查依据），
    守卫只保护 DB 模块三字段；meta 变更不进快照哈希白名单，无重同步循环风险。
    """

    # 拦截原因常量
    REASON_RESOLVED_MODULE_KEEP_ON_MISS = "resolved_module_keep_on_miss"
    # 守卫适用场景（与状态守卫 evaluate_main_flow 白名单同口径）
    GUARD_SCENES = ("snow_pull", "sg_pull")

    @classmethod
    def evaluate_main_flow(cls, *, ticket: Ticket | None, sync_scene: str) -> ModuleGuardDecision:
        """
        主同步链路（build_upsert_payload）守卫判定。

        只读存量工单 ORM 实体列，无快照时序要求（状态守卫须在 extra_data 合并前读取，
        本守卫无此约束）；判定在函数前部完成，供模块未命中分支使用。

        :param ticket: 存量工单实体（新建场景为 None）。
        :param sync_scene: 同步场景。
        :return: 判定结果（keep_internal=True 表示未命中分支应保留库内模块）。
        """
        if sync_scene not in cls.GUARD_SCENES:
            return ModuleGuardDecision(
                keep_internal=False, reason="", audit={"kept": False, "scope": sync_scene or "-"}
            )
        existing_module_id = SyncUtil.safe_int(getattr(ticket, "module_id", None)) if ticket else None
        keep = existing_module_id is not None
        audit = {
            "kept": keep,
            "reason": cls.REASON_RESOLVED_MODULE_KEEP_ON_MISS if keep else "",
            "internalModuleId": existing_module_id,
            "internalModuleName": str(getattr(ticket, "module_name", "") or "").strip() if ticket else "",
            "decidedAt": SyncUtil.now_iso(),
        }
        if keep:
            logger.info(
                f"模块守卫拦截未命中覆写: ticket_no={getattr(ticket, 'ticket_no', '')}, "
                f"库内定案模块({audit['internalModuleName']!r})保留, "
                f"本轮映射未命中的源原文不写入模块三字段"
            )
        return ModuleGuardDecision(keep_internal=keep, reason=audit["reason"], audit=audit)

    @classmethod
    def build_audit_with_context(
        cls,
        *,
        decision: ModuleGuardDecision,
        incoming_module_name: str,
        keep_raw_on_miss: bool,
        mapping_matched: bool,
    ) -> dict[str, Any]:
        """
        在 payload 组装尾部补全审计上下文（本轮入参信息，判定时还拿不到）。

        :param decision: 函数前部的守卫判定结果。
        :param incoming_module_name: 本轮映射未命中携带的源系统原文。
        :param keep_raw_on_miss: 模块未命中保留原始文本开关当轮取值。
        :param mapping_matched: 本轮模块映射是否命中（命中轮守卫不介入，仅记录）。
        :return: 补全后的审计字典。
        """
        return {
            **decision.audit,
            "incomingModuleName": str(incoming_module_name or "").strip(),
            "keepRawOnMiss": bool(keep_raw_on_miss),
            "mappingMatched": bool(mapping_matched),
        }
