"""
ServiceNow 回写多维表格（snowPull.bitableWriteback）服务测试。

覆盖：配置归一化、回写跳过口径、定位器缓存验证与新增限制、字段转换、dryRun无副作用及真实 DAO 留痕合并。
"""

from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.ticket.entity.domain.ticket_bitable_record import BitableReadResult, BitableRecord, BitableTarget
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupResult,
    TicketBitableRecordLocatorService,
)
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
    TicketSnowBitableWritebackService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


def _writeback_config(**overrides) -> dict:
    """构造归一化后的回写配置（默认值 + 指定覆盖）。"""
    config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
        {
            "enabled": True,
            "appToken": "app_x",
            "tableId": "tbl_x",
            "fieldMappings": [
                {
                    "bitableField": "状态",
                    "ticketField": "status",
                    "valueType": "single_select",
                    "valueMap": {"processing": "处理中"},
                },
                {
                    "bitableField": "处理人",
                    "ticketField": "current_assignee_name",
                    "valueType": "user",
                    "emailField": "current_assignee_email",
                },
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


@pytest.fixture
def bitable_service():
    """仅替换网络服务，定位器保持真实执行以验证普通单票入口。"""
    service = MagicMock(spec=BitableRecordService)
    service.target = BitableTarget("app_x", "tbl_x", "app", "secret")
    service.request_count = 0
    service.get_records = AsyncMock(return_value=BitableReadResult())
    service.search_records = AsyncMock(return_value=[])
    service.__aenter__.return_value = service
    service.__aexit__.return_value = False
    with patch(
        "modules.ticket.service.sync.ticket_snow_bitable_writeback_service.BitableRecordService",
        return_value=service,
    ) as constructor:
        service.constructor = constructor
        yield service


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
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
            {
                "enabled": True,
                "fieldMappings": [
                    {
                        "bitableField": "状态",
                        "ticketField": "status",
                        "valueType": "BAD",
                        "valueMap": {"processing": "处理中", "": "x", "closed": ""},
                    },
                    {"bitableField": "", "ticketField": "title"},
                    "not-a-dict",
                ],
            }
        )
        assert len(config["fieldMappings"]) == 1
        row = config["fieldMappings"][0]
        assert row["valueType"] == "text"
        assert row["valueMap"] == {"processing": "处理中"}

    def test_lookup_mode_invalid_fallback(self):
        """查找模式非法值回退 field_match。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
            {
                "lookup": {"mode": "magic"},
            }
        )
        assert config["lookup"]["mode"] == "field_match"

    def test_clear_when_empty_normalized(self):
        """clearWhenEmpty 布尔归一化：缺省 False，显式 True 保留。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
            {
                "fieldMappings": [
                    {
                        "bitableField": "解决时间", "ticketField": "resolved_at",
                        "valueType": "date", "clearWhenEmpty": True,
                    },
                    {"bitableField": "标题", "ticketField": "title"},
                ],
            }
        )
        assert config["fieldMappings"][0]["fillIfEmpty"] is True
        assert config["fieldMappings"][1]["fillIfEmpty"] is False
        assert config["fieldMappings"][0]["clearWhenEmpty"] is True
        assert config["fieldMappings"][1]["clearWhenEmpty"] is False


