"""配置任务步骤片段 ORM 实体。

片段是"阶段级/连续步骤段"的可复用步骤模板：一段录制调整好并抽取变量后
沉淀为片段，其他任务版本以"阶段"为单位引用。引用语义为"编辑态实时引用、
发布时物化"：
- 插入引用时片段步骤展开成真实步骤写入版本 steps_json（携带 fragmentRef
  元数据用于展示与同步检测）；
- 片段后续更新不自动影响已插入的版本，由使用者在版本编辑器中显式刷新；
- 版本发布即固化当前展开结果，已发布版本不受片段更新影响。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker

FRAGMENT_STATUSES = ("ACTIVE", "DISABLED")


class ConfigurationTaskStepFragment(Base):
    """步骤片段定义：跨任务复用的阶段级步骤模板。

    revision 用于引用同步检测：版本阶段记录插入/最近一次刷新时的片段版本号，
    片段更新后 revision 递增，前端比对两者即可提示"片段已更新"。
    """

    __tablename__ = "configuration_task_step_fragment"
    __table_args__ = (
        UniqueConstraint("fragment_name", name="uk_ct_fragment_name"),
        Index("idx_ct_fragment_status", "status"),
    )

    fragment_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        nullable=False,
        unique=True,
        default=snowIdWorker.get_id,
        comment="片段ID，Snowflake BIGINT",
    )
    fragment_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="片段名称，全局唯一")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="", comment="分类标签，空表示未分类")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="片段用途说明")
    mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="READ", comment="建议阶段模式：READ/PREPARE_WRITE/WRITE/VERIFY"
    )
    steps_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]", comment="片段步骤列表JSON，与版本steps_json同构"
    )
    # 变量声明：{变量名: {default: 默认值, remark: 说明}}；片段步骤内用 ${变量名} 引用，
    # 引用方可在插入/刷新时提供覆盖值，未覆盖时使用默认值。
    variables_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}", comment="片段变量声明JSON")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="片段版本号，内容变更时递增")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", comment="片段状态：ACTIVE/DISABLED，DISABLED 不可被新引用"
    )
    create_by: Mapped[str] = mapped_column(String(64), nullable=False, default="", comment="创建者")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
    update_by: Mapped[str] = mapped_column(String(64), nullable=False, default="", comment="更新者")
    update_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=datetime.now,
        onupdate=datetime.now,
        comment="更新时间",
    )
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="备注")
