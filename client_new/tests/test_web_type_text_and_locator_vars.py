"""
type_text 动作与定位器变量插值的单元测试。

覆盖：
1. _build_locator 支持 css 选择器中的运行时变量（通过 _resolve_locator 整链验证太重，
   这里直接验证插值函数与 _resolve_locator 的入参预处理）；实际用 FakePage 验证
   css 选择器带 ${var} 被替换后再交给 Playwright。
2. type_text 动作调用 locator.press_sequentially 且文本取 text/value 参数。
"""

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from services.web_test_service import (
    WebTestService,
    _interpolate_runtime_value,
    _resolve_runtime_variables,
)


class FakeLocator:
    """记录调用的假 Locator。"""

    def __init__(self, selector: str):
        self.selector = selector
        self.calls: list[tuple] = []

    async def press(self, key, timeout=None):
        self.calls.append(("press", key, timeout))

    async def press_sequentially(self, text, timeout=None):
        self.calls.append(("press_sequentially", text, timeout))


class FakePage:
    """记录 css 选择器的假 Page。"""

    def __init__(self):
        self.selectors: list[str] = []

    def locator(self, selector: str):
        self.selectors.append(selector)
        return FakeLocator(selector)


class InterpolateVariableTest(unittest.TestCase):
    """变量插值基础行为（已有能力，回归确认覆盖嵌套结构）。"""

    def test_interpolate_dict_nested(self):
        value = {"selector": 'li.active-result:has-text("${storeId}")', "nth": 0}
        result = _interpolate_runtime_value(value, {"storeId": "7581"})
        self.assertEqual(result["selector"], 'li.active-result:has-text("7581")')

    def test_interpolate_missing_var_kept(self):
        self.assertEqual(
            _interpolate_runtime_value("x-${missing}-y", {}), "x-${missing}-y"
        )

    def test_resolve_runtime_variables_sources(self):
        vars_ = _resolve_runtime_variables(
            {"variables": {"a": "1"}, "runtimeVariables": {"b": "2"}}
        )
        self.assertEqual(vars_, {"a": "1", "b": "2"})


class LocatorInterpolationTest(unittest.TestCase):
    """定位器插值：_resolve_locator 构建前对 locatorValue 做变量替换。"""

    def test_css_locator_interpolated(self):
        page = FakePage()
        step = {
            "actionType": "click",
            "targetSnapshot": {
                "elementText": "",
                "locators": [
                    {
                        "locatorType": "css",
                        "locatorValue": {
                            "selector": 'li.active-result:has-text("${storeId}")'
                        },
                    }
                ],
            },
        }
        # 索引收敛会 probe 元素存在，FakeLocator 无 count/wait_for —— 只验证到构建前的
        # 选择器替换行为：直接调用 _build_locator，传插值后的 locator_value。
        variables = _resolve_runtime_variables({"variables": {"storeId": "7581"}})
        snapshot = _interpolate_runtime_value(step["targetSnapshot"], variables)
        locator_value = snapshot["locators"][0]["locatorValue"]
        built = WebTestService._build_locator(page, "css", locator_value)
        self.assertEqual(built.selector, 'li.active-result:has-text("7581")')

    def test_css_locator_no_variables_untouched(self):
        page = FakePage()
        selector = "ul.chosen-choices > li.search-field > input.default"
        built = WebTestService._build_locator(
            page, "css", {"selector": selector}
        )
        self.assertEqual(built.selector, selector)


class TypeTextActionTest(unittest.TestCase):
    """type_text 动作分发行为。"""

    def _run_action(self, action_type: str, params: dict, page: FakePage):
        locator = page.locator("input.default")

        async def scenario():
            await WebTestService._execute_action(
                page, locator, action_type, params, timeout_ms=1000
            )

        asyncio.run(scenario())
        return locator

    def test_type_text_presses_sequentially(self):
        page = FakePage()
        locator = self._run_action("type_text", {"text": "7581"}, page)
        self.assertEqual(locator.calls, [("press_sequentially", "7581", 1000)])

    def test_type_text_supports_value_alias(self):
        page = FakePage()
        locator = self._run_action("type_text", {"value": "abc"}, page)
        self.assertEqual(locator.calls, [("press_sequentially", "abc", 1000)])

    def test_type_text_empty_raises(self):
        page = FakePage()
        with self.assertRaises(RuntimeError):
            self._run_action("type_text", {"text": ""}, page)


if __name__ == "__main__":
    unittest.main()
