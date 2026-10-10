"""未转义双引号 JSON 修复兜底的回归测试。

背景：工单 INC00001904725（task_2045268316707840，prod 环境）AI 分析中，
deepseek-v4-flash 模型在 root_cause 字符串值里输出了未转义英文双引号
（"停留在"恢复中"（Pending）状态"），导致 result.json 解析失败，
整个有效分析结果被丢弃（AI_WORKER_RESULT_UNPARSEABLE）。

工单 INC00002098632（task_2059428150627328，prod 环境）：Worker 因上游 429
限流失败后，客户端对 1.8MB JSONL 事件流做回溯修复扫描，递归深度超过
Python 上限抛 RecursionError，真实失败原因被外层兜底覆盖为
"maximum recursion depth exceeded"。
"""

import json

from services.ticket_ai_analysis_service import TicketAiAnalysisService


def test_extract_json_repairs_unescaped_quote_inside_string_value():
    """字符串值内部的未转义引号（后跟中文/非结构字符）应被转义后正常解析。"""
    text = '```json\n{\n  "root_cause": "交易停留在"恢复中"（Pending）状态，非代码缺陷。",\n  "confidence": 0.9\n}\n```'

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is not None
    assert payload["root_cause"] == '交易停留在"恢复中"（Pending）状态，非代码缺陷。'
    assert payload["confidence"] == 0.9


def test_extract_json_repairs_quotes_from_plain_text_without_fence():
    """无代码块围栏的纯文本 JSON 也应走同样的修复兜底。"""
    text = '{"analysis_summary": "用户说"支付页返回后小票无明细"，经复核属实。"}'

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is not None
    assert payload["analysis_summary"] == '用户说"支付页返回后小票无明细"，经复核属实。'


def test_extract_json_keeps_normal_json_untouched():
    """合法 JSON（含已转义引号）不应被修复逻辑改写。"""
    text = json.dumps(
        {
            "root_cause": "引号\"已转义，行尾换行\n正常",
            "evidence": ["a", "b"],
        },
        ensure_ascii=False,
    )

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is not None
    assert payload["root_cause"] == '引号"已转义，行尾换行\n正常'
    assert payload["evidence"] == ["a", "b"]


def test_extract_json_does_not_break_real_close_quotes():
    """真实的键/值结束引号（后跟 , } ] :）不应被误转义。"""
    text = '{"a": "值一"，说明", "b": {"c": "值二"}, "d": ["e", "f"]}'

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is not None
    assert payload["a"] == '值一"，说明'
    assert payload["b"] == {"c": "值二"}
    assert payload["d"] == ["e", "f"]


def test_extract_json_returns_none_when_repair_cannot_fix():
    """无法修复的损坏文本应保持返回 None，不抛异常。"""
    text = '{"root_cause": "缺失结束引号， Broken'

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is None


def _build_deep_ambiguity_text(ambiguity_count: int) -> str:
    """
    构造连续 ambiguity_count 个二义引号的长文本。

    形态：一个值字符串内连续出现 N 处 "键": 形态（引号后跟冒号在值内是
    确定分支，不消耗递归深度），再跟 N 处 引号后跟逗号 的二义点，每处
    二义点在回溯时沿当前路径消耗一层栈帧。
    """
    parts = ['{"log": "']
    for i in range(ambiguity_count):
        # 值内嵌套 JSON 片段：quote+冒号（确定转义）+ quote+逗号（二义点）
        parts.append(f'"field_{i}": "v_{i}", ')
    parts.append('tail"}')
    return "".join(parts)


def test_extract_json_deeply_nested_ambiguity_returns_none_without_recursion_error():
    """
    超长文本中二义引号数量超过递归护栏时应安全返回 None。

    生产场景 INC00002098632：Worker 失败后解析 1.8MB stdout 时
    RecursionError 爆栈，真实 429 失败原因被覆盖。修复后回溯深度受
    _MAX_RECURSION_DEPTH 护栏约束，超限放弃修复（返回 None）而不是爆栈。
    """
    import sys

    from utils.json_repair import _MAX_RECURSION_DEPTH

    # 二义点数量远超递归护栏；若护栏失效，dfs 深度会突破 Python 递归上限。
    text = _build_deep_ambiguity_text(_MAX_RECURSION_DEPTH * 3)
    assert len(text) > sys.getrecursionlimit() // 10  # 确认文本量级足够大

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is None  # 护栏放弃修复，保持失败语义，不抛 RecursionError


def test_extract_json_normal_small_text_still_repairable_after_depth_guard():
    """护栏不应影响正常量级（KB 级）损坏 JSON 的修复能力。"""
    text = '```json\n{"root_cause": "请求体 {"yuuId": "934xxx"} 原样嵌入导致非法", "confidence": 0.8}\n```'

    payload = TicketAiAnalysisService._extract_json_from_text(text)

    assert payload is not None
    assert payload["confidence"] == 0.8
    assert "yuuId" in payload["root_cause"]
