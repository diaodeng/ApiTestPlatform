"""
ServiceNow 工单对账（snowPull.reconcile）服务测试。

覆盖：配置归一化（默认值/夹取/去重）、候选反查分批、missing 兜底 dry-run、
legacy 终态回刷 dry-run（终态命中/非终态跳过/同态跳过）、状态槽位解析（仅状态规则/无状态规则）、
对账总入口未启用跳过。dry-run 路径不写库，无需真实 DB。
"""

from unittest.mock import MagicMock, patch

from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService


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
        result = TicketSyncFieldMappingService.resolve_ticket_assignment(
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
            "modules.ticket.service.sync.ticket_sync_field_mapping_service.TicketSyncFieldMappingService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: {"userId": 1, "name": "甲", "email": "a@x.com", "source": "system_user"},
        ):
            result = TicketSyncFieldMappingService.resolve_ticket_assignment(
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


class TestRunReconcileSkip:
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
