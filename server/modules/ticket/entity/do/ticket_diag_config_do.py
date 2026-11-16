from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.mysql import JSON, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker


class TicketDiagConfigEntry(Base):
    """
    工单AI诊断分层配置条目。

    承载四层作用域（global/project/module_common/module_project）的资源映射
    与排查知识：resource 类条目 content 存 JSON（由 VO Pydantic 模型校验），
    knowledge 类条目 content 存自由 Markdown 正文。
    """

    __tablename__ = "ai_diag_config_entry"
    __table_args__ = (
        Index("idx_diag_entry_resolve", "enabled", "del_flag", "scope_type", "project_id", "module_code"),
        Index("idx_diag_entry_project", "project_id"),
        Index("idx_diag_entry_module", "module_code"),
        Index("idx_diag_entry_type", "entry_type", "resource_type", "resource_key"),
    )

    entry_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        nullable=False,
        unique=True,
        default=snowIdWorker.get_id,
        comment="主键",
    )
    scope_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="global", comment="作用域: global/module_common/project/module_project"
    )
    project_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, comment="项目ID，global/module_common 固定0"
    )
    module_code: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", comment="模块编码，global/project 固定空串"
    )
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="条目类型: resource/knowledge")
    resource_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="",
        comment="资源类型: backend_app/pos_log_profile/database/sqlite/code_repo/identifier",
    )
    resource_key: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", comment="资源唯一键，同键按作用域优先级覆盖"
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False, comment="标题（列表展示与关键词匹配）")
    content: Mapped[str] = mapped_column(
        MEDIUMTEXT().with_variant(Text, "sqlite"), nullable=False, comment="resource=JSON配置；knowledge=Markdown正文"
    )
    tags: Mapped[str] = mapped_column(String(512), nullable=False, default="", comment="逗号分隔标签，检索用")
    source_url: Mapped[str] = mapped_column(String(512), nullable=False, default="", comment="原文链接，备查不抓取")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序")
    create_by: Mapped[str] = mapped_column(String(64), nullable=True, default="", comment="创建者")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
    update_by: Mapped[str] = mapped_column(String(64), nullable=True, default="", comment="更新者")
    update_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="更新时间")
    remark: Mapped[str] = mapped_column(String(500), nullable=True, default="", comment="备注")
    del_flag: Mapped[str] = mapped_column(String(1), nullable=False, default="0", comment="删除标志")


class TicketDiagDbColumnDict(Base):
    """
    工单AI诊断数据库字段字典（全局）。

    按 (db_key, table_name, column_name) 全局唯一；表级/库级描述复用同表
    特殊行（column_name='__table__' / '__db__'），不单设表。
    """

    __tablename__ = "ai_diag_db_column_dict"
    __table_args__ = (
        Index("uk_diag_dict_col", "db_key", "table_name", "column_name", unique=True),
        Index("idx_diag_dict_module", "related_module_codes", "table_name"),
        Index("idx_diag_dict_enabled", "enabled", "del_flag"),
    )

    dict_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        nullable=False,
        unique=True,
        default=snowIdWorker.get_id,
        comment="主键",
    )
    db_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="数据库标识，如 pos_db/payment_db")
    table_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="表名；库级描述固定为 __db__")
    column_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="字段名；表级描述固定为 __table__")
    column_type: Mapped[str] = mapped_column(String(64), nullable=False, default="", comment="数据类型")
    column_desc: Mapped[str] = mapped_column(String(1024), nullable=False, comment="字段业务含义")
    enum_values: Mapped[list | None] = mapped_column(JSON, nullable=True, comment="枚举值列表")
    related_module_codes: Mapped[str] = mapped_column(
        String(512), nullable=False, default="", comment="关联模块编码逗号分隔"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    create_by: Mapped[str] = mapped_column(String(64), nullable=True, default="", comment="创建者")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
    update_by: Mapped[str] = mapped_column(String(64), nullable=True, default="", comment="更新者")
    update_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="更新时间")
    del_flag: Mapped[str] = mapped_column(String(1), nullable=False, default="0", comment="删除标志")
