"""内网站点业务编排：站点 CRUD 与凭证联动（P2 支持个人/共享两种归属范围）。

一条站点 = 站点配置（intranet_site）+ 可选凭证（basic_auth）+ 绑定（business_type=intranet_site）。
- personal：用户自建，仅本人可见；凭证/绑定 owner_scope=personal，删除站点即停用本人凭证；
- shared：拥有 intranet:shared:edit 权限的管理员维护，全员可见；代登录走共享绑定
  （与 Jenkins 共享实例同口径）；删除站点即停用共享凭证与绑定。
适配器 auto：保存时后端按站点指纹自动识别（intranet_adapter_detect），落库存解析后的具体类型。
站点级 ssl_ignore 开启时必须先经过红字二次确认（前端确认后传 confirmSslIgnore=true，
后端留痕 ssl_ignore_confirmed_at）。
"""

from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.util.credential_secret_util import encrypt_secret
from modules.intranet.dao.intranet_site_dao import IntranetSiteDao
from modules.intranet.entity.do.intranet_do import SITE_ADAPTER_AUTO, SITE_ADAPTER_NONE
from modules.intranet.entity.vo.intranet_vo import (
    OWNER_SCOPE_PERSONAL,
    OWNER_SCOPE_SHARED,
    IntranetSiteResponseModel,
    IntranetSiteSaveModel,
)
from modules.intranet.service.intranet_adapter_detect import detect_adapter
from utils.log_util import logger


class IntranetSiteError(Exception):
    """站点业务校验失败，message 面向用户展示。"""


def _host(site_url: str) -> str:
    """从站点地址取 host：凭证命名与日志展示使用。"""
    return urlsplit(site_url).netloc or site_url


