from datetime import datetime, time

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.config_do import SysConfig
from module_admin.entity.vo.config_vo import ConfigModel, ConfigPageQueryModel
from utils.page_util import AsyncPageUtil


class ConfigDao:
    """
    参数配置管理模块数据库操作层（异步）
    """

    @classmethod
    async def get_config_detail_by_key(cls, db: AsyncSession, config_key: str):
        """
        根据参数键名获取参数配置信息（异步链路）。
        :param db: 异步orm对象
        :param config_key: 参数键名
        :return: 参数配置信息对象，不存在时返回None
        """
        config_info = (
            await db.execute(select(SysConfig).where(SysConfig.config_key == config_key))
        ).scalars().first()

        return config_info

    @classmethod
    def get_config_detail_by_key_sync(cls, db: Session, config_key: str):
        """
        根据参数键名获取参数配置信息（同步链路，供未迁移域的线程/同步服务过渡使用）。
        :param db: 同步orm对象
        :param config_key: 参数键名
        :return: 参数配置信息对象，不存在时返回None
        """
        config_info = (
            db.query(SysConfig)
            .filter(SysConfig.config_key == config_key)
            .first()
        )

        return config_info

    @classmethod
    async def get_config_detail_by_id(cls, db: AsyncSession, config_id: int):
        """
        根据参数配置id获取参数配置详细信息
        :param db: 异步orm对象
        :param config_id: 参数配置id
        :return: 参数配置信息对象
        """
        config_info = (
            await db.execute(select(SysConfig).where(SysConfig.config_id == config_id))
        ).scalars().first()

        return config_info

    @classmethod
    async def get_config_detail_by_info(cls, db: AsyncSession, config: ConfigModel):
        """
        根据参数配置参数获取参数配置信息
        :param db: 异步orm对象
        :param config: 参数配置参数对象
        :return: 参数配置信息对象
        """
        config_info = (
            await db.execute(
                select(SysConfig).where(
                    SysConfig.config_key == config.config_key if config.config_key else True,
                    SysConfig.config_value == config.config_value if config.config_value else True,
                )
            )
        ).scalars().first()

        return config_info

    @classmethod
    async def get_config_list(cls, db: AsyncSession, query_object: ConfigPageQueryModel, is_page: bool = False):
        """
        根据查询参数获取参数配置列表信息
        :param db: 异步orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否开启分页
        :return: 参数配置列表信息对象
        """
        stmt = (
            select(SysConfig)
            .where(
                SysConfig.config_name.like(f'%{query_object.config_name}%') if query_object.config_name else True,
                SysConfig.config_key.like(f'%{query_object.config_key}%') if query_object.config_key else True,
                SysConfig.config_type == query_object.config_type if query_object.config_type else True,
                SysConfig.create_time.between(
                    datetime.combine(datetime.strptime(query_object.begin_time, '%Y-%m-%d'), time(00, 00, 00)),
                    datetime.combine(datetime.strptime(query_object.end_time, '%Y-%m-%d'), time(23, 59, 59)))
                if query_object.begin_time and query_object.end_time else True,
            )
            .distinct()
        )
        config_list = await AsyncPageUtil.paginate(db, stmt, query_object.page_num, query_object.page_size, is_page)

        return config_list

    @classmethod
    async def add_config_dao(cls, db: AsyncSession, config: ConfigModel):
        """
        新增参数配置数据库操作
        :param db: 异步orm对象
        :param config: 参数配置对象
        :return: 新增后的参数配置 orm 对象（含主键）
        """
        db_config = SysConfig(**config.model_dump())
        db.add(db_config)
        await db.flush()

        return db_config

    @classmethod
    async def edit_config_dao(cls, db: AsyncSession, config: dict):
        """
        编辑参数配置数据库操作
        :param db: 异步orm对象
        :param config: 需要更新的参数配置字典
        :return:
        """
        await db.execute(
            update(SysConfig).where(SysConfig.config_id == config.get('config_id')).values(**config)
        )

    @classmethod
    async def delete_config_dao(cls, db: AsyncSession, config: ConfigModel):
        """
        删除参数配置数据库操作
        :param db: 异步orm对象
        :param config: 参数配置对象
        :return:
        """
        await db.execute(delete(SysConfig).where(SysConfig.config_id == config.config_id))