class TestWritebackGuards:
    """回写跳过口径测试。"""

    @pytest.mark.asyncio
    async def test_disabled_skips(self):
        """开关关闭直接跳过且不外呼。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config({"enabled": False})
        with patch.object(
            TicketSyncConfigService,
            "load_sync_config_sync",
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
            TicketSyncConfigService,
            "load_sync_config_sync",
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
            TicketSyncConfigService,
            "load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": config}},
        ):
            summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
                None, _ticket(status="processing"), sync_scene="snow_pull"
            )
        assert summary["reason"] == "condition_not_matched"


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
        field_meta = {"状态": {"property": {"options": [{"name": "处理中"}, {"name": "已关闭"}]}}}
        result = TicketSnowBitableWritebackService._convert_single_select(
            "processing",
            {"valueMap": {"processing": "不存在选项"}},
            "状态",
            field_meta,
        )
        assert result is None

    def test_single_select_fallback_to_raw_value(self):
        """单选：无映射条目时回退原值（配置者直接用与选项一致的内部值）。"""
        result = TicketSnowBitableWritebackService._convert_single_select("处理中", {"valueMap": {}}, "状态", {})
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

    def test_url_convert_builds_link_text_object(self):
        """超链接：链接值转 {"link", "text"} 对象，linkText 指定显示文本来源。"""
        ticket = _ticket(ticket_url="https://dfiretailgroup.service-now.com/now/sow/record/incident/abc")
        result = TicketSnowBitableWritebackService._convert_url(
            ticket.ticket_url, {"linkText": "ticket_no"}, ticket
        )
        assert result == {
            "link": "https://dfiretailgroup.service-now.com/now/sow/record/incident/abc",
            "text": "INC00002500001",
        }

    def test_url_convert_falls_back_to_link_text(self):
        """超链接：未配置 linkText 时显示文本回退链接本身。"""
        ticket = _ticket(ticket_url="https://helpdesk.example.com/otrs/index.pl?Action=AgentTicketZoom;TicketID=12203")
        result = TicketSnowBitableWritebackService._convert_url(ticket.ticket_url, {}, ticket)
        assert result["link"] == ticket.ticket_url
        assert result["text"] == ticket.ticket_url

    def test_url_convert_rejects_non_http_value(self):
        """超链接：非 http/https 值返回 None（跳过留痕不写脏数据）。"""
        ticket = _ticket(ticket_url="javascript:alert(1)")
        assert TicketSnowBitableWritebackService._convert_url(ticket.ticket_url, {}, ticket) is None

    @pytest.mark.asyncio
    async def test_build_write_fields_url_type(self):
        """端到端：url 映射行按对象契约写入，非链接值跳过留痕。"""
        ticket = _ticket(
            ticket_url="https://dfiretailgroup.service-now.com/now/sow/record/incident/abc",
            title="not-a-link",
        )
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)工单超链接",
                    "ticketField": "ticket_url",
                    "valueType": "url",
                    "linkText": "ticket_no",
                },
                {
                    "bitableField": "废弃链接列",
                    "ticketField": "title",
                    "valueType": "url",
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
        )
        assert write_fields == {
            "(IT)工单超链接": {
                "link": "https://dfiretailgroup.service-now.com/now/sow/record/incident/abc",
                "text": "INC00002500001",
            }
        }
        assert any("废弃链接列" in note for note in notes)

    @pytest.mark.asyncio
    async def test_build_write_fields_upgrades_text_to_url_by_column_meta(self):
        """列类型自动升级：目标列 ui_type=Url 时文本映射自动按超链写入。"""
        ticket = _ticket(ticket_url="https://example.com/t/1")
        field_meta = {"(IT)工单超链接": {"type": 15, "ui_type": "Url"}}
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)工单超链接",
                    "ticketField": "ticket_url",
                    "valueType": "text",
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta=field_meta,
        )
        assert write_fields == {"(IT)工单超链接": {"link": "https://example.com/t/1", "text": "https://example.com/t/1"}}
        assert notes == []

    def test_bitable_value_equal_compares_url_link_and_text(self):
        """diff 比较：超链对象按 link+text 双键比较，链接变了文本没变必须判不等。"""
        target = {"link": "https://new.example.com/a", "text": "INC1"}
        same = {"link": "https://new.example.com/a", "text": "INC1", "type": "url"}
        changed_link = {"link": "https://old.example.com/b", "text": "INC1", "type": "url"}
        assert TicketSnowBitableWritebackService._bitable_value_equal(target, same) is True
        assert TicketSnowBitableWritebackService._bitable_value_equal(target, changed_link) is False
        assert TicketSnowBitableWritebackService._bitable_value_equal(target, None) is False
        assert TicketSnowBitableWritebackService._bitable_value_equal(target, "INC1") is False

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
            extra_data={
                "assignment_identity": {
                    "currentAssignee": {
                        "userId": 7,
                        "name": "内部张三",
                        "email": "final@example.com",
                    }
                }
            },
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
            extra_data={
                "assignment_identity": {
                    "currentAssignee": {
                        "userId": 7,
                        "name": "内部张三",
                        "email": "",
                    }
                }
            },
        )
        with (
            patch.object(
                TicketSnowBitableWritebackService, "_match_open_id_by_name_unique_sync", return_value="ou_name"
            ) as match,
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
                ".query_feishu_user_by_email_async",
                AsyncMock(side_effect=AssertionError("明确空 identity 邮箱不得查询旧邮箱")),
            ),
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

    @pytest.mark.parametrize(
        "source",
        [
            {"service_now_pull": {"table": "incident", "recordId": "a" * 32}},
            {"sg_otrs_pull": {"recordId": "2"}},
            {"external_sync": {"sourceSystem": "snow_pull"}},
            {"external_sync": {"source": {"system": "sg_pull"}}},
        ],
    )
    @pytest.mark.asyncio
    async def test_sn_without_identity_does_not_use_external_legacy_email(self, source):
        """SN/SG 无 identity 时禁止使用 external_field_mapping 旧邮箱，按当前 ORM 姓名匹配。"""
        ticket = _ticket(
            current_assignee_id=7,
            current_assignee_name="内部张三",
            current_assignee_email="legacy@example.com",
            extra_data={**source, "external_field_mapping": {"currentAssigneeEmail": "external@example.com"}},
        )
        with (
            patch.object(
                TicketSnowBitableWritebackService, "_match_open_id_by_name_unique_sync", return_value="ou_name"
            ) as match,
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
                ".query_feishu_user_by_email_async",
                AsyncMock(side_effect=AssertionError("SN 不能读取旧外部邮箱")),
            ),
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
            extra_data={
                "assignment_identity": {
                    "currentAssignee": {
                        "userId": 7,
                        "name": "旧人",
                        "email": "old@example.com",
                    }
                }
            },
        )
        with (
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
                ".query_feishu_user_by_email_async",
                AsyncMock(side_effect=AssertionError("空内部槽位不得回退旧邮箱")),
            ),
            patch.object(TicketSnowBitableWritebackService, "_match_open_id_by_name_sync") as match,
        ):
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

    @pytest.mark.parametrize(
        "role,id_col,name_col,field",
        [
            ("firstLine", "first_line_assignee_id", "first_line_assignee_name", "first_line_assignee_name"),
            ("firstLine", "first_line_assignee_id", "first_line_assignee_name", "firstLineAssigneeName"),
            ("internalOwner", "internal_owner_id", "internal_owner_name", "internal_owner_name"),
            ("internalOwner", "internal_owner_id", "internal_owner_name", "internalOwner"),
            ("internalOwner", "internal_owner_id", "internal_owner_name", "internalOwnerName"),
        ],
    )
    @pytest.mark.asyncio
    async def test_other_internal_role_aliases_use_final_identity(self, role, id_col, name_col, field):
        """一线与负责人别名采用同一身份校验，避免外部旧人覆盖。"""
        ticket = _ticket(
            **{
                id_col: 8,
                name_col: "内部人员",
                "extra_data": {
                    "assignment_identity": {
                        role: {
                            "userId": "8",
                            "name": "内部人员",
                            "email": "final@example.com",
                        }
                    }
                },
            }
        )
        with patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
            ".query_feishu_user_by_email_async",
            AsyncMock(return_value={"openId": "ou_final"}),
        ) as query:
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={},
                ticket=ticket,
                mapping={"ticketField": field, "emailField": "current_assignee_email"},
                raw_value="外部旧人",
            )
        assert result == [{"id": "ou_final"}]
        assert query.await_args.kwargs["email"] == "final@example.com"

    @pytest.mark.asyncio
    async def test_user_email_miss_falls_back_name_then_skip(self):
        """普通字段邮箱解析失败后姓名也未命中时跳过。"""
        with (
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService"
                ".query_feishu_user_by_email_async",
                AsyncMock(return_value={"email": "x@example.com"}),
            ),
            patch.object(TicketSnowBitableWritebackService, "_match_open_id_by_name_sync", return_value=""),
        ):
            result = await TicketSnowBitableWritebackService._convert_user_async(
                db=None,
                runtime_config={},
                ticket=_ticket(),
                mapping={"emailField": "current_assignee_email"},
                raw_value="李四",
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
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed("(IT)商家", "SG FOOD", field_meta)
        assert result == ["SG FOOD"]

    def test_wrap_multiselect_string_type_number(self):
        """元数据 type 为字符串形态（"4"）同样命中包装。"""
        field_meta = {"(IT)商家": {"type": "4"}}
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed("(IT)商家", "SG FOOD", field_meta)
        assert result == ["SG FOOD"]

    def test_list_value_not_double_wrapped(self):
        """已是列表的值（人员 [{"id":...}] 等）不二次包装。"""
        field_meta = {"处理人": {"type": 4}}
        value = [{"id": "ou_abc"}]
        result = TicketSnowBitableWritebackService._wrap_multiselect_if_needed("处理人", value, field_meta)
        assert result is value

    def test_non_multiselect_or_no_meta_passthrough(self):
        """非多选列（type=3 单选）与无元数据场景原样透传。"""
        assert (
            TicketSnowBitableWritebackService._wrap_multiselect_if_needed("状态", "处理中", {"状态": {"type": 3}})
            == "处理中"
        )
        assert TicketSnowBitableWritebackService._wrap_multiselect_if_needed("状态", "处理中", {}) == "处理中"

    @pytest.mark.asyncio
    async def test_build_write_fields_wraps_multiselect_column(self):
        """端到端：映射文本经 valueMap 后写入 MultiSelect 列自动带列表壳。"""
        ticket = _ticket(merchant_name="FOOD ERP")
        field_meta = {"(IT)商家": {"type": 4, "property": {"options": [{"name": "SG FOOD"}]}}}
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)商家",
                    "ticketField": "merchant_name",
                    "valueType": "single_select",
                    "valueMap": {"FOOD ERP": "SG FOOD"},
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta=field_meta,
        )
        assert write_fields == {"(IT)商家": ["SG FOOD"]}
        assert notes == []

    @pytest.mark.asyncio
    async def test_clear_when_empty_writes_null_when_column_has_value(self):
        """clearWhenEmpty：内部字段无值且目标列有值 → 写 None 清空。"""
        ticket = _ticket(resolved_at=None)
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)解决时间",
                    "ticketField": "resolved_at",
                    "valueType": "date",
                    "clearWhenEmpty": True,
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"(IT)解决时间": 1716000000000},
        )
        assert write_fields == {"(IT)解决时间": None}
        assert notes == []

    @pytest.mark.asyncio
    async def test_clear_when_empty_skips_when_column_already_empty(self):
        """clearWhenEmpty：目标列本就无值 → 无事可做跳过留痕。"""
        ticket = _ticket(resolved_at=None)
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)解决时间",
                    "ticketField": "resolved_at",
                    "valueType": "date",
                    "clearWhenEmpty": True,
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"(IT)解决时间": None},
        )
        assert write_fields == {}
        assert notes == ["(IT)解决时间: 内部字段 resolved_at 无值跳过"]

    @pytest.mark.asyncio
    async def test_clear_when_empty_off_keeps_skip_semantics(self):
        """clearWhenEmpty 关闭（默认）：维持原"无值跳过"口径，绝不清空。"""
        ticket = _ticket(resolved_at=None)
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)解决时间",
                    "ticketField": "resolved_at",
                    "valueType": "date",
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"(IT)解决时间": 1716000000000},
        )
        assert write_fields == {}
        assert notes == ["(IT)解决时间: 内部字段 resolved_at 无值跳过"]

    @pytest.mark.asyncio
    async def test_clear_when_empty_skips_on_create(self):
        """新增行豁免：创建路径不产生清空写入。"""
        ticket = _ticket(resolved_at=None)
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)解决时间",
                    "ticketField": "resolved_at",
                    "valueType": "date",
                    "clearWhenEmpty": True,
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"(IT)解决时间": 1716000000000},
            is_create=True,
        )
        assert write_fields == {}
        assert notes == ["(IT)解决时间: 内部字段 resolved_at 无值跳过"]


class TestSourceSystemFieldRead:
    """工单来源取值（external_sync.sourceSystem 第四层回退，2026-12-19）测试。"""

    def test_read_source_system_from_external_sync(self):
        """SN/SG 拉取单：sourceSystem 经 external_sync 嵌套层第四层回退取值。"""
        from modules.ticket.util.ticket_bitable_writeback_util import read_ticket_field_value

        sn_ticket = SimpleNamespace(
            extra_data={
                "external_sync": {"sourceSystem": "snow_pull", "sourceRecordId": "INC001"},
                "external_field_mapping": {"snowTable": "incident"},
            }
        )
        assert read_ticket_field_value(sn_ticket, "sourceSystem") == "snow_pull"

        sg_ticket = SimpleNamespace(
            extra_data={
                "external_sync": {"sourceSystem": "sg_pull"},
                "external_field_mapping": {"ticketType": "Incident"},
            }
        )
        assert read_ticket_field_value(sg_ticket, "sourceSystem") == "sg_pull"

    def test_mapping_layer_takes_priority_over_external_sync(self):
        """同名键优先级：external_field_mapping 优先于 external_sync，不被元数据遮蔽。"""
        from modules.ticket.util.ticket_bitable_writeback_util import read_ticket_field_value

        ticket = SimpleNamespace(
            extra_data={
                "external_sync": {"recordId": "from_meta"},
                "external_field_mapping": {"recordId": "from_mapping"},
            }
        )
        assert read_ticket_field_value(ticket, "recordId") == "from_mapping"

    def test_missing_source_system_returns_none(self):
        """非拉取来源（bitable_pull/手工单等）无 sourceSystem 返回 None（回写留痕跳过）。"""
        from modules.ticket.util.ticket_bitable_writeback_util import read_ticket_field_value

        ticket = SimpleNamespace(extra_data={"external_field_mapping": {"sgRecordId": 1}})
        assert read_ticket_field_value(ticket, "sourceSystem") is None

    @pytest.mark.asyncio
    async def test_build_write_fields_source_system_with_value_map(self):
        """端到端：工单来源映射经 valueMap 把内部码转展示文本写入。"""
        ticket = SimpleNamespace(
            ticket_no="INC00002500001",
            extra_data={"external_sync": {"sourceSystem": "snow_pull"}},
        )
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "工单来源",
                    "ticketField": "sourceSystem",
                    "valueType": "single_select",
                    "valueMap": {"snow_pull": "ServiceNow", "sg_pull": "OTRS"},
                },
            ]
        }
        field_meta = {"工单来源": {"type": 3, "property": {"options": [{"name": "ServiceNow"}, {"name": "OTRS"}]}}}
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta=field_meta,
        )
        assert write_fields == {"工单来源": "ServiceNow"}
        assert notes == []


class TestFillIfEmptyMapping:
    """仅填空映射（模块列等对端人工维护口径，2026-12-17 拍板）测试。"""

    @pytest.mark.asyncio
    async def test_fill_if_empty_skips_when_target_has_value(self):
        """目标列已有值：仅填空映射跳过写入（系统不覆盖表格人工值）。"""
        ticket = _ticket(module_name="POS - 客户端")
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "系统模块",
                    "ticketField": "module_name",
                    "valueType": "text",
                    "fillIfEmpty": True,
                },
            ]
        }
        current_fields = {"系统模块": "店务 - 收货/退货/DDR/PO"}
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields=current_fields,
        )
        assert write_fields == {}
        assert any("仅填空跳过" in note for note in notes)

    @pytest.mark.asyncio
    async def test_fill_if_empty_writes_when_target_empty(self):
        """目标列为空：仅填空映射正常写入系统值。"""
        ticket = _ticket(module_name="POS - 客户端")
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "系统模块",
                    "ticketField": "module_name",
                    "valueType": "text",
                    "fillIfEmpty": True,
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"系统模块": None},
        )
        assert write_fields == {"系统模块": "POS - 客户端"}
        assert notes == []

    @pytest.mark.asyncio
    async def test_fill_if_empty_no_effect_on_create_path(self):
        """新增路径：current_fields 只含附件空列构造（真实形态），仅填空不拦截。"""
        ticket = _ticket(module_name="POS - 客户端")
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "系统模块",
                    "ticketField": "module_name",
                    "valueType": "text",
                    "fillIfEmpty": True,
                },
                {
                    "bitableField": "(IT)工单附件",
                    "valueType": "attachment",
                },
            ]
        }
        # 真实新增路径形态：current_fields 仅由附件映射的 bitableField 空列表构造
        current_fields = {"(IT)工单附件": []}
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields=current_fields,
        )
        # 非附件字段在新增路径取不到现值 → 仅填空不拦截，照常进写入集
        assert write_fields.get("系统模块") == "POS - 客户端"

    @pytest.mark.asyncio
    async def test_plain_mapping_unaffected(self):
        """未开启仅填空的映射保持原语义：现值有值也照常写入（diff 段决定是否落盘）。"""
        ticket = _ticket(module_name="POS - 客户端")
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "系统模块",
                    "ticketField": "module_name",
                    "valueType": "text",
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            current_fields={"系统模块": "店务 - 收货/退货/DDR/PO"},
        )
        assert write_fields == {"系统模块": "POS - 客户端"}
        assert notes == []

    def test_normalize_keeps_fill_if_empty(self):
        """配置归一化保留 fillIfEmpty 布尔（默认关）。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_writeback_config({
            "fieldMappings": [
                {"bitableField": "系统模块", "ticketField": "module_name", "valueType": "text", "fillIfEmpty": True},
                {"bitableField": "(IT)事件简述_DETAILS", "ticketField": "description", "valueType": "text"},
            ]
        })
        assert config["fieldMappings"][0]["fillIfEmpty"] is True
        assert config["fieldMappings"][1]["fillIfEmpty"] is False


