"""AI 分析写回 1020 撞行修复回归测试（12-11 阿里云两单复盘）。

背景：_process_task 此前从 payload 构建起事务横跨整个 Agent 执行期，期间
snow_pull 同步链路提交对同一 ticket 行的 UPDATE 后，MariaDB REPEATABLE-READ
下写回 UPDATE 抛 1020 "Record has changed since last read"，成功结果整体回滚、
任务误置失败。

修复两层：
1. 根因：派发 Agent 前显式 commit 切断读事务；成功写回前重读 ticket（被删置失败）。
2. 兜底：_persist_success_result 撞 1020/1213 时 rollback + 重读 + 幂等重跑一次。

测试策略：全桩 DB/DAO 依赖，直接驱动 _process_task 的成功路径（Agent 响应
按 transport 真实序列化链构造），断言：
- 派发前有 commit（切事务）且写回前重读了 ticket；
- 首次写回抛 1020 时自动重试一次且成功；
- 非行冲突类 OperationalError（如连接断开）不重试直接上抛；
- 二次仍 1020 时上抛走通用失败终态（不无限重试）。
"""

import json
from contextlib import ExitStack
from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from module_qtr.service.agent_service import AgentResponseWebUI, HandleResponse
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

SERVICE_MODULE_PATH = "modules.ticket.service.ai.ticket_ai_analysis_service"


def _build_response_object(agent_payload: dict) -> HandleResponse:
    """按调度侧 _store_result 的真实序列化链构造 Agent 成功响应。"""
    webui = AgentResponseWebUI(
        request_type=6,
        command="run_ticket_ai_analysis",
        success=True,
        message="操作成功",
        **{"result": {"analysis_result": agent_payload}},
    )
    transport = HandleResponse(status_code=200, response=webui, message="操作成功")
    serialized = json.dumps(
        __import__("fastapi.encoders", fromlist=["jsonable_encoder"]).jsonable_encoder(transport),
        ensure_ascii=False,
    )
    return HandleResponse.validate_transport_payload(serialized)


class FakeTicket:
    """最小工单桩：id 恒定，属性可读写。"""

    def __init__(self):
        self.ticket_id = 2002
        self.del_flag = "0"
        self.status = "processing"
        self.project_id = 3003
        self.ticket_no = "INC0000FIX"
        self.description = "desc"


class FakeTask:
    task_id = 1001
    ticket_id = 2002
    mapping_id = 0
    version_id = None
    status = "created"
    analysis_context = {}
    prompt_text = "PROMPT"
    request_fingerprint = ""
    source_log_pull_record_id = None
    submitted_by_name = "tester"
    submitted_by_id = None
    result_path = None
    workspace_path = None
    workspace_root = None
    audit_execution_id = None
    command_line = ""


class FakeDB:
    """记录 commit/rollback 次数的最小会话桩（含审计 DAO 需要的 add/flush/query 链）。"""

    def __init__(self):
        self.commit_count = 0
        self.rollback_count = 0

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def add(self, obj):
        # 审计新增：真实 DAO 由 snowflake default 生成 execution_id，桩里补同形态 ID
        if getattr(obj, "execution_id", None) is None:
            obj.execution_id = 90001

    def flush(self):
        pass

    def query(self, *a, **kw):
        return _FakeEmptyQuery()


class _FakeEmptyQuery:
    """审计 edit 链的最小查询桩：update 返回 0 行即可（不影响断言）。"""

    def filter(self, *a, **kw):
        return self

    def update(self, data):
        return 0

    def first(self):
        return None


def _error_1020() -> OperationalError:
    """构造 MariaDB 1020 形态的 OperationalError（orig.args 首位为 errno）。"""
    msg = "Record has changed since last read in table 'ticket'; try restarting transaction"
    orig = OperationalError(f"(pymysql.err.OperationalError) (1020, \"{msg}\")", None, Exception(1020, msg))
    orig.orig = Exception(1020, msg)
    return orig


def _error_connection_lost() -> OperationalError:
    """构造非行冲突类 OperationalError（2013 连接断开）。"""
    orig = Exception(2013, "Lost connection to MySQL server during query")
    exc = OperationalError("(pymysql.err.OperationalError) (2013, 'Lost connection...')", None, orig)
    exc.orig = orig
    return exc


class _ProcessTaskHarness:
    """_process_task 成功路径的桩容器：捕获 commit 时序与写回调用。"""

    def __init__(self, persist_side_effect=None):
        self.db = FakeDB()
        self.ticket_reads = 0  # get_ticket_by_id_sync 调用计数
        self.persist_calls = 0
        self.persist_side_effect = persist_side_effect
        self.statuses: list[dict] = []
        self.stages: list[str] = []  # 执行流定位用：记录 _log_task_step 的 stage

    def fake_get_ticket(self, db, ticket_id):
        # 挂桩时经 lambda 绑定 harness 实例（staticmethod 直包会丢 self）
        self.ticket_reads += 1
        return FakeTicket()

    def fake_persist(self, db, task, ticket, normalized, result_text, user):
        self.persist_calls += 1
        if self.persist_side_effect is not None:
            # 第 persist_side_effect_after 次调用抛出（按序注入）
            idx = self.persist_calls
            effect = self.persist_side_effect
            if isinstance(effect, list) and idx <= len(effect) and effect[idx - 1] is not None:
                raise effect[idx - 1]

    def fake_mark_status(self, db, task_id, **kwargs):
        self.statuses.append(kwargs)


