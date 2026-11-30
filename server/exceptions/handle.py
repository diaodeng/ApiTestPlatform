from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.status import HTTP_422_UNPROCESSABLE_ENTITY

from context.request_context import request_id_var
from exceptions.exception import AuthException, PermissionException
from utils.response_util import ResponseUtil


def handle_exception(app: FastAPI):
    """
    全局异常处理
    """
    # 自定义token检验异常
    @app.exception_handler(AuthException)
    async def auth_exception_handler(request: Request, exc: AuthException):
        return ResponseUtil.unauthorized(data=exc.data, msg=exc.message)

    # 自定义权限检验异常
    @app.exception_handler(PermissionException)
    async def permission_exception_handler(request: Request, exc: PermissionException):
        return ResponseUtil.forbidden(data=exc.data, msg=exc.message)

    # 处理其他http请求异常
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        return JSONResponse(
            content=jsonable_encoder({"code": exc.status_code, "msg": exc.detail}),
            status_code=exc.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_exception_handler(
            request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """
        捕捉422报错并进行自定义处理
        :param request:
        :param exc:
        :return:
        """
        x = exc.errors()
        logger.error(exc)
        type_error = ""
        for arg in exc.args:
            for i in arg:
                type_error += f"\n{'.'.join([str(j) for j in i.get('loc', ['body', 'unknown'])[1:]])}"
        return JSONResponse(
            status_code=HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": jsonable_encoder(exc.errors()), "msg": f"参数或数据异常:{type_error}"},
        )

    # 兜底未处理异常：采集到异常事件表后按 Starlette 默认行为返回 500，
    # 响应契约保持不变（不改变前端语义）；采集失败只落日志不影响响应。
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        from modules.monitor.util.exception_capture_util import record_exception_async

        trace_id = str(getattr(request_id_var, "value", None) or "")
        await record_exception_async(exc, module="api", trace_id=trace_id)
        return JSONResponse(
            status_code=500,
            content={"code": 500, "msg": "服务内部错误"},
        )

