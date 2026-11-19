import base64
import re
from urllib.parse import urlparse

import httpx

from modules.credential.service.credential_resolve_service import CredentialResolveService
from utils.log_util import logger

# 连接/读取超时（秒）：Jenkins API 都是轻量 JSON 与文本，读取超时不给太长，
# 构建触发后的队列轮询在调用方用小间隔多次请求，避免单请求长挂。
JENKINS_CONNECT_TIMEOUT = 10.0
JENKINS_READ_TIMEOUT = 30.0

# 匹配常见 ANSI/终端转义序列：CSI 序列（颜色、光标）、OSC 序列、以及 Jenkins
# ansicolor 插件输出中内嵌压缩内容的自定义 ha:////... 转义（Base64 压缩的 ANSI 帧）。
ANSI_ESCAPE_PATTERN = re.compile(
    r"\x1b\[[0-9;?]*[A-Za-z]"      # CSI 序列：\x1b[...字母
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC 序列：\x1b]... BEL 或 ST
    r"|\x1b[()][0-9A-Za-z]"        # 字符集选择
    r"|\x1b[@-Z\\-]"               # 其余单字符转义
    r"|ha:////[A-Za-z0-9+/=]+"     # ansicolor 压缩帧前缀 + Base64 内容
)

# 单次日志响应的字符上限：超限时截断并标记 truncated，防止超大构建日志拖垮
# 移动端渲染与服务端内存（与工单日志搜索的内存保护同一思路）。
CONSOLE_CHUNK_CHAR_LIMIT = 120_000


