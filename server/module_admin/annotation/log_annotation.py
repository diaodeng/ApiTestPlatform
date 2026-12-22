import inspect
import json
import os
import time
from datetime import datetime
from functools import wraps

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, ORJSONResponse, UJSONResponse
from user_agents import parse

from config.database import loop_bound_session_factory
from module_admin.entity.vo.log_vo import LogininforModel, OperLogModel
from module_admin.service.global_config_service import GlobalConfigService
from module_admin.service.log_service import LoginLogService, OperationLogService
from module_admin.service.login_service import LoginService
from utils.log_util import logger

IP_LOCATION_CACHE_TTL_SECONDS = 60 * 60
# 缓存条目数上限：超过后触发一次全表过期清理，仍超限时按写入时间淘汰最旧条目。
IP_LOCATION_CACHE_MAX_ENTRIES = 2048
_ip_location_cache: dict[str, tuple[float, str]] = {}


def _prune_ip_location_cache(current_timestamp: float) -> None:
    """
    清理 IP 归属地缓存：先删除已过期的条目，数量仍超上限时按过期时间淘汰最旧条目。

    原实现只做读取时 TTL 校验，过期条目从不删除，公网访问源 IP 持续变化时缓存无界增长。

    :param current_timestamp: 当前时间戳（秒）
    :return: 无
    """
    if not _ip_location_cache:
        return
    expired_keys = [key for key, item in _ip_location_cache.items() if item[0] <= current_timestamp]
    for key in expired_keys:
        _ip_location_cache.pop(key, None)
    while len(_ip_location_cache) > IP_LOCATION_CACHE_MAX_ENTRIES:
        oldest_key = min(_ip_location_cache.items(), key=lambda item: item[1][0])[0]
        _ip_location_cache.pop(oldest_key, None)


