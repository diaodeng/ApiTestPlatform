"""Unidata 大数据查询接口契约模型。

对外接口的路径、查询、请求和响应契约全部使用 Pydantic 模型定义和校验。
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class UnidataBaseModel(BaseModel):
    """Unidata 接口模型基础类，统一 camelCase 对外暴露。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UnidataSourceModel(UnidataBaseModel):
    """大数据查询数据源（不含任何密钥，密钥在统一凭证中）。"""

    code: str = Field(min_length=1, max_length=32, description="数据源编码，如 uat")
    name: str = Field(min_length=1, max_length=64, description="数据源显示名称")
    base_url: str = Field(min_length=1, max_length=256, description="Unidata 网关地址")
    workbench_code: str = Field(min_length=1, max_length=64, description="工作台编码")
    credential_binding_id: str = Field(default="", max_length=32, description="统一凭证绑定 ID（Authorization 头来源）")
    default_engine: Literal["kyuubi", "starrocks"] = "kyuubi"
    enabled: bool = True
    remark: str = Field(default="", max_length=256)


class UnidataSourceOptionModel(UnidataBaseModel):
    """前端数据源切换下拉项。"""

    code: str
    name: str
    default_engine: Literal["kyuubi", "starrocks"] = "kyuubi"


class UnidataEngineStatusModel(UnidataBaseModel):
    """单个查询引擎的可用性探测结果。"""

    engine: str = Field(description="引擎标识：kyuubi / starrocks")
    available: bool = Field(description="探测是否可用")
    message: str = Field(default="", max_length=500, description="不可用时的原因（来自 Unidata 报错）")


class UnidataGridNodeModel(UnidataBaseModel):
    """可派发的执行节点条目（查询页手动选择执行节点用）。"""

    agent_code: str = Field(description="节点编码（客户端连接标识）")
    hostname: str = Field(default="", description="节点主机名（客户端注册时上报）")
    label: str = Field(default="", description="展示文案：主机名（编码）")


class UnidataDatabaseModel(UnidataBaseModel):
    """权限驱动的数据库条目。"""

    name: str = Field(description="库名（已剥离高亮）")
    layer: str = Field(description="所属分层：stable / gray06 / gray08 等")
    auth_types: list[str] = Field(default_factory=list, description="授权类型集合：R/RW/C")
    wildcard: bool = Field(default=False, description="是否存在整库通配授权")


@as_query
class UnidataTableQueryModel(UnidataBaseModel):
    """表列表查询参数。"""

    db_name: str = Field(min_length=1, max_length=128, description="精确库名")
    keyword: str = Field(default="", max_length=128, description="表名/中文名过滤关键字（可选）")
    page_no: int = Field(default=1, ge=1)
    # 注意：此分页是对网关内存收集结果的本地分页（网关内部固定按 100/页调用 Unidata 并最多收集
    # 1000 行），并非把 pageSize 透传给 Unidata，因此上限对齐网关收集上限 1000，
    # 以支持前端一次加载 200 条的分块展示；收紧到 100 会导致前端展开库节点时校验 500。
    page_size: int = Field(default=20, ge=1, le=1000)


class UnidataTableModel(UnidataBaseModel):
    """库下的表条目。"""

    name: str = Field(description="表全名 db.table（已剥离高亮）")
    table_name: str = Field(default="", description="短表名")
    chinese_name: str = Field(default="", description="中文名")
    comment: str = Field(default="", description="表描述")
    owner: str = Field(default="", description="负责人")


class UnidataTablePageModel(UnidataBaseModel):
    """表列表分页响应。"""

    total: int = 0
    rows: list[UnidataTableModel] = Field(default_factory=list)


@as_query
class UnidataColumnQueryModel(UnidataBaseModel):
    """表字段清单查询参数。"""

    table_full_name: str = Field(min_length=1, max_length=256, description="表全名，db.table 格式")


class UnidataColumnModel(UnidataBaseModel):
    """表字段元数据。"""

    name: str = Field(description="字段名")
    type: str = Field(default="", description="字段类型")
    comment: str = Field(default="", description="字段备注")


class UnidataQueryRequestModel(UnidataBaseModel):
    """只读 SQL 查询请求。

    SQL 语句由 Unidata 服务端强校验（仅允许单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE），
    平台只透传并限制行数与超时上限，不做 SQL 方言解析。
    """

    sql: str = Field(min_length=1, max_length=20000, description="只读 SQL，仅支持单条查询语句")
    max_rows: int = Field(default=200, ge=1, le=10000, description="最大返回行数")
    timeout_seconds: int = Field(default=180, ge=1, le=600, description="查询超时秒数")
    engine: Literal["kyuubi", "starrocks"] | None = Field(default=None, description="查询引擎，缺省用数据源默认引擎")
    agent_code: str = Field(
        default="",
        max_length=64,
        description="手动指定的执行节点编码（仅开启代理的数据源有效；留空表示自动随机选择）",
    )

    @model_validator(mode="after")
    def validate_sql_not_blank(self):
        """拒绝纯空白的 SQL，避免无意义请求打到 Unidata。"""
        if not self.sql.strip():
            raise ValueError("SQL 不能为空白")
        return self


