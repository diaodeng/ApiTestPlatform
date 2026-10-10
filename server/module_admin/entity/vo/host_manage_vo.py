from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class HostEntryModel(BaseModel):
    """
    sys_host_entry 表对应 Pydantic 模型（对外契约，统一驼峰别名；
    populate_by_name 允许服务内部用 snake 字段名构造）。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    entry_id: Optional[int] = None
    target_type: Optional[str] = None
    agent_code: Optional[str] = ''
    ip: Optional[str] = None
    hostname: Optional[str] = None
    remark: Optional[str] = ''
    enabled: Optional[bool] = True
    create_by: Optional[str] = None
    create_time: Optional[datetime] = None
    update_by: Optional[str] = None
    update_time: Optional[datetime] = None


@as_query
class HostListQueryModel(BaseModel):
    """
    Host 列表查询模型：按目标查询（targetType=server 时忽略 agentCode）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    target_type: str = Field(default='server', description='目标类型（server/agent）')
    agent_code: str = Field(default='', description='Agent编码，targetType=agent 时必填')


class HostEntryAddModel(HostEntryModel):
    """
    新增 Host 条目请求模型。
    """


class HostEntryEditModel(BaseModel):
    """
    编辑 Host 条目请求模型：仅允许改备注与启停状态；改域名/IP 请删除后重新添加，
    避免编辑绕过冲突检测。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    entry_id: int
    remark: Optional[str] = ''
    enabled: Optional[bool] = True


class HostEntryDeleteModel(BaseModel):
    """
    删除 Host 条目请求模型。

    删除语义（经需求确认）：
    - 数据库记录删除；
    - hosts 文件托管区内平台写入的行（精确匹配 ip+hostname）一并移除；
    - 若文件中还存在同名域名的"非平台写入"行（手动内容），confirmManual=False 时
      不动文件并返回 needConfirm 与行明细，前端确认后携带 confirmManual=True
      再次调用，此时这些手动行也一并删除。
    - 二次确认阶段数据库记录已删除，因此必须携带完整目标定位字段兜底。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    entry_id: int
    target_type: str = Field(default='', description='兜底目标类型（二次确认阶段条目已删时使用）')
    agent_code: str = Field(default='', description='兜底Agent编码')
    hostname: str = Field(default='', description='兜底域名')
    confirm_manual: bool = False


class HostApplyModel(BaseModel):
    """
    重新应用（增量恢复）请求模型：把数据库中该目标的启用条目合并到 hosts 文件。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    target_type: str = Field(default='server', description='目标类型（server/agent）')
    agent_code: str = Field(default='', description='Agent编码，targetType=agent 时必填')
    # 冲突条目的人工放行列表：命中列表的 entryId 即使检测到文件同域名异 IP 也照常追加
    force_entry_ids: list[int] = Field(default_factory=list, description='强制写入的条目ID列表')


class HostFileLineDeleteModel(BaseModel):
    """
    直接删除 hosts 文件中某一行（未纳管行/手动行）请求模型。
    前端弹窗确认后调用，按 ip+hostname 精确匹配删除（含停用状态的匹配行）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    target_type: str = Field(default='server', description='目标类型（server/agent）')
    agent_code: str = Field(default='', description='Agent编码，targetType=agent 时必填')
    ip: str
    hostname: str


class HostFileLineModel(BaseModel):
    """
    hosts 文件行（含未纳管行）展示模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ip: str = ''
    hostname: str = ''
    # 行上携带的尾注释
    comment: str = ''
    # 是否生效（False 表示该行以 # 开头被注释）
    enabled: bool = True
    # 来源：managed=平台托管区写入，manual=非托管区内容
    source: str = 'manual'
    # 原始行内容
    raw: str = ''


class HostEntryStatusModel(BaseModel):
    """
    数据库条目与 hosts 文件的一致性状态模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # applied=已生效 pending=待生效（文件缺失）disabled=已按设置停用 conflict=冲突
    status: str = 'pending'
    # 冲突明细：文件中该域名当前生效的、不在设置集合内的 IP 列表
    conflict_file_ips: list[str] = Field(default_factory=list)
    message: str = ''


class HostEntryVoModel(HostEntryModel):
    """
    Host 条目响应模型：数据库字段 + 实时比对文件得出的一致性状态。
    """

    status: Optional[HostEntryStatusModel] = None


class HostFileSnapshotModel(BaseModel):
    """
    hosts 文件快照模型（Agent 上报或本机解析结果）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 文件路径（Agent 上报其本机路径）
    path: str = ''
    # 是否具备写权限（Windows 管理员/root）
    writable: bool = False
    lines: list[HostFileLineModel] = Field(default_factory=list)


class HostListResultModel(BaseModel):
    """
    Host 列表响应模型：数据库条目（含一致性状态）+ 文件未纳管行 + 目标环境信息。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    target_type: str = 'server'
    agent_code: str = ''
    hosts_path: str = ''
    writable: bool = False
    # 目标是否可达（Agent 离线时为 False，条目状态无法实时确认）
    reachable: bool = True
    message: str = ''
    entries: list[HostEntryVoModel] = Field(default_factory=list)
    unmanaged_lines: list[HostFileLineModel] = Field(default_factory=list)


class HostTargetModel(BaseModel):
    """
    Host 管理目标（目标选择器）模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    target_type: str = 'server'
    agent_code: str = ''
    agent_name: str = ''
    online: bool = False
