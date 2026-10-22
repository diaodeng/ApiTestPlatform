from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.vo.common_vo import DataScopeExpr
from module_hrm.entity.do.agent_do import QtrAgent
from module_hrm.entity.vo.agent_vo import AgentModel, AgentQueryModel
from utils.page_util import AsyncPageUtil


class AgentDao:
    """
    Agent管理模块数据库操作层（异步）

    说明：get_agent_by_id / get_agent_by_code 为跨模块共享热路径（desktop/web_case、
    工单 AI、配置任务等未迁移域的同步链路仍以同步 Session 调用），保留会话双态；
    其余方法仅服务已异步化的 Agent 域内链路。全部域收口后删除同步分支（阶段6）。
    """

    @classmethod
    async def get_agent_by_id(cls, db, agent_id: int):
        """
        根据agent_id获取在用Agent信息（会话类型自适应）
        :param db: orm对象（同步 Session 或 AsyncSession）
        :param agent_id: AgentId
        :return: 在用Agent信息对象
        """
        if isinstance(db, AsyncSession):
            stmt = select(QtrAgent).where(QtrAgent.agent_id == agent_id, QtrAgent.del_flag == 1)
            return (await db.execute(stmt)).scalars().first()

        return db.query(QtrAgent).filter(QtrAgent.agent_id == agent_id, QtrAgent.del_flag == 1).first()

    @classmethod
    async def get_agent_by_code(cls, db, agent_code: str):
        """
        根据agent_code获取在用Agent信息（会话类型自适应）
        :param db: orm对象（同步 Session 或 AsyncSession）
        :param agent_code: AgentCode
        :return: 在用Agent信息对象
        """
        if isinstance(db, AsyncSession):
            stmt = select(QtrAgent).where(QtrAgent.agent_code == agent_code, QtrAgent.del_flag == 1)
            return (await db.execute(stmt)).scalars().first()

        return db.query(QtrAgent).filter(QtrAgent.agent_code == agent_code, QtrAgent.del_flag == 1).first()


    @classmethod
    async def list_online_agents(cls, db: AsyncSession | Session, limit: int = 5):
        """查询在线 Agent（status=2 在线，del_flag=1 存在），按 agent_code 排序。

        供浏览器凭证自刷新等调度场景做"无亲和记录时"的回退选择；
        DB status 由心跳维护，可能滞后于真实连接，最终以下发结果为准。
        :return: 在线 Agent 实体列表（最多 limit 条）
        """
        stmt = (
            select(QtrAgent)
            .where(QtrAgent.status == 2, QtrAgent.del_flag == 1)
            .order_by(QtrAgent.agent_code)
            .limit(limit)
        )
        if isinstance(db, AsyncSession):
            return list((await db.execute(stmt)).scalars().all())
        return (
            list(
                db.query(QtrAgent)
                .filter(QtrAgent.status == 2, QtrAgent.del_flag == 1)
                .order_by(QtrAgent.agent_code)
                .limit(limit)
                .all()
            )
        )

    @classmethod
    async def get_agent_by_id_controller(cls, db: AsyncSession, agent_id: int):
        """
        根据agent_id获取在用Agent信息（qtr 长连接控制器链路）
        :param db: 异步orm对象
        :param agent_id: AgentId
        :return: 在用Agent信息对象
        """
        stmt = select(QtrAgent).where(QtrAgent.agent_id == agent_id, QtrAgent.del_flag == 1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_agent_by_code_controller(cls, db: AsyncSession, agent_code: str):
        """
        根据agent_code获取在用Agent信息（qtr 长连接控制器链路）
        :param db: 异步orm对象
        :param agent_code: AgentCode
        :return: 在用Agent信息对象
        """
        stmt = select(QtrAgent).where(QtrAgent.agent_code == agent_code, QtrAgent.del_flag == 1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_agent_list(cls, db: AsyncSession, page_object: AgentQueryModel, data_scope_sql: DataScopeExpr | None):
        """
        用于获取Agent列表的工具方法
        :param db: 异步orm对象
        :return: Agent的信息对象
        """
        stmt = select(QtrAgent).where(
            QtrAgent.del_flag == 1,
            QtrAgent.agent_code == page_object.agent_code if page_object.agent_code else True,
            QtrAgent.agent_name == page_object.agent_name if page_object.agent_name else True,
            QtrAgent.status == page_object.status if page_object.status else True,
        )
        if data_scope_sql is not None:
            stmt = stmt.where(data_scope_sql)

        stmt = stmt.order_by(QtrAgent.agent_id)

        agent_list = await AsyncPageUtil.paginate(
            db, stmt, page_object.page_num, page_object.page_size, page_object.is_page
        )

        return agent_list

    @classmethod
    async def add_agent_dao(cls, db: AsyncSession, agent: AgentModel):
        """
        新增Agent数据库操作
        :param db: 异步orm对象
        :param agent: Agent对象
        :return: 新增后的Agent orm 对象（含主键）
        """
        db_agent = QtrAgent(**agent.model_dump())
        db.add(db_agent)
        await db.flush()

        return db_agent

    @classmethod
    async def edit_agent_dao(cls, db: AsyncSession, agent: dict):
        """
        编辑Agent数据库操作
        :param db: 异步orm对象
        :param agent: 需要更新的Agent字典
        :return: 编辑校验结果
        """
        await db.execute(update(QtrAgent).where(QtrAgent.agent_id == agent.get("agent_id")).values(**agent))

    @classmethod
    async def edit_agent_dao_controller(cls, db: AsyncSession, agent: dict):
        """
        编辑Agent数据库操作（qtr 长连接控制器链路）
        :param db: 异步orm对象
        :param agent: 需要更新的Agent字典
        :return: 编辑校验结果
        """
        await db.execute(update(QtrAgent).where(QtrAgent.agent_id == agent.get("agent_id")).values(**agent))

    @classmethod
    async def delete_agent_dao(cls, db: AsyncSession, agent: AgentModel):
        """
        删除Agent数据库操作（逻辑删除）
        :param db: 异步orm对象
        :param agent: Agent对象
        :return:
        """
        await db.execute(
            update(QtrAgent)
            .where(QtrAgent.agent_id == agent.agent_id)
            .values(del_flag="2", update_by=agent.update_by, update_time=agent.update_time)
        )
