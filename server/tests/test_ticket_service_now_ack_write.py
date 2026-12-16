"""ServiceNow ackWrite 核心安全语义单测；全部 SN 请求均由 mock 截获。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    AckWriteCandidate,
)
from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    TicketServiceNowAckRecoveryService as Recovery,
)
from modules.ticket.service.sync.ticket_service_now_ack_write_service import TicketServiceNowAckWriteService as Service
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService as Pull


class TestAckWrite:
    """覆盖配置演练、目标唯一预检与 PATCH 前后核验。"""

    def test_dry_run_has_no_database_or_http_side_effect(self):
        db = MagicMock()
        summary = {}
        with (
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.get") as get,
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch") as patch_call,
        ):
            result = Service.run_ack_write_for_records(
                db,
                pull_config={"ackWrite": {"enabled": True, "dryRun": True, "assignTo": "target"}},
                table="incident",
                instance_url="https://sn.example",
                read_auth_headers={},
                candidates=[{"ticketId": 12, "sysId": "a", "ticketNo": "INC1"}],
                summary=summary,
            )
        assert result["dryRun"] == 1
        assert result["written"] == 0
        db.assert_not_called()
        get.assert_not_called()
        patch_call.assert_not_called()

    def test_target_display_name_must_resolve_to_exactly_one_active_user(self):
        response = MagicMock(status_code=200)
        response.json.return_value = {"result": [{"sys_id": "a" * 32, "name": "Unique Name", "active": "true"}]}
        with patch(
            "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.get", return_value=response
        ) as get:
            ok, reason, sys_id = Service.preflight_target(
                instance_url="https://sn.example", headers={}, assign_to="Unique Name", is_display_value=True
            )
        assert (ok, reason, sys_id) == (True, "", "a" * 32)
        assert get.call_args.kwargs["params"]["sysparm_limit"] == "2"

    def test_duplicate_display_name_is_rejected(self):
        response = MagicMock(status_code=200)
        response.json.return_value = {"result": [{"sys_id": "1"}, {"sys_id": "2"}]}
        with patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.get", return_value=response):
            ok, reason, _ = Service.preflight_target(
                instance_url="https://sn.example", headers={}, assign_to="Same Name", is_display_value=True
            )
        assert not ok
        assert reason == "target_not_unique_or_inactive"

    def test_patch_body_is_allowlisted_and_post_get_verifies_sys_id(self):
        responses = [
            ({"assigned_to": "user-sys-id"}, 200),
        ]
        with (
            patch.object(Service, "_get_record", side_effect=responses),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                return_value=MagicMock(status_code=200),
            ) as patch_call,
        ):
            outcome, reason = Service._patch(
                "https://sn.example", "incident", "record", "Display Name", True, {}, {}, "user-sys-id"
            )
        assert (outcome, reason) == ("written", "")
        assert patch_call.call_args.kwargs["json"] == {"assigned_to": "Display Name"}

    def test_missing_field_before_patch_prevents_write(self):
        candidate = AckWriteCandidate(12, "record", "INC1")
        ack_config = {"recoveryMaxAttempts": 5}
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketServiceNowAckRecoveryService.claim_attempt",
                return_value=(True, ""),
            ),
            patch.object(Service, "_get_record", return_value=({}, 200)),
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch") as patch_call,
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketServiceNowAckRecoveryService.save_outcome"
            ) as save,
        ):
            outcome, reason = Service._write_one(
                MagicMock(),
                candidate=candidate,
                instance_url="https://sn.example",
                table="incident",
                headers={},
                read_headers={},
                assign_to="user-sys-id",
                target_sys_id="user-sys-id",
                display=False,
                retries=0,
                ack_config=ack_config,
            )
        assert (outcome, reason) == ("failed", "assigned_to_field_missing")
        patch_call.assert_not_called()
        save.assert_called_once()

    def test_retry_attempts_zero_means_one_patch_attempt(self):
        with (
            patch.object(Service, "resolve_write_headers", return_value=({}, "test")),
            patch.object(Service, "preflight_target", return_value=(True, "", "a" * 32)),
            patch.object(Service, "_write_one", return_value=("pending", "retryable")) as write_one,
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketServiceNowAckRecoveryService.claim_attempt",
                return_value=(True, ""),
            ),
        ):
            # retries 参数传入 _write_one 的值为零，且候选仍只执行一次。
            result = Service.run_ack_write_for_records(
                MagicMock(),
                pull_config={"ackWrite": {"enabled": True, "dryRun": False, "assignTo": "a" * 32, "retryAttempts": 0}},
                table="incident",
                instance_url="https://sn.example",
                read_auth_headers={},
                candidates=[{"ticketId": 12, "sysId": "record", "ticketNo": "INC1"}],
                summary={},
            )
        assert write_one.call_args.kwargs["retries"] == 0
        assert result["pending"] == 1

    def test_http_outcome_classification(self):
        """重试只覆盖网络、429 和 5xx，401 独立鉴权失败，其他 4xx 永久失败。"""
        for status, expected in [
            (0, "pending"),
            (429, "pending"),
            (500, "pending"),
            (401, "auth_failed"),
            (404, "failed"),
        ]:
            assert Service._classify_status(status, "patch")[0] == expected

    def test_persistence_failure_never_counts_as_written(self):
        """远端已成功但本地留痕失败不能返回 written，摘要保留 pending 供恢复核实。"""
        with (
            patch.object(Service, "resolve_write_headers", return_value=({}, "test")),
            patch.object(Service, "preflight_target", return_value=(True, "", "a" * 32)),
            patch.object(Service, "_write_one", side_effect=RuntimeError("commit failed")),
        ):
            result = Service.run_ack_write_for_records(
                MagicMock(),
                pull_config={"ackWrite": {"enabled": True, "dryRun": False, "assignTo": "a" * 32}},
                table="incident",
                instance_url="https://sn.example",
                read_auth_headers={},
                candidates=[{"ticketId": 12, "sysId": "record", "ticketNo": "INC1"}],
                summary={},
            )
        assert result["written"] == 0
        assert result["pending"] == 1
        assert result["failures"][0]["reason"] == "ack_persistence_failed"

    def test_recovery_segment_runs_without_new_candidates(self):
        """恢复不依赖拉取窗口是否有新单；即使首次段异常也必须继续恢复。"""
        with (
            patch.object(Service, "run_ack_write_for_records", side_effect=[RuntimeError("new failed"), {}]) as run,
            patch.object(Recovery, "list_candidates", return_value=[AckWriteCandidate(12, "record", "INC1", True)]),
        ):
            Pull._run_ack_write_segment(
                MagicMock(),
                pull_config={},
                table="incident",
                instance_url="https://sn.example",
                request_headers={},
                ack_write_candidates=[],
                summary={},
            )
        assert run.call_count == 2
        assert run.call_args.kwargs["candidates"][0].recovery

    def test_target_sys_id_must_be_active_and_exist(self):
        """sys_id 预检必须返回匹配原始 ID 且启用，禁用用户拒绝写入。"""
        response = MagicMock(status_code=200)
        response.json.return_value = {"result": {"sys_id": "a" * 32, "active": "false"}}
        with patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.get", return_value=response):
            ok, reason, _ = Service.preflight_target(
                instance_url="https://sn.example", headers={}, assign_to="a" * 32, is_display_value=False
            )
        assert not ok
        assert reason == "target_missing_or_inactive"

    def test_patch_retry_budget_zero_stops_after_one_http_attempt(self):
        """零重试真实执行路径仅调用一次 PATCH，随后保存 pending。"""
        with (
            patch.object(Recovery, "claim_attempt", return_value=(True, "")),
            patch.object(Recovery, "save_outcome") as save,
            patch.object(Service, "_get_record", return_value=({"assigned_to": ""}, 200)),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                return_value=MagicMock(status_code=500),
            ) as patch_call,
        ):
            outcome, _ = Service._write_one(
                MagicMock(),
                candidate=AckWriteCandidate(12, "record", "INC1"),
                instance_url="https://sn.example",
                table="incident",
                headers={},
                read_headers={},
                assign_to="a" * 32,
                target_sys_id="a" * 32,
                display=False,
                retries=0,
                ack_config={},
            )
        assert outcome == "pending"
        assert patch_call.call_count == 1
        assert save.call_args.kwargs["state"] == "pending"

    def test_network_error_is_pending_and_success_requires_post_get(self):
        with patch(
            "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
            side_effect=OSError("offline"),
        ):
            outcome, reason = Service._patch(
                "https://sn.example", "incident", "record", "a" * 32, False, {}, {}, "a" * 32
            )
        assert outcome == "pending"
        assert reason.startswith("network_error")

    def test_sync_success_uses_real_ticket_id_and_persists_ack_intent(self):
        """新单候选使用同步服务真实 ticketId，意图先于表级回写段落库。"""
        summary = {
            "recordCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
        }
        sync_object = SimpleNamespace(
            ticket_no="INC1", model_copy=lambda update: SimpleNamespace(ticket_no="INC1", model_dump=lambda: {})
        )
        result = SimpleNamespace(is_success=True, result={"ticketId": "9223372036854775807"}, message="")
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService.build_service_now_pull_sync_object",
                return_value=sync_object,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._resolve_existing_ticket",
                return_value=(None, ""),
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketSyncService.sync_external_ticket",
                return_value=result,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowAckRecoveryService.prepare_intent",
                return_value=True,
            ) as intent,
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketSyncPostProcessService.dispatch_deferred_sync_post_process_task",
                return_value={"mode": "celery"},
            ),
        ):
            candidates = []
            Pull.sync_single_record(
                MagicMock(),
                record={"sys_id": "record", "number": "INC1"},
                table="incident",
                pull_config={"instanceUrl": "https://sn.example", "ackWrite": {"enabled": True}},
                table_config={},
                automation_model=None,
                required_fields=None,
                fallback_user=MagicMock(),
                deferred_current_user_payload={},
                force_sync=True,
                summary=summary,
                ack_write_candidates=candidates,
            )
        assert candidates[0]["ticketId"] == 9223372036854775807
        assert intent.call_args.kwargs["candidate"].ticket_id == 9223372036854775807

    def test_summary_merges_ack_outcomes_to_total(self):
        """逐表摘要聚合到任务摘要，包含恢复计数和失败明细。"""
        total = {"skipReasons": {}, "failures": []}
        table = {
            "ackWrite": {
                "candidateCount": 2,
                "written": 1,
                "pending": 1,
                "recoveryCandidateCount": 1,
                "failures": [{"ticketNo": "INC1"}],
            }
        }
        Pull._merge_table_summary(total, table)
        assert total["ackWrite"]["written"] == 1
        assert total["ackWrite"]["recoveryCandidateCount"] == 1
        assert total["ackWrite"]["failures"] == [{"ticketNo": "INC1"}]

    def test_patch_2xx_with_wrong_final_user_is_not_success(self):
        """PATCH 返回成功但后 GET 指向其他用户必须留在 pending。"""
        with (
            patch.object(
                Service, "_get_record", side_effect=[({"assigned_to": ""}, 200), ({"assigned_to": "other-user"}, 200)]
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                return_value=MagicMock(status_code=204),
            ),
        ):
            outcome, reason = Service._patch(
                "https://sn.example", "incident", "record", "a" * 32, False, {}, {}, "a" * 32
            )
        assert outcome == "pending"
        assert reason == "post_patch_verification_mismatch"

    def test_patch_2xx_without_field_in_post_get_is_not_success(self):
        """SN 后 GET 未返回 assigned_to 字段时不能确认写入。"""
        with (
            patch.object(Service, "_get_record", side_effect=[({"assigned_to": ""}, 200), ({}, 200)]),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                return_value=MagicMock(status_code=200),
            ),
        ):
            outcome, reason = Service._patch(
                "https://sn.example", "incident", "record", "a" * 32, False, {}, {}, "a" * 32
            )
        assert outcome == "pending"
        assert reason == "post_patch_verification_mismatch"

    def test_missing_ticket_id_does_not_create_ack_candidate(self):
        """同步结果没有真实工单 ID 时不得制造 ticketId=0 的伪候选。"""
        summary = {
            "recordCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
        }
        sync_object = SimpleNamespace(
            ticket_no="INC1", model_copy=lambda update: SimpleNamespace(ticket_no="INC1", model_dump=lambda: {})
        )
        result = SimpleNamespace(is_success=True, result={"ticketId": None}, message="")
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService.build_service_now_pull_sync_object",
                return_value=sync_object,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketServiceNowPullService._resolve_existing_ticket",
                return_value=(None, ""),
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_pull_service.TicketSyncService.sync_external_ticket",
                return_value=result,
            ),
        ):
            candidates = []
            Pull.sync_single_record(
                MagicMock(),
                record={"sys_id": "record", "number": "INC1"},
                table="incident",
                pull_config={"instanceUrl": "https://sn.example"},
                table_config={},
                automation_model=None,
                required_fields=None,
                fallback_user=MagicMock(),
                deferred_current_user_payload={},
                force_sync=True,
                summary=summary,
                ack_write_candidates=candidates,
            )
        assert candidates == []
        assert summary["failedCount"] == 1
