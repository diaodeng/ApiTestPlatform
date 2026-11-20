from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query
from module_hrm.entity.vo.common_vo import QueryModel


class TicketLogPullBaseModel(BaseModel):
    """
    工单日志拉取通用模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)


class TicketLogPullStorageFtpConfigModel(TicketLogPullBaseModel):
    """
    日志拉取 FTP 存储配置模型。
    """

    host: str | None = Field(default=None, description="FTP主机地址")
    port: int = Field(default=21, description="FTP端口")
    username: str | None = Field(default=None, description="FTP用户名")
    password: str | None = Field(default=None, description="FTP密码")
    base_dir: str | None = Field(default=None, description="FTP保存目录")
    passive: bool = Field(default=True, description="是否启用被动模式")
    timeout_sec: int = Field(default=15, description="FTP连接超时时间，单位秒")
    encoding: str = Field(default="utf-8", description="FTP编码")


class TicketLogPullStorageConfigModel(TicketLogPullBaseModel):
    """
    工单日志拉取存储与轮询配置模型。
    """

    mode: str = Field(default="local", description="默认存储模式，支持 local/ftp")
    local_directory: str | None = Field(default=None, description="本地保存目录")
    ftp: TicketLogPullStorageFtpConfigModel = Field(
        default_factory=TicketLogPullStorageFtpConfigModel, description="FTP配置"
    )
    effective_local_directory: str | None = Field(default=None, description="生效的本地保存目录")
    max_workers: int = Field(default=2, description="日志拉取线程池最大并发数，范围1-20")
    poll_interval_sec: int = Field(default=20, description="轮询外部接口间隔秒数")
    poll_timeout_sec: int = Field(default=1800, description="日志拉取轮询超时时间，单位秒")
    download_timeout_sec: int = Field(default=300, description="压缩包下载超时时间，单位秒")
    max_content_chars: int = Field(default=500000, description="压缩入库允许的最大文本字符数，超出则失败")
    max_extract_seconds: int = Field(default=300, description="日志查看准备阶段最大解压秒数")
    max_extract_file_count: int = Field(default=2000, description="日志查看准备阶段最大解压文件数")
    max_extract_total_bytes: int = Field(default=2147483648, description="日志查看准备阶段最大解压总字节数")
    max_search_seconds: int = Field(default=30, description="日志关键字搜索最大执行秒数")
    max_search_file_count: int = Field(default=1000, description="日志关键字搜索最大扫描文件数")
    max_python_search_bytes: int = Field(default=268435456, description="Python降级搜索最大扫描字节数")
    max_concurrent_searches: int = Field(default=2, description="日志搜索最大并发数，范围1-8")
    max_search_line_bytes: int = Field(default=524288, description="日志搜索单行最大输出字节数，范围1KB-4MB")
    post_download_extract_enabled: bool = Field(default=False, description="日志下载完成后是否自动解压到查看目录")
    post_download_version_extract_enabled: bool = Field(
        default=False, description="日志下载完成并自动解压后是否从日志文件提取版本号"
    )
    post_download_index_enabled: bool = Field(default=False, description="日志下载完成并自动解压后是否生成日志行索引")
    version_extract_patterns: list[str] | None = Field(
        default=None,
        description="日志版本提取正则列表，空值或全部非法时回退内置默认正则；每个正则的第一个分组作为版本号",
    )


class TicketLogPullPostProcessConfigModel(TicketLogPullBaseModel):
    """
    工单日志拉取下载完成后处理配置模型。
    """

    post_download_extract_enabled: bool = Field(default=False, description="日志下载完成后是否自动解压到查看目录")
    post_download_version_extract_enabled: bool = Field(
        default=False, description="日志下载完成并自动解压后是否从日志文件提取版本号"
    )
    post_download_index_enabled: bool = Field(default=False, description="日志下载完成并自动解压后是否生成日志行索引")
    version_extract_patterns: list[str] | None = Field(
        default=None,
        description="日志版本提取正则列表，空值或全部非法时回退内置默认正则；每个正则的第一个分组作为版本号",
    )


class TicketLogPullEnvItemModel(TicketLogPullBaseModel):
    """单个子环境的外部接口配置，包含接口地址、凭证绑定和商家过滤范围。"""

    label: str = Field(default="", description="子环境展示名称")
    insert_url: str = ""
    page_url: str = ""
    credential_binding_id: str = ""
    origin: str = ""
    vendor_filter: list[str] = Field(
        default_factory=list,
        description="该子环境覆盖的商家 venderNo 列表，['*'] 表示全部商家",
    )


class TicketLogPullEnvGroupModel(TicketLogPullBaseModel):
    """环境分组配置，包含多个子环境及默认子环境标识。"""

    label: str = Field(default="", description="环境分组展示名称，如 生产环境、UAT环境")
    items: dict[str, TicketLogPullEnvItemModel] = Field(
        default_factory=dict,
        description="子环境映射，key 为子环境标识",
    )
    default_item: str | None = Field(default=None, description="商家未匹配到任何子环境时的兜底子环境 key，为空则报错")


class TicketLogPullExternalConfigModel(TicketLogPullBaseModel):
    """日志拉取多环境外部接口配置（兼容旧多环境格式）。"""

    environments: dict[str, TicketLogPullExternalEnvironmentConfigModel] = Field(
        default_factory=dict,
        description="旧格式多环境配置，向后兼容",
    )
    groups: dict[str, TicketLogPullEnvGroupModel] = Field(
        default_factory=dict,
        description="新格式环境分组配置",
    )


class TicketLogPullExternalEnvironmentConfigModel(TicketLogPullBaseModel):
    """单个日志拉取外部环境配置（旧格式），认证信息只允许通过凭证绑定提供。"""

    insert_url: str = ""
    page_url: str = ""
    credential_binding_id: str = ""
    origin: str = ""
    vendors: list[dict[str, Any]] = Field(default_factory=list)


class TicketLogPullEnvResolveResultModel(TicketLogPullBaseModel):
    """根据环境分组和商家编号解析出的子环境匹配结果。"""

    group_key: str = Field(description="环境分组 key")
    group_label: str = Field(default="", description="环境分组展示名称")
    item_key: str = Field(description="匹配到的子环境 key")
    item_label: str = Field(default="", description="子环境展示名称")
    credential_binding_id: str = Field(default="", description="子环境关联的凭证绑定ID")


class TicketLogPullEnvironmentItemOptionModel(TicketLogPullBaseModel):
    """环境子环境选项，用于前端展示“分组 / 子环境”中文名。"""

    key: str = Field(description="子环境 key")
    label: str = Field(description="子环境展示名称")


class TicketLogPullEnvironmentOptionModel(TicketLogPullBaseModel):
    """环境分组选项，用于前端下拉框展示。"""

    key: str = Field(description="环境分组 key")
    label: str = Field(description="环境分组展示名称")
    items: list[TicketLogPullEnvironmentItemOptionModel] = Field(
        default_factory=list,
        description="该分组下的子环境选项，供前端把记录里的“分组:子环境”还原成中文名",
    )


class TicketLogPullStoreOptionModel(TicketLogPullBaseModel):
    """
    日志拉取门店选项模型。
    """

    store_id: str = Field(description="门店org_no，作为日志拉取实际提交值")
    store_code: str | None = Field(default=None, description="门店编码，通常与org_no一致")
    sap_org_no: str | None = Field(default=None, description="SAP机构编号")
    store_name: str = Field(description="门店名称")


class TicketLogPullVendorOptionModel(TicketLogPullBaseModel):
    """
    日志拉取商家参数配置选项模型。
    """

    vender_no: str = Field(description="商户编号，也是门店配置关联键")
    vendor_name: str = Field(description="商家名称")


class TicketLogPullParameterExampleModel(TicketLogPullBaseModel):
    """
    日志拉取 modifyTime/path 参数示例选项。
    """

    name: str = Field(default="", description="示例名称")
    value: str = Field(default="", description="示例值")


class TicketLogPullVendorStoreOptionsModel(TicketLogPullBaseModel):
    """
    日志拉取商家与指定商家门店选项模型。
    """

    environments: list[TicketLogPullEnvironmentOptionModel] = Field(
        default_factory=list,
        description="可用环境分组列表",
    )

    vendors: list[TicketLogPullVendorOptionModel] = Field(default_factory=list, description="商家列表")

    stores: list[TicketLogPullStoreOptionModel] = Field(default_factory=list, description="指定商家下的门店列表")

    parameter_examples: list[TicketLogPullParameterExampleModel] = Field(
        default_factory=list,
        description="modifyTime/path 参数示例列表",
    )


class TicketLogPullStoreConfigBaseModel(TicketLogPullBaseModel):
    """
    工单日志拉取门店配置基础模型。
    """

    id: int | None = None
    environment: str = Field(default="", description="环境分组key，来自日志拉取外部接口配置的分组")
    group_no: str = Field(default="", description="集团编号")
    vender_no: str = Field(default="", description="商户编号")
    region_no: str = Field(default="", description="区域编号")
    org_no: str | None = Field(default=None, description="机构编号")
    org_name: str | None = Field(default=None, description="机构名称")
    sap_org_no: str | None = Field(default=None, description="SAP机构编号")
    platform_no: str = Field(default="", description="会员渠道编号")
    parent_org_no: str | None = Field(default=None, description="上级机构编号")
    perm_node_id: int = Field(default=0, description="权限树节点ID")
    org_type: int = Field(default=1, description="机构类型：1-大区 2-业态 3-区本 4-门店")
    company_no: str = Field(default="", description="所属公司代码")
    city_no: str = Field(default="", description="城市编号")
    biz_type_no: str = Field(default="1", description="业态编号")
    status: int = Field(default=1, description="状态：0-未开 1-启用 2-关闭")
    created: datetime | None = Field(default=None, description="创建时间")
    modifid: datetime | None = Field(default=None, description="修改时间")
    open_date: date | None = Field(default=None, description="开业日期")
    language_desc: str | None = Field(default="zh_HK", description="默认语言")


@as_query
class TicketLogPullStoreConfigQueryModel(QueryModel):
    """
    工单日志拉取门店配置查询模型。
    """

    environment: str | None = Field(default=None, description="环境分组key，精确匹配")
    group_no: str | None = Field(default=None, description="集团编号")
    vender_no: str | None = Field(default=None, description="商户编号")
    org_no: str | None = Field(default=None, description="机构编号")
    sap_org_no: str | None = Field(default=None, description="SAP机构编号")
    keyword: str | None = Field(default=None, description="机构名称或编号关键字")


class TicketLogPullStoreConfigModel(TicketLogPullStoreConfigBaseModel):
    """
    工单日志拉取门店配置返回模型。
    """

    pass


class TicketLogPullStoreImportModel(TicketLogPullBaseModel):
    """
    工单日志拉取门店配置导入模型。
    """

    import_mode: str = Field(default="incremental", description="导入方式：incremental 增量，overwrite 覆盖")


class TicketLogPullProjectVendorMapBaseModel(TicketLogPullBaseModel):
    """
    工单日志拉取项目商家映射基础模型。
    """

    id: int | None = None
    project_id: int = Field(default=0, description="项目ID")
    project_name: str = Field(default="", description="项目名称")
    vender_no: str = Field(default="", description="商户编号")
    created: datetime | None = Field(default=None, description="创建时间")
    modifid: datetime | None = Field(default=None, description="修改时间")


@as_query
class TicketLogPullProjectVendorMapQueryModel(QueryModel):
    """
    工单日志拉取项目商家映射查询模型。
    """

    project_id: int | None = Field(default=None, description="项目ID")
    keyword: str | None = Field(default=None, description="项目名称或商户编号关键字")


class TicketLogPullProjectVendorMapModel(TicketLogPullProjectVendorMapBaseModel):
    """
    工单日志拉取项目商家映射返回模型。
    """

    pass


class TicketLogPullProjectVendorMapUpsertModel(TicketLogPullProjectVendorMapBaseModel):
    """
    工单日志拉取项目商家映射保存模型。
    """

    project_id: int = Field(description="项目ID")
    vender_no: str = Field(description="商户编号")


class TicketAutoAiAnalysisConditionModel(TicketLogPullBaseModel):
    """
    自动 AI 分析前置条件配置模型。
    """

    analysis_mode: Literal["always", "not_successful"] = Field(
        default="always", description="历史分析条件：always 每次允许，not_successful 仅无成功记录时允许"
    )
    status_filter_enabled: bool = Field(default=False, description="是否启用工单内部状态过滤")
    status_codes: list[str] = Field(default_factory=list, description="允许自动分析的工单内部状态编码")

    @model_validator(mode="after")
    def normalize_condition(self):
        """归一化自动分析条件，避免配置快照中出现空状态或重复状态。"""
        self.analysis_mode = self.analysis_mode if self.analysis_mode in {"always", "not_successful"} else "always"
        self.status_filter_enabled = bool(self.status_filter_enabled)
        normalized_codes: list[str] = []
        for item in self.status_codes or []:
            code = str(item or "").strip()
            if code and code not in normalized_codes:
                normalized_codes.append(code)
        self.status_codes = normalized_codes
        return self


class TicketLogPullCreateModel(TicketLogPullBaseModel):
    """
    提交工单日志拉取申请模型。
    """

    ticket_id: int | None = Field(default=None, description="关联工单ID，可为空表示独立管理记录")
    environment: str | None = Field(default=None, description="日志拉取环境标识，对应外部配置中的环境key")
    vendor_id: int = Field(description="外部接口 venderId")
    store_id: str = Field(description="外部接口 storeId，实际使用门店org_no")
    pos_no: int = Field(description="外部接口 posNo")
    command_data_type: int = Field(default=1, description="数据类型：1日志，2DB")
    modify_time: date | str | None = Field(default=None, description="命令内容里的修改日期")
    path: str | None = Field(default=None, description="命令内容里的指定路径")
    file_max_size: int = Field(default=500, description="单文件最大大小")
    zip_max_size: int = Field(default=500, description="压缩包最大大小")
    log_begin_time: datetime | str | None = Field(default=None, description="日志筛选开始时间")
    log_end_time: datetime | str | None = Field(default=None, description="日志筛选结束时间")
    log_point_time: datetime | str | None = Field(default=None, description="日志时间点，用于按时间点生成前后范围")
    range_before_minutes: int | None = Field(default=None, description="时间点前回溯分钟数")
    range_after_minutes: int | None = Field(default=None, description="时间点后延伸分钟数")
    storage_mode: str | None = Field(default=None, description="本次任务使用的存储模式，支持 local/ftp")
    auto_ai_enabled: bool = Field(default=False, description="日志拉取成功后是否自动发起AI分析")
    ai_mcp_enabled: bool = Field(
        default=False,
        description="自动AI分析是否启用MCP自助取证；仅 autoAiEnabled=true 时生效，随自动化快照透传到AI分析任务",
    )
    ai_agent_code: str | None = Field(default=None, description="自动AI分析使用的Agent编码")
    ai_provider_code: str | None = Field(default=None, description="自动AI分析使用的Provider编码")
    auto_ai_analysis_condition: TicketAutoAiAnalysisConditionModel = Field(
        default_factory=TicketAutoAiAnalysisConditionModel, description="自动AI分析条件快照"
    )
    automation_snapshot: dict[str, Any] | None = Field(default=None, description="内部自动化快照，仅供系统内部联动使用")
    notify_config: dict[str, Any] | None = Field(default=None, description="日志拉取后的通知配置")

    @model_validator(mode="before")
    @classmethod
    def normalize_optional_ticket_id(cls, data):
        """
        兼容前端将关联工单ID传为空字符串的情况。
        :param data: 原始请求数据
        :return: 归一化后的请求数据
        """
        if not isinstance(data, dict):
            return data

        normalized = dict(data)
        ticket_id = normalized.get("ticketId")
        if ticket_id in ("", None):
            normalized["ticketId"] = None
        return normalized

    @model_validator(mode="after")
    def validate_command_content(self):
        """
        校验命令内容与日志时间范围。
        :return: 当前模型
        """
        if not self.modify_time and not str(self.path or "").strip():
            raise ValueError("modifyTime 和 path 至少需要填写一个")
        fields_set = getattr(self, "model_fields_set", set()) or set()
        has_direct_range = any(field in fields_set for field in ("log_begin_time", "log_end_time"))
        has_point_range = any(
            field in fields_set
            for field in ("log_point_time", "range_before_minutes", "range_after_minutes")
        )
        if has_direct_range and has_point_range:
            raise ValueError("日志时间范围请二选一：开始/结束时间 或 时间点前后范围")
        if has_direct_range:
            if not self.log_begin_time or not self.log_end_time:
                raise ValueError("开始时间和结束时间需要同时填写")
        elif has_point_range:
            if not self.log_point_time:
                raise ValueError("时间点前后范围模式下时间点必填")
            before_minutes = int(self.range_before_minutes or 0)
            after_minutes = int(self.range_after_minutes or 0)
            if before_minutes < 0 or after_minutes < 0:
                raise ValueError("时间点前后范围不能为负数")
            if self.range_before_minutes is None and self.range_after_minutes is None:
                raise ValueError("请选择时间点前后时长范围")
            if before_minutes == 0 and after_minutes == 0:
                raise ValueError("时间点前后时长至少需要填写一侧大于 0")
        self.auto_ai_enabled = bool(self.auto_ai_enabled)
        self.ai_agent_code = str(self.ai_agent_code or "").strip() or None
        self.ai_provider_code = str(self.ai_provider_code or "").strip() or None
        if not isinstance(self.automation_snapshot, dict):
            self.automation_snapshot = None
        else:
            self.automation_snapshot = dict(self.automation_snapshot)
        if self.auto_ai_enabled and not (self.ai_provider_code or self.ai_agent_code):
            raise ValueError("日志拉取后自动AI分析时必须选择Provider或Agent")
        if self.auto_ai_enabled and not self.ticket_id:
            raise ValueError("未关联工单时不能启用自动AI分析")
        self.store_id = str(self.store_id or "").strip()
        if not self.store_id:
            raise ValueError("storeId 不能为空")
        return self


@as_query
class TicketLogPullQueryModel(QueryModel):
    """
    工单日志拉取记录查询模型。
    """

    ticket_id: int | None = Field(default=None, description="关联工单ID")
    ticket_no: str | None = Field(default=None, description="工单编号")
    keyword: str | None = Field(default=None, description="关键字")
    status: str | None = Field(default=None, description="内部处理状态")
    environment: str | None = Field(default=None, description="环境标识筛选")
    vendor_id: int | None = Field(default=None, description="商家vendorId")
    store_id: str | None = Field(default=None, description="门店org_no")
    pos_no: int | None = Field(default=None, description="POS编号")
    modify_time: date | str | None = Field(default=None, description="页面配置的拉取日期")


class TicketLogPullContentModel(TicketLogPullBaseModel):
    """
    工单日志拉取内容响应模型。
    """

    record_id: int = Field(description="日志拉取记录ID")
    view_begin_time: datetime | None = Field(default=None, description="本次查看的开始时间")
    view_end_time: datetime | None = Field(default=None, description="本次查看的结束时间")
    view_source: str | None = Field(default=None, description="本次查看来源，stored/realtime/fallback")
    content_summary: str | None = Field(default=None, description="日志内容摘要")
    text: str = Field(default="", description="解压后的日志文本")
    content_char_count: int = Field(default=0, description="文本字符数")
    content_truncated: bool = Field(default=False, description="内容是否被截断")
    matched_entry_count: int = Field(default=0, description="命中的日志条目数")
    archive_entry_count: int = Field(default=0, description="压缩包文件数")
    storage_path: str | None = Field(default=None, description="归档文件地址")
    command_result_url: str | None = Field(default=None, description="外部原始压缩包地址")


@as_query
class TicketLogPullContentQueryModel(TicketLogPullBaseModel):
    """
    工单日志拉取内容查看参数模型。
    """

    view_mode: str = Field(default="stored", description="查看模式：stored入库内容，archive原始文档")
    log_begin_time: datetime | str | None = Field(default=None, description="查看日志开始时间")
    log_end_time: datetime | str | None = Field(default=None, description="查看日志结束时间")
    log_point_time: datetime | str | None = Field(default=None, description="查看日志时间点")
    range_before_minutes: int | None = Field(default=None, description="时间点前回溯分钟数")
    range_after_minutes: int | None = Field(default=None, description="时间点后延伸分钟数")

    @model_validator(mode="after")
    def validate_view_range(self):
        """
        校验查看时的日志范围参数。
        :return: 当前模型
        """
        self.view_mode = str(self.view_mode or "stored").strip().lower()
        if self.view_mode not in {"stored", "archive"}:
            raise ValueError("查看模式仅支持 stored 或 archive")

        has_any_value = any(
            value not in (None, "")
            for value in (
                self.log_begin_time,
                self.log_end_time,
                self.log_point_time,
                self.range_before_minutes,
                self.range_after_minutes,
            )
        )
        if not has_any_value:
            return self
        has_direct_range = bool(self.log_begin_time or self.log_end_time)
        has_point_range = bool(
            self.log_point_time
            or self.range_before_minutes is not None
            or self.range_after_minutes is not None
        )
        if has_direct_range and has_point_range:
            raise ValueError("查看日志时间范围请二选一：开始/结束时间 或 时间点前后范围")
        if has_direct_range:
            if not self.log_begin_time or not self.log_end_time:
                raise ValueError("查看日志时开始时间和结束时间需要同时填写")
            return self
        if not self.log_point_time:
            raise ValueError("查看日志时间范围必填，请填写开始/结束时间或时间点前后范围")

        before_minutes = int(self.range_before_minutes or 0)
        after_minutes = int(self.range_after_minutes or 0)
        if before_minutes < 0 or after_minutes < 0:
            raise ValueError("查看日志时间点前后范围不能为负数")
        if self.range_before_minutes is None and self.range_after_minutes is None:
            raise ValueError("请选择查看日志时间点前后时长范围")
        if before_minutes == 0 and after_minutes == 0:
            raise ValueError("查看日志时间点前后时长至少需要填写一侧大于 0")
        return self


class TicketLogPrepareRequestModel(TicketLogPullBaseModel):
    """
    工单日志查看准备请求模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")


