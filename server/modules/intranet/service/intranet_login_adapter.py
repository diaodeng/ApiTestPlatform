"""内网站点登录适配器：纯 HTTP 逻辑，按适配器类型调站点登录接口并生成注入契约。

职责边界：
- 本文件只负责"POST 登录接口 → 解析响应 → 生成注入项"（IntranetLoginResponseModel）；
- 凭证加载、站点校验、数据库操作属于 intranet_login_service，不在本文件；
- 适配器是注册表结构（ADAPTERS），新增站点类型只需增加一个适配函数并登记，
  不需要改动代登录主流程。

安全说明：适配器拿到的凭证来自后端解密，密码不出后端；票据值不落日志。
"""

import asyncio
import secrets
from urllib.parse import urlsplit

import httpx

from modules.intranet.entity.do.intranet_do import (
    SITE_ADAPTER_DOCKGE,
    SITE_ADAPTER_GENERIC,
    SITE_ADAPTER_NGINXUI,
    SITE_ADAPTER_NONE,
    SITE_ADAPTER_PVE,
)
from modules.intranet.entity.vo.intranet_vo import (
    IntranetLoginInjectItemModel,
    IntranetLoginInjectModel,
    IntranetLoginResponseModel,
)
from utils.log_util import logger

# 出站请求超时：内网站点应当秒级响应，超时放宽到 10 秒兜底慢环境
PROBE_TIMEOUT_SEC = 10.0


def _base_host(site_url: str) -> str:
    """从站点地址取 host（取不到回退原地址）：注入项 domain 与日志展示使用。"""
    host = urlsplit(site_url).netloc
    return host or site_url


def _ssl_error(exc: httpx.HTTPError) -> bool:
    """判断异常是否属于 TLS/证书类失败：用于返回 ssl_error 错误码。"""
    text = str(exc).lower()
    return "ssl" in text or "certificate" in text or "certificateverify" in text


async def _request_with_error_mapping(
    site_url: str,
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    ssl_ignore: bool = False,
) -> httpx.Response:
    """统一的出站登录请求：封装 SSL 校验开关与错误分类（SSL错误/不可达 以异常抛出）。"""
    try:
        async with httpx.AsyncClient(verify=not ssl_ignore, timeout=PROBE_TIMEOUT_SEC) as client:
            # 不 raise_for_status：HTTP 状态码（如 PVE 401）由各适配器自查分类——
            # PVE 需要在 401 时按原响应继续 realm 重试，raise 会提前中断拿不到响应
            return await client.request(
                method, f"{site_url.rstrip('/')}{path}", json=json_body, data=data, headers=headers
            )
    except httpx.HTTPStatusError:
        raise
    except httpx.HTTPError as exc:
        if _ssl_error(exc):
            raise SslError(f"TLS证书校验失败：{exc}") from exc
        raise SiteUnreachableError(f"站点不可达：{exc}") from exc


class SiteUnreachableError(Exception):
    """站点网络不可达（连接失败/超时），映射 error_code=site_unreachable。"""


class SslError(Exception):
    """TLS/证书校验失败，映射 error_code=ssl_error。"""


class CredentialInvalidError(Exception):
    """站点拒绝登录凭证（4xx），映射 error_code=credential_invalid。"""


def _fail(error_code: str, message: str) -> IntranetLoginResponseModel:
    """构造统一失败响应（票据/凭证值绝不进 message）。"""
    return IntranetLoginResponseModel(ok=False, error_code=error_code, message=message)


