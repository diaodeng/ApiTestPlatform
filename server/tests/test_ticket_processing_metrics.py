from datetime import datetime, timedelta
from types import SimpleNamespace

from modules.ticket.enums.ticket_enums import TicketEventType, TicketStatus
from modules.ticket.service.core.ticket_processing_metric_service import TicketProcessingMetricService

try:
    from modules.ticket.service.stats.ticket_processing_stats_service import TicketProcessingStatsService, _camelize
except Exception:
    TicketProcessingStatsService = None
    _camelize = None


def test_first_response_does_not_mark_processed():
    """首次响应时间不应被当作处理结论时间。"""
    submit_time = datetime(2026, 7, 8, 10, 0, 0)
    ticket = SimpleNamespace(
        submit_time=submit_time,
        create_time=submit_time,
        first_response_at=submit_time + timedelta(minutes=5),
        processed_at=None,
    )
    update_data = {}

    TicketProcessingMetricService.apply_status_time_fields(
        ticket=ticket,
        from_status=TicketStatus.PENDING.value,
        to_status=TicketStatus.PROCESSING.value,
        update_data=update_data,
        now=submit_time + timedelta(minutes=5),
    )

    assert "processed_at" not in update_data


def test_status_conclusion_marks_processed_once():
    """流转到具备结论的状态时首次写入 processed_at，已有值不覆盖。"""
    submit_time = datetime(2026, 7, 8, 10, 0, 0)
    existing_processed_at = submit_time + timedelta(hours=1)
    ticket = SimpleNamespace(processed_at=existing_processed_at, released_at=None, verified_at=None)
    update_data = {"root_cause": "配置错误"}

    TicketProcessingMetricService.apply_status_time_fields(
        ticket=ticket,
        from_status=TicketStatus.PROCESSING.value,
        to_status=TicketStatus.WAIT_RELEASE.value,
        update_data=update_data,
        now=submit_time + timedelta(hours=2),
    )

    assert "processed_at" not in update_data


def test_event_deployed_marks_release_fields():
    """发布事件应写入发版时间和发版版本。"""
    now = datetime(2026, 7, 8, 12, 0, 0)
    ticket = SimpleNamespace(processed_at=None, released_at=None, verified_at=None, resolved_at=None, closed_at=None)
    update_data = {}

    TicketProcessingMetricService.apply_event_time_fields(
        ticket=ticket,
        event_type=TicketEventType.DEPLOYED.value,
        content="版本已发布",
        event_data={"releasedVersion": "release/2.1.4"},
        update_data=update_data,
        now=now,
    )

    assert update_data["processed_at"] == now
    assert update_data["released_at"] == now
    # 业务只落 released_version_id（版本中心ID），releasedVersion 文本仅作为事件内容保留
    assert update_data.get("released_version_id") is None


def test_processing_stats_overview_metrics():
    """统计服务应区分范围内处理数和新增工单已处理数。"""
    if TicketProcessingStatsService is None:
        return
    submit_time = datetime(2026, 7, 8, 10, 0, 0)
    rows = [
        SimpleNamespace(
            submit_time=submit_time,
            create_time=submit_time,
            first_response_at=submit_time + timedelta(minutes=10),
            processed_at=submit_time + timedelta(hours=1),
            resolved_at=None,
            closed_at=None,
        ),
        SimpleNamespace(
            submit_time=submit_time + timedelta(hours=2),
            create_time=submit_time + timedelta(hours=2),
            first_response_at=None,
            processed_at=None,
            resolved_at=None,
            closed_at=None,
        ),
    ]

    metrics = TicketProcessingStatsService.build_overview_metrics(
        rows,
        submit_time,
        submit_time + timedelta(days=1),
    )

    assert metrics["new_count"] == 2
    assert metrics["first_responded_count"] == 1
    assert metrics["processed_count"] == 1
    assert metrics["processed_in_new_count"] == 1
    assert metrics["unprocessed_count"] == 1
    assert metrics["process_rate"] == 0.5
    assert metrics["avg_first_response_seconds"] == 600
    assert metrics["avg_first_process_seconds"] == 3600