class TicketLogPrepareModel(TicketLogPullBaseModel):
    """
    工单日志查看准备结果模型。
    """

    ticket_id: int = Field(description="工单ID")
    record_id: int | None = Field(default=None, description="本次准备使用的日志拉取记录ID")
    prepared: bool = Field(default=False, description="是否已准备完成")
    source_path: str | None = Field(default=None, description="本地缓存的原始压缩包路径")
    extract_path: str | None = Field(default=None, description="日志解压目录")
    file_count: int = Field(default=0, description="识别到的日志文本文件数")
    message: str | None = Field(default=None, description="准备结果说明")


class TicketLogFileModel(TicketLogPullBaseModel):
    """
    工单日志文件列表项模型。
    """

    file: str = Field(description="相对日志文件路径")
    size: int = Field(default=0, description="文件大小")
    modified_at: datetime | None = Field(default=None, description="文件修改时间")


class TicketLogContextLineModel(TicketLogPullBaseModel):
    """
    日志上下文单行模型。
    """

    file: str | None = Field(default=None, description="相对日志文件路径，跨文件上下文时用于标识来源")
    line: int = Field(description="行号")
    content: str = Field(default="", description="行内容")
    content_length: int = Field(default=0, description="原始行内容的字符数，未截断时为 0")
    content_truncated: bool = Field(default=False, description="行内容是否因超长被截断")


