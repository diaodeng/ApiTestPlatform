"""
ServiceNow 接单回写（snowPull.ackWrite）服务测试。

覆盖：配置归一化、触发口径（仅新单/仅 assigned_to 为空）、结果三态分类
（SUCCESS/RETRYABLE/PERMANENT/AUTH_FAILED）、403 读探测分支、值形态分支、
防重复标记、演练模式与写凭据回退。
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from modules.ticket.service.sync.ticket_service_now_ack_write_service import (
    TicketServiceNowAckWriteService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _ack_config(**overrides) -> dict:
    """构造归一化后的 ackWrite 配置（默认 + 指定覆盖）。"""
    config = TicketSyncConfigService.normalize_service_now_ack_write_config(
        {
            "enabled": True,
            "dryRun": False,
            "assignTo": "9d7313d1234567890abcdef12345678",
        }
    )
    config.update(overrides)
    return config


def _pull_config(**overrides) -> dict:
    """构造归一化后的 snowPull 配置并覆盖 ackWrite 段。"""
    config = TicketSyncConfigService.normalize_service_now_pull_config(
        {"enabled": True, "instanceUrl": "https://snow.example.com"}
    )
    config.update(overrides)
    return config


def _candidate(sys_id: str = "abc123", ticket_no: str = "INC00000001", assigned_to: str = "") -> dict:
    """构造接单候选（含 SN 原始记录，assigned_to 默认为空=可回写）。"""
    return {
        "sysId": sys_id,
        "ticketNo": ticket_no,
        "record": {"sys_id": sys_id, "number": ticket_no, "assigned_to": assigned_to},
        "ticketId": 101,
    }


def _mock_ticket(ack_state: str = "") -> SimpleNamespace:
    """构造带 extra_data.service_now_pull 标记的工单桩。"""
    snow_meta = {"recordId": "abc123"}
    if ack_state:
        snow_meta["ackState"] = ack_state
    return SimpleNamespace(ticket_id=101, extra_data={"service_now_pull": snow_meta})


def _response(status_code: int) -> MagicMock:
    """构造 httpx 响应桩。"""
    response = MagicMock()
    response.status_code = status_code
    response.text = '{"result": {}}'
    return response


class TestNormalizeAckWriteConfig:
    """接单回写配置归一化测试。"""

    def test_defaults(self):
        """默认配置应全关、演练模式开、值形态 sys_id、重试 2 次。"""
        config = TicketSyncConfigService.normalize_service_now_ack_write_config(None)
        assert config["enabled"] is False
        assert config["dryRun"] is True
        assert config["writeCredentialBindingId"] == ""
        assert config["assignTo"] == ""
        assert config["assignToIsDisplayValue"] is False
        assert config["retryAttempts"] == 2

    def test_retry_attempts_clamped(self):
        """重试次数应夹取 0~5；负数视为非法回退默认 2。"""
        normalize = TicketSyncConfigService.normalize_service_now_ack_write_config
        assert normalize({"retryAttempts": 99})["retryAttempts"] == 5
        assert normalize({"retryAttempts": -1})["retryAttempts"] == 2
        assert normalize({"retryAttempts": 0})["retryAttempts"] == 0

    def test_snow_pull_default_contains_ack_write(self):
        """snowPull 默认配置应包含 ackWrite 段。"""
        assert "ackWrite" in TicketSyncConfigService.default_service_now_pull_config()


class TestRunAckWriteForRecords:
    """接单回写段执行测试。"""

    def test_no_candidates_empty_summary(self):
        """无候选时应返回全零摘要且不调用 PATCH。"""
        summary = {}
        result = TicketServiceNowAckWriteService.run_ack_write_for_records(
            MagicMock(),
            pull_config=_pull_config(ackWrite=_ack_config()),
            table="incident",
            instance_url="https://snow.example.com",
            read_auth_headers={"Authorization": "Basic x"},
            candidates=[],
            summary=summary,
        )
        assert result["candidateCount"] == 0
        assert summary["ackWrite"]["candidateCount"] == 0

    def test_disabled_skips_without_http(self):
        """未启用时应直接跳过全部候选，不发 HTTP。"""
        result = TicketServiceNowAckWriteService.run_ack_write_for_records(
            MagicMock(),
            pull_config=_pull_config(ackWrite=_ack_config(enabled=False)),
            table="incident",
            instance_url="https://snow.example.com",
            read_auth_headers={"Authorization": "Basic x"},
            candidates=[_candidate()],
            summary={},
        )
        assert result["candidateCount"] == 1
        assert result["written"] == 0

    def test_missing_assign_to_skips_all(self):
        """assignTo 未配置时应全部跳过并记 skippedEmptyConfig。"""
        result = TicketServiceNowAckWriteService.run_ack_write_for_records(
            MagicMock(),
            pull_config=_pull_config(ackWrite=_ack_config(assignTo="")),
            table="incident",
            instance_url="https://snow.example.com",
            read_auth_headers={"Authorization": "Basic x"},
            candidates=[_candidate(), _candidate(sys_id="def456")],
            summary={},
        )
        assert result["skippedEmptyConfig"] == 2
        assert result["written"] == 0

    def test_assign_to_not_empty_skipped(self):
        """SN 记录 assigned_to 已有值时应跳过（SN 侧已被人工指派）。"""
        with patch.object(TicketServiceNowAckWriteService, "_patch_assigned_to") as patch_patch:
            result = TicketServiceNowAckWriteService.run_ack_write_for_records(
                MagicMock(),
                pull_config=_pull_config(ackWrite=_ack_config()),
                table="incident",
                instance_url="https://snow.example.com",
                read_auth_headers={"Authorization": "Basic x"},
                candidates=[_candidate(assigned_to="Alice")],
                summary={},
            )
        assert result["skippedAssignToNotEmpty"] == 1
        patch_patch.assert_not_called()

    def test_already_acked_skipped(self):
        """工单已带 written 标记时应跳过防重复 PATCH。"""
        ticket = _mock_ticket(ack_state="written")
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch.object(TicketServiceNowAckWriteService, "_patch_assigned_to") as patch_patch,
        ):
            result = TicketServiceNowAckWriteService.run_ack_write_for_records(
                MagicMock(),
                pull_config=_pull_config(ackWrite=_ack_config()),
                table="incident",
                instance_url="https://snow.example.com",
                read_auth_headers={"Authorization": "Basic x"},
                candidates=[_candidate()],
                summary={},
            )
        assert result["skippedAlreadyAcked"] == 1
        patch_patch.assert_not_called()

    def test_dry_run_marks_written_without_http(self):
        """演练模式应记 written 但不真写、不打标记。"""
        ticket = _mock_ticket()
        db = MagicMock()
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch.object(TicketServiceNowAckWriteService, "_patch_assigned_to") as patch_patch,
        ):
            result = TicketServiceNowAckWriteService.run_ack_write_for_records(
                db,
                pull_config=_pull_config(ackWrite=_ack_config(dryRun=True)),
                table="incident",
                instance_url="https://snow.example.com",
                read_auth_headers={"Authorization": "Basic x"},
                candidates=[_candidate()],
                summary={},
            )
        assert result["written"] == 1
        patch_patch.assert_not_called()
        # 演练模式不写库标记
        db.assert_not_called()


class TestWriteSingleRecordOutcomes:
    """单条回写结果分类测试（PATCH 桩注入）。"""

    def _run(self, patch_status: int, probe_status: int | None = None, retry_attempts: int = 0):
        """辅助：构造候选并注入 PATCH/GET 响应桩执行单条回写。"""
        ticket = _mock_ticket()
        db = MagicMock()
        patch_responses = [_response(patch_status)] * (retry_attempts + 2)
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                side_effect=patch_responses,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.get",
                return_value=_response(probe_status if probe_status is not None else 404),
            ) as patch_get,
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.update_ticket_sync"
            ) as patch_update,
        ):
            outcome, reason = TicketServiceNowAckWriteService._write_single_record(
                db,
                pull_config=_pull_config(ackWrite=_ack_config(retryAttempts=retry_attempts)),
                table="incident",
                instance_url="https://snow.example.com",
                write_headers={"Authorization": "Basic write"},
                read_auth_headers={"Authorization": "Basic read"},
                candidate=_candidate(),
                assign_to="9d7313d1234567890abcdef12345678",
                assign_to_is_display_value=False,
                retry_attempts=retry_attempts,
                dry_run=False,
            )
        return outcome, reason, patch_get, patch_update, db

    def test_success_writes_marker(self):
        """2xx 应记 written 并写 extra_data 标记。"""
        outcome, reason, _, patch_update, db = self._run(200)
        assert outcome == "written"
        assert reason == ""
        patch_update.assert_called_once()
        written_meta = patch_update.call_args[0][2]["extra_data"]["service_now_pull"]
        assert written_meta["ackState"] == "written"
        assert written_meta["ackAssignedTo"].startswith("9d7313d")

    def test_401_auth_failed(self):
        """401 应归 AUTH_FAILED 且不探测。"""
        outcome, reason, patch_get, _, _ = self._run(401)
        assert outcome == "auth_failed"
        assert reason == "auth_failed_401"
        patch_get.assert_not_called()

    def test_403_probe_ok_permanent(self):
        """403 且 GET 探测成功 = 工单级拒绝，归 PERMANENT。"""
        outcome, reason, patch_get, _, _ = self._run(403, probe_status=200)
        assert outcome == "failed"
        assert reason == "forbidden_ticket_level"
        patch_get.assert_called_once()

    def test_403_probe_fail_auth_failed(self):
        """403 且 GET 探测也失败 = 写凭据无权限，归 AUTH_FAILED。"""
        outcome, reason, patch_get, _, _ = self._run(403, probe_status=403)
        assert outcome == "auth_failed"
        assert reason == "auth_failed_403"
        patch_get.assert_called_once()

    def test_500_retryable_exhausted_pending(self):
        """5xx 可重试，重试耗尽后归 pending 并打标记。"""
        outcome, reason, _, patch_update, _ = self._run(500, retry_attempts=1)
        assert outcome == "pending"
        assert reason == "retryable_status_500"
        # pending 也写标记，防后续重复执行口径不清
        patch_update.assert_called_once()
        assert patch_update.call_args[0][2]["extra_data"]["service_now_pull"]["ackState"] == "pending"

    def test_404_permanent(self):
        """其他 4xx（如 404 工单不存在）归 PERMANENT。"""
        outcome, reason, _, _, _ = self._run(404)
        assert outcome == "failed"
        assert reason == "http_status_404"

    def test_network_error_retryable(self):
        """网络异常应归 pending（可重试）。"""
        ticket = _mock_ticket()
        db = MagicMock()
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                side_effect=httpx.ConnectError("boom"),
            ),
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.update_ticket_sync"),
        ):
            outcome, reason = TicketServiceNowAckWriteService._write_single_record(
                db,
                pull_config=_pull_config(ackWrite=_ack_config(retryAttempts=0)),
                table="incident",
                instance_url="https://snow.example.com",
                write_headers={"Authorization": "Basic write"},
                read_auth_headers={"Authorization": "Basic read"},
                candidate=_candidate(),
                assign_to="9d7313d1234567890abcdef12345678",
                assign_to_is_display_value=False,
                retry_attempts=0,
                dry_run=False,
            )
        assert outcome == "pending"
        assert reason.startswith("network_error")


class TestDisplayValueMode:
    """值形态分支测试。"""

    def test_display_value_adds_query_param(self):
        """显示名形态应在 PATCH 请求带 sysparm_input_display_value=true。"""
        captured = {}

        def _capture_patch(url, **kwargs):
            captured["url"] = url
            captured["params"] = kwargs.get("params") or {}
            captured["json"] = kwargs.get("json")
            return _response(200)

        ticket = _mock_ticket()
        db = MagicMock()
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                side_effect=_capture_patch,
            ),
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.update_ticket_sync"),
        ):
            TicketServiceNowAckWriteService._write_single_record(
                db,
                pull_config=_pull_config(ackWrite=_ack_config()),
                table="incident",
                instance_url="https://snow.example.com",
                write_headers={"Authorization": "Basic write"},
                read_auth_headers={"Authorization": "Basic read"},
                candidate=_candidate(),
                assign_to="平台服务账号",
                assign_to_is_display_value=True,
                retry_attempts=0,
                dry_run=False,
            )
        assert captured["params"].get("sysparm_input_display_value") == "true"
        assert captured["json"] == {"assigned_to": "平台服务账号"}
        assert captured["url"].endswith("/api/now/table/incident/abc123")

    def test_sys_id_mode_no_query_param(self):
        """sys_id 形态不应带 sysparm_input_display_value 参数。"""
        captured = {}

        def _capture_patch(url, **kwargs):
            captured["params"] = kwargs.get("params") or {}
            return _response(200)

        ticket = _mock_ticket()
        db = MagicMock()
        with (
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.get_ticket_by_id_sync",
                return_value=ticket,
            ),
            patch(
                "modules.ticket.service.sync.ticket_service_now_ack_write_service.httpx.patch",
                side_effect=_capture_patch,
            ),
            patch("modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.update_ticket_sync"),
        ):
            TicketServiceNowAckWriteService._write_single_record(
                db,
                pull_config=_pull_config(ackWrite=_ack_config()),
                table="incident",
                instance_url="https://snow.example.com",
                write_headers={"Authorization": "Basic write"},
                read_auth_headers={"Authorization": "Basic read"},
                candidate=_candidate(),
                assign_to="9d7313d1234567890abcdef12345678",
                assign_to_is_display_value=False,
                retry_attempts=0,
                dry_run=False,
            )
        assert "sysparm_input_display_value" not in captured["params"]


class TestResolveWriteHeaders:
    """写凭据解析测试。"""

    def test_empty_binding_falls_back_to_read_headers(self):
        """写凭据未配置时应复用读凭据头。"""
        headers, desc = TicketServiceNowAckWriteService.resolve_write_headers(
            MagicMock(),
            pull_config=_pull_config(ackWrite=_ack_config(writeCredentialBindingId="")),
            read_auth_headers={"Authorization": "Basic read"},
        )
        assert headers == {"Authorization": "Basic read"}
        assert desc.startswith("read-fallback:")

    def test_write_binding_used_when_configured(self):
        """配置写凭据时应按绑定解析独立认证头。"""
        with patch(
            "modules.credential.service.credential_resolve_service.CredentialResolveService.resolve_http_headers_sync",
            return_value={"Authorization": "Basic write"},
        ):
            headers, desc = TicketServiceNowAckWriteService.resolve_write_headers(
                MagicMock(),
                pull_config=_pull_config(ackWrite=_ack_config(writeCredentialBindingId="42")),
                read_auth_headers={"Authorization": "Basic read"},
            )
        assert headers == {"Authorization": "Basic write"}
        assert desc == "42"

    def test_write_binding_resolve_failure_returns_none(self):
        """写凭据解析失败应返回 None 触发 authFailed 口径。"""
        with patch(
            "modules.credential.service.credential_resolve_service.CredentialResolveService.resolve_http_headers_sync",
            side_effect=RuntimeError("bad binding"),
        ):
            headers, _ = TicketServiceNowAckWriteService.resolve_write_headers(
                MagicMock(),
                pull_config=_pull_config(ackWrite=_ack_config(writeCredentialBindingId="42")),
                read_auth_headers={"Authorization": "Basic read"},
            )
        assert headers is None


class TestAckMarkerRoundTrip:
    """接单标记读写测试。"""

    def test_read_ack_state_empty_when_no_meta(self):
        """无 service_now_pull 元数据时应返回空串。"""
        assert TicketServiceNowAckWriteService._read_ack_state(SimpleNamespace(ticket_id=1, extra_data={})) == ""
        assert TicketServiceNowAckWriteService._read_ack_state(None) == ""

    def test_write_then_read_marker(self):
        """写标记后应能读回对应状态（通过 DAO 更新参数捕获验证）。"""
        ticket = _mock_ticket()
        db = MagicMock()
        captured = {}

        def _capture_update(_db, ticket_id, data):
            captured["data"] = data

        with patch(
            "modules.ticket.service.sync.ticket_service_now_ack_write_service.TicketDao.update_ticket_sync",
            side_effect=_capture_update,
        ):
            TicketServiceNowAckWriteService._write_ack_marker(
                db, ticket=ticket, assign_to="user1", state="written", note=""
            )
        snow_meta = captured["data"]["extra_data"]["service_now_pull"]
        assert snow_meta["ackState"] == "written"
        assert snow_meta["ackAssignedTo"] == "user1"
        # note 为空时应清理 ackNote 键
        assert "ackNote" not in snow_meta