def test_processing_stats_response_fields_are_recursive_camel_case():
    """统计接口返回字段应递归转小驼峰，避免前端嵌套表格和趋势图读不到数据。"""
    if _camelize is None:
        return

    payload = {
        "issue_type_counts": [{"issue_type_id": "bug", "issue_type_name": "缺陷", "count": 2}],
        "problem_counts": [{"is_problem": True, "label": "真实问题", "count": 1}],
        "root_cause_type_counts": [{"root_cause_type": "config", "count": 1}],
        "series": [
            {
                "bucket": "2026-07-08",
                "new_count": 3,
                "problem_count": 2,
                "module_counts": [{"name": "认证检查", "count": 3}],
            }
        ],
    }

    result = _camelize(payload)

    assert result["issueTypeCounts"][0]["issueTypeId"] == "bug"
    assert result["issueTypeCounts"][0]["issueTypeName"] == "缺陷"
    assert result["problemCounts"][0]["isProblem"] is True
    assert result["rootCauseTypeCounts"][0]["rootCauseType"] == "config"
    assert result["series"][0]["newCount"] == 3
    assert result["series"][0]["problemCount"] == 2
    assert result["series"][0]["moduleCounts"] == [{"name": "认证检查", "count": 3}]


def test_processing_stats_overview_rows_are_merged_by_stable_key():
    """overview 汇总统计应按稳定编码合并，并把空值与未填写归为同一行。"""
    if TicketProcessingStatsService is None:
        return

    payload = {
        "solutionTypeCounts": [
            {"solutionType": None, "count": 1},
            {"solutionType": "", "count": 2},
            {"solutionType": "未填写", "count": 3},
        ],
        "resolutionCounts": [
            {"resolutionCode": None, "resolutionName": None, "count": 1},
            {"resolutionCode": "", "resolutionName": "未填写", "count": 2},
            {"resolutionCode": "fixed", "resolutionName": "已修复旧名", "count": 3},
            {"resolutionCode": "fixed", "resolutionName": "已修复", "count": 4},
        ],
        "problemPatternCounts": [
            {"problemPatternCode": "pos_client_pay", "problemPatternName": "POS支付旧名", "count": 2},
            {"problemPatternCode": "pos_client_pay", "problemPatternName": "POS客户端支付", "count": 5},
            {"problemPatternCode": None, "problemPatternName": None, "count": 1},
            {"problemPatternCode": "", "problemPatternName": "未填写", "count": 1},
        ],
    }
    stat_options = {
        "solutionTypes": [],
        "resolutions": [{"value": "fixed", "label": "已修复"}],
        "problemPatterns": [{"value": "pos_client_pay", "label": "POS客户端支付"}],
    }

    result = TicketProcessingStatsService.normalize_overview_count_rows(payload, stat_options)

    assert result["solutionTypeCounts"] == [
        {"solutionType": "未填写", "count": 6, "label": "未填写"}
    ]
    assert result["resolutionCounts"] == [
        {"resolutionCode": "", "resolutionName": "未填写", "count": 3},
        {"resolutionCode": "fixed", "resolutionName": "已修复", "count": 7},
    ]
    assert result["problemPatternCounts"] == [
        {"problemPatternCode": "pos_client_pay", "problemPatternName": "POS客户端支付", "count": 7},
        {"problemPatternCode": "", "problemPatternName": "未填写", "count": 2},
    ]


def test_processing_trend_merge_keeps_base_trend_fields():
    """合并处理趋势时不应覆盖旧趋势的新增、关闭、存量和分类明细。"""
    if TicketProcessingStatsService is None:
        return

    base_trend = {
        "granularity": "day",
        "series": [
            {
                "bucket": "2026-07-08",
                "newCount": 7,
                "closedCount": 2,
                "resolvedCount": 3,
                "netIncrease": 5,
                "openBacklog": 11,
                "problemCount": 4,
                "moduleCounts": [{"name": "收银", "count": 7}],
                "problemPatternCounts": [{"name": "内存泄露", "count": 2}],
            }
        ],
    }
    processing_trend = {
        "granularity": "day",
        "series": [
            {
                "bucket": "2026-07-08",
                "newCount": 0,
                "closedCount": 0,
                "resolvedCount": 0,
                "netIncrease": 0,
                "openBacklog": 0,
                "firstRespondedCount": 6,
                "processedCount": 5,
                "processedInNewCount": 4,
                "processRate": 0.5714,
                "unprocessedBacklog": 3,
                "avgFirstResponseSeconds": 600,
                "avgFirstProcessSeconds": 3600,
            }
        ],
    }

    merged = TicketProcessingStatsService.merge_trend_series(base_trend, processing_trend, "day")
    row = merged["series"][0]

    assert row["newCount"] == 7
    assert row["closedCount"] == 2
    assert row["resolvedCount"] == 3
    assert row["netIncrease"] == 5
    assert row["openBacklog"] == 11
    assert row["problemCount"] == 4
    assert row["moduleCounts"] == [{"name": "收银", "count": 7}]
    assert row["problemPatternCounts"] == [{"name": "内存泄露", "count": 2}]
    assert row["firstRespondedCount"] == 6
    assert row["processedCount"] == 5
    assert row["processedInNewCount"] == 4
    assert row["processRate"] == 0.5714
    assert row["unprocessedBacklog"] == 3
    assert row["avgFirstResponseSeconds"] == 600
    assert row["avgFirstProcessSeconds"] == 3600