class TestReadTicketFieldValue:
    """工单字段读取三层回退（ORM 列 → extra_data 顶层 → external_field_mapping 嵌套层）测试。"""

    def test_orm_column_takes_priority(self):
        """ORM 列存在时直接返回列值，不查 extra_data。"""
        ticket = _ticket(current_assignee_name="张三")
        assert TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "current_assignee_name") == "张三"

    def test_ticket_status_read_still_uses_external_mapping_value(self):
        """身份回写接线不改变 ticketStatus 的外部事实读取口径。"""
        ticket = _ticket(extra_data={"external_field_mapping": {"ticketStatus": "Resolved"}})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "ticketStatus") == "Resolved"

    def test_extra_data_top_level_key(self):
        """非 ORM 字段回退 extra_data 顶层键。"""
        ticket = _ticket(extra_data={"l1Response": "10min"})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "l1Response") == "10min"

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
        assert (
            TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "currentAssigneeEmail")
            == "yuwei.wu@dmall.com"
        )
        assert (
            TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "firstLineAssigneeEmail")
            == "yuwei.wu@dmall.com"
        )

    def test_nested_mapping_not_dict_is_ignored(self):
        """嵌套层非 dict（脏数据）时安全返回 None 不抛错。"""
        ticket = _ticket(extra_data={"external_field_mapping": "corrupted"})
        assert TicketSnowBitableWritebackService._read_ticket_field_value(ticket, "currentAssigneeEmail") is None

    def test_missing_everywhere_returns_none(self):
        """三层都无值返回 None（调用方跳过该字段）。"""
        assert TicketSnowBitableWritebackService._read_ticket_field_value(_ticket(), "notExistField") is None

    def test_empty_field_name_returns_none(self):
        """空字段名直接返回 None。"""
        assert TicketSnowBitableWritebackService._read_ticket_field_value(_ticket(), "") is None


