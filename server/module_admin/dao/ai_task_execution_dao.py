from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.ai_task_execution_do import SysAiTaskExecution
from module_admin.entity.vo.ai_task_execution_vo import AiTaskExecutionQueryModel


class AiTaskExecutionDao:
    """
    AI 任务执行审计数据库访问层。
    """

    @classmethod
    def get_ai_task_execution_by_id(cls, db: Session, execution_id: int):
        """
        根据执行ID获取审计记录。
        :param db: orm对象
        :param execution_id: 执行ID
        :return: 审计记录或None
        """
        return (
            db.query(SysAiTaskExecution)
            .filter(SysAiTaskExecution.execution_id == execution_id, SysAiTaskExecution.del_flag == "0")
            .first()
        )

    @classmethod
    def get_ai_task_execution_list(cls, db: Session, query_object: AiTaskExecutionQueryModel):
        """
        根据查询条件获取审计记录分页数据。
        :param db: orm对象
        :param query_object: 查询对象
        :return: 分页结果字典
        """
        query = db.query(SysAiTaskExecution).filter(SysAiTaskExecution.del_flag == "0")
        if query_object.task_type:
            query = query.filter(SysAiTaskExecution.task_type == query_object.task_type)
        if query_object.source_type:
            query = query.filter(SysAiTaskExecution.source_type == query_object.source_type)
        if query_object.source_ref:
            query = query.filter(SysAiTaskExecution.source_ref.like(f"%{query_object.source_ref}%"))
        if query_object.provider_code:
            query = query.filter(SysAiTaskExecution.provider_code == query_object.provider_code)
        if query_object.status:
            query = query.filter(SysAiTaskExecution.status == query_object.status)
        if query_object.error_code:
            query = query.filter(SysAiTaskExecution.error_code == query_object.error_code)
        if query_object.keyword:
            like_keyword = f"%{query_object.keyword}%"
            query = query.filter(
                (SysAiTaskExecution.task_name.like(like_keyword))
                | (SysAiTaskExecution.source_ref.like(like_keyword))
                | (SysAiTaskExecution.error_message.like(like_keyword))
            )
        query = query.order_by(SysAiTaskExecution.create_time.desc(), SysAiTaskExecution.execution_id.desc())
        total = query.count()
        rows = query.offset((query_object.page_num - 1) * query_object.page_size).limit(query_object.page_size).all()
        return {
            "rows": rows,
            "page_num": query_object.page_num,
            "page_size": query_object.page_size,
            "total": total,
            "has_next": total > query_object.page_num * query_object.page_size,
        }

    @classmethod
    def add_ai_task_execution_dao(cls, db: Session, execution_data: dict):
        """
        新增审计记录。
        :param db: orm对象
        :param execution_data: 需要写入数据库的字典
        :return: 新增后的数据库对象
        """
        db_execution = SysAiTaskExecution(**execution_data)
        db.add(db_execution)
        db.flush()
        return db_execution

    @classmethod
    def edit_ai_task_execution_dao(cls, db: Session, execution_id: int, execution_data: dict):
        """
        更新审计记录。
        :param db: orm对象
        :param execution_id: 执行ID
        :param execution_data: 更新字段字典
        :return: 无
        """
        (
            db.query(SysAiTaskExecution)
            .filter(SysAiTaskExecution.execution_id == execution_id, SysAiTaskExecution.del_flag == "0")
            .update(execution_data)
        )


    # ------------------------------------------------------------------
    # 批12 异步化：审计记录异步变体（同步版供后台执行链继续使用，阶段6删除）
    # ------------------------------------------------------------------

    @classmethod
    async def get_ai_task_execution_by_id_async(cls, db: AsyncSession, execution_id: int):
        """
        根据执行ID获取审计记录（异步主方法，语义与同步版一致）。
        :param db: 异步orm对象
        :param execution_id: 执行ID
        :return: 审计记录或None
        """
        stmt = (
            select(SysAiTaskExecution)
            .where(SysAiTaskExecution.execution_id == execution_id, SysAiTaskExecution.del_flag == "0")
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_ai_task_execution_dao_async(cls, db: AsyncSession, execution_data: dict):
        """
        新增审计记录（异步主方法，语义与同步版一致：add + flush）。
        :param db: 异步orm对象
        :param execution_data: 需要写入数据库的字典
        :return: 新增后的数据库对象
        """
        db_execution = SysAiTaskExecution(**execution_data)
        db.add(db_execution)
        await db.flush()
        return db_execution

    @classmethod
    async def edit_ai_task_execution_dao_async(
        cls, db: AsyncSession, execution_id: int, execution_data: dict
    ) -> None:
        """
        更新审计记录（异步主方法，语义与同步版一致）。
        :param db: 异步orm对象
        :param execution_id: 执行ID
        :param execution_data: 更新字段字典
        :return: 无
        """
        await db.execute(
            update(SysAiTaskExecution)
            .where(SysAiTaskExecution.execution_id == execution_id, SysAiTaskExecution.del_flag == "0")
            .values(execution_data)
        )

    # ------------------------------------------------------------------
    # 轻量AI失败补偿（方案B）：失败候选扫描、后继成功判定、重试次数计数
    # 审计表为追加式历史，"是否已补偿"由记录序列自描述，不改写旧失败记录
    # ------------------------------------------------------------------

    @classmethod
    def get_timeout_failed_candidates(
        cls,
        db: Session,
        *,
        window_hours: int,
        batch_size: int,
        task_types: tuple[str, ...],
        error_code: str = "AI_TIMEOUT",
    ) -> list[SysAiTaskExecution]:
        """
        扫描时间窗内的超时失败审计记录作为补偿候选。

        按 (task_type, source_ref) 聚合语义由服务层完成：同一工单同任务可能有多条
        失败记录，此处按创建时间倒序返回窗口内全部失败记录，服务层只取每个分组的
        最新一条作为补偿对象，更早的失败视为被新失败覆盖。
        :param db: 同步orm对象
        :param window_hours: 时间窗小时数，只扫描最近N小时内的失败
        :param batch_size: 单轮最大候选记录数（分批防全量拉取）
        :param task_types: 允许补偿的任务类型白名单
        :param error_code: 失败错误码，默认AI_TIMEOUT
        :return: 失败审计记录列表（按create_time倒序）
        """
        window_start = datetime.now() - timedelta(hours=window_hours)
        return (
            db.query(SysAiTaskExecution)
            .filter(
                SysAiTaskExecution.del_flag == "0",
                SysAiTaskExecution.status == "failed",
                SysAiTaskExecution.error_code == error_code,
                SysAiTaskExecution.task_type.in_(task_types),
                SysAiTaskExecution.source_ref.isnot(None),
                SysAiTaskExecution.source_ref != "",
                SysAiTaskExecution.create_time >= window_start,
            )
            .order_by(SysAiTaskExecution.create_time.desc(), SysAiTaskExecution.execution_id.desc())
            .limit(batch_size)
            .all()
        )

    @classmethod
    def has_later_success(
        cls,
        db: Session,
        *,
        task_type: str,
        source_ref: str,
        after_time: datetime,
    ) -> bool:
        """
        判断同工单同任务在该失败记录之后是否存在成功记录（补偿已成功的判据）。
        :param db: 同步orm对象
        :param task_type: 任务类型编码
        :param source_ref: 来源引用（工单号）
        :param after_time: 只查该时间之后的成功记录
        :return: 存在更晚成功记录返回True
        """
        exists_row = (
            db.query(SysAiTaskExecution.execution_id)
            .filter(
                SysAiTaskExecution.del_flag == "0",
                SysAiTaskExecution.task_type == task_type,
                SysAiTaskExecution.source_ref == source_ref,
                SysAiTaskExecution.status == "success",
                SysAiTaskExecution.create_time > after_time,
            )
            .first()
        )
        return exists_row is not None

    @classmethod
    def count_retry_executions(
        cls,
        db: Session,
        *,
        task_type: str,
        source_ref: str,
        retry_source_type: str,
    ) -> int:
        """
        统计同工单同任务的历史补偿执行次数（重试上限的天然计数器）。

        每次补偿执行本身也写审计（source_type=重试来源标识），计数即历史补偿次数。
        :param db: 同步orm对象
        :param task_type: 任务类型编码
        :param source_ref: 来源引用（工单号）
        :param retry_source_type: 补偿执行使用的来源类型标识
        :return: 历史补偿执行次数
        """
        return (
            db.query(func.count(SysAiTaskExecution.execution_id))
            .filter(
                SysAiTaskExecution.del_flag == "0",
                SysAiTaskExecution.task_type == task_type,
                SysAiTaskExecution.source_ref == source_ref,
                SysAiTaskExecution.source_type == retry_source_type,
            )
            .scalar()
            or 0
        )
