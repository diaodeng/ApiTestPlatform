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

    @pytest.mark.asyncio
    async def test_user_email_miss_falls_back_name_then_skip(self):
        """人员：邮箱路返回无 ID 结构时退姓名匹配，姓名也失败返回 None 跳过。"""
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(return_value={"email": "x@example.com"}),
        ), patch.object(
            TicketSnowBitableWritebackService, "_match_open_id_by_name_sync", return_value="",
        ):
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={"appId": "app_x", "appSecret": "s"},
                ticket=_ticket(current_assignee_name="李四"),
                mapping={"emailField": "current_assignee_email"},
                raw_value="李四",
            )
        assert result is None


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