class TestDiffAndEquality:
    """diff 防环与现值比较测试。"""

    def test_diff_only_keeps_changed(self):
        """diff 只保留与现值不一致的字段。"""
        diff = TicketSnowBitableWritebackService.diff_fields(
            {"状态": "处理中", "标题": "新标题"},
            {"状态": "处理中", "标题": "旧标题"},
        )
        assert diff == {"标题": "新标题"}

    def test_diff_empty_when_all_equal(self):
        """全部一致时 diff 为空（防环：不发出 PUT）。"""
        diff = TicketSnowBitableWritebackService.diff_fields(
            {"状态": "处理中"},
            {"状态": "处理中"},
        )
        assert diff == {}

    def test_user_value_equality_by_ids(self):
        """人员字段按 open_id 集合比较。"""
        assert TicketSnowBitableWritebackService._bitable_value_equal(
            [{"id": "ou_1"}], [{"id": "ou_1", "name": "张三"}]
        )
        assert not TicketSnowBitableWritebackService._bitable_value_equal([{"id": "ou_1"}], [{"id": "ou_2"}])

    def test_none_current_means_diff(self):
        """现值缺失（字段不存在）视为有差异。"""
        assert TicketSnowBitableWritebackService._bitable_value_equal("x", None) is False


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    """禁止回写单元测试真实外发 HTTP。"""
    import httpx

    monkeypatch.setattr(httpx.AsyncClient, "request", AsyncMock(side_effect=AssertionError("禁止真实 HTTP")))