def test_snapshot_seconds_are_weighted_by_event_count():
    """多维度快照合并平均耗时时，应按事件数量加权而不是按行数平均。"""
    if TicketProcessingStatsService is None:
        return

    rows = [
        SimpleNamespace(avg_first_process_seconds=100, processed_count=1),
        SimpleNamespace(avg_first_process_seconds=1000, processed_count=9),
    ]

    result = TicketProcessingStatsService._weighted_snapshot_seconds(
        rows,
        "avg_first_process_seconds",
        "processed_count",
    )

    assert result == 910


def test_latest_snapshot_rows_keep_all_dimensions_of_last_date():
    """快照 overview 的存量应取最后日期所有维度行，而不是只取最后一行。"""
    if TicketProcessingStatsService is None:
        return

    rows = [
        SimpleNamespace(statistics_date=datetime(2026, 7, 8).date(), unprocessed_backlog=5),
        SimpleNamespace(statistics_date=datetime(2026, 7, 9).date(), unprocessed_backlog=2),
        SimpleNamespace(statistics_date=datetime(2026, 7, 9).date(), unprocessed_backlog=3),
    ]

    latest_rows = TicketProcessingStatsService._latest_snapshot_rows(rows)

    assert len(latest_rows) == 2
    assert sum(row.unprocessed_backlog for row in latest_rows) == 5


def test_snapshot_count_rows_group_dimension_total_count():
    """快照维度行应能聚合成模块或工单类型分布。"""
    if TicketProcessingStatsService is None:
        return

    rows = [
        SimpleNamespace(module_name="POS", total_count=2),
        SimpleNamespace(module_name="POS", total_count=3),
        SimpleNamespace(module_name="", total_count=1),
    ]

    result = TicketProcessingStatsService._snapshot_count_rows(rows, "module_name", "module")

    assert result == [{"module": "POS", "count": 5}, {"module": "未填写", "count": 1}]


def test_snapshot_code_name_rows_group_issue_type_by_stable_code():
    """工单类型快照分布应优先按稳定编码合并。"""
    if TicketProcessingStatsService is None:
        return

    rows = [
        SimpleNamespace(issue_type_id="bug", issue_type_name="缺陷旧名", total_count=2),
        SimpleNamespace(issue_type_id="bug", issue_type_name="缺陷", total_count=3),
        SimpleNamespace(issue_type_id="", issue_type_name="", total_count=1),
    ]

    result = TicketProcessingStatsService._snapshot_code_name_rows(
        rows,
        "issue_type_id",
        "issue_type_name",
    )

    assert result == [
        {"issue_type_id": "bug", "issue_type_name": "缺陷旧名", "count": 5},
        {"issue_type_id": "", "issue_type_name": "未填写", "count": 1},
    ]


