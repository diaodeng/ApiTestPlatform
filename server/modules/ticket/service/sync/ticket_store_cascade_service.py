"""门店级联解析服务。

门店提取规则松绑（2026-12-03 定案）：在既有"sap_org_no 精确等值查表"之外，增加
多口径级联查表，把门店原文中的编码、图片识别结构化 storeNo、AI 提取值统一仲裁。

级联口径（按序短路，多候选唯一才采纳，与既有 ambiguous 拦截语义一致）：
1. sap 精确：候选键 == sap_org_no（含前导零补齐 4 位）；
2. sap 去字母：候选键剔除字母后的数字 == sap_org_no；
3. sap 倒数第2-3-4位：候选键 3 位数字 == sap[-4:-1]，仅当商家池内该口径唯一
   （Wellcome/MO 711 等尾缀商家专属，7-Eleven 系多楼层歧义自动跳过）；
4. parent 上家：候选键 == parent_org_no（含前导零补齐）。

org_no 与 sap 数字无关联（prod 实测 0%），任何口径命中后返回的都是配置表的 org_no，
天然落入 org_no 空间，与 resolve_store_by_external_value 的输出语义一致。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig
from modules.ticket.util.ticket_store_candidate_util import StoreCandidate


@dataclass
class CascadeResolution:
    """级联解析结果：命中口径、来源与审计明细。"""

    org_no: str = ""
    org_name: str = ""
    sap_org_no: str = ""
    matched_via: str = ""  # 命中口径：sap_exact/sap_alpha_strip/sap_tail3_unique/parent
    source: str = ""  # 命中候选的来源标签（bracket_code_digits/image_store_no 等）
    candidate_key: str = ""  # 命中的候选键原文
    tried: list[dict] = field(default_factory=list)  # 全部尝试明细（审计用）

    @property
    def matched(self) -> bool:
        """是否唯一命中。"""
        return bool(self.org_no) and bool(self.matched_via)

    def as_dict(self) -> dict:
        """转 dict（审计落库用）。"""
        return {
            "orgNo": self.org_no,
            "orgName": self.org_name,
            "sapOrgNo": self.sap_org_no,
            "matchedVia": self.matched_via,
            "source": self.source,
            "candidateKey": self.candidate_key,
            "tried": self.tried,
        }


class TicketStoreCascadeService:
    """门店级联解析：候选键 × 门店配置池的确定性查表仲裁。"""

    @classmethod
    def build_vendor_index(
        cls,
        stores: list[TicketLogPullStoreConfig],
    ) -> dict:
        """
        构建商家门店配置索引（一次载入，级联复用）。

        :param stores: 该商家+环境下的门店配置行（调用方负责过滤 vender_no/environment）
        :return: 索引 dict：sap_exact/sap_strip_alpha/sap_tail3/parent_org 各口径映射
        """
        sap_exact: dict[str, dict[str, set[str]]] = {}
        sap_strip_alpha: dict[str, dict[str, set[str]]] = {}
        sap_tail3: dict[str, dict[str, set[str]]] = {}
        parent_org: dict[str, dict[str, set[str]]] = {}
        meta: dict[str, dict[str, TicketLogPullStoreConfig]] = {}
        for row in stores or []:
            org_no = str(row.org_no or "").strip()
            sap = str(row.sap_org_no or "").strip()
            parent = str(row.parent_org_no or "").strip()
            if sap:
                # 同 sap 多 org（跨环境历史行）时按 org 集合聚合，唯一才采纳。
                sap_exact.setdefault(sap, {}).setdefault(org_no, set()).add(org_no)
                meta.setdefault(sap, {})[org_no] = row
                digits = "".join(ch for ch in sap if ch.isdigit())
                if digits and digits != sap:
                    sap_strip_alpha.setdefault(digits, {}).setdefault(org_no, set()).add(org_no)
                    meta.setdefault(f"strip:{digits}", {})[org_no] = row
                if len(sap) >= 4:
                    tail3 = sap[-4:-1]
                    sap_tail3.setdefault(tail3, {}).setdefault(org_no, set()).add(org_no)
                    meta.setdefault(f"tail3:{tail3}", {})[org_no] = row
            if parent:
                parent_org.setdefault(parent, {}).setdefault(org_no, set()).add(org_no)
                # 补零双向：parent 去前导零（候选不带零直查）+ parent 4位补零形态
                # （候选短门店号 zfill 后查，对应"上家门店号长度前面补零"口径）。
                stripped = parent.lstrip("0")
                if stripped and stripped != parent:
                    parent_org.setdefault(stripped, {}).setdefault(org_no, set()).add(org_no)
                z4 = parent.zfill(4)
                if z4 != parent:
                    parent_org.setdefault(z4, {}).setdefault(org_no, set()).add(org_no)
                meta.setdefault(f"parent:{parent}", {})[org_no] = row
        return {
            "sap_exact": sap_exact,
            "sap_strip_alpha": sap_strip_alpha,
            "sap_tail3": sap_tail3,
            "parent_org": parent_org,
            "meta": meta,
        }

    @classmethod
    def _pick_unique_org(cls, org_map: dict[str, set[str]]) -> str | None:
        """从 {org_no: 占位集合} 中取唯一 org_no；0 个或多个返回 None。"""
        orgs = {org for org in (org_map or {}) if org}
        if len(orgs) == 1:
            return next(iter(orgs))
        return None

    @classmethod
    def _resolve_by_key(
        cls,
        candidate: StoreCandidate,
        index: dict,
        tail3_enabled: bool,
    ) -> CascadeResolution:
        """
        用单个候选键跑四级联口径，返回首个唯一命中。

        :param candidate: 候选键
        :param index: build_vendor_index 产物
        :param tail3_enabled: 是否启用"倒数第2-3-4位"口径（商家池内歧义自动跳过）
        :return: 级联结果（未命中时 matched=False，tried 记录全部尝试）
        """
        resolution = CascadeResolution()
        key = candidate.key

        # 口径1：sap 精确；数字键不足 4 位时补前导零再试（0662→0662、361→0361 场景兜底）。
        for probe in (key, key.zfill(4)) if key.isdigit() else (key,):
            org_map = index["sap_exact"].get(probe)
            resolution.tried.append({"via": "sap_exact", "probe": probe, "hit": bool(org_map)})
            if org_map:
                unique_org = cls._pick_unique_org(org_map)
                if unique_org:
                    row = index["meta"].get(probe, {}).get(unique_org)
                    resolution.org_no = unique_org
                    resolution.org_name = str(row.org_name or "").strip() if row else ""
                    resolution.sap_org_no = str(row.sap_org_no or "").strip() if row else ""
                    resolution.matched_via = "sap_exact"
                    resolution.source = candidate.source
                    resolution.candidate_key = key
                    return resolution

        # 口径2：sap 去字母（1449F→1449 已在提取侧处理，这里兜底字母编码直查）。
        if key.isdigit():
            org_map = index["sap_strip_alpha"].get(key)
            resolution.tried.append({"via": "sap_strip_alpha", "probe": key, "hit": bool(org_map)})
            if org_map:
                unique_org = cls._pick_unique_org(org_map)
                if unique_org:
                    row = index["meta"].get(f"strip:{key}", {}).get(unique_org)
                    resolution.org_no = unique_org
                    resolution.org_name = str(row.org_name or "").strip() if row else ""
                    resolution.sap_org_no = str(row.sap_org_no or "").strip() if row else ""
                    resolution.matched_via = "sap_strip_alpha"
                    resolution.source = candidate.source
                    resolution.candidate_key = key
                    return resolution

        # 口径3：sap 倒数第2-3-4位（3位数字键）。商家池内歧义时该口径不命中（不静默选值）。
        if tail3_enabled and key.isdigit() and len(key) == 3:
            org_map = index["sap_tail3"].get(key)
            resolution.tried.append({"via": "sap_tail3_unique", "probe": key, "hit": bool(org_map)})
            if org_map:
                unique_org = cls._pick_unique_org(org_map)
                if unique_org:
                    row = index["meta"].get(f"tail3:{key}", {}).get(unique_org)
                    resolution.org_no = unique_org
                    resolution.org_name = str(row.org_name or "").strip() if row else ""
                    resolution.sap_org_no = str(row.sap_org_no or "").strip() if row else ""
                    resolution.matched_via = "sap_tail3_unique"
                    resolution.source = candidate.source
                    resolution.candidate_key = key
                    return resolution

        # 口径4：parent 上家（含前导零补齐；候选侧 zfill 对齐"上家门店号长度前面补零"）。
        parent_probes = [key, key.lstrip("0")]
        if key.isdigit():
            parent_probes.append(key.zfill(4))
        for probe in parent_probes:
            if not probe:
                continue
            org_map = index["parent_org"].get(probe)
            resolution.tried.append({"via": "parent", "probe": probe, "hit": bool(org_map)})
            if org_map:
                unique_org = cls._pick_unique_org(org_map)
                if unique_org:
                    row = index["meta"].get(f"parent:{probe}", {}).get(unique_org)
                    resolution.org_no = unique_org
                    resolution.org_name = str(row.org_name or "").strip() if row else ""
                    resolution.sap_org_no = str(row.sap_org_no or "").strip() if row else ""
                    resolution.matched_via = "parent"
                    resolution.source = candidate.source
                    resolution.candidate_key = key
                    return resolution

        return resolution

    @classmethod
    def resolve_cascade(
        cls,
        candidates: list[StoreCandidate],
        stores: list[TicketLogPullStoreConfig],
        *,
        tail3_enabled: bool = True,
    ) -> CascadeResolution:
        """
        对候选键列表跑级联解析，返回首个唯一命中。

        候选顺序即来源优先级（调用方用 merge_candidates 保证）：门店原文编码优先，
        图片 storeNo 次之，AI 提取最后兜底。任一候选唯一命中即短路返回。
        :param candidates: 候选键列表
        :param stores: 该商家+环境下的门店配置行
        :param tail3_enabled: 是否启用倒数第2-3-4位口径（按商家池唯一性自动防歧义）
        :return: 级联结果（未命中时 matched=False）
        """
        if not candidates or not stores:
            return CascadeResolution()
        index = cls.build_vendor_index(stores)
        # tail3 口径按"商家池内是否唯一"预判：整池构建一次索引后逐键尝试时，
        # 歧义桶在 _pick_unique_org 层自然返回 None，无需全局禁用。
        for candidate in candidates:
            resolution = cls._resolve_by_key(candidate, index, tail3_enabled)
            if resolution.matched:
                return resolution
        # 全部候选未命中：返回最后一次尝试的审计明细（保留 tried 链路）。
        return resolution
