from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.config_do import SysConfig
from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.do.credential_do import AuthCredentialBinding
from modules.jenkins.dao.jenkins_dao import JenkinsUserConfigDao
from utils.log_util import logger

# 个人自填地址白名单的系统参数键（系统管理→参数设置 可视化维护）
PERSONAL_ALLOWED_HOSTS_CONFIG_KEY = "jenkins.personal.allowed_hosts"
PERSONAL_ALLOWED_HOSTS_PARAM_NAME = "Jenkins个人连接地址白名单"
PERSONAL_ALLOWED_HOSTS_PARAM_REMARK = (
    "允许用户在「Jenkins账号」页自填 Jenkins 地址的模式列表，"
    "逗号分隔的通配模式（如 *.home.local,192.168.*）；为空表示禁止用户自填地址"
)


class JenkinsBindingService:
    """Jenkins 可用实例（绑定）服务：列表、可见性、用户默认项。

    实例概念已合并进绑定：business_type=jenkins 的启用绑定即实例——
    - owner_scope=shared：管理员在凭证管理页创建，所有有 jenkins 权限的用户可见；
    - owner_scope=personal：用户在「Jenkins 账号」页自助创建，仅创建者可见。
    绑定即凭证选择的唯一依据（binding_id 显式指定），无按业务类型隐式匹配。
    """

    @staticmethod
    async def list_bindings(db: AsyncSession, user_id: int, user_name: str) -> list[dict]:
        """查询当前用户可见的实例列表（共享 + 本人个人），并标记用户默认项。"""
        result = await db.execute(
            select(AuthCredentialBinding)
            .where(
                AuthCredentialBinding.business_type == "jenkins",
                AuthCredentialBinding.enabled.is_(True),
                AuthCredentialBinding.del_flag == "0",
            )
            .order_by(AuthCredentialBinding.binding_id.asc())
        )
        rows = result.scalars().all()
        default_binding_id = await JenkinsUserConfigDao.get_default_binding_id(db, user_id)
        bindings = []
        for row in rows:
            # 可见性：共享绑定人人可见；个人绑定仅创建者可见
            if row.owner_scope == "personal" and row.create_by != user_name:
                continue
            bindings.append(
                {
                    "bindingId": row.binding_id,
                    "bindingName": row.binding_name,
                    "baseUrl": row.target_url,
                    "ownerScope": row.owner_scope or "shared",
                    "isDefault": row.binding_id == default_binding_id,
                    "enabled": bool(row.enabled),
                    "updateTime": row.update_time,
                }
            )
        return bindings

    @staticmethod
    async def get_visible_binding(db: AsyncSession, binding_id: int, user_name: str) -> AuthCredentialBinding:
        """取一条当前用户可见且启用的实例绑定；不存在/不可见统一报错，不泄露存在性。"""
        binding = await CredentialDao.get_binding(db, binding_id)
        if not binding or binding.del_flag != "0" or not binding.enabled:
            raise ValueError("Jenkins 连接不存在或已停用")
        if binding.business_type != "jenkins":
            raise ValueError("该绑定不是 Jenkins 连接")
        if (binding.owner_scope or "shared") == "personal" and binding.create_by != user_name:
            raise ValueError("Jenkins 连接不存在或已停用")
        return binding

    @staticmethod
    async def get_default_binding_id(db: AsyncSession, user_id: int) -> int | None:
        """读取当前用户的默认绑定 ID。"""
        return await JenkinsUserConfigDao.get_default_binding_id(db, user_id)

    @staticmethod
    async def save_default_binding(
        db: AsyncSession, user_id: int, user_name: str, binding_id: int
    ) -> None:
        """设置当前用户的默认连接（必须是自己可见的实例；共享/个人均可设为默认）。"""
        await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        await JenkinsUserConfigDao.save_default_binding_id(db, user_id, user_name, binding_id)
        logger.info(f"用户默认 Jenkins 连接已更新: user_id={user_id}，binding_id={binding_id}")

    @staticmethod
    async def get_personal_allowed_hosts(db: AsyncSession) -> list[str]:
        """读取个人自填地址白名单（sys_config，模式列表）。

        为空表示禁止用户自填地址（设置页地址输入禁用）；管理员在参数设置维护。
        """
        result = await db.execute(
            select(SysConfig).where(SysConfig.config_key == PERSONAL_ALLOWED_HOSTS_CONFIG_KEY)
        )
        row = result.scalars().first()
        raw = str(row.config_value or "") if row else ""
        return [item.strip() for item in raw.replace("，", ",").split(",") if item.strip()]

    @staticmethod
    async def save_personal_allowed_hosts(db: AsyncSession, raw_value: str, operator: str) -> list[str]:
        """保存个人自填地址白名单（「Jenkins账号」页管理员配置卡入口，参数设置同步可见）。

        归一化：中英文逗号统一、去空项；返回保存后的模式列表。
        """
        patterns = [item.strip() for item in str(raw_value or "").replace("，", ",").split(",") if item.strip()]
        normalized = ",".join(patterns)
        result = await db.execute(
            select(SysConfig).where(SysConfig.config_key == PERSONAL_ALLOWED_HOSTS_CONFIG_KEY)
        )
        row = result.scalars().first()
        if row:
            row.config_value = normalized
            row.update_by = operator
        else:
            db.add(
                SysConfig(
                    config_name=PERSONAL_ALLOWED_HOSTS_PARAM_NAME,
                    config_key=PERSONAL_ALLOWED_HOSTS_CONFIG_KEY,
                    config_value=normalized,
                    config_type="N",
                    create_by=operator,
                    remark=PERSONAL_ALLOWED_HOSTS_PARAM_REMARK,
                )
            )
        await db.flush()
        logger.info(f"Jenkins 个人地址白名单已更新: operator={operator}，patterns={patterns}")
        return patterns

    @staticmethod
    async def assert_personal_host_allowed(db: AsyncSession, base_url: str) -> None:
        """校验个人绑定地址在白名单内（保存时与每次调用时双重校验，防 SSRF）。

        白名单为空时直接拒绝（等同禁用个人自填地址能力）。
        """
        from urllib.parse import urlparse

        host = urlparse(base_url).hostname or ""
        # 地址与某个共享实例完全一致时豁免白名单：共享地址是管理员配置的可信地址，
        # 用户把自己的账号用于共享实例（个人凭证覆盖共享凭证）属于合法场景，
        # 不应被"未开放自填地址"挡住。归一化比较（去尾斜杠、忽略大小写）。
        shared_result = await db.execute(
            select(AuthCredentialBinding.target_url).where(
                AuthCredentialBinding.business_type == "jenkins",
                AuthCredentialBinding.owner_scope == "shared",
                AuthCredentialBinding.enabled.is_(True),
                AuthCredentialBinding.del_flag == "0",
            )
        )
        normalized = (base_url or "").strip().rstrip("/").lower()
        for (shared_url,) in shared_result.all():
            if normalized and str(shared_url or "").strip().rstrip("/").lower() == normalized:
                return
        patterns = await JenkinsBindingService.get_personal_allowed_hosts(db)
        if not patterns:
            raise ValueError(
                "个人连接地址仅允许使用共享实例的地址；自填其他地址需管理员在参数设置 "
                "jenkins.personal.allowed_hosts 配置白名单"
            )
        from fnmatch import fnmatch

        if not any(fnmatch(host.lower(), pattern.lower()) for pattern in patterns):
            raise ValueError(f"Jenkins 地址 {host} 不在允许的白名单范围内")

    @staticmethod
    def ensure_default_param_rows(db) -> None:
        """初始化个人地址白名单系统参数（幂等；server.py 启动时调用）。

        默认值为空：用户自填地址能力默认关闭，管理员在参数设置配置白名单后开放。
        """
        exists = (
            db.query(SysConfig).filter(SysConfig.config_key == PERSONAL_ALLOWED_HOSTS_CONFIG_KEY).first()
        )
        if exists:
            return
        db.add(
            SysConfig(
                config_name=PERSONAL_ALLOWED_HOSTS_PARAM_NAME,
                config_key=PERSONAL_ALLOWED_HOSTS_CONFIG_KEY,
                config_value="",
                config_type="N",
                create_by="system",
                remark=PERSONAL_ALLOWED_HOSTS_PARAM_REMARK,
            )
        )
        db.flush()
        logger.info(f"已初始化系统参数 {PERSONAL_ALLOWED_HOSTS_CONFIG_KEY}（默认为空=禁止自填地址）")
