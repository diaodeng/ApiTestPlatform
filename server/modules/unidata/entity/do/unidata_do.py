"""Unidata 常用 SQL 片段 ORM 实体。

表由启动时 Base.metadata.create_all 自动创建（模块经 controller -> service -> dao -> do
导入链注册到 Base.metadata）。
"""
from datetime import datetime

from sqlalchemy import JSON, BigInteger, Column, DateTime, Integer, String, Text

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
    task_name = Column(
        String(64, collation="utf8_general_ci"), nullable=False, default="", comment="自定义导出任务名称"
    )
    source_code = Column(String(32, collation="utf8_general_ci"), nullable=False, comment="数据源编码")
    engine = Column(
        String(16, collation="utf8_general_ci"), nullable=False, default="", comment="执行引擎（空则用数据源默认引擎）"
    )
    agent_code = Column(
        String(64, collation="utf8_general_ci"),
        nullable=False,
        default="",
        comment="指定执行节点编码（空则每批自动随机选择；仅执行节点代理类型使用）",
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
    agent_persist = Column(
        JSON,
        nullable=True,
        comment="执行节点留档状态（二期）：{status, agentCode, resourceId, sha256, expiresAt, error}",
    )
    error_message = Column(
        String(1000, collation="utf8_general_ci"), nullable=False, default="", comment="失败/中断原因"
    )
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    finish_time = Column(DateTime, nullable=True, comment="结束时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")


class UnidataGridJob(Base):
    """生产查询执行节点池任务审计表。

    执行节点类型（unidata_grid）数据源的每次网关代执行请求落一行：记录请求人、
    执行节点（agent_code）、请求类型与 SQL（只读查询，便于排障）及结果状态。
    任务本身不做持久化队列（派发/等待由 Agent WebSocket 通道同步完成），
    本表仅作审计与排障；DONE/FAILED 记录保留 24 小时后由惰性清理删除。
    """

    __tablename__ = "unidata_grid_job"

    job_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="任务审计主键")
    request_user = Column(
        String(64, collation="utf8_general_ci"), nullable=False, default="", comment="发起查询的登录账号"
    )
    source_code = Column(String(32, collation="utf8_general_ci"), nullable=False, default="", comment="数据源编码")
    job_kind = Column(
        String(32, collation="utf8_general_ci"),
        nullable=False,
        default="",
        comment="任务类别：databases/tables/columns/query/batch_export/engine_probe",
    )
    agent_code = Column(
        String(64, collation="utf8_general_ci"), nullable=False, default="", comment="实际执行的客户端节点编码"
    )
    sql_text = Column(Text, nullable=False, comment="SQL 全文（仅 execute_query 类别，其余为空）")
    status = Column(
        String(16, collation="utf8_general_ci"),
        nullable=False,
        default="RUNNING",
        comment="状态：RUNNING/DONE/FAILED",
    )
    attempt = Column(Integer, nullable=False, default=1, comment="实际尝试的节点次数（转派+1）")
    elapsed_ms = Column(BigInteger, nullable=False, default=0, comment="总耗时（毫秒，含派发等待）")
    error_text = Column(String(1000, collation="utf8_general_ci"), nullable=False, default="", comment="失败原因")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")


class UnidataDatasource(Base):
    """数据查询数据源配置（可视化配置页维护，替代 sys_config 的 unidata.query.sources JSON）。

    source_type 区分两类数据源：
    - unidata：Unidata OpenAPI HTTP 网关（baseUrl + workbenchCode + 统一凭证绑定，无密码）
    - mysql / doris / oceanbase / oracle：DBAPI 直连（host/port/dbName/username/密码密文）
    密码只存密文（password_cipher，ApiKeyUtil 加密），任何对外响应都不回传。
    DO 属性名刻意与列名解耦（code/name 等短名），保持与网关链路既有字段命名一致。
    """

    __tablename__ = "unidata_datasource"

    # 字符集跟随库默认（显式 collation 会导致 sqlite 单测建表报 no such collation）

    datasource_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="数据源主键")
    code = Column(
        "source_code",
        String(32),
        nullable=False,
        unique=True,
        comment="数据源编码（唯一，查询链路引用）",
    )
    name = Column("source_name", String(64), nullable=False, comment="数据源显示名称")
    source_type = Column(
        String(16),
        nullable=False,
        default="mysql",
        comment="类型：unidata/mysql/oracle/oceanbase/doris",
    )
    # ---- unidata 网关类型字段（其余类型为空串）----
    base_url = Column(String(256), nullable=False, default="", comment="Unidata 网关地址")
    workbench_code = Column(String(64), nullable=False, default="", comment="工作台编码")
    credential_binding_id = Column(String(32), nullable=False, default="", comment="统一凭证绑定 ID")
    default_engine = Column(
        String(16),
        nullable=False,
        default="",
        comment="默认引擎（kyuubi/starrocks，仅 unidata）",
    )
    use_agent_proxy = Column(
        String(1),
        nullable=False,
        default="0",
        comment="是否走执行节点代理：1 为经在线 client_new 代执行网关请求（网关家族类型有效）",
    )
    ai_query_enabled = Column(
        String(1),
        nullable=False,
        default="0",
        comment="是否可用于AI分析查询：1 为开放给工单AI诊断 MCP query_datastore 工具（只读查询，权限独立于页面查询）",
    )
    # ---- DB 直连类型字段（unidata 类型为空/None）----
    host = Column(String(128), nullable=False, default="", comment="数据库主机")
    port = Column(Integer, nullable=True, comment="数据库端口")
    db_name = Column(
        String(128),
        nullable=False,
        default="",
        comment="默认库（MySQL 系）/服务名（Oracle）",
    )
    username = Column(String(64), nullable=False, default="", comment="数据库用户名")
    password_cipher = Column(
        String(1024),
        nullable=False,
        default="",
        comment="密码密文（ApiKeyUtil 加密，不回传）",
    )
    connect_params_json = Column(
        "connect_params",
        Text,
        nullable=False,
        default="{}",
        comment="扩展连接参数 JSON（charset/showSystemDatabases 等）",
    )
    # ---- 通用字段 ----
    enabled = Column(String(1), nullable=False, default="1", comment="是否启用：1 启用 / 0 停用")
    remark = Column(String(500), nullable=False, default="", comment="备注")
    create_by = Column(String(64), nullable=False, default="", comment="创建人账号")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    del_flag = Column(String(1), nullable=False, default="0", comment="删除标志")
