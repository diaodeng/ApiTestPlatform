from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键（不会成为 rowid alias）；with_variant 仅在 sqlite 方言
# 降级为 INTEGER 使自增生效，MySQL 下仍是 BIGINT，不影响线上。
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class JenkinsInstance(Base):
    """Jenkins 实例配置聚合根：实例地址与凭证绑定关系的唯一事实源。

    设计要点：
    - base_url 只在这里维护，App/接口调用方永远只传实例 ID，杜绝客户端传任意 URL 造成 SSRF；
    - 认证信息不在本表保存：credential_binding_id 引用统一凭证管理的绑定
      （business_type=jenkins、projection_type=basic_auth），凭证加密、轮换、审计复用现有体系。
    """

    __tablename__ = "jenkins_instance"

    instance_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="实例主键")
    instance_name = Column(String(128, collation="utf8_general_ci"), nullable=False, comment="实例名称")
    base_url = Column(
        String(500, collation="utf8_general_ci"),
        nullable=False,
        comment="Jenkins基础地址（含上下文路径，结尾不带斜杠）",
    )
    # 统一凭证绑定ID（business_type=jenkins，basic_auth投影）
    credential_binding_id = Column(BigInteger, nullable=True, comment="统一凭证绑定ID")
    enabled = Column(Boolean, nullable=False, default=True, comment="是否启用")
    create_by = Column(String(64, collation="utf8_general_ci"), default="", comment="创建者")
    create_time = Column(DateTime, default=datetime.now, comment="创建时间")
    update_by = Column(String(64, collation="utf8_general_ci"), default="", comment="更新者")
    update_time = Column(DateTime, default=datetime.now, comment="更新时间")
    remark = Column(String(500, collation="utf8_general_ci"), nullable=True, comment="备注")
    del_flag = Column(String(1, collation="utf8_general_ci"), default="0", comment="删除标志")


class JenkinsBuildAudit(Base):
    """Jenkins 操作审计：记录真实操作人、目标 Job/Build 与结果。

    背景：后端使用共享 Jenkins 服务账号调用 Jenkins API，Jenkins 侧日志无法区分
    平台内的真实操作人，因此触发构建、停止构建等敏感动作必须在平台内落审计。
    """

    __tablename__ = "jenkins_build_audit"

    audit_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="审计主键")
    instance_id = Column(BigInteger, nullable=False, index=True, comment="Jenkins实例主键")
    job_name = Column(String(256, collation="utf8_general_ci"), nullable=False, comment="Job名称（顶层路径段）")
    build_number = Column(BigInteger, nullable=True, comment="构建号；触发时尚未入队关联到构建时为空")
    action = Column(
        String(32, collation="utf8_general_ci"), nullable=False, comment="动作：trigger=触发构建/stop=停止构建"
    )
    status = Column(String(32, collation="utf8_general_ci"), nullable=False, comment="执行状态：success/fail")
    operator = Column(String(64, collation="utf8_general_ci"), nullable=False, comment="操作人账号")
    message = Column(Text, nullable=True, comment="结果说明（失败原因/队列项ID等）")
    create_time = Column(DateTime, default=datetime.now, index=True, comment="操作时间")
