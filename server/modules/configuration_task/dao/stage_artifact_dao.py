"""阶段与产物数据访问层；只封装查询和持久化。"""

import json
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.configuration_task.entity.do.stage_artifact_do import (
    ConfigurationTaskStage,
    TaskArtifact,
    TaskRunStage,
)


def load_json_list(raw: str | None) -> list:
    """安全解析 JSON 数组，解析失败返回空列表。"""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


class ConfigurationTaskStageDao:
    """版本阶段与运行阶段数据访问。"""

    @classmethod
    async def list_version_stages(cls, db: AsyncSession, version_id: int) -> list[ConfigurationTaskStage]:
        """按版本查询阶段定义，阶段顺序升序。"""
        stmt = (
            select(ConfigurationTaskStage)
            .where(ConfigurationTaskStage.version_id == version_id)
            .order_by(ConfigurationTaskStage.stage_order.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def replace_version_stages(
        cls, db: AsyncSession, version_id: int, stages: list[dict]
    ) -> list[ConfigurationTaskStage]:
        """删除并重建版本阶段定义；仅在版本草稿阶段由服务层调用。"""
        await cls.delete_version_stages(db, version_id)
        rows = [ConfigurationTaskStage(**stage) for stage in stages]
        db.add_all(rows)
        await db.flush()
        return rows

    @classmethod
    async def delete_version_stages(cls, db: AsyncSession, version_id: int) -> None:
        """按版本删除阶段定义。"""
        await db.execute(delete(ConfigurationTaskStage).where(ConfigurationTaskStage.version_id == version_id))

    @classmethod
    async def list_run_stages(cls, db: AsyncSession, task_run_id: int) -> list[TaskRunStage]:
        """按运行查询阶段实例，阶段顺序升序。"""
        stmt = (
            select(TaskRunStage)
            .where(TaskRunStage.task_run_id == task_run_id)
            .order_by(TaskRunStage.stage_order.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_run_stage(cls, db: AsyncSession, run_stage_id: int) -> TaskRunStage | None:
        """按运行阶段 ID 查询实体。"""
        stmt = select(TaskRunStage).where(TaskRunStage.run_stage_id == run_stage_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_run_stage_by_run_and_key(
        cls, db: AsyncSession, task_run_id: int, stage_key: str
    ) -> TaskRunStage | None:
        """按运行和阶段标识查询实体。"""
        stmt = select(TaskRunStage).where(
            TaskRunStage.task_run_id == task_run_id, TaskRunStage.stage_key == stage_key
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_run_stages(cls, db: AsyncSession, stages: list[dict]) -> list[TaskRunStage]:
        """批量写入运行阶段快照。"""
        rows = [TaskRunStage(**stage) for stage in stages]
        db.add_all(rows)
        await db.flush()
        return rows

    @classmethod
    async def update_run_stage(cls, db: AsyncSession, run_stage_id: int, values: dict) -> bool:
        """按运行阶段 ID 更新实体。"""
        update_values = {**values, "update_time": datetime.now()}
        stmt = update(TaskRunStage).where(TaskRunStage.run_stage_id == run_stage_id).values(**update_values)
        return (await db.execute(stmt)).rowcount == 1

    @classmethod
    async def delete_run_stages(cls, db: AsyncSession, task_run_id: int) -> int:
        """按运行删除阶段快照；仅服务层确认可级联清理（如草稿删除调试运行）时调用。"""
        result = await db.execute(delete(TaskRunStage).where(TaskRunStage.task_run_id == task_run_id))
        return result.rowcount


class TaskArtifactDao:
    """运行产物数据访问。"""

    @classmethod
    async def add_artifact(cls, db: AsyncSession, values: dict) -> TaskArtifact:
        """新增产物引用并刷新数据库状态。"""
        row = TaskArtifact(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def list_artifacts(cls, db: AsyncSession, task_run_id: int) -> list[TaskArtifact]:
        """按运行查询产物列表，创建时间升序。"""
        stmt = (
            select(TaskArtifact)
            .where(TaskArtifact.task_run_id == task_run_id)
            .order_by(TaskArtifact.create_time.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def update_artifact(cls, db: AsyncSession, artifact_id: int, values: dict) -> bool:
        """按主键更新产物字段（如可用状态恢复），返回是否命中。"""
        row = await db.get(TaskArtifact, artifact_id)
        if not row:
            return False
        for key, value in values.items():
            setattr(row, key, value)
        await db.flush()
        return True

    @classmethod
    async def list_artifacts_by_resource(
        cls, db: AsyncSession, resource_id: int, limit: int = 200
    ) -> list[TaskArtifact]:
        """按资源查询引用它的产物，用于删除引用保护。"""
        stmt = select(TaskArtifact).where(TaskArtifact.resource_id == resource_id).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_artifact_by_evidence_identity(
        cls,
        db: AsyncSession,
        task_run_id: int,
        run_stage_id: int | None,
        step_id: str,
        evidence_key: str,
        sequence_no: int,
        sha256: str,
    ) -> TaskArtifact | None:
        """按运行阶段、稳定步骤、证据键、序号和摘要查询产物引用。"""
        stmt = select(TaskArtifact).where(
            TaskArtifact.task_run_id == task_run_id,
            TaskArtifact.step_id == (step_id or ""),
            TaskArtifact.evidence_key == (evidence_key or ""),
            TaskArtifact.sequence_no == sequence_no,
            TaskArtifact.sha256 == (sha256 or ""),
        )
        if run_stage_id is None:
            stmt = stmt.where(TaskArtifact.run_stage_id.is_(None))
        else:
            stmt = stmt.where(TaskArtifact.run_stage_id == run_stage_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_artifact(cls, db: AsyncSession, artifact_id: int) -> TaskArtifact | None:
        """按产物 ID 查询实体。"""
        stmt = select(TaskArtifact).where(TaskArtifact.artifact_id == artifact_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def delete_artifacts_by_run(cls, db: AsyncSession, task_run_id: int) -> int:
        """按运行删除产物引用记录；仅服务层确认可级联清理（如草稿删除调试运行）时调用。

        只删除引用元数据，Agent 本地文件由保留期维护任务按资源过期策略处理。
        """
        result = await db.execute(delete(TaskArtifact).where(TaskArtifact.task_run_id == task_run_id))
        return result.rowcount

    @classmethod
    async def delete_artifacts_by_run_ids(cls, db: AsyncSession, task_run_ids: list[int]) -> int:
        """按运行 ID 列表批量删除产物引用记录；空列表直接返回 0。"""
        if not task_run_ids:
            return 0
        result = await db.execute(delete(TaskArtifact).where(TaskArtifact.task_run_id.in_(task_run_ids)))
        return result.rowcount
