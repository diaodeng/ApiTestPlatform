"""门店级联提取测试。

覆盖 2026-12-03 门店提取松绑定案的三块新能力：
1. 候选键提取 util：门店原文形态谱系（括号编码/Store号/前缀编码/裸数字/字母码）、
   报告人快照、图片识别结构化字段，与办公室编码排除；
2. 级联解析服务：四级联口径（sap精确/去字母/倒数234位唯一/parent）与歧义不选值；
3. storeExtractionConfig 配置段归一化（默认值兜底、布尔清洗、候选上限钳制）。

规律依据（prod 实测）见 wiki/log.md：Wellcome 系 sap=21xxxx 倒数第2-3-4位=门店号，
7-Eleven 系 sap=4位（门店号3位+尾缀1位，同门店号多 sap 歧义），org_no 与 sap 数字无关联。
"""
import unittest

from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig
from modules.ticket.service.sync.ticket_store_cascade_service import TicketStoreCascadeService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from modules.ticket.util.ticket_store_candidate_util import (
    extract_candidates_from_image_json,
    extract_candidates_from_reporter,
    extract_candidates_from_store_text,
    merge_candidates,
)


def _store(
    org_no: str,
    sap_org_no: str,
    org_name: str = "",
    parent_org_no: str | None = None,
) -> TicketLogPullStoreConfig:
    """构造门店配置行（绕过 ORM 默认值，仅设级联用到的字段）。"""
    row = TicketLogPullStoreConfig()
    row.org_no = org_no
    row.sap_org_no = sap_org_no
    row.org_name = org_name
    row.parent_org_no = parent_org_no
    row.vender_no = "5"
    row.environment = "PROD"
    return row


class StoreCandidateUtilTests(unittest.TestCase):
    """候选键提取 util 的形态谱系测试。"""

    def test_bracket_code_digits(self):
        """括号编码形态：数字段产出（1449F→1449 走 sap 精确）；
        字母原文 9 位去连字符仍超候选上限，字母门店（3A25 类）由前缀/字母码路径覆盖。"""
        candidates = extract_candidates_from_store_text("1449 Thomson Road (SEHK-1449F)")
        keys = [c.key for c in candidates]
        self.assertIn("1449", keys)

    def test_alpha_store_code_via_prefix(self):
        """字母门店编码：SG7E-3A25（数字开头字母码）由前缀编码路径产出完整码。"""
        candidates = extract_candidates_from_store_text("SG7E-3A25")
        self.assertEqual(candidates[0].key, "3A25")

    def test_store_n_pattern(self):
        """Store N 形态：SEHK Store 1449*2 / SMMO Store 023。"""
        candidates = extract_candidates_from_store_text("SEHK Store 1180*1*C")
        self.assertEqual(candidates[0].key, "1180")
        candidates2 = extract_candidates_from_store_text("SMMO Store 023 - Ocean Garden")
        self.assertEqual(candidates2[0].key, "023")

    def test_prefix_code_pattern(self):
        """前缀编码形态：SG7E-3955。"""
        candidates = extract_candidates_from_store_text("SG7E-3955")
        self.assertIn("3955", [c.key for c in candidates])

    def test_alpha_code(self):
        """字母门店编码：3A25（SG 711）、S048（SG H&B）。"""
        candidates = extract_candidates_from_store_text("SG7E-3A25")
        self.assertIn("3A25", [c.key for c in candidates])
        candidates2 = extract_candidates_from_store_text("S048")
        self.assertIn("S048", [c.key for c in candidates2])

    def test_bare_digits(self):
        """裸数字 sap：1180 与 210062（prod 实测 6 位 sap=21xxxx，u_site 裸 6 位即完整 sap）。"""
        candidates = extract_candidates_from_store_text("1180")
        self.assertEqual([c.key for c in candidates], ["1180"])
        candidates2 = extract_candidates_from_store_text("210062")
        self.assertEqual([c.key for c in candidates2], ["210062"])

    def test_office_code_excluded(self):
        """办公室/SSC 编码排除：SSPH-0002C 不产候选。"""
        candidates = extract_candidates_from_store_text("Podium West Tower (SSPH-0002C)")
        self.assertEqual([c.key for c in candidates], [])

    def test_reporter_candidates(self):
        """报告人快照：SEHK Store 1449*2 产候选；普通人名不产。"""
        candidates = extract_candidates_from_reporter("SEHK Store 1449*2")
        self.assertEqual([c.key for c in candidates], ["1449"])
        self.assertEqual(extract_candidates_from_reporter("John Loid Bucton"), [])

    def test_image_candidates(self):
        """图片结构化字段：storeNo 产候选；门店名称（非编码形态）不产。"""
        candidates = extract_candidates_from_image_json({"storeNo": "8555", "storeName": "北京一店"})
        self.assertEqual([c.key for c in candidates], ["8555"])
        candidates2 = extract_candidates_from_image_json({"storeNo": "", "storeName": "Tampines Mall"})
        self.assertEqual([c.key for c in candidates2], [])

    def test_merge_dedup_preserves_order(self):
        """合并去重保序：先出现者优先（门店原文 > 图片 > AI）。"""
        merged = merge_candidates(
            extract_candidates_from_store_text("SEHK Store 1180"),
            extract_candidates_from_image_json({"storeNo": "1180", "storeName": ""}),
        )
        self.assertEqual([c.key for c in merged], ["1180"])


