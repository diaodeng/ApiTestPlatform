from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, UniqueConstraint

from config.database import Base


class SysHostEntry(Base):
    """
    系统级 hosts 域名解析配置表（Host 管理功能的事实源）。

    设计要点：
    - 数据库是唯一事实源，hosts 文件只是"投影"：增删改先落库，再由服务层把
      托管条目增量合并到目标机器的 hosts 文件（server 本机或某台 Agent）。
    - 唯一键 (target_type, agent_code, hostname, ip)：同一目标下允许同域名
      配置多条不同 IP（hosts 多线路语义），完全相同的"域名+IP"组合禁止重复。
    - 恢复语义为增量合并：只补缺失、按设置启停，绝不删除文件中数据库没有的行，
      同域名文件 IP 与设置不一致时只报冲突不覆盖（详见 wiki/features/host-manage.md）。
    """

    __tablename__ = 'sys_host_entry'
    __table_args__ = (
        UniqueConstraint('target_type', 'agent_code', 'hostname', 'ip', name='uk_host_target_hostname_ip'),
    )

    entry_id = Column(Integer, primary_key=True, autoincrement=True, comment='主键ID（自增，安全整数范围内）')
    # 目标类型：server=服务端本机（容器内 /etc/hosts），agent=某台执行机 Agent
    target_type = Column(String(10, collation='utf8_general_ci'), nullable=False, comment='目标类型（server/agent）')
    # target_type=agent 时必填，取 Agent 编码（WebSocket 链接使用的 MAC 编码）；server 时为空字符串
    agent_code = Column(String(64, collation='utf8_general_ci'), nullable=False, default='', comment='Agent编码')
    # 支持 IPv4/IPv6，写入前由服务层用 ipaddress 模块校验
    ip = Column(String(64, collation='utf8_general_ci'), nullable=False, comment='解析IP地址')
    hostname = Column(String(255, collation='utf8_general_ci'), nullable=False, comment='域名')
    remark = Column(String(255, collation='utf8_general_ci'), default='', comment='备注')
    # 1=启用 0=停用；停用条目落文件时写为注释行，可随时恢复
    enabled = Column(Integer, nullable=False, default=1, comment='是否启用（1启用 0停用）')
    create_by = Column(String(64, collation='utf8_general_ci'), default='', comment='创建者')
    create_time = Column(DateTime, comment='创建时间', default=datetime.now())
    update_by = Column(String(64, collation='utf8_general_ci'), default='', comment='更新者')
    update_time = Column(DateTime, comment='更新时间', default=datetime.now())
