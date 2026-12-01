"""
工单同步场景归属判定（owner filter）测试。

覆盖：共享归属判定服务（scene 读取/历史单推断/前缀匹配）、
bitable 拉取侧对称冲突检查矩阵、bitablePull 新配置项归一化。
"""

from types import SimpleNamespace

from modules.ticket.service.sync.ticket_bitable_pull_service import TicketBitablePullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_owner_service import TicketSyncOwnerService


def _ticket_with_scene(scene: str) -> SimpleNamespace:
    """构造带 sync_scene 的存量工单桩。"""
    return SimpleNamespace(
        extra_data={"external_sync": {"sync_state": {"sync_scene": scene}}}
    )


def _ticket_with_source_system(source_system: str) -> SimpleNamespace:
    """构造仅带 sourceSystem 的历史工单桩（无 sync_scene）。"""
    return SimpleNamespace(extra_data={"external_sync": {"sourceSystem": source_system}})


def _sync_object(ticket_no: str) -> SimpleNamespace:
    """构造拉取转换后的同步对象桩。"""
    return SimpleNamespace(ticket_no=ticket_no, extra_data={})


class TestResolveTicketSyncScene:
    """存量单归属场景判定测试。"""

    def test_reads_sync_scene_first(self):
        """优先读 sync_state.sync_scene。"""
        assert TicketSyncOwnerService.resolve_ticket_sync_scene(_ticket_with_scene("snow_pull")) == "snow_pull"

    def test_infers_scene_from_source_system(self):
        """历史工单无 sync_scene 时按 sourceSystem 推断。"""
        assert (
            TicketSyncOwnerService.resolve_ticket_sync_scene(_ticket_with_source_system("feishu_bitable_pull"))
            == "bitable_pull"
        )
        assert (
            TicketSyncOwnerService.resolve_ticket_sync_scene(_ticket_with_source_system("snow_pull")) == "snow_pull"
        )

    def test_unknown_source_system_returns_empty(self):
        """未知来源系统与无标记工单视为无归属。"""
        assert TicketSyncOwnerService.resolve_ticket_sync_scene(_ticket_with_source_system("other_system")) == ""
        assert TicketSyncOwnerService.resolve_ticket_sync_scene(None) == ""
        assert TicketSyncOwnerService.resolve_ticket_sync_scene(SimpleNamespace(extra_data={})) == ""


class TestResolveSceneOwnerConflict:
    """共享"让位"冲突检查测试。"""

    def test_skips_when_owned_by_scene(self):
        """策略 skip 且存量单归属目标场景时跳过并返回原因。"""
        should_skip, reason = TicketSyncOwnerService.resolve_scene_owner_conflict(
            _ticket_with_scene("snow_pull"),
            owner_scene="snow_pull",
            conflict_policy="skip",
            skip_reason="bitable_conflict_snow_owner",
        )
        assert should_skip is True
        assert reason == "bitable_conflict_snow_owner"

    def test_overwrite_policy_never_skips(self):
        """策略 overwrite 时无论归属一律放行。"""
        should_skip, _ = TicketSyncOwnerService.resolve_scene_owner_conflict(
            _ticket_with_scene("snow_pull"),
            owner_scene="snow_pull",
            conflict_policy="overwrite",
            skip_reason="bitable_conflict_snow_owner",
        )
        assert should_skip is False

    def test_other_scene_not_conflict(self):
        """归属场景不一致（含无标记工单）不触发冲突。"""
        should_skip, _ = TicketSyncOwnerService.resolve_scene_owner_conflict(
            _ticket_with_scene("bitable_pull"),
            owner_scene="snow_pull",
            conflict_policy="skip",
            skip_reason="bitable_conflict_snow_owner",
        )
        assert should_skip is False
        should_skip, _ = TicketSyncOwnerService.resolve_scene_owner_conflict(
            None,
            owner_scene="snow_pull",
            conflict_policy="skip",
            skip_reason="bitable_conflict_snow_owner",
        )
        assert should_skip is False


class TestMatchesNumberPrefix:
    """单号标准号段前缀匹配测试。"""

    def test_matches_case_insensitive(self):
        """前缀匹配大小写不敏感并忽略首尾空白。"""
        assert TicketSyncOwnerService.matches_number_prefix("inc0000123", ["INC", "SCTASK"]) is True
        assert TicketSyncOwnerService.matches_number_prefix(" SCTASK0042123 ", ["inc", "sctask"]) is True

    def test_no_match_for_other_numbers(self):
        """非 SN 号段（如 SG 单）不命中。"""
        assert TicketSyncOwnerService.matches_number_prefix("SG20261201-001", ["INC", "SCTASK"]) is False

    def test_empty_inputs_never_match(self):
        """单号或前缀清单为空时不拦截。"""
        assert TicketSyncOwnerService.matches_number_prefix("", ["INC"]) is False
        assert TicketSyncOwnerService.matches_number_prefix("INC0001", []) is False
        assert TicketSyncOwnerService.matches_number_prefix("INC0001", None) is False


