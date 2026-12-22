"""
log_decorator 操作日志记录会话隔离测试：
- 装饰器记录操作日志须使用独立 AsyncSession，不借用路由注入的同步 Session；
- 操作日志记录失败（鉴权失败/落库异常）只告警，不影响业务响应。
"""

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Request

import module_admin.service.menu_sync_service  # noqa: F401  # 规避 log_annotation 与登录服务循环导入
from module_admin.annotation.log_annotation import _record_operation_log


def _make_request():
    """构造最小 Request 桩：仅装饰器鉴权用到的属性。"""
    request = MagicMock(spec=Request)
    request.headers = {"Authorization": "Bearer test-token"}
    request.url.path = "/prod-api/hrm/runner/test"
    return request


def test_record_operation_log_uses_independent_async_session():
    """操作日志记录应自开独立 AsyncSession，不接收路由注入的同步会话。"""
    captured_sessions = []

    class FakeSession:
        """会话工厂上下文桩，捕获实际传入鉴权与落库的会话。"""

        async def __aenter__(self):
            session = MagicMock()
            captured_sessions.append(session)
            return session

        async def __aexit__(self, *args):
            return False

    with (
        patch("module_admin.annotation.log_annotation.loop_bound_session_factory", return_value=FakeSession),
        patch(
            "module_admin.annotation.log_annotation.LoginService.get_current_user",
            new_callable=AsyncMock,
        ) as auth_mock,
        patch(
            "module_admin.annotation.log_annotation.OperationLogService.add_operation_log_services",
            new_callable=AsyncMock,
        ) as add_mock,
    ):
        # current_user 桩须带真实 str 属性（OperLogModel Pydantic 校验拒收 MagicMock）
        current_user = MagicMock()
        current_user.user.user_name = "yoyo"
        current_user.user.dept.dept_name = "促销组"
        auth_mock.return_value = current_user

        import asyncio

        asyncio.run(
            _record_operation_log(
                request=_make_request(),
                token="Bearer test-token",
                title="运行用例",
                business_type=0,
                func_path="module_hrm.controller.runner_controler.run_test()",
                request_method="POST",
                operator_type=1,
                oper_url="/prod-api/hrm/runner/test",
                oper_ip="127.0.0.1",
                oper_location="内网IP",
                oper_param="{}",
                json_result='{"code": 200}',
                status=0,
                error_msg="",
                oper_time=None,
                cost_time=100.0,
            )
        )

    # 鉴权与落库各收到同一个独立异步会话桩，且不是调用方传入的会话
    assert len(captured_sessions) == 1
    assert auth_mock.call_args.args[2] is captured_sessions[0]
    assert add_mock.call_args.args[0] is captured_sessions[0]


def test_record_operation_log_failure_does_not_raise():
    """鉴权或落库抛异常时只告警，不得向调用方（装饰器）传播异常。"""
    with (
        patch("module_admin.annotation.log_annotation.loop_bound_session_factory", MagicMock(return_value=MagicMock())),
        patch(
            "module_admin.annotation.log_annotation.LoginService.get_current_user",
            new_callable=AsyncMock,
            side_effect=TypeError("object ChunkedIteratorResult can't be used in 'await' expression"),
        ),
    ):
        import asyncio

        # 不抛异常即通过：鉴权链崩溃（历史缺陷场景）被兜底吞掉
        asyncio.run(
            _record_operation_log(
                request=_make_request(),
                token="Bearer test-token",
                title="运行用例",
                business_type=0,
                func_path="module_hrm.controller.runner_controler.run_test()",
                request_method="POST",
                operator_type=1,
                oper_url="/prod-api/hrm/runner/test",
                oper_ip="127.0.0.1",
                oper_location="内网IP",
                oper_param="{}",
                json_result='{"code": 500}',
                status=1,
                error_msg="执行失败",
                oper_time=None,
                cost_time=100.0,
            )
        )
