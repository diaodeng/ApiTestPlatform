"""数据查询数据源类型归一纯工具：类型集合、sqlglot 方言映射、方言校验画像。

无数据库与外部网络副作用，仅做类型层面的归一与映射。
"""
# 数据源类型全集（与 VO 的 Literal 保持一致，VO 面向接口契约，此处面向业务归一）
DATASOURCE_TYPE_VALUES = ("unidata", "unidata_grid", "mysql", "oracle", "oceanbase", "doris")

# 数据源类型常量：unidata/unidata_grid 走 HTTP 网关（后者经客户端执行节点转发），其余走 DBAPI 直连
DATASOURCE_TYPE_UNIDATA = "unidata"
# 执行节点类型：网关请求经在线 client_new（Agent WebSocket 通道）在用户电脑上代执行，
# 服务端不直连网关（测试服务器到生产网关被网络政策禁止，见 wiki/features/unidata-grid-worker.md）
DATASOURCE_TYPE_UNIDATA_GRID = "unidata_grid"
DATASOURCE_TYPE_MYSQL = "mysql"
DATASOURCE_TYPE_ORACLE = "oracle"
DATASOURCE_TYPE_OCEANBASE = "oceanbase"
DATASOURCE_TYPE_DORIS = "doris"

# 直连类型全集（DBAPI 适配器覆盖的类型）
DB_DATASOURCE_TYPES = (DATASOURCE_TYPE_MYSQL, DATASOURCE_TYPE_ORACLE, DATASOURCE_TYPE_OCEANBASE, DATASOURCE_TYPE_DORIS)

# MySQL 协议兼容类型（共用 pymysql 驱动与 information_schema 元数据）
MYSQL_PROTOCOL_TYPES = (DATASOURCE_TYPE_MYSQL, DATASOURCE_TYPE_OCEANBASE, DATASOURCE_TYPE_DORIS)

# source_type -> sqlglot 方言：网关执行引擎是 Spark SQL（执行节点类型同为网关 Spark SQL）；
# Doris/OB 兼容 MySQL 方言
SQLGLOT_DIALECT_BY_TYPE = {
    DATASOURCE_TYPE_UNIDATA: "spark",
    DATASOURCE_TYPE_UNIDATA_GRID: "spark",
    DATASOURCE_TYPE_MYSQL: "mysql",
    DATASOURCE_TYPE_OCEANBASE: "mysql",
    DATASOURCE_TYPE_DORIS: "mysql",
    DATASOURCE_TYPE_ORACLE: "oracle",
}


def is_valid_datasource_type(source_type: str) -> bool:
    """判断类型是否在支持全集内。"""
    return source_type in DATASOURCE_TYPE_VALUES


def is_db_source_type(source_type: str) -> bool:
    """判断是否为 DBAPI 直连类型（非 unidata 网关/执行节点类型）。"""
    return source_type in DB_DATASOURCE_TYPES


def is_gateway_request_type(source_type: str) -> bool:
    """判断是否为「网关协议」类型：unidata（服务端直连）与 unidata_grid（执行节点代执行）。

    两类数据源的网关请求契约与响应映射完全一致，仅 HTTP 发起方不同；
    引擎探测、权限库表树等 Unidata 专属 UI 对两类同时开放。
    """
    return source_type in (DATASOURCE_TYPE_UNIDATA, DATASOURCE_TYPE_UNIDATA_GRID)


def uses_agent_proxy(datasource) -> bool:
    """判断数据源的网关请求是否经执行节点（在线 client_new）代执行。

    双条件判定：
    - 类型为 unidata_grid（类型本身即代表走代理，兼容历史配置）；
    - 或类型为 unidata 且勾选了「是否走代理」开关（use_agent_proxy='1'）。
    DB 直连类型不支持代理，恒为 False。
    """
    source_type = getattr(datasource, "source_type", "")
    if source_type == DATASOURCE_TYPE_UNIDATA_GRID:
        return True
    if source_type != DATASOURCE_TYPE_UNIDATA:
        return False
    return str(getattr(datasource, "use_agent_proxy", "0") or "0") == "1"


def is_mysql_protocol_type(source_type: str) -> bool:
    """判断是否为 MySQL 协议兼容类型（共用 pymysql 驱动与 information_schema 元数据）。"""
    return source_type in MYSQL_PROTOCOL_TYPES


def sqlglot_dialect_of(source_type: str) -> str:
    """返回类型对应的 sqlglot 方言标识；未知类型回退 ANSI（parse 会尽量宽松但仍在白名单内）。"""
    return SQLGLOT_DIALECT_BY_TYPE.get(source_type, "ansi")


def allow_show_create_of(source_type: str) -> bool:
    """返回类型是否允许 SHOW CREATE TABLE：Oracle 无 SHOW 语句，直接不允许。"""
    return source_type != DATASOURCE_TYPE_ORACLE