def log_decorator(title: str, business_type: int, log_type: str | None = "operation"):
    """
    日志装饰器
    :param log_type: 日志类型（login表示登录日志，为空表示为操作日志）
    :param title: 当前日志装饰器装饰的模块标题
    :param business_type: 业务类型（0其它 1新增 2修改 3删除 4授权 5导出 6导入 7强退 8生成代码 9清空数据）
    :return:
    """

    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            # 获取被装饰函数的文件路径
            file_path = inspect.getfile(func)
            # 获取项目根路径
            project_root = os.getcwd()
            # 处理文件路径，去除项目根路径部分
            relative_path = os.path.relpath(file_path, start=project_root)[0:-2].replace("\\", ".")
            # 获取当前被装饰函数所在路径
            func_path = f"{relative_path}{func.__name__}()"
            # 获取上下文信息
            request: Request = kwargs.get("request")
            token = request.headers.get("Authorization")
            request_method = request.method
            operator_type = 0
            user_agent = request.headers.get("User-Agent")
            if "Windows" in user_agent or "Macintosh" in user_agent or "Linux" in user_agent:
                operator_type = 1
            if "Mobile" in user_agent or "Android" in user_agent or "iPhone" in user_agent:
                operator_type = 2
            # 获取请求的url
            oper_url = request.url.path
            # 获取请求的ip及ip归属区域
            oper_ip = request.headers.get("X-Forwarded-For")
            if oper_ip:
                oper_ip = oper_ip.split(",")[0].strip()
            elif request.client:
                oper_ip = request.client.host
            oper_location = "内网IP"
            # IP 归属地查询开关读全局系统配置（sys_config 缓存优先，未配置回退 env）
            if await GlobalConfigService.is_ip_location_query_enabled(request.app.state.redis):
                oper_location = await get_ip_location(oper_ip)
            # 根据不同的请求类型使用不同的方法获取请求参数
            content_type = request.headers.get("Content-Type")
            if content_type and (
                "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type
            ):
                payload = await request.form()
                oper_param = "\n".join([f"{key}: {value}" for key, value in payload.items()])
            else:
                payload = await request.body()
                # 通过 request.path_params 直接访问路径参数
                path_params = request.path_params
                oper_param = {}
                if payload:
                    oper_param.update(json.loads(str(payload, "utf-8")))
                if path_params:
                    oper_param.update(path_params)
                oper_param = json.dumps(oper_param, ensure_ascii=False)
            # 日志表请求参数字段长度最大为2000，因此在此处判断长度
            if len(oper_param) > 2000:
                oper_param = "请求参数过长"

            # 获取操作时间
            oper_time = datetime.now()
            # 此处在登录之前向原始函数传递一些登录信息，用于监测在线用户的相关信息
            login_log = {}
            if log_type == "login":
                user_agent_info = parse(user_agent)
                browser = f"{user_agent_info.browser.family}"
                system_os = f"{user_agent_info.os.family}"
                if user_agent_info.browser.version != ():
                    browser += f" {user_agent_info.browser.version[0]}"
                if user_agent_info.os.version != ():
                    system_os += f" {user_agent_info.os.version[0]}"
                login_log = {
                    "ipaddr": oper_ip,
                    "loginLocation": oper_location,
                    "browser": browser,
                    "os": system_os,
                    "loginTime": oper_time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                # 账号登录端点的 form_data 上有 login_info 属性（在线用户监测用）；
                # 三方登录等其余 login 类型端点没有 form_data 参数（body 模型名不同），跳过注入不阻断登录
                form_data = kwargs.get("form_data")
                if form_data is not None and hasattr(form_data, "login_info"):
                    form_data.login_info = login_log
            # 调用原始函数
            result = func(*args, **kwargs)
            if inspect.isawaitable(result):
                result = await result
            # 获取请求耗时
            cost_time = float(time.time() - start_time) * 100            # 判断请求是否来自api文档
            request_from_swagger = (
                request.headers.get("referer").endswith("docs") if request.headers.get("referer") else False
            )
            request_from_redoc = (
                request.headers.get("referer").endswith("redoc") if request.headers.get("referer") else False
            )
            # 根据响应结果的类型使用不同的方法获取响应结果参数
            if (
                isinstance(result, JSONResponse)
                or isinstance(result, ORJSONResponse)
                or isinstance(result, UJSONResponse)
            ):
                result_dict = json.loads(str(result.body, "utf-8"))
            else:
                if request_from_swagger or request_from_redoc:
                    result_dict = {}
                else:
                    if result.status_code == 200:
                        result_dict = {"code": result.status_code, "message": "获取成功"}
                    else:
                        result_dict = {"code": result.status_code, "message": "获取失败"}
            json_result = json.dumps(result_dict, ensure_ascii=False)
            # 根据响应结果获取响应状态及异常信息
            status = 1
            error_msg = ""
            if result_dict.get("code") == 200:
                status = 0
            else:
                error_msg = result_dict.get("msg")
            # 根据日志类型向对应的日志表插入数据。
            # 注意：此处不能借用路由注入的 query_db——未异步化域（module_hrm 等）注入的是
            # 同步 Session，而 get_current_user 鉴权链只接受 AsyncSession，历史上
            # 传入同步会话导致 ChunkedIteratorResult await 崩溃、操作日志记录失败并把
            # 原本正常的响应拖成 500。这里统一自开独立短会话，与请求会话解耦；
            # 日志记录失败只告警不抛出，绝不影响业务响应。
            if log_type == "login":
                # 登录请求来自于api文档时不记录登录日志，其余情况则记录
                if request_from_swagger or request_from_redoc:
                    pass
                else:
                    # 账号登录端点的 form_data 有 username 属性；三方登录端点没有 form_data
                    # （body 模型名不同），跳过登录日志记录不阻断登录响应
                    user = kwargs.get("form_data")
                    if user is not None and hasattr(user, "username"):
                        login_log["loginTime"] = oper_time
                        login_log["userName"] = user.username
                        login_log["status"] = str(status)
                        login_log["msg"] = result_dict.get("msg")

                        await _record_login_log(LogininforModel(**login_log))
            else:
                await _record_operation_log(
                    request=request,
                    token=token,
                    title=title,
                    business_type=business_type,
                    func_path=func_path,
                    request_method=request_method,
                    operator_type=operator_type,
                    oper_url=oper_url,
                    oper_ip=oper_ip,
                    oper_location=oper_location,
                    oper_param=oper_param,
                    json_result=json_result,
                    status=status,
                    error_msg=error_msg,
                    oper_time=oper_time,
                    cost_time=cost_time,
                )

            return result

        return wrapper

    return decorator


async def _record_login_log(page_object: LogininforModel) -> None:
    """
    记录登录日志：自开独立异步短会话落库，失败只告警不阻断登录响应。
    独立会话走循环感知工厂：请求所在循环不固定，按当前循环自动选池。
    :param page_object: 登录日志数据
    :return: 无
    """
    try:
        async with loop_bound_session_factory()() as session:
            await LoginLogService.add_login_log_services(session, page_object)
    except Exception as exc:
        logger.warning(f"登录日志记录失败（不影响登录响应）: userName={page_object.user_name}, error={exc}")


async def _record_operation_log(
    *,
    request: Request,
    token: str,
    title: str,
    business_type: int,
    func_path: str,
    request_method: str,
    operator_type: int,
    oper_url: str,
    oper_ip: str,
    oper_location: str,
    oper_param: str,
    json_result: str,
    status: int,
    error_msg: str,
    oper_time: datetime,
    cost_time: float,
) -> None:
    """
    记录操作日志：自开独立异步短会话完成鉴权与落库，失败只告警不阻断业务响应。

    历史缺陷：装饰器借用路由注入的 query_db——未异步化域（module_hrm 等）注入同步
    Session，而 get_current_user 鉴权链只接受 AsyncSession，导致
    "ChunkedIteratorResult can't be used in 'await' expression" 崩溃，
    操作日志丢失且把业务响应拖成 500。
    :param request: 当前请求对象（鉴权需要解析 API Key 请求头）
    :param token: Authorization 请求头原始值
    :param title: 日志标题
    :param business_type: 业务类型编码
    :param func_path: 被装饰函数路径
    :param request_method: 请求方法
    :param operator_type: 客户端类型
    :param oper_url: 请求地址
    :param oper_ip: 操作 IP
    :param oper_location: IP 归属地
    :param oper_param: 请求参数（已截断）
    :param json_result: 响应结果摘要
    :param status: 操作状态（0成功 1失败）
    :param error_msg: 错误信息
    :param oper_time: 操作时间
    :param cost_time: 请求耗时（毫秒）
    :return: 无
    """
    try:
        async with loop_bound_session_factory()() as session:
            current_user = await LoginService.get_current_user(request, token, session)
            operation_log = OperLogModel(
                title=title,
                businessType=business_type,
                method=func_path,
                requestMethod=request_method,
                operatorType=operator_type,
                operName=current_user.user.user_name,
                deptName=current_user.user.dept.dept_name if current_user.user.dept else None,
                operUrl=oper_url,
                operIp=oper_ip,
                operLocation=oper_location,
                operParam=oper_param,
                jsonResult=json_result,
                status=status,
                errorMsg=error_msg,
                operTime=oper_time,
                costTime=int(cost_time),
            )
            await OperationLogService.add_operation_log_services(session, operation_log)
    except Exception as exc:
        logger.warning(
            f"操作日志记录失败（不影响业务响应）: title={title}, url={oper_url}, status={status}, error={exc}"
        )


async def get_ip_location(oper_ip: str | None):
    """
    查询ip归属区域
    :param oper_ip: 需要查询的ip
    :return: ip归属区域
    """
    normalized_ip = (oper_ip or "").strip()
    if not normalized_ip:
        return "未知"
    if normalized_ip in {"127.0.0.1", "localhost", "::1"}:
        return "内网IP"

    current_timestamp = time.time()
    cached_location = _ip_location_cache.get(normalized_ip)
    if cached_location and cached_location[0] > current_timestamp:
        return cached_location[1]

    oper_location = "内网IP"
    try:
        oper_location = "未知"
        async with httpx.AsyncClient() as client:
            ip_result = await client.get(f"https://qifu-api.baidubce.com/ip/geo/v1/district?ip={normalized_ip}")
        if ip_result.status_code == 200:
            data = ip_result.json().get("data") or {}
            prov = data.get("prov")
            city = data.get("city")
            if prov or city:
                oper_location = f"{prov}-{city}"
    except Exception as e:
        oper_location = "未知"
        print(e)

    _ip_location_cache[normalized_ip] = (
        current_timestamp + IP_LOCATION_CACHE_TTL_SECONDS,
        oper_location,
    )
    # 写入后清理过期/超限条目，保证缓存长期有界。
    _prune_ip_location_cache(current_timestamp)
    return oper_location