def _database(latest):
    """执行真实 DAO，只替换锁定查询返回的数据库最新工单。"""
    db = MagicMock()
    query = db.query.return_value.filter.return_value
    query.populate_existing.return_value.with_for_update.return_value.first.return_value = latest
    return db


@pytest.fixture
def ordinary_env(bitable_service, monkeypatch):
    """单票编排和定位器真实执行，仅隔离网络和查询边界。"""
    ticket = _ticket(extra_data={"internal_status_sync": {"writebackAllowed": True, "targetInternalStatus": "processing"}})
    latest = _ticket(extra_data={"concurrent_domain": {"version": 2}})
    config = _writeback_config(
        dryRun=False,
        fieldMappings=[
            {"bitableField": "状态", "ticketField": "status", "valueType": "text"},
        ],
    )
    full = {"feishuAuth": {"appId": "app", "appSecret": "secret"}, "snowPull": {"bitableWriteback": config}}
    fields = {"工单编号": ticket.ticket_no, "状态": "closed"}
    bitable_service.search_records.return_value = [BitableRecord("rec_found", fields)]
    env = SimpleNamespace(
        ticket=ticket,
        latest=latest,
        db=_database(latest),
        config=config,
        full=full,
        client=bitable_service,
        fields=fields,
        update=AsyncMock(),
        create=AsyncMock(return_value={"data": {"record": {"record_id": "rec_created"}}}),
    )
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config_sync", lambda db: full)
    monkeypatch.setattr(TicketSyncNotifyService, "query_bitable_fields_async", AsyncMock(return_value=[]))
    monkeypatch.setattr(TicketSyncNotifyService, "update_bitable_record_fields_async", env.update)
    monkeypatch.setattr(TicketSyncNotifyService, "create_bitable_record_async", env.create)
    monkeypatch.setattr(
        TicketSnowBitableWritebackService,
        "_resolve_record_shared_url_async",
        AsyncMock(return_value=""),
    )
    return env


