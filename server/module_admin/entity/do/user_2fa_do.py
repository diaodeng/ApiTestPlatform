from sqlalchemy import Column, DateTime, Integer, String, Text

from config.database import Base


class SysUser2fa(Base):
    """
    用户二次认证绑定表
    一行一用户，与 sys_user 一对一；记录用户选择的二次认证渠道、密钥、验证目标与恢复码。
    """
    __tablename__ = 'sys_user_2fa'

    user_id = Column(Integer, primary_key=True, comment='用户ID（与sys_user一对一）')
    # 渠道一期支持 totp/email，sms/feishu/wechat 为预留扩展
    method = Column(String(20, collation='utf8_general_ci'), default='', comment='二次认证渠道（totp/email等）')
    secret_enc = Column(String(500, collation='utf8_general_ci'), default='', comment='TOTP密钥Fernet密文')
    target = Column(String(200, collation='utf8_general_ci'), default='', comment='验证码接收目标（邮箱等）')
    status = Column(String(1, collation='utf8_general_ci'), default='0', comment='绑定状态（0未启用 1已启用）')
    recovery_codes_enc = Column(Text, comment='恢复码bcrypt哈希列表JSON（code:hash，使用即作废）')
    create_time = Column(DateTime, comment='创建时间')
    update_time = Column(DateTime, comment='更新时间')
