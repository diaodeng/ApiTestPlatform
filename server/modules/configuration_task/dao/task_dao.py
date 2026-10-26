"""配置任务、版本和运行数据访问层；只封装查询和持久化。"""

import json
from datetime import datetime

from sqlalchemy import Select, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskCredentialMapping,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun


class ConfigurationTaskDao:
    """配置任务定义数据访问。"""

    @classmethod
    async def get_task(cls, db: AsyncSession, task_id: int) -> ConfigurationTask | None:
        """按任务 ID 查询任务实体。"""
        stmt = select(ConfigurationTask).where(ConfigurationTask.task_id == task_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_tasks(cls, db: AsyncSession, keyword: str = "", limit: int = 50) -> list[ConfigurationTask]:
        """按关键词查询任务列表，倒序返回。"""
        stmt = select(ConfigurationTask)
        if keyword:
            stmt = stmt.where(ConfigurationTask.task_name.like(f"%{keyword}%"))
        stmt = stmt.order_by(ConfigurationTask.create_time.desc()).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_task(cls, db: AsyncSession, values: dict) -> ConfigurationTask:
        """新增任务实体并刷新数据库状态。"""
        row = ConfigurationTask(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_task(cls, db: AsyncSession, task_id: int, values: dict) -> bool:
        """按任务 ID 更新任务实体。"""
        update_values = {**values, "update_time": datetime.now()}
        stmt = update(ConfigurationTask).where(ConfigurationTask.task_id == task_id).values(**update_values)
        return (await db.execute(stmt)).rowcount == 1


class ConfigurationTaskVersionDao:
    """配置任务版本数据访问。"""

    @classmethod
    async def get_version(cls, db: AsyncSession, version_id: int) -> ConfigurationTaskVersion | None:
        """按版本 ID 查询版本实体。"""
        stmt = select(ConfigurationTaskVersion).where(ConfigurationTaskVersion.version_id == version_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_by_task_and_no(
        cls, db: AsyncSession, task_id: int, version_no: int
    ) -> ConfigurationTaskVersion | None:
        """按任务和版本号精确查询版本。"""
        stmt = select(ConfigurationTaskVersion).where(
            ConfigurationTaskVersion.task_id == task_id, ConfigurationTaskVersion.version_no == version_no
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_versions(cls, db: AsyncSession, task_id: int, limit: int = 50) -> list[ConfigurationTaskVersion]:
        """按任务查询版本列表，版本号倒序。"""
        stmt = (
            select(ConfigurationTaskVersion)
            .where(ConfigurationTaskVersion.task_id == task_id)
            .order_by(ConfigurationTaskVersion.version_no.desc())
            .limit(limit)
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_max_version_no(cls, db: AsyncSession, task_id: int) -> int:
        """查询任务当前最大版本号，无版本时返回 0。"""
        stmt = (
            select(ConfigurationTaskVersion)
            .where(ConfigurationTaskVersion.task_id == task_id)
            .order_by(ConfigurationTaskVersion.version_no.desc())
        )
        max_no = (await db.execute(stmt)).scalars().first()
        return int(max_no.version_no) if max_no else 0

    @classmethod
    async def add_version(cls, db: AsyncSession, values: dict) -> ConfigurationTaskVersion:
        """新增版本实体并刷新数据库状态。"""
        row = ConfigurationTaskVersion(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_version(cls, db: AsyncSession, version_id: int, values: dict) -> bool:
        """按版本 ID 更新版本实体。"""
        update_values = {**values, "update_time": datetime.now()}
        stmt = (
            update(ConfigurationTaskVersion)
            .where(ConfigurationTaskVersion.version_id == version_id)
            .values(**update_values)
        )
        return (await db.execute(stmt)).rowcount == 1

    @classmethod
    async def delete_version(cls, db: AsyncSession, version_id: int) -> bool:
        """按版本 ID 物理删除版本实体；仅服务层确认无运行引用的草稿可调用。"""
        result = await db.execute(
            delete(ConfigurationTaskVersion).where(ConfigurationTaskVersion.version_id == version_id)
        )
        return result.rowcount == 1


class ConfigurationTaskRunDao:
    """配置任务运行数据访问。"""

    @classmethod
    async def count_runs_by_version(cls, db: AsyncSession, version_id: int) -> int:
        """统计引用指定版本的运行记录数，用于撤销发布/删除前置校验。"""
        stmt = select(ConfigurationTaskRun).where(ConfigurationTaskRun.task_version_id == version_id)
        return len((await db.execute(stmt)).scalars().all())

    @classmethod
    async def count_runs_by_version_and_trigger(
        cls, db: AsyncSession, version_id: int, trigger_type: str
    ) -> int:
        """按触发类型统计引用指定版本的运行记录数。"""
        stmt = select(ConfigurationTaskRun).where(
            ConfigurationTaskRun.task_version_id == version_id,
            ConfigurationTaskRun.trigger_type == trigger_type,
        )
        return len((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_debug_run_ids_by_version(cls, db: AsyncSession, version_id: int) -> list[int]:
        """查询引用指定版本的调试运行 ID 列表，供草稿删除级联清理。"""
        stmt = select(ConfigurationTaskRun.task_run_id).where(
            ConfigurationTaskRun.task_version_id == version_id,
            ConfigurationTaskRun.trigger_type == "debug",
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def delete_runs(cls, db: AsyncSession, task_run_ids: list[int]) -> int:
        """按运行 ID 列表物理删除运行记录；仅服务层确认可级联清理时调用。"""
        if not task_run_ids:
            return 0
        result = await db.execute(
            delete(ConfigurationTaskRun).where(ConfigurationTaskRun.task_run_id.in_(task_run_ids))
        )
        return result.rowcount

    @classmethod
    async def get_active_by_agent(cls, db: AsyncSession, agent_code: str) -> ConfigurationTaskRun | None:
        """查询 Agent 当前未完成的运行，用于同 Agent 并发租约限制。"""
        stmt = (
            select(ConfigurationTaskRun)
            .where(
                ConfigurationTaskRun.agent_code == agent_code,
                ConfigurationTaskRun.status == "RUNNING",
            )
            .order_by(ConfigurationTaskRun.create_time.desc())
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_last_success_agent_by_binding(
        cls, db: AsyncSession, binding_id: int | str
    ) -> str:
        """查询最近一次成功使用该凭证绑定的运行的 agent_code，供浏览器刷新做会话亲和。

        运行的 run_params_json.credentialBindingId 记录了本次运行使用的绑定；
        取最新一条 SUCCESS 运行的 agent_code，表示该 Agent 机器的网络出身
        与凭证会话一致（rta-os 网关按客户端出身判定）。查不到返回空串。
        JSON 匹配双形态兼容：项目统一紧凑序列化（`"key":"v"`，无空格），
        兼容带空格形态防历史数据差异。
        """
        binding_text = str(binding_id)
        markers = (
            f'"credentialBindingId":"{binding_text}"',
            f'"credentialBindingId": "{binding_text}"',
        )
        conditions = [ConfigurationTaskRun.run_params_json.like(f"%{m}%") for m in markers]
        stmt = (
            select(ConfigurationTaskRun.agent_code)
            .where(
                ConfigurationTaskRun.status == "SUCCESS",
                or_(*conditions),
            )
            .order_by(ConfigurationTaskRun.create_time.desc())
            .limit(1)
        )
        row = (await db.execute(stmt)).first()
        return str(row[0]) if row and row[0] else ""

    @classmethod
    async def has_running_run_by_binding(cls, db: AsyncSession, binding_id: int | str) -> bool:
        """查询该凭证绑定是否存在运行中的配置任务，供浏览器刷新做"凭证忙"跳过检查。"""
        binding_text = str(binding_id)
        markers = (
            f'"credentialBindingId":"{binding_text}"',
            f'"credentialBindingId": "{binding_text}"',
        )
        conditions = [ConfigurationTaskRun.run_params_json.like(f"%{m}%") for m in markers]
        stmt = (
            select(ConfigurationTaskRun.task_run_id)
            .where(
                ConfigurationTaskRun.status == "RUNNING",
                or_(*conditions),
            )
            .limit(1)
        )
        return (await db.execute(stmt)).first() is not None

    @classmethod
    async def get_run(cls, db: AsyncSession, task_run_id: int) -> ConfigurationTaskRun | None:
        """按运行 ID 查询运行实体。"""
        stmt = select(ConfigurationTaskRun).where(ConfigurationTaskRun.task_run_id == task_run_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_runs(
        cls,
        db: AsyncSession,
        task_id: int | None = None,
        agent_code: str | None = None,
        status: str | None = None,
        limit: int = 50,
        trigger_type: str | None = None,
    ) -> list[ConfigurationTaskRun]:
        """按任务、Agent、状态和触发类型查询运行列表，创建时间倒序。"""
        stmt = select(ConfigurationTaskRun)
        if task_id:
            stmt = stmt.where(ConfigurationTaskRun.task_id == task_id)
        if agent_code:
            stmt = stmt.where(ConfigurationTaskRun.agent_code == agent_code)
        if status:
            stmt = stmt.where(ConfigurationTaskRun.status == status)
        if trigger_type:
            stmt = stmt.where(ConfigurationTaskRun.trigger_type == trigger_type)
        stmt = stmt.order_by(ConfigurationTaskRun.create_time.desc()).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def build_run_stmt(
        cls,
        task_id: int | None = None,
        agent_code: str | None = None,
        status: str | None = None,
        trigger_type: str | None = None,
    ) -> Select:
        """构造运行列表查询语句（条件为空时按未传处理，创建时间倒序）。

        供普通列表与分页查询共用，保证两种查询方式的筛选口径一致。
        """
        stmt = select(ConfigurationTaskRun)
        if task_id:
            stmt = stmt.where(ConfigurationTaskRun.task_id == task_id)
        if agent_code:
            stmt = stmt.where(ConfigurationTaskRun.agent_code == agent_code)
        if status:
            stmt = stmt.where(ConfigurationTaskRun.status == status)
        if trigger_type:
            stmt = stmt.where(ConfigurationTaskRun.trigger_type == trigger_type)
        return stmt.order_by(ConfigurationTaskRun.create_time.desc())

    @classmethod
    async def add_run(cls, db: AsyncSession, values: dict) -> ConfigurationTaskRun:
        """新增运行实体并刷新数据库状态。"""
        row = ConfigurationTaskRun(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_run(cls, db: AsyncSession, task_run_id: int, values: dict) -> bool:
        """按运行 ID 更新运行实体。"""
        update_values = {**values, "update_time": datetime.now()}
        stmt = (
            update(ConfigurationTaskRun)
            .where(ConfigurationTaskRun.task_run_id == task_run_id)
            .values(**update_values)
        )
        return (await db.execute(stmt)).rowcount == 1


def load_json_object(raw: str | None) -> dict:
    """安全解析 JSON 对象，解析失败返回空字典。"""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def load_json_list(raw: str | None) -> list:
    """安全解析 JSON 数组，解析失败返回空列表。"""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


class ConfigurationTaskCredentialMappingDao:
    """任务系统凭证映射数据访问。"""

    @classmethod
    async def list_by_task(cls, db: AsyncSession, task_id: int) -> list[ConfigurationTaskCredentialMapping]:
        """查询任务的全部映射，按 system_key 排序。"""
        stmt = (
            select(ConfigurationTaskCredentialMapping)
            .where(ConfigurationTaskCredentialMapping.task_id == task_id)
            .order_by(ConfigurationTaskCredentialMapping.system_key.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def delete_by_task(cls, db: AsyncSession, task_id: int) -> int:
        """删除任务的全部映射（批量替换式保存的前置清理）。"""
        result = await db.execute(
            delete(ConfigurationTaskCredentialMapping).where(ConfigurationTaskCredentialMapping.task_id == task_id)
        )
        return result.rowcount

    @classmethod
    async def add_mappings(
        cls, db: AsyncSession, values_list: list[dict]
    ) -> list[ConfigurationTaskCredentialMapping]:
        """批量新增映射实体。"""
        rows = [ConfigurationTaskCredentialMapping(**values) for values in values_list]
        db.add_all(rows)
        await db.flush()
        return rows
