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

from modules.ticket.dao.ticket_service_now_reconcile_dao import TicketServiceNowReconcileDao
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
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

    def test_status_only_rule_returns_override(self):
        """仅配置状态槽位（无人员）的规则命中时应返回 statusOverride。"""
        rules = TicketSyncConfigService.normalize_ticket_assignments_config(
            {
                "enabled": True,
                "rules": [{"name": "待一线", "condition": "current_assignee_name == ''", "status": "handle_one"}],
            },
            strict=False,
        )["rules"]
        assert len(rules) == 1
        result = TicketAssignmentRuleService.resolve_ticket_assignment(
            MagicMock(),
            condition_fields={"current_assignee_name": ""},
            rules=rules,
        )
        assert result is not None
        assert result["statusOverride"] == "handle_one"
        assert result["roles"] == {}

    def test_rule_without_status_and_person_dropped(self):
        """无人员无状态的空规则应在归一化阶段被剔除。"""
        rules = TicketSyncConfigService.normalize_ticket_assignments_config(
            {"enabled": True, "rules": [{"name": "空规则", "condition": "", "status": ""}]},
            strict=False,
        )["rules"]
        assert rules == []

    def test_person_rule_keeps_empty_status(self):
        """纯人员规则未配置状态时 statusOverride 应为空串（走原映射逻辑）。"""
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
        assert result["statusOverride"] == ""


