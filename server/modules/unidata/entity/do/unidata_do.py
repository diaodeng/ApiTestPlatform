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


class UnidataExportTask(Base):
    """大数据批量导出任务（>1 万行）。

    生命周期：PENDING(排队) -> COUNTING(统计总行数) -> RUNNING(分批执行)
    -> COMPLETED / FAILED / CANCELED；执行协程随进程存活，服务重启后遗留的
    进行中任务由启动钩子标记 FAILED。产物为 ZIP（内含拆分的多个 CSV 分片，
    每分片独立表头 + BOM），按保留期清理。
    """

    __tablename__ = "unidata_export_task"

    task_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="任务主键")
    create_by = Column(String(64, collation="utf8_general_ci"), nullable=False, comment="创建人账号")
    source_code = Column(String(32, collation="utf8_general_ci"), nullable=False, comment="数据源编码")
    engine = Column(
        String(16, collation="utf8_general_ci"), nullable=False, default="", comment="执行引擎（空则用数据源默认引擎）"
    )
    sql_text = Column(Text, nullable=False, comment="导出 SQL")
    export_format = Column(
        String(8, collation="utf8_general_ci"), nullable=False, default="csv", comment="导出格式（当前仅 csv）"
    )
    target_rows = Column(BigInteger, nullable=False, comment="目标行数上限")
    truncate_when_over = Column(
        String(1, collation="utf8_general_ci"), nullable=False, default="0", comment="总行数超上限时是否只导前 N 行"
    )
    status = Column(
        String(16, collation="utf8_general_ci"),
        nullable=False,
        default="PENDING",
        comment="PENDING/COUNTING/RUNNING/COMPLETED/FAILED/CANCELED",
    )
    total_rows = Column(BigInteger, nullable=True, comment="COUNT 统计的实际总行数")
    exported_rows = Column(BigInteger, nullable=False, default=0, comment="已导出行数")
    batch_no = Column(Integer, nullable=False, default=0, comment="当前批次号")
    total_batches = Column(Integer, nullable=False, default=0, comment="总批次数")
    file_path = Column(
        String(512, collation="utf8_general_ci"), nullable=False, default="", comment="产物 ZIP 绝对路径"
    )
    file_rows = Column(BigInteger, nullable=False, default=0, comment="最终写入文件的行数")
    error_message = Column(
        String(1000, collation="utf8_general_ci"), nullable=False, default="", comment="失败/中断原因"
    )
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    finish_time = Column(DateTime, nullable=True, comment="结束时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
