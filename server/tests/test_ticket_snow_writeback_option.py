"""
SN 回写配置选项子服务测试。

覆盖：内部字段分组选项构建（全量 ORM 列分组、时间标记、扩展键）、
目标表字段预览（覆盖合并/运行时配置解析/未配置报错/类型建议映射）。
"""

from unittest.mock import AsyncMock, patch

import pytest

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_snow_writeback_option_service import (
    TicketSnowWritebackOptionService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_bitable_writeback_util import resolve_ticket_bitable_writeback_runtime_config


class TestBuildTicketFieldOptions:
    """内部工单字段分组选项构建测试。"""

    def test_groups_cover_all_columns_and_extra(self):
        """全量 ORM 列 + 扩展键都应出现在分组选项内。"""
        result = TicketSnowWritebackOptionService.build_ticket_field_options()
        # 全量列数 = ORM 列数 + 扩展键数
        orm_column_count = len(Ticket.__table__.columns)
        assert result["totalCount"] == (
            orm_column_count
            + len(TicketSnowWritebackOptionService.EXTRA_DATA_OPTIONS)
            + len(TicketSnowWritebackOptionService.SLA_SOURCE_EXTRA_OPTIONS)
        )
        # 常用列必须存在且带中文注释标签
        all_values = {
            option["value"]
            for group in result["groups"]
            for option in group["options"]
        }
        for expected in ("ticket_no", "status", "current_assignee_name", "resolved_at"):
            assert expected in all_values
        # 扩展键分组存在
        assert "taskEffectiveNumber" in all_values
        # 工单类型/SLA/来源分组（2026-12-20 补登记）必须存在
        for expected in ("ticketType", "slaRemainingSeconds", "resolutionSlaDueAt", "sourceSystem"):
            assert expected in all_values

    def test_group_labels_order_and_time_flag(self):
        """分组标题按预定义顺序输出；时间列带 isDatetime 标记。"""
        result = TicketSnowWritebackOptionService.build_ticket_field_options()
        group_keys = [group["key"] for group in result["groups"]]
        # extra 组与 sla_source 组必须存在，sla_source（最后追加）在 extra 之后
        assert group_keys[-1] == "sla_source"
        assert "extra" in group_keys
        # 时间列 resolved_at 应标记 isDatetime
        time_group = next(group for group in result["groups"] if group["key"] == "time")
        time_values = {option["value"]: option for option in time_group["options"]}
        assert time_values["resolved_at"]["isDatetime"] is True
        assert time_values["resolved_at"]["label"].endswith("（resolved_at）")
        # 非时间列不应标记
        base_group = next(group for group in result["groups"] if group["key"] == "base")
        base_values = {option["value"]: option for option in base_group["options"]}
        assert base_values["ticket_no"]["isDatetime"] is False

    def test_extra_group_options_have_no_datetime(self):
        """扩展键选项统一 isDatetime=False（extra_data 顶层文本键）。"""
        result = TicketSnowWritebackOptionService.build_ticket_field_options()
        extra_group = next(group for group in result["groups"] if group["key"] == "extra")
        assert all(option["isDatetime"] is False for option in extra_group["options"])


class TestResolveWritebackRuntimeConfig:
    """回写运行时目标表配置合并测试（共享 util 纯函数）。"""

    def test_independent_config_wins(self):
        """回写段独立 appToken/tableId 优先于公共配置。"""
        runtime = resolve_ticket_bitable_writeback_runtime_config(
            {
                "feishuAuth": {"appId": "fa_id", "appSecret": "fa_secret"},
                "bitableCommon": {
                    "appId": "bc_id", "appSecret": "bc_secret", "appToken": "bc_token", "tableId": "bc_tbl",
                },
            },
            {"appToken": "wb_token", "tableId": "wb_tbl"},
        )
        assert runtime["appToken"] == "wb_token"
        assert runtime["tableId"] == "wb_tbl"
        # 凭证按 公共段→飞书凭证 兜底（回写段未配 appId/appSecret）
        assert runtime["appId"] == "bc_id"
        assert runtime["appSecret"] == "bc_secret"

    def test_fallback_chain_common_then_feishu(self):
        """公共段缺失时凭证回退飞书凭证；appToken/tableId 空则用公共段。"""
        runtime = resolve_ticket_bitable_writeback_runtime_config(
            {
                "feishuAuth": {"appId": "fa_id", "appSecret": "fa_secret"},
                "bitableCommon": {"appToken": "bc_token", "tableId": "bc_tbl"},
            },
            {},
        )
        assert runtime["appToken"] == "bc_token"
        assert runtime["tableId"] == "bc_tbl"
        assert runtime["appId"] == "fa_id"
        assert runtime["appSecret"] == "fa_secret"


class TestPreviewTargetTableFields:
    """目标表字段预览测试。"""

    @pytest.mark.asyncio
    async def test_target_missing_raises_value_error(self):
        """回写段与公共段都未配 appToken/tableId 时应报用户可读错误。"""
        with patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncConfigService.load_sync_config",
            new=AsyncMock(return_value={"feishuAuth": {}, "bitableCommon": {}}),
        ):
            with pytest.raises(ValueError, match="回写目标表未配置"):
                await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(
                    None, config_override=None
                )

    @pytest.mark.asyncio
    async def test_preview_returns_fields_with_type_suggestion(self):
        """预览应返回字段名/类型/写入类型建议；单选与日期类型给出对应建议。"""
        fake_fields = [
            {"field_name": "状态", "type": "SingleSelect"},
            {"field_name": "处理人", "type": "User"},
            {"field_name": "完成时间", "type": "DateTime"},
            {"field_name": "备注", "type": "Text"},
            {"field_name": "", "type": "Text"},  # 空名应被过滤
        ]
        saved_config = {
            "feishuAuth": {},
            "bitableCommon": {"appId": "bc_id", "appSecret": "bc_secret"},
            "snowPull": {
                "bitableWriteback": TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
                    {"appToken": "wb_token", "tableId": "wb_tbl"}
                )
            },
        }
        with patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncConfigService.load_sync_config",
            new=AsyncMock(return_value=saved_config),
        ), patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncNotifyService"
            ".query_bitable_fields_async",
            new=AsyncMock(return_value=fake_fields),
        ) as mock_query:
            result = await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(None)
        # 查询配置应继承回写段目标表 + 公共段凭证
        called_config = mock_query.call_args.args[0]
        assert called_config["appToken"] == "wb_token"
        assert called_config["tableId"] == "wb_tbl"
        assert called_config["appId"] == "bc_id"
        # 字段与建议
        assert result["fieldNames"] == sorted(["状态", "处理人", "完成时间", "备注"])
        suggestion_map = {item["name"]: item["valueTypeSuggestion"] for item in result["fields"]}
        assert suggestion_map["状态"] == "single_select"
        assert suggestion_map["处理人"] == "user"
        assert suggestion_map["完成时间"] == "date"
        assert suggestion_map["备注"] == "text"

    @pytest.mark.asyncio
    async def test_override_merges_saved_config(self):
        """页面临时覆盖只补空值：独立 appToken 覆盖库内值，凭证缺失回退库内公共段。"""
        saved_config = {
            "feishuAuth": {"appId": "fa_id", "appSecret": "fa_secret"},
            "bitableCommon": {"appToken": "bc_token", "tableId": "bc_tbl"},
            "snowPull": {
                "bitableWriteback": TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
            },
        }
        override = {
            "snowPull": {"bitableWriteback": {"appToken": "ov_token", "tableId": "ov_tbl"}},
            "feishuAuth": {},
            "bitableCommon": {},
        }
        with patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncConfigService.load_sync_config",
            new=AsyncMock(return_value=saved_config),
        ), patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncNotifyService"
            ".query_bitable_fields_async",
            new=AsyncMock(return_value=[]),
        ) as mock_query:
            await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(
                None, config_override=override
            )
        called_config = mock_query.call_args.args[0]
        # 覆盖段独立配置优先
        assert called_config["appToken"] == "ov_token"
        assert called_config["tableId"] == "ov_tbl"
        # 凭证回退库内飞书凭证
        assert called_config["appId"] == "fa_id"
        assert called_config["appSecret"] == "fa_secret"


