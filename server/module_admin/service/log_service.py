import logging

from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.dao.log_dao import LoginLogDao, OperationLogDao
from module_admin.entity.do.log_do import SysLogininfor, SysOperLog
from module_admin.entity.vo.common_vo import CrudResponseModel
from module_admin.entity.vo.log_vo import (
    DeleteLoginLogModel,
    DeleteOperLogModel,
    LogininforModel,
    LoginLogPageQueryModel,
    LoginLogQueryModel,
    OperLogModel,
    OperLogPageQueryModel,
    OperLogQueryModel,
    QueryLoggerModel,
    SetLoggerLevelModel,
    UnlockUser,
)
from module_admin.service.dict_service import DictDataService, Request
from utils.async_io_util import run_blocking
from utils.common_util import export_list2excel
from utils.log_util import get_loguru_level, set_log_level


class OperationLogService:
    """
    操作日志管理模块服务层
    """

    @classmethod
    async def get_operation_log_list_services(
        cls, query_db: AsyncSession, query_object: OperLogPageQueryModel, is_page: bool = False
    ):
        """
        获取操作日志列表信息service
        :param query_db: orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否开启分页
        :return: 操作日志列表信息对象
        """
        operation_log_list_result = await OperationLogDao.get_operation_log_list(query_db, query_object, is_page)

        return operation_log_list_result

    @classmethod
    async def add_operation_log_services(cls, query_db: AsyncSession, page_object: OperLogModel):
        """
        新增操作日志service（会话类型自适应）
        - AsyncSession：异步链路直接落库；
        - 同步 Session（未异步化域的装饰器调用）：经独立同步会话在线程池落库，
          不跨线程共享请求会话。
        :param query_db: orm对象（同步或异步）
        :param page_object: 新增操作日志对象
        :return: 新增操作日志校验结果
        """
        from sqlalchemy.ext.asyncio import AsyncSession as _AsyncSession

        if not isinstance(query_db, _AsyncSession):
            return await run_blocking(cls._add_operation_log_sync, page_object)
        try:
            await OperationLogDao.add_operation_log_dao(query_db, page_object)
            await query_db.commit()
            result = {'is_success': True, 'message': '新增成功'}
        except Exception as e:
            await query_db.rollback()
            result = {'is_success': False, 'message': str(e)}

        return CrudResponseModel(**result)

    @classmethod
    def _add_operation_log_sync(cls, page_object: OperLogModel):
        """
        同步链路落库：使用独立同步会话，事务自包含。
        :param page_object: 新增操作日志对象
        :return: 新增操作日志校验结果
        """
        from config.database import SessionLocal

        try:
            # OperLogModel 的 field_validator 会按列宽截断超长文本（大响应接口
            # 不截断会导致整条 insert 失败、审计日志缺失）。
            with SessionLocal() as db:
                db.add(SysOperLog(**page_object.model_dump()))
                db.commit()
            result = {'is_success': True, 'message': '新增成功'}
        except Exception as e:
            result = {'is_success': False, 'message': str(e)}

        return CrudResponseModel(**result)

    @classmethod
    async def delete_operation_log_services(cls, query_db: AsyncSession, page_object: DeleteOperLogModel):
        """
        删除操作日志信息service
        :param query_db: orm对象
        :param page_object: 删除操作日志对象
        :return: 删除操作日志校验结果
        """
        if page_object.oper_ids.split(','):
            oper_id_list = page_object.oper_ids.split(',')
            try:
                for oper_id in oper_id_list:
                    await OperationLogDao.delete_operation_log_dao(query_db, OperLogModel(operId=oper_id))
                await query_db.commit()
                result = {'is_success': True, 'message': '删除成功'}
            except Exception as e:
                await query_db.rollback()
                raise e
        else:
            result = {'is_success': False, 'message': '传入操作日志id为空'}
        return CrudResponseModel(**result)

    @classmethod
    async def clear_operation_log_services(cls, query_db: AsyncSession):
        """
        清除操作日志信息service
        :param query_db: orm对象
        :return: 清除操作日志校验结果
        """
        try:
            await OperationLogDao.clear_operation_log_dao(query_db)
            await query_db.commit()
            result = {'is_success': True, 'message': '清除成功'}
        except Exception as e:
            await query_db.rollback()
            raise e

        return CrudResponseModel(**result)

    @classmethod
    async def export_operation_log_list_services(cls, request: Request, operation_log_list: list):
        """
        导出操作日志信息service
        :param request: Request对象
        :param operation_log_list: 操作日志信息列表
        :return: 操作日志信息对应excel的二进制数据
        """
        # 创建一个映射字典，将英文键映射到中文键
        mapping_dict = {
            "operId": "日志编号",
            "title": "系统模块",
            "businessType": "操作类型",
            "method": "方法名称",
            "requestMethod": "请求方式",
            "operName": "操作人员",
            "deptName": "部门名称",
            "operUrl": "请求URL",
            "operIp": "操作地址",
            "operLocation": "操作地点",
            "operParam": "请求参数",
            "jsonResult": "返回参数",
            "status": "操作状态",
            "error_msg": "错误消息",
            "operTime": "操作日期",
            "costTime": "消耗时间（毫秒）"
        }

        data = operation_log_list
        operation_type_list = await DictDataService.query_dict_data_list_from_cache_services(request.app.state.redis,
                                                                                             dict_type='sys_oper_type')
        operation_type_option = [
            {'label': item.get('dictLabel'), 'value': item.get('dictValue')} for item in operation_type_list
        ]
        operation_type_option_dict = {item.get('value'): item for item in operation_type_option}

        for item in data:
            if item.get('status') == 0:
                item['status'] = '成功'
            else:
                item['status'] = '失败'
            if str(item.get('businessType')) in operation_type_option_dict.keys():
                item['businessType'] = operation_type_option_dict.get(str(item.get('businessType'))).get('label')

        new_data = [
            {mapping_dict.get(key): value for key, value in item.items() if mapping_dict.get(key)} for item in data
        ]
        binary_data = export_list2excel(new_data)

        return binary_data


