import math
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.query import Query

from utils.common_util import CamelCaseUtil
from utils.log_util import logger


class PageResponseModel(BaseModel):
    """
    列表分页查询返回模型
    """

    # populate_by_name 必须开启：别名生成器为 camelCase，若只认别名，
    # 项目内所有以 snake_case 关键字构造的地方（page_num/page_size/has_next）
    # 会被 pydantic v2 静默置 None，分页元信息丢失。
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    rows: list = Field(default_factory=lambda: [])
    page_num: Optional[int] = None
    page_size: Optional[int] = None
    total: int
    has_next: Optional[bool] = None


class PageUtil:
    """
    分页工具类
    """

    @classmethod
    def get_page_obj(cls, data_list: list, page_num: int, page_size: int):
        """
        输入数据列表data_list和分页信息，返回分页数据列表结果
        :param data_list: 原始数据列表
        :param page_num: 当前页码
        :param page_size: 当前页面数据量
        :return: 分页数据对象
        """
        # 计算起始索引和结束索引
        start = (page_num - 1) * page_size
        end = page_num * page_size

        # 根据计算得到的起始索引和结束索引对数据列表进行切片
        paginated_data = data_list[start:end]
        has_next = True if math.ceil(len(data_list) / page_size) > page_num else False

        result = PageResponseModel(
            rows=paginated_data, page_num=page_num, page_size=page_size, total=len(data_list), has_next=has_next
        )

        return result

    @classmethod
    def paginate(
        cls, query: Query, page_num: int, page_size: int, is_page: bool = False
    ) -> PageResponseModel | list | None:
        """
        【同步遗留】输入 sqlalchemy Legacy Query 查询语句和分页信息，返回分页数据列表结果。
        仅供尚未完成异步化改造的调用方使用，新代码一律使用 AsyncPageUtil。
        :param query: sqlalchemy Legacy Query 查询语句
        :param page_num: 当前页码
        :param page_size: 当前页面数据量
        :param is_page: 是否开启分页
        :return: 分页数据对象
        """
        if is_page:
            total = query.count()
            paginated_data = query.offset((page_num - 1) * page_size).limit(page_size).all()
            has_next = True if math.ceil(len(paginated_data) / page_size) > page_num else False
            logger.info("分页查询结束")
            result = PageResponseModel(
                rows=CamelCaseUtil.transform_result(paginated_data),
                page_num=page_num,
                page_size=page_size,
                total=total,
                has_next=has_next,
            )
        else:
            no_paginated_data = query.all()
            result = CamelCaseUtil.transform_result(no_paginated_data)

        return result


class AsyncPageUtil:
    """
    异步分页工具类：面向 AsyncSession + sqlalchemy 2.0 select 语句。
    """

    @staticmethod
    def _fetch_rows(execution_result):
        """
        根据查询列数选择取行方式：
        - 单实体/单列查询：scalars 取实体列表（与旧行为一致）；
        - 多实体查询（如 select(A, B)）：all 取 Row 元组，保留实体配对结构，
          经 CamelCaseUtil 后还原为 [dict, dict] 列表（与同步版语义一致）。
        :param execution_result: await db.execute(stmt) 的结果
        :return: 行数据列表
        """
        if len(execution_result.keys()) > 1:
            return execution_result.all()
        return execution_result.scalars().all()

    @classmethod
    async def paginate(
        cls, db: AsyncSession, stmt: Select, page_num: int, page_size: int, is_page: bool = False
    ) -> PageResponseModel | list | None:
        """
        输入异步会话与 select 语句，返回分页数据列表结果。
        分页语义与同步 PageUtil.paginate 保持一致：
        - is_page=True：返回 PageResponseModel（含 total 与 has_next）；
        - is_page=False：返回全部行（经 CamelCase 转换的列表）。
        :param db: 异步数据库会话
        :param stmt: sqlalchemy 2.0 select 查询语句
        :param page_num: 当前页码
        :param page_size: 当前页面数据量
        :param is_page: 是否开启分页
        :return: 分页数据对象或全量列表
        """
        if is_page:
            # count 复用原语句的 where 条件（去掉 order by 避免无谓排序开销）
            total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar() or 0
            paginated_stmt = stmt.offset((page_num - 1) * page_size).limit(page_size)
            paginated_data = cls._fetch_rows(await db.execute(paginated_stmt))
            has_next = True if math.ceil(len(paginated_data) / page_size) > page_num else False
            logger.info("异步分页查询结束")
            result = PageResponseModel(
                rows=CamelCaseUtil.transform_result(paginated_data),
                page_num=page_num,
                page_size=page_size,
                total=total,
                has_next=has_next,
            )
        else:
            no_paginated_data = cls._fetch_rows(await db.execute(stmt))
            result = CamelCaseUtil.transform_result(no_paginated_data)

        return result


def get_page_obj(data_list: list, page_num: int, page_size: int):
    """
    输入数据列表data_list和分页信息，返回分页数据列表结果
    :param data_list: 原始数据列表
    :param page_num: 当前页码
    :param page_size: 当前页面数据量
    :return: 分页数据对象
    """
    # 计算起始索引和结束索引
    start = (page_num - 1) * page_size
    end = page_num * page_size

    # 根据计算得到的起始索引和结束索引对数据列表进行切片
    paginated_data = data_list[start:end]
    has_next = True if math.ceil(len(data_list) / page_size) > page_num else False

    result = PageResponseModel(
        rows=paginated_data, page_num=page_num, page_size=page_size, total=len(data_list), has_next=has_next
    )

    return result
