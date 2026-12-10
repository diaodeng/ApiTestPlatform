"""
ServiceNow 工单拉取（snowPull）服务测试。

覆盖：字段映射与模型转换、快照去重、来源冲突策略、双层查找改号分支、查询构建与配置归一化。
"""

from types import SimpleNamespace
from unittest.mock import patch

from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _sample_display_record() -> dict:
    """构造一条 display_value=true 模式的 ServiceNow incident 记录样例。"""
    return {
        "sys_id": "025e05cc3b7c4bd80b92eadc73e45a42",
        "number": "INC00001513626",
        "task_effective_number": "INC00001513626",
        "short_description": "Store reported HHT missing Garden DSP Order Receiving.",
        "description": (
            "Store reported HHT missing Garden DSP Order Receiving.\nPO#: 52689019\nDelivery Date: 07/05/2026"
        ),
        "state": "In Progress",
        "priority": "3 - Moderate",
        "sys_created_on": "2026-05-07 01:52:55",
        "sys_updated_on": "2026-05-07 01:52:55",
        "caller_id": "lipchen@dairy-farm.com.hk",
        "caller_id.email": "lipchen@dairy-farm.com.hk",
        "assigned_to": "",
        "assignment_group": "DFVDR JV Dmall",
        "u_dfi_subcategory": "User-Login SSO Error",
        "category": "application",
        "subcategory": "store_ops",
    }


def _pull_config(**overrides) -> dict:
    """构造归一化后的 snowPull 配置（默认值 + 指定覆盖）。"""
    config = TicketSyncConfigService.normalize_service_now_pull_config(
        {"enabled": True, "instanceUrl": "https://snow.example.com"}
    )
    config.update(overrides)
    return config


def _table_config(**overrides) -> dict:
    """构造 incident 表配置。"""
    row = TicketSyncConfigService.normalize_service_now_pull_tables(
        [{"table": "incident", "enabled": True}]
    )[0]
    row.update(overrides)
    return row


