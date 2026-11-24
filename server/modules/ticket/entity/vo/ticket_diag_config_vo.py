from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query
from module_hrm.entity.vo.common_vo import QueryModel
from modules.ticket.util.ticket_code_repo_identity_util import normalize_git_repo_identity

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


class TicketDiagPlaybookStepModel(BaseModel):
    """排查手册步骤：历史仅有 title 的步骤合法，执行要点与取证手段均可选。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")

    title: str = Field(min_length=1, description="步骤标题")
    detail: str | None = Field(default=None, description="可选执行要点")
    tool_hints: list[str] | None = Field(default=None, description="可选取证手段")

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """拒绝空白标题，保留已有只有标题的步骤。"""
        title = value.strip()
        if not title:
            raise ValueError("排查步骤 title 不能为空")
        return title


class TicketDiagResourceContentModel(BaseModel):
    """资源配置正文模型；已知字段归一为 camelCase，未知扩展原样保留。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")

    app_code: str | None = Field(default=None, description="后端应用编码")
    repo_url: str | None = Field(default=None, description="仓库地址（可选）")
    default_branch: str | None = Field(default=None, description="默认分支（可选）")
    purpose: str | None = Field(default=None, description="仓库用途（可选）")
    db_key: str | None = Field(default=None, description="关联字段字典的库标识")
    db_kind: str | None = Field(default=None, description="数据库类型")
    name: str | None = Field(default=None, description="业务标识名")
    command_data_type: int | None = Field(default=None, description="POS拉取数据类型")
    default_window_minutes: int | None = Field(default=None, description="默认时间窗分钟数")
    steps: list[TicketDiagPlaybookStepModel] | None = Field(default=None, description="可选排查步骤")
    applies_to: str | None = Field(default=None, description="适用场景")
    description: str | None = Field(default=None, description="资源说明")
    extract_hints: list[str] | None = Field(default=None, description="提取要点")
    default_log_paths: list[str] | None = Field(default=None, description="常见日志路径")
    access_desc: str | None = Field(default=None, description="查询入口说明")

    @model_validator(mode="before")
    @classmethod
    def normalize_known_aliases(cls, data: Any) -> Any:
        """双键输入以 camelCase 为准，删除同义 snake_case 防止别名残留成扩展字段。"""
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for field_name in cls.model_fields:
            alias = to_camel(field_name)
            if alias != field_name and alias in normalized and field_name in normalized:
                normalized.pop(field_name)
        return normalized

    @field_validator("repo_url")
    @classmethod
    def validate_repo_url(cls, value: str | None) -> str | None:
        """仅在提供仓库地址时校验安全远端格式；不破坏没有地址的历史自由卡。"""
        if value is None:
            return None
        repo_url = value.strip()
        if not repo_url:
            return ""
        if re.search(r"\s|[\x00-\x1f\x7f]", repo_url):
            raise ValueError("仓库地址不能包含空白或控制字符")
        # 与候选仓库身份归一共用安全边界：允许 HTTP(S)/SSH/Git SCP，
        # 拒绝凭据、查询/片段、无效路径；原始合法地址仍保持原样存储。
        if not normalize_git_repo_identity(repo_url):
            raise ValueError("仓库地址需为不含凭据的 HTTP(S) 或 SSH Git 远端地址")
        return repo_url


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
    content: str | dict[str, Any] = Field(
        description="resource=JSON对象或JSON文本；knowledge=Markdown正文；入库归一为字符串"
    )
    tags: str = Field(default="", description="逗号分隔标签")
    source_url: str = Field(default="", description="原文链接，备查")
    enabled: bool = Field(default=True, description="是否启用")
    sort: int = Field(default=0, description="排序")
    remark: str | None = Field(default=None, description="备注")


    @model_validator(mode="before")
    @classmethod
    def normalize_scope_and_content(cls, data: Any) -> Any:
        """创建与编辑共用归一化：双键输入、作用域规范化与资源正文校验。"""
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for field_name in cls.model_fields:
            alias = to_camel(field_name)
            if alias != field_name and alias in normalized:
                # 别名与字段名并存时以对外 camelCase 为准，避免 Pydantic 读取旧值。
                normalized.pop(field_name, None)
        def get_value(name: str, default: Any = "") -> Any:
            """读取双键兼容字段，不将 0/False 当成缺失值。"""
            return normalized.get(to_camel(name), normalized.get(name, default))

        scope = str(get_value("scope_type", SCOPE_GLOBAL) or SCOPE_GLOBAL).strip()
        if scope not in SCOPE_PRIORITY:
            raise ValueError("scopeType 必须是 global/project/module_common/module_project")
        normalized["scopeType"] = scope
        normalized["moduleCode"] = str(get_value("module_code") or "").strip()
        normalized["resourceType"] = str(get_value("resource_type") or "").strip()
        normalized["resourceKey"] = str(get_value("resource_key") or "").strip()
        normalized["title"] = str(get_value("title") or "").strip()
        if not normalized["title"]:
            raise ValueError("title 不能为空")
        if scope in (SCOPE_GLOBAL, SCOPE_PROJECT):
            normalized["moduleCode"] = ""
        if scope in (SCOPE_GLOBAL, SCOPE_MODULE_COMMON):
            normalized["projectId"] = 0
        entry_type = str(get_value("entry_type") or "").strip()
        normalized["entryType"] = entry_type
        if entry_type == ENTRY_TYPE_RESOURCE:
            resource_type = normalized["resourceType"]
            if resource_type not in RESOURCE_TYPES:
                raise ValueError(f"resource 条目必须提供合法 resourceType：{', '.join(RESOURCE_TYPES)}")
            if not normalized["resourceKey"]:
                normalized["resourceKey"] = normalized["title"]
            content = get_value("content", None)
            if isinstance(content, str):
                try:
                    content = json.loads(content)
                except ValueError as exc:
                    raise ValueError(f"resource 条目 content 必须是合法 JSON：{exc}") from exc
            if not isinstance(content, dict):
                raise ValueError("resource 条目 content 必须是对象")
            required_key = {
                RESOURCE_TYPE_BACKEND_APP: "app_code",
                RESOURCE_TYPE_DATABASE: "db_key",
                RESOURCE_TYPE_SQLITE: "db_key",
                RESOURCE_TYPE_IDENTIFIER: "name",
            }.get(resource_type)
            if required_key:
                value = content.get(to_camel(required_key), content.get(required_key))
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"资源类型 {resource_type} 必须提供 {to_camel(required_key)}")
            parsed = TicketDiagResourceContentModel.model_validate(content)
            if resource_type == RESOURCE_TYPE_PLAYBOOK and parsed.steps is not None:
                if not parsed.steps:
                    raise ValueError("排查手册 steps 不能为空")
            # 只落提交过的字段，保留未知扩展；已知字段（包括步骤）按 camelCase 唯一序列化。
            normalized["content"] = json.dumps(parsed.model_dump(by_alias=True, exclude_unset=True), ensure_ascii=False)
        elif entry_type == ENTRY_TYPE_KNOWLEDGE:
            normalized["resourceType"] = ""
            normalized["resourceKey"] = ""
            if not isinstance(get_value("content", None), str):
                raise ValueError("knowledge 条目 content 必须是 Markdown 字符串")
        else:
            raise ValueError("entryType 必须是 resource 或 knowledge")
        return normalized


