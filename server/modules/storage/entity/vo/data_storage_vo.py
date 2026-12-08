"""数据存储配置接口契约模型。

对外契约全部使用 Pydantic 模型；config_id 为 BIGINT 主键，按平台规范序列化为字符串；
密码只允许作为请求入参，任何响应模型不包含密码明文（仅 has_password 标记）。
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class DataStorageBaseModel(BaseModel):
    """数据存储接口模型基础类，统一 camelCase 对外暴露。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StorageSftpFieldModel(DataStorageBaseModel):
    """SFTP 类型字段（storage_type=sftp 时必填）：地址、账号、密码与基础目录。"""

    host: str = Field(default="", max_length=128, description="SFTP 主机地址")
    port: int = Field(default=22, ge=1, le=65535, description="SFTP 端口，默认 22")
    username: str = Field(default="", max_length=64, description="登录账号")
    password: str = Field(default="", max_length=256, description="登录密码明文（仅入参；编辑留空表示沿用旧密码）")
    base_dir: str = Field(default="", max_length=256, description="基础目录（业务上传路径都相对该目录）")


class DataStorageSaveModel(DataStorageBaseModel):
    """存储配置新增/编辑请求体。"""

    storage_name: str = Field(min_length=1, max_length=64, description="配置名称")
    storage_type: Literal["sftp"] = Field(default="sftp", description="存储类型（当前仅 sftp）")
    sftp: StorageSftpFieldModel = Field(default_factory=StorageSftpFieldModel, description="SFTP 类型字段")
    enabled: bool = Field(default=True, description="是否启用")
    remark: str = Field(default="", max_length=256, description="备注")

    @model_validator(mode="after")
    def validate_type_fields(self):
        """按类型联动校验必填字段：sftp 必须有 host 与 username。"""
        if self.storage_type == "sftp":
            if not self.sftp.host.strip():
                raise ValueError("SFTP 存储必须填写主机地址")
            if not self.sftp.username.strip():
                raise ValueError("SFTP 存储必须填写登录账号")
        return self


@as_query
class DataStorageQueryModel(DataStorageBaseModel):
    """存储配置分页列表查询参数。"""

    keyword: str = Field(default="", max_length=64, description="名称/主机模糊关键字")
    storage_type: str = Field(default="", max_length=16, description="按存储类型过滤（空为全部）")
    page_no: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class DataStorageModel(DataStorageBaseModel):
    """存储配置响应条目（不含密码，仅 has_password 标记）。"""

    config_id: str = Field(description="主键（字符串化 BIGINT）")
    storage_name: str
    storage_type: str
    host: str = ""
    port: int = 22
    username: str = ""
    base_dir: str = ""
    has_password: bool = False
    enabled: bool = True
    remark: str = ""
    create_by: str = ""
    create_time: str = ""
    update_time: str = ""


class DataStorageOptionModel(DataStorageBaseModel):
    """业务侧（导数页等）下拉项。"""

    config_id: str
    storage_name: str
    storage_type: str
    host: str = ""


class DataStorageTestModel(DataStorageSaveModel):
    """测试连接请求体。

    在保存模型基础上支持 config_id：已保存配置可直接测库存信息（密码留空沿用密文），
    未保存的表单值用填写的明文测试。
    """

    config_id: str = Field(default="", max_length=32, description="已保存配置主键；为空表示测试当前表单值")
