"""
工单 SG 提取（sgPull）数据模型。

SG 链路的数据契约统一用 dataclass 承载：列表抓取、详情提取与字段映射层
共享同一批模型，禁止以裸 dict 参与业务编排（dict 仅用于飞书响应序列化边界）。
"""

from dataclasses import dataclass, field


@dataclass
class SgOtrsTicketImage:
    """
    工单邮件正文内嵌图片。

    file_id 取自 OTRS 附件链接的 FileID 参数；content 为图片二进制
    （原脚本以 base64 存 JSON 临时文件，平台链路直接内存流转为二进制）；
    src_url 为正文 img 标签的原始地址（附件策略用：可匿名直连时存直连链接，
    否则二进制传飞书）。
    """

    file_id: str
    filename: str
    content_type: str
    content: bytes
    src_url: str = ""


@dataclass
class SgOtrsTicketData:
    """
    OTRS 工单详情提取结果（原脚本 extract_ticket 返回结构同款）。

    ticket_no 为显示工单号；ticket_id 为内部 TicketID；ticket_information /
    customer_information 为页面 label/value 解析结果；email_content 为清洗后的
    邮件正文文本；images 为正文内嵌图片列表。
    """

    ticket_no: str
    ticket_id: str
    article_id: str
    host: str
    title: str
    title_full: str
    queue: str
    ticket_information: dict = field(default_factory=dict)
    customer_information: dict = field(default_factory=dict)
    email_content: str = ""
    images: list[SgOtrsTicketImage] = field(default_factory=list)
