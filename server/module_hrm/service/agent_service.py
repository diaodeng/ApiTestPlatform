from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.common_vo import DataScopeExpr
from module_hrm.dao.agent_dao import AgentDao
from module_hrm.entity.vo.agent_vo import AgentModel, AgentQueryModel, DeleteAgentModel
from module_hrm.entity.vo.common_vo import CrudResponseModel
from utils.common_util import CamelCaseUtil


class AgentService:
    """
    Agent管理模块服务层（异步）

    说明：detail 类查询方法被 desktop/web_case/工单 AI 等未迁移域在同步上下文调用，
    agent_detail_services / get_agent_detail_services 提供同名同步变体
    （*_sync），同步链路调用变体，待全部域收口后合并（阶段6）。
    """

    @classmethod
    async def get_agent_list_services(
        cls, query_db: AsyncSession, page_object: AgentQueryModel, data_scope_sql: DataScopeExpr | None = None
    ):
        """
        获取agent列表信息service
        :param query_db: 异步orm对象
        :param page_object: 分页查询参数对象
        :param data_scope_sql: 数据权限对应的查询sql语句
        :return: Agent列表信息对象
        """
        agent_list_result = await AgentDao.get_agent_list(query_db, page_object, data_scope_sql)

        return agent_list_result

    @classmethod
    async def add_agent_services(cls, query_db: AsyncSession, page_object: AgentModel):
        """
        新增Agent信息service
        :param query_db: 异步orm对象
        :param page_object: 新增Agent对象
        :return: 新增Agent校验结果
        """

        try:
            if not page_object.agent_code:
                result = {"is_success": False, "message": "agent_code不能为空"}
                return CrudResponseModel(**result)
            agent_info = await AgentDao.get_agent_by_code(query_db, page_object.agent_code)
            if agent_info:
                result = {"is_success": False, "message": "agent已存在"}
            else:
                await AgentDao.add_agent_dao(query_db, page_object)
                await query_db.commit()
                result = {"is_success": True, "message": "新增成功"}
        except Exception as e:
            await query_db.rollback()
            raise e

        return CrudResponseModel(**result)

    @classmethod
    async def edit_agent_services(cls, query_db: AsyncSession, agent_object: AgentModel):
        """
        编辑Agent信息service
        :param query_db: 异步orm对象
        :param agent_object: 编辑Agent对象
        :return: 编辑Agent校验结果
        """
        if not agent_object.agent_id:
            result = {"is_success": False, "message": "Agent不存在"}
            return CrudResponseModel(**result)
        edit_agent = agent_object.model_dump(exclude_unset=True)
        info = await cls.agent_detail_services(query_db, agent_object.agent_id)
        if info:
            try:
                await AgentDao.edit_agent_dao(query_db, edit_agent)
                await query_db.commit()
                result = {"is_success": True, "message": "更新成功"}
            except Exception as e:
                await query_db.rollback()
                raise e
        else:
            result = {"is_success": False, "message": "Agent不存在"}

        return CrudResponseModel(**result)

    @classmethod
    async def edit_agent_services_controller(cls, query_db: AsyncSession, agent_object: AgentModel):
        """
        编辑Agent信息service（qtr 长连接控制器链路）
        :param query_db: 异步orm对象
        :param agent_object: 编辑Agent对象
        :return: 编辑Agent校验结果
        """
        edit_agent = agent_object.model_dump(exclude_unset=True)
        if not agent_object.agent_id:
            result = {"is_success": False, "message": "Agent不存在"}
            return CrudResponseModel(**result)
        info = await cls.agent_detail_services_controller(query_db, agent_object.agent_id)
        if info:
            try:
                await AgentDao.edit_agent_dao_controller(query_db, edit_agent)
                await query_db.commit()
                result = {"is_success": True, "message": "更新成功"}
            except Exception as e:
                await query_db.rollback()
                raise e
        else:
            result = {"is_success": False, "message": "Agent不存在"}

        return CrudResponseModel(**result)

    @classmethod
    async def delete_agent_services(cls, query_db: AsyncSession, page_object: DeleteAgentModel):
        """
        删除Agent信息service
        :param query_db: 异步orm对象
        :param page_object: 删除Agent对象
        :return: 删除Agent校验结果
        """

        try:
            for agent_id in page_object.agent_ids:
                await AgentDao.delete_agent_dao(
                    query_db,
                    AgentModel(
                        agent_id=int(agent_id), update_time=page_object.update_time, update_by=page_object.update_by
                    ),
                )
            await query_db.commit()
            result = {"is_success": True, "message": "删除成功"}
        except Exception as e:
            await query_db.rollback()
            raise e

        return CrudResponseModel(**result)

    @classmethod
    async def agent_detail_services(cls, query_db: AsyncSession, id: int) -> AgentModel:
        """
        获取Agent详细信息service（异步链路）
        :param query_db: 异步orm对象
        :param id: AgentId
        :return: AgentId对应的信息
        """
        agent = await AgentDao.get_agent_by_id(query_db, agent_id=id)
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result

    @classmethod
    def agent_detail_services_sync(cls, query_db, id: int) -> AgentModel:
        """
        获取Agent详细信息service（同步链路，供未迁移域过渡使用）
        :param query_db: 同步orm对象
        :param id: AgentId
        :return: AgentId对应的信息
        """
        from module_hrm.entity.do.agent_do import QtrAgent

        agent = query_db.query(QtrAgent).filter(QtrAgent.agent_id == id, QtrAgent.del_flag == 1).first()
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result

    @classmethod
    async def agent_detail_services_controller(cls, query_db: AsyncSession, id: int) -> AgentModel:
        """
        获取Agent详细信息service（qtr 长连接控制器链路）
        :param query_db: 异步orm对象
        :param id: AgentId
        :return: AgentId对应的信息
        """
        agent = await AgentDao.get_agent_by_id_controller(query_db, agent_id=id)
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result

    @classmethod
    async def get_agent_detail_services(cls, query_db: AsyncSession, agent_code: str) -> AgentModel:
        """
        获取Agent详细信息service（异步链路）
        :param query_db: 异步orm对象
        :param agent_code: AgentCode
        :return: AgentCode对应的信息
        """
        agent = await AgentDao.get_agent_by_code(query_db, agent_code=agent_code)
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result

    @classmethod
    def get_agent_detail_services_sync(cls, query_db, agent_code: str) -> AgentModel:
        """
        获取Agent详细信息service（同步链路，供未迁移域过渡使用）
        :param query_db: 同步orm对象
        :param agent_code: AgentCode
        :return: AgentCode对应的信息
        """
        from module_hrm.entity.do.agent_do import QtrAgent

        agent = query_db.query(QtrAgent).filter(QtrAgent.agent_code == agent_code, QtrAgent.del_flag == 1).first()
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result

    @classmethod
    async def get_agent_detail_services_controller(cls, query_db: AsyncSession, agent_code: str) -> AgentModel:
        """
        获取Agent详细信息service（qtr 长连接控制器链路）
        :param query_db: 异步orm对象
        :param agent_code: AgentCode
        :return: AgentCode对应的信息
        """
        agent = await AgentDao.get_agent_by_code_controller(query_db, agent_code=agent_code)
        result = AgentModel(**CamelCaseUtil.transform_result(agent))

        return result