@pytest.mark.parametrize("dry_run", [False, True])
async def test_resolution_ordinary_reverse_fill(ordinary_env, dry_run):
    """单票定位后采用已有飞书时间，不发更新；演练不落库。"""
    env = ordinary_env
    env.config.update(dryRun=dry_run, fieldMappings=[{
        "ticketField": "resolved_at", "bitableField": "Done", "valueType": "date", "clearWhenEmpty": True,
    }])
    env.fields["Done"] = 1700000000000
    for row in (env.ticket, env.latest):
        row.resolved_at = None
        row.extra_data["external_field_mapping"] = {"handlingRequired": False, "resolutionCandidate": None}
    query = env.db.query.return_value.filter.return_value.order_by.return_value
    query.populate_existing.return_value.with_for_update.return_value.all.return_value = [env.latest]
    result = await _run(env)
    assert result["reason"] == "no_writable_fields"
    assert env.latest.resolved_at == (None if dry_run else datetime.fromtimestamp(1700000000))
    env.update.assert_not_awaited()
    env.create.assert_not_awaited()


async def _run(env):
    """执行普通 SN 单票回写。"""
    return await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db, env.ticket, sync_scene="snow_pull"
    )


@pytest.mark.parametrize("credentials", [{}, {"appId": "app"}, {"appSecret": "secret"}])
async def test_missing_credentials_fails_explicitly(ordinary_env, credentials):
    """缺任一凭证都明确失败，不走旧反查实现。"""
    env = ordinary_env
    env.full["feishuAuth"] = credentials
    summary = await _run(env)
    assert summary["reason"] == "missing_app_id_or_secret"
    env.client.constructor.assert_not_called()
    env.db.query.assert_not_called()
    env.db.commit.assert_not_called()
    env.db.rollback.assert_not_called()
    env.create.assert_not_awaited()


@pytest.mark.parametrize(
    "mode,scoped,number,expected",
    [
        ("field_match", True, "INC00002500001", "rec_cached"),
        ("field_match", True, "OTHER", "rec_found"),
        ("record_id", True, "OTHER", "rec_cached"),
        ("record_id", False, "OTHER", "rec_found"),
        ("record_id", False, "INC00002500001", "rec_cached"),
    ],
)
async def test_cache_is_validated_with_mode_and_scope(ordinary_env, mode, scoped, number, expected):
    """缓存先读取；field_match/legacy 验证编号，同目标 record_id 允许不同编号。"""
    env = ordinary_env
    cached = {"recordId": "rec_cached"}
    if scoped:
        cached.update(appToken="app_x", tableId="tbl_x")
    env.ticket.extra_data["snow_bitable_writeback"] = cached
    env.config["lookup"]["mode"] = mode
    env.client.get_records.return_value = BitableReadResult(
        records={
            "rec_cached": BitableRecord("rec_cached", {"工单编号": number, "状态": "closed"}),
        }
    )
    summary = await _run(env)
    assert summary["recordId"] == expected
    env.client.get_records.assert_awaited_once_with(["rec_cached"])
    assert env.client.search_records.await_count == int(expected == "rec_found")
    assert env.ticket.extra_data["snow_bitable_writeback"]["recordId"] == expected


@pytest.mark.parametrize(
    "status,reason",
    [
        ("forbidden", "cached_record_forbidden"),
        ("unknown", "cached_record_validation_incomplete"),
    ],
)
async def test_unknown_and_forbidden_do_not_search_or_create(ordinary_env, status, reason):
    """权限和未知状态不是 missing，不反查、不创建、不续存未确认 ID。"""
    env = ordinary_env
    env.ticket.extra_data = {"snow_bitable_writeback": {"recordId": "rec_cached"}}
    env.client.get_records.return_value = BitableReadResult(**{status: {"rec_cached"}})
    summary = await _run(env)
    assert summary["reason"] == reason
    env.client.search_records.assert_not_awaited()
    env.create.assert_not_awaited()
    env.update.assert_not_awaited()
    env.db.query.assert_not_called()


async def test_confirmed_absent_searches_and_saves_new_id(ordinary_env):
    """明确 absent 后反查，保存新 ID，保留并发新增域。"""
    env = ordinary_env
    env.ticket.extra_data = {"snow_bitable_writeback": {"recordId": "rec_deleted"}}
    env.client.get_records.return_value = BitableReadResult(absent={"rec_deleted"})
    await _run(env)
    env.client.search_records.assert_awaited_once_with("工单编号", [env.ticket.ticket_no])
    assert env.latest.extra_data["snow_bitable_writeback"]["recordId"] == "rec_found"
    assert env.latest.extra_data["concurrent_domain"] == {"version": 2}


@pytest.mark.parametrize("outcome", ["search_failure", "conflict", "incomplete"])
async def test_failed_or_conflicting_lookup_never_creates(ordinary_env, monkeypatch, outcome):
    """失败、重复命中和不完整结果均不能进入创建路径。"""
    env = ordinary_env
    if outcome == "search_failure":
        env.client.search_records.side_effect = RuntimeError("search unavailable")
    elif outcome == "conflict":
        env.client.search_records.return_value.append(BitableRecord("rec_duplicate", dict(env.fields)))
    else:
        monkeypatch.setattr(
            TicketBitableRecordLocatorService, "locate_records", AsyncMock(return_value=BitableRecordLookupResult())
        )
    summary = await _run(env)
    assert summary["skipped"] is True
    env.create.assert_not_awaited()
    env.update.assert_not_awaited()
    env.db.query.assert_not_called()