class TestBuildServiceNowPullSyncObject:
    """SN 记录转外部同步模型测试。"""

    def test_builds_sync_object_with_default_mappings(self):
        """默认映射应产出 ticketNo/标题/描述/状态/模块等关键字段并写快照元数据。"""
        sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=_sample_display_record(),
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        assert sync_object is not None
        assert sync_object.ticket_no == "INC00001513626"
        assert "Store reported HHT" in sync_object.title
        assert "PO#: 52689019" in sync_object.description
        # ticketVender 固定 ServiceNow（别名映射到 projectName）；状态文本进 ticketStatus；u_dfi_subcategory 进模块
        assert sync_object.project_name == "ServiceNow"
        assert sync_object.extra_data["external_field_mapping"]["ticketStatus"] == "In Progress"
        assert sync_object.extra_data["external_field_mapping"]["ticketModle"] == "User-Login SSO Error"
        # 优先级 "3 - Moderate" 按前导数字映射为 P2
        assert sync_object.internal_priority == "P2"
        assert sync_object.customer_priority in ("Level B", "P2")
        # 快照元数据：recordId=sys_id、来源系统、表名
        snow_meta = sync_object.extra_data["service_now_pull"]
        assert snow_meta["recordId"] == "025e05cc3b7c4bd80b92eadc73e45a42"
        assert snow_meta["table"] == "incident"
        assert snow_meta["sourceSystem"] == TicketServiceNowPullService.SOURCE_SYSTEM
        assert len(snow_meta["snapshotHash"]) == 64
        assert sync_object.source.system == "snow_pull"
        assert sync_object.source.record_id == "025e05cc3b7c4bd80b92eadc73e45a42"
        assert "snow.example.com" in sync_object.ticket_url

    def test_custom_mapping_overrides_default(self):
        """配置 fieldMappings 应覆盖默认映射的同名字段。"""
        table_config = _table_config(
            fieldMappings=[{"sourceField": "category", "targetField": "ticketModle"}]
        )
        sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=_sample_display_record(),
            table="incident",
            config=_pull_config(),
            table_config=table_config,
        )
        assert sync_object is not None
        assert sync_object.extra_data["external_field_mapping"]["ticketModle"] == "application"

    def test_returns_none_when_required_fields_missing(self):
        """缺少必填字段（如无创建时间）时应返回 None 并计入失败。"""
        record = _sample_display_record()
        record["sys_created_on"] = ""
        sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=record,
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        assert sync_object is None

    def test_description_falls_back_to_short_description(self):
        """描述为空时应回退 short_description，保证必填字段尽量满足。"""
        record = _sample_display_record()
        record["description"] = ""
        sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=record,
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        assert sync_object is not None
        assert sync_object.description == record["short_description"]

    def test_sctask_description_falls_back_to_ritm_variables(self):
        """sc_task 描述为空且提供请求头时应拉取父单 RITM 表单变量拼为描述。"""
        record = _sample_display_record()
        record["description"] = ""
        record["request_item"] = {
            "display_value": "RITM000000552449",
            "link": "https://snow.example.com/api/now/table/sc_req_item/6125637d93c99354263bbbe97bba10af",
        }
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service."
            "TicketServiceNowVariableService.fetch_variables_text",
            return_value="Hi all,\n\nPlease add the flat key",
        ) as variables_mock:
            sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
                record=record,
                table="sc_task",
                config=_pull_config(),
                table_config=_table_config(),
                request_headers={"Authorization": "Basic test"},
            )
        assert sync_object is not None
        assert sync_object.description == "Hi all,\n\nPlease add the flat key"
        # 父单引用原样透传（由子服务解析 sys_id），无需在转换层拆解
        assert variables_mock.call_args.kwargs["request_item_ref"] == record["request_item"]
        assert variables_mock.call_args.kwargs["task_sys_id"] == record["sys_id"]

    def test_sctask_description_without_headers_keeps_short_description_fallback(self):
        """sc_task 描述为空但未提供请求头（老调用方/测试桩）时保持回退 short_description。"""
        record = _sample_display_record()
        record["description"] = ""
        record["request_item"] = {
            "display_value": "RITM000000552449",
            "link": "https://snow.example.com/api/now/table/sc_req_item/6125637d93c99354263bbbe97bba10af",
        }
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service."
            "TicketServiceNowVariableService.fetch_variables_text"
        ) as variables_mock:
            sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
                record=record,
                table="sc_task",
                config=_pull_config(),
                table_config=_table_config(),
            )
        assert sync_object is not None
        assert sync_object.description == record["short_description"]
        variables_mock.assert_not_called()

    def test_snapshot_hash_changes_with_state(self):
        """状态文本变化应改变快照哈希（变化能感知），噪声字段不影响哈希。"""
        base = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=_sample_display_record(),
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        changed = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record={**_sample_display_record(), "state": "Resolved"},
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        noise = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record={**_sample_display_record(), "sys_updated_by": "someone@x.com"},
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        base_hash = base.extra_data["service_now_pull"]["snapshotHash"]
        assert base_hash != changed.extra_data["service_now_pull"]["snapshotHash"]
        # sys_updated_by 属于 SN 内部噪声字段，不进哈希白名单
        assert (
            base.extra_data["service_now_pull"]["snapshotHash"]
            == noise.extra_data["service_now_pull"]["snapshotHash"]
        )

    def test_snapshot_hash_changes_with_close_notes(self):
        """close_notes（stepReason）变化应改变快照哈希，保证关闭备注追加能触发重新入库。"""
        base = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record=_sample_display_record(),
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        changed = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record={**_sample_display_record(), "close_notes": "已修复并验证通过"},
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        base_hash = base.extra_data["service_now_pull"]["snapshotHash"]
        assert base_hash != changed.extra_data["service_now_pull"]["snapshotHash"]

    def test_close_notes_mapped_to_step_reason(self):
        """close_notes 应默认映射为 stepReason（排查过程评论来源），非空才写入。"""
        sync_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record={**_sample_display_record(), "close_notes": "Root cause: POS cache stale"},
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        assert sync_object is not None
        assert sync_object.step_reason == "Root cause: POS cache stale"
        # 空值不写入
        empty_object = TicketServiceNowPullService.build_service_now_pull_sync_object(
            record={**_sample_display_record(), "close_notes": ""},
            table="incident",
            config=_pull_config(),
            table_config=_table_config(),
        )
        assert empty_object is not None
        assert not empty_object.step_reason


