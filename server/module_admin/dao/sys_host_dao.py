from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.host_manage_do import SysHostEntry
from module_admin.entity.vo.host_manage_vo import HostEntryModel


class SysHostDao:
    """
    Host 管理模块数据库操作层（异步）：只封装查询与持久化，不含业务状态机。
    """

    @classmethod
    async def get_entry_by_id(cls, db: AsyncSession, entry_id: int):
        """
        根据主键获取条目。
        :param db: 异步orm会话
        :param entry_id: 条目主键
        :return: SysHostEntry 或 None
        """
        return (
            await db.execute(select(SysHostEntry).where(SysHostEntry.entry_id == entry_id))
        ).scalars().first()

    @classmethod
    async def get_entry_by_unique_key(
        cls, db: AsyncSession, target_type: str, agent_code: str, hostname: str, ip: str
    ):
        """
        按唯一键（目标 + 域名 + IP）获取条目，用于新增查重与唯一键冲突提示。
        """
        return (
            await db.execute(
                select(SysHostEntry).where(
                    SysHostEntry.target_type == target_type,
                    SysHostEntry.agent_code == agent_code,
                    SysHostEntry.hostname == hostname,
                    SysHostEntry.ip == ip,
                )
            )
        ).scalars().first()

    @classmethod
    async def get_entries_by_target(cls, db: AsyncSession, target_type: str, agent_code: str = ''):
        """
        获取某目标下的全部条目（含停用），按域名、IP 排序，供合并与列表使用。
        """
        return (
            await db.execute(
                select(SysHostEntry)
                .where(
                    SysHostEntry.target_type == target_type,
                    SysHostEntry.agent_code == agent_code,
                )
                .order_by(SysHostEntry.hostname, SysHostEntry.ip)
            )
        ).scalars().all()

    @classmethod
    async def get_enabled_entries_by_target(
        cls, db: AsyncSession, target_type: str, agent_code: str = ''
    ) -> list[HostEntryModel]:
        """
        获取某目标下启用的条目列表（供 Agent 上线拉取恢复与增量合并）。
        """
        rows = (
            await db.execute(
                select(SysHostEntry)
                .where(
                    SysHostEntry.target_type == target_type,
                    SysHostEntry.agent_code == agent_code,
                    SysHostEntry.enabled == 1,
                )
                .order_by(SysHostEntry.hostname, SysHostEntry.ip)
            )
        ).scalars().all()
        return [HostEntryModel.model_validate(row) for row in rows]

    @classmethod
    async def add_entry_dao(cls, db: AsyncSession, entry: SysHostEntry):
        """
        新增条目持久化。
        """
        db.add(entry)
        await db.flush()
        return entry

    @classmethod
    async def delete_entry_dao(cls, db: AsyncSession, entry_id: int):
        """
        按主键删除条目。
        """
        await db.execute(delete(SysHostEntry).where(SysHostEntry.entry_id == entry_id))

    @classmethod
    async def exists_entry(cls, db: AsyncSession, entry_id: int) -> bool:
        """
        判断条目是否存在。
        """
        stmt = select(exists().where(SysHostEntry.entry_id == entry_id))
        return bool((await db.execute(stmt)).scalar())