class JenkinsClientError(Exception):
    """Jenkins 客户端统一异常：对外仅暴露安全化的错误消息，不泄露凭证与内部堆栈。"""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class JenkinsClientService:
    """Jenkins HTTP 客户端：负责认证注入、请求执行、响应规整与 ANSI 清洗。

    边界：本服务只封装「对 Jenkins 的单次 HTTP 调用」；队列轮询、参数解析、
    审计等业务编排在上层 service（job/build/console）中完成。
    """

    @classmethod
    def get_auth_headers(cls, secret: dict) -> dict[str, str]:
        """从凭证敏感快照构造 Basic Authorization 头。

        兼容两类敏感字段命名：username+password（basic_auth 主字段）与
        username+token（API Token 场景别名）。值为空时抛错，绝不发送匿名请求。
        """
        username = str(secret.get("username") or "").strip()
        password = str(secret.get("password") or secret.get("token") or "")
        if not username or not password:
            raise JenkinsClientError("Jenkins 凭证缺少用户名或 Token，请检查凭证绑定配置")
        raw = f"{username}:{password}".encode()
        return {"Authorization": f"Basic {base64.b64encode(raw).decode('ascii')}"}

    @classmethod
    async def resolve_auth_headers(cls, db, binding_id: int | None, target_url: str) -> dict[str, str]:
        """按统一凭证绑定解析 Basic 认证头（含域名白名单校验）。

        复用 CredentialResolveService 的绑定校验与域名白名单；binding.projection_type
        必须是 basic_auth（见凭证解析服务的投影分支）。
        """
        if not binding_id:
            raise JenkinsClientError("Jenkins 实例未配置凭证绑定，无法访问")
        try:
            headers = await CredentialResolveService.resolve_http_headers(db, binding_id, target_url)
        except ValueError as exc:
            raise JenkinsClientError(f"Jenkins 凭证不可用：{exc}") from exc
        return headers

    @classmethod
    def check_base_url(cls, base_url: str) -> None:
        """基础地址安全校验：仅 http/https 且必须是主机名形态，禁止包含路径拼接风险字符。"""
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise JenkinsClientError("Jenkins 地址不合法")
        # 地址末段不允许包含 /job/ 等路径注入（实例地址只允许根或上下文前缀）
        if "/job/" in parsed.path:
            raise JenkinsClientError("Jenkins 地址不允许包含 /job/ 路径")

    @classmethod
    def strip_ansi(cls, text: str) -> str:
        """清洗 ANSI 转义序列（含 ansicolor 压缩帧），返回纯文本。"""
        return ANSI_ESCAPE_PATTERN.sub("", text)

    @classmethod
    async def request_json(
        cls, db, base_url: str, binding_id: int | None, path: str, params: dict | None = None
    ) -> dict:
        """GET 请求并解析 JSON；401/403 转为明确的凭证/权限错误提示。"""
        cls.check_base_url(base_url)
        url = f"{base_url.rstrip('/')}{path}"
        headers = await cls.resolve_auth_headers(db, binding_id, base_url)
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(JENKINS_READ_TIMEOUT, connect=JENKINS_CONNECT_TIMEOUT),
                follow_redirects=True,
            ) as client:
                response = await client.get(url, params=params or {}, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning(f"Jenkins 请求失败: url={url}，错误={type(exc).__name__}: {exc}")
            raise JenkinsClientError(f"Jenkins 连接失败：{type(exc).__name__}") from exc
        cls._raise_for_status(response, url)
        try:
            return response.json()
        except ValueError as exc:
            raise JenkinsClientError("Jenkins 返回了非 JSON 响应（请检查地址是否指向 Jenkins 控制器）") from exc

    @classmethod
    async def request_text(
        cls,
        db,
        base_url: str,
        binding_id: int | None,
        path: str,
        params: dict | None = None,
        allow_status: set[int] | None = None,
    ) -> tuple[str, dict[str, str]]:
        """GET 请求返回清洗 ANSI 后的文本与响应头字典（供 progressiveText 增量协议使用）。

        allow_status：额外放行的非 2xx 状态码集合。场景：新版 Jenkins（实测 2.555.2）
        对 GET /job/{job}/build?delay=0sec 返回 405，但响应体就是完整的参数化构建表单
        HTML（动态参数选项服务端渲染在内），解析选项兜底需要放行 405 读体。
        """
        cls.check_base_url(base_url)
        url = f"{base_url.rstrip('/')}{path}"
        headers = await cls.resolve_auth_headers(db, binding_id, base_url)
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(JENKINS_READ_TIMEOUT, connect=JENKINS_CONNECT_TIMEOUT),
                follow_redirects=True,
            ) as client:
                response = await client.get(url, params=params or {}, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning(f"Jenkins 日志请求失败: url={url}，错误={type(exc).__name__}: {exc}")
            raise JenkinsClientError(f"Jenkins 连接失败：{type(exc).__name__}") from exc
        cls._raise_for_status(response, url, allow_status=allow_status)
        text = response.content.decode("utf-8", errors="replace")
        # 头键统一小写（httpx 原始 Headers 大小写不敏感，转普通 dict 后不再兼容大写键）
        return cls.strip_ansi(text), {
            key.lower(): value for key, value in response.headers.items() if key.lower().startswith("x-")
        }

    @classmethod
    async def request_post(
        cls, db, base_url: str, binding_id: int | None, path: str, params: dict | None = None
    ) -> tuple[int, dict[str, str]]:
        """POST 请求（构建触发/停止）。Jenkins 对这类动作返回 201/302，校验 2xx/3xx。

        认证使用 API Token 时 Jenkins(≥2.96) 豁免 CSRF crumb；若实例仍要求 crumb，
        会得到 403，此时自动获取 crumb 重试一次（对老版本实例兜底）。
        """
        cls.check_base_url(base_url)
        url = f"{base_url.rstrip('/')}{path}"
        headers = await cls.resolve_auth_headers(db, binding_id, base_url)
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(JENKINS_READ_TIMEOUT, connect=JENKINS_CONNECT_TIMEOUT),
                follow_redirects=False,
            ) as client:
                response = await client.post(url, params=params or {}, headers=headers)
                # 403 且未带 crumb：可能是老版本实例仍强制 CSRF 校验，取 crumb 后重试一次
                if response.status_code == 403:
                    crumb_headers = await cls._fetch_crumb_headers(client, base_url, headers)
                    if crumb_headers:
                        response = await client.post(
                            url, params=params or {}, headers={**headers, **crumb_headers}
                        )
        except httpx.HTTPError as exc:
            logger.warning(f"Jenkins POST 请求失败: url={url}，错误={type(exc).__name__}: {exc}")
            raise JenkinsClientError(f"Jenkins 连接失败：{type(exc).__name__}") from exc
        cls._raise_for_status(response, url)
        # 头键统一小写，调用方一律用小写键取（如 location）
        return response.status_code, {key.lower(): value for key, value in response.headers.items()}

    @classmethod
    async def _fetch_crumb_headers(cls, client: httpx.AsyncClient, base_url: str, headers: dict) -> dict[str, str]:
        """获取 CSRF crumb 并返回需要附加的请求头；失败返回空（按无 crumb 继续走）。"""
        try:
            response = await client.get(
                f"{base_url.rstrip('/')}/crumbIssuer/api/json", headers=headers
            )
            data = response.json()
            field = str(data.get("crumbRequestField") or "Jenkins-Crumb")
            crumb = str(data.get("crumb") or "")
            return {field: crumb} if crumb else {}
        except Exception as exc:  # noqa: BLE001 —— crumb 获取失败不阻断主流程
            logger.info(f"Jenkins crumb 获取失败（按无 crumb 继续）: base={base_url}，错误={type(exc).__name__}")
            return {}

    @classmethod
    def _raise_for_status(cls, response: httpx.Response, url: str, allow_status: set[int] | None = None) -> None:
        """统一错误转译：401/403/404/5xx 各给出可直接展示的中文提示。

        allow_status 中的状态码视为成功（用于响应体本身可用的非 2xx 场景，如新版
        Jenkins 表单页 405 带完整 HTML）。
        """
        code = response.status_code
        if 200 <= code < 400 or (allow_status and code in allow_status):
            return
        if code in (401, 403):
            raise JenkinsClientError(
                "Jenkins 认证失败或权限不足（401/403），请检查凭证绑定与 Jenkins 账号权限", status_code=code
            )
        if code == 404:
            raise JenkinsClientError("Jenkins 资源不存在（404），请确认 Job 名称或构建号", status_code=code)
        raise JenkinsClientError(f"Jenkins 请求失败（HTTP {code}）", status_code=code)