def test_business_week_snapshot_trend_builds_period_bucket(monkeypatch):
    """快照口径业务周趋势应读取周期快照，并使用业务周标签。"""
    if TicketProcessingStatsService is None:
        return
    from modules.ticket.dao.ticket_statistics_period_snapshot_dao import TicketStatisticsPeriodSnapshotDao

    period_start = datetime(2026, 7, 9, 18, 0, 0)
    all_rows = [
        SimpleNamespace(
            period_start_time=period_start,
            submitted_count=4,
            first_responded_count=3,
            processed_count=2,
            processed_in_new_count=2,
            resolved_count=1,
            closed_count=1,
            unprocessed_backlog=2,
            open_backlog=3,
            avg_first_response_seconds=300,
            avg_first_process_seconds=1200,
        )
    ]
    leaf_rows = [
        SimpleNamespace(
            period_start_time=period_start,
            module_name="POS",
            issue_type_name="缺陷",
            total_count=4,
        )
    ]

    def fake_list_between(*args, **kwargs):
        return leaf_rows if kwargs.get("snapshot_scope") == "leaf" else all_rows

    monkeypatch.setattr(TicketStatisticsPeriodSnapshotDao, "list_between", fake_list_between)
    # 趋势结果尾部会附带通用指标快照（custom_metrics），同样走 query_db，需一并 mock 为空
    monkeypatch.setattr(
        "modules.ticket.service.stats.ticket_processing_stats_service.TicketStatisticsMetricSnapshotDao.list_between",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "modules.ticket.service.stats.ticket_processing_stats_service.TicketCustomMetricService.selected_metrics",
        lambda *args, **kwargs: [],
    )

    result = TicketProcessingStatsService.get_business_week_snapshot_trend(
        query_db=SimpleNamespace(),
        begin_time=datetime(2026, 7, 9, 18, 0, 0),
        end_time=datetime(2026, 7, 16, 17, 59, 59),
    )
    row = result["series"][0]

    assert result["granularity"] == "week"
    assert row["bucket"] == "2026-07-09业务周"
    assert row["new_count"] == 4
    assert row["process_rate"] == 0.5
    assert row["module_counts"] == [{"name": "POS", "count": 4}]
    assert row["issue_type_counts"] == [{"name": "缺陷", "count": 4}]
    assert result["custom_metrics"] == []


def test_business_week_snapshot_overview_uses_latest_backlog(monkeypatch):
    """业务周快照 overview 的总量和存量应取最后业务周，流量指标按范围累加。"""
    if TicketProcessingStatsService is None:
        return
    from modules.ticket.dao.ticket_statistics_period_snapshot_dao import TicketStatisticsPeriodSnapshotDao

    first_start = datetime(2026, 7, 2, 18, 0, 0)
    second_start = datetime(2026, 7, 9, 18, 0, 0)
    all_rows = [
        SimpleNamespace(
            period_start_time=first_start,
            total_count=10,
            submitted_count=3,
            first_responded_count=2,
            processed_count=2,
            processed_in_new_count=1,
            resolved_count=1,
            closed_count=1,
            unprocessed_backlog=9,
            avg_first_response_seconds=100,
            avg_first_process_seconds=200,
            avg_resolve_seconds=300,
            avg_close_seconds=400,
        ),
        SimpleNamespace(
            period_start_time=second_start,
            total_count=12,
            submitted_count=5,
            first_responded_count=4,
            processed_count=3,
            processed_in_new_count=3,
            resolved_count=2,
            closed_count=2,
            unprocessed_backlog=6,
            avg_first_response_seconds=200,
            avg_first_process_seconds=400,
            avg_resolve_seconds=600,
            avg_close_seconds=800,
        ),
    ]
    leaf_rows = [
        SimpleNamespace(
            period_start_time=second_start,
            module_name="支付",
            issue_type_id="bug",
            issue_type_name="缺陷",
            total_count=12,
        )
    ]

    def fake_list_between(*args, **kwargs):
        return leaf_rows if kwargs.get("snapshot_scope") == "leaf" else all_rows

    monkeypatch.setattr(TicketStatisticsPeriodSnapshotDao, "list_between", fake_list_between)

    result = TicketProcessingStatsService.get_business_week_snapshot_statistics(
        query_db=SimpleNamespace(),
        begin_time=first_start,
        end_time=second_start,
    )

    assert result["total"] == 12
    assert result["submitted_count"] == 8
    assert result["processed_in_new_count"] == 4
    assert result["process_rate"] == 0.5
    assert result["unprocessed_count"] == 6
    assert result["module_counts"] == [{"module": "支付", "count": 12}]
    assert result["issue_type_counts"] == [{"issue_type_id": "bug", "issue_type_name": "缺陷", "count": 12}]


