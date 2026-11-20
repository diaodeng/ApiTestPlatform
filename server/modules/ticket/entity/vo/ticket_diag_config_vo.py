from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query
from module_hrm.entity.vo.common_vo import QueryModel

# 作用域取值常量：与 DO 注释、解析合并优先级保持一致
SCOPE_GLOBAL = "global"
SCOPE_MODULE_COMMON = "module_common"
SCOPE_PROJECT = "project"
SCOPE_MODULE_PROJECT = "module_project"
# 作用域优先级：数字越大越具体，覆盖时高层配置生效
SCOPE_PRIORITY: dict[str, int] = {
    SCOPE_GLOBAL: 0,
    SCOPE_PROJECT: 1,
    SCOPE_MODULE_COMMON: 2,
    SCOPE_MODULE_PROJECT: 3,
}
# 条目类型取值
ENTRY_TYPE_RESOURCE = "resource"
ENTRY_TYPE_KNOWLEDGE = "knowledge"
# 资源类型取值：MCP 工具与 prompt 资源清单共用
RESOURCE_TYPE_BACKEND_APP = "backend_app"
RESOURCE_TYPE_POS_LOG_PROFILE = "pos_log_profile"
RESOURCE_TYPE_DATABASE = "database"
RESOURCE_TYPE_SQLITE = "sqlite"
RESOURCE_TYPE_CODE_REPO = "code_repo"
RESOURCE_TYPE_IDENTIFIER = "identifier"
RESOURCE_TYPE_PLAYBOOK = "playbook"
RESOURCE_TYPES: tuple[str, ...] = (
    RESOURCE_TYPE_BACKEND_APP,
    RESOURCE_TYPE_POS_LOG_PROFILE,
    RESOURCE_TYPE_DATABASE,
    RESOURCE_TYPE_SQLITE,
    RESOURCE_TYPE_CODE_REPO,
    RESOURCE_TYPE_IDENTIFIER,
    RESOURCE_TYPE_PLAYBOOK,
)


class TicketDiagResourceContentModel(BaseModel):
    """
    resource 条目 content 的统一校验模型。

    content 是 JSON 文本，反序列化后按 resource_type 分派校验：
    必填字段极少量（app_code/db_key/name 等），其余为可选描述，
    保证人工维护时只需写关键字段，扩展字段自由添加。
    """

    model_config = ConfigDict(extra="allow")

    # backend_app
    app_code: str | None = Field(default=None, description="后端应用编码（探查/拉取用）")
    # code_repo：机器可读的仓库定位事实（repo_url/default_branch）与用途语义（purpose），
    # 供 AI 认知"应用↔仓库↔分支"对应关系；均为可选，不影响已有自由卡写法
    repo_url: str | None = Field(default=None, description="仓库地址（HTTP形式，与本地clone一致）")
    default_branch: str | None = Field(default=None, description="默认分支，如 master；后端仓库分支留空时按此口径")
    purpose: str | None = Field(default=None, description="仓库用途说明，如'POS收银主服务，POS类工单首选'")
    # database
    db_key: str | None = Field(default=None, description="数据库标识，关联字段字典 db_key")
    db_kind: str | None = Field(default=None, description="数据库类型: sqlite_snapshot/readonly_mysql")
    # identifier
    name: str | None = Field(default=None, description="业务标识名，如 tid/order_no")
    # pos_log_profile
    command_data_type: int | None = Field(default=None, description="POS拉取数据类型：1日志/2DB")
    default_window_minutes: int | None = Field(default=None, description="默认时间窗分钟数")
    # playbook
    steps: list[dict[str, Any]] | None = Field(
        default=None,
        description="排查步骤清单（有序）：每步 {title, detail?, toolHints?}，detail=要点，toolHints=取证手段",
    )
    applies_to: str | None = Field(default=None, description="适用场景描述（AI 判断是否采用该 Playbook）")
    # 通用可选描述字段
    description: str | None = Field(default=None, description="资源说明（注入prompt）")
    extract_hints: list[str] | None = Field(default=None, description="提取要点提示")
    default_log_paths: list[str] | None = Field(default=None, description="常见日志路径提示")
    access_desc: str | None = Field(default=None, description="查询入口说明")

    @model_validator(mode="before")
    @classmethod
    def require_type_specific_key(cls, data):
        """
        按 resource_type 校验关键标识字段，防止存入无法定位资源的条目。
        :param data: 原始 content 反序列化结果
        :return: 原始数据
        """
        if isinstance(data, dict):
            resource_type = str(data.get("__resource_type__") or "").strip()
            key_by_type = {
                RESOURCE_TYPE_BACKEND_APP: "app_code",
                RESOURCE_TYPE_DATABASE: "db_key",
                RESOURCE_TYPE_IDENTIFIER: "name",
            }
            required_key = key_by_type.get(resource_type)
            if required_key:
                # 模型开启 populate_by_name，请求允许 camelCase 别名（appCode/dbKey）与蛇形键两种写法，
                # 校验器必须双键兼容读取，否则前端 camelCase content 会被误判为缺少关键标识（422）
                value = data.get(required_key)
                if value is None:
                    value = data.get(to_camel(required_key))
                if not str(value or "").strip():
                    camel_key = to_camel(required_key)
                    raise ValueError(f"资源类型 {resource_type} 必须提供 {required_key}（支持 {camel_key} 写法）")
        return data


