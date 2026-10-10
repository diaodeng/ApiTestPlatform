"""Unidata 常用 SQL 片段 ORM 实体。

表由启动时 Base.metadata.create_all 自动创建（模块经 controller -> service -> dao -> do
导入链注册到 Base.metadata）。
"""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键；with_variant 仅在 sqlite 方言降级为 INTEGER 使自增生效
# （单测内存库用），MySQL 下仍是 BIGINT。
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class UnidataSqlSnippet(Base):
    """大数据查询常用 SQL 片段。

    create_by 存创建人账号（sys_user.user_name），作为「只看自己 / 查看所有」的
    归属依据；del_flag 软删，物理数据保留。
    """

    __tablename__ = "unidata_sql_snippet"

    snippet_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="片段主键")
    snippet_name = Column(String(64, collation="utf8_general_ci"), nullable=False, comment="片段名称")
    sql_text = Column(Text, nullable=False, comment="SQL 内容")
    remark = Column(String(500, collation="utf8_general_ci"), nullable=False, default="", comment="备注")
    create_by = Column(String(64, collation="utf8_general_ci"), nullable=False, comment="创建人账号")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    del_flag = Column(String(1, collation="utf8_general_ci"), nullable=False, default="0", comment="删除标志")
