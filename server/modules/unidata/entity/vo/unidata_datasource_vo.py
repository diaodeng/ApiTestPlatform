"""数据查询数据源配置接口契约模型。

对外接口的路径、查询、请求和响应契约全部使用 Pydantic 模型定义和校验。
密码只允许作为请求入参（明文），任何响应模型都不包含密码字段；
datasource_id 为 BIGINT 主键，按平台规范序列化为字符串。
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class UnidataDatasourceBaseModel(BaseModel):
    """数据源接口模型基础类，统一 camelCase 对外暴露。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class UnidataDatasourceSaveModel(UnidataDatasourceBaseModel):
    """数据源新增/编辑请求体。

    password 为明文入参：新增必填（直连类型），编辑时留空表示沿用旧密码；
    连接信息按 source_type 在服务层联动校验（unidata 校验网关字段，直连校验 host/port/账号）。
    """

    source_code: str = Field(min_length=1, max_length=32, description="数据源编码，唯一，查询链路引用")
    source_name: str = Field(min_length=1, max_length=64, description="数据源显示名称")
    source_type: Literal["unidata", "unidata_grid", "mysql", "oracle", "oceanbase", "doris"] = Field(
        description="数据源类型（unidata_grid=执行节点代执行网关请求）"
    )
    # ---- unidata 网关字段 ----
    base_url: str = Field(default="", max_length=256, description="Unidata 网关地址（unidata 类型必填）")
    workbench_code: str = Field(default="", max_length=64, description="工作台编码（unidata 类型必填）")
    credential_binding_id: str = Field(default="", max_length=32, description="统一凭证绑定 ID（unidata 类型必填）")
    default_engine: Literal["kyuubi", "starrocks"] | None = Field(default=None, description="默认引擎（仅 unidata）")
    use_agent_proxy: bool = Field(
        default=False,
        description="是否走执行节点代理：开启后网关请求由在线 client_new 客户端代执行（网关家族类型有效）",
    )
    ai_query_enabled: bool = Field(
        default=False,
        description="是否可用于AI分析查询：开启后工单AI诊断 Worker 可经 MCP query_datastore 对该数据源只读查询",
    )
    # ---- DB 直连字段 ----
    host: str = Field(default="", max_length=128, description="数据库主机（直连类型必填）")
    port: int | None = Field(default=None, ge=1, le=65535, description="数据库端口（直连类型必填）")
    db_name: str = Field(default="", max_length=128, description="默认库（MySQL 系）/服务名（Oracle，必填）")
    username: str = Field(default="", max_length=64, description="数据库用户名（直连类型必填）")
    password: str = Field(default="", max_length=128, description="数据库密码明文（仅入参；编辑留空表示沿用旧密码）")
    connect_params: dict[str, Any] = Field(
        default_factory=dict, description="扩展连接参数（charset/showSystemDatabases 等）"
    )
    # ---- 通用 ----
    enabled: bool = Field(default=True, description="是否启用")
    remark: str = Field(default="", max_length=256, description="备注")


@as_query
class UnidataDatasourceQueryModel(UnidataDatasourceBaseModel):
    """数据源分页列表查询参数。"""

    keyword: str = Field(default="", max_length=64, description="编码/名称/主机模糊关键字")
    page_no: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class UnidataDatasourceModel(UnidataDatasourceBaseModel):
    """数据源响应条目（不含密码，仅 has_password 标记是否已配置）。"""

    datasource_id: str = Field(description="数据源主键（字符串化的 BIGINT）")
    source_code: str
    source_name: str
    source_type: str
    base_url: str = ""
    workbench_code: str = ""
    credential_binding_id: str = ""
    default_engine: str = ""
    use_agent_proxy: bool = False
    ai_query_enabled: bool = False
    host: str = ""
    port: int | None = None
    db_name: str = ""
    username: str = ""
    has_password: bool = False
    connect_params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    remark: str = ""
    create_by: str = ""
    create_time: str = ""
    update_time: str = ""


class UnidataDatasourceOptionModel(UnidataDatasourceBaseModel):
    """查询页数据源下拉项（含类型与代理开关，前端据此收敛 Unidata 专属 UI 与执行节点选择器）。"""

    code: str
    name: str
    source_type: str
    default_engine: str = ""
    use_agent_proxy: bool = False
    # AI 查询授权标注（下拉项带出，供 AI 诊断配置页展示"该库可被 AI 查询"）
    ai_query_enabled: bool = False


class UnidataDatasourcePageModel(UnidataDatasourceBaseModel):
    """数据源分页响应。"""

    total: int = 0
    rows: list[UnidataDatasourceModel] = Field(default_factory=list)


class UnidataDatasourceTestModel(UnidataDatasourceSaveModel):
    """测试连接请求体。

    在保存模型基础上支持 datasource_id：表单已保存的数据源可直接用库存配置测试
    （密码留空时沿用库存密文），未保存的表单值则直接用填写的明文测试。
    """

    datasource_id: str = Field(default="", max_length=32, description="已保存数据源主键；为空表示测试当前表单值")


class UnidataStatsCommandConfigModel(BaseModel):
    """飞书统计指令配置读写体（sys_config 键 unidata.statsCommand）。

    作用域口径（2026-12-04 用户拍板）：只控制会话消息执行链路（飞书统计指令
    数据源解析第③级兜底），不扩大到 AI 分析等其他链路。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    default_source: str = Field(default="", max_length=64, description="默认数据源编码；空串=不启用兜底")