class TestShouldSkipServiceNowPullRecord:
    """快照去重判断测试。"""

    def test_skips_when_hash_and_record_unchanged(self):
        existing = SimpleNamespace(extra_data={"service_now_pull": {"recordId": "sys_1", "snapshotHash": "h1"}})
        sync_object = SimpleNamespace(extra_data={"service_now_pull": {"recordId": "sys_1", "snapshotHash": "h1"}})
        should_skip, reason = TicketServiceNowPullService.should_skip_service_now_pull_record(
            existing_ticket=existing, sync_object=sync_object
        )
        assert should_skip is True
        assert reason == "snapshot_not_changed"

    def test_not_skip_when_hash_changed(self):
        existing = SimpleNamespace(extra_data={"service_now_pull": {"recordId": "sys_1", "snapshotHash": "h1"}})
        sync_object = SimpleNamespace(extra_data={"service_now_pull": {"recordId": "sys_1", "snapshotHash": "h2"}})
        should_skip, _ = TicketServiceNowPullService.should_skip_service_now_pull_record(
            existing_ticket=existing, sync_object=sync_object
        )
        assert should_skip is False

    def test_not_skip_without_existing_meta(self):
        existing = SimpleNamespace(extra_data={"other": {}})
        sync_object = SimpleNamespace(extra_data={"service_now_pull": {"recordId": "sys_1", "snapshotHash": "h1"}})
        should_skip, _ = TicketServiceNowPullService.should_skip_service_now_pull_record(
            existing_ticket=existing, sync_object=sync_object
        )
        assert should_skip is False


class TestResolveServiceNowConflict:
    """来源冲突策略测试。"""

    def test_skips_bitable_owned_ticket_with_skip_policy(self):
        existing = SimpleNamespace(
            extra_data={"external_sync": {"sync_state": {"sync_scene": "bitable_pull"}}}
        )
        should_skip, reason = TicketServiceNowPullService.resolve_service_now_conflict(
            existing_ticket=existing, conflict_policy="skip"
        )
        assert should_skip is True
        assert reason == "snow_conflict_bitable_owner"

    def test_falls_back_to_source_system_scene_inference(self):
        """历史工单无 sync_scene 时按来源系统推断（feishu_bitable_pull → bitable_pull）。"""
        existing = SimpleNamespace(
            extra_data={"external_sync": {"sourceSystem": "feishu_bitable_pull"}}
        )
        should_skip, _ = TicketServiceNowPullService.resolve_service_now_conflict(
            existing_ticket=existing, conflict_policy="skip"
        )
        assert should_skip is True

    def test_overwrite_policy_never_skips(self):
        existing = SimpleNamespace(
            extra_data={"external_sync": {"sync_state": {"sync_scene": "bitable_pull"}}}
        )
        should_skip, _ = TicketServiceNowPullService.resolve_service_now_conflict(
            existing_ticket=existing, conflict_policy="overwrite"
        )
        assert should_skip is False

    def test_snow_owned_ticket_not_conflict(self):
        """snow_pull 来源的存量单走正常快照去重，不属于冲突。"""
        existing = SimpleNamespace(
            extra_data={"external_sync": {"sync_state": {"sync_scene": "snow_pull"}}}
        )
        should_skip, _ = TicketServiceNowPullService.resolve_service_now_conflict(
            existing_ticket=existing, conflict_policy="skip"
        )
        assert should_skip is False


class TestResolveExistingTicket:
    """双层查找与改号分支测试。"""

    def test_ticket_no_hit_first(self):
        """按 ticketNo 命中时直接返回，不触发 sys_id 兜底。"""
        ticket = SimpleNamespace(ticket_id=1, ticket_no="INC1")
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_source_record_sync"
        ) as by_source:
            existing, note = TicketServiceNowPullService._resolve_existing_ticket(
                None, ticket_no="INC1", sys_id="sys_x"
            )
        assert existing is ticket
        assert note == ""
        by_source.assert_not_called()

    def test_rename_branch_updates_ticket_no(self):
        """ticketNo 查不到但 sys_id 命中时应改号更新原工单（改号分支，绝不新建）。"""
        old_ticket = SimpleNamespace(ticket_id=7, ticket_no="INC_OLD")
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=None,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_source_record_sync",
            return_value=old_ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            existing, note = TicketServiceNowPullService._resolve_existing_ticket(
                None, ticket_no="INC_NEW", sys_id="sys_x"
            )
        assert existing is old_ticket
        assert "INC_OLD" in note and "INC_NEW" in note
        update_mock.assert_called_once_with(None, 7, {"ticket_no": "INC_NEW"})


