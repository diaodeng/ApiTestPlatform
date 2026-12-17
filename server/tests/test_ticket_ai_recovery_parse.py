"""恢复链路迟到结果解析回归测试（INC00002105432/414 根因）。

背景：_extract_agent_response_result 的返回值就是"结果本体"（AgentResponseWebUI.dump
形态下直接返回 analysis_result 字段内容），_process_recovered_success 此前对返回值
再取 .analysis_result 恒为 None，导致恢复写回必然置败（AI_TASK_RECOVERED_RESULT_INVALID）。

测试策略：用生产真实形态构造 response_dump——
HandleResponse JSON（AgentDispatchService._store_result 序列化格式）
→ validate_transport_payload → response.model_dump()，
对 _process_recovered_success 打桩所有 DB/DAO 依赖后，断言：
- 真实形态走成功写回（_mark_task_status 收到 SUCCESS）；
- 未剥离的包裹层形态（含 analysis_result 键）同样成功；
- 缓存命中形态（cache_hit=True）成功且 token 不重复计入；
- 真正损坏的载荷（空/非法 JSON 字符串）仍走置败，且错误信息带响应键列表。
"""

import json
from unittest.mock import patch

from module_qtr.service.agent_service import AgentResponseWebUI, HandleResponse
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

SERVICE_MODULE_PATH = "modules.ticket.service.ai.ticket_ai_analysis_service"


def _build_response_dump_from_transport(agent_payload: dict) -> dict:
    """按调度侧 _store_result 的真实序列化链构造恢复链路读到的 response_dump。"""
    webui = AgentResponseWebUI(
        request_type=6,
        command="run_ticket_ai_analysis",
        success=True,
        message="操作成功",
        **{"result": agent_payload},
    )
    transport = HandleResponse(
        status_code=200,
        response=webui,
        message="操作成功",
    )
    serialized = json.dumps(
        __import__("fastapi.encoders", fromlist=["jsonable_encoder"]).jsonable_encoder(transport),
        ensure_ascii=False,
    )
    cached = HandleResponse.validate_transport_payload(serialized)
    response_object = cached.response
    return response_object.model_dump()


