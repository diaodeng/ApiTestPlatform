"""数据存储配置 ORM 实体。

通用「数据存放渠道」配置：业务侧（大数据导数等）按 config_id 引用，
存储类型当前支持 sftp，后续可扩展（ftp/oss 等）而无需改表结构：
- config_json 保存类型相关的非敏感配置（sftp: host/port/username/baseDir）；
- secret_cipher 保存类型相关的敏感配置密文（sftp: password），
  使用统一凭证同款 ApiKeyUtil 加密，任何响应不回传明文。
表由启动时 Base.metadata.create_all 自动创建。
"""
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键；with_variant 仅在 sqlite 方言降级为 INTEGER 使自增生效
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class DataStorageConfig(Base):
    """数据存储配置（存放渠道）：类型 + 连接信息 + 密文凭证。"""

    __tablename__ = "data_storage_config"

    config_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="存储配置主键")
    storage_name = Column(String(64), nullable=False, comment="存储配置名称（业务侧下拉展示）")
    storage_type = Column(String(16), nullable=False, default="sftp", comment="存储类型：当前 sftp，可扩展")
    config_json = Column(
        Text, nullable=False, default="{}", comment="类型非敏感配置 JSON（sftp: host/port/username/baseDir）"
    )
    secret_cipher = Column(Text, nullable=False, default="", comment="敏感配置密文 JSON（sftp: password）")
    enabled = Column(String(1), nullable=False, default="1", comment="是否启用：1 启用 / 0 停用")
    remark = Column(String(256), nullable=False, default="", comment="备注")
    create_by = Column(String(64), nullable=False, default="", comment="创建人账号")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
    del_flag = Column(String(1), nullable=False, default="0", comment="删除标志")