class TicketLogContextModel(TicketLogPullBaseModel):
    """
    日志上下文响应模型。
    """

    ticket_id: int = Field(description="工单ID")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    file: str = Field(description="相对日志文件路径")
    line: int = Field(description="命中行号")
    start: int = Field(description="上下文开始行")
    end: int = Field(description="上下文结束行")
    has_prev: bool = Field(default=False, description="是否还有上一段")
    has_next: bool = Field(default=False, description="是否还有下一段")
    prev_file: str | None = Field(default=None, description="上一段建议读取文件")
    prev_line: int | None = Field(default=None, description="上一段建议中心行")
    next_file: str | None = Field(default=None, description="下一段建议读取文件")
    next_line: int | None = Field(default=None, description="下一段建议中心行")
    total_lines: int = Field(default=0, description="文件总行数")
    lines: list[TicketLogContextLineModel] = Field(default_factory=list, description="上下文行")


class TicketLogSearchHitModel(TicketLogPullBaseModel):
    """
    日志搜索命中项模型。
    """

    file: str = Field(description="相对日志文件路径")
    line: int = Field(description="命中行号")
    content: str = Field(default="", description="命中行内容，按日志搜索单行字节上限返回")
    content_length: int = Field(default=0, description="命中行返回内容的字符数")
    content_truncated: bool = Field(default=False, description="命中行内容是否达到单行字节上限")
    matched_keywords: list[str] = Field(default_factory=list, description="当前命中行匹配到的关键字")
    context: TicketLogContextModel | None = Field(default=None, description="命中上下文")