class TestBuildServiceNowQuery:
    """编码查询构建测试。"""

    def test_default_query_uses_updated_on_window(self):
        query = TicketServiceNowPullService.build_service_now_query(_pull_config(), _table_config())
        assert query.startswith("sys_updated_on>=")
        assert query.endswith("^ORDERBYDESCsys_updated_on")

    def test_query_override_replaces_window(self):
        """叠加关闭时 queryOverride 应整体替换默认窗口（全量补数入口）。"""
        table_config = _table_config(queryOverride=["sys_created_on>=2026-01-01 00:00:00"])
        query = TicketServiceNowPullService.build_service_now_query(
            _pull_config(overrideApplyWindow=False), table_config)
        assert query == "sys_created_on>=2026-01-01 00:00:00"

    def test_multiple_queries_supported(self):
        """queryOverride 列表应返回多条查询（括号语义拆分拉取），跨查询去重由调用方负责。"""
        table_config = _table_config(queryOverride=[
            "assignment_group.nameLIKEDFVDR JV Dmall^assigned_toISEMPTY",
            "assignment_group.nameLIKEDFVDR JV Dmall^assigned_to.nameLIKERTA Support",
        ])
        queries = TicketServiceNowPullService.build_service_now_queries(
            _pull_config(overrideApplyWindow=False), table_config)
        assert len(queries) == 2
        assert queries[0].endswith("assigned_toISEMPTY")
        assert queries[1].endswith("assigned_to.nameLIKERTA Support")

    def test_build_service_now_query_returns_first(self):
        """兼容入口 build_service_now_query 返回第一条查询。"""
        table_config = _table_config(queryOverride=["q1", "q2"])
        query = TicketServiceNowPullService.build_service_now_query(
            _pull_config(overrideApplyWindow=False), table_config)
        assert query == "q1"


class TestNormalizeServiceNowPullConfig:
    """配置归一化测试。"""

    def test_defaults(self):
        config = TicketSyncConfigService.normalize_service_now_pull_config({})
        assert config["enabled"] is False
        assert config["conflictPolicy"] == "skip"
        assert config["windowMinutes"] == 30
        assert [item["table"] for item in config["tables"]] == ["incident", "sc_task"]
        assert config["tables"][0]["enabled"] is True
        assert config["tables"][1]["enabled"] is False

    def test_invalid_conflict_policy_falls_back_to_skip(self):
        """非法冲突策略应回退 skip（保守默认防交叉覆盖）。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({"conflictPolicy": "invalid"})
        assert config["conflictPolicy"] == "skip"

    def test_window_clamped(self):
        config = TicketSyncConfigService.normalize_service_now_pull_config(
            {"windowMinutes": 1, "windowOverlapMultiplier": 99, "pageSize": 99999}
        )
        assert config["windowMinutes"] == 5
        assert config["windowOverlapMultiplier"] == 10
        assert config["pageSize"] == 1000

    def test_tables_normalized_and_missing_tables_filled(self):
        """手写配置缺表时应按默认顺序补齐，自定义表追加尾部。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config(
            {
                "tables": [
                    {"table": "incident", "enabled": True, "queryOverride": "stateNOT IN6,7,8"},
                    {"table": "u_custom", "enabled": True},
                ]
            }
        )
        tables = {item["table"]: item for item in config["tables"]}
        assert tables["incident"]["queryOverride"] == ["stateNOT IN6,7,8"]
        assert tables["sc_task"]["enabled"] is False
        assert tables["u_custom"]["enabled"] is True


class TestCommentSegmentKey:
    """SN 评论幂等键测试。"""

    def test_segment_key_stable_and_distinct(self):
        """同一 journal 条目键稳定；不同条目键互不相同。"""
        key_a = TicketServiceNowPullService.build_comment_segment_key(
            ticket_sys_id="sys_1", journal_sys_id="j_1"
        )
        key_a_again = TicketServiceNowPullService.build_comment_segment_key(
            ticket_sys_id="sys_1", journal_sys_id="j_1"
        )
        key_b = TicketServiceNowPullService.build_comment_segment_key(
            ticket_sys_id="sys_1", journal_sys_id="j_2"
        )
        assert key_a == key_a_again
        assert key_a != key_b
        assert len(key_a) == 64


