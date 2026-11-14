from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.jenkins.entity.do.jenkins_do import JenkinsBuildAudit, JenkinsInstance


class JenkinsInstanceDao:
    """Jenkins 实例数据访问：只做查询与持久化，不做连通性等业务动作。"""

    @staticmethod
    async def get_instance(db: AsyncSession, instance_id: int) -> JenkinsInstance | None:
        """按主键取未删除的实例。"""
        result = await db.execute(
            select(JenkinsInstance).where(
                JenkinsInstance.instance_id == instance_id,
                JenkinsInstance.del_flag == "0",
            )
        )
        return result.scalars().first()

    @staticmethod
    async def list_instances(
        db: AsyncSession, instance_name: str | None = None, enabled: bool | None = None
    ) -> list[JenkinsInstance]:
        """按名称模糊与启用状态过滤实例列表（管理端数据量小，不分页查询）。"""
        stmt = select(JenkinsInstance).where(JenkinsInstance.del_flag == "0")
        if instance_name:
            stmt = stmt.where(JenkinsInstance.instance_name.like(f"%{instance_name}%"))
        if enabled is not None:
            stmt = stmt.where(JenkinsInstance.enabled == enabled)
        stmt = stmt.order_by(JenkinsInstance.instance_id.desc())
        result = await db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def get_by_name(db: AsyncSession, instance_name: str) -> JenkinsInstance | None:
        """按名称精确查询（新增/改名时的重名校验）。"""
        result = await db.execute(
            select(JenkinsInstance).where(
                JenkinsInstance.instance_name == instance_name,
                JenkinsInstance.del_flag == "0",
            )
        )
        return result.scalars().first()

    @staticmethod
    async def add_instance(db: AsyncSession, instance: JenkinsInstance) -> JenkinsInstance:
        """新增实例。"""
        db.add(instance)
        await db.flush()
        return instance

    @staticmethod
    async def delete_instance(db: AsyncSession, instance: JenkinsInstance) -> None:
        """逻辑删除实例。"""
        instance.del_flag = "2"
        instance.enabled = False
        instance.update_time = datetime.now()
        await db.flush()

    @staticmethod
    async def delete_audits(db: AsyncSession, instance_id: int) -> None:
        """删除实例时同步清理其审计记录（审计随实例生命周期，不跨实例保留）。"""
        await db.execute(delete(JenkinsBuildAudit).where(JenkinsBuildAudit.instance_id == instance_id))


class JenkinsBuildAuditDao:
    """Jenkins 操作审计数据访问。"""

    @staticmethod
    async def add_audit(
        db: AsyncSession,
        instance_id: int,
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
                    instance_id=instance_id,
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
                f"Jenkins 审计写入失败（不影响主流程）: instance_id={instance_id}，action={action}，错误={exc}"
            )

    @staticmethod
    async def list_audits(
        db: AsyncSession,
        instance_id: int | None,
        job_name: str | None,
        page_num: int,
        page_size: int,
    ) -> tuple[list[JenkinsBuildAudit], int]:
        """分页查询审计记录（按时间倒序）。"""
        from sqlalchemy import func

        stmt = select(JenkinsBuildAudit)
        if instance_id is not None:
            stmt = stmt.where(JenkinsBuildAudit.instance_id == instance_id)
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
