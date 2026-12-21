"""
ServiceNow 工单对账（snowPull.reconcile）服务测试。

覆盖：配置归一化（默认值/夹取/去重）、候选反查分批、missing 兜底 dry-run、
legacy 终态回刷 dry-run（终态命中/非终态跳过/同态跳过）、状态槽位解析（仅状态规则/无状态规则）、
对账总入口未启用跳过。dry-run 路径不写库，无需真实 DB。
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import JSON, BigInteger, Column, DateTime, MetaData, String, Table, create_engine, update
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileCandidate, TicketServiceNowReconcileDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketStatusHistory
from modules.ticket.service.sync.ticket_customer_status_writeback_service import TicketCustomerStatusWritebackService
from modules.ticket.service.sync.ticket_bitable_record_locator_service import BitableRecordLookupResult, BitableRecordMatch
from modules.ticket.service.sync.ticket_snow_reconcile_observation_service import TicketSnowReconcileObservationService
from modules.ticket.service.sync.ticket_snow_reconcile_writeback_service import SnowReconcileFieldResult
from modules.ticket.service.sync.ticket_external_group_scope_service import TicketExternalGroupScopeService
import asyncio
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


class TestReconcileConfigNormalize:
    """对账配置归一化测试。"""

    def test_defaults(self):
        """默认配置应为 dry-run 开启 + 候选状态白名单非空 + legacy 开启。"""
        config = TicketSyncConfigService.normalize_service_now_reconcile_config(None)
        assert config["enabled"] is False
        assert config["dryRun"] is True
        assert config["legacyEnabled"] is True
        assert config["legacyFinalStatuses"] == ["closed"]
        assert config["missingStatus"] == "wait_user"
        assert "processing" in config["candidateStatuses"]

    def test_clamp_and_dedupe(self):
        """批量大小/保护期应夹取到合法区间，状态码列表应去重保留顺序。"""
        config = TicketSyncConfigService.normalize_service_now_reconcile_config(
            {
                "batchSize": 999,
                "minAgeMinutes": -5,
                "candidateStatuses": ["processing", "processing", "closed", ""],
                "legacyFinalStatuses": ["closed", "closed", "rejected"],
            }
        )
        assert config["batchSize"] == 200
        assert config["minAgeMinutes"] == 0
        assert config["candidateStatuses"] == ["processing", "closed"]
        assert config["legacyFinalStatuses"] == ["closed", "rejected"]


class TestResolveAssignmentStatusSlot:
    """人员规则状态槽位测试。"""

    def test_status_only_rule_is_not_a_person_rule(self):
        """旧状态规则在全局配置预迁移后退出分派。"""
        rules = TicketSyncConfigService.normalize_ticket_assignments_config(
            {
                "enabled": True,
                "rules": [{"name": "待一线", "condition": "current_assignee_name == ''", "status": "handle_one"}],
            },
            strict=False,
        )["rules"]
        assert not rules
        result = TicketAssignmentRuleService.resolve_ticket_assignment(
            MagicMock(),
            condition_fields={"current_assignee_name": ""},
            rules=rules,
        )
        assert result is None

    def test_rule_without_status_and_person_dropped(self):
        """无人员无状态的空规则应在归一化阶段被剔除。"""
        rules = TicketSyncConfigService.normalize_ticket_assignments_config(
            {"enabled": True, "rules": [{"name": "空规则", "condition": "", "status": ""}]},
            strict=False,
        )["rules"]
        assert rules == []

    def test_person_rule_keeps_empty_status(self):
        """人员规则不再产出状态覆盖指令。"""
        rules = TicketSyncConfigService.normalize_ticket_assignments_config(
            {"enabled": True, "rules": [{"name": "r1", "condition": "", "currentAssignee": {"userId": 1}}]},
            strict=False,
        )["rules"]
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: {"userId": 1, "name": "甲", "email": "a@x.com", "source": "system_user"},
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules
            )
        assert result is not None
        assert "statusOverride" not in result


class TestProbeServiceNowRecords:
    """numberIN 分批反查测试。"""

    def test_batches_and_maps_by_number(self):
        """候选单应按 batchSize 分批请求，结果按工单号建映射。"""
        calls = []

        def fake_probe(*, instance_url, table, query, page_size, offset, headers, fields, display_value):
            calls.append({"query": query, "page_size": page_size, "offset": offset})
            numbers = list(query.replace("numberIN", "").split(","))
            return [{"number": number, "state": "Closed"} for number in numbers], False

        with patch(
            "modules.ticket.util.ticket_service_now_table_api_util.ServiceNowTableApiUtil.request_list",
            side_effect=fake_probe,
        ):
            result = TicketServiceNowReconcileService._probe_service_now_records(
                table="incident",
                candidate_nos=[f"INC{i:08d}" for i in range(120)],
                batch_size=50,
                instance_url="https://snow.example.com",
                request_headers={},
            )
        assert len(result) == 120
        assert result["INC00000000"]["state"] == "Closed"
        # 120 条 / 每批 50 → 3 批，且每批不带其他过滤条件（对账语义）
        assert len(calls) == 3
        assert all(call["query"].startswith("numberIN") for call in calls)
        assert all("^" not in call["query"] for call in calls)


class TestReconcileCandidateDao:
    """通过内存数据库验证 JSON 来源识别、上限、公平轮转与终态降频。"""

    def test_tracked_candidates_cross_internal_status_and_rotate(self):
        """已跟踪自定义状态单可参与；更新本次尝试后下轮不会固定选中同一单。"""
        engine = create_engine("sqlite://")
        metadata = MetaData()
        table = Table(
            "ticket", metadata,
            Column("ticket_id", BigInteger, primary_key=True), Column("ticket_no", String),
            Column("status", String), Column("del_flag", String), Column("extra_data", JSON),
            Column("update_time", DateTime),
        )
        metadata.create_all(engine)
        now = datetime.now()
        old = (now - timedelta(days=2)).isoformat(timespec="seconds")
        recent = now.isoformat(timespec="seconds")
        rows = [
            (1, "custom_state", {"service_now_pull": {"table": "incident"}}),
            (2, "closed", {"service_now_pull": {"table": "incident"}, "snowReconcile": {"lastCheckedAt": old}}),
            (3, "closed", {"service_now_pull": {"table": "incident"}, "snowReconcile": {"lastCheckedAt": recent}}),
            (4, "processing", {}),
            (5, "custom_state", {}),
            (6, "closed", {"external_sync": {"sourceSystem": "snow_pull"}}),
        ]
        with Session(engine) as db:
            db.execute(table.insert(), [
                {"ticket_id": key, "ticket_no": f"INC{key}", "status": status,
                 "del_flag": "0", "extra_data": extra, "update_time": now - timedelta(days=3)}
                for key, status, extra in rows
            ])
            db.commit()
            kwargs = {
                "prefix": "INC", "statuses": ["processing", "closed"], "cutoff": None,
                "legacy_enabled": True, "limit": 1, "terminal_statuses": ["closed"],
                "terminal_cutoff": (now - timedelta(hours=24)).isoformat(timespec="seconds"),
            }
            first = TicketServiceNowReconcileDao.list_candidates(db, **kwargs)
            assert [row.ticket_id for row in first] == [1]
            assert first[0].tracked
            db.execute(update(table).where(table.c.ticket_id == 1).values(
                extra_data={"service_now_pull": {"table": "incident"}, "snowReconcile": {"lastCheckedAt": recent}}
            ))
            db.commit()
            second = TicketServiceNowReconcileDao.list_candidates(db, **kwargs)
            assert [row.ticket_id for row in second] == [4]
            all_rows = TicketServiceNowReconcileDao.list_candidates(db, **{**kwargs, "limit": 20})
            assert {row.ticket_id for row in all_rows} == {1, 2, 4, 6}
            tracked_only = TicketServiceNowReconcileDao.list_candidates(
                db, **{**kwargs, "legacy_enabled": False, "limit": 20}
            )
            assert {row.ticket_id for row in tracked_only} == {1, 2, 6}
        engine.dispose()


class TestReconcileSideEffects:
    """演练、外部事实与事务边界回归测试。"""

    def test_candidate_limits_and_terminal_recheck_defaults(self):
        """候选扫描限制为有界批次，终态重查默认间隔 24 小时。"""
        db = MagicMock()
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketServiceNowReconcileDao.list_candidates",
            return_value=[],
        ) as query:
            TicketServiceNowReconcileService._collect_reconcile_candidates(
                db, prefix="INC", candidate_statuses=["processing"], min_age_minutes=0,
                legacy_enabled=True, reconcile_config={},
            )
        kwargs = query.call_args.kwargs
        assert kwargs["limit"] == 500
        assert kwargs["terminal_statuses"] == ["closed", "rejected"]
        assert "processing" in kwargs["statuses"]
        assert "closed" in kwargs["statuses"]

    def test_candidate_settings_are_clamped(self):
        """候选数和终态重查间隔遵循服务边界。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketServiceNowReconcileDao.list_candidates",
            return_value=[],
        ) as query:
            TicketServiceNowReconcileService._collect_reconcile_candidates(
                MagicMock(), prefix="INC", candidate_statuses=[], min_age_minutes=0,
                legacy_enabled=True,
                reconcile_config={"maxCandidates": 99999, "terminalRecheckHours": 9999, "terminalStatuses": ["closed"]},
            )
        kwargs = query.call_args.kwargs
        assert kwargs["limit"] == 5000
        assert kwargs["terminal_statuses"] == ["closed"]
        assert kwargs["terminal_cutoff"]

    @staticmethod
    def candidate(ticket_id, number, tracked=False, checked="", required=None, terminal=False):
        return SnowReconcileCandidate(ticket_id, number, "processing", tracked, required, 1, checked, terminal)

    @staticmethod
    def run_table(db, **overrides):
        settings = {"dryRun": False, "batchSize": 50, "candidateStatuses": ["processing"]}
        settings.update(overrides)
        return TicketServiceNowReconcileService._reconcile_single_table(
            db, table="incident", table_config={"table": "incident"}, pull_config={},
            reconcile_config=settings, instance_url="https://snow.example",
            request_headers={}, config={"snowPull": {"reconcile": settings}},
        )

    def test_batch_failure_rolls_back_and_continues(self):
        """一个批次失败不会污染后续事务，也不会冒充成功。"""
        db = MagicMock()
        candidates = [self.candidate(1, "INC1"), self.candidate(2, "INC2")]
        with patch.object(TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=candidates), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records", side_effect=[{"INC1": {"number": "INC1"}}, {"INC2": {"number": "INC2"}}],
        ), patch.object(TicketSnowReconcileObservationService, "apply_batch", side_effect=[RuntimeError("write failed"), []]) as persist, patch.object(
            TicketSnowReconcileObservationService, "writeback_observations", return_value={}
        ) as writeback:
            result = self.run_table(db, batchSize=1)
        assert persist.call_count == 2
        assert writeback.call_count == 1 and db.rollback.call_count >= 2
        assert result["failedCount"] == 1 and result["probedCount"] == 2

    def test_snow_dry_run_does_not_write(self):
        """演练只统计实际读到的观察，不提交数据库和飞书。"""
        db = MagicMock()
        with patch.object(TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=[self.candidate(1, "INC1", tracked=True)]), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records", return_value={"INC1": {"number": "INC1"}},
        ), patch.object(TicketSnowReconcileObservationService, "apply_batch") as persist, patch.object(
            TicketSnowReconcileObservationService, "writeback_observations"
        ) as writeback:
            result = self.run_table(db, dryRun=True)
        persist.assert_not_called()
        writeback.assert_not_called()
        db.commit.assert_not_called()
        assert result["syncedCount"] == 1 and result["samples"][0]["action"] == "snow_pull_sync"

    def test_batch_status_update_and_legacy_reentry_preserve_owner(self):
        """直连终态和历史来源回流在同一批次提交，保留来源、人员及非状态字段。"""
        engine = create_engine("sqlite://")
        Ticket.__table__.create(engine)
        TicketStatusHistory.__table__.create(engine)
        config = {"snowPull": {
            "handlingMode": "external", "requiredExternalStatuses": ["In Progress"],
            "resolvedExternalStatuses": ["Resolved", "transfered"],
        }}
        with Session(engine) as db:
            for i, source, customer, state in [
                (1, "snow_pull", "In Progress", "In Progress"),
                (2, "feishu_bitable_pull", "transfered", "On Hold"),
            ]:
                db.add(Ticket(ticket_id=i, ticket_no=f"INC{i}", title="Example", status="processing",
                              current_assignee_id=42, extra_data={
                                  "external_sync": {"sourceSystem": source, "revision": 1},
                                  "external_field_mapping": {"ticketStatus": state, "customerExternalStatus": customer,
                                                             "externalGroupInScope": i == 1},
                              }))
            db.commit()
            records = {"INC1": {"number": "INC1", "sys_id": "a", "state": "Resolved"},
                       "INC2": {"number": "INC2", "sys_id": "b", "state": "In Progress", "externalGroupInScope": True}}
            with patch.object(db, "commit", wraps=db.commit) as commit:
                observations = TicketSnowReconcileObservationService.apply_batch(
                    db, candidates=[self.candidate(1, "INC1", tracked=True), self.candidate(2, "INC2")],
                    records=records, table="incident", config=config,
                )
            assert commit.call_count == 1 and len(observations) == 2
            one, two = db.query(Ticket).order_by(Ticket.ticket_id).all()
            assert one.extra_data["external_field_mapping"]["customerExternalStatus"] == "Resolved"
            assert one.resolved_at
            assert two.extra_data["external_field_mapping"]["customerExternalStatus"] == "In Progress"
            assert two.extra_data["external_sync"]["sourceSystem"] == "feishu_bitable_pull"
            assert two.current_assignee_id == 42 and two.title == "Example"
            # 即使表格上次回写失败，数据库已无变化也继续提交客户状态差异核验。
            with patch.object(TicketCustomerStatusWritebackService, "write_batch_async", new_callable=AsyncMock, return_value={}) as writer:
                TicketSnowReconcileObservationService.writeback_observations(db, observations, config)
            writer.assert_awaited_once()
            assert len(writer.await_args.kwargs["tickets"]) == 2
        engine.dispose()

    def test_missing_legacy_keeps_customer_status_and_owner(self):
        """查无记录的旧来源不能凭未知范围伪造 transfered。"""
        engine = create_engine("sqlite://")
        Ticket.__table__.create(engine)
        TicketStatusHistory.__table__.create(engine)
        with Session(engine) as db:
            ticket = Ticket(ticket_id=1, ticket_no="INC1", title="t", status="processing",
                            current_assignee_id=99, extra_data={
                                "external_sync": {"sourceSystem": "feishu_bitable_pull", "revision": 1},
                                "external_field_mapping": {"snowTable": "incident", "ticketStatus": "In Progress",
                                                           "customerExternalStatus": "In Progress"},
                            })
            db.add(ticket)
            db.commit()
            observations = TicketSnowReconcileObservationService.apply_batch(
                db, candidates=[self.candidate(1, "INC1")], records={}, table="incident",
                config={"snowPull": {"reconcile": {"missingStatus": "wait_user"}}},
            )
            facts = observations[0].ticket.extra_data["external_field_mapping"]
            assert facts["customerExternalStatus"] == "In Progress"
            assert facts.get("externalGroupInScope") is None
            assert ticket.current_assignee_id == 99
        engine.dispose()

    def test_failed_additional_writeback_is_reselected_and_cleared_on_success(self):
        """已提交的解决时间变化失败后仍优先入选，成功后恢复终态降频。"""
        engine = create_engine("sqlite://")
        Ticket.__table__.create(engine)
        TicketStatusHistory.__table__.create(engine)
        config = {"snowPull": {
            "handlingMode": "external", "requiredExternalStatuses": ["In Progress"],
            "resolvedExternalStatuses": ["Resolved"],
            "bitableWriteback": {"enabled": True, "dryRun": False, "fieldMappings": [
                {"ticketField": "resolved_at", "bitableField": "Resolved"},
            ]},
        }}
        with Session(engine) as db:
            db.add(Ticket(ticket_id=1, ticket_no="INC1", title="T", status="processing", extra_data={
                "external_sync": {"sourceSystem": "snow_pull", "revision": 1},
                "external_field_mapping": {"ticketStatus": "In Progress", "customerExternalStatus": "In Progress"},
            }))
            db.commit()
            records = {"INC1": {"number": "INC1", "state": "Resolved", "externalGroupInScope": True}}
            observations = TicketSnowReconcileObservationService.apply_batch(
                db, candidates=[self.candidate(1, "INC1", tracked=True)],
                records=records, table="incident", config=config,
            )
            assert observations[0].pending_fields == frozenset({"resolved_at"})
            TicketSnowReconcileObservationService.finish_writeback(
                db, observations, {}, {1: SnowReconcileFieldResult("failed", failed=True)},
            )
            now = datetime.now()
            candidates = TicketServiceNowReconcileDao.list_candidates(
                db, prefix="INC", statuses=["processing"], cutoff=now - timedelta(minutes=30),
                legacy_enabled=True, limit=50, terminal_statuses=["closed"],
                terminal_cutoff=(now - timedelta(hours=24)).isoformat(),
            )
            assert [item.ticket_id for item in candidates] == [1]
            db.rollback()
            retry = TicketSnowReconcileObservationService.apply_batch(
                db, candidates=candidates, records=records, table="incident", config=config,
            )
            assert retry[0].pending_fields == frozenset({"resolved_at"})
            TicketSnowReconcileObservationService.finish_writeback(
                db, retry, {}, {1: SnowReconcileFieldResult("updated", updated=True)},
            )
            assert db.get(Ticket, 1).extra_data["snowReconcile"]["additionalWritebackPendingFields"] == []
        engine.dispose()

    def test_group_scope_accepts_exact_full_page(self):
        """页满近似 has_more 不代表范围未知；精确全命中即完成。"""
        with patch("modules.ticket.util.ticket_service_now_table_api_util.ServiceNowTableApiUtil.request_list",
                   return_value=([{"sys_id": "a"}, {"sys_id": "b"}], True)):
            result = TicketExternalGroupScopeService.confirm_records(
                records=[{"sys_id": "a"}, {"sys_id": "b"}], query_override=["assignment_group.nameLIKETest"],
                instance_url="https://snow.example", table="incident", headers={},
            )
        assert all(row["externalGroupInScope"] is True for row in result)

    def test_customer_writeback_batches_status_only(self):
        """两条客户状态一次批量更新，兼容扩展字段旧映射。"""
        config = {"snowPull": {"bitableWriteback": {
            "enabled": True, "dryRun": False, "appToken": "app", "tableId": "table",
            "appId": "id", "appSecret": "secret",
            "lookup": {"bitableField": "Number", "ticketField": "ticket_no"},
            "fieldMappings": [{"ticketField": "external_field_mapping.customerExternalStatus", "bitableField": "Customer Status"}],
        }}}
        tickets = [Ticket(ticket_id=i, ticket_no=f"INC{i}", extra_data={
            "external_field_mapping": {"customerExternalStatus": "In Progress"}
        }) for i in (1, 2)]
        service = MagicMock()
        service.__aenter__ = AsyncMock(return_value=service)
        service.__aexit__ = AsyncMock()
        service.list_fields = AsyncMock(return_value=[{"field_name": "Customer Status", "type": 3,
                                                       "property": {"options": [{"name": "In Progress"}]}}])
        service.update_records = AsyncMock(return_value={"r1": MagicMock(updated=True), "r2": MagicMock(updated=True)})
        located = BitableRecordLookupResult(matches={
            "1": BitableRecordMatch("r1", {"Customer Status": "New"}, False),
            "2": BitableRecordMatch("r2", {"Customer Status": "New"}, False),
        })
        with patch("modules.ticket.service.sync.ticket_customer_status_writeback_service.BitableRecordService", return_value=service), patch(
            "modules.ticket.service.sync.ticket_bitable_record_locator_service.TicketBitableRecordLocatorService.locate_records",
            new_callable=AsyncMock, return_value=located,
        ):
            results = asyncio.run(TicketCustomerStatusWritebackService.write_batch_async(config=config, tickets=tickets, scene="snow_pull"))
        assert all(item.updated for item in results.values())
        service.update_records.assert_awaited_once()
        assert all(x.fields == {"Customer Status": "In Progress"} for x in service.update_records.await_args.args[0])

    """对账总入口跳过场景测试。"""

    def test_skips_when_reconcile_disabled(self):
        """reconcile.enabled=false 时应整体跳过且不解析凭证。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={},
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.CredentialResolveService.resolve_http_headers_sync"
        ) as mock_credential:
            result = TicketServiceNowReconcileService.run_service_now_reconcile_services(
                MagicMock(),
                trigger_source="manual",
                current_user=None,
            )
        assert result["skipped"] is True
        mock_credential.assert_not_called()

    def test_skips_when_credential_missing(self):
        """凭证绑定缺失时应返回配置错误且不发起任何 SN 请求。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={},
        ):
            result = TicketServiceNowReconcileService.run_service_now_reconcile_services(
                MagicMock(),
                trigger_source="manual",
                current_user=None,
                # 任务级覆盖打开 enabled，但整体配置无 instanceUrl/credentialBindingId
                service_now_reconcile_override={"reconcile": {"enabled": True}},
            )
        assert result["skipped"] is True
        assert "credentialBindingId" in result.get("configErrors", [])