class TicketLogSearchRequestModel(TicketLogPullBaseModel):
    """
    日志关键字搜索请求模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    keyword: str | None = Field(default=None, description="搜索关键字，兼容旧单关键字入参")
    keywords: list[str] = Field(default_factory=list, description="搜索关键字列表，支持多个固定字符串")
    search_mode: str = Field(default="any", description="多关键字匹配模式：any 任一命中，all 同行全部命中")
    file: str | None = Field(default=None, description="指定相对日志文件路径，空值表示全局搜索")
    files: list[str] = Field(default_factory=list, description="指定多个相对日志文件路径，按传入顺序搜索")
    ignore_case: bool = Field(default=False, description="是否忽略关键字大小写")
    word_regexp: bool = Field(default=False, description="是否仅匹配完整单词")
    context_before: int = Field(default=20, ge=0, le=500, description="命中行前置上下文行数")
    context_after: int = Field(default=20, ge=0, le=500, description="命中行后置上下文行数")
    limit: int = Field(default=500, ge=1, le=5000, description="最大返回命中数量")
    with_context: bool = Field(default=True, description="是否直接返回上下文")

    @model_validator(mode="after")
    def normalize_search_keywords(self):
        """
        归一化日志搜索关键字，兼容旧 keyword 字段并限制无效输入。
        :return: 当前模型
        """
        raw_keywords: list[str] = []
        raw_keywords.extend(self.keywords or [])
        if self.keyword:
            raw_keywords.append(self.keyword)
        normalized_keywords: list[str] = []
        for item in raw_keywords:
            keyword = str(item or "").strip()
            if keyword and keyword not in normalized_keywords:
                normalized_keywords.append(keyword[:200])
        self.keywords = normalized_keywords[:20]
        self.keyword = self.keywords[0] if self.keywords else None
        raw_files: list[str] = []
        if self.file:
            raw_files.append(self.file)
        raw_files.extend(self.files or [])
        normalized_files: list[str] = []
        for item in raw_files:
            file_path = str(item or "").strip()
            if file_path and file_path not in normalized_files:
                normalized_files.append(file_path)
        self.files = normalized_files[:1000]
        self.file = self.files[0] if len(self.files) == 1 else None
        self.search_mode = str(self.search_mode or "any").strip().lower()
        if self.search_mode not in {"any", "all"}:
            self.search_mode = "any"
        if not self.keywords:
            raise ValueError("搜索关键字不能为空")
        return self


class TicketLogSearchTimeRequestModel(TicketLogPullBaseModel):
    """
    日志时间点搜索请求模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    time: str = Field(description="时间关键字，例如 14:32")
    context_before: int = Field(default=20, ge=0, le=500, description="命中行前置上下文行数")
    context_after: int = Field(default=20, ge=0, le=500, description="命中行后置上下文行数")
    limit: int = Field(default=500, ge=1, le=5000, description="最大返回命中数量")
    with_context: bool = Field(default=True, description="是否直接返回上下文")