class TicketDiagConfigEntryBaseModel(BaseModel):
    """
    诊断配置条目通用模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    scope_type: str = Field(default=SCOPE_GLOBAL, description="作用域: global/module_common/project/module_project")
    project_id: int = Field(default=0, description="项目ID，global/module_common 固定0")
    module_code: str = Field(default="", description="模块编码，global/project 固定空串")
    entry_type: str = Field(description="条目类型: resource/knowledge")
    resource_type: str = Field(default="", description="资源类型，knowledge 为空串")
    resource_key: str = Field(default="", description="资源唯一键")
    title: str = Field(description="标题")
    content: str = Field(description="resource=JSON配置；knowledge=Markdown正文")
    tags: str = Field(default="", description="逗号分隔标签")
    source_url: str = Field(default="", description="原文链接，备查")
    enabled: bool = Field(default=True, description="是否启用")
    sort: int = Field(default=0, description="排序")
    remark: str | None = Field(default=None, description="备注")


class TicketDiagConfigEntryCreateModel(TicketDiagConfigEntryBaseModel):
    """
    新增诊断配置条目模型。
    """

    @staticmethod
    def _get_field(data: dict, snake_key: str):
        """
        兼容读取字段值：模型开启了 populate_by_name，请求体允许蛇形键或 camelCase 别名两种写法，
        校验器归一化时必须两种键名都能取到，否则前端 camelCase 请求会被误判为字段缺失。
        :param data: 原始请求数据
        :param snake_key: 蛇形键名
        :return: 取到的值，两个键名都不存在时返回 None
        """
        value = data.get(snake_key)
        if value is None:
            value = data.get(to_camel(snake_key))
        return value

    @model_validator(mode="before")
    @classmethod
    def normalize_scope_and_validate(cls, data):
        """
        归一化作用域字段并做结构校验：
        1. 修剪空格；
        2. global/project 作用域清空 module_code，module_common 清空 project_id；
        3. resource 条目校验 content JSON 与类型关键标识。
        :param data: 原始请求数据
        :return: 归一化后的数据
        """
        if isinstance(data, dict):
            data["scope_type"] = str(cls._get_field(data, "scope_type") or SCOPE_GLOBAL).strip()
            data["module_code"] = str(cls._get_field(data, "module_code") or "").strip()
            data["resource_type"] = str(cls._get_field(data, "resource_type") or "").strip()
            data["resource_key"] = str(cls._get_field(data, "resource_key") or "").strip()
            scope = data["scope_type"]
            if scope == SCOPE_GLOBAL or scope == SCOPE_PROJECT:
                data["module_code"] = ""
            if scope == SCOPE_GLOBAL or scope == SCOPE_MODULE_COMMON:
                data["project_id"] = 0
            entry_type = str(cls._get_field(data, "entry_type") or "").strip()
            if entry_type == ENTRY_TYPE_RESOURCE:
                resource_type = data["resource_type"]
                if resource_type not in RESOURCE_TYPES:
                    raise ValueError(f"resource 条目必须提供合法 resource_type：{', '.join(RESOURCE_TYPES)}")
                # resource 条目按 resource_key 匹配覆盖，key 为空时回退用标题
                if not data["resource_key"]:
                    data["resource_key"] = str(data.get("title") or "").strip()
                cls._validate_resource_content(data, resource_type)
            elif entry_type == ENTRY_TYPE_KNOWLEDGE:
                data["resource_type"] = ""
                data["resource_key"] = ""
            else:
                raise ValueError("entry_type 必须是 resource 或 knowledge")
        return data

    @classmethod
    def _validate_resource_content(cls, data: dict, resource_type: str):
        """
        校验 resource 条目 content JSON 结构。
        :param data: 归一化后的条目数据
        :param resource_type: 资源类型
        """
        import json

        content = data.get("content")
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
            except ValueError as e:
                raise ValueError(f"resource 条目 content 必须是合法 JSON：{e}") from e
        else:
            parsed = content
        if not isinstance(parsed, dict):
            raise ValueError("resource 条目 content 反序列化后必须是对象")
        # 借统一模型做关键标识校验（extra=allow 允许自由扩展字段）
        TicketDiagResourceContentModel.model_validate({**parsed, "__resource_type__": resource_type})


class TicketDiagConfigEntryEditModel(TicketDiagConfigEntryBaseModel):
    """
    编辑诊断配置条目模型。
    """

    entry_id: int = Field(description="条目ID")


@as_query
class TicketDiagConfigEntryQueryModel(QueryModel):
    """
    诊断配置条目查询模型。
    """

    model_config = QueryModel.model_config | ConfigDict(alias_generator=to_camel, from_attributes=True)

    scope_type: str | None = Field(default=None, description="作用域筛选")
    project_id: int | None = Field(default=None, description="项目ID筛选")
    module_code: str | None = Field(default=None, description="模块编码筛选")
    entry_type: str | None = Field(default=None, description="条目类型筛选")
    resource_type: str | None = Field(default=None, description="资源类型筛选")
    keyword: str | None = Field(default=None, description="标题/标签/内容关键词")


class TicketDiagDbColumnDictBaseModel(BaseModel):
    """
    字段字典通用模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    db_key: str = Field(description="数据库标识")
    table_name: str = Field(description="表名；库级描述固定为 __db__")
    column_name: str = Field(description="字段名；表级描述固定为 __table__")
    column_type: str = Field(default="", description="数据类型")
    column_desc: str = Field(description="字段业务含义")
    enum_values: list[dict[str, Any]] | None = Field(default=None, description='枚举值 [{"value":"4","meaning":"..."}]')
    related_module_codes: str = Field(default="", description="关联模块编码逗号分隔")
    enabled: bool = Field(default=True, description="是否启用")


