import importlib
import pathlib
import sys
import types
import unittest

SERVER_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from module_hrm.entity.vo.case_vo_detail_for_handle import CustomHooksParams, TStep


class _DummyLoguruLogger:
    """替代真实 loguru logger，避免测试导入时触发多进程日志初始化。"""

    def opt(self, *args, **kwargs):
        return self

    def debug(self, *args, **kwargs):
        return None

    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None

    def critical(self, *args, **kwargs):
        return None

    def exception(self, *args, **kwargs):
        return None


def _load_case_run_utils():
    """在导入前注入假的日志模块，避免 Windows 权限环境下的日志副作用。"""
    fake_log_module = types.ModuleType("utils.log_util")
    fake_log_module.logger = _DummyLoguruLogger()
    sys.modules["utils.log_util"] = fake_log_module
    sys.modules.pop("module_hrm.utils.CaseRunLogHandle", None)
    sys.modules.pop("module_hrm.utils.case_run_utils", None)
    return importlib.import_module("module_hrm.utils.case_run_utils")


class ExecPythonAssertAstTests(unittest.TestCase):
    """覆盖自定义 Python hook 中用户 assert 的执行行为。

    历史背景：本文件最初验证 exec_python 内的 AST 断言改写能力——把用户
    `assert` 改写为可拆解 and/or/not 子项、产出结构化 error_events 的版本。
    2026-04-29 提交 8573898a（异常统计优化）起，业务侧注释掉了
    `_transform_python_assert_source` 的调用（case_run_utils.exec_python 内），
    用户 assert 回归 Python 原生语义：失败时抛出空消息的 AssertionError，
    error_events 与断言成功日志均不再产出。当前用例断言的就是这一现行行为；
    若未来恢复 AST 改写，应同步还原本文件的细粒度断言。
    """

    @classmethod
    def setUpClass(cls):
        """统一加载被测模块，避免每个用例重复处理导入隔离。"""
        cls.case_run_utils = _load_case_run_utils()

    def _build_apt(self):
        """构造执行自定义 hook 所需的最小上下文。"""
        return CustomHooksParams(data=TStep(name="ast-step", step_id="step-1"))

    def test_and_reports_failed_compare_child(self):
        """and 表达式失败时，应抛出 AssertionError 并标记失败。"""
        apt = self._build_apt()

        with self.assertRaises(AssertionError) as ctx:
            self.case_run_utils.exec_python(
                """
a = 1
b = 2
assert a == 1 and b == 3
                """,
                apt,
            )

        # 原生 assert 不携带拆解消息，错误消息为空
        self.assertEqual("", str(ctx.exception))
        self.assertTrue(apt.failed)
        self.assertEqual([], list(apt.error_events))

    def test_or_returns_last_failure_when_all_children_fail(self):
        """or 全部失败时，应抛出 AssertionError 并标记失败。"""
        apt = self._build_apt()

        with self.assertRaises(AssertionError) as ctx:
            self.case_run_utils.exec_python(
                """
flag = False
count = 1
assert flag or count == 2
                """,
                apt,
            )

        self.assertEqual("", str(ctx.exception))
        self.assertTrue(apt.failed)
        self.assertEqual([], list(apt.error_events))

    def test_not_condition_reports_operand_truthy_state(self):
        """not 条件失败时，应抛出 AssertionError 并标记失败。"""
        apt = self._build_apt()

        with self.assertRaises(AssertionError) as ctx:
            self.case_run_utils.exec_python(
                """
items = [1]
assert not items
                """,
                apt,
            )

        self.assertEqual("", str(ctx.exception))
        self.assertTrue(apt.failed)
        self.assertEqual([], list(apt.error_events))

    def test_not_compare_reports_nested_expression(self):
        """not(compare) 失败时，应抛出 AssertionError 并标记失败。"""
        apt = self._build_apt()

        with self.assertRaises(AssertionError) as ctx:
            self.case_run_utils.exec_python(
                """
a = 1
b = 1
assert not (a == b)
                """,
                apt,
            )

        self.assertEqual("", str(ctx.exception))
        self.assertTrue(apt.failed)
        self.assertEqual([], list(apt.error_events))

    def test_or_keeps_short_circuit_semantics(self):
        """or 成功短路时，后续子表达式不应被执行，整体执行应成功。"""
        apt = self._build_apt()

        self.case_run_utils.exec_python(
            """
calls = []

def boom():
    calls.append("boom")
    return False

assert True or boom()
assert calls == []
            """,
            apt,
        )

        self.assertFalse(apt.failed)
        self.assertEqual([], list(apt.error_events))


if __name__ == "__main__":
    unittest.main()
