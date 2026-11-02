from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from loguru import logger
from sqlalchemy import Date, cast, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, defer

from module_admin.entity.do.config_do import SysConfig
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.do.ticket_log_pull_do import (
    TicketLogPullProjectVendorMap,
    TicketLogPullRecord,
    TicketLogPullStoreConfig,
)
from modules.ticket.entity.vo.ticket_log_pull_vo import (
    TicketLogPullProjectVendorMapQueryModel,
    TicketLogPullQueryModel,
    TicketLogPullStoreConfigQueryModel,
)
from utils.page_util import AsyncPageUtil, PageUtil


class TicketLogPullDao:
    """
    工单日志拉取数据库访问层。
    """

    CONFIG_KEY = "ticket.logPull.storage"
    CONFIG_NAME = "工单日志拉取存储配置"
    EXTERNAL_CONFIG_KEY = "ticket.logPull.external"
    PARAM_EXAMPLE_CONFIG_KEY = "ticket.logPull.parameterExamples"
    PARAM_EXAMPLE_CONFIG_NAME = "工单日志拉取参数示例配置"
    EXTERNAL_CONFIG_NAME = "工单日志拉取外部接口配置"
    VENDOR_CONFIG_KEY = "ticket.logPull.vendors"
    VENDOR_CONFIG_NAME = "工单日志拉取商家配置"

    @classmethod
    def add_record(cls, db: Session, record: TicketLogPullRecord) -> TicketLogPullRecord:
        """
        新增日志拉取记录。
        :param db: 数据库会话
        :param record: 日志拉取记录对象
        :return: 保存后的记录
        """
        db.add(record)
        db.flush()
        return record

    @classmethod
    def get_record_by_id(cls, db: Session, record_id: int) -> TicketLogPullRecord | None:
        """
        根据记录ID查询日志拉取记录。
        :param db: 数据库会话
        :param record_id: 记录ID
        :return: 记录对象
        """
        return db.query(TicketLogPullRecord).filter(TicketLogPullRecord.id == record_id).first()

    @classmethod
    def get_record_meta_by_id(cls, db: Session, record_id: int) -> TicketLogPullRecord | None:
        """
        根据记录ID查询日志拉取记录（轻量版）。

        与 get_record_by_id 的差异：defer 压缩正文和异常堆栈两个长文本列，
        供状态轮询、参数重建、审计事件等只关心元数据的后台链路使用，
        避免每次调用都把最多兆级的 compressed_content 拉进内存。

        注意：返回的 ORM 对象被访问到被 defer 列时仍会按需回表加载，行为与延迟列一致。

        :param db: 数据库会话
        :param record_id: 记录ID
        :return: 记录对象（大列为延迟加载）
        """
        return (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(TicketLogPullRecord.id == record_id)
            .first()
        )

    @classmethod
    def get_latest_success_record_by_ticket_id(cls, db: Session, ticket_id: int) -> TicketLogPullRecord | None:
        """
        查询指定工单最近一条成功的日志拉取记录。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 成功的日志拉取记录，未命中返回 None
        """
        return (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.status == "success",
            )
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
            .first()
        )

    @classmethod
    def list_success_records_by_pull_identity(
        cls,
        db: Session,
        ticket_id: int,
        environment: str | None,
        vendor_id: int,
        store_id: str,
        pos_no: int,
        command_data_type: int,
    ) -> list[TicketLogPullRecord]:
        """
        按工单与基础拉取维度查询成功记录，供自动化去重复用。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param environment: 环境标识
        :param vendor_id: 商家 vendorId
        :param store_id: 门店 org_no
        :param pos_no: POS 编号
        :param command_data_type: 数据类型
        :return: 倒序排列的成功记录列表
        """
        query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.status == "success",
                TicketLogPullRecord.vendor_id == vendor_id,
                TicketLogPullRecord.store_id == store_id,
                TicketLogPullRecord.pos_no == pos_no,
                TicketLogPullRecord.command_data_type == command_data_type,
            )
        )
        normalized_environment = str(environment or "").strip()
        if normalized_environment:
            query = query.filter(TicketLogPullRecord.environment == normalized_environment)
        else:
            query = query.filter(
                or_(
                    TicketLogPullRecord.environment.is_(None),
                    TicketLogPullRecord.environment == "",
                )
            )
        return query.order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc()).all()

    @classmethod
    def list_recent_records_by_pull_identity(
        cls,
        db: Session,
        ticket_id: int,
        environment: str | None,
        vendor_id: int,
        store_id: str,
        pos_no: int,
        command_data_type: int,
        limit: int = 20,
    ) -> list[TicketLogPullRecord]:
        """
        按工单与基础拉取维度查询不限状态的最近记录，供自动化决策矩阵使用。

        与 list_success_records_by_pull_identity 的差异：不过滤 status，
        决策矩阵需要看到同参数下最新一条记录（无论成功、失败还是进行中）。

        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param environment: 环境标识
        :param vendor_id: 商家 vendorId
        :param store_id: 门店 org_no
        :param pos_no: POS 编号
        :param command_data_type: 数据类型
        :param limit: 返回条数上限
        :return: 倒序排列的最近记录列表
        """
        query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.vendor_id == vendor_id,
                TicketLogPullRecord.store_id == store_id,
                TicketLogPullRecord.pos_no == pos_no,
                TicketLogPullRecord.command_data_type == command_data_type,
            )
        )
        normalized_environment = str(environment or "").strip()
        if normalized_environment:
            query = query.filter(TicketLogPullRecord.environment == normalized_environment)
        else:
            query = query.filter(
                or_(
                    TicketLogPullRecord.environment.is_(None),
                    TicketLogPullRecord.environment == "",
                )
            )
        return (
            query.order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
            .limit(limit)
            .all()
        )

    @classmethod
    def update_record(cls, db: Session, record_id: int, data: dict) -> None:
        """
        更新日志拉取记录字段。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param data: 待更新字段
        :return: 无
        """
        db.query(TicketLogPullRecord).filter(TicketLogPullRecord.id == record_id).update(data)

    @classmethod
    def list_active_records_by_ticket_id(
        cls,
        db: Session,
        ticket_id: int,
        statuses: Iterable[str],
    ) -> list[TicketLogPullRecord]:
        """
        查询指定工单下仍处于活动状态的日志拉取记录。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param statuses: 活动状态列表
        :return: 活动日志拉取记录列表
        """
        status_list = [status for status in statuses if status]
        if not ticket_id or not status_list:
            return []
        return (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.status.in_(status_list),
            )
            .order_by(TicketLogPullRecord.create_time.asc(), TicketLogPullRecord.id.asc())
            .all()
        )

    @classmethod
    def build_environment_filter(
        cls, environment: str | None, extra_values: Iterable[str] | None = None
    ):
        """
        构造日志拉取记录的环境过滤条件。

        记录表 environment 列存的是 `分组:子环境` 复合值（如 `UAT:UAT1`），而查询区下拉
        传的是环境分组 key（如 `UAT`），因此不能用等值匹配，必须同时命中三类值：

        1. 分组 key 本身（早期录入、未拼子环境的记录）；
        2. 以 `分组 key:` 开头的复合值（当前口径；历史子环境即使已从配置中删除也仍能命中）；
        3. extra_values（环境分组改造前只存子环境 key 的历史记录，由调用方按配置展开）。

        :param environment: 环境分组 key，为空表示不按环境过滤
        :param extra_values: 额外参与等值匹配的历史环境值，可为空
        :return: SQLAlchemy 过滤条件；未传环境时返回 None
        """
        env_key = str(environment or "").strip()
        if not env_key:
            return None
        equal_values = [env_key]
        for value in extra_values or ():
            normalized = str(value or "").strip()
            if normalized and normalized not in equal_values:
                equal_values.append(normalized)
        # 调用方显式传了 group:item 时按精确复合值匹配，避免把 uat 当成 uat1 的前缀
        if ":" in env_key:
            return TicketLogPullRecord.environment.in_(equal_values)
        return or_(
            TicketLogPullRecord.environment.in_(equal_values),
            # autoescape 防止分组 key 里的 %、_ 被当成 LIKE 通配符
            TicketLogPullRecord.environment.startswith(f"{env_key}:", autoescape=True),
        )

    @classmethod
    def list_ticket_records(cls, db: Session, query: TicketLogPullQueryModel):
        """
        分页查询指定工单的日志拉取记录。
        :param db: 数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        # 查询模型允许传 environment，这里按同一口径过滤，避免参数“传了但不生效”
        environment_condition = cls.build_environment_filter(query.environment)
        record_query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.ticket_id == query.ticket_id,
                TicketLogPullRecord.status == query.status if query.status else True,
                environment_condition if environment_condition is not None else True,
            )
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
        )
        return PageUtil.paginate(record_query, query.page_num, query.page_size, query.is_page)

    @classmethod
    def list_log_pull_records(
        cls,
        db: Session,
        query: TicketLogPullQueryModel,
        environment_legacy_values: Iterable[str] | None = None,
    ):
        """
        分页查询日志拉取管理记录。
        :param db: 数据库会话
        :param query: 查询参数
        :param environment_legacy_values: 环境分组下的历史子环境 key，用于兼容旧记录的环境过滤
        :return: 分页结果或列表
        """
        keyword = str(query.keyword or "").strip()
        ticket_no = str(query.ticket_no or "").strip()
        modify_time = query.modify_time
        if isinstance(modify_time, str):
            modify_time = modify_time.strip() or None
            if modify_time:
                modify_time = date.fromisoformat(modify_time)
        search_texts = [text for text in (keyword, ticket_no) if text]
        search_filters = []
        for text in search_texts:
            search_filters.extend(
                [
                    TicketLogPullRecord.status_desc.like(f"%{text}%"),
                    TicketLogPullRecord.error_message.like(f"%{text}%"),
                    TicketLogPullRecord.content_summary.like(f"%{text}%"),
                    TicketLogPullRecord.storage_path.like(f"%{text}%"),
                    TicketLogPullRecord.command_result_url.like(f"%{text}%"),
                    TicketLogPullRecord.external_serial_number.like(f"%{text}%"),
                    Ticket.ticket_no.like(f"%{text}%"),
                    Ticket.title.like(f"%{text}%"),
                    Ticket.merchant_name.like(f"%{text}%"),
                ]
            )

        # 环境过滤：兼容分组 key、分组:子环境复合值以及历史子环境 key
        environment_condition = cls.build_environment_filter(
            query.environment, environment_legacy_values
        )
        record_query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .outerjoin(Ticket, Ticket.ticket_id == TicketLogPullRecord.ticket_id)
            .filter(
                TicketLogPullRecord.ticket_id == query.ticket_id if query.ticket_id is not None else True,
                TicketLogPullRecord.status == query.status if query.status else True,
                environment_condition if environment_condition is not None else True,
                TicketLogPullRecord.vendor_id == query.vendor_id if query.vendor_id is not None else True,
                TicketLogPullRecord.store_id == query.store_id if query.store_id is not None else True,
                TicketLogPullRecord.pos_no == query.pos_no if query.pos_no is not None else True,
                cast(TicketLogPullRecord.command_content["modifyTime"].as_string(), Date) == modify_time
                if modify_time
                else True,
            )
            .filter(or_(*search_filters) if search_filters else True)
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
        )
        return PageUtil.paginate(record_query, query.page_num, query.page_size, query.is_page)

    @classmethod
    async def list_latest_records_by_ticket_ids(
        cls, db: AsyncSession, ticket_ids: Iterable[int]
    ) -> dict[int, TicketLogPullRecord]:
        """
        查询工单最新一条日志拉取记录（异步主方法）。
        :param db: 数据库会话
        :param ticket_ids: 工单ID集合
        :return: 以工单ID为键的最新记录映射
        """
        ticket_id_list = [ticket_id for ticket_id in ticket_ids if ticket_id]
        if not ticket_id_list:
            return {}
        rows = list(
            (
                await db.execute(
                    select(TicketLogPullRecord)
                    .options(
                        defer(TicketLogPullRecord.compressed_content),
                        defer(TicketLogPullRecord.exception_detail),
                    )
                    .where(TicketLogPullRecord.ticket_id.in_(ticket_id_list))
                    .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
                )
            )
            .scalars()
            .all()
        )
        record_map: dict[int, TicketLogPullRecord] = {}
        for row in rows:
            record_map.setdefault(row.ticket_id, row)
        return record_map

    @classmethod
    def list_latest_records_by_ticket_ids_sync(
        cls, db: Session, ticket_ids: Iterable[int]
    ) -> dict[int, TicketLogPullRecord]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        ticket_id_list = [ticket_id for ticket_id in ticket_ids if ticket_id]
        if not ticket_id_list:
            return {}
        rows = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(TicketLogPullRecord.ticket_id.in_(ticket_id_list))
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
            .all()
        )
        record_map: dict[int, TicketLogPullRecord] = {}
        for row in rows:
            record_map.setdefault(row.ticket_id, row)
        return record_map

    @classmethod
    def list_recoverable_records(cls, db: Session, statuses: Iterable[str]) -> list[TicketLogPullRecord]:
        """
        查询需要恢复执行的日志拉取记录。
        :param db: 数据库会话
        :param statuses: 可恢复状态列表
        :return: 记录列表
        """
        status_list = [status for status in statuses if status]
        if not status_list:
            return []
        return (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(TicketLogPullRecord.status.in_(status_list))
            .order_by(TicketLogPullRecord.create_time.asc(), TicketLogPullRecord.id.asc())
            .all()
        )

    @classmethod
    def list_polling_records(cls, db: Session, statuses: Iterable[str], limit: int = 200) -> list[TicketLogPullRecord]:
        """
        查询等待外部平台结果的日志拉取记录（未超时），供后台周期任务批量探测。
        :param db: 数据库会话
        :param statuses: 待探测状态列表（如 submitting/polling）
        :param limit: 单次扫描上限
        :return: 记录列表，按最近轮询时间升序
        """
        status_list = [status for status in statuses if status]
        if not status_list:
            return []
        query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.status.in_(status_list),
                (
                    TicketLogPullRecord.poll_deadline_at.is_(None)
                    | (TicketLogPullRecord.poll_deadline_at > datetime.now())
                ),
            )
            .order_by(TicketLogPullRecord.last_polled_at.asc(), TicketLogPullRecord.id.asc())
        )
        if limit and limit > 0:
            query = query.limit(limit)
        return query.all()

    @classmethod
    def list_created_records(cls, db: Session, limit: int = 100) -> list[TicketLogPullRecord]:
        """
        查询已创建但尚未提交外部申请的日志拉取记录，供后台周期任务兜底提交。
        :param db: 数据库会话
        :param limit: 单次扫描上限
        :return: 记录列表，按创建时间升序
        """
        query = (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(TicketLogPullRecord.status == "created")
            .order_by(TicketLogPullRecord.create_time.asc(), TicketLogPullRecord.id.asc())
        )
        if limit and limit > 0:
            query = query.limit(limit)
        return query.all()

    @classmethod
    def list_expired_polling_records(
        cls, db: Session, now: datetime, statuses: Iterable[str]
    ) -> list[TicketLogPullRecord]:
        """
        查询已超过轮询截止时间的日志拉取记录，供后台周期任务标记超时失败。
        :param db: 数据库会话
        :param now: 当前时间
        :param statuses: 待探测状态列表（如 submitting/polling）
        :return: 记录列表
        """
        status_list = [status for status in statuses if status]
        if not status_list:
            return []
        return (
            db.query(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .filter(
                TicketLogPullRecord.status.in_(status_list),
                TicketLogPullRecord.poll_deadline_at.isnot(None),
                TicketLogPullRecord.poll_deadline_at < now,
            )
            .order_by(TicketLogPullRecord.create_time.asc(), TicketLogPullRecord.id.asc())
            .all()
        )

    @classmethod
    def get_storage_config_row(cls, db: Session) -> SysConfig | None:
        """
        获取日志拉取存储配置记录。
        :param db: 数据库会话
        :return: 系统参数记录
        """
        return cls.get_config_row(db, cls.CONFIG_KEY)

    @classmethod
    def get_external_config_row(cls, db: Session) -> SysConfig | None:
        """
        获取日志拉取外部接口配置记录。
        :param db: 数据库会话
        :return: 系统参数记录
        """
        return cls.get_config_row(db, cls.EXTERNAL_CONFIG_KEY)

    @classmethod
    def get_param_example_config_row(cls, db: Session) -> SysConfig | None:
        """
        获取日志拉取参数示例配置记录。
        :param db: 数据库会话
        :return: 系统参数记录
        """
        return cls.get_config_row(db, cls.PARAM_EXAMPLE_CONFIG_KEY)

    @classmethod
    def get_vendor_config_row(cls, db: Session) -> SysConfig | None:
        """
        获取日志拉取商家参数配置记录。
        :param db: 数据库会话
        :return: 系统参数记录
        """
        return cls.get_config_row(db, cls.VENDOR_CONFIG_KEY)

    @classmethod
    def get_config_row(cls, db: Session, config_key: str) -> SysConfig | None:
        """
        按参数键获取系统参数记录。
        :param db: 数据库会话
        :param config_key: 参数键名
        :return: 系统参数记录
        """
        config_row = db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        logger.info(f"获取到的外部配置：{config_key}:{config_row.config_value if config_row else None}")
        return config_row

    @classmethod
    def save_storage_config_row(
        cls,
        db: Session,
        *,
        config_value: str,
        user_name: str,
        remark: str = "工单日志拉取存储与轮询配置",
    ) -> None:
        """
        新增或更新日志拉取存储配置。
        :param db: 数据库会话
        :param config_value: JSON配置值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        cls.save_config_row(
            db,
            config_key=cls.CONFIG_KEY,
            config_name=cls.CONFIG_NAME,
            config_value=config_value,
            user_name=user_name,
            remark=remark,
        )

    @classmethod
    def save_external_config_row(
        cls,
        db: Session,
        *,
        config_value: str,
        user_name: str,
        remark: str = "工单日志拉取外部地址、Cookie 和请求头配置",
    ) -> None:
        """
        新增或更新日志拉取外部接口配置。
        :param db: 数据库会话
        :param config_value: JSON配置值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        cls.save_config_row(
            db,
            config_key=cls.EXTERNAL_CONFIG_KEY,
            config_name=cls.EXTERNAL_CONFIG_NAME,
            config_value=config_value,
            user_name=user_name,
            remark=remark,
        )

    @classmethod
    def save_config_row(
        cls,
        db: Session,
        *,
        config_key: str,
        config_name: str,
        config_value: str,
        user_name: str,
        remark: str,
    ) -> None:
        """
        新增或更新指定系统参数配置。
        :param db: 数据库会话
        :param config_key: 参数键名
        :param config_name: 参数名称
        :param config_value: 参数值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        existing = cls.get_config_row(db, config_key)
        now = datetime.now()
        if existing:
            existing.config_name = existing.config_name or config_name
            existing.config_value = config_value
            existing.update_by = user_name
            existing.update_time = now
            existing.remark = remark
            db.flush()
            return
        db.add(
            SysConfig(
                config_name=config_name,
                config_key=config_key,
                config_value=config_value,
                config_type="N",
                create_by=user_name,
                update_by=user_name,
                create_time=now,
                update_time=now,
                remark=remark,
            )
        )
        db.flush()

    @classmethod
    def list_store_configs(cls, db: Session, query: TicketLogPullStoreConfigQueryModel):
        """
        分页查询门店配置。
        :param db: 数据库会话
        :param query: 查询参数，environment 传入时按环境精确匹配，未传时返回全部环境
        :return: 分页结果
        """
        keyword = str(query.keyword or "").strip()
        filters = []
        if keyword:
            filters.extend(
                [
                    TicketLogPullStoreConfig.group_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.vender_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.org_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.sap_org_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.org_name.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.platform_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.company_no.like(f"%{keyword}%"),
                ]
            )
        # 环境过滤：传值精确匹配；未传不过滤，返回全部环境的门店。
        environment = str(query.environment or "").strip()
        record_query = db.query(TicketLogPullStoreConfig).filter(
            TicketLogPullStoreConfig.environment == environment if environment else True,
            TicketLogPullStoreConfig.group_no == query.group_no if query.group_no else True,
            TicketLogPullStoreConfig.vender_no == query.vender_no if query.vender_no else True,
            TicketLogPullStoreConfig.org_no == query.org_no if query.org_no else True,
            TicketLogPullStoreConfig.sap_org_no == query.sap_org_no if query.sap_org_no else True,
        )
        if filters:
            record_query = record_query.filter(or_(*filters))
        record_query = record_query.order_by(
            TicketLogPullStoreConfig.modifid.desc(), TicketLogPullStoreConfig.id.desc()
        )
        return PageUtil.paginate(record_query, query.page_num, query.page_size, query.is_page)

    @classmethod
    def list_all_store_configs(cls, db: Session) -> list[TicketLogPullStoreConfig]:
        """
        查询全部门店配置。
        :param db: 数据库会话
        :return: 配置列表
        """
        return (
            db.query(TicketLogPullStoreConfig)
            .order_by(TicketLogPullStoreConfig.modifid.desc(), TicketLogPullStoreConfig.id.desc())
            .all()
        )

    @classmethod
    def list_store_configs_by_vender_no(
        cls, db: Session, vender_no: str, environment: str | None = None
    ) -> list[TicketLogPullStoreConfig]:
        """
        按商户编号和环境查询门店配置，供日志拉取弹窗按需加载门店。
        :param db: 数据库会话
        :param vender_no: 商户编号
        :param environment: 环境分组 key，传入时只返回该环境的门店
        :return: 当前商户（及环境）下的门店配置列表
        """
        resolved_vender_no = str(vender_no or "").strip()
        if not resolved_vender_no:
            return []
        query = db.query(TicketLogPullStoreConfig).filter(
            TicketLogPullStoreConfig.vender_no == resolved_vender_no
        )
        resolved_environment = str(environment or "").strip()
        if resolved_environment:
            query = query.filter(TicketLogPullStoreConfig.environment == resolved_environment)
        return query.order_by(TicketLogPullStoreConfig.org_name.asc(), TicketLogPullStoreConfig.id.asc()).all()

    @classmethod
    def get_store_config_by_match(
        cls,
        db: Session,
        *,
        vender_no: str = "",
        org_no: str = "",
        sap_org_no: str = "",
        environment: str = "",
    ) -> TicketLogPullStoreConfig | None:
        """
        按 environment + vender_no + org_no + sap_org_no 联合唯一键查找门店配置。
        :param db: 数据库会话
        :param vender_no: 商户编号
        :param org_no: 机构编号
        :param sap_org_no: SAP机构编号
        :param environment: 环境分组 key
        :return: 匹配到的配置
        """
        query = db.query(TicketLogPullStoreConfig)
        vender_no = str(vender_no or "").strip()
        org_no = str(org_no or "").strip()
        sap_org_no = str(sap_org_no or "").strip()
        environment = str(environment or "").strip()
        return (
            query.filter(
                func.coalesce(TicketLogPullStoreConfig.environment, "") == environment,
                func.coalesce(TicketLogPullStoreConfig.vender_no, "") == vender_no,
                func.coalesce(TicketLogPullStoreConfig.org_no, "") == org_no,
                func.coalesce(TicketLogPullStoreConfig.sap_org_no, "") == sap_org_no,
            )
            .order_by(TicketLogPullStoreConfig.modifid.desc())
            .first()
        )

    @classmethod
    def save_store_config(cls, db: Session, store: TicketLogPullStoreConfig) -> TicketLogPullStoreConfig:
        """
        新增或更新门店配置。
        :param db: 数据库会话
        :param store: 门店配置对象
        :return: 保存后的对象
        """
        existing = None
        if store.org_no or store.sap_org_no or store.vender_no:
            existing = cls.get_store_config_by_match(
                db,
                vender_no=store.vender_no,
                org_no=store.org_no or "",
                sap_org_no=store.sap_org_no or "",
                environment=store.environment or "",
            )
        if existing:
            for field in (
                "environment",
                "group_no",
                "vender_no",
                "region_no",
                "org_no",
                "org_name",
                "sap_org_no",
                "platform_no",
                "parent_org_no",
                "perm_node_id",
                "org_type",
                "company_no",
                "city_no",
                "biz_type_no",
                "status",
                "created",
                "modifid",
                "open_date",
                "language_desc",
            ):
                setattr(existing, field, getattr(store, field))
            db.flush()
            return existing
        db.add(store)
        db.flush()
        return store

    @classmethod
    def delete_all_store_configs(cls, db: Session) -> int:
        """
        清空门店配置表。
        :param db: 数据库会话
        :return: 受影响行数
        """
        return db.query(TicketLogPullStoreConfig).delete(synchronize_session=False)

    @classmethod
    def delete_store_configs_by_environment(cls, db: Session, environment: str) -> int:
        """
        删除指定环境的门店配置，供覆盖导入只清空所选环境旧数据使用。
        :param db: 数据库会话
        :param environment: 环境分组 key
        :return: 受影响行数
        """
        resolved_environment = str(environment or "").strip()
        return (
            db.query(TicketLogPullStoreConfig)
            .filter(TicketLogPullStoreConfig.environment == resolved_environment)
            .delete(synchronize_session=False)
        )

    @classmethod
    def list_project_vendor_maps(
        cls, db: Session, query: TicketLogPullProjectVendorMapQueryModel
    ) -> list[TicketLogPullProjectVendorMap] | PageUtil:
        """
        查询项目商家映射。
        :param db: 数据库会话
        :param query: 查询参数
        :return: 列表或分页结果
        """
        keyword = str(query.keyword or "").strip()
        record_query = db.query(TicketLogPullProjectVendorMap).filter(
            TicketLogPullProjectVendorMap.project_id == query.project_id if query.project_id else True
        )
        if keyword:
            record_query = record_query.filter(
                or_(
                    TicketLogPullProjectVendorMap.project_name.like(f"%{keyword}%"),
                    TicketLogPullProjectVendorMap.vender_no.like(f"%{keyword}%"),
                )
            )
        record_query = record_query.order_by(
            TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc()
        )
        return PageUtil.paginate(record_query, query.page_num, query.page_size, query.is_page)

    @classmethod
    def list_all_project_vendor_maps(cls, db: Session) -> list[TicketLogPullProjectVendorMap]:
        """
        查询全部项目商家映射。
        :param db: 数据库会话
        :return: 映射列表
        """
        return (
            db.query(TicketLogPullProjectVendorMap)
            .order_by(TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc())
            .all()
        )

    @classmethod
    def get_project_vendor_map_by_project_id(
        cls, db: Session, project_id: int
    ) -> TicketLogPullProjectVendorMap | None:
        """
        根据项目ID获取商家映射。
        :param db: 数据库会话
        :param project_id: 项目ID
        :return: 映射对象
        """
        return (
            db.query(TicketLogPullProjectVendorMap)
            .filter(TicketLogPullProjectVendorMap.project_id == project_id)
            .first()
        )

    @classmethod
    def save_project_vendor_map(
        cls, db: Session, project_vendor_map: TicketLogPullProjectVendorMap
    ) -> TicketLogPullProjectVendorMap:
        """
        新增或更新项目商家映射。
        :param db: 数据库会话
        :param project_vendor_map: 映射对象
        :return: 保存后的对象
        """
        existing = cls.get_project_vendor_map_by_project_id(db, project_vendor_map.project_id)
        if existing:
            existing.project_name = project_vendor_map.project_name
            existing.vender_no = project_vendor_map.vender_no
            existing.modifid = project_vendor_map.modifid
            db.flush()
            return existing
        db.add(project_vendor_map)
        db.flush()
        return project_vendor_map

    @classmethod
    def verify_store_by_org_no(
        cls, db: Session, *, vendor_no: str, org_no: str, environment: str | None = None
    ) -> bool:
        """
        按环境 + 商家编号 + org_no 校验门店是否存在于 ticket_log_pull_store_config 表中。
        :param db: 数据库会话
        :param vendor_no: 商户编号
        :param org_no: 机构编号
        :param environment: 环境分组 key，传入时只校验该环境的门店
        :return: 匹配到记录返回 True，否则返回 False
        """
        resolved_vendor_no = str(vendor_no or "").strip()
        resolved_org = str(org_no or "").strip()
        if not resolved_vendor_no or not resolved_org:
            return False
        query = db.query(TicketLogPullStoreConfig).filter(
            TicketLogPullStoreConfig.vender_no == resolved_vendor_no,
            TicketLogPullStoreConfig.org_no == resolved_org,
        )
        resolved_environment = str(environment or "").strip()
        if resolved_environment:
            query = query.filter(TicketLogPullStoreConfig.environment == resolved_environment)
        row = query.first()
        return row is not None


    # ------------------------------------------------------------------
    # 批9 异步化：接口层直 await 链路所需的异步 DAO 方法（语义与同步版一致）
    # ------------------------------------------------------------------

    @classmethod
    async def add_record_async(cls, db: AsyncSession, record: TicketLogPullRecord) -> TicketLogPullRecord:
        """
        新增日志拉取记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param record: 日志拉取记录对象
        :return: 保存后的记录
        """
        db.add(record)
        await db.flush()
        return record

    @classmethod
    async def get_record_by_id_async(cls, db: AsyncSession, record_id: int) -> TicketLogPullRecord | None:
        """
        根据记录ID查询日志拉取记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param record_id: 记录ID
        :return: 记录对象
        """
        stmt = select(TicketLogPullRecord).where(TicketLogPullRecord.id == record_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_record_meta_by_id_async(cls, db: AsyncSession, record_id: int) -> TicketLogPullRecord | None:
        """
        根据记录ID查询日志拉取记录（轻量版，异步主方法，语义与同步版一致）。

        与 get_record_by_id_async 的差异：defer 压缩正文和异常堆栈两个长文本列，
        避免把最多兆级的 compressed_content 拉进内存。

        :param db: 异步数据库会话
        :param record_id: 记录ID
        :return: 记录对象（大列为延迟加载）
        """
        stmt = (
            select(TicketLogPullRecord)
            .options(
                defer(TicketLogPullRecord.compressed_content),
                defer(TicketLogPullRecord.exception_detail),
            )
            .where(TicketLogPullRecord.id == record_id)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def update_record_async(cls, db: AsyncSession, record_id: int, data: dict) -> None:
        """
        更新日志拉取记录字段（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param record_id: 记录ID
        :param data: 待更新字段
        :return: 无
        """
        await db.execute(update(TicketLogPullRecord).where(TicketLogPullRecord.id == record_id).values(**data))

    @classmethod
    async def get_config_row_async(cls, db: AsyncSession, config_key: str) -> SysConfig | None:
        """
        按参数键获取系统参数记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_key: 参数键名
        :return: 系统参数记录
        """
        stmt = select(SysConfig).where(SysConfig.config_key == config_key)
        config_row = (await db.execute(stmt)).scalars().first()
        logger.info(f"获取到的外部配置：{config_key}:{config_row.config_value if config_row else None}")
        return config_row

    @classmethod
    async def get_storage_config_row_async(cls, db: AsyncSession) -> SysConfig | None:
        """
        获取日志拉取存储配置记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 系统参数记录
        """
        return await cls.get_config_row_async(db, cls.CONFIG_KEY)

    @classmethod
    async def get_external_config_row_async(cls, db: AsyncSession) -> SysConfig | None:
        """
        获取日志拉取外部接口配置记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 系统参数记录
        """
        return await cls.get_config_row_async(db, cls.EXTERNAL_CONFIG_KEY)

    @classmethod
    async def get_param_example_config_row_async(cls, db: AsyncSession) -> SysConfig | None:
        """
        获取日志拉取参数示例配置记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 系统参数记录
        """
        return await cls.get_config_row_async(db, cls.PARAM_EXAMPLE_CONFIG_KEY)

    @classmethod
    async def get_vendor_config_row_async(cls, db: AsyncSession) -> SysConfig | None:
        """
        获取日志拉取商家参数配置记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 系统参数记录
        """
        return await cls.get_config_row_async(db, cls.VENDOR_CONFIG_KEY)

    @classmethod
    async def save_config_row_async(
        cls,
        db: AsyncSession,
        *,
        config_key: str,
        config_name: str,
        config_value: str,
        user_name: str,
        remark: str,
    ) -> None:
        """
        新增或更新指定系统参数配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_key: 参数键名
        :param config_name: 参数名称
        :param config_value: 参数值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        existing = await cls.get_config_row_async(db, config_key)
        now = datetime.now()
        if existing:
            existing.config_name = existing.config_name or config_name
            existing.config_value = config_value
            existing.update_by = user_name
            existing.update_time = now
            existing.remark = remark
            await db.flush()
            return
        db.add(
            SysConfig(
                config_name=config_name,
                config_key=config_key,
                config_value=config_value,
                config_type="N",
                create_by=user_name,
                update_by=user_name,
                create_time=now,
                update_time=now,
                remark=remark,
            )
        )
        await db.flush()

    @classmethod
    async def save_storage_config_row_async(
        cls,
        db: AsyncSession,
        *,
        config_value: str,
        user_name: str,
        remark: str = "工单日志拉取存储与轮询配置",
    ) -> None:
        """
        新增或更新日志拉取存储配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_value: JSON配置值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        await cls.save_config_row_async(
            db,
            config_key=cls.CONFIG_KEY,
            config_name=cls.CONFIG_NAME,
            config_value=config_value,
            user_name=user_name,
            remark=remark,
        )

    @classmethod
    async def save_external_config_row_async(
        cls,
        db: AsyncSession,
        *,
        config_value: str,
        user_name: str,
        remark: str = "工单日志拉取外部地址、Cookie 和请求头配置",
    ) -> None:
        """
        新增或更新日志拉取外部接口配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_value: JSON配置值
        :param user_name: 当前操作用户名
        :param remark: 配置备注
        :return: 无
        """
        await cls.save_config_row_async(
            db,
            config_key=cls.EXTERNAL_CONFIG_KEY,
            config_name=cls.EXTERNAL_CONFIG_NAME,
            config_value=config_value,
            user_name=user_name,
            remark=remark,
        )

    @classmethod
    async def list_store_configs_async(cls, db: AsyncSession, query: TicketLogPullStoreConfigQueryModel):
        """
        分页查询门店配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param query: 查询参数，environment 传入时按环境精确匹配，未传时返回全部环境
        :return: 分页结果
        """
        keyword = str(query.keyword or "").strip()
        conditions = []
        if keyword:
            conditions.extend(
                [
                    TicketLogPullStoreConfig.group_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.vender_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.org_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.sap_org_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.org_name.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.platform_no.like(f"%{keyword}%"),
                    TicketLogPullStoreConfig.company_no.like(f"%{keyword}%"),
                ]
            )
        # 环境过滤：传值精确匹配；未传不过滤，返回全部环境的门店。
        environment = str(query.environment or "").strip()
        stmt = (
            select(TicketLogPullStoreConfig)
            .where(
                TicketLogPullStoreConfig.environment == environment if environment else True,
                TicketLogPullStoreConfig.group_no == query.group_no if query.group_no else True,
                TicketLogPullStoreConfig.vender_no == query.vender_no if query.vender_no else True,
                TicketLogPullStoreConfig.org_no == query.org_no if query.org_no else True,
                TicketLogPullStoreConfig.sap_org_no == query.sap_org_no if query.sap_org_no else True,
            )
            .order_by(TicketLogPullStoreConfig.modifid.desc(), TicketLogPullStoreConfig.id.desc())
        )
        if conditions:
            stmt = stmt.where(or_(*conditions))
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    async def list_all_store_configs_async(cls, db: AsyncSession) -> list[TicketLogPullStoreConfig]:
        """
        查询全部门店配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 配置列表
        """
        stmt = select(TicketLogPullStoreConfig).order_by(
            TicketLogPullStoreConfig.modifid.desc(), TicketLogPullStoreConfig.id.desc()
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_store_configs_by_vender_no_async(
        cls, db: AsyncSession, vender_no: str, environment: str | None = None
    ) -> list[TicketLogPullStoreConfig]:
        """
        按商户编号和环境查询门店配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param vender_no: 商户编号
        :param environment: 环境分组 key，传入时只返回该环境的门店
        :return: 当前商户（及环境）下的门店配置列表
        """
        resolved_vender_no = str(vender_no or "").strip()
        if not resolved_vender_no:
            return []
        stmt = select(TicketLogPullStoreConfig).where(
            TicketLogPullStoreConfig.vender_no == resolved_vender_no
        )
        resolved_environment = str(environment or "").strip()
        if resolved_environment:
            stmt = stmt.where(TicketLogPullStoreConfig.environment == resolved_environment)
        stmt = stmt.order_by(TicketLogPullStoreConfig.org_name.asc(), TicketLogPullStoreConfig.id.asc())
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def delete_store_configs_by_environment_async(cls, db: AsyncSession, environment: str) -> int:
        """
        删除指定环境的门店配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param environment: 环境分组 key
        :return: 受影响行数
        """
        resolved_environment = str(environment or "").strip()
        result = await db.execute(
            delete(TicketLogPullStoreConfig).where(TicketLogPullStoreConfig.environment == resolved_environment)
        )
        return result.rowcount or 0

    @classmethod
    async def list_project_vendor_maps_async(
        cls, db: AsyncSession, query: TicketLogPullProjectVendorMapQueryModel
    ):
        """
        查询项目商家映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param query: 查询参数
        :return: 列表或分页结果
        """
        keyword = str(query.keyword or "").strip()
        stmt = select(TicketLogPullProjectVendorMap).where(
            TicketLogPullProjectVendorMap.project_id == query.project_id if query.project_id else True
        )
        if keyword:
            stmt = stmt.where(
                or_(
                    TicketLogPullProjectVendorMap.project_name.like(f"%{keyword}%"),
                    TicketLogPullProjectVendorMap.vender_no.like(f"%{keyword}%"),
                )
            )
        stmt = stmt.order_by(
            TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc()
        )
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    async def list_all_project_vendor_maps_async(cls, db: AsyncSession) -> list[TicketLogPullProjectVendorMap]:
        """
        查询全部项目商家映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 映射列表
        """
        stmt = select(TicketLogPullProjectVendorMap).order_by(
            TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc()
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_project_vendor_map_by_project_id_async(
        cls, db: AsyncSession, project_id: int
    ) -> TicketLogPullProjectVendorMap | None:
        """
        根据项目ID获取商家映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param project_id: 项目ID
        :return: 映射对象
        """
        stmt = select(TicketLogPullProjectVendorMap).where(
            TicketLogPullProjectVendorMap.project_id == project_id
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def save_project_vendor_map_async(
        cls, db: AsyncSession, project_vendor_map: TicketLogPullProjectVendorMap
    ) -> TicketLogPullProjectVendorMap:
        """
        新增或更新项目商家映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param project_vendor_map: 映射对象
        :return: 保存后的对象
        """
        existing = await cls.get_project_vendor_map_by_project_id_async(db, project_vendor_map.project_id)
        if existing:
            existing.project_name = project_vendor_map.project_name
            existing.vender_no = project_vendor_map.vender_no
            existing.modifid = project_vendor_map.modifid
            await db.flush()
            return existing
        db.add(project_vendor_map)
        await db.flush()
        return project_vendor_map


    @classmethod
    async def list_ticket_records_async(cls, db: AsyncSession, query: TicketLogPullQueryModel):
        """
        分页查询指定工单的日志拉取记录（异步主方法，语义与同步版一致）。

        注意：不带 defer 选项。AsyncPageUtil.paginate 返回前会在会话内做
        CamelCaseUtil.transform_result（遍历 ORM 全部列），带 defer 会在
        序列化时触发同步懒加载并抛 MissingGreenlet（批9 结论）；同步版的
        懒加载同样会实际加载大列，因此不 defer 与同步版执行语义一致。
        :param db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        conditions = [
            TicketLogPullRecord.ticket_id == query.ticket_id,
            TicketLogPullRecord.status == query.status if query.status else True,
        ]
        # 与同步版口径一致：传了 environment 就按分组/复合值过滤
        environment_condition = cls.build_environment_filter(query.environment)
        if environment_condition is not None:
            conditions.append(environment_condition)
        stmt = (
            select(TicketLogPullRecord)
            .where(*conditions)
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
        )
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    async def list_log_pull_records_async(
        cls,
        db: AsyncSession,
        query: TicketLogPullQueryModel,
        environment_legacy_values: Iterable[str] | None = None,
    ):
        """
        分页查询日志拉取管理记录（异步主方法，语义与同步版一致）。

        注意：不带 defer 选项。AsyncPageUtil.paginate 返回前会在会话内做
        CamelCaseUtil.transform_result（遍历 ORM 全部列），带 defer 会在
        序列化时触发同步懒加载并抛 MissingGreenlet；同步版的懒加载同样会
        实际加载大列，因此不 defer 与同步版执行语义一致。
        :param db: 异步数据库会话
        :param query: 查询参数
        :param environment_legacy_values: 环境分组下的历史子环境 key，用于兼容旧记录的环境过滤
        :return: 分页结果或列表
        """
        keyword = str(query.keyword or "").strip()
        ticket_no = str(query.ticket_no or "").strip()
        modify_time = query.modify_time
        if isinstance(modify_time, str):
            modify_time = modify_time.strip() or None
            if modify_time:
                modify_time = date.fromisoformat(modify_time)
        search_texts = [text for text in (keyword, ticket_no) if text]
        search_filters = []
        for text in search_texts:
            search_filters.extend(
                [
                    TicketLogPullRecord.status_desc.like(f"%{text}%"),
                    TicketLogPullRecord.error_message.like(f"%{text}%"),
                    TicketLogPullRecord.content_summary.like(f"%{text}%"),
                    TicketLogPullRecord.storage_path.like(f"%{text}%"),
                    TicketLogPullRecord.command_result_url.like(f"%{text}%"),
                    TicketLogPullRecord.external_serial_number.like(f"%{text}%"),
                    Ticket.ticket_no.like(f"%{text}%"),
                    Ticket.title.like(f"%{text}%"),
                    Ticket.merchant_name.like(f"%{text}%"),
                ]
            )

        # 环境过滤：兼容分组 key、分组:子环境复合值以及历史子环境 key
        environment_condition = cls.build_environment_filter(
            query.environment, environment_legacy_values
        )
        stmt = (
            select(TicketLogPullRecord)
            .outerjoin(Ticket, Ticket.ticket_id == TicketLogPullRecord.ticket_id)
            .where(
                TicketLogPullRecord.ticket_id == query.ticket_id if query.ticket_id is not None else True,
                TicketLogPullRecord.status == query.status if query.status else True,
                environment_condition if environment_condition is not None else True,
                TicketLogPullRecord.vendor_id == query.vendor_id if query.vendor_id is not None else True,
                TicketLogPullRecord.store_id == query.store_id if query.store_id is not None else True,
                TicketLogPullRecord.pos_no == query.pos_no if query.pos_no is not None else True,
                cast(TicketLogPullRecord.command_content["modifyTime"].as_string(), Date) == modify_time
                if modify_time
                else True,
            )
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
        )
        if search_filters:
            stmt = stmt.where(or_(*search_filters))
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)


    @classmethod
    async def get_latest_success_record_by_ticket_id_async(
        cls, db: AsyncSession, ticket_id: int
    ) -> TicketLogPullRecord | None:
        """
        查询指定工单最近一条成功的日志拉取记录（异步主方法，语义与同步版一致）。

        注意：不带 defer 选项（批9 结论：AsyncPageUtil/异步序列化路径触碰
        defer 列会抛 MissingGreenlet；同步懒加载本就实际加载大列）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :return: 成功的日志拉取记录，未命中返回 None
        """
        stmt = (
            select(TicketLogPullRecord)
            .where(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.status == "success",
            )
            .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()
