"""内网工具箱 ORM 实体：内网站点与个人书签。

设计说明（详见 wiki/features/intranet-toolbox.md）：
- intranet_site：内网站点配置。认证信息不落本表，binding_id 引用 auth_credential_binding
  （business_type=intranet_site、projection_type=basic_auth），凭证加密/轮换/审计复用统一凭证管理；
- intranet_bookmark：个人书签快捷入口，与站点分离（书签可以指向站点的某个子页面，也可以是任意 URL）。
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Integer, String

from config.database import Base

# sqlite 不支持 BIGINT 自增主键（不会成为 rowid alias）；with_variant 仅在 sqlite 方言
# 降级为 INTEGER 使自增生效，MySQL 下仍是 BIGINT，不影响线上。
BigIntPK = BigInteger().with_variant(Integer, "sqlite")

# 登录适配器类型：auto=自动识别（保存时按站点指纹探测）；pve/dockge/nginxui 为内置 API 适配器，
# generic 为通用 JSON 登录占位，none 纯浏览器打开。入库一律落解析后的具体类型（不存 auto）。
SITE_ADAPTER_AUTO = "auto"
SITE_ADAPTER_PVE = "pve"
SITE_ADAPTER_DOCKGE = "dockge"
SITE_ADAPTER_NGINXUI = "nginxui"
SITE_ADAPTER_GENERIC = "generic"
SITE_ADAPTER_NONE = "none"
SITE_ADAPTERS = (
    SITE_ADAPTER_AUTO,
    SITE_ADAPTER_PVE,
    SITE_ADAPTER_DOCKGE,
    SITE_ADAPTER_NGINXUI,
    SITE_ADAPTER_GENERIC,
    SITE_ADAPTER_NONE,
)


class IntranetSite(Base):
    """内网站点：App 内网工具箱的托管入口（名称、地址、登录适配器、凭证绑定、SSL 策略）。"""

    __tablename__ = "intranet_site"

    site_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="站点主键")
    site_name = Column(String(128, collation="utf8_general_ci"), nullable=False, comment="站点名称")
    site_url = Column(String(500, collation="utf8_general_ci"), nullable=False, comment="站点入口地址")
    adapter = Column(
        String(32, collation="utf8_general_ci"),
        nullable=False,
        default=SITE_ADAPTER_NONE,
        comment="登录适配器：pve/dockge/nginxui/generic/none",
    )
    auto_login = Column(Boolean, nullable=False, default=False, comment="是否启用自动登录（需要凭证）")
    binding_id = Column(
        BigInteger,
        nullable=True,
        index=True,
        comment="凭证绑定ID（auth_credential_binding，business_type=intranet_site）",
    )
    # 归属范围：personal=用户自建的个人站点（仅创建者可见）；shared=共享站点（P2 预留）
    owner_scope = Column(
        String(16, collation="utf8_general_ci"), nullable=False, default="personal", comment="归属范围：personal/shared"
    )
    owner_user_id = Column(BigInteger, nullable=False, index=True, comment="归属用户ID（personal 站点为创建者）")
    ssl_ignore = Column(Boolean, nullable=False, default=False, comment="是否忽略SSL证书错误（默认关闭）")
    ssl_ignore_confirmed_at = Column(DateTime, nullable=True, comment="用户确认红字警告时间（审计留痕）")
    enabled = Column(Boolean, nullable=False, default=True, comment="是否启用")
    sort = Column(Integer, nullable=False, default=0, comment="排序值（越小越靠前）")
    remark = Column(String(500, collation="utf8_general_ci"), nullable=True, comment="备注")
    create_by = Column(String(64, collation="utf8_general_ci"), default="", comment="创建者")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_by = Column(String(64, collation="utf8_general_ci"), default="", comment="更新者")
    update_time = Column(DateTime, default=datetime.now, comment="更新时间")
    del_flag = Column(String(1, collation="utf8_general_ci"), default="0", comment="删除标志")


class IntranetBookmark(Base):
    """内网书签：个人维度的快捷打开入口，可关联站点（享受自动登录）或纯外链。"""

    __tablename__ = "intranet_bookmark"

    bookmark_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="书签主键")
    user_id = Column(BigInteger, nullable=False, index=True, comment="所属用户ID（书签是个人数据）")
    site_id = Column(
        BigInteger, nullable=True, index=True, comment="关联站点ID（可空=纯外链书签，不享受自动登录）"
    )
    title = Column(String(128, collation="utf8_general_ci"), nullable=False, comment="书签标题")
    url = Column(String(1000, collation="utf8_general_ci"), nullable=False, comment="完整地址")
    sort = Column(Integer, nullable=False, default=0, comment="排序值（越小越靠前）")
    create_by = Column(String(64, collation="utf8_general_ci"), default="", comment="创建者")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_time = Column(DateTime, default=datetime.now, comment="更新时间")
    del_flag = Column(String(1, collation="utf8_general_ci"), default="0", comment="删除标志")
