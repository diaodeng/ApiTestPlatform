"""
工单 SG 提取 OTRS 会话服务（sgPull 会话基础）。

该服务只负责 OTRS/Znuny 前端会话的建立与维护：
1. 表单登录换取 OTRSAgentInterface 会话 cookie（账密来自凭证绑定，不落配置明文）；
2. cookie 进程内缓存 + 串行互斥登录（防并发登录互相踢会话）；
3. 会话有效性探测与失效重登；
4. 瞬态网络错误识别与通用重试原语（供列表抓取/详情提取/飞书写入复用）。

设计要点（详见 wiki/features/ticket-sg-otrs-pull-design.md）：
- 纯 HTML 抓取链路：OTRS 网关层未开放 Generic Interface API（SOAP/REST 均被阻断），
  会话按浏览器形态模拟（UA/cookie），不依赖任何 API；
- ChallengeToken 与 GCLB 沿用原脚本行为：登录不校验 ChallengeToken 真实值，
  GCLB 固定值仅作为负载均衡会话粘连提示（原脚本同款）。
"""

import re
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy.orm import Session

from modules.credential.service.credential_resolve_service import CredentialResolveService
from utils.log_util import logger

# 可重试的瞬态错误标记（原脚本 is_transient_error 同款口径）
TRANSIENT_ERROR_MARKERS = (
    "failed to resolve",
    "name or service not known",
    "temporary failure in name resolution",
    "connection reset",
    "connection aborted",
    "temporarily unavailable",
    "timed out",
    "timeout",
    "max retries exceeded",
    "connection refused",
    "chunked encoding",
)

# 浏览器 UA（原脚本同款，OTRS 按该形态返回页面）
OTRS_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36 Edg/149.0.0.0"
)


class SgOtrsSessionInvalidError(RuntimeError):
    """OTRS 会话失效异常：编排层捕获后清缓存重登，再重试当前操作。"""