async def _login_pve(site_url: str, username: str, password: str, ssl_ignore: bool) -> IntranetLoginResponseModel:
    """PVE 适配器：POST /api2/json/access/ticket（form），注入 PVEAuthCookie。

    PVE 默认 ticket 2 小时过期，打开站点时代登录换新 ticket 正是本模块的核心价值；
    API 直连要求账号显式带 realm（如 root@pam）——PVE 网页表单默认选 Linux PAM 域
    所以网页上填 root 能登录，API 不行。对齐网页行为：账号无 @ 且登录 401 时，
    自动补 @pam 重试一次（绝大多数内网 PVE 用 PAM 域）。
    """
    resp = await _request_with_error_mapping(
        site_url, "POST", "/api2/json/access/ticket",
        data={"username": username, "password": password}, ssl_ignore=ssl_ignore,
    )
    # 账号未带 realm 且被 401 拒绝：自动补 @pam 重试（对齐 PVE 网页默认域行为）
    if resp.status_code == 401 and "@" not in username:
        logger.info(f"PVE账号未带realm，自动补 @pam 重试: host={_base_host(site_url)}")
        resp = await _request_with_error_mapping(
            site_url, "POST", "/api2/json/access/ticket",
            data={"username": f"{username}@pam", "password": password}, ssl_ignore=ssl_ignore,
        )
    try:
        code = resp.status_code
        if 400 <= code < 500:
            return _fail(
                "credential_invalid",
                f"PVE登录被拒绝（HTTP {code}），请检查账号（需带realm如 root@pam）与密码",
            )
        if code >= 500:
            return _fail("adapter_failed", f"PVE登录接口异常（HTTP {code}）")

        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        data = body.get("data") or {}
        ticket = str(data.get("ticket") or "")
        if not ticket:
            # PVE 认证失败通常返回 401（已在上方分类）；走到这里多为地址带了 #/页面路径
            # 导致 POST 落在根路径、返回了 HTML 页面
            return _fail(
                "adapter_failed",
                "PVE未返回会话票据：请确认站点地址为根地址（如 https://pve.local:8006，不要带 #/页面路径）",
            )

        # PVE 会话以 PVEAuthCookie 承载；CSRFPreventionToken 仅写库场景需要，页面浏览不注入
        logger.info(f"PVE代登录成功: host={_base_host(site_url)}，注入cookie=PVEAuthCookie")
        return IntranetLoginResponseModel(
            ok=True,
            inject=IntranetLoginInjectModel(
                type="cookie",
                items=[IntranetLoginInjectItemModel(key="PVEAuthCookie", value=ticket, domain=_base_host(site_url))],
            ),
            landing_url=f"{site_url.rstrip('/')}/",
        )
    except ValueError:
        return _fail("adapter_failed", "PVE响应不是JSON，请确认地址为 Proxmox VE Web 界面根地址")


async def _login_dockge(site_url: str, username: str, password: str, ssl_ignore: bool) -> IntranetLoginResponseModel:
    """Dockge 适配器：socket.io `login` 事件登录，JWT 注入 localStorage(token)。

    真实接口形态（已对真实站点验证）：
    - Dockge 没有 REST 登录接口（POST /api/login 返回 404），前后端通信全部走 socket.io；
    - 登录：emit `login` {username, password, token:""}，回调返回 {ok, token}；
    - 前端把 JWT 存于 localStorage 的 token 键（见前端 bundle 的 getJWTPayload/storage().token），
      页面加载时经 `loginByToken` 事件恢复会话，因此注入 token 后 reload 即为已登录态。
    """
    import socketio

    result: dict = {}
    done = asyncio.Event()

    def _on_login(resp) -> None:
        """socket.io login 回调：保存结果并唤醒等待。"""
        result.update(resp if isinstance(resp, dict) else {"ok": False, "msg": "响应格式异常"})
        done.set()

    client = socketio.AsyncClient(ssl_verify=not ssl_ignore, request_timeout=10, logger=False, engineio_logger=False)
    try:
        await client.connect(
            site_url,
            transports=["polling", "websocket"],
            socketio_path="socket.io",
        )
    except Exception as exc:  # noqa: BLE001 —— 连接失败统一分类（SSL/不可达）
        if _ssl_error(exc):
            raise SslError(f"TLS证书校验失败：{exc}") from exc
        raise SiteUnreachableError(f"站点不可达：{exc}") from exc

    try:
        await client.emit("login", {"username": username, "password": password, "token": ""}, callback=_on_login)
        await asyncio.wait_for(done.wait(), timeout=15)
    except asyncio.TimeoutError:
        return _fail("adapter_failed", "Dockge登录响应超时，请确认站点为 Dockge 服务")
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001 —— 断开失败不影响结果返回
            pass

    if not result.get("ok"):
        # Dockge 服务端错误码翻译（authIncorrectCreds 为最常见的账号密码错误）
        msg_map = {
            "authIncorrectCreds": "账号或密码错误",
            "need2fa": "该账号启用了两步验证，暂不支持代登录",
            "blocked": "账号已被锁定，请稍后再试",
        }
        raw_msg = str(result.get("msg") or "账号或密码错误")
        msg = msg_map.get(raw_msg, f"登录被拒绝（{raw_msg}）")
        return _fail("credential_invalid", f"Dockge登录被拒绝：{msg}")

    token = str(result.get("token") or "")
    if not token:
        return _fail("adapter_failed", "Dockge登录成功但未返回令牌")

    logger.info(f"Dockge代登录成功: host={_base_host(site_url)}，注入localStorage=token")
    return IntranetLoginResponseModel(
        ok=True,
        inject=IntranetLoginInjectModel(
            type="localStorage", items=[IntranetLoginInjectItemModel(key="token", value=token)]
        ),
        landing_url=f"{site_url.rstrip('/')}/",
    )


