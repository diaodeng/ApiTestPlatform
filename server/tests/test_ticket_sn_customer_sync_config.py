"""SN 客户状态、独立 SLA 与接单恢复配置契约回归。"""

from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def test_sla_config_keeps_independent_defaults_and_bounds():
    """刷新默认关闭且演练开启，查询上限经过统一归一化。"""
    default = TicketSyncConfigService.default_service_now_pull_config()
    assert default["resolutionSla"]["enabled"] is False
    assert default["resolutionSla"]["dryRun"] is True
    normalized = TicketSyncConfigService.normalize_service_now_pull_config({
        "resolutionSla": {
            "enabled": True,
            "dryRun": False,
            "batchSize": 999,
            "maxTickets": 9000,
            "slaNameKeywords": [" Resolution ", "Resolution", ""],
        },
    })
    assert normalized["enabled"] is False
    assert normalized["resolutionSla"]["enabled"] is True
    assert normalized["resolutionSla"]["batchSize"] == 200
    assert normalized["resolutionSla"]["maxTickets"] == 5000
    assert normalized["resolutionSla"]["slaNameKeywords"] == ["Resolution"]
    assert normalized["resolutionSla"]["bitableField"] == "Resolution Business Time Left"


def test_ack_recovery_preserves_zero_immediate_retries():
    """零次即时重试与有界跨轮恢复是互相独立的配置。"""
    result = TicketSyncConfigService.normalize_service_now_ack_write_config({
        "retryAttempts": 0,
        "recoveryEnabled": False,
        "recoveryBatchSize": 999,
        "recoveryMaxAttempts": 99,
        "recoveryIntervalSeconds": 1,
    })
    assert result["retryAttempts"] == 0
    assert result["recoveryEnabled"] is False
    assert result["recoveryBatchSize"] == 200
    assert result["recoveryMaxAttempts"] == 20
    assert result["recoveryIntervalSeconds"] == 60


def test_event_and_reconcile_settings_survive_normalization():
    """事件不强制重复维护分组名单，对账轮转参数不会被配置清洗丢失。"""
    result = TicketSyncConfigService.normalize_service_now_pull_config({
        "statusEvents": {"enabled": True, "status": "handle_one", "tables": ["incident"]},
        "reconcile": {"maxCandidates": 100, "terminalRecheckHours": 48, "terminalStatuses": ["closed"]},
    })
    assert result["statusEvents"]["enabled"] is True
    assert result["statusEvents"]["groupNameKeywords"] == []
    assert result["statusEvents"]["tables"] == ["incident"]
    assert result["reconcile"]["maxCandidates"] == 100
    assert result["reconcile"]["terminalRecheckHours"] == 48
    assert result["reconcile"]["terminalStatuses"] == ["closed"]


def test_reconcile_task_overrides_keep_rotation_aliases():
    """任务临时覆盖必须把轮转参数送入服务，不能在调度白名单里丢失。"""
    from module_task.scheduler_maintenance import _build_service_now_reconcile_config_override

    overrides = _build_service_now_reconcile_config_override({
        "max_candidates": 125,
        "terminal_statuses": ["closed"],
        "terminal_recheck_hours": 12,
    })
    assert overrides == {"reconcile": {
        "maxCandidates": 125,
        "terminalStatuses": ["closed"],
        "terminalRecheckHours": 12,
    }}