class IntranetSiteService:
    """站点配置编排服务。"""

    @staticmethod
    async def list_sites(db: AsyncSession, user_id: int) -> list[IntranetSiteResponseModel]:
        """查当前用户可见站点（本人 personal + 共享 shared），响应模型化 + BIGINT ID 字符串化。"""
        rows = await IntranetSiteDao.list_visible_sites(db, user_id)
        return [
            IntranetSiteResponseModel(
                site_id=str(row.site_id),
                site_name=row.site_name,
                site_url=row.site_url,
                adapter=row.adapter,
                auto_login=row.auto_login,
                has_credential=bool(row.binding_id),
                binding_id=str(row.binding_id) if row.binding_id else None,
                owner_scope=row.owner_scope,
                ssl_ignore=row.ssl_ignore,
                enabled=row.enabled,
                sort=row.sort,
                remark=row.remark or "",
                update_time=row.update_time,
            )
            for row in rows
        ]

    @staticmethod
    async def save_site(
        db: AsyncSession, model: IntranetSiteSaveModel, user_id: int, user_name: str, has_shared_edit: bool = False
    ) -> str:
        """新增/更新站点；返回结果文案。P2 新增能力：

        - 适配器 auto：保存时后端按站点指纹自动识别，识别不出退化为纯浏览器打开（结果文案带判据）；
        - scope=shared：创建/维护共享站点需要 has_shared_edit（控制器按用户权限传入）；
        凭证联动规则不变：新增需账号密码齐备；更新密码留空沿用原凭证；sslIgnore 置位需二次确认。
        """
        # 共享站点权限前置校验：控制器已按用户权限算好 has_shared_edit
        if model.scope == OWNER_SCOPE_SHARED and not has_shared_edit:
            raise IntranetSiteError("创建或维护共享站点需要「共享站点维护」权限")
        want_credential = model.auto_login or model.username or model.password

        # 适配器解析：auto = 按站点指纹自动识别，落库存解析后的具体类型
        adapter = model.adapter
        evidence = ""
        if model.adapter == SITE_ADAPTER_AUTO:
            adapter, evidence = await detect_adapter(model.site_url, ssl_ignore=model.ssl_ignore)
            logger.info(f"站点适配器自动识别: url={model.site_url}，结果={adapter}，判据={evidence}")

        # 纯浏览器打开不存在代登录：开自动登录必然失败，保存阶段直接拦截并提示
        if model.auto_login and adapter == SITE_ADAPTER_NONE:
            raise IntranetSiteError(
                "该站点为「纯浏览器打开」类型，无法代登录；请手动选择可代登录的适配器（PVE/Dockge/NginxUI/通用）或关闭自动登录"
            )

        if model.site_id:
            site = await IntranetSiteService._get_site_with_access(
                db, model.site_id, user_id, has_shared_edit=has_shared_edit, require_edit=True
            )
            # 更新场景查重：地址改为另一站点地址时拒绝（排除自身）
            url = model.site_url.rstrip("/")
            scope = site.owner_scope
            taken = await IntranetSiteDao.find_site_by_url(
                db, url, scope, site.owner_user_id, exclude_site_id=site.site_id
            )
            if taken:
                raise IntranetSiteError(f"地址与已有站点「{taken.site_name}」重复，请直接编辑该站点")
            await IntranetSiteService._apply_credential_on_update(
                db, site, model, user_id, user_name, want_credential
            )
            ssl_confirmed = site.ssl_ignore_confirmed_at
            if model.ssl_ignore and not site.ssl_ignore:
                # 开启忽略属于安全敏感操作：必须经过前端红字二次确认才允许置位
                if not model.confirm_ssl_ignore:
                    raise IntranetSiteError("开启「忽略SSL证书错误」需要先在编辑页完成风险确认")
                ssl_confirmed = datetime.now()
            elif not model.ssl_ignore:
                ssl_confirmed = None
            await IntranetSiteDao.update_site(
                db,
                site.site_id,
                {
                    "site_name": model.site_name,
                    "site_url": model.site_url.rstrip("/"),
                    "adapter": adapter,
                    "auto_login": model.auto_login,
                    "ssl_ignore": model.ssl_ignore,
                    "ssl_ignore_confirmed_at": ssl_confirmed,
                    "sort": model.sort,
                    "remark": model.remark,
                    "update_by": user_name,
                    "update_time": datetime.now(),
                },
            )
            await db.flush()
            await db.commit()
            logger.info(
                f"内网站点已更新: site_id={site.site_id}，user={user_name}，adapter={adapter}，"
                f"auto_login={model.auto_login}，ssl_ignore={model.ssl_ignore}"
            )
            return f"更新成功（{evidence}）" if evidence else "更新成功"

        # 新增：凭证校验先行，避免创建出"声明自动登录却没有凭证"的站点
        if model.auto_login and not (model.username and model.password):
            raise IntranetSiteError("启用自动登录必须填写账号和密码")
        scope = OWNER_SCOPE_SHARED if model.scope == OWNER_SCOPE_SHARED else OWNER_SCOPE_PERSONAL
        # 新增场景查重：同归属范围+同地址已存在时拒绝（连点/重复提交防重，避免产生重复凭证）
        url = model.site_url.rstrip("/")
        taken = await IntranetSiteDao.find_site_by_url(db, url, scope, user_id)
        if taken:
            raise IntranetSiteError(f"已存在相同地址的站点「{taken.site_name}」，请直接编辑该站点")
        binding_id = None
        if want_credential and model.username and model.password:
            binding_id = await IntranetSiteService._create_credential_binding(
                db, model, user_id, user_name, scope=scope
            )
        site = await IntranetSiteDao.add_site(
            db,
            {
                "site_name": model.site_name,
                "site_url": model.site_url.rstrip("/"),
                "adapter": adapter,
                "auto_login": model.auto_login,
                "binding_id": binding_id,
                "owner_scope": scope,
                "owner_user_id": user_id,
                "ssl_ignore": model.ssl_ignore,
                "ssl_ignore_confirmed_at": datetime.now() if model.ssl_ignore else None,
                "sort": model.sort,
                "remark": model.remark,
                "create_by": user_name,
                "update_by": user_name,
            },
        )
        await db.flush()
        await db.commit()
        logger.info(
            f"内网站点已创建: site_id={site.site_id}，user={user_name}，scope={scope}，adapter={adapter}，"
            f"auto_login={model.auto_login}，ssl_ignore={model.ssl_ignore}"
        )
        return f"创建成功（{evidence}）" if evidence else "创建成功"

    @staticmethod
    async def delete_site(
        db: AsyncSession, site_id: int, user_id: int, user_name: str, has_shared_edit: bool = False
    ) -> str:
        """删除站点（共享站点需共享维护权限）：软删站点并停用关联凭证与绑定。"""
        site = await IntranetSiteService._get_site_with_access(
            db, site_id, user_id, has_shared_edit=has_shared_edit, require_edit=True
        )
        await IntranetSiteDao.delete_site(db, site.site_id)
        if site.binding_id:
            await CredentialDao.update_binding(
                db, site.binding_id, {"enabled": False, "update_by": user_name, "update_time": datetime.now()}
            )
            binding = await CredentialDao.get_binding(db, site.binding_id)
            if binding:
                await CredentialDao.update_credential(
                    db,
                    binding.credential_id,
                    {"enabled": False, "update_by": user_name, "update_time": datetime.now()},
                )
        await db.flush()
        await db.commit()
        logger.info(f"内网站点已删除: site_id={site.site_id}，user={user_name}")
        return "删除成功"

    @staticmethod
    async def probe_site(db: AsyncSession, site_id: int, user_id: int) -> dict:
        """站点可达性/证书探测（打开站点前的预检，个人/共享站点均可探测）。

        - ssl_ignore=false：以开启证书校验方式探测，TLS 失败时 tls_error=true 供前端弹 SSL 提示弹窗；
        - ssl_ignore=true：跳过证书校验，仅探测可达性。
        """
        from modules.intranet.service.intranet_login_adapter import probe_site as do_probe

        site = await IntranetSiteService._get_site_with_access(db, site_id, user_id)
        return await do_probe(site.site_url, ssl_ignore=site.ssl_ignore)

    @staticmethod
    async def _get_site_with_access(
        db: AsyncSession,
        site_id: str | int,
        user_id: int | None = None,
        *,
        has_shared_edit: bool = False,
        require_edit: bool = False,
    ):
        """取可访问站点并校验权限（统一取代旧 _get_own_site）：

        - shared 站点：查看（require_edit=False）对有列表权限的登录用户开放（控制器已过权限门槛）；
          变更（require_edit=True）需要 has_shared_edit（共享站点维护权限）；
        - personal 站点：仅归属人可访问（不存在或非本人统一报错，不泄露站点存在性）。
        """
        try:
            numeric_id = int(site_id)
        except (TypeError, ValueError) as exc:
            raise IntranetSiteError("站点ID格式错误") from exc
        site = await IntranetSiteDao.get_site(db, numeric_id)
        if not site:
            raise IntranetSiteError("站点不存在或无权操作")
        if site.owner_scope == OWNER_SCOPE_SHARED:
            if require_edit and not has_shared_edit:
                raise IntranetSiteError("共享站点需要「共享站点维护」权限")
            return site
        if user_id is None or site.owner_user_id != user_id:
            raise IntranetSiteError("站点不存在或无权操作")
        return site

    @staticmethod
    async def _create_credential_binding(
        db: AsyncSession, model: IntranetSiteSaveModel, user_id: int, user_name: str, scope: str = OWNER_SCOPE_PERSONAL
    ) -> int:
        """创建站点专属凭证（basic_auth 密文）+ 绑定（business_type=intranet_site）。

        personal 站点绑定 owner_scope=personal（本人专属凭证）；shared 站点绑定
        owner_scope=shared（与 Jenkins 共享实例同口径，代登录走共享绑定）。
        """
        cipher = encrypt_secret({"username": model.username, "password": model.password})
        scope_tag = "共享" if scope == OWNER_SCOPE_SHARED else "个人"
        credential = await CredentialDao.add_credential(
            db,
            {
                "credential_name": f"内网站点[{scope_tag}]-{user_name}-{_host(model.site_url)}",
                "credential_type": "basic_auth",
                "auth_mode": "manual",
                "secret_cipher_text": cipher,
                "secret_mask": "已配置字段：password, username",
                "sharing_mode": "shared_read",
                "enabled": True,
                "create_by": user_name,
                "update_by": user_name,
                "remark": f"内网工具箱站点凭证（站点：{model.site_name}）",
            },
        )
        binding = await CredentialDao.add_binding(
            db,
            {
                "binding_name": f"内网站点[{scope_tag}]-{user_name}-{model.site_name}"[:128],
                "credential_id": credential.credential_id,
                "business_type": "intranet_site",
                "projection_type": "basic_auth",
                "target_url": model.site_url.rstrip("/"),
                "sharing_mode": "shared_read",
                "enabled": True,
                "owner_scope": scope,
                "create_by": user_name,
                "update_by": user_name,
            },
        )
        await db.flush()
        logger.info(f"内网站点凭证已创建: user={user_name}，scope={scope}，binding_id={binding.binding_id}")
        return binding.binding_id

    @staticmethod
    async def _apply_credential_on_update(
        db: AsyncSession, site, model: IntranetSiteSaveModel, user_id: int, user_name: str, want_credential: bool
    ) -> None:
        """更新场景的凭证联动：

        - 已有凭证：password 留空沿用原密码；username/password 变化则更新密文并递增 revision；
        - 无凭证但本次要求（autoLogin 或填写了账号密码）：补建凭证+绑定；
        - 要求凭证但账号密码为空且无存量凭证：拒绝保存。
        """
        from modules.credential.util.credential_secret_util import decrypt_secret

        if site.binding_id:
            binding = await CredentialDao.get_binding(db, site.binding_id)
            credential = await CredentialDao.get_credential(db, binding.credential_id) if binding else None
            if not binding or not credential:
                raise IntranetSiteError("原凭证已失效，请重新填写账号密码")
            old_secret = decrypt_secret(credential.secret_cipher_text)
            old_username = str(old_secret.get("username") or "")
            old_password = str(old_secret.get("password") or old_secret.get("token") or "")
            new_username = model.username or old_username
            new_password = model.password or old_password
            changed = bool(model.username and model.username != old_username) or bool(model.password)
            if want_credential and changed:
                await CredentialDao.update_credential(
                    db,
                    credential.credential_id,
                    {
                        "secret_cipher_text": encrypt_secret({"username": new_username, "password": new_password}),
                        "secret_mask": "已配置字段：password, username",
                        "revision": credential.revision + 1,
                        "update_by": user_name,
                        "update_time": datetime.now(),
                    },
                    expected_revision=credential.revision,
                )
                await CredentialDao.update_binding(
                    db,
                    binding.binding_id,
                    {"target_url": model.site_url.rstrip("/"), "update_by": user_name, "update_time": datetime.now()},
                )
                logger.info(f"内网站点凭证已更新: site_id={site.site_id}，user={user_name}")
            return

        if want_credential:
            if not (model.username and model.password):
                raise IntranetSiteError("启用自动登录必须填写账号和密码")
            # 补建凭证按站点归属范围落绑定（共享站点补共享绑定）
            site.binding_id = await IntranetSiteService._create_credential_binding(
                db, model, user_id, user_name, scope=site.owner_scope
            )