async def _login_nginxui(site_url: str, username: str, password: str, ssl_ignore: bool) -> IntranetLoginResponseModel:
    """NginxUI 适配器：POST /api/login（JSON + X-NginxUI-Nonce 头），token 注入 localStorage(token)。

    NginxUI 较新版本要求请求带 X-NginxUI-Nonce 头（随机值即可），缺失会 403；
    登录成功返回 {token, ...}，前端存于 localStorage 的 token 键。
    """
    nonce = secrets.token_hex(8)
    try:
        resp = await _request_with_error_mapping(
            site_url, "POST", "/api/login",
            json_body={"username": username, "password": password},
            headers={"X-NginxUI-Nonce": nonce},
            ssl_ignore=ssl_ignore,
        )
    except SiteUnreachableError:
        raise
    except SslError:
        raise
    code = resp.status_code
    if 400 <= code < 500:
        return _fail("credential_invalid", f"NginxUI登录被拒绝（HTTP {code}），请检查账号密码")
    if code >= 500:
        return _fail("adapter_failed", f"NginxUI登录接口异常（HTTP {code}）")

    try:
        body = resp.json()
    except ValueError:
        return _fail("adapter_failed", "NginxUI响应不是JSON，请确认地址正确")
    token = str(body.get("token") or "")
    if not token:
        return _fail("credential_invalid", "NginxUI登录未返回令牌，请检查账号密码")

    logger.info(f"NginxUI代登录成功: host={_base_host(site_url)}，注入localStorage=token")
    return IntranetLoginResponseModel(
        ok=True,
        inject=IntranetLoginInjectModel(
            type="localStorage", items=[IntranetLoginInjectItemModel(key="token", value=token)]
        ),
        landing_url=f"{site_url.rstrip('/')}/",
    )


async def _login_generic(site_url: str, username: str, password: str, ssl_ignore: bool) -> IntranetLoginResponseModel:
    """通用 JSON 登录适配器（占位/扩展点）：POST /login，token 注入 localStorage(token)。

    适用于登录接口为 {url}/login、JSON 提交、响应含 token/accessToken 字段的站点；
    不匹配的站点请选择 none 纯浏览器打开，或在 intranet_login_adapter 中新增专用适配器。
    """
    try:
        resp = await _request_with_error_mapping(
            site_url, "POST", "/login",
            json_body={"username": username, "password": password}, ssl_ignore=ssl_ignore,
        )
    except SiteUnreachableError:
        raise
    except SslError:
        raise
    code = resp.status_code
    if 400 <= code < 500:
        return _fail("credential_invalid", f"登录被拒绝（HTTP {code}），请检查账号密码或改用纯浏览器打开")
    if code >= 500:
        return _fail("adapter_failed", f"登录接口异常（HTTP {code}）")

    try:
        body = resp.json()
    except ValueError:
        return _fail("adapter_failed", "登录响应不是JSON，通用适配器无法解析，建议改用纯浏览器打开")
    token = str(body.get("token") or body.get("accessToken") or body.get("jwt") or "")
    if not token:
        return _fail("adapter_failed", "登录响应未包含token/accessToken字段，通用适配器无法注入")

    logger.info(f"通用代登录成功: host={_base_host(site_url)}，注入localStorage=token")
    return IntranetLoginResponseModel(
        ok=True,
        inject=IntranetLoginInjectModel(
            type="localStorage", items=[IntranetLoginInjectItemModel(key="token", value=token)]
        ),
        landing_url=f"{site_url.rstrip('/')}/",
    )


