"""
工单同步场景归属判定服务（跨拉取链路共享）。

背景：飞书多维表格拉取（bitable_pull）里的数据混有 SN（ServiceNow）与 SG 等上游来源，
多条拉取链路同拉一张工单会交叉覆盖。各拉取服务之间需要"让位"护栏：
存量单已由某条链路维护时，其他链路按冲突策略跳过。

设计要点（详见 wiki/features/ticket-sync-owner-filter-design.md）：
1. 渠道归属不落在 ticket.source 列（该列语义是 external_sync/manual/excel），
   而是读 extra_data.external_sync.sync_state.sync_scene；
2. 历史工单无 sync_scene 时按 external_sync.sourceSystem 推断，
   推断口径统一收敛在本服务，各拉取服务不再各自维护一份；
3. 单号前缀判定基于上游平台标准号段（如 SN 的 INC/SCTASK），
   用于拦截"存量单还没有归属标记"的记录。
"""

from typing import Any

from modules.ticket.entity.do.ticket_do import Ticket


class TicketSyncOwnerService:
    """
    工单同步场景归属判定服务。

    供 bitable_pull / snow_pull（后续含 SG 直连）等拉取服务共享：
    resolve_ticket_sync_scene 判定存量单归属场景，
    resolve_scene_owner_conflict 输出"让位"结论，
    matches_number_prefix 做单号标准号段前缀匹配。
    """

    # 历史工单无 sync_scene 时按 sourceSystem 推断的映射（与群推送场景推断同口径）
    SOURCE_SYSTEM_SCENE_MAP = {
        "feishu_bitable_pull": "bitable_pull",
        "snow_pull": "snow_pull",
        "sg_pull": "sg_pull",
    }

    @classmethod
    def resolve_ticket_sync_scene(cls, ticket: Ticket | None) -> str:
        """
        判定存量工单的同步场景归属。

        实现过程：
        1. 优先读 extra_data.external_sync.sync_state.sync_scene（每次入库都会刷新）；
        2. 历史工单无 sync_scene 时按 external_sync.sourceSystem 推断；
        3. 两者都取不到时返回空串（视为无归属，不拦截）。

        :param ticket: 已存在工单。
        :return: 归属场景编码（bitable_pull/snow_pull 等），无法判定时为空串。
        """
        if not ticket or not isinstance(ticket.extra_data, dict):
            return ""
        external_sync = ticket.extra_data.get("external_sync")
        if not isinstance(external_sync, dict):
            return ""
        sync_state = external_sync.get("sync_state") if isinstance(external_sync.get("sync_state"), dict) else {}
        scene = str(sync_state.get("sync_scene") or "").strip()
        if scene:
            return scene
        # 历史工单无 sync_scene 时按来源系统推断
        source_system = str(external_sync.get("sourceSystem") or "").strip()
        return cls.SOURCE_SYSTEM_SCENE_MAP.get(source_system, "")

    @classmethod
    def resolve_scene_owner_conflict(
        cls,
        ticket: Ticket | None,
        *,
        owner_scene: str,
        conflict_policy: str,
        skip_reason: str,
    ) -> tuple[bool, str]:
        """
        来源冲突"让位"检查：存量工单归属指定场景且策略为 skip 时跳过。

        实现过程：
        1. conflict_policy 非 skip（即 overwrite）时直接放行；
        2. resolve_ticket_sync_scene 判定存量单归属；
        3. 归属场景与 owner_scene 一致时返回跳过及原因，否则放行。

        :param ticket: 已存在工单。
        :param owner_scene: 当前链路要让位给的归属场景（如 snow_pull）。
        :param conflict_policy: 冲突策略（skip/overwrite）。
        :param skip_reason: 命中时的跳过原因编码（如 bitable_conflict_snow_owner）。
        :return: (是否跳过, 原因)。
        """
        if str(conflict_policy or "").strip().lower() != "skip":
            return False, ""
        scene = cls.resolve_ticket_sync_scene(ticket)
        if scene and scene == str(owner_scene or "").strip():
            return True, skip_reason
        return False, ""

    @classmethod
    def matches_number_prefix(cls, ticket_no: Any, prefixes: list[str] | None) -> bool:
        """
        判断单号是否命中上游平台标准号段前缀（大小写不敏感）。

        实现过程：单号与前缀列表均去空白并转大写后做 startswith 匹配，
        单号为空或前缀列表为空时一律返回 False（不拦截）。

        :param ticket_no: 工单号（可为任意原始值）。
        :param prefixes: 允许的前缀清单（如 ["INC", "SCTASK"]）。
        :return: 是否命中任一前缀。
        """
        normalized_no = str(ticket_no or "").strip().upper()
        if not normalized_no:
            return False
        normalized_prefixes = [str(item or "").strip().upper() for item in (prefixes or [])]
        return any(prefix and normalized_no.startswith(prefix) for prefix in normalized_prefixes)
