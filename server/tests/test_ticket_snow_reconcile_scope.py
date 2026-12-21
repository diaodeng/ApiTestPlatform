"""外部客户状态候选范围、表格筛选及重入的回归测试。"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileFocus, TicketServiceNowReconcileDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableRecord
from modules.ticket.service.sync.ticket_external_reconcile_sheet_service import TicketExternalReconcileSheetService
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_snow_reconcile_scope_service import TicketSnowReconcileScopeService


@pytest.mark.asyncio
async def test_customer_field_and_option_names_use_configuration():
    """客户状态映射与自定义选项决定查询条件，编号后缀只影响候选匹配。"""
    config = {
        "snowPull": {
            "handlingMode": "external",
            "requiredExternalStatuses": ["Open", "Working"],
            "resolvedExternalStatuses": ["Closed"],
            "bitableWriteback": {
                "enabled": True,
                "appToken": "app",
                "tableId": "table",
                "appId": "id",
                "appSecret": "secret",
                "lookup": {"ticketField": "ticket_no", "bitableField": "Number"},
                "fieldMappings": [
                    {"ticketField": "status", "bitableField": "RD"},
                    {
                        "ticketField": "customerExternalStatus",
                        "bitableField": "Customer",
                        "valueMap": {"Working": "Doing"},
                    },
                ],
            },
        }
    }
    scope = TicketSnowReconcileScopeService
    required = scope.required_statuses(config["snowPull"])
    assert required == frozenset({"open", "working"})
    service = MagicMock()
    service.__aenter__ = AsyncMock(return_value=service)
    service.__aexit__ = AsyncMock()
    service.list_fields = AsyncMock(
        return_value=[
            {"field_name": "Number"},
            {
                "field_name": "Customer",
                "type": 3,
                "property": {
                    "options": [{"name": "open"}, {"name": "Doing"}, {"name": "Closed"}],
                },
            },
        ]
    )
    rows = [
        BitableRecord("blank", {"Number": "INC3"}),
        BitableRecord("unknown", {"Number": "INC4", "Customer": "Other"}),
        BitableRecord("closed", {"Number": "INC5", "Customer": "Closed"}),
        BitableRecord("a", {"Number": "INC1B", "Customer": "open"}),
        BitableRecord("b", {"Number": "SCTASK2", "Customer": "Doing"}),
        BitableRecord("c", {"Number": "123456", "Customer": "Doing"}),
    ]
    service.search_records = AsyncMock(return_value=rows)
    with patch(
        "modules.ticket.service.sync.ticket_external_reconcile_sheet_service.BitableRecordService", return_value=service
    ):
        result = await TicketExternalReconcileSheetService.read_pending(config, sg=False)
    service.search_records.assert_awaited_once_with("Number", [], field_names=["Number", "Customer"], nonempty=True)
    assert result == frozenset({"INC1B", "SCTASK2", "INC3", "INC4"})
    assert next(r for r in rows if r.record_id == "a").fields["Number"] == "INC1B"


def test_remote_scope_removes_time_only_and_checks_customer_state():
    """候选无增量窗口且保留业务范围，终态与未知状态不加入待处理名单。"""
    with patch(
        "modules.ticket.service.sync.ticket_snow_reconcile_scope_service.ServiceNowTableApiUtil.request_list",
        side_effect=[([{"number": "INC1", "state": "Open"}], True), ([{"number": "INC2", "state": "Closed"}], False)],
    ) as request:
        result = TicketSnowReconcileScopeService.read_remote_pending(
            table="incident",
            prefix="INC",
            table_config={
                "queryOverride": [
                    "assignment_group.nameLIKEExample^sys_updated_on>=2026-01-01^ORDERBYDESCsys_updated_on",
                ]
            },
            required=frozenset({"open"}),
            instance_url="https://snow.example",
            headers={},
        )
    assert result == frozenset({"INC1"})
    assert all(
        call.kwargs["query"] == "assignment_group.nameLIKEExample^ORDERBYsys_id" for call in request.call_args_list
    )
    assert [call.kwargs["offset"] for call in request.call_args_list] == [0, 1]


def test_focus_ignores_rd_and_historical_terminal_but_retains_reentry_and_failed_writeback():
    """客户状态决定常规候选，已关闭历史单退出，失败和远端回流立即进入下一轮。"""
    engine = create_engine("sqlite://")
    Ticket.__table__.create(engine)
    now = datetime.now()
    recent = now.isoformat()
    with Session(engine) as db:

        def ticket(i, customer, rd, **audit):
            return Ticket(
                ticket_id=i,
                ticket_no=f"INC{i}",
                title="test",
                status=rd,
                extra_data={
                    "external_sync": {"sourceSystem": "feishu_bitable_pull"},
                    "external_field_mapping": {"customerExternalStatus": customer},
                    "snowReconcile": audit,
                },
            )

        db.add_all(
            [
                ticket(1, "Closed", "processing"),
                ticket(2, "Open", "closed"),
                ticket(3, "transfered", "closed", lastCheckedAt=recent),
                ticket(4, "Closed", "closed", lastCheckedAt=recent, writebackPending=True),
                ticket(
                    5, "Closed", "processing", lastCheckedAt=recent, additionalWritebackPendingFields=["resolved_at"]
                ),
                ticket(6, "Open", "processing", lastCheckedAt=recent),
                ticket(7, "transfered", "processing"),
                ticket(8, "", "processing"),
            ]
        )
        db.commit()
        candidates = TicketServiceNowReconcileDao.list_candidates(
            db,
            prefix="INC",
            statuses=["processing"],
            cutoff=now - timedelta(minutes=30),
            legacy_enabled=True,
            limit=50,
            terminal_statuses=["closed"],
            terminal_cutoff=(now - timedelta(hours=24)).isoformat(),
            focus=SnowReconcileFocus(frozenset({"INC3", "INC6", "INC8"}), frozenset({"open"})),
        )
        assert {item.ticket_no for item in candidates} == {"INC2", "INC3", "INC4", "INC5", "INC8"}
    engine.dispose()


def test_conflicting_status_configuration_fails_closed():
    """关注名单与终态名单冲突时不执行错误范围对账。"""
    with pytest.raises(ValueError, match="冲突"):
        TicketSnowReconcileScopeService.required_statuses(
            {"handlingMode": "external", "requiredExternalStatuses": ["New"], "resolvedExternalStatuses": ["new"]}
        )
    assert TicketSnowReconcileScopeService.required_statuses({"handlingMode": "mapped"}) is None


def test_reconcile_entry_combines_bitable_and_remote_numbers_per_table():
    """定时入口每轮只读一次表格候选，再按 SN 表分别合并并调用原观察链。"""
    config = {
        "snowPull": {
            "enabled": True,
            "instanceUrl": "https://snow.example",
            "credentialBindingId": "1",
            "handlingMode": "external",
            "requiredExternalStatuses": ["Open"],
            "resolvedExternalStatuses": ["Closed"],
            "reconcile": {"enabled": True, "candidateStatuses": []},
            "tables": [
                {"table": "incident", "enabled": True, "queryOverride": ["state=1"]},
                {"table": "sc_task", "enabled": True, "queryOverride": ["state=1"]},
            ],
        }
    }
    service = TicketServiceNowReconcileService
    with (
        patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ),
        patch(
            "modules.ticket.service.sync.ticket_service_now_reconcile_service.CredentialResolveService.resolve_http_headers_sync",
            return_value={},
        ),
        patch.object(
            TicketExternalReconcileSheetService,
            "read_pending",
            new_callable=AsyncMock,
            return_value=frozenset({"INC1", "SCTASK2"}),
        ) as bitable,
        patch.object(
            TicketSnowReconcileScopeService,
            "read_remote_pending",
            side_effect=[frozenset({"INC3"}), frozenset({"SCTASK4"})],
        ),
        patch.object(service, "_reconcile_single_table", return_value={}) as reconcile,
    ):
        result = service.run_service_now_reconcile_services(MagicMock(), trigger_source="scheduler")
    assert result["failedCount"] == 0
    bitable.assert_awaited_once()
    scopes = {call.kwargs["table"]: call.kwargs["focus"] for call in reconcile.call_args_list}
    assert scopes["incident"].ticket_nos == frozenset({"INC1", "INC3"})
    assert scopes["sc_task"].ticket_nos == frozenset({"SCTASK2", "SCTASK4"})