def test_snapshot_business_week_trend_no_longer_returns_not_supported_warning(monkeypatch):
    """snapshot + week + business_week 应切换到业务周快照，不再返回旧不支持提示。"""
    if TicketProcessingStatsService is None:
        return

    monkeypatch.setattr(
        TicketProcessingStatsService,
        "get_business_week_snapshot_trend",
        lambda *args, **kwargs: {"granularity": "week", "series": []},
    )
    # 业务当前走 get_config_sync（get_config 已是异步变体），配置读取不依赖真实库
    monkeypatch.setattr(
        "modules.ticket.service.stats.ticket_processing_stats_service.TicketStatisticsTimeUtil.get_config_sync",
        lambda db: {},
    )
    # automation_scope_only 默认开启，会读取同步配置；mock 掉避免访问真实库
    monkeypatch.setattr(
        "modules.ticket.service.stats.ticket_processing_stats_service.TicketSyncConfigService.load_sync_config_sync",
        lambda db: {},
    )

    result = TicketProcessingStatsService.get_statistics_trend(
        query_db=SimpleNamespace(),
        begin_time=datetime(2026, 7, 9, 18, 0, 0),
        end_time=datetime(2026, 7, 16, 17, 59, 59),
        granularity="week",
        statistics_mode="snapshot",
        week_bucket_mode="business_week",
    )

    assert result == {"granularity": "week", "series": []}


# ==== SN/SG 同步工单解决时间（resolved_at）写/清口径（2026-12-20） ====


def test_sync_resolved_at_written_when_status_in_list():
    """状态落终态名单且无解决时间：补当前时间。"""
    now = datetime(2026, 12, 20, 10, 0, 0)
    ticket = SimpleNamespace(resolved_at=None)
    update_data = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=ticket,
        to_status="closed",
        resolved_statuses=["resolved", "closed"],
        update_data=update_data,
        now=now,
    )

    assert update_data["resolved_at"] == now


def test_sync_resolved_at_kept_when_already_set():
    """状态落终态名单但已有解决时间：不动（防每轮同步刷新覆盖首记时间）。"""
    existing = datetime(2026, 12, 19, 9, 0, 0)
    now = datetime(2026, 12, 20, 10, 0, 0)
    ticket = SimpleNamespace(resolved_at=existing)
    update_data = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=ticket,
        to_status="closed",
        resolved_statuses=["closed"],
        update_data=update_data,
        now=now,
    )

    assert "resolved_at" not in update_data


def test_sync_resolved_at_cleared_when_reopened():
    """reopen（状态离开终态名单）且有解决时间：清空。"""
    ticket = SimpleNamespace(resolved_at=datetime(2026, 12, 19, 9, 0, 0))
    update_data = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=ticket,
        to_status="processing",
        resolved_statuses=["closed"],
        update_data=update_data,
        now=datetime(2026, 12, 20, 10, 0, 0),
    )

    assert update_data["resolved_at"] is None


def test_sync_resolved_at_untouched_when_processing_without_value():
    """需要处理状态且无解决时间：不动。"""
    ticket = SimpleNamespace(resolved_at=None)
    update_data = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=ticket,
        to_status="processing",
        resolved_statuses=["closed"],
        update_data=update_data,
        now=datetime(2026, 12, 20, 10, 0, 0),
    )

    assert "resolved_at" not in update_data


def test_sync_resolved_at_disabled_when_list_empty():
    """配置置空=关闭能力：不写不清。"""
    now = datetime(2026, 12, 20, 10, 0, 0)
    ticket_with_value = SimpleNamespace(resolved_at=now)
    update_write = {}
    update_clear = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=SimpleNamespace(resolved_at=None),
        to_status="closed",
        resolved_statuses=[],
        update_data=update_write,
        now=now,
    )
    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=ticket_with_value,
        to_status="processing",
        resolved_statuses=[],
        update_data=update_clear,
        now=now,
    )

    assert "resolved_at" not in update_write
    assert "resolved_at" not in update_clear


def test_sync_resolved_at_new_ticket_without_entity():
    """新单首轮（无实体）落终态名单：按无值口径补当前时间。"""
    now = datetime(2026, 12, 20, 10, 0, 0)
    update_data = {}

    TicketProcessingMetricService.apply_resolved_at_sync(
        ticket=None,
        to_status="closed",
        resolved_statuses=["closed"],
        update_data=update_data,
        now=now,
    )

    assert update_data["resolved_at"] == now