class TestApplyMissingStatus:
    """反查不到工单的兜底置态测试（dry-run，不写库）。"""

    def _summary(self) -> dict:
        return {
            "missingSetCount": 0,
            "skipReasons": {},
            "failures": [],
            "samples": [],
        }

    def test_empty_missing_status_skipped(self):
        """missingStatus 留空时应跳过不置态。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_missing_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "processing", "source": "snow_pull"},
            reconcile_config={"missingStatus": ""},
            dry_run=True,
            summary=summary,
        )
        assert summary["missingSetCount"] == 0
        assert summary["skipReasons"].get("missing_status_empty") == 1

    def test_same_status_skipped(self):
        """当前状态与兜底状态相同时应跳过。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_missing_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "wait_user", "source": "snow_pull"},
            reconcile_config={"missingStatus": "wait_user"},
            dry_run=True,
            summary=summary,
        )
        assert summary["missingSetCount"] == 0
        assert summary["skipReasons"].get("missing_status_same") == 1

    def test_dry_run_records_sample(self):
        """dry-run 应累计 missingSetCount 并记录样例，不调用写库。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_missing_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "processing", "source": "snow_pull"},
            reconcile_config={"missingStatus": "wait_user"},
            dry_run=True,
            summary=summary,
        )
        assert summary["missingSetCount"] == 1
        assert summary["samples"][0]["to"] == "wait_user"
        assert summary["samples"][0]["action"] == "missing"


class TestApplyLegacyFinalStatus:
    """legacy 来源单终态回刷测试（dry-run，不写库）。"""

    def _summary(self) -> dict:
        return {
            "legacyClosedCount": 0,
            "skipReasons": {},
            "failures": [],
            "samples": [],
        }

    def test_final_status_hit(self):
        """SN Closed 经 statusMappings 映射为 closed（在终态名单）时应在 dry-run 记录回刷动作。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_legacy_final_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "wait_user", "source": "legacy"},
            record={"state": "Closed"},
            reconcile_config={"legacyFinalStatuses": ["closed"]},
            status_mappings=[{"keywords": ["closed"], "status": "closed"}],
            dry_run=True,
            summary=summary,
        )
        assert summary["legacyClosedCount"] == 1
        assert summary["samples"][0]["from"] == "wait_user"
        assert summary["samples"][0]["to"] == "closed"

    def test_guard_keeps_internal_when_state_unchanged(self):
        """上次对账已回刷过相同 state 且内部状态被人工改过时，守卫应拦截复写。"""
        summary = self._summary()
        guard_ticket = MagicMock()
        guard_ticket.extra_data = {"snowReconcile": {"lastSnState": "Closed"}}
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketDao.get_ticket_by_id_sync",
            return_value=guard_ticket,
        ):
            TicketServiceNowReconcileService._apply_legacy_final_status(
                MagicMock(),
                candidate={"ticketId": 1, "ticketNo": "INC1", "status": "wait_verify", "source": "legacy"},
                record={"state": "Closed"},
                reconcile_config={"legacyFinalStatuses": ["closed"]},
                status_mappings=[{"keywords": ["closed"], "status": "closed"}],
                dry_run=True,
                summary=summary,
            )
        # 守卫拦截：不记录回刷动作，skipReasons 计数 +1
        assert summary["legacyClosedCount"] == 0
        assert summary["skipReasons"].get("legacy_guard_keep_internal") == 1

    def test_non_final_status_skipped(self):
        """SN Resolved 映射结果不在终态名单时应跳过（保留细粒度状态不被打粗）。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_legacy_final_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "wait_verify", "source": "legacy"},
            record={"state": "Resolved"},
            reconcile_config={"legacyFinalStatuses": ["closed"]},
            status_mappings=[{"keywords": ["resolved"], "status": "wait_verify"}],
            dry_run=True,
            summary=summary,
        )
        assert summary["legacyClosedCount"] == 0
        assert summary["skipReasons"].get("legacy_not_final") == 1

    def test_same_status_skipped(self):
        """映射结果与当前状态相同时应跳过。"""
        summary = self._summary()
        TicketServiceNowReconcileService._apply_legacy_final_status(
            None,
            candidate={"ticketId": 1, "ticketNo": "INC1", "status": "closed", "source": "legacy"},
            record={"state": "Closed"},
            reconcile_config={"legacyFinalStatuses": ["closed"]},
            status_mappings=[{"keywords": ["closed"], "status": "closed"}],
            dry_run=True,
            summary=summary,
        )
        assert summary["legacyClosedCount"] == 0
        assert summary["skipReasons"].get("legacy_status_same") == 1


class TestProbeServiceNowRecords:
    """numberIN 分批反查测试。"""

    def test_batches_and_maps_by_number(self):
        """候选单应按 batchSize 分批请求，结果按工单号建映射。"""
        calls = []

        def fake_probe(*, instance_url, table, query, page_size, offset, headers):
            calls.append({"query": query, "page_size": page_size, "offset": offset})
            numbers = list(query.replace("numberIN", "").split(","))
            return [{"number": number, "state": "Closed"} for number in numbers], False

        with patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService.request_service_now_records",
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

    def test_legacy_commit_precedes_customer_writeback(self):
        """legacy事实与内部终态合并后提交，再调用定向客户状态回写。"""
        db = MagicMock()
        order = []
        db.commit.side_effect = lambda: order.append("commit")
        candidate = {"ticketId": 7, "ticketNo": "INC7", "status": "processing", "source": "legacy"}
        ticket_snapshot = MagicMock()
        with patch.object(
            TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=[candidate]
        ), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records",
            return_value={"INC7": {"number": "INC7", "state": "Closed"}},
        ), patch.object(
            TicketServiceNowReconcileService,
            "_attach_external_group_scope",
            side_effect=lambda record, **kwargs: record,
        ), patch.object(
            TicketServiceNowReconcileService, "_apply_legacy_final_status",
            side_effect=lambda *args, **kwargs: order.append("status"),
        ), patch.object(
            TicketServiceNowReconcileService, "_persist_probe", return_value=ticket_snapshot,
        ) as persist, patch.object(
            TicketServiceNowReconcileService, "_writeback_customer_status",
            side_effect=lambda **kwargs: order.append("writeback"),
        ):
            result = TicketServiceNowReconcileService._reconcile_single_table(
                db, table="incident", table_config={"table": "incident"}, pull_config={},
                reconcile_config={"dryRun": False, "candidateStatuses": ["processing"]},
                status_mappings=[], instance_url="https://snow.example", request_headers={},
                required_fields=None, fallback_user=MagicMock(), deferred_current_user_payload={},
                summary={}, config={"snowPull": {}},
            )
        assert order == ["status", "commit", "writeback"]
        db.commit.assert_called_once()
        persist.assert_called_once()
        assert result["failedCount"] == 0

    def test_legacy_failure_rolls_back_only_current_item(self):
        """单笔legacy事务异常触发 rollback 并记录失败，不继续错误提交。"""
        db = MagicMock()
        candidate = {"ticketId": 7, "ticketNo": "INC7", "status": "processing", "source": "legacy"}
        with patch.object(
            TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=[candidate]
        ), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records",
            return_value={"INC7": {"number": "INC7", "state": "Closed"}},
        ), patch.object(
            TicketServiceNowReconcileService,
            "_attach_external_group_scope",
            side_effect=lambda record, **kwargs: record,
        ), patch.object(
            TicketServiceNowReconcileService, "_apply_legacy_final_status",
            side_effect=RuntimeError("write failed"),
        ), patch.object(
            TicketServiceNowReconcileService, "_stamp_checked"
        ):
            result = TicketServiceNowReconcileService._reconcile_single_table(
                db, table="incident", table_config={"table": "incident"}, pull_config={},
                reconcile_config={"dryRun": False, "candidateStatuses": ["processing"]},
                status_mappings=[], instance_url="https://snow.example", request_headers={},
                required_fields=None, fallback_user=MagicMock(), deferred_current_user_payload={},
                summary={}, config={},
            )
        # 一次结束候选读事务，一次回滚本工单失败事务。
        assert db.rollback.call_count == 2
        db.commit.assert_not_called()
        assert result["failedCount"] == 1

    def test_snow_pull_dry_run_does_not_call_sync_pipeline(self):
        """完整 snow_pull 演练只能统计动作，不调用入库或延后后处理管线。"""
        db = MagicMock()
        candidate = {"ticketId": 1, "ticketNo": "INC1", "status": "processing", "source": "snow_pull"}
        with patch.object(
            TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=[candidate]
        ), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records", return_value={"INC1": {"number": "INC1"}}
        ), patch.object(
            TicketServiceNowReconcileService,
            "_attach_external_group_scope",
            side_effect=lambda record, **kwargs: record,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketServiceNowPullService.sync_single_record"
        ) as sync:
            result = TicketServiceNowReconcileService._reconcile_single_table(
                db, table="incident", table_config={"table": "incident"}, pull_config={},
                reconcile_config={"dryRun": True, "candidateStatuses": ["processing"]},
                status_mappings=[], instance_url="https://snow.example", request_headers={},
                required_fields=None, fallback_user=MagicMock(), deferred_current_user_payload={},
                summary={}, config={},
            )
        sync.assert_not_called()
        db.commit.assert_not_called()
        assert result["syncedCount"] == 1
        assert result["samples"][0]["action"] == "snow_pull_sync"

    def test_missing_status_commits_before_customer_writeback(self):
        """missing 兜底状态与外部事实提交后仅调用已存在字段回写。"""
        db = MagicMock()
        order = []
        db.commit.side_effect = lambda: order.append("commit")
        candidate = {"ticketId": 8, "ticketNo": "INC8", "status": "processing", "source": "legacy"}
        with patch.object(
            TicketServiceNowReconcileService, "_collect_reconcile_candidates", return_value=[candidate]
        ), patch.object(
            TicketServiceNowReconcileService, "_probe_service_now_records", return_value={}
        ), patch.object(
            TicketServiceNowReconcileService, "_apply_direct_status_update",
            side_effect=lambda *args, **kwargs: order.append("missing_status"),
        ), patch.object(
            TicketServiceNowReconcileService, "_persist_probe", return_value=MagicMock()
        ), patch.object(
            TicketServiceNowReconcileService, "_writeback_customer_status",
            side_effect=lambda **kwargs: order.append("writeback"),
        ), patch.object(
            TicketServiceNowReconcileService, "_stamp_checked"
        ):
            result = TicketServiceNowReconcileService._reconcile_single_table(
                db, table="incident", table_config={"table": "incident"}, pull_config={},
                reconcile_config={"dryRun": False, "missingStatus": "wait_user", "candidateStatuses": ["processing"]},
                status_mappings=[], instance_url="https://snow.example", request_headers={},
                required_fields=None, fallback_user=MagicMock(), deferred_current_user_payload={},
                summary={}, config={},
            )
        assert order == ["missing_status", "commit", "writeback"]
        assert result["missingSetCount"] == 1
        db.commit.assert_called_once()

    def test_writeback_uses_existing_customer_status_field_and_dry_run_setting(self):
        """定向回写复用配置中的客户状态列及原回写演练开关。"""
        ticket = MagicMock()
        ticket.extra_data = {"external_field_mapping": {"customerExternalStatus": "transfered"}}
        with patch.object(
            TicketSnowBitableWritebackService, "writeback_existing_field_async", new_callable=AsyncMock
        ) as writeback:
            result = TicketServiceNowReconcileService._writeback_customer_status(
                ticket=ticket,
                config={"snowPull": {"bitableWriteback": {
                    "enabled": True, "dryRun": True,
                    "fieldMappings": [{
                        "ticketField": "external_field_mapping.customerExternalStatus",
                        "bitableField": "Customer Status",
                    }],
                }}},
            )
        assert result == writeback.return_value
        kwargs = writeback.call_args.kwargs
        assert kwargs["bitable_field"] == "Customer Status"
        assert kwargs["value"] == "transfered"
        assert kwargs["dry_run"] is True

    def test_external_facts_keep_missing_scope_unknown(self):
        """missing 的未知范围不派生 transfered，保留客户侧最后已知状态。"""
        previous = {"snowTable": "incident", "ticketStatus": "In Progress", "customerExternalStatus": "In Progress"}
        ticket = MagicMock()
        ticket.ticket_id = 1
        ticket.extra_data = {"external_field_mapping": previous}
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketServiceNowReconcileDao.get_latest_for_update",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketDao.update_ticket_sync"
        ):
            snapshot = TicketServiceNowReconcileService._persist_probe(
                MagicMock(), candidate={"ticketId": 1}, record=None, table="incident"
            )
        mapping = snapshot.extra_data["external_field_mapping"]
        assert mapping["customerExternalStatus"] == "In Progress"
        assert mapping.get("externalGroupInScope") is None

    def test_legacy_external_facts_are_stored_without_personnel_overwrite(self):
        """legacy 状态原文与派生状态写入扩展快照，内部 status/personnel 不参与 payload。"""
        ticket = MagicMock()
        ticket.ticket_id = 1
        ticket.extra_data = {"external_field_mapping": {"snowTable": "incident"}}
        with patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketServiceNowReconcileDao.get_latest_for_update",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketDao.update_ticket_sync"
        ) as update:
            TicketServiceNowReconcileService._persist_probe(
                MagicMock(), candidate={"ticketId": 1},
                record={
                    "sys_id": "abc", "state": "In Progress", "assignment_group": "Support",
                    "assigned_to": "", "externalGroupInScope": False,
                },
                table="incident",
            )
        payload = update.call_args.args[2]
        facts = payload["extra_data"]["external_field_mapping"]
        assert facts["ticketStatus"] == "In Progress"
        assert facts["customerExternalStatus"] == "transfered"
        assert "status" not in payload
        assert not any(key.endswith("assignee_id") or key.endswith("assignee_name") for key in payload)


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