class TicketLogErrorsRequestModel(TicketLogPullBaseModel):
    """
    日志异常摘要请求模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    limit: int = Field(default=500, ge=1, le=5000, description="最大扫描命中数量")


class TicketLogErrorSummaryModel(TicketLogPullBaseModel):
    """
    日志异常摘要响应模型。
    """

    ticket_id: int = Field(description="工单ID")
    total: int = Field(default=0, description="异常命中总数")
    items: dict[str, int] = Field(default_factory=dict, description="异常内容计数")
    samples: list[TicketLogSearchHitModel] = Field(default_factory=list, description="异常样例")


class TicketLogPullSummaryModel(TicketLogPullBaseModel):
    """
    工单最新日志拉取摘要模型。
    """

    id: int | None = None
    environment: str | None = Field(default=None, description="拉取时使用的环境标识")
    status: str | None = Field(default=None, description="内部处理状态")
    status_desc: str | None = Field(default=None, description="内部处理状态描述")
    is_error: bool = Field(default=False, description="是否异常")
    error_message: str | None = Field(default=None, description="异常信息")
    vendor_id: int | None = Field(default=None, description="商家ID")
    store_id: str | None = Field(default=None, description="门店ID")
    pos_no: int | None = Field(default=None, description="POS编号")
    modify_time: date | str | None = Field(default=None, description="日志拉取日期")
    path: str | None = Field(default=None, description="日志拉取路径")
    pull_method: str | None = Field(default=None, description="拉取方式 time/path")
    create_time: datetime | None = None


class TicketLogPullListItemModel(TicketLogPullSummaryModel):
    """
    工单日志拉取列表项模型。
    """

    ticket_id: int | None = None
    ticket_no: str | None = Field(default=None, description="工单编号")
    ticket_title: str | None = Field(default=None, description="工单标题")
    project_name: str | None = Field(default=None, description="项目名称")
    module_name: str | None = Field(default=None, description="模块名称")
    vendor_id: int | None = None
    store_id: str | None = None
    pos_no: int | None = None
    command_data_type: int | None = None
    command_content: dict[str, Any] | None = None
    log_begin_time: datetime | None = None
    log_end_time: datetime | None = None
    storage_mode: str | None = None
    storage_path: str | None = None
    download_file_name: str | None = None
    download_file_size: int | None = None
    external_command_id: int | None = None
    external_serial_number: str | None = None
    external_command_status: int | None = None
    external_command_status_desc: str | None = None
    command_result_url: str | None = None
    archive_entry_count: int = 0
    matched_entry_count: int = 0
    content_char_count: int = 0
    content_truncated: bool = False
    content_summary: str | None = None
    has_content: bool = Field(default=False, description="是否有可展示的日志内容")
    pull_source: str | None = Field(default=None, description="拉取来源：manual人工，automation自动化")
    pull_source_scene: str | None = Field(default=None, description="自动拉取触发场景")
    diagnosis_task_id: str | None = Field(default=None, description="发起本次拉取的AI分析任务ID（ai_self_service场景）")
    create_by: str | None = Field(default=None, description="创建人（人工拉取时即拉取人）")
    puller: str | None = Field(default=None, description="拉取人展示值：自动拉取 或 创建人姓名")
    finished_at: datetime | None = None
    update_time: datetime | None = None


class TicketLogMemoryMetricsRequestModel(TicketLogPullBaseModel):
    """
    工单日志内存分析请求模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    max_points: int = Field(default=2000, ge=100, le=20000, description="返回数据点上限，超过后自动等距降采样")
    files: list[str] = Field(default_factory=list, description="指定参与分析的相对日志文件路径，空表示全部日志文件")


