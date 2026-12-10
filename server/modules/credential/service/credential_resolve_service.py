import base64
from fnmatch import fnmatch
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.util.credential_secret_util import decrypt_secret
from utils.log_util import logger


class CredentialResolveService:
    """凭证读取与投影服务；业务只能通过绑定取得 HTTP Header 或 Playwright storageState。"""

    @classmethod
    async def resolve_http_headers(
        cls, db: AsyncSession, binding_id: int | str, target_url: str | None = None
    ) -> dict[str, str]:
        """按绑定解析 HTTP 请求头，支持 Header、API Key、Token 及浏览器 Session 投影 Cookie。"""
        binding, credential, secret = await cls._resolve_binding_secret(db, binding_id, "http")
        if binding.projection_type not in {"http_header", "http_cookie", "basic_auth"}:
            raise ValueError("凭证绑定未配置为 HTTP 投影")
        effective_url = target_url or binding.target_url
        await cls._assert_target_allowed(db, binding, credential, effective_url)
        headers = cls._extract_headers(secret)
        if binding.projection_type == "http_cookie":
            cookie_value = cls._build_cookie_header(secret, effective_url)
            if not cookie_value:
                raise ValueError("凭证中没有可投影到目标地址的 Cookie")
            headers["Cookie"] = cookie_value
        elif binding.projection_type == "basic_auth":
            headers["Authorization"] = cls._build_basic_auth_header(secret)
        logger.info(f"已解析 HTTP 凭证绑定，binding_id={binding.binding_id}，credential_id={credential.credential_id}，target={urlparse(effective_url).netloc if effective_url else '-'}")
        return headers

    @classmethod
    def resolve_http_headers_sync(
        cls, db: Session, binding_id: int | str, target_url: str | None = None
    ) -> dict[str, str]:
        """同步链路变体（供 ticket/unidata 等未迁移域过渡使用，阶段6删除）。

        语义与 resolve_http_headers 一致：绑定/凭证校验、域名白名单、解密与投影。
        """

        binding, credential, secret = cls._resolve_binding_secret_sync(db, binding_id, "http")
        if binding.projection_type not in {"http_header", "http_cookie", "basic_auth"}:
            raise ValueError("凭证绑定未配置为 HTTP 投影")
        effective_url = target_url or binding.target_url
        cls._assert_target_allowed_sync(db, binding, credential, effective_url)
        headers = cls._extract_headers(secret)
        if binding.projection_type == "http_cookie":
            cookie_value = cls._build_cookie_header(secret, effective_url)
            if not cookie_value:
                raise ValueError("凭证中没有可投影到目标地址的 Cookie")
            headers["Cookie"] = cookie_value
        elif binding.projection_type == "basic_auth":
            headers["Authorization"] = cls._build_basic_auth_header(secret)
        target_host = urlparse(effective_url).netloc if effective_url else "-"
        logger.info(
            f"已解析 HTTP 凭证绑定，binding_id={binding.binding_id}，"
            f"credential_id={credential.credential_id}，target={target_host}"
        )
        return headers

    @classmethod
    def resolve_basic_auth_credentials_sync(
        cls, db: Session, binding_id: int | str, target_url: str | None = None
    ) -> tuple[str, str]:
        """同步链路按 basic_auth 绑定解析账密明文（供表单登录链路使用，如 SG 工单 OTRS 提取）。

        语义与 resolve_http_headers_sync 一致：绑定/凭证校验、域名白名单、解密；
        差异在于不走 HTTP 头投影，直接返回 username/password 供表单 POST。

        :param db: 数据库会话。
        :param binding_id: 凭证绑定 ID。
        :param target_url: 目标地址（用于域名白名单校验，空则用绑定默认目标）。
        :return: (username, password) 元组。
        :raises ValueError: 绑定/凭证无效、投影非法或账密缺失。
        """
        binding, credential, secret = cls._resolve_binding_secret_sync(db, binding_id, "http")
        if binding.projection_type != "basic_auth" or credential.credential_type != "basic_auth":
            raise ValueError("凭证绑定必须为 basic_auth 投影与凭证")
        effective_url = target_url or binding.target_url
        cls._assert_target_allowed_sync(db, binding, credential, effective_url)
        username = str(secret.get("username") or "").strip()
        password = str(secret.get("password") or secret.get("token") or "")
        if not username or not password:
            raise ValueError("Basic Auth 凭证缺少用户名或密码/Token")
        target_host = urlparse(effective_url).netloc if effective_url else "-"
        logger.info(
            f"已解析 Basic Auth 凭证账密，binding_id={binding.binding_id}，"
            f"credential_id={credential.credential_id}，target={target_host}"
        )
        return username, password

    @classmethod
    def resolve_playwright_storage_state_sync(
        cls,
        db: Session,
        binding_id: int | str,
        target_url: str | None = None,
        *,
        allow_empty_state: bool = False,
    ) -> dict[str, Any]:
        """同步链路变体：按绑定读取 Playwright storageState，语义与异步版一致。"""
        binding, credential, secret = cls._resolve_binding_secret_sync(db, binding_id, "browser")
        if binding.projection_type != "playwright_storage":
            raise ValueError("凭证绑定未配置为浏览器 storageState 投影")
        cls._assert_target_allowed_sync(db, binding, credential, target_url or binding.target_url)
        storage_state = secret.get("storageState") or secret.get("storage_state")
        if not isinstance(storage_state, dict):
            if allow_empty_state:
                logger.info(
                    f"浏览器凭证暂无 storageState，按空状态继续（手动登录链路）: binding_id={binding.binding_id}"
                )
                return {}
            raise ValueError("浏览器凭证未配置 storageState")
        return storage_state

    @classmethod
    def _resolve_binding_secret_sync(cls, db: Session, binding_id: int | str, channel: str):
        """同步链路变体：读取有效绑定与凭证（阶段6删除）。"""
        try:
            parsed_binding_id = int(binding_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("credentialBindingId 必须是整数") from exc
        binding = CredentialDao.get_binding_sync(db, parsed_binding_id)
        if not binding or not binding.enabled:
            raise ValueError("凭证绑定不存在或未启用")
        credential = CredentialDao.get_credential_sync(db, binding.credential_id)
        if not credential or not credential.enabled:
            raise ValueError("绑定的凭证不存在或未启用")
        if credential.expire_time and credential.expire_time <= __import__("datetime").datetime.now():
            raise ValueError("凭证已到期，请先刷新或手工更新")
        try:
            secret = decrypt_secret(credential.secret_cipher_text)
        except ValueError as exc:
            logger.warning(f"凭证解密失败，credential_id={credential.credential_id}，channel={channel}")
            raise ValueError("凭证密文无法解密，请重新配置") from exc
        return binding, credential, secret

    @classmethod
    def _assert_target_allowed_sync(cls, db: Session, binding, credential, target_url: str) -> None:
        """同步链路变体：校验域名白名单（阶段6删除）。"""
        patterns = binding.target_host_patterns or []
        if not patterns:
            from modules.credential.entity.do.credential_do import AuthCredentialAuthConfig

            config = (
                db.query(AuthCredentialAuthConfig)
                .filter(AuthCredentialAuthConfig.credential_id == credential.credential_id)
                .first()
            )
            patterns = config.target_host_patterns if config else []
        if not patterns:
            return
        host = urlparse(target_url).hostname or ""
        if not host or not any(fnmatch(host.lower(), str(pattern).lower()) for pattern in patterns):
            raise ValueError("目标地址不在凭证绑定允许的域名范围内")

    @classmethod
    async def resolve_playwright_storage_state(
        cls,
        db: AsyncSession | Session,
        binding_id: int | str,
        target_url: str | None = None,
        *,
        allow_empty_state: bool = False,
    ) -> dict[str, Any]:
        """按绑定读取 Playwright storageState，普通 Web 执行仅读取且不回写。

        会话类型自适应：db 是 AsyncSession 时走异步 DAO，是同步 Session 时走同步 DAO。
        Web 录制启动链路注入的是同步 Session（Depends(get_db)），此前固定走异步 DAO
        会对同步 Session 的 ChunkedIteratorResult 做 await 而报错。

        :param allow_empty_state: 为 True 时凭证未配置 storageState 不再报错，
            返回空 dict；用于手动登录链路（凭证可能尚未产生浏览器状态）。
        """
        if not isinstance(db, AsyncSession):
            return cls.resolve_playwright_storage_state_sync(
                db, binding_id, target_url, allow_empty_state=allow_empty_state
            )
        binding, credential, secret = await cls._resolve_binding_secret(db, binding_id, "browser")
        if binding.projection_type != "playwright_storage":
            raise ValueError("凭证绑定未配置为浏览器 storageState 投影")
        await cls._assert_target_allowed(db, binding, credential, target_url or binding.target_url)
        storage_state = secret.get("storageState") or secret.get("storage_state")
        if not isinstance(storage_state, dict):
            if allow_empty_state:
                logger.info(
                    f"浏览器凭证暂无 storageState，按空状态继续（手动登录链路）: binding_id={binding.binding_id}"
                )
                return {}
            raise ValueError("浏览器凭证未配置 storageState")
        return storage_state

    @classmethod
    async def _resolve_binding_secret(cls, db: AsyncSession, binding_id: int | str, channel: str):
        """读取有效绑定与凭证，所有失败均明确抛出而不是退回旧配置。"""
        try:
            parsed_binding_id = int(binding_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("credentialBindingId 必须是整数") from exc
        binding = await CredentialDao.get_binding(db, parsed_binding_id)
        if not binding or not binding.enabled:
            raise ValueError("凭证绑定不存在或未启用")
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if not credential or not credential.enabled:
            raise ValueError("绑定的凭证不存在或未启用")
        if credential.expire_time and credential.expire_time <= __import__("datetime").datetime.now():
            raise ValueError("凭证已到期，请先刷新或手工更新")
        try:
            secret = decrypt_secret(credential.secret_cipher_text)
        except ValueError as exc:
            logger.warning(f"凭证解密失败，credential_id={credential.credential_id}，channel={channel}")
            raise ValueError("凭证密文无法解密，请重新配置") from exc
        return binding, credential, secret

    @classmethod
    def _extract_headers(cls, secret: dict[str, Any]) -> dict[str, str]:
        """将不同凭证类型归一为任意 HTTP Header，保留用户配置的 Header 名称。"""
        result = {str(key).strip(): str(value).strip() for key, value in (secret.get("headers") or {}).items() if str(key).strip() and str(value).strip()}
        header_name = str(secret.get("headerName") or secret.get("header_name") or "").strip()
        header_value = str(secret.get("headerValue") or secret.get("header_value") or secret.get("token") or secret.get("apiKey") or "").strip()
        value_prefix = str(secret.get("valuePrefix") or secret.get("value_prefix") or "")
        if value_prefix and secret.get("token") and not header_value.startswith(value_prefix):
            header_value = f"{value_prefix}{header_value}"
        if header_name and header_value:
            result[header_name] = header_value
        return result

    @classmethod
    def _build_basic_auth_header(cls, secret: dict[str, Any]) -> str:
        """构造 Basic Authorization 头：username + password/token（token 为 API Token 场景别名）。"""
        username = str(secret.get("username") or "").strip()
        password = str(secret.get("password") or secret.get("token") or "")
        if not username or not password:
            raise ValueError("Basic Auth 凭证缺少用户名或密码/Token")
        raw = f"{username}:{password}".encode()
        return f"Basic {base64.b64encode(raw).decode('ascii')}"

    @classmethod
    def _build_cookie_header(cls, secret: dict[str, Any], target_url: str) -> str:
        """合并主 Cookie、结构化 Cookie 和目标域可用的浏览器 Cookie。"""
        cookies = secret.get("cookies")
        pairs_by_name: dict[str, str] = {}
        raw_cookie = str(secret.get("cookie") or secret.get("cookieHeader") or "").strip()
        header_name = str(secret.get("headerName") or secret.get("header_name") or "").strip()
        if not raw_cookie and header_name.lower() == "cookie":
            raw_cookie = str(secret.get("headerValue") or secret.get("header_value") or "").strip()
        if raw_cookie:
            parsed_cookie = SimpleCookie()
            parsed_cookie.load(raw_cookie)
            pairs_by_name.update({name: morsel.value for name, morsel in parsed_cookie.items()})
        if isinstance(cookies, dict):
            pairs_by_name.update({str(name): str(value) for name, value in cookies.items() if str(name).strip()})
            cookies = []
        elif not isinstance(cookies, list):
            storage_state = secret.get("storageState") or secret.get("storage_state") or {}
            cookies = storage_state.get("cookies") if isinstance(storage_state, dict) else []
        parsed = urlparse(target_url)
        host, path, secure = parsed.hostname or "", parsed.path or "/", parsed.scheme == "https"
        for cookie in cookies if isinstance(cookies, list) else []:
            if not isinstance(cookie, dict):
                continue
            cookie_domain = str(cookie.get("domain") or "").lstrip(".").lower()
            cookie_path = str(cookie.get("path") or "/")
            if cookie_domain and not (host.lower() == cookie_domain or host.lower().endswith(f".{cookie_domain}")):
                continue
            if not path.startswith(cookie_path) or (cookie.get("secure") and not secure):
                continue
            name, value = str(cookie.get("name") or "").strip(), str(cookie.get("value") or "")
            if name:
                pairs_by_name[name] = value
        return "; ".join(f"{name}={value}" for name, value in pairs_by_name.items())

    @classmethod
    async def _assert_target_allowed(cls, db: AsyncSession, binding, credential, target_url: str) -> None:
        """校验绑定或认证配置配置的域名范围，避免凭证被投影到非预期站点。"""
        patterns = binding.target_host_patterns or []
        if not patterns:
            config = await CredentialDao.get_auth_config(db, credential.credential_id)
            patterns = config.target_host_patterns if config else []
        if not patterns:
            return
        host = urlparse(target_url).hostname or ""
        if not host or not any(fnmatch(host.lower(), str(pattern).lower()) for pattern in patterns):
            raise ValueError("目标地址不在凭证绑定允许的域名范围内")