class LoginLogService:
    """
    登录日志管理模块服务层
    """

    @classmethod
    async def get_login_log_list_services(cls,
                                          query_db: AsyncSession,
                                          query_object: LoginLogPageQueryModel,
                                          is_page: bool = False):
        """
        获取登录日志列表信息service
        :param query_db: orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否开启分页
        :return: 登录日志列表信息对象
        """
        operation_log_list_result = await LoginLogDao.get_login_log_list(query_db, query_object, is_page)

        return operation_log_list_result

    @classmethod
    async def add_login_log_services(cls, query_db: AsyncSession, page_object: LogininforModel):
        """
        新增登录日志service（会话类型自适应，规则同操作日志）
        :param query_db: orm对象（同步或异步）
        :param page_object: 新增登录日志对象
        :return: 新增登录日志校验结果
        """
        from sqlalchemy.ext.asyncio import AsyncSession as _AsyncSession

        if not isinstance(query_db, _AsyncSession):
            return await run_blocking(cls._add_login_log_sync, page_object)
        try:
            await LoginLogDao.add_login_log_dao(query_db, page_object)
            await query_db.commit()
            result = {'is_success': True, 'message': '新增成功'}
        except Exception as e:
            await query_db.rollback()
            result = {'is_success': False, 'message': str(e)}

        return CrudResponseModel(**result)

    @classmethod
    def _add_login_log_sync(cls, page_object: LogininforModel):
        """
        同步链路落库：使用独立同步会话，事务自包含。
        :param page_object: 新增登录日志对象
        :return: 新增登录日志校验结果
        """
        from config.database import SessionLocal

        try:
            with SessionLocal() as db:
                db.add(SysLogininfor(**page_object.model_dump()))
                db.commit()
            result = {'is_success': True, 'message': '新增成功'}
        except Exception as e:
            result = {'is_success': False, 'message': str(e)}

        return CrudResponseModel(**result)

    @classmethod
    async def delete_login_log_services(cls, query_db: AsyncSession, page_object: DeleteLoginLogModel):
        """
        删除操作日志信息service
        :param query_db: orm对象
        :param page_object: 删除操作日志对象
        :return: 删除操作日志校验结果
        """
        if page_object.info_ids.split(','):
            info_id_list = page_object.info_ids.split(',')
            try:
                for info_id in info_id_list:
                    await LoginLogDao.delete_login_log_dao(query_db, LogininforModel(infoId=info_id))
                await query_db.commit()
                result = {'is_success': True, 'message': '删除成功'}
            except Exception as e:
                await query_db.rollback()
                raise e
        else:
            result = {'is_success': False, 'message': '传入登录日志id为空'}
        return CrudResponseModel(**result)

    @classmethod
    async def clear_login_log_services(cls, query_db: AsyncSession):
        """
        清除操作日志信息service
        :param query_db: orm对象
        :return: 清除操作日志校验结果
        """
        try:
            await LoginLogDao.clear_login_log_dao(query_db)
            await query_db.commit()
            result = {'is_success': True, 'message': '清除成功'}
        except Exception as e:
            await query_db.rollback()
            raise e

        return CrudResponseModel(**result)

    @classmethod
    async def unlock_user_services(cls, request: Request, unlock_user: UnlockUser):
        locked_user = await request.app.state.redis.get(f"account_lock:{unlock_user.user_name}")
        if locked_user:
            await request.app.state.redis.delete(f"account_lock:{unlock_user.user_name}")
            result = {'is_success': True, 'message': '解锁成功'}
        else:
            result = {'is_success': False, 'message': '该用户未锁定'}
        return CrudResponseModel(**result)

    @staticmethod
    def export_login_log_list_services(login_log_list: list):
        """
        导出登录日志信息service
        :param login_log_list: 登录日志信息列表
        :return: 登录日志信息对应excel的二进制数据
        """
        # 创建一个映射字典，将英文键映射到中文键
        mapping_dict = {
            "infoId": "访问编号",
            "userName": "用户名称",
            "ipaddr": "登录地址",
            "loginLocation": "登录地点",
            "browser": "浏览器",
            "os": "操作系统",
            "status": "登录状态",
            "msg": "操作信息",
            "loginTime": "登录日期"
        }

        data = login_log_list

        for item in data:
            if item.get('status') == '0':
                item['status'] = '成功'
            else:
                item['status'] = '失败'
        new_data = [
            {mapping_dict.get(key): value for key, value in item.items() if mapping_dict.get(key)} for item in data
        ]
        binary_data = export_list2excel(new_data)

        return binary_data