class TicketLogMemoryMetricPointModel(TicketLogPullBaseModel):
    """
    工单日志资源监控数据点模型。
    """

    time: datetime = Field(description="日志时间戳")
    cpu_percent: float = Field(description="进程CPU占用百分比")
    mem_percent: float = Field(description="进程内存占用百分比")
    mem_mb: float = Field(description="进程内存占用量（Mb）")
    threads_active: int = Field(description="当前活跃线程数")
    threads_max: int = Field(description="线程数上限")
    source_file: str | None = Field(default=None, description="数据来源的相对日志文件路径")
    line: int = Field(default=0, description="命中行号（1 开始），用于前端点击曲线点跳转日志上下文")
    epoch: float = Field(default=0.0, description="日志时间的 epoch 秒（naive 本地时间，随服务器时区）")


class TicketLogMemoryMetricsModel(TicketLogPullBaseModel):
    """
    工单日志内存分析结果模型。
    """

    ticket_id: int = Field(description="工单ID")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    total: int = Field(default=0, description="返回的数据点数量")
    scan_file_count: int = Field(default=0, description="本次扫描的日志文件数量")
    skipped_file_count: int = Field(default=0, description="读取失败被跳过的文件数量")
    truncated: bool = Field(default=False, description="数据点是否因超过上限被降采样")
    total_hits: int = Field(default=0, description="搜索管道命中的监控行总数")
    parsed_count: int = Field(default=0, description="解析成功的数据点总数（降采样前）")
    skipped_line_count: int = Field(default=0, description="命中但解析失败被跳过的行数")
    message: str | None = Field(default=None, description="无数据或异常情况下的提示信息")
    elapsed_ms: int | None = Field(default=None, description="本次分析耗时（毫秒）")
    start_time: datetime | None = Field(default=None, description="数据起始时间")
    end_time: datetime | None = Field(default=None, description="数据结束时间")
    mem_mb_min: float | None = Field(default=None, description="内存占用量最小值（Mb）")
    mem_mb_max: float | None = Field(default=None, description="内存占用量最大值（Mb）")
    mem_percent_min: float | None = Field(default=None, description="内存占用百分比最小值")
    mem_percent_max: float | None = Field(default=None, description="内存占用百分比最大值")
    cpu_percent_min: float | None = Field(default=None, description="CPU占用百分比最小值")
    cpu_percent_max: float | None = Field(default=None, description="CPU占用百分比最大值")
    threads_active_min: int | None = Field(default=None, description="活跃线程数最小值")
    threads_active_max: int | None = Field(default=None, description="活跃线程数最大值")
    threads_max_max: int | None = Field(default=None, description="线程数上限最大值")
    points: list[TicketLogMemoryMetricPointModel] = Field(default_factory=list, description="资源监控数据点列表")