async def _login_none(site_url: str, username: str, password: str, ssl_ignore: bool) -> IntranetLoginResponseModel:
    """none 适配器：纯浏览器打开，不存在代登录（理论上不会被调用，兜底返回明确错误）。"""
    return _fail("adapter_not_implemented", "该站点配置为纯浏览器打开，无代登录")


# 适配器注册表：新增站点类型只需实现适配函数并在此登记，主流程不变
ADAPTERS: dict[str, object] = {
    SITE_ADAPTER_PVE: _login_pve,
    SITE_ADAPTER_DOCKGE: _login_dockge,
    SITE_ADAPTER_NGINXUI: _login_nginxui,
    SITE_ADAPTER_GENERIC: _login_generic,
    SITE_ADAPTER_NONE: _login_none,
}


async def run_adapter_login(
    adapter: str, site_url: str, username: str, password: str, ssl_ignore: bool
) -> IntranetLoginResponseModel:
    """代登录统一入口：按适配器分发；适配函数异常统一收敛为 adapter_failed。

    网络与 SSL 错误已由 _request_with_error_mapping 转成专用异常并映射错误码，
    这里兜底拦截其余未预期异常，保证代登录接口始终返回结构化结果而非 500。
    """
    func = ADAPTERS.get(adapter)
    if func is None:
        return _fail("adapter_not_implemented", f"未知适配器：{adapter}")
    try:
        return await func(site_url, username, password, ssl_ignore)  # type: ignore[operator]
    except SiteUnreachableError as exc:
        logger.warning(f"代登录站点不可达: adapter={adapter}，host={_base_host(site_url)}")
        return _fail("site_unreachable", str(exc))
    except SslError as exc:
        logger.warning(f"代登录SSL失败: adapter={adapter}，host={_base_host(site_url)}")
        return _fail("ssl_error", str(exc))
    except CredentialInvalidError as exc:
        return _fail("credential_invalid", str(exc))
    except Exception as exc:  # noqa: BLE001 —— 代登录兜底：未预期异常收敛为结构化失败
        logger.warning(f"代登录未预期异常: adapter={adapter}，host={_base_host(site_url)}，错误={type(exc).__name__}")
        return _fail("adapter_failed", f"登录失败：{type(exc).__name__}")


async def probe_site(site_url: str, ssl_ignore: bool = False) -> dict:
    """站点可达性/证书探测：GET 入口地址，返回 {reachable, status, tls_error, message}。

    供 App 打开站点前预检：TLS 失败时前端弹 SSL 提示弹窗（本次继续/开启忽略/取消）。
    """
    try:
        async with httpx.AsyncClient(verify=not ssl_ignore, timeout=PROBE_TIMEOUT_SEC, follow_redirects=True) as client:
            resp = await client.get(site_url)
        return {"reachable": True, "status": resp.status_code, "tls_error": False, "message": ""}
    except httpx.HTTPError as exc:
        if _ssl_error(exc):
            return {"reachable": False, "status": None, "tls_error": True, "message": f"TLS证书校验失败：{exc}"}
        return {"reachable": False, "status": None, "tls_error": False, "message": f"站点不可达：{exc}"}