class TestResolveBitablePullConflict:
    """bitable 拉取侧对称冲突检查矩阵测试。"""

    def test_skip_by_number_prefix(self):
        """单号命中 SN 号段即跳过（无论存量单是否存在）。"""
        should_skip, reason = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=None,
            sync_object=_sync_object("INC00001513626"),
            conflict_policy="skip",
            skip_number_prefixes=["INC", "SCTASK"],
        )
        assert should_skip is True
        assert reason == "bitable_conflict_snow_prefix"

    def test_skip_by_owner_scene(self):
        """单号非 SN 号段但存量单归 snow_pull 维护时跳过。"""
        should_skip, reason = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=_ticket_with_scene("snow_pull"),
            sync_object=_sync_object("SG20261201-001"),
            conflict_policy="skip",
            skip_number_prefixes=["INC", "SCTASK"],
        )
        assert should_skip is True
        assert reason == "bitable_conflict_snow_owner"

    def test_pass_through_for_sg_only_ticket(self):
        """SG-only 新单（非 SN 号段、无归属冲突）正常放行。"""
        should_skip, reason = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=None,
            sync_object=_sync_object("SG20261201-001"),
            conflict_policy="skip",
            skip_number_prefixes=["INC", "SCTASK"],
        )
        assert should_skip is False
        assert reason == ""

    def test_pass_through_for_bitable_owned_ticket(self):
        """bitable 自维护的存量单正常放行。"""
        should_skip, _ = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=_ticket_with_scene("bitable_pull"),
            sync_object=_sync_object("SG20261201-001"),
            conflict_policy="skip",
            skip_number_prefixes=["INC", "SCTASK"],
        )
        assert should_skip is False

    def test_overwrite_policy_passes_everything(self):
        """策略 overwrite 时前缀命中与归属命中均放行。"""
        should_skip, _ = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=_ticket_with_scene("snow_pull"),
            sync_object=_sync_object("INC00001513626"),
            conflict_policy="overwrite",
            skip_number_prefixes=["INC", "SCTASK"],
        )
        assert should_skip is False

    def test_empty_prefix_list_disables_prefix_layer(self):
        """前缀清单为空时前缀层失效，仅场景归属层生效。"""
        should_skip, reason = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=None,
            sync_object=_sync_object("INC00001513626"),
            conflict_policy="skip",
            skip_number_prefixes=[],
        )
        assert should_skip is False
        should_skip, reason = TicketBitablePullService.resolve_bitable_pull_conflict(
            existing_ticket=_ticket_with_scene("snow_pull"),
            sync_object=_sync_object("INC00001513626"),
            conflict_policy="skip",
            skip_number_prefixes=[],
        )
        assert should_skip is True
        assert reason == "bitable_conflict_snow_owner"


class TestBitablePullConfigNormalization:
    """bitablePull 新配置项归一化测试。"""

    def _normalize(self, override: dict) -> dict:
        return TicketSyncConfigService.normalize_bitable_pull_config(
            override, feishu_auth={}, bitable_common={}
        )

    def test_defaults_include_conflict_keys(self):
        """默认配置包含冲突策略与 SN 号段前缀。"""
        config = self._normalize({})
        assert config["conflictPolicy"] == "skip"
        assert config["skipNumberPrefixes"] == ["INC", "SCTASK"]

    def test_invalid_conflict_policy_falls_back_to_skip(self):
        """非法冲突策略回退 skip（保守默认防交叉覆盖）。"""
        config = self._normalize({"conflictPolicy": "bad"})
        assert config["conflictPolicy"] == "skip"

    def test_prefixes_normalized_to_uppercase(self):
        """前缀清单去空白、统一大写并剔除空项。"""
        config = self._normalize({"skipNumberPrefixes": [" inc ", "", "sctask", "  "]})
        assert config["skipNumberPrefixes"] == ["INC", "SCTASK"]

    def test_non_list_prefixes_treated_as_unconfigured(self):
        """非列表前缀输入视为未配置（前缀过滤层关闭，仅场景归属层生效）。"""
        config = self._normalize({"skipNumberPrefixes": "INC"})
        assert config["skipNumberPrefixes"] == []