class TicketDiagDbColumnDictCreateModel(TicketDiagDbColumnDictBaseModel):
    """
    新增字段字典模型。
    """

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data):
        """
        修剪关键标识空格，保证唯一键归一。
        :param data: 原始请求数据
        :return: 归一化后的数据
        """
        if isinstance(data, dict):
            for key in ("db_key", "table_name", "column_name"):
                data[key] = str(data.get(key) or "").strip()
            if not data.get("db_key") or not data.get("table_name") or not data.get("column_name"):
                raise ValueError("db_key/table_name/column_name 均不能为空")
            if not str(data.get("column_desc") or "").strip():
                raise ValueError("column_desc 不能为空")
        return data


class TicketDiagDbColumnDictEditModel(TicketDiagDbColumnDictBaseModel):
    """
    编辑字段字典模型。
    """

    dict_id: int = Field(description="字典ID")


@as_query
class TicketDiagDbColumnDictQueryModel(QueryModel):
    """
    字段字典查询模型。
    """

    db_key: str | None = Field(default=None, description="数据库标识筛选")
    table_name: str | None = Field(default=None, description="表名筛选")
    module_code: str | None = Field(default=None, description="按关联模块编码筛选")
    keyword: str | None = Field(default=None, description="表名/字段名/含义关键词")


