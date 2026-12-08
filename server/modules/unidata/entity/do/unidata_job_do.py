"""大数据导数作业 ORM 实体：作业（模板×变量矩阵）与展开实例。

生命周期：
- 作业 job：PENDING(排队) -> RUNNING(逐实例执行) -> COMPLETED(全部成功) /
  PARTIAL(部分失败) / FAILED(全部失败或作业级错误) / CANCELED；
- 实例 item：PENDING -> RUNNING -> SUCCESS / FAILED；单实例失败不中断作业，
  支持作业级「重试失败实例」只重跑 FAILED 的项。
产物：实例级 CSV 文件；local 渠道作业末打包 ZIP 供页面下载（保留 24h 后清理），
sftp 渠道逐文件上传成功后删除本地临时 CSV。服务重启后遗留进行中作业由启动
钩子标记 FAILED（执行协程随进程丢失，失败实例可重试）。
"""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键；with_variant 仅在 sqlite 方言降级为 INTEGER 使自增生效
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class UnidataBatchJob(Base):
    """导数作业：一组 SQL 模板 × 变量矩阵展开出的批量导出计划。"""

    __tablename__ = "unidata_batch_job"

    job_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="作业主键")
    job_name = Column(String(64), nullable=False, default="", comment="作业名称")
    create_by = Column(String(64), nullable=False, comment="创建人账号")
    source_code = Column(String(32), nullable=False, comment="数据源编码")
    engine = Column(String(16), nullable=False, default="", comment="执行引擎（空则用数据源默认引擎）")
    agent_code = Column(
        String(64), nullable=False, default="", comment="指定执行节点编码（空则每批自动随机；仅执行节点代理类型）"
    )
    channel = Column(String(8), nullable=False, default="local", comment="产物渠道：local 页面下载 / sftp 上传")
    storage_config_id = Column(BigInteger, nullable=True, comment="数据存储配置主键（sftp 渠道必填）")
    remote_dir = Column(String(256), nullable=False, default="", comment="SFTP 目标子目录（可含 ${var} 占位）")
    file_name_tpl = Column(String(128), nullable=False, default="", comment="文件名模板（可含 ${var}，空则自动命名）")
    templates_json = Column(Text, nullable=False, comment="SQL 模板快照 JSON：[{name, sql}]")
    variables_json = Column(Text, nullable=False, comment="变量定义快照 JSON（创建时已校验展开）")
    status = Column(
        String(16),
        nullable=False,
        default="PENDING",
        comment="PENDING/RUNNING/COMPLETED/PARTIAL/FAILED/CANCELED",
    )
    total_items = Column(Integer, nullable=False, default=0, comment="展开实例总数")
    success_items = Column(Integer, nullable=False, default=0, comment="成功实例数")
    failed_items = Column(Integer, nullable=False, default=0, comment="失败实例数")
    zip_path = Column(String(512), nullable=False, default="", comment="local 渠道产物 ZIP 绝对路径")
    error_message = Column(String(1000), nullable=False, default="", comment="作业级失败/中断原因")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    finish_time = Column(DateTime, nullable=True, comment="结束时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")


class UnidataBatchJobItem(Base):
    """导数作业实例：一个（SQL 模板 × 变量组合）的最小执行单元。"""

    __tablename__ = "unidata_batch_job_item"

    item_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="实例主键")
    job_id = Column(BigInteger, nullable=False, index=True, comment="所属作业主键")
    seq = Column(Integer, nullable=False, default=0, comment="作业内序号（1 起，决定执行顺序）")
    template_name = Column(String(64), nullable=False, default="", comment="SQL 模板名称（如 销售/售后支付）")
    variables_json = Column(Text, nullable=False, comment="本实例的变量取值 JSON（渲染快照）")
    sql_text = Column(Text, nullable=False, comment="渲染后的完整 SQL（创建时快照，便于排障与重试复用）")
    file_name = Column(
        String(256), nullable=False, default="", comment="产物文件名（创建时按模板预生成，重试同名幂等）"
    )
    status = Column(
        String(16), nullable=False, default="PENDING", comment="PENDING/RUNNING/SUCCESS/FAILED"
    )
    exported_rows = Column(BigInteger, nullable=False, default=0, comment="已导出行数")
    local_path = Column(String(512), nullable=False, default="", comment="本地 CSV 产物绝对路径")
    remote_path = Column(String(512), nullable=False, default="", comment="SFTP 对象 key（相对 base_dir）")
    error_message = Column(String(1000), nullable=False, default="", comment="失败原因")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    finish_time = Column(DateTime, nullable=True, comment="结束时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