def _run_process_task(harness: _ProcessTaskHarness):
    """打桩 _process_task 全部外部依赖并执行成功路径。"""
    response = _build_response_object(
        {
            "ticket_id": "2002",
            "root_cause": "行版本冲突",
            "analysis_summary": "写回撞行回归",
            "risk_items": [],
            "next_steps": [],
            "evidence": [],
            "related_files": [],
            "related_functions": [],
        }
    )
    task = FakeTask()

    class _FakeDao:
        @staticmethod
        def get_task_by_id(db, task_id):
            # 取消检查重读：返回 created 状态（非 canceled）
            return task

        @staticmethod
        def get_repo_mapping_by_id(db, mapping_id):
            return None

        @staticmethod
        def get_successful_task_by_request_fingerprint(db, fingerprint):
            return None

        @staticmethod
        def update_task(db, task_id, data):
            return None

        @staticmethod
        def get_repo_mapping_by_project_and_version_id(db, project_id, version_id):
            return None

    class _FakeTimeline:
        status_history = []
        assign_history = []
        events = []
        messages = []
        snapshots = []
        rca = None
        comments = []

    patches = [
        patch.object(TicketAiAnalysisService, "_log_task_step", staticmethod(lambda *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_mark_task_status", staticmethod(harness.fake_mark_status)),
        patch.object(TicketAiAnalysisService, "_update_execution_record", staticmethod(lambda *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_persist_success_result", staticmethod(harness.fake_persist)),
        patch.object(TicketAiAnalysisService, "_build_agent_request_payload", staticmethod(lambda **kw: {"req": 1})),
        patch.object(TicketAiAnalysisService, "_build_agent_request_id", staticmethod(lambda task_id: "req-x")),
        patch.object(
            TicketAiAnalysisService,
            "_send_agent_request_via_gateway",
            staticmethod(lambda *a, **k: response),
        ),
        patch.object(TicketAiAnalysisService, "_resolve_agent_code", staticmethod(lambda db, code=None: "agent-x")),
        patch.object(TicketAiAnalysisService, "_count_online_agents", staticmethod(lambda db: 1)),
        patch.object(TicketAiAnalysisService, "_get_config_text", staticmethod(lambda db, k, d=None: "")),
        patch.object(TicketAiAnalysisService, "_get_config_int", staticmethod(lambda db, k, d=None: 3600)),
        patch.object(TicketAiAnalysisService, "_get_version_key", staticmethod(lambda db, vid: "")),
        patch.object(TicketAiAnalysisService, "_build_result_schema", staticmethod(lambda ticket, mapping, vk: {})),
        patch.object(TicketAiAnalysisService, "_build_prompt", staticmethod(lambda *a, **kw: "PROMPT")),
        patch.object(
            TicketAiAnalysisService,
            "_load_workspace_context_payload",
            staticmethod(lambda db, task, ticket, mapping, wd: {}),
        ),
        patch.object(
            TicketAiAnalysisService,
            "_extract_agent_response_result",
            staticmethod(
                lambda obj: {
                    "analysis_result": {
                        "ticket_id": "2002",
                        "root_cause": "行版本冲突",
                        "analysis_summary": "写回撞行回归",
                        "risk_items": [],
                        "next_steps": [],
                        "evidence": [],
                        "related_files": [],
                        "related_functions": [],
                    }
                }
            ),
        ),
        patch.object(TicketAiAnalysisService, "_extract_token_usage_payload", staticmethod(lambda *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_normalize_token_usage", staticmethod(lambda v: v or {})),
        patch.object(
            TicketAiAnalysisService,
            "_normalize_analysis_result",
            staticmethod(lambda **kw: kw["result_payload"]),
        ),
        patch.object(
            TicketAiAnalysisService,
            "_validate_analysis_result_schema",
            staticmethod(lambda result, schema: True),
        ),
        patch.object(TicketAiAnalysisService, "_submission_user_placeholder", staticmethod(lambda task: "system")),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiDao", _FakeDao()),
        patch(f"{SERVICE_MODULE_PATH}.TicketDao"),
        patch(f"{SERVICE_MODULE_PATH}.CamelCaseUtil"),
        patch(f"{SERVICE_MODULE_PATH}.TicketSimilarityCaseService"),
        patch(f"{SERVICE_MODULE_PATH}.TicketVectorRefreshService"),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiConclusionVectorService"),
        patch(f"{SERVICE_MODULE_PATH}.TicketNotifyService"),
        patch(f"{SERVICE_MODULE_PATH}.TicketLogPullDao"),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiObservabilityService"),
        patch(f"{SERVICE_MODULE_PATH}.AiProviderCapabilityService"),
    ]
    with ExitStack() as stack:
        # patch 数量超过编译器 with 嵌套块上限，用 ExitStack 统一进入；
        # enter_context 返回的是替换对象（MagicMock/_FakeDao 实例），后续 setattr 必须打在它上面
        mocks = [stack.enter_context(p) for p in patches]
        # ticket 重读走 TicketDao.get_ticket_by_id_sync（mocks[22]）；TicketAiDao（mocks[21]）
        # 挂 get_repo_mapping/update_task 等任务域方法。transform_result/旁路服务逐一挂桩。
        ticket_dao_mock = mocks[22]
        ticket_dao_mock.get_ticket_by_id_sync = staticmethod(
            lambda db, ticket_id: harness.fake_get_ticket(db, ticket_id)
        )
        # _resolve_mapping 走 TicketAiDao.get_repo_mapping_id（task.mapping_id=0 触发兜底解析）
        ai_dao_mock = mocks[21]
        ai_dao_mock.get_repo_mapping_by_id = staticmethod(lambda db, mapping_id: None)
        ai_dao_mock.get_repo_mapping_by_project_and_version_id = staticmethod(lambda db, pid, vid: None)
        # _resolve_mapping 打桩直接返回最小映射桩（None 会置败 AI_REPO_MAPPING_NOT_FOUND）
        _fake_mapping = {"repo_url": "x", "local_repo_path": "/tmp/x", "branch_name": "main"}
        stack.enter_context(
            patch.object(
                TicketAiAnalysisService,
                "_resolve_mapping",
                staticmethod(lambda db, ticket, request=None: _fake_mapping),
            )
        )
        camel_mock = mocks[23]
        camel_mock.transform_result = staticmethod(lambda obj: {})
        sim_mock = mocks[24]
        sim_mock.enqueue_index_for_ticket = staticmethod(lambda tid: None)
        vec_mock = mocks[25]
        vec_mock.submit_ticket_vector_refresh = staticmethod(lambda tid, source=None: None)
        concl_mock = mocks[26]
        concl_mock.submit_vectorize_conclusion = staticmethod(lambda tid, result: None)
        notify_mock = mocks[27]
        notify_mock.send_ticket_notification = staticmethod(lambda *a, **k: None)

        TicketAiAnalysisService._process_task(harness.db, task.task_id)

    return harness


def test_is_row_conflict_error_matches_1020_and_text():
    """_is_row_conflict_error：errno 1020/1213 命中；文本兜底命中；2013 不命中。"""
    assert TicketAiAnalysisService._is_row_conflict_error(_error_1020()) is True
    assert (
        TicketAiAnalysisService._is_row_conflict_error(_error_connection_lost()) is False
    ), "连接断开类错误不应按行冲突重试"
    # 纯文本兜底（orig.args 不含 errno 的驱动包装）
    text_only = OperationalError("Record has changed since last read in table 'ticket'", None, Exception("x"))
    text_only.orig = Exception("no errno")
    assert TicketAiAnalysisService._is_row_conflict_error(text_only) is True


def test_process_task_commits_before_dispatch_and_rereads_ticket():
    """根因修复断言：派发前必须 commit 切事务，写回前必须重读 ticket。"""
    harness = _run_process_task(_ProcessTaskHarness())
    assert harness.db.commit_count >= 3, (
        "RUNNING 标记 commit + 派发前切事务 commit + 写回终态 commit 至少三次"
    )
    assert harness.ticket_reads >= 2, "除开头读取外，写回前必须重读 ticket"
    assert harness.persist_calls == 1
    assert harness.statuses and harness.statuses[-1]["status"] == "success"


def test_process_task_retries_persist_on_1020():
    """兜底断言：首次写回抛 1020 时回滚重读并重试一次，任务仍成功。"""
    harness = _ProcessTaskHarness(persist_side_effect=[_error_1020(), None])
    _run_process_task(harness)
    assert harness.db.rollback_count == 1, "1020 后必须先 rollback"
    # 开头读取 1 次 + 写回前重读 1 次 + 重试前重读 1 次
    assert harness.ticket_reads == 3, "重试前必须重读 ticket"
    assert harness.persist_calls == 2, "写回必须重试一次"
    assert harness.statuses and harness.statuses[-1]["status"] == "success"


def test_process_task_no_retry_on_connection_error():
    """非行冲突类 OperationalError 不重试，直接走通用失败终态。"""
    harness = _ProcessTaskHarness(persist_side_effect=[_error_connection_lost(), None])
    _run_process_task(harness)
    assert harness.persist_calls == 1, "连接断开不应重试写回"
    assert harness.statuses and harness.statuses[-1]["status"] == "failed"


def test_process_task_fails_after_second_1020():
    """二次仍 1020 时不再重试（防死循环），任务置失败并保留真实错误。"""
    harness = _ProcessTaskHarness(persist_side_effect=[_error_1020(), _error_1020()])
    _run_process_task(harness)
    assert harness.persist_calls == 2, "最多重试一次"
    final = harness.statuses[-1]
    assert final["status"] == "failed"
    assert "Record has changed" in str(final.get("error_message") or "")