class TicketSgOtrsSessionService:
    """
    工单 SG 提取 OTRS 会话服务。

    列表抓取与详情提取共用本服务的会话 cookie 与重试原语；
    cookie 缓存按 host 隔离，失效时自动重登一次，仍失败则抛错由编排层记录。
    """

    # 进程内 cookie 缓存：host -> OTRSAgentInterface；Celery worker 单实例内共享
    _cookie_cache: dict[str, str] = {}
    # 登录互斥锁：同一进程内串行登录，避免并发登录踢掉彼此会话
    _login_lock = threading.Lock()
    # GCLB 负载均衡会话粘连 cookie（原脚本固定值同款，保持与原链路同一路由行为）
    GCLB_COOKIE = '"dba9b83369dc6184"'

    @classmethod
    def resolve_otrs_credentials(cls, db: Session, credential_binding_id: Any, host: str) -> tuple[str, str]:
        """
        从凭证绑定解析 OTRS 客服账密。

        实现过程：凭证绑定强制 basic_auth 投影（与 SN 拉取同口径），解密密文后
        提取 username/password 明文用于表单登录；按 OTRS 域名做绑定目标校验。

        :param db: 数据库会话。
        :param credential_binding_id: 凭证绑定 ID。
        :param host: OTRS 域名（用于绑定目标域校验）。
        :return: (username, password) 元组。
        :raises ValueError: 绑定不存在、投影非法或账密缺失。
        """
        return CredentialResolveService.resolve_basic_auth_credentials_sync(
            db, credential_binding_id, f"https://{host}"
        )

    @classmethod
    def login(
        cls,
        *,
        host: str,
        username: str,
        password: str,
        timeout_sec: int = 30,
        verify_tls: bool = True,
    ) -> str:
        """
        执行 OTRS 表单登录并返回会话 cookie。

        实现过程：POST /otrs/index.pl 登录表单（原脚本同款参数），成功响应 302
        并下发 OTRSAgentInterface cookie；登录随缘携带随机 ChallengeToken，
        OTRS 服务端不校验其真实性（原脚本行为）。

        :param host: OTRS 域名（纯域名，不带协议）。
        :param username: 登录账号。
        :param password: 登录密码。
        :param timeout_sec: 请求超时秒数。
        :param verify_tls: 是否校验 TLS 证书。
        :return: OTRSAgentInterface cookie 值。
        :raises RuntimeError: 登录失败或响应缺少会话 cookie。
        """
        url = f"https://{host}/otrs/index.pl"
        headers = {
            "User-Agent": OTRS_USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,image/apng,*/*;q=0.8"
            ),
            "Connection": "keep-alive",
        }
        cookies = {"OTRSBrowserHasCookie": "1"}
        payload = {
            "ChallengeToken": uuid.uuid4().hex[:32].upper(),
            "Action": "Login",
            "RequestedURL": "",
            "Lang": "en",
            "TimeZoneOffset": "-480",
            "User": username,
            "Password": password,
        }
        try:
            response = httpx.post(
                url,
                headers=headers,
                cookies=cookies,
                data=payload,
                timeout=timeout_sec,
                follow_redirects=False,
                verify=verify_tls,
            )
        except Exception as exc:
            raise RuntimeError(f"OTRS 登录请求异常: {exc}") from exc
        cookie = response.cookies.get("OTRSAgentInterface")
        if not cookie:
            raise RuntimeError(
                f"OTRS 登录未返回 OTRSAgentInterface cookie: http={response.status_code}"
            )
        return cookie

    @classmethod
    def build_http_client(cls, *, timeout_sec: int = 30, verify_tls: bool = True) -> httpx.Client:
        """
        构建抓取用 httpx 同步客户端。

        :param timeout_sec: 请求超时秒数。
        :param verify_tls: 是否校验 TLS 证书。
        :return: 配置好 UA 与超时的客户端（调用方负责 close 或用 with）。
        """
        return httpx.Client(
            headers={"User-Agent": OTRS_USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
            timeout=timeout_sec,
            verify=verify_tls,
            follow_redirects=True,
        )

    @classmethod
    def build_request_cookies(cls, cookie: str) -> dict[str, str]:
        """
        构建带会话 cookie 的请求 cookies 字典。

        :param cookie: OTRSAgentInterface cookie 值。
        :return: cookies 字典（含 GCLB 粘连提示，原脚本同款）。
        """
        return {"OTRSAgentInterface": cookie, "GCLB": cls.GCLB_COOKIE}

    @classmethod
    def probe_session_valid(cls, client: httpx.Client, cookie: str, host: str) -> bool:
        """
        探测会话 cookie 是否有效。

        实现过程：请求一次仪表盘列表页，若命中登录页（标题含 login）、会话失效
        提示或响应缺 DataTable 列表结构，视为会话失效
        （原脚本 is_valid_ticket_response 同款口径）。

        :param client: 抓取用客户端。
        :param cookie: 待探测的会话 cookie。
        :param host: OTRS 域名。
        :return: 会话是否有效。
        """
        try:
            response = client.get(
                f"https://{host}/otrs/index.pl",
                params={"Action": "AgentDashboard"},
                cookies=cls.build_request_cookies(cookie),
            )
        except Exception:
            return False
        if response.status_code != 200:
            return False
        text_head = response.text[:3000].lower()
        if "session invalid" in text_head:
            return False
        # 登录页 title 判定 + 列表结构判定（原脚本双条件同款）
        title = re.search(r"<title>(.*?)</title>", response.text[:5000], re.S)
        if title and "login" in title.group(1).lower():
            return False
        return "DataTable" in response.text or "AgentDashboard" in response.text

    @classmethod
    def ensure_session_cookie(
        cls,
        db: Session,
        *,
        pull_config: dict[str, Any],
    ) -> str:
        """
        获取可用的 OTRS 会话 cookie（缓存优先，失效自动重登）。

        实现过程：缓存命中且探测有效则直接复用；否则加锁串行登录（双重检查缓存
        防重复登录），登录成功写入缓存；缓存 cookie 失效或登录失败时抛 RuntimeError
        由编排层记录失败明细。

        :param db: 数据库会话（用于解析凭证绑定）。
        :param pull_config: 归一化后的 sgPull 配置。
        :return: 可用的 OTRSAgentInterface cookie 值。
        :raises RuntimeError: 凭证解析失败或重登后仍无法建立会话。
        """
        host = str(pull_config.get("host") or "").strip()
        timeout_sec = int(pull_config.get("timeoutSec") or 30)
        cached_cookie = cls._cookie_cache.get(host)
        if cached_cookie:
            with cls.build_http_client(timeout_sec=timeout_sec) as client:
                if cls.probe_session_valid(client, cached_cookie, host):
                    return cached_cookie
            logger.info(f"SG 提取缓存的 OTRS 会话已失效，准备重登: host={host}")

        with cls._login_lock:
            # 双重检查：等锁期间其他线程可能已完成登录
            cached_cookie = cls._cookie_cache.get(host)
            if cached_cookie:
                with cls.build_http_client(timeout_sec=timeout_sec) as client:
                    if cls.probe_session_valid(client, cached_cookie, host):
                        return cached_cookie
            username, password = cls.resolve_otrs_credentials(
                db, pull_config.get("credentialBindingId"), host
            )
            cookie = cls.login(
                host=host,
                username=username,
                password=password,
                timeout_sec=timeout_sec,
            )
            cls._cookie_cache[host] = cookie
            logger.info(f"SG 提取 OTRS 会话建立成功: host={host}, cookie={cookie[:8]}...")
            return cookie

    @classmethod
    def invalidate_session_cookie(cls, host: str) -> None:
        """
        清空指定 host 的会话缓存（会话失效由调用方触发，下次自动重登）。

        :param host: OTRS 域名。
        """
        cls._cookie_cache.pop(str(host or "").strip(), None)

    @classmethod
    def is_transient_error(cls, exc: BaseException) -> bool:
        """
        判断异常是否为可重试的瞬态网络错误。

        实现过程：网络异常类型或错误文案命中瞬态标记即视为瞬态（原脚本
        is_transient_error 同款口径，含 DNS/超时/连接重置等）。

        :param exc: 待判断的异常。
        :return: 是否瞬态错误。
        """
        if isinstance(exc, httpx.TransportError):
            return True
        message = str(exc).lower()
        return any(marker in message for marker in TRANSIENT_ERROR_MARKERS)

    @classmethod
    def call_with_retry(
        cls,
        action: Callable[[], Any],
        label: str,
        *,
        max_retries: int = 3,
        delay_sec: int = 2,
    ) -> Any:
        """
        通用瞬态错误重试原语。

        实现过程：按 attempt 递增退避（等待 = delay_sec × attempt），非瞬态错误
        或最后一次尝试直接抛出（原脚本 call_with_retry 同款语义）。

        :param action: 无参可调用对象。
        :param label: 操作描述（日志用）。
        :param max_retries: 最大尝试次数。
        :param delay_sec: 基础退避秒数。
        :return: action 的返回值。
        :raises Exception: 最终失败时抛出最后一次异常。
        """
        last_exc: BaseException | None = None
        for attempt in range(1, max_retries + 1):
            try:
                return action()
            except Exception as exc:
                last_exc = exc
                if not cls.is_transient_error(exc) or attempt == max_retries:
                    raise
                wait_sec = delay_sec * attempt
                logger.warning(
                    f"SG 提取瞬态错误重试: label={label}, attempt={attempt}/{max_retries}, "
                    f"wait={wait_sec}s, error={exc}"
                )
                time.sleep(wait_sec)
        raise last_exc