@pytest.mark.parametrize("result", ["updated", "no_diff", "failed", "no_fields"])
async def test_confirmed_location_saved_after_any_write_outcome(ordinary_env, result):
    """无差异、无字段、成功和后续失败都缓存已经确认的定位。"""
    env = ordinary_env
    if result == "no_diff":
        env.fields["状态"] = "processing"
    elif result == "failed":
        env.update.side_effect = RuntimeError("update unavailable")
    elif result == "no_fields":
        env.ticket.status = ""
    summary = await _run(env)
    assert env.latest.extra_data["snow_bitable_writeback"]["recordId"] == "rec_found"
    assert env.latest.extra_data["snow_bitable_writeback"]["appToken"] == "app_x"
    assert env.latest.extra_data["concurrent_domain"] == {"version": 2}
    env.db.commit.assert_called_once()
    env.client.get_records.assert_not_awaited()
    if result == "failed":
        assert "update unavailable" in summary["reason"]
    elif result == "no_diff":
        assert summary["reason"] == "no_diff"
        env.update.assert_not_awaited()


@pytest.mark.parametrize("path", ["update", "create", "no_diff"])
async def test_dry_run_has_zero_cache_and_database_writes(ordinary_env, path):
    """演练更新、新增和无差异均不改缓存、不写数据库。"""
    env = ordinary_env
    env.config["dryRun"] = True
    if path == "create":
        env.client.search_records.return_value = []
    elif path == "no_diff":
        env.fields["状态"] = "processing"
    before = deepcopy(env.ticket.extra_data)
    await _run(env)
    assert env.ticket.extra_data == before
    env.db.query.assert_not_called()
    env.db.commit.assert_not_called()
    env.db.rollback.assert_not_called()
    env.update.assert_not_awaited()
    env.create.assert_not_awaited()


async def test_missing_create_eligibility_precedes_metadata(ordinary_env, monkeypatch):
    """未开启创建时在字段元数据与附件处理之前退出。"""
    env = ordinary_env
    env.config["createWhenMissing"] = False
    env.client.search_records.return_value = []
    metadata = AsyncMock(return_value=[])
    monkeypatch.setattr(TicketSyncNotifyService, "query_bitable_fields_async", metadata)
    summary = await _run(env)
    assert summary["reason"] == "record_not_found_and_create_disabled"
    metadata.assert_not_awaited()
    env.create.assert_not_awaited()


