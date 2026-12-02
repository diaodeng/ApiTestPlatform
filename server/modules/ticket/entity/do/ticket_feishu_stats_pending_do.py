"""飞书统计指令待确认记录 ORM 实体。

@机器人 统计指令命中 SQL 片段后，SQL 不能直接放在卡片按钮的 value 里
（载荷尺寸受限），先落本表，确认卡片按钮只携带记录 ID；点击确认后按 ID
取回 SQL 执行。表由启动时 Base.metadata.create_all 自动创建（模块经
controller -> service -> dao -> do 导入链注册到 Base.metadata）。

生命周期：pending（待确认）→ confirmed（已确认待执行）→ executed / failed；
cancelled（卡片取消）与 expired（超时未确认）为终态。
"""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键；with_variant 仅在 sqlite 方言降级为 INTEGER 使自增生效
# （单测内存库用），MySQL 下仍是 BIGINT。
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class TicketFeishuStatsPending(Base):
    """飞书统计指令待确认记录（SQL 片段确认执行链路的中间态）。"""

    __tablename__ = "ticket_feishu_stats_pending"

    id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="记录主键")
    ticket_id = Column(BigInteger, nullable=False, index=True, comment="工单ID")
    chat_id = Column(String(128), nullable=False, default="", comment="指令所在群 chat_id")
    thread_id = Column(String(128), nullable=False, default="", comment="话题 ID")
    message_id = Column(String(128), nullable=False, default="", comment="触发指令的消息 ID")
    source_code = Column(String(64), nullable=False, default="", comment="数据源编码")
    sql_text = Column(Text, nullable=False, comment="变量替换后的待执行 SQL")
    variables_json = Column(Text, nullable=False, default="", comment="LLM 识别的变量值 JSON")
    snippet_id = Column(String(64), nullable=False, default="", comment="片段ID（字符串化）")
    snippet_name = Column(String(128), nullable=False, default="", comment="片段名称")
    export_task_id = Column(BigInteger, nullable=True, comment="关联的批量导数任务ID（确认创建后回填）")
    status = Column(
        String(20),
        nullable=False,
        default="pending",
        comment="状态：pending/confirmed/executed/failed/cancelled/expired",
    )
    operator_open_id = Column(String(64), nullable=False, default="", comment="指令发起人 open_id")
    result_summary = Column(String(500), nullable=False, default="", comment="执行结果摘要")
    error_message = Column(String(1000), nullable=False, default="", comment="失败原因")
    file_message_id = Column(String(128), nullable=False, default="", comment="结果文件回帖消息 ID")
    expire_time = Column(DateTime, nullable=False, comment="确认截止时间（超时未确认作废）")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
