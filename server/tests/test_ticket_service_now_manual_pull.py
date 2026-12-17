"""ServiceNow 手动拉取覆盖和查询工具的隔离测试。"""

from copy import deepcopy
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from modules.ticket.entity.vo.ticket_service_now_manual_pull_vo import (
    ServiceNowManualPullRequestModel,
)
from modules.ticket.service.sync.ticket_service_now_manual_pull_service import (
    TicketServiceNowManualPullService,
)
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_service_now_query_util import ServiceNowQueryUtil


class _Session:
    """提供不访问真实数据库的 Session 上下文桩。"""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def commit(self):
        pass

    def rollback(self):
        pass


@pytest.fixture
def snow_config():
    """返回带有映射与双表启用状态的隔离配置。"""
    return {
        "snowPull": {
            "enabled": True,
            "instanceUrl": "https://snow.example.invalid",
            "credentialBindingId": "test-binding",
            "tables": [
                {
                    "table": "incident",
                    "enabled": True,
                    "queryOverride": "assignment_group.nameLIKETest",
                    "fieldMappings": [{"sourceField": "number", "targetField": "ticketNo"}],
                },
                {
                    "table": "sc_task",
                    "enabled": True,
                    "queryOverride": "state=1",
                    "fieldMappings": [{"sourceField": "number", "targetField": "ticketNo"}],
                },
            ],
        }
    }


def test_manual_pull_only_runs_selected_table_and_preserves_mapping(snow_config):
    """只选择 incident 时必须停用 sc_task，并且查询覆盖不改变保存配置。"""
    saved_config = deepcopy(snow_config)
    request = ServiceNowManualPullRequestModel.model_validate(
        {
            "tables": [{"table": "incident", "queryOverride": ["assignment_group.nameLIKETemp", "state=2"]}],
            "overrideApplyWindow": False,
        }
    )
    with (
        patch(
            "modules.ticket.service.sync.ticket_service_now_manual_pull_service.SessionLocal", return_value=_Session()
        ),
        patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=snow_config),
        patch.object(
            TicketServiceNowPullService,
            "run_service_now_pull_services",
            return_value={"triggerSource": "manual", "recordCount": 0, "syncedCount": 0},
        ) as run_pull,
    ):
        result = TicketServiceNowManualPullService.run(
            request, current_user=TicketServiceNowPullService.build_system_current_user()
        )
    pull_config = run_pull.call_args.kwargs["service_now_pull_override"]
    tables = {row["table"]: row for row in pull_config["tables"]}
    assert tables["incident"]["enabled"] is True
    assert tables["incident"]["queryOverride"] == ["assignment_group.nameLIKETemp", "state=2"]
    assert tables["incident"]["fieldMappings"] == [{"sourceField": "number", "targetField": "ticketNo"}]
    assert tables["sc_task"]["enabled"] is False
    assert tables["sc_task"]["queryOverride"] == ["state=1"]
    assert pull_config["overrideApplyWindow"] is False
    assert result.triggerSource == "manual"
    assert snow_config == saved_config


def test_manual_selection_survives_real_pull_normalization(snow_config):
    """真实手动编排与拉取归一化连跑，不能因补回默认配置误拉未选 sc_task。"""
    request = ServiceNowManualPullRequestModel.model_validate(
        {
            "tables": [{"table": "incident", "queryOverride": "number=INC1"}],
            "overrideApplyWindow": False,
        }
    )
    saved = deepcopy(snow_config)
    with (
        patch(
            "modules.ticket.service.sync.ticket_service_now_manual_pull_service.SessionLocal", return_value=_Session()
        ),
        patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=snow_config),
        patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service."
            "CredentialResolveService.resolve_http_headers_sync",
            return_value={},
        ),
        patch.object(TicketServiceNowPullService, "_pull_single_table", return_value={"recordCount": 0}) as pull,
    ):
        TicketServiceNowManualPullService.run(request, TicketServiceNowPullService.build_system_current_user())
    pull.assert_called_once()
    config = pull.call_args.kwargs
    assert config["table"] == "incident"
    assert config["pull_config"]["overrideApplyWindow"] is False
    assert config["table_config"]["queryOverride"] == ["number=INC1"]
    assert config["table_config"]["fieldMappings"] == saved["snowPull"]["tables"][0]["fieldMappings"]
    assert snow_config == saved


@pytest.mark.parametrize(
    "payload",
    [
        {"tables": []},
        {"tables": [{"table": "incident", "enabled": False}]},
        {"tables": [{"table": "incident"}, {"table": "incident"}]},
        {"tables": [{"table": "incident/../../sys_user"}]},
        {"tables": [{"table": "incident"}], "unexpected": True},
    ],
)
def test_manual_request_rejects_invalid_selection(payload):
    """空范围、重复选择与 URL 注入式表名在协议边界被拒绝。"""
    with pytest.raises(ValidationError):
        ServiceNowManualPullRequestModel.model_validate(payload)


def test_pull_runtime_table_override_keeps_unmentioned_table_fields(snow_config):
    """任务只覆盖表查询条件时不能清空既有字段映射。"""
    config = TicketSyncConfigService.normalize_service_now_pull_config(snow_config["snowPull"])
    override = {"tables": [{"table": "incident", "queryOverride": ["state=2"]}]}
    with (
        patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=snow_config),
        patch(
            "modules.ticket.service.sync.ticket_service_now_pull_service.CredentialResolveService.resolve_http_headers_sync",
            return_value={},
        ),
        patch.object(TicketServiceNowPullService, "_pull_single_table", return_value={"recordCount": 0}) as pull_table,
    ):
        TicketServiceNowPullService.run_service_now_pull_services(
            _Session(), trigger_source="scheduler", service_now_pull_override=override
        )
    # _pull_single_table 是逐表调用，检查所有调用的 table_config。
    called_tables = [call.kwargs["table_config"] for call in pull_table.call_args_list]
    incident = next(row for row in called_tables if row["table"] == "incident")
    assert incident["queryOverride"] == ["state=2"]
    assert incident["fieldMappings"] == config["tables"][0]["fieldMappings"]
    sc_task = next(row for row in called_tables if row["table"] == "sc_task")
    assert sc_task["fieldMappings"] == config["tables"][1]["fieldMappings"]


def test_business_query_requires_explicit_scope_and_preserves_business_filters():
    """SLA类调用需显式业务范围，更新时间独立时移除后保留完整过滤条件。"""
    with pytest.raises(ValueError):
        ServiceNowQueryUtil.build_business_queries({})
    queries = ServiceNowQueryUtil.build_business_queries(
        {
            "queryOverride": (
                "assignment_group=alpha^ORassignment_group=beta^assigned_toISEMPTY^"
                "sys_updated_onRELATIVEGE@dayofweek@ago@1^ORDERBYDESCnumber"
            )
        }
    )
    assert queries == ["assignment_group=alpha^ORassignment_group=beta^assigned_toISEMPTY"]


def test_business_query_rejects_update_time_inside_or_branch():
    """时间条件加入 OR 分支时不能通过字符串删除改变布尔语义。"""
    with pytest.raises(ValueError):
        ServiceNowQueryUtil.build_business_queries(
            {"queryOverride": "assignment_group=alpha^ORsys_updated_on>=2026-01-01"}
        )
