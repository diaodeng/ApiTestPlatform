"""飞书 HTTP 卡片回调的协议边界。"""

from typing import Any

from pydantic import BaseModel


class FeishuCardHeader(BaseModel):
    """回调事件编号及校验凭证。"""

    event_id: str = ""
    token: str = ""


class FeishuCardOperator(BaseModel):
    """点击人的应用内身份。"""

    open_id: str = ""


class FeishuCardContext(BaseModel):
    """按钮实际所在的群和卡片。"""

    open_chat_id: str = ""
    open_message_id: str = ""


class FeishuCardAction(BaseModel):
    """不同卡片携带各自动作的扩展参数。"""

    value: dict[str, Any] | None = None


class FeishuCardEvent(BaseModel):
    """飞书按钮事件。"""

    operator: FeishuCardOperator | None = None
    context: FeishuCardContext | None = None
    action: FeishuCardAction | None = None


class FeishuCardCallback(BaseModel):
    """兼容加密信封、地址验证和明文卡片事件。"""

    encrypt: str | None = None
    type: str | None = None
    challenge: str | None = None
    header: FeishuCardHeader | None = None
    event: FeishuCardEvent | None = None


class FeishuCardToast(BaseModel):
    """飞书按钮操作反馈。"""

    type: str
    content: str


class FeishuCardUpdate(BaseModel):
    """点击后的完整替换卡，data 为飞书动态卡片内容。"""

    type: str
    data: dict[str, Any]


class FeishuCardResponse(BaseModel):
    """飞书回调响应，按场景只序列化返回的字段。"""

    challenge: str | None = None
    code: int | None = None
    msg: str | None = None
    toast: FeishuCardToast | None = None
    card: FeishuCardUpdate | None = None
