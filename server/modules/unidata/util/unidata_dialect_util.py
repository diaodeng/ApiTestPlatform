"""数据查询数据源类型归一纯工具：类型集合、sqlglot 方言映射、方言校验画像。

无数据库与外部网络副作用，仅做类型层面的归一与映射。
"""
# 数据源类型全集（与 VO 的 Literal 保持一致，VO 面向接口契约，此处面向业务归一）
DATASOURCE_TYPE_VALUES = ("unidata", "mysql", "oracle", "oceanbase", "doris")

# 数据源类型常量：unidata 走 HTTP 网关，其余走 DBAPI 直连
DATASOURCE_TYPE_UNIDATA = "unidata"
DATASOURCE_TYPE_MYSQL = "mysql"
DATASOURCE_TYPE_ORACLE = "oracle"
DATASOURCE_TYPE_OCEANBASE = "oceanbase"
DATASOURCE_TYPE_DORIS = "doris"

# 直连类型全集（DBAPI 适配器覆盖的类型）
DB_DATASOURCE_TYPES = (DATASOURCE_TYPE_MYSQL, DATASOURCE_TYPE_ORACLE, DATASOURCE_TYPE_OCEANBASE, DATASOURCE_TYPE_DORIS)

# MySQL 协议兼容类型（共用 pymysql 驱动与 information_schema 元数据）
MYSQL_PROTOCOL_TYPES = (DATASOURCE_TYPE_MYSQL, DATASOURCE_TYPE_OCEANBASE, DATASOURCE_TYPE_DORIS)

# source_type -> sqlglot 方言：网关执行引擎是 Spark SQL；Doris/OB 兼容 MySQL 方言
SQLGLOT_DIALECT_BY_TYPE = {
    DATASOURCE_TYPE_UNIDATA: "spark",
    DATASOURCE_TYPE_MYSQL: "mysql",
    DATASOURCE_TYPE_OCEANBASE: "mysql",
    DATASOURCE_TYPE_DORIS: "mysql",
    DATASOURCE_TYPE_ORACLE: "oracle",
}


def is_valid_datasource_type(source_type: str) -> bool:
    """判断类型是否在支持全集内。"""
    return source_type in DATASOURCE_TYPE_VALUES


def is_db_source_type(source_type: str) -> bool:
    """判断是否为 DBAPI 直连类型（非 unidata 网关）。"""
    return source_type in DB_DATASOURCE_TYPES


def is_mysql_protocol_type(source_type: str) -> bool:
    """判断是否为 MySQL 协议兼容类型（共用 pymysql 驱动与 information_schema 元数据）。"""
    return source_type in MYSQL_PROTOCOL_TYPES


def sqlglot_dialect_of(source_type: str) -> str:
    """返回类型对应的 sqlglot 方言标识；未知类型回退 ANSI（parse 会尽量宽松但仍在白名单内）。"""
    return SQLGLOT_DIALECT_BY_TYPE.get(source_type, "ansi")


def allow_show_create_of(source_type: str) -> bool:
    """返回类型是否允许 SHOW CREATE TABLE：Oracle 无 SHOW 语句，直接不允许。"""
    return source_type != DATASOURCE_TYPE_ORACLE
