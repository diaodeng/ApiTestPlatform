"""大数据导数作业接口契约模型。

对外契约全部使用 Pydantic 模型（camelCase 别名）；job_id / item_id /
storage_config_id 为 BIGINT，按平台规范序列化为字符串。
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class UnidataJobBaseModel(BaseModel):
    """导数作业接口模型基础类，统一 camelCase 对外暴露。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class JobTemplateModel(UnidataJobBaseModel):
    """单条 SQL 模板（一类数据一条，模板名称用于文件名与实例分组）。"""

    name: str = Field(min_length=1, max_length=64, description="模板名称（如 销售/售后支付）")
    sql: str = Field(min_length=1, max_length=20000, description="SQL（单条只读，含 ${变量名} 占位）")


class JobVariableModel(UnidataJobBaseModel):
    """单个变量的迭代定义。

    kind=list：values 逐值遍历；kind=number：start~end/step；
    kind=date：start/end（yyyy-MM-dd 或 yyyy-MM）+ step + unit + fmt。
    """

    name: str = Field(min_length=1, max_length=32, description="变量名（${name} 占位引用）")
    kind: Literal["list", "number", "date"] = Field(description="迭代方式：list 按值 / number 数值范围 / date 日期范围")
    values: list[str] = Field(default_factory=list, max_length=200, description="list 型取值列表")
    start: str = Field(default="", max_length=32, description="number/date 起始值")
    end: str = Field(default="", max_length=32, description="number/date 结束值")
    step: int = Field(default=1, ge=1, le=100000, description="步进（number 步长 / date 步进倍数）")
    unit: Literal["day", "week", "month", "year"] = Field(default="month", description="date 型步进单位")
    fmt: str = Field(default="", max_length=32, description="date 型输出格式（yyyy/MM/dd token，空按单位默认）")


class UnidataBatchJobCreateModel(UnidataJobBaseModel):
    """导数作业创建请求：模板 × 变量矩阵在创建时展开为实例。"""

    job_name: str = Field(min_length=1, max_length=64, description="作业名称")
    source_code: str = Field(min_length=1, max_length=32, description="数据源编码")
    engine: Literal["kyuubi", "starrocks"] | None = Field(default=None, description="执行引擎，缺省用数据源默认")
    agent_code: str = Field(default="", max_length=64, description="指定执行节点（仅执行节点代理类型）")
    channel: Literal["local", "sftp"] = Field(default="local", description="产物渠道：local 页面下载 / sftp 上传")
    storage_config_id: str = Field(default="", max_length=32, description="数据存储配置主键（sftp 渠道必填）")
    remote_dir: str = Field(default="", max_length=256, description="SFTP 目标子目录（可含 ${var}；空=配置基础目录根）")
    file_name_tpl: str = Field(default="", max_length=128, description="文件名模板（可含 ${var}，空自动命名）")
    templates: list[JobTemplateModel] = Field(min_length=1, max_length=20, description="SQL 模板列表")
    variables: list[JobVariableModel] = Field(min_length=1, max_length=10, description="迭代变量列表")


class UnidataBatchJobPreviewModel(UnidataJobBaseModel):
    """实例数预览请求（不落库，供表单实时提示「将执行 N 次」）。"""

    template_count: int = Field(ge=1, le=20, description="SQL 模板条数")
    variables: list[JobVariableModel] = Field(min_length=1, max_length=10, description="迭代变量列表")


class UnidataBatchJobModel(UnidataJobBaseModel):
    """作业响应条目（列表/详情共用）。"""

    job_id: str = Field(description="作业主键（字符串化 BIGINT）")
    job_name: str
    status: str
    channel: str
    source_code: str
    total_items: int = 0
    success_items: int = 0
    failed_items: int = 0
    error_message: str = ""
    create_by: str = ""
    create_time: str = ""
    finish_time: str = ""
    # local 渠道产物 ZIP 是否可下载
    zip_available: bool = False
    download_filename: str = ""


class UnidataBatchJobItemModel(UnidataJobBaseModel):
    """作业实例响应条目。"""

    item_id: str
    seq: int
    template_name: str
    variables: dict[str, str] = Field(default_factory=dict)
    file_name: str = ""
    status: str
    exported_rows: int = 0
    remote_path: str = ""
    error_message: str = ""
    finish_time: str = ""
