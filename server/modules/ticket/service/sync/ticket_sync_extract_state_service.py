"""
工单同步统一提取状态服务。

负责构造稳定的提取源快照和提示词指纹，避免评论、同步时间等无关变化
导致重复调用统一提取 AI。

2026-11-16 起指纹口径重构：从"rawPayload 原始键 + 黑名单剔除噪声"改为
"外部字段映射快照（external_field_mapping）+ 业务键白名单"。
原因：黑名单无法穷举外部表格的元数据键（中文键如"更新时间"、错拼键如
"Last Modiied By"、CDN 轮换的 avatar_url），导致 sourceHash 每次不同、
缓存永不命中（prod 实锤单工单 3 天 34 次重复真实调用）。映射后的快照
只有内部语义键，噪声字段天然不在其中；工单状态流转（ticketStatus）
也不再触发重提取，分类与状态总结链路各自处理状态变化。
"""
from __future__ import annotations

import json
from typing import Any

from modules.ticket.util.sync_util import SyncUtil


class TicketSyncExtractStateService:
    """统一提取的 sourceHash/promptHash 和缓存判定。"""

    # 参与提取指纹的映射快照业务键白名单。
    # 只含承载提取输出（门店/机台/日志日期/版本号/分类/标题）来源的字段；
    # ticketStatus（状态流转不触发提取）、bitableRecordId/Url/createTime
    # （记录元数据）、人员/优先级（与提取输出无关）均不参与指纹。
    FINGERPRINT_MAPPING_KEYS = (
        "ticketStore",
        "ticketVender",
        "ticketModle",
        "ticketPos",
        "ticketSco",
        "l1Response",
        "stepReason",
        "reason",
    )
    # 历史黑名单保留作兜底：description 内嵌的结构化评论/同步噪声键
    # 不属于映射快照范畴，仍需在构造业务键集合时剔除。
    COMMENT_KEYS = {
        "comment",
        "comments",
        "commentlist",
        "comment_list",
        "_remote_sync_comments",
        "stepreason",
        "step_reason",
    }
    VOLATILE_KEYS = {
        "recordid",
        "record_id",
        "recordurl",
        "record_url",
        "synctime",
        "sync_time",
        "fetchedat",
        "fetched_at",
        "pulledat",
        "pulled_at",
        "lastmodifiedtime",
        "last_modified_time",
        "updatedat",
        "updated_at",
        "updatetime",
        "update_time",
    }

    @classmethod
    def _filter_payload(cls, value: Any, *, parent_key: str = "") -> Any:
        """递归删除评论、同步噪声和上次 AI/自动化派生状态。"""
        if isinstance(value, dict):
            filtered: dict[str, Any] = {}
            ignored_keys = {
                item.replace("_", "") for item in cls.COMMENT_KEYS
            } | {
                "aisyncextract",
                "aiextract",
                "logpullhints",
                "externalsync",
                "syncstate",
                "revision",
            }
            for key, item in value.items():
                normalized_key = str(key).replace("-", "_").lower()
                compact_key = normalized_key.replace("_", "")
                if compact_key in ignored_keys:
                    continue
                if normalized_key in cls.VOLATILE_KEYS:
                    continue
                filtered[key] = cls._filter_payload(item, parent_key=normalized_key)
            return filtered
        if isinstance(value, list):
            return [cls._filter_payload(item, parent_key=parent_key) for item in value]
        return value

    @classmethod
    def build_source_snapshot(
        cls,
        *,
        title: str,
        description: str,
        raw_payload: dict[str, Any] | None,
        source_fields: dict[str, Any] | None = None,
        mapping_snapshot: dict[str, Any] | None = None,
        image_info_text: str = "",
    ) -> dict[str, Any]:
        """
        构造不包含评论和同步噪声的稳定提取源快照。

        指纹主体 = 标题 + 描述 + 映射快照业务键白名单值（+ 附件识别文本，非空时纳入）；
        mapping_snapshot 缺失或业务键全空时回退旧的 rawPayload 过滤口径，
        保证 remote_sync 等快照未补齐通道的行为不回退。
        image_info_text 为空时不进快照，保持与旧口径完全一致（存量工单哈希不变）。
        """
        mapping_values = cls._extract_fingerprint_mapping_values(mapping_snapshot)
        normalized_image_text = str(image_info_text or "").strip()
        if mapping_values:
            snapshot = {
                "title": str(title or "").strip(),
                "description": str(description or "").strip(),
                "mappingFields": mapping_values,
            }
            if normalized_image_text:
                snapshot["imageInfo"] = normalized_image_text
            return snapshot
        snapshot = {
            "title": str(title or "").strip(),
            "description": str(description or "").strip(),
            "sourceFields": cls._filter_payload(source_fields if isinstance(source_fields, dict) else {}),
            "rawPayload": cls._filter_payload(raw_payload if isinstance(raw_payload, dict) else {}),
        }
        if normalized_image_text:
            snapshot["imageInfo"] = normalized_image_text
        return snapshot

    @classmethod
    def _extract_fingerprint_mapping_values(cls, mapping_snapshot: dict[str, Any] | None) -> dict[str, Any]:
        """
        从映射快照中抽取业务键白名单值。
        :param mapping_snapshot: extra_data.external_field_mapping 快照。
        :return: 业务键→值 字典；全部为空时返回空字典（回退旧口径的信号）。
        """
        if not isinstance(mapping_snapshot, dict) or not mapping_snapshot:
            return {}
        values: dict[str, Any] = {}
        for key in cls.FINGERPRINT_MAPPING_KEYS:
            item = mapping_snapshot.get(key)
            if item in (None, "", []):
                continue
            values[key] = cls._filter_payload(item)
        return values

    @classmethod
    def build_source_hash(
        cls,
        *,
        title: str,
        description: str,
        raw_payload: dict[str, Any] | None,
        source_fields: dict[str, Any] | None = None,
        mapping_snapshot: dict[str, Any] | None = None,
        image_info_text: str = "",
    ) -> tuple[dict[str, Any], str]:
        """构造提取源快照并计算稳定 SHA256（image_info_text 非空时纳入快照）。"""
        snapshot = cls.build_source_snapshot(
            title=title,
            description=description,
            raw_payload=raw_payload,
            source_fields=source_fields,
            mapping_snapshot=mapping_snapshot,
            image_info_text=image_info_text,
        )
        canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return snapshot, SyncUtil.text_sha256(canonical)

    @classmethod
    def build_prompt_hash(
        cls,
        *,
        prompt_code: str,
        prompt_content: str,
        extract_fields: list[str] | tuple[str, ...] | set[str],
        categories: list[str] | tuple[str, ...],
        provider_code: str,
        model_name: str,
    ) -> str:
        """按静态提示词和模型配置计算提示词指纹。"""
        payload = {
            "promptCode": str(prompt_code or "").strip(),
            "promptContent": str(prompt_content or ""),
            "extractFields": sorted(str(item or "").strip() for item in extract_fields if str(item or "").strip()),
            "categories": [str(item or "").strip() for item in categories if str(item or "").strip()],
            "providerCode": str(provider_code or "").strip(),
            "modelName": str(model_name or "").strip(),
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return SyncUtil.text_sha256(canonical)

    @classmethod
    def get_cache_hit(
        cls,
        cached_state: dict[str, Any] | None,
        *,
        source_hash: str,
        prompt_hash: str,
    ) -> dict[str, Any] | None:
        """读取同源且同提示词的成功提取结果，未命中返回 None。"""
        state = cached_state if isinstance(cached_state, dict) else {}
        meta = state.get("meta") if isinstance(state.get("meta"), dict) else {}
        result = state.get("result") if isinstance(state.get("result"), dict) else {}
        if not result or str(meta.get("sourceHash") or "") != source_hash:
            return None
        if str(meta.get("promptHash") or "") != prompt_hash:
            return None
        if meta.get("success") is False or meta.get("error"):
            return None
        return result