@as_query
class TicketLogMemoryMetricsQueryModel(TicketLogPullBaseModel):
    """
    工单日志内存分析流式接口查询参数模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示无关联工单仅凭记录ID定位")
    record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    max_points: int = Field(default=2000, ge=100, le=20000, description="返回数据点上限，超过后自动等距降采样")
    files: str = Field(default="", description="参与分析的相对日志文件路径，多个用英文逗号分隔，空表示全部日志文件")


class TicketLogPullStoreSyncTargetModel(TicketLogPullBaseModel):
    """
    门店大数据同步链路配置模型（可视化配置页提交）。
    """

    name: str = Field(min_length=1, max_length=64, description="链路名称，唯一")
    source_code: str = Field(min_length=1, max_length=32, description="数据源编码（引用 unidata.query.sources）")
    environment: str = Field(min_length=1, max_length=50, description="同步结果归属的环境分组 key（如 PROD/UAT）")
    sql: str = Field(min_length=1, max_length=20000, description="只读 SELECT 查询语句，不含分页")
    column_mapping: dict[str, str] = Field(default_factory=dict, description="SQL列名 -> 门店字段名映射")
    max_rows: int = Field(default=10000, ge=1, le=10000, description="每批行数（自动分页的批大小）")
    timeout_seconds: int = Field(default=300, ge=1, le=600, description="单批查询超时秒数")
    engine: str = Field(default="kyuubi", max_length=20, description="查询引擎 kyuubi/starrocks，空用数据源默认")
    remove_missing: bool = Field(default=False, description="大数据已消失的门店是否物理删除")
    enabled: bool = Field(default=True, description="是否启用该链路")
    remark: str = Field(default="", max_length=256, description="备注")


class TicketLogPullStoreSyncConfigSaveModel(TicketLogPullBaseModel):
    """
    门店大数据同步配置保存请求（覆盖式保存全部链路）。
    """

    targets: list[TicketLogPullStoreSyncTargetModel] = Field(default_factory=list, description="同步链路集合")


class TicketLogPullStoreSyncPreviewModel(TicketLogPullBaseModel):
    """
    门店大数据同步配置"测试查询"请求。
    """

    source_code: str = Field(min_length=1, max_length=32, description="数据源编码")
    sql: str = Field(min_length=1, max_length=20000, description="只读 SELECT 查询语句")
    engine: str = Field(default="kyuubi", max_length=20, description="查询引擎，空用数据源默认")


class TicketLogPullVendorConfigItemModel(TicketLogPullBaseModel):
    """
    日志拉取商家清单条目（sys_config 键 ticket.logPull.vendors 的行结构）。
    """

    vender_no: str = Field(default="", description="商户编号，也是门店配置关联键")
    vendor_name: str = Field(default="", description="商家名称")


class TicketLogPullParamExampleItemModel(TicketLogPullBaseModel):
    """
    日志拉取参数示例条目（sys_config 键 ticket.logPull.parameterExamples 的行结构）。
    """

    name: str = Field(default="", description="示例名称")
    value: str = Field(default="", description="示例值（选中后填入 path/modifyTime）")


class TicketLogPullVendorConfigSaveModel(TicketLogPullBaseModel):
    """
    日志拉取商家清单与参数示例配置（「拉取配置」弹窗的读取响应与保存请求共用结构）。
    """

    vendors: list[TicketLogPullVendorConfigItemModel] = Field(default_factory=list, description="商家清单")
    parameter_examples: list[TicketLogPullParamExampleItemModel] = Field(
        default_factory=list, description="参数示例列表"
    )