class TestPreviewModuleBackfillSection:
    """模块回填段字段预览测试（section_key=bitableModuleBackfill）。"""

    @pytest.mark.asyncio
    async def test_backfill_section_uses_own_target(self):
        """模块回填段应按回填段配置解析目标表；覆盖段只补 appToken/tableId。"""
        saved_config = {
            "feishuAuth": {"appId": "fa_id", "appSecret": "fa_secret"},
            "bitableCommon": {"appToken": "bc_token", "tableId": "bc_tbl"},
            "snowPull": {
                "bitableModuleBackfill": {"appToken": "", "tableId": ""},
            },
        }
        override = {
            "sectionKey": "bitableModuleBackfill",
            "snowPull": {"bitableModuleBackfill": {"appToken": "bf_token", "tableId": "bf_tbl"}},
        }
        with patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncConfigService.load_sync_config",
            new=AsyncMock(return_value=saved_config),
        ), patch(
            "modules.ticket.service.sync.ticket_snow_writeback_option_service.TicketSyncNotifyService"
            ".query_bitable_fields_async",
            new=AsyncMock(return_value=[{"field_name": "系统模块", "type": "Text"}]),
        ) as mock_query:
            result = await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(
                None, config_override=override, section_key="bitableModuleBackfill"
            )
        called_config = mock_query.call_args.args[0]
        # 覆盖段独立配置优先（覆盖回填段空值 + 公共段兜底）
        assert called_config["appToken"] == "bf_token"
        assert called_config["tableId"] == "bf_tbl"
        # 凭证回退飞书凭证
        assert called_config["appId"] == "fa_id"
        assert result["fieldNames"] == ["系统模块"]

    @pytest.mark.asyncio
    async def test_invalid_section_rejected(self):
        """非法业务段应报 ValueError。"""
        with pytest.raises(ValueError, match="不支持的业务段"):
            await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(
                None, section_key="invalid"
            )
