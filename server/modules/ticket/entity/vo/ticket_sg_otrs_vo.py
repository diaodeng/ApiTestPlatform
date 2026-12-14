"""
工单 SG 提取（sgPull）数据模型。

SG 链路的数据契约统一用 dataclass 承载：列表抓取、详情提取与字段映射层
共享同一批模型，禁止以裸 dict 参与业务编排（dict 仅用于飞书响应序列化边界）。
"""

from dataclasses import dataclass, field


@dataclass
class SgOtrsTicketFile:
    """
    OTRS 工单附件（内嵌图 + 真附件，统一抽象）。

    附件元信息在详情提取阶段采集（无网络下载），字节延迟到确认入库后
    再下载上传（避免快照跳过的单反复下载浪费）。字段说明：

    - file_id：OTRS 附件链接的 FileID 参数；
    - article_id：附件归属的 article（与 file_id 联合构成唯一键，去重用）；
    - source：inline=邮件正文内嵌 img（文件名/类型需下载后确认），
      attachment=详情页附件区文件（文件名页面直接给出）；
    - download_url：附件下载直链（带 host 的完整 URL，下载时带会话 cookie）；
    - filename/content_type/size：优先取页面已知值，inline 形态在下载后回填；
    - content：下载后的二进制（仅 finalize 阶段填充，元信息阶段恒为空）。
    """

    file_id: str
    article_id: str
    source: str  # inline / attachment
    download_url: str
    filename: str = ""
    content_type: str = ""
    size: int = 0
    content: bytes = b""


@dataclass
class SgOtrsTicketData:
    """
    OTRS 工单详情提取结果（原脚本 extract_ticket 返回结构同款）。

    ticket_no 为显示工单号；ticket_id 为内部 TicketID；ticket_information /
    customer_information 为页面 label/value 解析结果；email_content 为清洗后的
    邮件正文文本；attachments 为附件元信息列表（内嵌图 + 附件区文件合并）。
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
    attachments: list[SgOtrsTicketFile] = field(default_factory=list)
