from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.user_config_do import SysUserConfig
from modules.jenkins.entity.do.jenkins_do import JenkinsBuildAudit

# 用户默认连接的 sys_user_config 键（configType/configKey，与 App 默认页面同机制）
DEFAULT_BINDING_CONFIG_TYPE = "jenkins"
DEFAULT_BINDING_CONFIG_KEY = "default_binding"


class JenkinsAuditDao:
    """Jenkins 操作审计数据访问。"""

    @staticmethod
    async def add_audit(
        db: AsyncSession,
        binding_id: int,
        owner_scope: str,
        job_name: str,
        action: str,
        status: str,
        operator: str,
        build_number: int | None = None,
        message: str = "",
    ) -> None:
        """落一条审计记录；审计失败不影响主流程（内部吞异常并记日志）。"""
        from utils.log_util import logger

        try:
            db.add(
                JenkinsBuildAudit(
                    binding_id=binding_id,
                    owner_scope=owner_scope,
                    job_name=job_name,
                    build_number=build_number,
                    action=action,
                    status=status,
                    operator=operator,
                    message=message[:2000],
                )
            )
            await db.flush()
        except Exception as exc:  # noqa: BLE001 —— 审计是旁路能力，失败不阻断业务
            logger.warning(
                f"Jenkins 审计写入失败（不影响主流程）: binding_id={binding_id}，action={action}，错误={exc}"
            )

    @staticmethod
    async def list_audits(
        db: AsyncSession,
        binding_id: int | None,
        job_name: str | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[JenkinsBuildAudit], int]:
        """分页查询审计记录（按时间倒序）。"""
        stmt = select(JenkinsBuildAudit)
        if binding_id is not None:
            stmt = stmt.where(JenkinsBuildAudit.binding_id == binding_id)
        if job_name:
            stmt = stmt.where(JenkinsBuildAudit.job_name.like(f"%{job_name}%"))
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await db.execute(count_stmt)).scalar() or 0
        rows = (
            await db.execute(
                stmt.order_by(JenkinsBuildAudit.audit_id.desc())
                .offset((page_num - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(rows), int(total)


class JenkinsUserConfigDao:
    """用户默认连接的存取（sys_user_config，与 App 默认页面同机制）。"""

    @staticmethod
    async def get_default_binding_id(db: AsyncSession, user_id: int) -> int | None:
        """读取当前用户设置的默认绑定 ID；未设置返回 None。"""
        result = await db.execute(
            select(SysUserConfig).where(
                SysUserConfig.user_id == user_id,
                SysUserConfig.config_type == DEFAULT_BINDING_CONFIG_TYPE,
                SysUserConfig.config_key == DEFAULT_BINDING_CONFIG_KEY,
            )
        )
        row = result.scalars().first()
        if not row or not row.config_value:
            return None
        try:
            return int(str(row.config_value).strip())
        except ValueError:
            return None

    @staticmethod
    async def save_default_binding_id(db: AsyncSession, user_id: int, user_name: str, binding_id: int) -> None:
        """新增或更新当前用户的默认绑定（upsert）。"""
        result = await db.execute(
            select(SysUserConfig).where(
                SysUserConfig.user_id == user_id,
                SysUserConfig.config_type == DEFAULT_BINDING_CONFIG_TYPE,
                SysUserConfig.config_key == DEFAULT_BINDING_CONFIG_KEY,
            )
        )
        row = result.scalars().first()
        now = datetime.now()
        if row:
            row.config_value = str(binding_id)
            row.update_by = user_name
            row.update_time = now
        else:
            db.add(
                SysUserConfig(
                    user_id=user_id,
                    config_type=DEFAULT_BINDING_CONFIG_TYPE,
                    config_key=DEFAULT_BINDING_CONFIG_KEY,
                    config_value=str(binding_id),
                    create_by=user_name,
                    create_time=now,
                    update_by=user_name,
                    update_time=now,
                )
            )
        await db.flush()

    @staticmethod
    async def clear_default_binding(db: AsyncSession, binding_id: int) -> None:
        """删除绑定后清理所有指向它的默认项（幂等，供删除个人连接时调用）。"""
        await db.execute(
            delete(SysUserConfig).where(
                SysUserConfig.config_type == DEFAULT_BINDING_CONFIG_TYPE,
                SysUserConfig.config_key == DEFAULT_BINDING_CONFIG_KEY,
                SysUserConfig.config_value == str(binding_id),
            )
        )