class TicketDiagConfigEntryResponseModel(BaseModel):
    """配置条目列表响应：BIGINT 字符串化，resource 正文为对象。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    entry_id: str
    scope_type: str
    project_id: str
    module_code: str
    entry_type: str
    resource_type: str
    resource_key: str
    title: str
    content: dict[str, Any] | str
    tags: str
    source_url: str
    enabled: bool
    sort: int
    remark: str | None = None

    @model_validator(mode="before")
    @classmethod
    def serialize_entry(cls, value: Any) -> Any:
        """只在 HTTP 序列化边界解析资源正文，不改变数据库 JSON 文本存储。"""
        if not isinstance(value, dict):
            return value
        data = dict(value)
        entry_type = data.get("entryType", data.get("entry_type"))
        content = data.get("content")
        if entry_type == ENTRY_TYPE_RESOURCE and isinstance(content, str):
            try:
                parsed = json.loads(content)
            except ValueError:
                parsed = {"_raw": content, "_parseError": True}
            data["content"] = parsed if isinstance(parsed, dict) else {"_raw": content, "_parseError": True}
        for key in ("entryId", "projectId"):
            snake = "entry_id" if key == "entryId" else "project_id"
            if key in data or snake in data:
                data[key] = str(data.get(key, data.get(snake)) or 0)
        return data


class TicketDiagDbColumnDictResponseModel(BaseModel):
    """字段字典列表响应：主键 BIGINT 统一为字符串。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    dict_id: str
    db_key: str
    table_name: str
    column_name: str
    column_type: str
    column_desc: str
    enum_values: list[dict[str, Any]] | None = None
    related_module_codes: str
    enabled: bool

    @model_validator(mode="before")
    @classmethod
    def serialize_id(cls, value: Any) -> Any:
        """对分页转换后的行显式转换 BIGINT，避免 JavaScript 精度丢失。"""
        if isinstance(value, dict):
            data = dict(value)
            data["dictId"] = str(data.get("dictId", data.get("dict_id")) or 0)
            return data
        return value