class TicketDiagDbDictParseDdlModel(BaseModel):
    """
    DDL 解析请求模型：把粘贴的 CREATE TABLE 解析为字段行候选列表，不落库。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ddl: str = Field(description="粘贴的 MySQL CREATE TABLE 建表语句")


class TicketDiagDbDictParseDdlRowModel(BaseModel):
    """
    DDL 解析结果单行（camelCase 返回给前端确认列表）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    column_name: str = Field(description="字段名")
    column_type: str = Field(default="", description="数据类型")
    column_desc: str = Field(default="", description="字段含义（取列COMMENT，可能为空需补填）")
    enum_values: list[dict[str, Any]] = Field(default_factory=list, description="ENUM/SET 枚举值")


class TicketDiagDbDictBatchImportModel(BaseModel):
    """
    字段字典批量导入模型：DDL 解析确认后一次性落库。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    db_key: str = Field(description="数据库标识（资源映射中数据库资源的 dbKey）")
    table_name: str = Field(description="表名")
    rows: list[TicketDiagDbDictParseDdlRowModel] = Field(description="确认后的字段行列表")
    skip_existing: bool = Field(default=True, description="已存在的同键字段行是否跳过（false 时报错中断）")
    related_module_codes: str = Field(default="", description="关联模块编码逗号分隔，整批共用")
    enabled: bool = Field(default=True, description="是否启用")

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data):
        """
        修剪关键标识空格并校验行数上限。
        :param data: 原始请求数据
        :return: 归一化后的数据
        """
        if isinstance(data, dict):
            # populate_by_name 下请求允许 camelCase 别名（dbKey/tableName/skipExisting），
            # 校验器必须双键兼容读取，否则前端 camelCase 请求被误判为字段缺失（422）
            db_key = str(data.get("db_key") if data.get("db_key") is not None else data.get("dbKey") or "").strip()
            table_name = str(data.get("table_name") if data.get("table_name") is not None else data.get("tableName") or "").strip()
            data["db_key"] = db_key
            data["table_name"] = table_name
            if not db_key or not table_name:
                raise ValueError("dbKey/tableName 均不能为空")
            rows = data.get("rows")
            if not isinstance(rows, list) or not rows:
                raise ValueError("导入字段行不能为空")
            if len(rows) > 200:
                raise ValueError("单次导入字段行数不能超过 200")
        return data


class TicketDiagModuleContextModel(BaseModel):
    """
    解析后的模块诊断上下文（prompt 注入与 MCP 查询共用的出参口径）。

    resolved_entries：按作用域优先级合并后的生效资源条目；
    knowledge_entries：全量合并的排查知识条目；
    db_dict：按模块筛选后的字段字典行。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    project_id: int = Field(default=0, description="解析的项目ID")
    module_code: str = Field(default="", description="解析的模块编码")
    resolved_entries: list[dict[str, Any]] = Field(default_factory=list, description="生效资源条目")
    knowledge_entries: list[dict[str, Any]] = Field(default_factory=list, description="排查知识条目")
    db_dict: list[dict[str, Any]] = Field(default_factory=list, description="字段字典行")
    config_digest: str = Field(default="", description="配置摘要指纹，用于快照记录配置版本")


class TicketDiagPromptInjectionModel(BaseModel):
    """
    prompt 注入三段落文本模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    resource_section: str = Field(default="", description="资源清单段落")
    db_dict_section: str = Field(default="", description="字段字典摘录段落")
    knowledge_section: str = Field(default="", description="排查知识段落")
    config_digest: str = Field(default="", description="配置摘要指纹")


class TicketDiagResolveQueryModel(BaseModel):
    """
    解析预览查询模型（管理页调试用）。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    project_id: int = Field(description="项目ID")
    module_code: str = Field(default="", description="模块编码")


# Literal 取值集合，供 controller 文档与前端下拉复用
ScopeTypeLiteral = Literal["global", "project", "module_common", "module_project"]
EntryTypeLiteral = Literal["resource", "knowledge"]
