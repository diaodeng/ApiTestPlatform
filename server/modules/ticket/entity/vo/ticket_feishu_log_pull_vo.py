"""飞书拉日志的模型输出契约和服务端快照。"""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic.alias_generators import to_camel


class LogPullWords(BaseModel):
    """模型只能逐字摘录来源，不接受模型计算出的编号空间或日期。"""

    model_config = ConfigDict(alias_generator=to_camel, str_strip_whitespace=True, extra="forbid")
    environment: str | None = None
    vendor: str | None = None
    store_code: str | None = None
    pos_no: str | None = None
    date_text: str | None = None
    time_text: str | None = None
    ambiguous: bool = False


class LogPullIntent(BaseModel):
    """分开用户原话与工单摘要，禁止两路混填。"""

    model_config = ConfigDict(alias_generator=to_camel)
    log_pull: LogPullWords
    ticket_log_pull: LogPullWords | None = None
    resume: bool = Field(default=False, strict=True)


@dataclass(frozen=True)
class LogPullMessage:
    """消息归属及原话。"""

    ticket_id: int | None
    message_id: str
    thread_id: str
    chat_id: str
    operator: str
    instruction: str
    sent_at: datetime


@dataclass(frozen=True)
class LogPullTarget:
    """由实际配置确认的日志平台目标。"""

    environment: str
    environment_label: str
    vendor: str
    vendor_name: str
    org_no: str
    sap_org_no: str
    store_name: str
    by_org: bool


@dataclass(frozen=True)
class LogPullPreview:
    """卡片及任务共用的不可变快照，时间按消息发送时刻换算。"""

    ticket_no: str
    target: LogPullTarget
    pos_no: int
    begin: datetime
    end: datetime
    supplemented: tuple[str, ...]
    resume: bool
    agent: str = ""
    provider: str = ""


PREVIEW_ADAPTER = TypeAdapter(LogPullPreview)
