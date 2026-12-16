"""
ServiceNow 回写多维表格（snowPull.bitableWriteback）服务测试。

覆盖：配置归一化、回写跳过口径（开关/映射/条件/配置完整性）、记录定位与缓存回退、
字段值转换（单选 valueMap/人员 open_id/日期毫秒戳）、diff 防环、dryRun 演练、留痕。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
    TicketSnowBitableWritebackService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _writeback_config(**overrides) -> dict:
    """构造归一化后的回写配置（默认值 + 指定覆盖）。"""
    config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
        {
            "enabled": True,
            "appToken": "app_x",
            "tableId": "tbl_x",
            "fieldMappings": [
                {"bitableField": "状态", "ticketField": "status", "valueType": "single_select",
                 "valueMap": {"processing": "处理中"}},
                {"bitableField": "处理人", "ticketField": "current_assignee_name", "valueType": "user",
                 "emailField": "current_assignee_email"},
            ],
        }
    )
    config.update(overrides)
    return config


def _ticket(**overrides) -> SimpleNamespace:
    """构造工单 ORM 替身（含回写读取用字段）。"""
    base = {
        "ticket_id": 1,
        "ticket_no": "INC00002500001",
        "title": "测试工单",
        "status": "processing",
        "current_assignee_name": "张三",
        "current_assignee_email": "zhangsan@example.com",
        "extra_data": {},
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class TestNormalizeWritebackConfig:
    """回写配置归一化测试。"""

    def test_defaults(self):
        """默认值应为：关闭、演练开、field_match 模式、查不到新增。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
        assert config["enabled"] is False
        assert config["dryRun"] is True
        assert config["lookup"]["mode"] == "field_match"
        assert config["lookup"]["bitableField"] == "工单编号"
        assert config["lookup"]["ticketField"] == "ticket_no"
        assert config["createWhenMissing"] is True
        assert config["fieldMappings"] == []

    def test_normalizes_field_mappings(self):
        """映射归一化：剔除空行、valueType 非法回退 text、valueMap 剔除空键值。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config({
            "enabled": True,
            "fieldMappings": [
                {"bitableField": "状态", "ticketField": "status", "valueType": "BAD",
                 "valueMap": {"processing": "处理中", "": "x", "closed": ""}},
                {"bitableField": "", "ticketField": "title"},
                "not-a-dict",
            ],
        })
        assert len(config["fieldMappings"]) == 1
        row = config["fieldMappings"][0]
        assert row["valueType"] == "text"
        assert row["valueMap"] == {"processing": "处理中"}

    def test_lookup_mode_invalid_fallback(self):
        """查找模式非法值回退 field_match。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config({
            "lookup": {"mode": "magic"},
        })
        assert config["lookup"]["mode"] == "field_match"


