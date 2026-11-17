"""旧分类候选清单配置化与归一化收紧单测。

2026-11-12 改造背景：category_name 候选清单原硬编码在 TicketLightAiService.TICKET_CATEGORY_CANDIDATES，
归一化兜底 `_normalize_ticket_category(raw) or raw` 会把 AI 预设外自由文本原样写入
category_name，污染统计维度。本次改造：
1. 候选清单下沉为配置 statClassification.categories（可视化维护）；
2. 新增 statClassification.autoExpandCategory 开关（默认否）：AI 返回预设外分类时
   自动加入候选清单并采用，关闭时按留空处理；
3. 归一化收紧：识别失败的分类文本不再原样保留，统一返回空字符串。
"""
import unittest

from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


class TicketCategoryCandidatesConfigTests(unittest.TestCase):
    """配置层：候选清单归一化与默认值。"""

    def test_default_config_contains_legacy_candidates_and_switch(self):
        """默认配置包含历史 11 项候选与关闭状态的自动扩展开关。"""
        config = TicketSyncConfigService.default_stat_classification_config()
        self.assertEqual(
            list(config["categories"]),
            list(TicketLightAiService.TICKET_CATEGORY_CANDIDATES),
        )
        self.assertFalse(config["autoExpandCategory"])

    def test_normalize_candidates_dedup_and_trim(self):
        """候选清单归一化：去空、去重、裁剪空白、保序。"""
        result = TicketSyncConfigService.normalize_ticket_category_candidates(
            ["券", " 券 ", "", None, "促销", "POS卡死"]
        )
        self.assertEqual(result, ["券", "促销", "POS卡死"])

    def test_normalize_candidates_fallback_when_empty_or_invalid(self):
        """空列表/非法输入回退默认清单。"""
        self.assertEqual(
            TicketSyncConfigService.normalize_ticket_category_candidates([]),
            list(TicketSyncConfigService.DEFAULT_TICKET_CATEGORY_CANDIDATES),
        )
        self.assertEqual(
            TicketSyncConfigService.normalize_ticket_category_candidates("not-a-list"),
            list(TicketSyncConfigService.DEFAULT_TICKET_CATEGORY_CANDIDATES),
        )

    def test_stat_classification_normalize_keeps_categories_and_switch(self):
        """statClassification 整段归一化保留 categories 与 autoExpandCategory。"""
        normalized = TicketSyncConfigService.normalize_stat_classification_config(
            {"categories": ["券", "库存"], "autoExpandCategory": True}
        )
        self.assertEqual(normalized["categories"], ["券", "库存"])
        self.assertTrue(normalized["autoExpandCategory"])


class TicketCategoryReadConfigTests(unittest.TestCase):
    """AI 服务层：从配置读取候选与开关。"""

    def test_get_candidates_from_config(self):
        """配置存在时优先使用配置清单。"""
        config = {"statClassification": {"categories": ["券", "库存问题"]}}
        self.assertEqual(
            TicketLightAiService.get_ticket_category_candidates(config),
            ("券", "库存问题"),
        )

    def test_get_candidates_fallback_without_config(self):
        """配置缺失/空清单回退类常量默认清单。"""
        self.assertEqual(
            TicketLightAiService.get_ticket_category_candidates(None),
            TicketLightAiService.TICKET_CATEGORY_CANDIDATES,
        )
        self.assertEqual(
            TicketLightAiService.get_ticket_category_candidates({"statClassification": {"categories": []}}),
            TicketLightAiService.TICKET_CATEGORY_CANDIDATES,
        )

    def test_auto_expand_default_off(self):
        """自动扩展开关默认关闭，非法输入也视为关闭。"""
        self.assertFalse(TicketLightAiService.is_category_auto_expand_enabled(None))
        self.assertFalse(TicketLightAiService.is_category_auto_expand_enabled({}))
        self.assertFalse(
            TicketLightAiService.is_category_auto_expand_enabled({"statClassification": {"autoExpandCategory": 0}})
        )
        self.assertTrue(
            TicketLightAiService.is_category_auto_expand_enabled({"statClassification": {"autoExpandCategory": True}})
        )


class TicketCategoryNormalizeTightenedTests(unittest.TestCase):
    """归一化收紧：预设外文本不再原样保留。"""

    def test_known_candidate_still_normalized(self):
        """预设内分类正常识别（精确与双向包含匹配）。"""
        self.assertEqual(TicketLightAiService._normalize_ticket_category("券"), "券")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("POS客户端"), "POS客户端")
        # 包含匹配：返回文本含候选关键词（如"POS客户端无法扫码"命中"POS客户端"）
        self.assertEqual(TicketLightAiService._normalize_ticket_category("POS客户端异常"), "POS客户端")

    def test_variant_text_after_alias_removal(self):
        """2026-11-13 删除别名表后的变体行为：

        双向包含匹配（候选 in 返回文本 或 返回文本 in 候选）会兜住部分变体——
        "日结算"含"日结"、"优惠券"含"券"、"客户端"是"POS客户端"子串，仍被采用；
        这是两级匹配的固有语义，不是别名表在起作用。
        真正无包含关系的变体（死机/support/promotion）判为预设外返回空，
        改由 autoExpandCategory 开关决定入清单或留空。
        """
        # 包含匹配兜住的变体（与别名表无关，删表前后行为一致）
        self.assertEqual(TicketLightAiService._normalize_ticket_category("日结算"), "日结")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("优惠券"), "券")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("客户端"), "POS客户端")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("eservice"), "eservice")
        # 无包含关系的变体：判为预设外（旧别名表分别映射为 POS卡死/支持类/促销，现返回空）
        self.assertEqual(TicketLightAiService._normalize_ticket_category("死机"), "")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("support"), "")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("promotion"), "")

    def test_unknown_category_returns_empty_instead_of_raw(self):
        """预设外自由文本返回空字符串（旧兜底会把原文写入库）。"""
        self.assertEqual(TicketLightAiService._normalize_ticket_category("库存问题"), "")
        self.assertEqual(TicketLightAiService._normalize_ticket_category("支付异常"), "")

    def test_unknown_category_matched_against_config_candidates(self):
        """传入配置候选后，配置内新增分类可被识别。"""
        self.assertEqual(
            TicketLightAiService._normalize_ticket_category("库存问题", candidates=("券", "库存问题")),
            "库存问题",
        )
        self.assertEqual(
            TicketLightAiService._normalize_ticket_category("支付异常", candidates=("券", "库存问题")),
            "",
        )

    def test_empty_input_returns_empty(self):
        """空输入返回空字符串。"""
        self.assertEqual(TicketLightAiService._normalize_ticket_category(""), "")
        self.assertEqual(TicketLightAiService._normalize_ticket_category(None), "")


if __name__ == "__main__":
    unittest.main()
