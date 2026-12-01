from sqlalchemy import BigInteger, Column, DateTime, Integer, String, UniqueConstraint

from config.database import Base

# 主键类型：MySQL 用 BIGINT，sqlite 用 INTEGER（sqlite 仅 INTEGER 主键才支持自增）
BindIdType = BigInteger().with_variant(Integer, 'sqlite')
BindUserIdType = BigInteger().with_variant(Integer, 'sqlite')


class SysUserAuth(Base):
    """
    用户三方登录绑定表
    一行一个三方身份绑定；(auth_type, open_id) 唯一，一个三方身份只能绑定一个系统账号。
    auth_type 一期仅 wecom（企业微信扫码登录），后续渠道按枚举扩展。
    """
    __tablename__ = 'sys_user_auth'
    __table_args__ = (
        UniqueConstraint('auth_type', 'open_id', name='uk_sys_user_auth_type_open_id'),
        {'comment': '用户三方登录绑定表'},
    )

    id = Column(BindIdType, primary_key=True, autoincrement=True, comment='绑定ID')
    user_id = Column(BindUserIdType, nullable=False, index=True, comment='关联的sys_user用户ID')
    # 渠道类型一期仅 wecom（企业微信），后续按枚举扩展（如 wechat）
    auth_type = Column(String(20, collation='utf8_general_ci'), nullable=False, comment='三方渠道类型')
    open_id = Column(String(64, collation='utf8_general_ci'), nullable=False, comment='三方身份标识(企微为userid)')
    # union_id 预留：企业微信扫码登录拿不到 unionid，后续接入微信开放平台时启用
    union_id = Column(String(64, collation='utf8_general_ci'), default='', comment='三方union_id（预留）')
    nick_name = Column(String(100, collation='utf8_general_ci'), default='', comment='三方侧昵称快照（绑定时的展示名）')
    create_time = Column(DateTime, comment='创建时间')
    update_time = Column(DateTime, comment='更新时间')
    remark = Column(String(500, collation='utf8_general_ci'), default='', comment='备注')