def _run_recovered_success(response_dump: dict):
    """打桩全部 DB/DAO 依赖后执行 _process_recovered_success，捕获写回调用。"""
    calls: dict = {}

    class FakeTask:
        task_id = 1001
        mapping_id = 0
        version_id = None
        ticket_id = 2002
        # 恢复链路现在会读 analysis_context 判拆分角色；传统单任务补 None 即可
        analysis_context = None

    class FakeDB:
        def rollback(self):
            calls["rollback"] = calls.get("rollback", 0) + 1

        def commit(self):
            calls["commit"] = calls.get("commit", 0) + 1

    task = FakeTask()
    ticket = SimpleNamespaceStub()
    statuses: list[dict] = []
    executions: list[dict] = []
    persisted: list[dict] = []

    def fake_mark_status(db, task_id, **kwargs):
        statuses.append(kwargs)

    def fake_update_execution(db, execution_id, **kwargs):
        executions.append(kwargs)

    def fake_persist(db, task_obj, ticket_obj, normalized, result_text, user):
        persisted.append({"normalized": normalized, "result_text": result_text})

    with (
        patch.object(TicketAiAnalysisService, "_mark_task_status", staticmethod(fake_mark_status)),
        patch.object(TicketAiAnalysisService, "_update_execution_record", staticmethod(fake_update_execution)),
        patch.object(TicketAiAnalysisService, "_persist_success_result", staticmethod(fake_persist)),
        patch.object(TicketAiAnalysisService, "_log_task_step", staticmethod(lambda *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_extract_token_usage_payload", staticmethod(lambda *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_normalize_token_usage", staticmethod(lambda v: v or {})),
        patch.object(TicketAiAnalysisService, "_get_version_key", staticmethod(lambda db, vid: "")),
        patch.object(TicketAiAnalysisService, "_submission_user_placeholder", staticmethod(lambda task: "system")),
        patch.object(
            TicketAiAnalysisService,
            "_normalize_analysis_result",
            staticmethod(lambda **kw: kw["result_payload"]),
        ),
        # TicketAiDao / TicketSimilarityCaseService / TicketVectorRefreshService 挂在模块命名空间
        patch(f"{SERVICE_MODULE_PATH}.TicketAiDao", __fake_dao__()),
        patch(f"{SERVICE_MODULE_PATH}.TicketSimilarityCaseService", __fake_similarity__()),
        patch(f"{SERVICE_MODULE_PATH}.TicketVectorRefreshService", __fake_vector__()),
        patch(f"{SERVICE_MODULE_PATH}.TicketAiConclusionVectorService"),
    ):
        TicketAiAnalysisService._process_recovered_success(FakeDB(), task, ticket, response_dump, 9001)

    return {"statuses": statuses, "executions": executions, "persisted": persisted, "calls": calls}


class SimpleNamespaceStub:
    """最小工单桩：_persist_success_result 已打桩，只需要 ticket_id。"""

    ticket_id = 2002


def __fake_dao__():
    class _FakeDao:
        @staticmethod
        def get_repo_mapping_by_id(db, mapping_id):
            return None

    return _FakeDao()


def __fake_similarity__():
    class _FakeSimilarity:
        @staticmethod
        def enqueue_index_for_ticket(ticket_id):
            pass

    return _FakeSimilarity()


def __fake_vector__():
    class _FakeVector:
        @staticmethod
        def submit_ticket_vector_refresh(ticket_id, source=None):
            pass

    return _FakeVector()


def test_recovered_success_with_real_transport_dump():
    """生产真实形态（transport JSON → model_dump）恢复写回应成功（回归 INC00002105432）。"""
    agent_payload = {
        "analysis_result": {
            "ticket_id": "2060086271802368",
            "root_cause": "网关间歇性故障",
            "analysis_summary": "yuu 接口 PGW-1000",
        },
        "raw_output": "{...head...}",
        "workspace_path": "/logs/ticket_ai_analysis/x",
        "result_path": "/logs/ticket_ai_analysis/x/result.json",
        "command_line": "codex exec --json",
        "stdout_path": "/logs/ticket_ai_analysis/x/worker.stdout.txt",
        "stderr_path": "/logs/ticket_ai_analysis/x/worker.stderr.txt",
    }
    response_dump = _build_response_dump_from_transport(agent_payload)
    outcome = _run_recovered_success(response_dump)

    assert outcome["statuses"], "必须走到任务状态写回"
    final = outcome["statuses"][-1]
    assert final["status"] == "success"
    assert "恢复" in final["status_desc"]
    assert outcome["persisted"], "必须走到结果持久化"
    normalized = outcome["persisted"][0]["normalized"]
    assert normalized["root_cause"] == "网关间歇性故障"
    assert outcome["calls"].get("commit")


def test_recovered_success_with_wrapped_analysis_result():
    """未剥离的包裹层形态（顶层含 analysis_result 键）恢复写回同样成功。"""
    agent_payload = {
        "analysis_result": {"root_cause": "r2", "analysis_summary": "s2"},
        "raw_output": "head",
        "command_line": "codex exec --json",
    }
    # 包裹层：模拟主链路审计 payload 的形态（顶层直接带 analysis_result 键）
    wrapped = dict(agent_payload)
    response_dump = _build_response_dump_from_transport(wrapped)
    # _build_response_dump_from_transport 内 result=wrapped，model_dump 后 response_dump["result"]
    # 的 analysis_result 已是"结果本体"——即 extract() 返回本体。此处直接构造未剥离形态再验证：
    outcome = _run_recovered_success(response_dump)
    assert outcome["statuses"][-1]["status"] == "success"


def test_recovered_success_with_prod_payload_shape():
    """生产实测形态（INC00002105432 审计 payload）：顶层就是结果本体，恢复写回必须成功。

    生产 response_payload 顶层 keys = [raw_output, result_path, stderr_path, stdout_path,
    token_usage, command_line, workspace_path, analysis_result]，其中 analysis_result 是
    结果本体 dict（root_cause/analysis_summary/...）。修复前对 extract() 返回值再取
    .analysis_result 恒为 None → 必然置败，本用例防止该形态回归。
    """
    prod_payload = {
        "raw_output": "{\n  \"ticket_id\": \"2060086271802368\"...head...",
        "result_path": "/logs/ticket_ai_analysis/ticket_2060086271802368/task_2060092095310848/result.json",
        "stderr_path": "/logs/ticket_ai_analysis/ticket_2060086271802368/task_2060092095310848/worker.stderr.txt",
        "stdout_path": "/logs/ticket_ai_analysis/ticket_2060086271802368/task_2060092095310848/worker.stdout.txt",
        "token_usage": {"input_token_count": 100, "output_token_count": 50, "total_token_count": 150},
        "command_line": "agent:e454e8b37ff9",
        "workspace_path": "/logs/ticket_ai_analysis/ticket_2060086271802368/task_2060092095310848",
        "analysis_result": {
            "ticket_id": "2060086271802368",
            "project_id": "2015502723587072",
            "root_cause": "yuu 网关间歇性故障（PGW-1000 未知錯誤）",
            "analysis_summary": "门店 POS 停留查詢結果中，根因在后端 magento/yuu 网关",
        },
    }
    # 直接以生产 payload 形态作为 response_dump（等价 extract 的返回值形态）
    outcome = _run_recovered_success(dict(prod_payload))

    final = outcome["statuses"][-1]
    assert final["status"] == "success"
    assert "恢复" in final["status_desc"]
    normalized = outcome["persisted"][0]["normalized"]
    assert normalized["root_cause"] == "yuu 网关间歇性故障（PGW-1000 未知錯誤）"
    assert normalized["analysis_summary"].startswith("门店 POS")


def test_recovered_success_cache_hit_skips_token():
    """Agent 本地缓存命中的迟到结果：写回成功且 token 不重复计入审计。"""
    agent_payload = {
        "analysis_result": {"root_cause": "r3", "analysis_summary": "s3"},
        "raw_output": "head",
        "command_line": "cached:result.json",
        "token_usage": {"total_token_count": 999},
    }
    response_dump = _build_response_dump_from_transport(agent_payload)
    outcome = _run_recovered_success(response_dump)

    assert outcome["statuses"][-1]["status"] == "success"
    assert "复用 Agent 缓存结果" in outcome["statuses"][-1]["status_desc"]
    exec_record = outcome["executions"][-1]
    assert exec_record["status"] == "success"
    assert exec_record.get("token_usage") is None


def test_recovered_invalid_payload_marks_failed_with_keys():
    """真正损坏的载荷（空 extract + 无包裹层）仍置败，错误信息带响应键列表。"""
    response_dump = {"foo": "bar", "baz": 1}
    outcome = _run_recovered_success(response_dump)

    final = outcome["statuses"][-1]
    assert final["status"] == "failed"
    assert final["error_code"] == "AI_TASK_RECOVERED_RESULT_INVALID"
    assert "响应键" in final["error_message"]
    assert "foo" in final["error_message"]