class TicketDiagConfigEntryCreateModel(TicketDiagConfigEntryBaseModel):
    """新增诊断配置条目模型。"""


class TicketDiagConfigEntryEditModel(TicketDiagConfigEntryBaseModel):
    """编辑诊断配置条目模型：校验与归一化规则同创建。"""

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

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data):
        """新增和编辑共用双键归一，避免 camelCase 请求误报 422。"""
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for field_name in ("db_key", "table_name", "column_name", "column_desc"):
            alias = to_camel(field_name)
            value = normalized.get(alias, normalized.get(field_name))
            normalized.pop(field_name, None)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{alias} 不能为空")
            normalized[alias] = value.strip()
        return normalized


class TicketDiagDbColumnDictCreateModel(TicketDiagDbColumnDictBaseModel):
    """新增字段字典模型。"""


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
    # 允许显式传 null（如前端/外部调用把空枚举序列化为 null），不能只靠 default_factory 兜"字段缺失"
    enum_values: list[dict[str, Any]] | None = Field(default=None, description="ENUM/SET 枚举值")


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
            table_name = str(
                data.get("table_name") if data.get("table_name") is not None else data.get("tableName") or ""
            ).strip()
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


class TicketDiagEntryPageResponseModel(BaseModel):
    """资源与知识列表分页/非分页统一响应契约。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    rows: list[TicketDiagConfigEntryResponseModel]
    total: int | None = None
    page_num: int | None = None
    page_size: int | None = None
    has_next: bool | None = None


class TicketDiagDbDictPageResponseModel(BaseModel):
    """字段字典列表分页/非分页统一响应契约。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    rows: list[TicketDiagDbColumnDictResponseModel]
    total: int | None = None
    page_num: int | None = None
    page_size: int | None = None
    has_next: bool | None = None


class TicketDiagModuleContextModel(BaseModel):
    """
    解析后的模块诊断上下文（prompt 注入与 MCP 查询共用的出参口径）。

    resolved_entries：按作用域优先级合并后的生效资源条目；
    knowledge_entries：全量合并的排查知识条目；
    db_dict：按模块筛选后的字段字典行。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    project_id: str = Field(default="0", description="解析的项目ID，BIGINT 字符串")
    module_code: str = Field(default="", description="解析的模块编码")
    resolved_entries: list[dict[str, Any]] = Field(default_factory=list, description="生效资源条目")
    knowledge_entries: list[dict[str, Any]] = Field(default_factory=list, description="排查知识条目")
    db_dict: list[dict[str, Any]] = Field(default_factory=list, description="字段字典行")
    config_digest: str = Field(default="", description="配置摘要指纹，用于快照记录配置版本")

    @field_validator("project_id", mode="before")
    @classmethod
    def stringify_project_id(cls, value: Any) -> str:
        """解析上下文中的项目主键以字符串向 JavaScript 输出。"""
        return str(value or 0)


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
