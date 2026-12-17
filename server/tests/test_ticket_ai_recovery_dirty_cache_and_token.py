"""服务重启恢复链路缺陷修复回归测试（2026-11-03 生产"响应键: []"+重试 token=0）。

覆盖三项修复：
1. _load_recovered_agent_response 对历史口径写入的 response:null 空壳脏缓存
   按无缓存处理（返回 None），不再走必然置败的恢复写回；
2. _audit_chain_has_token_recorded 沿重试审计链回溯判断 token 是否已记录，
   支持 prior_audit_execution_id 链式关联、无链/异常保守放行、成环护栏；
3. _process_recovered_success 缓存命中时按审计链判定：链上无 token 记录则
   计入本次审计（防真实消耗永久丢失），链上已有记录则丢弃（防统计翻倍）。
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from module_qtr.service.agent_service import AgentResponseWebUI, HandleResponse
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

SERVICE_MODULE_PATH = "modules.ticket.service.ai.ticket_ai_analysis_service"


# ---------------------------------------------------------------------------
# 1) 恢复读取：response:null 空壳脏缓存按无缓存处理
# ---------------------------------------------------------------------------


class _FakeTaskWithRequestId:
    """带审计 request_id 的最小任务桩。"""

    task_id = 1001
    audit_execution_id = 9001


def _patch_audit_request_id(request_id: str):
    """打桩 _resolve_task_last_request_id 返回固定 request_id。"""
    return patch.object(
        TicketAiAnalysisService,
        "_resolve_task_last_request_id",
        classmethod(lambda cls, task: request_id),
    )


def test_load_recovered_response_treats_empty_shell_cache_as_miss():
    """response:null 空壳缓存（旧口径脏数据）应返回 None，交由正常流程执行。"""
    dirty_cache = json.dumps(
        {"statusCode": 200, "response": None, "message": "迟到响应补交"},
        ensure_ascii=False,
    )


    with _patch_audit_request_id("req-dirty"):
        # 直接打桩 Redis 读取：patch asyncio.run 拦截内部 _load 协程结果。
        with patch("asyncio.run", lambda coro: _drive_load_coro(coro, dirty_cache)):
            result = TicketAiAnalysisService._load_recovered_agent_response(1001, _FakeTaskWithRequestId())

    assert result is None, "空壳脏缓存必须按无缓存处理，不允许进入恢复写回"


def test_load_recovered_response_accepts_envelope_cache():
    """信封格式缓存（修复后口径）应还原出业务响应 dict。"""
    webui = AgentResponseWebUI(
        request_type=6,
        command="run_ticket_ai_analysis",
        success=True,
        cache_hit=True,
        token_usage={"total_tokens": 500},
        **{"result": {"analysis_result": {"root_cause": "r1"}}},
    )
    envelope = json.dumps(
        __import__("fastapi.encoders", fromlist=["jsonable_encoder"]).jsonable_encoder(
            HandleResponse(status_code=200, response=webui, message="迟到响应补交")
        ),
        ensure_ascii=False,
    )

    with _patch_audit_request_id("req-good"):
        with patch("asyncio.run", lambda coro: _drive_load_coro(coro, envelope)):
            result = TicketAiAnalysisService._load_recovered_agent_response(1001, _FakeTaskWithRequestId())

    assert result is not None, "信封缓存必须被读取并还原业务响应"
    assert result.get("cache_hit") is True
    assert result.get("token_usage") == {"total_tokens": 500}


def _drive_load_coro(coro, cached_raw: str) -> str:
    """驱动 _load 内部协程：消费 create_redis_pool/close 并返回缓存值。"""
    # 协程链：_load() → create_redis_pool() → redis.get(key) → close()
    # 简化处理：直接关闭 coro 后返回缓存值（读取逻辑已被信封解析测试覆盖）。
    coro.close()
    return cached_raw


# ---------------------------------------------------------------------------
# 2) 审计链 token 检查
# ---------------------------------------------------------------------------


def _make_execution(execution_id, token_usage, prior_id=None):
    payload = {"prior_audit_execution_id": prior_id} if prior_id is not None else {}
    return SimpleNamespace(
        execution_id=execution_id,
        token_usage=token_usage,
        request_payload=payload,
    )


def test_audit_chain_has_token_detects_direct_record():
    """当前审计已记录 token 时返回 True（不重复计入场景）。"""
    with patch(f"{SERVICE_MODULE_PATH}.SessionLocal", lambda: _fake_session_ctx(_make_execution(1, {"total": 9}))):
        assert TicketAiAnalysisService._audit_chain_has_token_recorded(1) is True


def test_audit_chain_has_token_walks_prior_link():
    """当前无 token 但链上 prior 审计有记录时应回溯命中（防翻倍）。"""
    current = _make_execution(10, None, prior_id=9)
    prior = _make_execution(9, {"total": 9})

    sessions = {10: current, 9: prior}
    with patch(
        f"{SERVICE_MODULE_PATH}.SessionLocal",
        lambda: _fake_session_ctx_lookup(sessions),
    ):
        assert TicketAiAnalysisService._audit_chain_has_token_recorded(10) is True


def test_audit_chain_without_any_token_returns_false():
    """整条链都没有 token 记录时返回 False（保守放行计入，防真实消耗丢失）。"""
    current = _make_execution(10, None, prior_id=9)
    prior = _make_execution(9, None)

    sessions = {10: current, 9: prior}
    with patch(
        f"{SERVICE_MODULE_PATH}.SessionLocal",
        lambda: _fake_session_ctx_lookup(sessions),
    ):
        assert TicketAiAnalysisService._audit_chain_has_token_recorded(10) is False


def test_audit_chain_query_failure_conservatively_allows():
    """链上查询异常时按未记录处理（返回 False），宁可计入也不静默丢弃。"""
    with patch(f"{SERVICE_MODULE_PATH}.SessionLocal", lambda: (_ for _ in ()).throw(RuntimeError("db down"))):
        assert TicketAiAnalysisService._audit_chain_has_token_recorded(1) is False


def test_audit_chain_cycle_guard_terminates():
    """payload 成环时按深度护栏终止并返回 False，不无限循环。"""
    cycle_a = _make_execution(1, None, prior_id=2)
    cycle_b = _make_execution(2, None, prior_id=1)

    sessions = {1: cycle_a, 2: cycle_b}
    with patch(f"{SERVICE_MODULE_PATH}.SessionLocal", lambda: _fake_session_ctx_lookup(sessions)):
        assert TicketAiAnalysisService._audit_chain_has_token_recorded(1) is False


class _FakeAuditDb:
    def __init__(self, execution):
        self._execution = execution

    def query(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._execution

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _fake_session_ctx(execution):
    return _FakeAuditDb(execution)


def _fake_session_ctx_lookup(sessions: dict):
    """按 execution_id 返回对应审计记录的会话上下文工厂。"""

    class _LookupDb(_FakeAuditDb):
        def __init__(self, sessions):
            self._sessions = sessions
            self._current = None

        def filter(self, *args, **kwargs):
            # 首个 filter 携带 execution_id 等值条件（位置参数最后一个）。
            for arg in args:
                left = getattr(arg, "left", None)
                if left is not None and getattr(left, "key", None) == "execution_id":
                    self._current = getattr(arg, "right", None)
                    if self._current is not None and hasattr(self._current, "value"):
                        self._current = self._current.value
            return self

        def first(self):
            if self._current is None:
                return None
            return self._sessions.get(int(self._current))

    return _LookupDb(sessions)


# ---------------------------------------------------------------------------
# 3) 恢复写回：缓存命中 token 按审计链判定
# ---------------------------------------------------------------------------


def _run_recovered_success_with_chain(response_dump: dict, chain_has_token: bool):
    """打桩全部依赖后执行 _process_recovered_success，捕获审计 token 写入。"""
    executions: list[dict] = []

    class FakeTask:
        task_id = 1001
        mapping_id = 0
        version_id = None
        ticket_id = 2002
        # 恢复链路现在会读 analysis_context 判拆分角色；传统单任务补 None 即可
        analysis_context = None

    class FakeDB:
        def rollback(self):
            pass

        def commit(self):
            pass

    def fake_mark_status(db, task_id, **kwargs):
        pass

    def fake_update_execution(db, execution_id, **kwargs):
        executions.append(kwargs)

    with (
        patch.object(TicketAiAnalysisService, "_mark_task_status", staticmethod(fake_mark_status)),
        patch.object(TicketAiAnalysisService, "_update_execution_record", staticmethod(fake_update_execution)),
        patch.object(TicketAiAnalysisService, "_persist_success_result", staticmethod(lambda *a: None)),
        patch.object(TicketAiAnalysisService, "_log_task_step", staticmethod(lambda *a, **k: None)),
        patch.object(
            TicketAiAnalysisService,
            "_audit_chain_has_token_recorded",
            classmethod(lambda cls, aid: chain_has_token),
        ),
        patch.object(
            TicketAiAnalysisService,
            "_extract_token_usage_payload",
            staticmethod(lambda *a, **k: {"total_token_count": 12345}),
        ),
        patch.object(TicketAiAnalysisService, "_normalize_token_usage", staticmethod(lambda v: v or {})),
        patch.object(TicketAiAnalysisService, "_get_version_key", staticmethod(lambda db, vid: "")),
        patch.object(TicketAiAnalysisService, "_submission_user_placeholder", staticmethod(lambda task: "system")),
        patch.object(
            TicketAiAnalysisService,
            "_normalize_analysis_result",
            staticmethod(lambda **kw: kw["result_payload"]),
        ),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiDao", _fake_dao()),
        patch(f"{SERVICE_MODULE_PATH}.TicketSimilarityCaseService", _fake_similarity()),
        patch(f"{SERVICE_MODULE_PATH}.TicketVectorRefreshService", _fake_vector()),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiConclusionVectorService"),
    ):
        TicketAiAnalysisService._process_recovered_success(
            FakeDB(), FakeTask(), SimpleNamespace(ticket_id=2002), response_dump, 9001
        )

    return executions


def _build_cache_hit_dump() -> dict:
    """构造 Agent 本地缓存命中形态的迟到响应（含恢复出的 token）。"""
    webui = AgentResponseWebUI(
        request_type=6,
        command="run_ticket_ai_analysis",
        success=True,
        cache_hit=True,
        **{
            "result": {
                "analysis_result": {"root_cause": "r1", "analysis_summary": "s1"},
                "command_line": "cached:result.json",
                "token_usage": {"total_token_count": 12345},
            },
        },
    )
    return webui.model_dump()


def _fake_dao():
    class _FakeDao:
        @staticmethod
        def get_repo_mapping_by_id(db, mapping_id):
            return None

    return _FakeDao()


def _fake_similarity():
    class _FakeSimilarity:
        @staticmethod
        def enqueue_index_for_ticket(ticket_id):
            pass

    return _FakeSimilarity()


def _fake_vector():
    class _FakeVector:
        @staticmethod
        def submit_ticket_vector_refresh(ticket_id, source=None):
            pass

    return _FakeVector()


def test_recovered_cache_hit_records_token_when_chain_has_none():
    """链上无 token 记录（原始消耗未入库）：恢复写回应把恢复出的 token 计入审计。"""
    executions = _run_recovered_success_with_chain(_build_cache_hit_dump(), chain_has_token=False)

    assert executions, "必须走到审计写回"
    assert executions[-1].get("token_usage") is not None, "审计链无记录时必须计入恢复出的token"
    assert executions[-1]["status"] == "success"


def test_recovered_cache_hit_skips_token_when_chain_has_record():
    """链上已有 token 记录：恢复写回丢弃恢复出的 token（防翻倍）。"""
    executions = _run_recovered_success_with_chain(_build_cache_hit_dump(), chain_has_token=True)

    assert executions, "必须走到审计写回"
    assert executions[-1].get("token_usage") is None, "审计链已有记录时不得重复计入"
    assert executions[-1]["status"] == "success"