class TestWritebackGuards:
    """回写跳过口径测试。"""

    @pytest.mark.asyncio
    async def test_disabled_skips(self):
        """开关关闭直接跳过且不外呼。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config({"enabled": False})
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["skipped"] is True
        assert summary["reason"] == ""

    @pytest.mark.asyncio
    async def test_empty_mappings_skips(self):
        """无字段映射跳过。"""
        config = _writeback_config(fieldMappings=[])
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["reason"] == "fieldMappings_empty"

    @pytest.mark.asyncio
    async def test_condition_not_matched_skips(self):
        """条件表达式不命中跳过。"""
        config = _writeback_config(condition="status == 'closed'")
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(status="processing"), sync_scene="snow_pull"
            )
        assert summary["reason"] == "condition_not_matched"

    @pytest.mark.asyncio
    async def test_condition_matched_proceeds_to_diff(self):
        """条件命中且记录现值一致时 diff 为空、不发写请求（no_diff）。"""
        config = _writeback_config(condition="status == 'processing'")
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("rec_1", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch.object(
            TicketSnowBitableWritebackService, "_read_record_fields_async",
            return_value={"状态": "处理中", "处理人": [{"id": "ou_zhang"}]},
        ), patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["reason"] == "no_diff"
        assert summary["updated"] is False


class TestValueConverters:
    """字段值转换测试。"""

    def test_single_select_uses_value_map(self):
        """单选：内部值经 valueMap 映射为选项文本。"""
        result = TicketSnowBitableWritebackService._convert_single_select(
            "processing",
            {"valueMap": {"processing": "处理中"}},
            "状态",
            {},
        )
        assert result == "处理中"

    def test_single_select_rejects_text_not_in_choices(self):
        """单选：映射文本不在目标表选项集合时返回 None。"""
        field_meta = {
            "状态": {"property": {"options": [{"name": "处理中"}, {"name": "已关闭"}]}}
        }
        result = TicketSnowBitableWritebackService._convert_single_select(
            "processing",
            {"valueMap": {"processing": "不存在选项"}},
            "状态",
            field_meta,
        )
        assert result is None

    def test_single_select_fallback_to_raw_value(self):
        """单选：无映射条目时回退原值（配置者直接用与选项一致的内部值）。"""
        result = TicketSnowBitableWritebackService._convert_single_select(
            "处理中", {"valueMap": {}}, "状态", {}
        )
        assert result == "处理中"

    def test_date_from_datetime(self):
        """日期：datetime 转毫秒时间戳。"""
        dt = datetime(2026, 12, 4, 10, 0, 0)
        assert TicketSnowBitableWritebackService._convert_date(dt) == int(dt.timestamp() * 1000)

    def test_date_from_text(self):
        """日期：标准文本格式转毫秒时间戳。"""
        result = TicketSnowBitableWritebackService._convert_date("2026-12-04 10:00:00")
        assert result == int(datetime(2026, 12, 4, 10, 0, 0).timestamp() * 1000)

    def test_date_invalid_returns_none(self):
        """日期：不可解析文本返回 None（跳过该字段）。"""
        assert TicketSnowBitableWritebackService._convert_date("not-a-date") is None

    @pytest.mark.asyncio
    async def test_user_open_id_key_camel_and_snake_compat(self):
        """人员：邮箱解析结果键名兼容（驼峰 openId / 下划线 open_id / user_id）。"""
        for key in ("openId", "open_id", "user_id"):
            with patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
                ".query_feishu_user_by_email_async",
                AsyncMock(return_value={key: "ou_abc123", "name": "张三"}),
            ):
                result = await TicketSnowBitableWritebackService._convert_user_async(
                    db=None,
                    runtime_config={"appId": "app_x", "appSecret": "s"},
                    ticket=_ticket(current_assignee_name="张三"),
                    mapping={"emailField": "current_assignee_email"},
                    raw_value="张三",
                )
            assert result == [{"id": "ou_abc123"}], f"键 {key} 应能取到 open_id"

    @pytest.mark.parametrize("ticket_field", ["current_assignee_name", "currentAssigneeName", "currentAssignee"])
    @pytest.mark.asyncio
    async def test_internal_identity_email_wins_over_legacy_email_field(self, ticket_field):
        """内部 identity 与当前 ORM ID/姓名匹配时，不被外部旧邮箱抢占。"""
        ticket = _ticket(
            current_assignee_id=7,
            current_assignee_name="内部张三",
            current_assignee_email="legacy@example.com",
            extra_data={"assignment_identity": {"currentAssignee": {
                "userId": 7, "name": "内部张三", "email": "final@example.com",
            }}},
        )
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(return_value={"openId": "ou_final"}),
        ) as query:
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=ticket,
                mapping={"ticketField": ticket_field, "emailField": "current_assignee_email"},
                raw_value="外部旧姓名",
            )
        assert result == [{"id": "ou_final"}]
        assert query.await_args.kwargs["email"] == "final@example.com"

    @pytest.mark.asyncio
    async def test_internal_identity_empty_email_does_not_use_legacy_email(self):
        """匹配 identity 的明确空邮箱不得回退 ORM/外部旧邮箱，只按当前姓名兜底。"""
        ticket = _ticket(
            current_assignee_id=7,
            current_assignee_name="内部张三",
            current_assignee_email="legacy@example.com",
            extra_data={"assignment_identity": {"currentAssignee": {
                "userId": 7, "name": "内部张三", "email": "",
            }}},
        )
        with patch.object(
            TicketSnowBitableWritebackService, "_match_open_id_by_name_unique_sync", return_value="ou_name"
        ) as match, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(side_effect=AssertionError("明确空 identity 邮箱不得查询旧邮箱")),
        ):
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=ticket,
                mapping={"ticketField": "current_assignee_name", "emailField": "current_assignee_email"},
                raw_value="外部旧姓名",
            )
        assert result == [{"id": "ou_name"}]
        match.assert_called_once_with(None, name="内部张三")

    @pytest.mark.parametrize("source", [
        {"service_now_pull": {"table": "incident", "recordId": "a" * 32}},
        {"sg_otrs_pull": {"recordId": "2"}},
        {"external_sync": {"sourceSystem": "snow_pull"}},
        {"external_sync": {"source": {"system": "sg_pull"}}},
    ])
    @pytest.mark.asyncio
    async def test_sn_without_identity_does_not_use_external_legacy_email(self, source):
        """SN/SG 无 identity 时禁止使用 external_field_mapping 旧邮箱，按当前 ORM 姓名匹配。"""
        ticket = _ticket(
            current_assignee_id=7,
            current_assignee_name="内部张三",
            current_assignee_email="legacy@example.com",
            extra_data={**source, "external_field_mapping": {"currentAssigneeEmail": "external@example.com"}},
        )
        with patch.object(
            TicketSnowBitableWritebackService, "_match_open_id_by_name_unique_sync", return_value="ou_name"
        ) as match, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(side_effect=AssertionError("SN 不能读取旧外部邮箱")),
        ):
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=ticket,
                mapping={"ticketField": "current_assignee_name", "emailField": "currentAssigneeEmail"},
                raw_value="外部旧姓名",
            )
        assert result == [{"id": "ou_name"}]
        match.assert_called_once_with(None, name="内部张三")

    @pytest.mark.asyncio
    async def test_internal_empty_orm_slot_skips_without_external_fallback(self):
        """当前内部槽位为空时，即使映射带旧邮箱也必须跳过。"""
        ticket = _ticket(
            current_assignee_id=None,
            current_assignee_name="",
            current_assignee_email="legacy@example.com",
            extra_data={"assignment_identity": {"currentAssignee": {
                "userId": 7, "name": "旧人", "email": "old@example.com",
            }}},
        )
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(side_effect=AssertionError("空内部槽位不得回退旧邮箱")),
        ), patch.object(TicketSnowBitableWritebackService, "_match_open_id_by_name_sync") as match:
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=ticket,
                mapping={"ticketField": "current_assignee_name", "emailField": "current_assignee_email"},
                raw_value="旧人",
            )
        assert result is None
        match.assert_not_called()

    @pytest.mark.asyncio
    async def test_other_source_without_identity_keeps_email_field_compatibility(self):
        """非 SN/SG 且没有 identity 的历史来源继续使用 emailField。"""
        ticket = _ticket(
            current_assignee_id=7,
            current_assignee_name="张三",
            current_assignee_email="legacy@example.com",
            extra_data={},
        )
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(return_value={"openId": "ou_legacy"}),
        ) as query:
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=ticket,
                mapping={"ticketField": "current_assignee_name", "emailField": "current_assignee_email"},
                raw_value="张三",
            )
        assert result == [{"id": "ou_legacy"}]
        assert query.await_args.kwargs["email"] == "legacy@example.com"


    @pytest.mark.parametrize("role,id_col,name_col,field", [
        ("firstLine", "first_line_assignee_id", "first_line_assignee_name", "first_line_assignee_name"),
        ("firstLine", "first_line_assignee_id", "first_line_assignee_name", "firstLineAssigneeName"),
        ("internalOwner", "internal_owner_id", "internal_owner_name", "internal_owner_name"),
        ("internalOwner", "internal_owner_id", "internal_owner_name", "internalOwner"),
        ("internalOwner", "internal_owner_id", "internal_owner_name", "internalOwnerName"),
    ])
    @pytest.mark.asyncio
    async def test_other_internal_role_aliases_use_final_identity(self, role, id_col, name_col, field):
        """一线与负责人别名采用同一身份校验，避免外部旧人覆盖。"""
        ticket = _ticket(**{
            id_col: 8, name_col: "内部人员",
            "extra_data": {"assignment_identity": {role: {
                "userId": "8", "name": "内部人员", "email": "final@example.com",
            }}},
        })
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async", AsyncMock(return_value={"openId": "ou_final"}),
        ) as query:
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None, runtime_config={}, ticket=ticket,
                mapping={"ticketField": field, "emailField": "current_assignee_email"}, raw_value="外部旧人",
            )
        assert result == [{"id": "ou_final"}]
        assert query.await_args.kwargs["email"] == "final@example.com"

    @pytest.mark.asyncio
    async def test_user_email_miss_falls_back_name_then_skip(self):
        """普通字段邮箱解析失败后姓名也未命中时跳过。"""
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async", AsyncMock(return_value={"email": "x@example.com"}),
        ), patch.object(TicketSnowBitableWritebackService, "_match_open_id_by_name_sync", return_value=""):
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None, runtime_config={}, ticket=_ticket(),
                mapping={"emailField": "current_assignee_email"}, raw_value="李四",
            )
        assert result is None

    def test_internal_name_multiple_users_is_not_guessed(self):
        """群缓存同姓名对应不同 open_id 时不猜人，同人跨群重复可合并。"""
        rows = [SimpleNamespace(name="张三", open_id="ou_a"), SimpleNamespace(name="张三", open_id="ou_b")]
        with patch(
            "modules.ticket.dao.ticket_feishu_group_member_dao.TicketFeishuGroupMemberDao.search_members",
            return_value=rows,
        ):
            assert TicketSnowBitableWritebackService._match_open_id_by_name_unique_sync(object(), name="张三") == ""
        rows[1].open_id = "ou_a"
        with patch(
            "modules.ticket.dao.ticket_feishu_group_member_dao.TicketFeishuGroupMemberDao.search_members",
            return_value=rows,
        ):
            assert TicketSnowBitableWritebackService._match_open_id_by_name_unique_sync(object(), name="张三") == "ou_a"


class TestMultiSelectWrap:
    """多选列感知写入（飞书 MultiSelect 列须传列表，文本直写整条拒绝）测试。"""

    def test_wrap_multiselect_text_to_list(self):
        """元数据 type=4（MultiSelect）时文本值包成单元素列表。"""
        field_meta = {"(IT)商家": {"type": 4}}
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed(
            "(IT)商家", "SG FOOD", field_meta
        )
        assert result == ["SG FOOD"]

    def test_wrap_multiselect_string_type_number(self):
        """元数据 type 为字符串形态（"4"）同样命中包装。"""
        field_meta = {"(IT)商家": {"type": "4"}}
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed(
            "(IT)商家", "SG FOOD", field_meta
        )
        assert result == ["SG FOOD"]

    def test_list_value_not_double_wrapped(self):
        """已是列表的值（人员 [{"id":...}] 等）不二次包装。"""
        field_meta = {"处理人": {"type": 4}}
        value = [{"id": "ou_abc"}]
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed(
            "处理人", value, field_meta
        )
        assert result is value

    def test_non_multiselect_or_no_meta_passthrough(self):
        """非多选列（type=3 单选）与无元数据场景原样透传。"""
        assert TicketSnowBitableWritebackService._wrap_multiselect_if_needed(
            "状态", "处理中", {"状态": {"type": 3}}
        ) == "处理中"
        assert TicketSnowBitableWritebackService._wrap_multiselect_if_needed(
            "状态", "处理中", {}
        ) == "处理中"

    @pytest.mark.asyncio
    async def test_build_write_fields_wraps_multiselect_column(self):
        """端到端：映射文本经 valueMap 后写入 MultiSelect 列自动带列表壳。"""
        ticket = _ticket(merchant_name="FOOD ERP")
        field_meta = {"(IT)商家": {"type": 4, "property": {"options": [{"name": "SG FOOD"}]}}}
        writeback = {
            "fieldMappings": [
                {"bitableField": "(IT)商家", "ticketField": "merchant_name",
                 "valueType": "single_select", "valueMap": {"FOOD ERP": "SG FOOD"}},
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService._build_write_fields_async(
            db=None, runtime_config={}, writeback=writeback, ticket=ticket, field_meta=field_meta,
        )
        assert write_fields == {"(IT)商家": ["SG FOOD"]}
        assert notes == []


class TestReadTicketFieldValue:
    """工单字段读取三层回退（ORM 列 → extra_data 顶层 → external_field_mapping 嵌套层）测试。"""

    def test_orm_column_takes_priority(self):
        """ORM 列存在时直接返回列值，不查 extra_data。"""
        ticket = _ticket(current_assignee_name="张三")
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            ticket, "current_assignee_name"
        ) == "张三"

    def test_ticket_status_read_still_uses_external_mapping_value(self):
        """身份回写接线不改变 ticketStatus 的外部事实读取口径。"""
        ticket = _ticket(extra_data={"external_field_mapping": {"ticketStatus": "Resolved"}})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "ticketStatus") == "Resolved"

    def test_extra_data_top_level_key(self):
        """非 ORM 字段回退 extra_data 顶层键。"""
        ticket = _ticket(extra_data={"l1Response": "10min"})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            ticket, "l1Response"
        ) == "10min"

    def test_external_field_mapping_nested_fallback(self):
        """顶层无该键时穿透 external_field_mapping 嵌套层（SN/SG 邮箱快照实际存储位置）。"""
        ticket = _ticket(
            extra_data={
                "external_field_mapping": {
                    "currentAssigneeEmail": "yuwei.wu@dmall.com",
                    "firstLineAssigneeEmail": "yuwei.wu@dmall.com",
                }
            }
        )
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            ticket, "currentAssigneeEmail"
        ) == "yuwei.wu@dmall.com"
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            ticket, "firstLineAssigneeEmail"
        ) == "yuwei.wu@dmall.com"

    def test_nested_mapping_not_dict_is_ignored(self):
        """嵌套层非 dict（脏数据）时安全返回 None 不抛错。"""
        ticket = _ticket(extra_data={"external_field_mapping": "corrupted"})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            ticket, "currentAssigneeEmail"
        ) is None

    def test_missing_everywhere_returns_none(self):
        """三层都无值返回 None（调用方跳过该字段）。"""
        assert TicketSnowBitableWritebackService._read_ticket_field_value(
            _ticket(), "notExistField"
        ) is None

    def test_empty_field_name_returns_none(self):
        """空字段名直接返回 None。"""
        assert TicketSnowBitableWritebackService._read_ticket_field_value(_ticket(), "") is None


class TestDiffAndEquality:
    """diff 防环与现值比较测试。"""

    def test_diff_only_keeps_changed(self):
        """diff 只保留与现值不一致的字段。"""
        diff = TicketSnowBitableWritebackService._diff_fields(
            {"状态": "处理中", "标题": "新标题"},
            {"状态": "处理中", "标题": "旧标题"},
        )
        assert diff == {"标题": "新标题"}

    def test_diff_empty_when_all_equal(self):
        """全部一致时 diff 为空（防环：不发出 PUT）。"""
        diff = TicketSnowBitableWritebackService._diff_fields(
            {"状态": "处理中"},
            {"状态": "处理中"},
        )
        assert diff == {}

    def test_user_value_equality_by_ids(self):
        """人员字段按 open_id 集合比较。"""
        assert TicketSnowBitableWritebackService._bitable_value_equal(
            [{"id": "ou_1"}], [{"id": "ou_1", "name": "张三"}]
        )
        assert not TicketSnowBitableWritebackService._bitable_value_equal(
            [{"id": "ou_1"}], [{"id": "ou_2"}]
        )

    def test_none_current_means_diff(self):
        """现值缺失（字段不存在）视为有差异。"""
        assert TicketSnowBitableWritebackService._bitable_value_equal("x", None) is False


class TestRecordLocate:
    """记录定位测试。"""

    @pytest.mark.asyncio
    async def test_search_by_field_match(self):
        """field_match：按自定义字段反查命中记录 ID。"""
        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            AsyncMock(return_value="rec_found"),
        ) as mock_search:
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=_ticket(),
            )
        assert record_id == "rec_found"
        assert note == ""
        assert mock_search.await_count == 1

    @pytest.mark.asyncio
    async def test_record_id_mode_uses_cache(self):
        """record_id 模式：优先用缓存记录 ID，不外呼反查。"""
        ticket = _ticket(extra_data={"snow_bitable_writeback": {"recordId": "rec_cached"}})
        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            AsyncMock(return_value=""),
        ) as mock_search:
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "record_id", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=ticket,
            )
        assert record_id == "rec_cached"
        mock_search.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_field_match_fallback_to_cache(self):
        """反查落空但缓存有记录 ID 时退回缓存兜底。"""
        ticket = _ticket(extra_data={"snow_bitable_writeback": {"recordId": "rec_cached"}})
        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            AsyncMock(return_value=""),
        ):
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=ticket,
            )
        assert record_id == "rec_cached"

    @pytest.mark.asyncio
    async def test_field_match_miss_returns_empty(self):
        """反查落空且无缓存：返回空记录 ID（走新增分支）。"""
        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            AsyncMock(return_value=""),
        ):
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=_ticket(),
            )
        assert record_id == ""
        assert note == ""


class TestLookupRetryAndNoCreate:
    """反查失败间断重试与"查失败跳过不新增"测试（2026-12-14 位表重复行治理）。"""

    @pytest.mark.asyncio
    async def test_search_failure_retries_then_skips_no_create(self):
        """反查接口失败：间断重试后仍失败 → 返回 lookup_failed_no_create，绝不走新增。"""
        call_count = {"n": 0}

        async def _always_fail(**kwargs):
            call_count["n"] += 1
            raise RuntimeError("feishu down")

        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            side_effect=_always_fail,
        ), patch(
            "asyncio.sleep",
            AsyncMock(),
        ):
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=_ticket(),
            )
        assert record_id == ""
        assert note == "lookup_failed_no_create"
        assert call_count["n"] == TicketSnowBitableWritebackService.LOOKUP_RETRY_MAX_ATTEMPTS

    @pytest.mark.asyncio
    async def test_search_failure_second_attempt_recovers(self):
        """反查瞬时失败第一次（抛异常）、第二次成功 → 用成功结果，不拦截。"""
        results = iter([RuntimeError("transient"), "rec_retry_hit"])

        async def _fail_then_hit(**kwargs):
            item = next(results)
            if isinstance(item, Exception):
                raise item
            return item

        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            side_effect=_fail_then_hit,
        ), patch(
            "asyncio.sleep",
            AsyncMock(),
        ):
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=_ticket(),
            )
        assert record_id == "rec_retry_hit"
        assert note == ""

    @pytest.mark.asyncio
    async def test_search_miss_no_retry_when_no_failure(self):
        """接口成功但无命中（真查不到）：不触发重试，直接返回空走新增。"""
        call_count = {"n": 0}

        async def _miss_only(**kwargs):
            call_count["n"] += 1
            return ""

        with patch.object(
            TicketSnowBitableWritebackService,
            "_search_record_id_async",
            side_effect=_miss_only,
        ):
            record_id, note = await TicketSnowBitableWritebackService._locate_record_async(
                runtime_config={"appToken": "a", "tableId": "t"},
                writeback={"lookup": {"mode": "field_match", "bitableField": "工单编号", "ticketField": "ticket_no"}},
                ticket=_ticket(),
            )
        assert record_id == ""
        assert note == ""
        assert call_count["n"] == 1

    @pytest.mark.asyncio
    async def test_lookup_failed_blocks_create_in_writeback(self):
        """端到端：反查失败 → 回写整体跳过且不调新增接口。"""
        config = _writeback_config(dryRun=False, createWhenMissing=True)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("", "lookup_failed_no_create"),
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".create_bitable_record_async",
            AsyncMock(),
        ) as mock_create, patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["skipped"] is True
        assert summary["reason"] == "lookup_failed_no_create"
        mock_create.assert_not_awaited()


class TestRecentCreateGuard:
    """新增前短窗口二次确认测试（防极端情况连续建行）。"""

    def _ticket_with_recent_create(self, seconds_ago: int) -> SimpleNamespace:
        """构造带最近新增留痕的工单替身。"""
        from datetime import timedelta

        last_at = (datetime.now() - timedelta(seconds=seconds_ago)).strftime("%Y-%m-%d %H:%M:%S")
        return _ticket(extra_data={
            "snow_bitable_writeback": {
                "recordId": "rec_created_before",
                "created": True,
                "lastWritebackAt": last_at,
            }
        })

    def test_recent_create_blocked(self):
        """窗口内（<600s）已有成功新增留痕：返回拦截原因。"""
        note = TicketSnowBitableWritebackService._check_recent_create_guard(
            self._ticket_with_recent_create(seconds_ago=60)
        )
        assert "recent_create_guard_hit" in note

    def test_old_create_allowed(self):
        """超过窗口（>600s）的留痕放行（表格行可能已被人工删除需重建）。"""
        note = TicketSnowBitableWritebackService._check_recent_create_guard(
            self._ticket_with_recent_create(seconds_ago=3600)
        )
        assert note == ""

    def test_updated_trace_not_blocked(self):
        """留痕是更新（created=False）不拦新增（更新路径本就该走反查命中，此处仅守卫新增）。"""
        from datetime import timedelta

        last_at = (datetime.now() - timedelta(seconds=60)).strftime("%Y-%m-%d %H:%M:%S")
        ticket = _ticket(extra_data={
            "snow_bitable_writeback": {
                "recordId": "rec_updated_before",
                "created": False,
                "lastWritebackAt": last_at,
            }
        })
        assert TicketSnowBitableWritebackService._check_recent_create_guard(ticket) == ""

    def test_no_trace_allowed(self):
        """无留痕（首次新增）放行。"""
        assert TicketSnowBitableWritebackService._check_recent_create_guard(_ticket()) == ""

    @pytest.mark.asyncio
    async def test_guard_blocks_create_in_writeback(self):
        """端到端：窗口内已有新增留痕 → 拒绝再建，不调新增接口。"""
        config = _writeback_config(dryRun=False, createWhenMissing=True)
        ticket = self._ticket_with_recent_create(seconds_ago=60)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".create_bitable_record_async",
            AsyncMock(),
        ) as mock_create, patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, ticket, sync_scene="snow_pull"
            )
        assert summary["skipped"] is True
        assert "recent_create_guard_hit" in summary["reason"]
        mock_create.assert_not_awaited()


class TestAttachAuditCommits:
    """留痕立即 commit 测试（激活 recordId 缓存兜底与新增守卫）。"""

    def test_attach_audit_commits_and_rollbacks_on_error(self):
        """留痕成功后必须 commit；写库异常时 rollback 清场。"""
        from unittest.mock import MagicMock

        # 成功路径：update+commit 各一次
        db_ok = MagicMock()
        TicketSnowBitableWritebackService._attach_ticket_audit(
            db_ok, _ticket(), {"updated": True}, record_id="rec_1"
        )
        db_ok.commit.assert_called_once()

        # 失败路径：update 抛异常 → rollback 清场、不 commit
        db_bad = MagicMock()
        db_bad.commit.side_effect = RuntimeError("commit failed")
        TicketSnowBitableWritebackService._attach_ticket_audit(
            db_bad, _ticket(), {"updated": True}, record_id="rec_1"
        )
        db_bad.rollback.assert_called_once()


class TestDryRunAndUpdate:
    """演练与更新路径测试。"""

    @pytest.mark.asyncio
    async def test_dry_run_reports_would_update_without_write(self):
        """演练模式：算出差异但不发 PUT，摘要带 wouldUpdate。"""
        config = _writeback_config(dryRun=True)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("rec_1", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch.object(
            TicketSnowBitableWritebackService, "_read_record_fields_async",
            return_value={"状态": "已关闭", "处理人": []},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".update_bitable_record_fields_async",
            AsyncMock(),
        ) as mock_update, patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["dryRun"] is True
        assert "状态" in summary["wouldUpdate"]
        mock_update.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_calls_put_with_diff(self):
        """更新路径：diff 非空时 PUT 只带差异字段。"""
        config = _writeback_config(dryRun=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("rec_1", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch.object(
            TicketSnowBitableWritebackService, "_read_record_fields_async",
            return_value={"状态": "已关闭", "处理人": [{"id": "ou_zhang"}]},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".update_bitable_record_fields_async",
            AsyncMock(return_value={"code": 0}),
        ) as mock_update, patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["updated"] is True
        assert summary["recordId"] == "rec_1"
        # 状态在现值"已关闭"≠目标"处理中"应有差异；处理人 open_id 相同应无差异
        called_fields = mock_update.await_args.kwargs["fields"]
        assert "状态" in called_fields
        assert "处理人" not in called_fields

    @pytest.mark.asyncio
    async def test_create_when_missing_record(self):
        """查不到记录且允许新增：POST 创建并回填新记录 ID。"""
        config = _writeback_config(dryRun=False, createWhenMissing=True)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".create_bitable_record_async",
            AsyncMock(return_value={"code": 0, "data": {"record": {"record_id": "rec_new"}}}),
        ) as mock_create, patch.object(
            TicketSnowBitableWritebackService, "_attach_ticket_audit",
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["created"] is True
        assert summary["recordId"] == "rec_new"
        mock_create.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_create_disabled_skips_when_missing(self):
        """查不到记录且未开启新增：跳过。"""
        config = _writeback_config(dryRun=False, createWhenMissing=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["skipped"] is True
        assert summary["reason"] == "record_not_found_and_create_disabled"

    @pytest.mark.asyncio
    async def test_failure_only_warns(self):
        """写失败仅告警进摘要（用户拍板口径：不重试不阻断）。"""
        config = _writeback_config(dryRun=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ), patch.object(
            TicketSnowBitableWritebackService, "_locate_record_async",
            return_value=("rec_1", ""),
        ), patch.object(
            TicketSnowBitableWritebackService, "_load_field_meta_async", return_value={},
        ), patch.object(
            TicketSnowBitableWritebackService, "_read_record_fields_async",
            return_value={"状态": "已关闭", "处理人": []},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".update_bitable_record_fields_async",
            AsyncMock(side_effect=RuntimeError("feishu down")),
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(), sync_scene="snow_pull"
            )
        assert summary["updated"] is False
        assert "writeback_failed" in summary["reason"]


class TestAttachTicketAuditRecordUrl:
    """回写留痕 recordUrl（飞书记录链接，供模板变量 feishuRecordUrl 取值）。"""

    def _run_attach(self, ticket, summary):
        """patch 掉 DAO 持久化后执行留痕，返回写入的 extra_data。"""
        from unittest.mock import MagicMock

        db = MagicMock()
        with patch(
            "modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync"
        ) as update_mock:
            TicketSnowBitableWritebackService._attach_ticket_audit(db, ticket, summary, record_id="rec_1")
        written = update_mock.call_args.args[2]
        return written["extra_data"]

    def test_summary_record_url_persisted(self):
        """summary 带 recordUrl 时写入 extra_data。"""
        extra = self._run_attach(
            _ticket(),
            {"recordUrl": "https://feishu.example/record/xyz", "updated": True},
        )
        assert extra["snow_bitable_writeback"]["recordUrl"] == "https://feishu.example/record/xyz"
        assert extra["snow_bitable_writeback"]["recordId"] == "rec_1"

    def test_empty_record_url_keeps_old_value(self):
        """本次未取到 recordUrl 时保留旧值（防抖动丢链接）。"""
        ticket = _ticket(extra_data={"snow_bitable_writeback": {"recordId": "rec_1", "recordUrl": "https://old"}})
        extra = self._run_attach(ticket, {"updated": True})
        assert extra["snow_bitable_writeback"]["recordUrl"] == "https://old"

    def test_no_trace_and_empty_summary_leaves_empty(self):
        """无旧值且 summary 未带：留空串（取不到走日志提示口径）。"""
        extra = self._run_attach(_ticket(), {"updated": True})
        assert extra["snow_bitable_writeback"]["recordUrl"] == ""


class TestFeishuLinkReply:
    """回写拿到飞书链接后话题内补发链接回帖（幂等，2026-12-14 链接空补帖能力）。"""

    def _run_reply(self, ticket, *, record_url="https://duodian.feishu.cn/record/abc", summary=None):
        """patch 掉 DAO/锚点/飞书外发后执行补帖，返回关键调用参数。"""
        from unittest.mock import MagicMock

        summary = summary if summary is not None else {"dryRun": False, "updated": True}
        db = MagicMock()
        anchors = [SimpleNamespace(message_id="om_1"), SimpleNamespace(message_id="om_2")]
        with patch(
            "modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync"
        ) as update_mock, patch(
            "modules.ticket.dao.ticket_group_push_anchor_dao.TicketGroupPushAnchorDao"
            ".list_anchors_by_ticket_id",
            return_value=anchors,
        ), patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"groupPush": {"feishuAppId": "app", "feishuAppSecret": "sec"}},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".resolve_feishu_auth",
            return_value=("app", "sec"),
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".send_feishu_thread_reply_async",
            new_callable=AsyncMock,
        ) as reply_mock:
            import asyncio as _asyncio

            _asyncio.run(
                TicketSnowBitableWritebackService._send_feishu_link_reply_async(
                    db, ticket, record_url=record_url, summary=summary
                )
            )
        return reply_mock, update_mock

    def test_replies_to_each_anchor_once(self):
        """首次补帖：每个锚点发一条话题回帖，幂等标记随留痕落库。"""
        ticket = _ticket(extra_data={"snow_bitable_writeback": {"recordId": "rec_1"}})
        reply_mock, update_mock = self._run_reply(ticket)
        assert reply_mock.await_count == 2
        # 首次调用参数校验：话题内回帖 + 链接出现在正文
        kwargs = reply_mock.await_args_list[0].kwargs
        assert kwargs["message_id"] == "om_1"
        assert kwargs["reply_in_thread"] is True
        assert "https://duodian.feishu.cn/record/abc" in kwargs["content"]
        # 幂等标记已写入 extra_data 并持久化
        written = update_mock.call_args.args[2]["extra_data"]
        assert written["snow_bitable_writeback"]["feishuLinkReplied"] is True

    def test_skips_when_already_replied(self):
        """已补发过（feishuLinkReplied=true）：直接返回不重复发送。"""
        ticket = _ticket(
            extra_data={"snow_bitable_writeback": {"recordId": "rec_1", "feishuLinkReplied": True}}
        )
        reply_mock, update_mock = self._run_reply(ticket)
        reply_mock.assert_not_awaited()
        update_mock.assert_not_called()

    def test_skips_when_no_url_or_dry_run(self):
        """无链接或演练模式：不发送也不置幂等标记（下轮真实回写再补）。"""
        ticket = _ticket()
        reply_mock, update_mock = self._run_reply(ticket, record_url="", summary={"dryRun": False})
        reply_mock.assert_not_awaited()
        update_mock.assert_not_called()
        reply_mock2, _ = self._run_reply(ticket, summary={"dryRun": True})
        reply_mock2.assert_not_awaited()

    def test_mark_persisted_before_send_failure(self):
        """发送失败：幂等标记已先落库（占坑），发送仅告警不回滚。"""
        from unittest.mock import MagicMock

        ticket = _ticket()
        db = MagicMock()
        with patch(
            "modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync"
        ), patch(
            "modules.ticket.dao.ticket_group_push_anchor_dao.TicketGroupPushAnchorDao"
            ".list_anchors_by_ticket_id",
            return_value=[SimpleNamespace(message_id="om_1")],
        ), patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value={"groupPush": {}},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".resolve_feishu_auth",
            return_value=("app", "sec"),
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".send_feishu_thread_reply_async",
            new_callable=AsyncMock,
            side_effect=RuntimeError("feishu down"),
        ):
            import asyncio as _asyncio

            _asyncio.run(
                TicketSnowBitableWritebackService._send_feishu_link_reply_async(
                    db, ticket, record_url="https://duodian.feishu.cn/record/abc",
                    summary={"dryRun": False},
                )
            )
        # 标记已占坑：ticket.extra_data 内 feishuLinkReplied=True（发送失败不回滚）
        assert ticket.extra_data["snow_bitable_writeback"]["feishuLinkReplied"] is True
