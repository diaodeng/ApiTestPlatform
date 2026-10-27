"""定位器索引兜底的全隐藏防御（_all_candidates_invisible）单元测试。

背景：Ant Design 搜索下拉关闭后，搜索框仍留在 DOM 但不可见；此前索引兜底
会把内容敲进隐藏元素——无效动作却报 passed 且硬等满步超时（实测 300s）。
修复：全部候选都"解析到元素但可见数为 0"时不做索引兜底，直接按定位失败抛错。

覆盖（用真实运行现场的 attempts 形态）：
- 全候选可见数为 0 → True（拒绝兜底）；
- 任一候选存在可见元素 → False（维持兜底）；
- 全部候选未解析到元素（attached 超时）→ False（无信息，维持原行为）；
- 候选 rawCount 有值但 visibleCount 缺失（轮询被异常打断）→ False（保守放行）；
- 无任何 rawCount 信息 → False。
"""

import sys
from pathlib import Path

CLIENT_ROOT = Path(__file__).resolve().parents[1]
if str(CLIENT_ROOT) not in sys.path:
    sys.path.insert(0, str(CLIENT_ROOT))

from services.web_test_service import WebTestService  # noqa: E402


def test_all_invisible_rejects_fallback():
    # 真实现场：HNB 促销任务输入步骤（role 11 个、css 4 个，可见全 0）
    attempts = [
        {"locatorType": "role", "rawCount": 11, "visibleCount": 0},
        {"locatorType": "css", "rawCount": 4, "visibleCount": 0, "fallbackIndex": 3},
    ]
    assert WebTestService._all_candidates_invisible(attempts) is True


def test_any_visible_keeps_fallback():
    attempts = [
        {"locatorType": "role", "rawCount": 11, "visibleCount": 2},
        {"locatorType": "css", "rawCount": 4, "visibleCount": 0},
    ]
    assert WebTestService._all_candidates_invisible(attempts) is False


def test_no_resolved_element_keeps_fallback():
    # 元素根本不存在（attached 超时）与全隐藏是两类问题，后者才拦截
    attempts = [
        {"locatorType": "role", "rawCount": 0, "visibleCount": None},
        {"locatorType": "css", "error": "wait_for timeout"},
    ]
    assert WebTestService._all_candidates_invisible(attempts) is False


def test_missing_visible_count_is_conservative():
    # visibleCount 缺失说明该轮统计被异常打断，信息不足时保守放行
    attempts = [{"locatorType": "css", "rawCount": 5, "visibleCount": None}]
    assert WebTestService._all_candidates_invisible(attempts) is False


def test_empty_attempts_is_false():
    assert WebTestService._all_candidates_invisible([]) is False