class StoreCascadeServiceTests(unittest.TestCase):
    """级联解析服务四级联口径测试。"""

    def setUp(self):
        """构造 Wellcome 型商家池：6位 sap，倒数234位=门店号，org 独立编号。"""
        self.stores = [
            _store("516", "211961", "PROSPEROUS GARDEN"),
            _store("547", "213546", "AP LEI CHAU"),
            _store("485", "210062", "CAUSEWAY BAY"),
            _store("544074", "370239", "Ocean Garden", parent_org_no="370239"),
        ]

    def test_sap_exact(self):
        """口径1：sap 精确（含前导零补齐）。"""
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("210062"), self.stores
        )
        self.assertTrue(result.matched)
        self.assertEqual(result.matched_via, "sap_exact")
        self.assertEqual(result.org_no, "485")

    def test_tail3_unique(self):
        """口径3：倒数第2-3-4位唯一命中（Wellcome 型）。"""
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("WEHK Store 196"), self.stores
        )
        self.assertTrue(result.matched)
        self.assertEqual(result.matched_via, "sap_tail3_unique")
        self.assertEqual(result.org_no, "516")
        self.assertEqual(result.org_name, "PROSPEROUS GARDEN")

    def test_tail3_ambiguous_skipped(self):
        """口径3歧义：同门店号多个 sap（7-Eleven 型多楼层）不静默选值。"""
        seven_stores = [
            _store("445044", "4044"),
            _store("446044", "4044", org_name="另一家同门店号"),
        ]
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("WEHK Store 044"), seven_stores
        )
        self.assertFalse(result.matched)

    def test_parent_fallback(self):
        """口径4：parent 上家补零命中（用户口径：候选门店号前面补零对齐上家门店号长度）。
        上家 0123（4位），候选 123 补零后命中；parent 的 sap 尾3位≠123 防止 tail3 抢先。"""
        stores = self.stores + [_store("222", "775566", "Parent Test", parent_org_no="0123")]
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("SMMO Store 123 - Ocean Garden"), stores
        )
        self.assertTrue(result.matched)
        self.assertEqual(result.matched_via, "parent")
        self.assertEqual(result.org_no, "222")

    def test_tail3_disabled(self):
        """tail3Enabled=False 时不走倒数234位口径。"""
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("WEHK Store 196"), self.stores, tail3_enabled=False
        )
        self.assertFalse(result.matched)

    def test_no_match_keeps_unmatched(self):
        """全口径未命中：matched=False，不产出 org_no。"""
        result = TicketStoreCascadeService.resolve_cascade(
            extract_candidates_from_store_text("9999"), self.stores
        )
        self.assertFalse(result.matched)


