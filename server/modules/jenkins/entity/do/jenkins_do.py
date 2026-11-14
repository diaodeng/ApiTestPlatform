from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text

from config.database import Base

# sqlite 不支持 BIGINT 自增主键（不会成为 rowid alias）；with_variant 仅在 sqlite 方言
# 降级为 INTEGER 使自增生效，MySQL 下仍是 BIGINT，不影响线上。
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class JenkinsBuildAudit(Base):
    """Jenkins 操作审计：记录真实操作人、目标绑定（实例）/Job/Build 与结果。

    背景：后端使用共享 Jenkins 服务账号调用 Jenkins API，Jenkins 侧日志无法区分
    平台内的真实操作人，因此触发构建、停止构建等敏感动作必须在平台内落审计。
    实例概念已合并进绑定：业务类型为 jenkins 的启用绑定即"可用实例"——
    共享绑定（owner_scope=shared）由管理员在凭证管理页维护，
    个人绑定（owner_scope=personal）由用户在 Jenkins 账号页自助维护。
    """

    __tablename__ = "jenkins_build_audit"

    audit_id = Column(BigIntPK, primary_key=True, autoincrement=True, comment="审计主键")
    binding_id = Column(BigInteger, nullable=False, index=True, comment="Jenkins绑定主键（即操作时的实例）")
    owner_scope = Column(
        String(16, collation="utf8_general_ci"),
        nullable=False,
        default="shared",
        comment="绑定归属快照：shared=共享实例/personal=个人实例",
    )
    job_name = Column(String(256, collation="utf8_general_ci"), nullable=False, comment="Job名称（顶层路径段）")
    build_number = Column(BigInteger, nullable=True, comment="构建号；触发时尚未入队关联到构建时为空")
    action = Column(
        String(32, collation="utf8_general_ci"), nullable=False, comment="动作：trigger=触发构建/stop=停止构建"
    )
    status = Column(String(32, collation="utf8_general_ci"), nullable=False, comment="执行状态：success/fail")
    operator = Column(String(64, collation="utf8_general_ci"), nullable=False, comment="操作人账号")
    message = Column(Text, nullable=True, comment="结果说明（失败原因/队列项ID等）")
    create_time = Column(DateTime, default=datetime.now, index=True, comment="操作时间")