class LoggerService:
    """
    日志管理模块服务层
    """
    @classmethod
    def get_all_logger_services(cls, query_object: QueryLoggerModel):
        """
        获取所有日志信息service
        :return: 所有日志信息列表
        """
        all_logger_list = []

        # 首先添加 loguru 主日志器（应用实际使用的日志系统）
        all_logger_list.append({
            "loggerName": "loguru (主日志)",
            "level": get_loguru_level(),
            "handlers": ["loguru sinks (app.log / error.log / mock.log)"],
        })

        root_logger = logging.getLogger()
        all_logger_list.append({
            "loggerName": "ROOT",
            "level": logging.getLevelName(root_logger.level),
            "handlers": [f"{handler.__class__.__name__}({logging.getLevelName(handler.level)})" for handler in
                         root_logger.handlers],
        })

        for name, logger in logging.Logger.manager.loggerDict.items():
            if isinstance(logger, logging.Logger):
                all_logger_list.append({
                    "loggerName": name,
                    "level": logging.getLevelName(logger.level),
                    "handlers": [f"{handler.__class__.__name__}({logging.getLevelName(handler.level)})" for handler in
                                 logger.handlers],
                })

        if query_object.logger_name:
            all_logger_list = [logger for logger in all_logger_list if query_object.logger_name in logger['loggerName']]
        if query_object.level:
            all_logger_list = [logger for logger in all_logger_list if query_object.level == logger['level']]
        all_logger_list = sorted(all_logger_list, key=lambda x: x['loggerName'])

        return {"total": len(all_logger_list), "rows": all_logger_list}


    @classmethod
    def set_logger_level_services(cls, logger_name: list[str], level: str):
        """
        设置日志级别service
        :param logger_name: 日志名称
        :param level: 日志级别
        :return: 设置日志级别校验结果
        """
        for name in logger_name:
            if name == 'ROOT':
                root_logger = logging.getLogger()
                root_logger.setLevel(level)
                # 同步修改 loguru 的日志级别（应用实际使用的日志系统）
                set_log_level(level)
            elif name == 'loguru (主日志)':
                # 直接修改 loguru 级别
                set_log_level(level)
            else:
                logging.getLogger(name).setLevel(level)