async def test_recent_create_guard_is_preserved(ordinary_env):
    """近期创建的缓存记录明确 absent 时仍拒绝新增。"""
    env = ordinary_env
    env.ticket.extra_data = {
        "snow_bitable_writeback": {
            "recordId": "rec_recent",
            "created": True,
            "lastWritebackAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    }
    env.client.get_records.return_value = BitableReadResult(absent={"rec_recent"})
    env.client.search_records.return_value = []
    summary = await _run(env)
    assert summary["reason"].startswith("recent_create_guard_hit:")
    env.create.assert_not_awaited()
    env.db.query.assert_not_called()


async def test_create_saves_confirmed_id(ordinary_env):
    """确认不存在且允许创建时仍走单票 POST，并保存新记录 ID。"""
    env = ordinary_env
    env.client.search_records.return_value = []
    summary = await _run(env)
    assert summary["created"] is True
    env.create.assert_awaited_once()
    assert env.latest.extra_data["snow_bitable_writeback"]["recordId"] == "rec_created"


async def test_targeted_field_uses_locator_fields_without_reget(ordinary_env, monkeypatch):
    """定向回写直接消费定位器字段，不使用第二次记录 GET。"""
    env = ordinary_env
    fields = AsyncMock(return_value=[{"field_name": "SLA", "type": "1"}])
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config_sync", lambda db: env.full)
    monkeypatch.setattr(TicketSyncNotifyService, "query_bitable_fields_async", fields)
    env.client.search_records.return_value = [
        BitableRecord("rec_found", {"工单编号": env.ticket.ticket_no, "SLA": "old"})
    ]
    result = await TicketSnowBitableWritebackService.writeback_existing_field_async(
        config=env.full,
        ticket=env.ticket,
        bitable_field="SLA",
        value="new",
        dry_run=False,
    )
    assert result["updated"] is True
    env.client.get_records.assert_not_awaited()


def test_attach_ticket_audit_merges_latest_ticket_and_record_url():
    """直接执行真实 DAO，留痕合并数据库最新 JSON 并写入 recordUrl。"""
    ticket = _ticket(extra_data={"stale_domain": {"discard": False}})
    latest = _ticket(
        extra_data={
            "concurrent_domain": {"version": 2},
            "snow_bitable_writeback": {"feishuLinkReplied": True, "recordUrl": "https://old"},
        }
    )
    db = _database(latest)
    TicketSnowBitableWritebackService._attach_ticket_audit(
        db,
        ticket,
        {"updated": True, "recordUrl": "https://new"},
        record_id="rec_confirmed",
        target=BitableTarget("app_x", "tbl_x", "app", "secret"),
    )
    assert latest.extra_data == {
        "concurrent_domain": {"version": 2},
        "snow_bitable_writeback": {
            "feishuLinkReplied": True,
            "recordUrl": "https://new",
            "recordId": "rec_confirmed",
            "appToken": "app_x",
            "tableId": "tbl_x",
            "updated": True,
            "created": False,
            "dryRun": False,
            "reason": "",
            "lastWritebackAt": latest.extra_data["snow_bitable_writeback"]["lastWritebackAt"],
        },
    }
    assert ticket.extra_data == latest.extra_data
    db.commit.assert_called_once()


class TestExternalStatusWriteGate:
    """研发列服从统一决策，只有授权的事件才能覆盖已有值。"""

    @staticmethod
    def _status_writeback() -> dict:
        """状态列回写映射（single_select，valueMap 按内部状态码给选项文本）。"""
        return {
            "fieldMappings": [
                {
                    "bitableField": "(RD)工單狀態",
                    "ticketField": "status",
                    "valueType": "single_select",
                    "valueMap": {"closed": "7. 关闭工单", "processing": "处理中"},
                },
            ]
        }

    @staticmethod
    def _status_field_meta() -> dict:
        """状态列元数据（单选，含两个选项）。"""
        return {
            "(RD)工單狀態": {
                "type": 3,
                "property": {"options": [{"name": "7. 关闭工单"}, {"name": "1.1线-待处理"}]},
            }
        }

    @staticmethod
    def _snow_ticket(
        *,
        audit: dict,
        snapshot_status: str = "Complete",
        internal_status: str = "pending",
    ) -> SimpleNamespace:
        """构造带守卫审计与外部状态快照的工单桩。"""
        return SimpleNamespace(
            ticket_id=1,
            ticket_no="SCTASK000000650874",
            status=internal_status,
            extra_data={
                "external_sync": {"statusGuard": audit},
                "external_field_mapping": {"ticketStatus": snapshot_status},
            },
        )

    @staticmethod
    def _status_sync_config(status_mappings: list) -> dict:
        """全局同步配置（仅 statusMappings 段参与状态列口径）。"""
        return {"statusMappings": status_mappings}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scene", ["snow_pull", "sg_pull"])
    @pytest.mark.parametrize("allowed,occupied,expected", [
        (False, True, {}), (True, True, {"(RD)工單狀態": "7. 关闭工单"}),
        (False, False, {"(RD)工單狀態": "7. 关闭工单"}),
    ])
    async def test_final_status_is_the_only_source(self, scene, allowed, occupied, expected):
        """不再按外部文本重算研发列；初次补空与事件回写分开。"""
        ticket = self._snow_ticket(audit={"kept": True}, internal_status="closed", snapshot_status="Open")
        ticket.extra_data["internal_status_sync"] = {"writebackAllowed": allowed, "targetInternalStatus": "closed"}
        fields, _ = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None, runtime_config={}, ticket=ticket, sync_scene=scene,
            current_fields={"(RD)工單狀態": "人工维护"} if occupied else {},
            writeback=self._status_writeback(), field_meta=self._status_field_meta(),
            sync_config=self._status_sync_config([{"keywords": ["Open"], "status": "pending"}]),
        )
        assert fields == expected

    @pytest.mark.asyncio
    async def test_consumed_decision_keeps_later_manual_value(self):
        """同一回流决策已成功写入后，后续回写不得覆盖表格人工改动。"""
        ticket = self._snow_ticket(audit={}, internal_status="closed", snapshot_status="Open")
        ticket.extra_data["internal_status_sync"] = {
            "writebackAllowed": True, "targetInternalStatus": "closed", "writebackId": "event-1",
        }
        ticket.extra_data["snow_bitable_writeback"] = {"statusDecisionId": "event-1"}
        fields, _ = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None, runtime_config={}, ticket=ticket, sync_scene="snow_pull",
            current_fields={"(RD)工單狀態": "人工维护"},
            writeback=self._status_writeback(), field_meta=self._status_field_meta(), sync_config={},
        )
        assert not fields

    @pytest.mark.asyncio
    async def test_missing_audit_keeps_legacy_behavior(self):
        """无守卫审计（存量数据）→ 维持原口径：读内部列经 valueMap 写入。"""
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC00002500001",
            status="processing",
            extra_data={},
        )
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=self._status_writeback(),
            ticket=ticket,
            field_meta={},
            sync_config={"statusMappings": []},
            sync_scene="snow_pull",
        )
        assert write_fields == {"(RD)工單狀態": "处理中"}
        assert notes == []

    @pytest.mark.asyncio
    async def test_non_status_mapping_unaffected(self):
        """非 status 映射（如商家列）不受状态闸门口径影响。"""
        ticket = self._snow_ticket(
            audit={"kept": True, "reason": "snow_status_text_unchanged", "incomingStatusText": "Complete"},
        )
        ticket.merchant_name = "FOOD ERP"
        writeback = {
            "fieldMappings": [
                {
                    "bitableField": "(IT)商家",
                    "ticketField": "merchant_name",
                    "valueType": "single_select",
                    "valueMap": {"FOOD ERP": "SG FOOD"},
                },
            ]
        }
        write_fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
            db=None,
            runtime_config={},
            writeback=writeback,
            ticket=ticket,
            field_meta={},
            sync_config={"statusMappings": []},
            sync_scene="snow_pull",
        )
        assert write_fields == {"(IT)商家": "SG FOOD"}
        assert notes == []


@pytest.mark.asyncio
async def test_legacy_text_mapping_writes_numeric_sla_value():
    """旧文本映射遇到实际数字列，生成数字 JSON 值且不影响客户状态。"""
    ticket = _ticket()
    ticket.extra_data = {"external_field_mapping": {"slaRemainingSeconds": -123, "customerExternalStatus": "Assigned"}}
    fields, notes = await TicketSnowBitableWritebackService.build_write_fields_async(
        db=MagicMock(), runtime_config={}, ticket=ticket,
        writeback={"fieldMappings": [
            {"bitableField": "SLA", "ticketField": "slaRemainingSeconds", "valueType": "text"},
            {"bitableField": "Customer", "ticketField": "customerExternalStatus", "valueType": "single_select"},
        ]},
        field_meta={"SLA": {"type": 2}, "Customer": {"type": 3, "property": {"options": [{"name": "Assigned"}]}}},
        sync_scene="sg_pull",
    )
    assert fields == {"SLA": -123, "Customer": "Assigned"}
    assert not notes