class StoreExtractionConfigTests(unittest.TestCase):
    """storeExtractionConfig 配置段归一化测试。"""

    def test_default_config(self):
        """默认值：关闭、三候选子开关开、上限8。"""
        config = TicketSyncConfigService.default_store_extraction_config()
        self.assertFalse(config["enabled"])
        self.assertTrue(config["tail3Enabled"])
        self.assertTrue(config["reporterCandidatesEnabled"])
        self.assertTrue(config["imageStoreCandidatesEnabled"])
        self.assertEqual(config["maxCandidates"], 8)

    def test_default_sync_config_contains_section(self):
        """default_sync_config 含该段（保存其他段时不被冲掉）。"""
        config = TicketSyncConfigService.default_sync_config()
        self.assertIn("storeExtractionConfig", config)
        self.assertEqual(config["storeExtractionConfig"]["maxCandidates"], 8)

    def test_normalize_clamps_max_candidates(self):
        """候选上限钳制：99→20（上限）；0/非法→8（非法值回退默认，与 timeoutSec 风格一致）。"""
        config = TicketSyncConfigService.normalize_sync_config({"storeExtractionConfig": {"maxCandidates": 99}})
        self.assertEqual(config["storeExtractionConfig"]["maxCandidates"], 20)
        config2 = TicketSyncConfigService.normalize_sync_config({"storeExtractionConfig": {"maxCandidates": 0}})
        self.assertEqual(config2["storeExtractionConfig"]["maxCandidates"], 8)
        config3 = TicketSyncConfigService.normalize_sync_config({"storeExtractionConfig": {"maxCandidates": "abc"}})
        self.assertEqual(config3["storeExtractionConfig"]["maxCandidates"], 8)

    def test_normalize_bool_coercion(self):
        """布尔字段字符串/数字清洗。"""
        config = TicketSyncConfigService.normalize_sync_config(
            {"storeExtractionConfig": {"enabled": "true", "tail3Enabled": 0}}
        )
        self.assertTrue(config["storeExtractionConfig"]["enabled"])
        self.assertFalse(config["storeExtractionConfig"]["tail3Enabled"])


class ResolveStoreEmptyOnMissTests(unittest.TestCase):
    """resolve_store_by_external_value 失败契约测试（2026-12-04 修正）。

    背景（阿里云 SN 工单 AI 分析断链排查）：失败契约历史上为"原样透传门店原文"，
    导致 detect_fields 的级联补位条件 `if not store_id and ticket_store` 永假、
    门店级联提取成为死代码。修正为失败返回 ("", "") 后级联可真实触发。
    """

    def test_miss_returns_empty_not_passthrough(self):
        """无商家/候选非唯一时返回空串，不再把门店原文塞进 store_id。"""
        # 无商家：返回空。
        self.assertEqual(
            TicketSyncFieldMappingService.resolve_store_by_external_value(
                None, vendor_id=None, ticket_store="FWD Tower (DHHK-0001C)"
            ),
            ("", ""),
        )

    def test_unique_candidate_still_maps(self):
        """唯一候选仍正常映射（成功路径不因契约修正变化）。"""
        stores = [
            _store("446329", "1171", "Ping Hay House, Tai Ping Estate"),
        ]

        class _SingleQuery:
            """单行查询桩：filter 返回自身，all 返回给定行。"""

            def __init__(self, rows):
                self._rows = rows

            def filter(self, *args, **kwargs):
                return self

            def order_by(self, *args, **kwargs):
                return self

            def all(self):
                return self._rows

        class _Db:
            def __init__(self, rows):
                self._rows = rows

            def query(self, *_args, **_kwargs):
                return _SingleQuery(self._rows)

        store_id, store_name = TicketSyncFieldMappingService.resolve_store_by_external_value(
            _Db(stores), vendor_id=59108, ticket_store="1171", environment="PROD"
        )
        self.assertEqual(store_id, "446329")
        self.assertEqual(store_name, "Ping Hay House, Tai Ping Estate")


if __name__ == "__main__":
    unittest.main()
