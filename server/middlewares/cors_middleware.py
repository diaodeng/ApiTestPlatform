import json
import re
import time

from fastapi import FastAPI
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from config.env import AppConfig, RedisInitKeyConfig
from context.request_context import generate_trace_id, trace_context
from module_admin.entity.vo.global_config_vo import GlobalConfigKey

# 进程内 CORS 配置缓存时长（秒）：保存配置写入 Redis 后，各 worker 最长该时长内收敛生效
CORS_CONFIG_CACHE_TTL_SECONDS = 30
# 预检响应的 Access-Control-Max-Age（秒）：浏览器缓存预检结果，减少 OPTIONS 次数
CORS_PREFLIGHT_MAX_AGE = '600'


class DynamicCorsMiddleware(BaseHTTPMiddleware):
    """
    动态 CORS 中间件：支持在「系统管理-系统配置」页面可视化维护跨域配置并热生效。

    背景：Starlette CORSMiddleware 的 allow_origins 在应用启动时固定，
    无法支撑"配置页修改后立即生效"；本中间件按请求动态判定来源是否放行。

    配置来源优先级：
    1. Redis 缓存 sys.global.corsOrigins（JSON 数组）/ sys.global.corsOriginRegex（正则）；
    2. 未配置时回退环境变量 APP_ORIGINS / APP_ORIGIN_REGEX（启动时快照）；
    3. Redis 异常时同样回退环境快照，保证跨域行为不因缓存故障而失效。

    行为对齐 Starlette CORSMiddleware（allow_credentials=true、methods/headers 全放行）：
    - 无 Origin 头的请求（同源、服务端调用）直接放行；
    - 预检 OPTIONS（带 Access-Control-Request-Method）：命中配置回 204 + 预检头；
      未命中回 400（与 CORSMiddleware 的拒绝口径一致）；
    - 实际请求：命中则附加 Access-Control-Allow-Origin 等响应头后放行，未命中不附加
      （浏览器自行拦截响应）。
    """

    def __init__(self, app: FastAPI):
        super().__init__(app)
        # 启动时环境快照：Redis 未配置/不可用时的兜底口径
        try:
            env_origins = json.loads(AppConfig.app_origins) if AppConfig.app_origins else []
        except Exception:
            env_origins = []
        self.env_origins = [str(item) for item in env_origins if str(item)]
        self.env_regex = (AppConfig.app_origin_regex or '').strip()
        # 进程内配置缓存：(None, 0) 表示尚未加载
        self._cached_origins = None
        self._cached_regex = None
        self._cached_at = 0.0

    async def _load_cors_config(self, request):
        """
        读取当前生效的跨域配置（进程内 30 秒缓存）。
        :param request: 请求对象（用于访问 app.state.redis）
        :return: (origins 列表, 来源正则字符串，可能为空串)
        """
        now = time.monotonic()
        if self._cached_origins is not None and now - self._cached_at < CORS_CONFIG_CACHE_TTL_SECONDS:
            return self._cached_origins, self._cached_regex

        origins, regex = self.env_origins, self.env_regex
        try:
            redis = request.app.state.redis
            prefix = f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:"
            raw_origins = await redis.get(f"{prefix}{GlobalConfigKey.CORS_ORIGINS}")
            if raw_origins is not None and str(raw_origins).strip():
                parsed = json.loads(str(raw_origins))
                if isinstance(parsed, list):
                    cleaned = [str(item).strip() for item in parsed if str(item).strip()]
                    if cleaned:
                        origins = cleaned
            raw_regex = await redis.get(f"{prefix}{GlobalConfigKey.CORS_ORIGIN_REGEX}")
            if raw_regex is not None:
                regex = str(raw_regex).strip()
        except Exception as e:
            # Redis 不可用/键异常：沿用环境快照，不影响请求主流程
            logger.warning(f'读取动态 CORS 配置失败，回退环境变量口径：{e}')

        if regex:
            try:
                re.compile(regex)
            except re.error as e:
                # 配置页已校验，此处防御历史脏数据：非法正则回退环境快照
                logger.warning(f'动态 CORS 来源正则无法编译（{e}），回退环境变量口径')
                regex = self.env_regex

        self._cached_origins = origins
        self._cached_regex = regex
        self._cached_at = now
        return origins, regex

    async def _is_origin_allowed(self, request, origin: str) -> bool:
        """
        判定请求来源是否放行：白名单精确匹配或来源正则 fullmatch。
        :param request: 请求对象
        :param origin: 请求 Origin 头
        :return: 是否放行
        """
        origins, regex = await self._load_cors_config(request)
        if origin in origins:
            return True
        if regex:
            try:
                return re.fullmatch(regex, origin) is not None
            except re.error:
                return False
        return False

    async def dispatch(self, request, call_next):
        origin = request.headers.get('origin')
        # 无 Origin（同源请求、服务端/工具调用）不走跨域逻辑
        if not origin:
            return await call_next(request)

        allowed = await self._is_origin_allowed(request, origin)
        # Vary: Origin：响应内容随 Origin 变化，禁止中间缓存按单一来源缓存
        cors_headers = {
            'Access-Control-Allow-Credentials': 'true',
            'Vary': 'Origin',
        }
        if allowed:
            cors_headers['Access-Control-Allow-Origin'] = origin

        # 预检请求：短路返回，不进入业务路由
        if request.method == 'OPTIONS' and request.headers.get('access-control-request-method'):
            if not allowed:
                return Response(status_code=400, headers=cors_headers)
            # allow_headers/methods 回显请求值而非字面 *：
            # 通配符 * 与 allow_credentials=true 组合时浏览器规范不认，回显是可靠口径
            preflight_headers = {
                **cors_headers,
                'Access-Control-Allow-Methods': request.headers.get('access-control-request-method') or '*',
                'Access-Control-Allow-Headers': request.headers.get('access-control-request-headers') or '*',
                'Access-Control-Max-Age': CORS_PREFLIGHT_MAX_AGE,
            }
            return Response(status_code=204, headers=preflight_headers)

        response = await call_next(request)
        for header_name, header_value in cors_headers.items():
            response.headers[header_name] = header_value
        return response


def add_cors_middleware(app: FastAPI):
    """注册动态跨域中间件（配置可在「系统管理-系统配置」页面热维护）。"""
    app.add_middleware(DynamicCorsMiddleware)


def register_request_log_middleware(app: FastAPI):

    @app.middleware("http")
    async def request_log(request, call_next):

        request_id = generate_trace_id()
        with trace_context(request_id) as trace_id:
            start_time = time.perf_counter()

            response = None

            try:
                response = await call_next(request)
                return response

            except Exception:
                logger.exception(f"[{trace_id}] {request.method} {request.url.path} 请求异常")
                raise

            finally:
                process_time = (time.perf_counter() - start_time) * 1000

                status_code = response.status_code if response else 500

                log_msg = f"[{trace_id}] [{status_code}] {request.method} {request.url.path} {process_time:.2f}ms"

                if process_time > 1000:
                    logger.warning(log_msg)
                else:
                    logger.debug(log_msg)

                if response:
                    response.headers["X-Request-Id"] = trace_id
                    response.headers["X-Process-Time"] = f"{process_time:.2f}ms"