class UnidataQueryColumnModel(UnidataBaseModel):
    """查询结果列。"""

    name: str
    type: str = ""


class UnidataQueryResultModel(UnidataBaseModel):
    """只读 SQL 查询结果。"""

    sql_type: str = ""
    columns: list[UnidataQueryColumnModel] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    elapsed_ms: int = 0
    # 执行节点描述（如「主机名（编码）」）：仅 unidata_grid 类型返回，其余类型为空串
    executor_agent: str = ""


class UnidataExportRequestModel(UnidataBaseModel):
    """查询结果导出请求：直接携带页面当前已加载的列与行，导出不重复执行 SQL。

    rows 与查询 maxRows 上限（10000）一致；format 在服务层显式校验而不是用
    Pydantic Literal——查询参数模型校验失败会以未处理 500 暴露，用户可切换的
    枚举选项应返回业务提示。
    """

    format: str = Field(min_length=1, max_length=8, description="导出格式：xlsx / csv")
    columns: list[UnidataQueryColumnModel] = Field(default_factory=list, description="结果列（字段名/类型）")
    rows: list[dict[str, Any]] = Field(default_factory=list, max_length=10000, description="结果数据行")


class UnidataBatchExportCreateModel(UnidataBaseModel):
    """大批量导出任务创建请求。

    target_rows 上限由 sys_config 键 unidata.batchExport.maxTargetRows 配置控制
    （默认 1000 万，服务层校验并返回业务提示，不在此处硬编码 le 上限）；format 在
    服务层显式校验（当前仅 csv），避免 Literal 校验失败以未处理 500 暴露。
    """

    task_name: str = Field(
        default="", max_length=64, description="自定义导出任务名称（用于任务列表和 ZIP 文件名）"
    )
    sql: str = Field(min_length=1, max_length=20000, description="导出 SQL（单条只读）")
    source_code: str = Field(min_length=1, max_length=32, description="数据源编码")
    engine: Literal["kyuubi", "starrocks"] | None = Field(default=None, description="执行引擎，缺省用数据源默认引擎")
    agent_code: str = Field(default="", max_length=64, description="指定执行节点编码（空则每批自动随机选择）")
    format: str = Field(default="csv", max_length=8, description="导出格式：csv")
    target_rows: int = Field(ge=10000, description="目标行数上限（上限值走 unidata.batchExport 配置，服务层校验）")
    truncate_when_over: bool = Field(default=False, description="总行数超上限时是否只导出前 target_rows 行")


class UnidataExportTaskModel(UnidataBaseModel):
    """批量导出任务条目（我的任务列表/进度轮询）。"""

    task_id: str = Field(description="任务主键（字符串化的 BIGINT）")
    status: str = Field(description="PENDING/COUNTING/RUNNING/COMPLETED/FAILED/CANCELED")
    task_name: str = Field(default="", description="导出任务名称")
    source_code: str = ""
    sql: str = ""
    target_rows: int = 0
    total_rows: int | None = None
    exported_rows: int = 0
    batch_no: int = 0
    total_batches: int = 0
    file_rows: int = 0
    error_message: str = ""
    create_time: str = ""
    finish_time: str = ""
    download_available: bool = False
    download_filename: str = Field(default="", description="下载产物 ZIP 文件名")
    agent_persist: dict[str, Any] | None = Field(
        default=None,
        description="执行节点留档状态（仅执行节点代理类型）：status=DONE/SKIPPED/FAILED、agentCode、resourceId 等",
    )
    # 任务来源（2026-12-04 任务可见性扩展）：web=页面发起 / feishu=飞书统计指令链路
    origin: str = Field(default="web", description="任务来源：web/feishu（feishu 任务只读可查，不能取消/下载）")
    owner: str = Field(default="", description="任务创建人（user_name 或 feishu:{open_id}）")


class UnidataSqlSnippetSaveModel(UnidataBaseModel):
    """常用 SQL 新增/编辑请求体。"""

    snippet_name: str = Field(min_length=1, max_length=64, description="片段名称")
    sql: str = Field(min_length=1, max_length=20000, description="SQL 内容")
    remark: str = Field(default="", max_length=256, description="备注")


@as_query
class UnidataSqlSnippetQueryModel(UnidataBaseModel):
    """常用 SQL 列表查询参数。

    scope 在服务层归一（mine / all 之外的值按 mine 处理），不用 Literal——
    查询参数模型校验失败会以未处理 500 暴露，非法枚举应回退默认值。
    """

    scope: str = Field(default="mine", max_length=8, description="可见范围：mine（默认，仅自己）/ all（全部用户）")


class UnidataSqlSnippetModel(UnidataBaseModel):
    """常用 SQL 列表条目。

    snippet_id 是 BIGINT 自增主键，按规范序列化为字符串，前端不做 Number() 转换。
    """

    snippet_id: str = Field(description="片段主键（字符串化的 BIGINT）")
    snippet_name: str = Field(description="片段名称")
    sql: str = Field(description="SQL 内容")
    remark: str = Field(default="", description="备注")
    creator: str = Field(default="", description="创建人账号")
    create_time: str = Field(default="", description="创建时间 YYYY-MM-DD HH:MM:SS")
    owner: bool = Field(default=False, description="是否当前用户创建（决定能否编辑/删除）")