class TestIsSnowOwnedTicket:
    """评论同步来源门控测试。"""

    def test_snow_owned_ticket(self):
        ticket = SimpleNamespace(extra_data={"external_sync": {"sourceSystem": "snow_pull"}})
        assert TicketServiceNowPullService._is_snow_owned_ticket(ticket) is True

    def test_other_source_ticket_rejected(self):
        """非 snow_pull 来源（如外部推送/多维表格）的工单不同步 SN 评论。"""
        ticket = SimpleNamespace(extra_data={"external_sync": {"sourceSystem": "feishu_bitable_pull"}})
        assert TicketServiceNowPullService._is_snow_owned_ticket(ticket) is False

    def test_ticket_without_meta_rejected(self):
        ticket = SimpleNamespace(extra_data={})
        assert TicketServiceNowPullService._is_snow_owned_ticket(ticket) is False


class TestSyncTableComments:
    """评论同步段测试（journal 批查 + 幂等写入 + 门控）。"""

    def _snow_owned_ticket(self, ticket_id=5):
        return SimpleNamespace(
            ticket_id=ticket_id,
            ticket_no="INC00001513626",
            extra_data={"external_sync": {"sourceSystem": "snow_pull"}},
        )

    def test_disabled_returns_empty(self):
        """评论同步未启用时应直接返回空摘要。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({})
        result = TicketServiceNowPullService._sync_table_comments(
            None,
            pull_config=config,
            table="incident",
            instance_url="https://snow.example.com",
            request_headers={},
            processed_records=[("sys_1", "INC1")],
            page_size=200,
        )
        assert result == {}

    def test_no_owned_tickets_returns_zero_summary(self):
        """窗口内记录没有 snow_pull 来源工单时应返回零摘要（不外呼 journal）。"""
        config = _pull_config(commentSync={"enabled": True})
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=None,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._request_service_now_list"
        ) as request_mock:
            result = TicketServiceNowPullService._sync_table_comments(
                None,
                pull_config=config,
                table="incident",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "INC1")],
                page_size=200,
            )
        assert result["queriedTickets"] == 0
        request_mock.assert_not_called()

    def test_journal_entries_written_with_idempotent_keys(self):
        """journal 条目应按 snow_comment|sys_id|journal_sys_id 幂等键写入并统计动作。"""
        config = _pull_config(commentSync={"enabled": True})
        ticket = self._snow_owned_ticket()
        journal_entries = [
            {
                "sys_id": "j_1",
                "element": "comments",
                "element_id": "sys_1",
                "value": "已联系门店确认网络正常",
                "sys_created_by": "lipchen@dairy-farm.com.hk",
                "sys_created_on": "2026-11-25 10:00:00",
            }
        ]
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._request_service_now_list",
            return_value=(journal_entries, False),
        ) as request_mock, patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketCommentCoreService.upsert_synced_comment",
            return_value=(None, "created"),
        ) as upsert_mock:
            result = TicketServiceNowPullService._sync_table_comments(
                None,
                pull_config=config,
                table="incident",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "INC00001513626")],
                page_size=200,
            )
        assert result["journalCount"] == 1
        assert result["created"] == 1
        # 查询只查 comments（includeWorkNotes 默认关），且带 element_idIN + 时间窗
        journal_query = request_mock.call_args.kwargs["query"]
        assert "element_idINsys_1" in journal_query
        assert "elementINcomments" in journal_query
        assert "work_notes" not in journal_query
        assert "sys_created_on>=" in journal_query
        upsert_kwargs = upsert_mock.call_args.kwargs
        assert upsert_kwargs["ticket_id"] == 5
        assert upsert_kwargs["content"] == "已联系门店确认网络正常"
        assert upsert_kwargs["source_type"] == "service_now"
        assert upsert_kwargs["source_field"] == "comments"
        assert upsert_kwargs["is_internal"] is False
        assert upsert_kwargs["source_segment_key"] == TicketServiceNowPullService.build_comment_segment_key(
            ticket_sys_id="sys_1", journal_sys_id="j_1"
        )

    def test_work_notes_only_when_enabled(self):
        """includeWorkNotes 开启时查询应包含 work_notes 且按 is_internal 写入。"""
        config = _pull_config(commentSync={"enabled": True, "includeWorkNotes": True})
        ticket = self._snow_owned_ticket()
        journal_entries = [
            {
                "sys_id": "j_w1",
                "element": "work_notes",
                "element_id": "sys_1",
                "value": "内部：等待厂商回复",
                "sys_created_by": "rtasupport",
                "sys_created_on": "2026-11-25 11:00:00",
            }
        ]
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._request_service_now_list",
            return_value=(journal_entries, False),
        ) as request_mock, patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketCommentCoreService.upsert_synced_comment",
            return_value=(None, "created"),
        ) as upsert_mock:
            TicketServiceNowPullService._sync_table_comments(
                None,
                pull_config=config,
                table="incident",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "INC00001513626")],
                page_size=200,
            )
        assert "elementINcomments,work_notes" in request_mock.call_args.kwargs["query"]
        upsert_kwargs = upsert_mock.call_args.kwargs
        assert upsert_kwargs["source_field"] == "work_notes"
        assert upsert_kwargs["is_internal"] is True

    def test_same_journal_entry_idempotent_key_unchanged_across_runs(self):
        """同一 journal 条目跨轮次幂等键不变（去重由 upsert_synced_comment 内部完成）。"""
        entry_key = TicketServiceNowPullService.build_comment_segment_key(
            ticket_sys_id="sys_1", journal_sys_id="j_1"
        )
        config = _pull_config(commentSync={"enabled": True})
        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketDao.get_ticket_by_no_sync",
            return_value=self._snow_owned_ticket(),
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._request_service_now_list",
            return_value=(
                [
                    {
                        "sys_id": "j_1",
                        "element": "comments",
                        "element_id": "sys_1",
                        "value": "同一内容",
                        "sys_created_by": "u",
                        "sys_created_on": "2026-11-25 10:00:00",
                    }
                ],
                False,
            ),
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketCommentCoreService.upsert_synced_comment",
            return_value=(None, "skipped"),
        ) as upsert_mock:
            result = TicketServiceNowPullService._sync_table_comments(
                None,
                pull_config=config,
                table="incident",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "INC00001513626")],
                page_size=200,
            )
        assert result["skipped"] == 1
        assert upsert_mock.call_args.kwargs["source_segment_key"] == entry_key


class TestWindowAndOverrideCompose:
    """查询覆盖与增量窗口叠加语义测试（overrideApplyWindow）。"""

    def test_override_appends_utc_window(self):
        """叠加开启时每条查询应剥离自带 ORDERBY 并追加 UTC 窗口条件与统一排序。"""
        table_config = _table_config(queryOverride=[
            "assignment_group.nameLIKEDFVDR JV Dmall^assigned_toISEMPTY^stateNOT IN6,7,8^ORDERBYDESCnumber",
            "assignment_group.nameLIKEDFVDR JV Dmall^assigned_to.nameLIKERTA Support^stateNOT IN6,7,8",
        ])
        config = _pull_config(overrideApplyWindow=True, windowMinutes=30, windowOverlapMultiplier=3)
        queries = TicketServiceNowPullService.build_service_now_queries(config, table_config)
        assert len(queries) == 2
        for query in queries:
            assert "ORDERBYDESCnumber" not in query  # 自带排序被剥离
            assert "^sys_updated_on>=" in query      # 窗口条件已追加（AND）
            assert query.endswith("^ORDERBYDESCsys_updated_on")  # 统一排序
        # 窗口起点应为 UTC（与本地时间差 8 小时——CST 环境）
        import re as _re
        from datetime import datetime, timedelta
        m = _re.search(r"sys_updated_on>=(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", queries[0])
        start = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        expected_utc = datetime.utcnow().replace(microsecond=0) - timedelta(minutes=90)
        assert abs((start - expected_utc).total_seconds()) < 120  # 允许 2 分钟执行误差

    def test_override_kept_as_is_when_window_disabled(self):
        """叠加关闭时查询应原样使用（全量补数语义）。"""
        table_config = _table_config(queryOverride=[
            "assignment_group.nameLIKEDFVDR JV Dmall^ORDERBYDESCnumber",
        ])
        config = _pull_config(overrideApplyWindow=False)
        queries = TicketServiceNowPullService.build_service_now_queries(config, table_config)
        assert queries == ["assignment_group.nameLIKEDFVDR JV Dmall^ORDERBYDESCnumber"]

    def test_default_window_uses_utc(self):
        """默认窗口起点应为 UTC（本地 CST 与 UTC 差 8 小时）。"""
        config = _pull_config()
        from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService as Svc
        start = Svc._resolve_window_start(config)
        from datetime import datetime as dt
        from datetime import timedelta as td
        from datetime import timezone as tz
        now_utc = dt.now(tz.utc).replace(tzinfo=None, microsecond=0)
        expected = now_utc - td(minutes=90)  # 30 分钟窗口 × 3 倍重叠
        assert abs((start - expected).total_seconds()) < 120
