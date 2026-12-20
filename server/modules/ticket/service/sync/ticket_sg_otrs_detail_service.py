"""
工单 SG 提取详情抓取服务（sgPull 详情）。

该服务负责单个 OTRS 工单的完整详情提取：
1. 工单详情页：标题、工单号、Ticket Information（label/value 解析）；
2. Customer Information 异步 widget；
3. 邮件正文 article HTML 抓取与清洗（去隐藏元素/邮件头冗余/签名特例）；
4. 附件元信息采集（两源合并，只采元信息不下载字节）：
   - 邮件正文内嵌 img（AgentTicketAttachment;Subaction=HTMLView 链接）；
   - 详情页附件区文件（AttachmentData Hidden 块内 <a> 链接，如 xlsx/log/word）；
   附件字节延迟到拉取编排确认入库后下载上传（避免快照跳过的单反复下载）。

解析与清洗逻辑与原 sg 工单提取脚本 read_ticket.py 的提取段保持一致，
仅将 requests 替换为会话服务的 httpx 客户端、base64 JSON 落盘改为内存流转。
"""

import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from modules.ticket.entity.vo.ticket_sg_otrs_vo import SgOtrsTicketData, SgOtrsTicketFile
from modules.ticket.service.sync.ticket_sg_otrs_session_service import (
    SgOtrsSessionInvalidError,
    TicketSgOtrsSessionService,
)
from utils.log_util import logger

# 邮件正文按块级元素断行的元素集合（原脚本同款）
BLOCK_ELEMENTS = {
    "div", "p", "hr", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "body", "table", "tbody",
}

# 清洗时按行首识别的邮件头前缀（连续邮件头之间的空行剔除）
EMAIL_HEADER_PREFIXES = ("From:", "Sent:", "To:", "Cc:", "Subject:")


class TicketSgOtrsDetailService:
    """
    工单 SG 提取详情抓取服务。

    extract_ticket 为主入口，返回 SgOtrsTicketData；会话失效时抛出
    SgOtrsSessionInvalidError 由编排层统一重登重试。
    """

    @classmethod
    def _get(cls, client: httpx.Client, cookie: str, url: str, **kwargs: Any) -> httpx.Response:
        """
        发起带会话 cookie 的 GET 请求。

        :param client: 抓取用客户端。
        :param cookie: 会话 cookie。
        :param url: 请求地址。
        :param kwargs: 透传给 client.get 的额外参数（params/headers 等）。
        :return: 响应对象。
        """
        return client.get(
            url,
            cookies=TicketSgOtrsSessionService.build_request_cookies(cookie),
            **kwargs,
        )

    @classmethod
    def _extract_value(cls, key: str, val_elem: Any) -> str:
        """
        从 label 相邻元素提取字段值（原脚本 extract_value 同款）。

        实现过程：取文本内容；含"[...]"截断标记时改取 title 属性全文；
        Email/Username 键从 "Name <mail>" 形态中提取邮箱地址。

        :param key: 字段名。
        :param val_elem: label 相邻的取值元素。
        :return: 归一化后的字段值。
        """
        if not val_elem:
            return ""
        text_content = val_elem.get_text(separator=" ", strip=True)
        if "[...]" in text_content:
            if val_elem.has_attr("title"):
                val_text = val_elem["title"]
            else:
                elem_with_title = val_elem.find(lambda tag: tag.has_attr("title"))
                val_text = elem_with_title["title"] if elem_with_title else text_content
        else:
            val_text = text_content
        if key.lower() in ("email", "username"):
            email_match = re.search(r"<(.*?)>", val_text)
            if email_match:
                val_text = email_match.group(1).strip()
        return re.sub(r"\s+", " ", val_text).strip()

    @classmethod
    def _parse_label_widget(cls, soup: BeautifulSoup) -> dict[str, str]:
        """
        解析 label/value 型 widget 的键值对（原脚本 parse_label_widget 同款）。

        :param soup: widget 内容的 BeautifulSoup 对象。
        :return: 字段名到取值的字典。
        """
        info: dict[str, str] = {}
        for label in soup.find_all("label"):
            key = label.get_text(strip=True).rstrip(":")
            val_elem = label.find_next_sibling()
            info[key] = cls._extract_value(key, val_elem)
        return info

    @classmethod
    def read_state(cls, client: httpx.Client, cookie: str, host: str, ticket_id: str, ticket_no: str) -> str:
        """核验已存在工单，仅解析状态，不下载邮件、附件或人员信息。"""
        if not ticket_id.isdigit():
            raise ValueError("缺少 SG 记录 ID")
        url = f"https://{host}/otrs/index.pl?Action=AgentTicketZoom;TicketID={ticket_id}"
        response = cls._get(client, cookie, url)
        response.raise_for_status()
        cls._ensure_not_login_page(response, "SG 对账")
        soup = BeautifulSoup(response.text, "html.parser")
        number = cls.extract_ticket_number(soup)
        state = cls.parse_ticket_information(soup).get("State", "").strip()
        if not number or number.lstrip("0") != ticket_no.lstrip("0") or not state:
            raise RuntimeError("SG 详情工单号不符或缺少状态")
        return state

    @classmethod
    def extract_ticket_number(cls, soup: BeautifulSoup) -> str:
        """
        从详情页 h1 提取显示工单号。

        :param soup: 详情页 BeautifulSoup 对象。
        :return: 工单号（如 00010813）；解析失败返回空串。
        """
        h1 = soup.find("h1")
        if not h1:
            return ""
        match = re.search(r"Ticket#\s*(\d+)", h1.get_text(), re.I)
        return match.group(1) if match else ""

    @classmethod
    def extract_ticket_heading(cls, soup: BeautifulSoup) -> tuple[str, str]:
        """
        从详情页 h1 提取完整标题与纯主题（原脚本 extract_ticket_heading 同款）。

        :param soup: 详情页 BeautifulSoup 对象。
        :return: (完整标题, 主题) 元组。
        """
        h1 = soup.find("h1")
        if not h1:
            return "", ""
        heading = re.sub(r"\s+", " ", h1.get_text(separator=" ", strip=True)).strip()
        subject_match = re.match(r"Ticket#\s*\d+\s*[—–-]\s*(.+)$", heading, re.I)
        subject = subject_match.group(1).strip() if subject_match else heading
        return heading, subject

    @classmethod
    def parse_ticket_information(cls, soup: BeautifulSoup) -> dict[str, str]:
        """
        解析详情页 Ticket Information widget（原脚本 parse_ticket_information 同款）。

        :param soup: 详情页 BeautifulSoup 对象。
        :return: Ticket Information 键值字典（含 Queue/Site/Service/State 等）。
        """
        ticket_info: dict[str, str] = {}
        h2_ticket = soup.find("h2", string=re.compile(r"Ticket Information", re.I))
        if h2_ticket:
            widget = h2_ticket.find_parent("div", class_="WidgetSimple")
            if widget:
                content_div = widget.find("div", class_="Content")
                if content_div:
                    ticket_info = cls._parse_label_widget(content_div)
        return ticket_info

    @classmethod
    def discover_article_id(cls, soup: BeautifulSoup, ticket_id: str, page_html: str) -> str:
        """
        从详情页发现邮件 article ID（原脚本 discover_article_id 同款优先级）。

        实现过程：优先 ArticleUpdate;Count=1 模式 → TicketID 限定的 ArticleUpdate
        取最大 → ArticleID 输入框取最小 → 全文 ArticleID 取最小。

        :param soup: 详情页 BeautifulSoup 对象。
        :param ticket_id: 内部 TicketID。
        :param page_html: 详情页原始 HTML。
        :return: article ID；全部策略未命中返回空串。
        """
        html_text = page_html or str(soup)
        count_one_patterns = [
            rf"ArticleUpdate;Count=1;TicketID={ticket_id};ArticleID=(\d+)",
            r"ArticleUpdate;Count=1;[^\"'<>]*ArticleID=(\d+)",
        ]
        for pattern in count_one_patterns:
            match = re.search(pattern, html_text)
            if match:
                return match.group(1)
        update_ids = re.findall(
            rf"ArticleUpdate;[^\"'<>]*TicketID={ticket_id};ArticleID=(\d+)",
            html_text,
        )
        if update_ids:
            return max(update_ids, key=int)
        article_inputs = soup.find_all("input", class_="ArticleID")
        article_ids = [inp.get("value") for inp in article_inputs if inp.get("value")]
        if article_ids:
            return min(article_ids, key=int)
        article_ids = re.findall(r"ArticleID=(\d+)", html_text)
        if article_ids:
            return min(article_ids, key=int)
        return ""

    @classmethod
    def _ensure_not_login_page(cls, response: httpx.Response, scene: str) -> None:
        """
        校验详情响应未掉登录（掉登录抛 SgOtrsSessionInvalidError 供编排层重登）。

        :param response: 详情抓取响应。
        :param scene: 场景描述（日志用）。
        :raises SgOtrsSessionInvalidError: 命中登录页。
        """
        if response.status_code != 200:
            raise RuntimeError(f"OTRS 详情抓取失败({scene}): HTTP {response.status_code}")
        text_lower = response.text[:3000].lower()
        if "session invalid" in text_lower or "agentlogin" in text_lower:
            raise SgOtrsSessionInvalidError(f"OTRS 会话失效({scene})，需要重登")

    @classmethod
    def _fetch_customer_information(
        cls, client: httpx.Client, cookie: str, ticket_id: str, host: str
    ) -> dict[str, str]:
        """
        抓取 Customer Information 异步 widget（原脚本 fetch_customer_information 同款）。

        实现过程：XMLHttpRequest 加载 widget 分片；响应为 JSON 列表或对象时取
        Content 字段；widget 仍在加载时返回提示信息不中断。

        :param client: 抓取用客户端。
        :param cookie: 会话 cookie。
        :param ticket_id: 内部 TicketID。
        :param host: OTRS 域名。
        :return: Customer Information 键值字典。
        """
        url = (
            f"https://{host}/otrs/index.pl?"
            f"Action=AgentTicketZoom;Subaction=LoadWidget;"
            f"TicketID={ticket_id};ElementID=Async_0200-CustomerInformation"
        )
        response = cls._get(
            client, cookie, url, headers={"X-Requested-With": "XMLHttpRequest"}
        )
        if response.status_code != 200:
            logger.warning(
                f"SG 提取 Customer widget 加载失败: ticket_id={ticket_id}, "
                f"http={response.status_code}"
            )
            return {"Error": f"HTTP Request Failed ({response.status_code})"}
        customer_html = ""
        try:
            json_data = response.json()
            if isinstance(json_data, list):
                customer_html = json_data[0].get("Content", "")
            else:
                customer_html = json_data.get("Content", "")
        except ValueError:
            customer_html = response.text
        if not customer_html or "WidgetIsLoading" in customer_html:
            logger.info(f"SG 提取 Customer widget 为空或加载中: ticket_id={ticket_id}")
            return {"Status": "No data returned by the server widget"}
        soup_customer = BeautifulSoup(customer_html, "html.parser")
        content_div = soup_customer.find("div", class_="Content") or soup_customer
        return cls._parse_label_widget(content_div)

    @classmethod
    def clean_html_to_email_text(cls, html_content: str) -> str:
        """
        邮件正文 HTML 清洗为纯文本（原脚本 clean_html_to_email_text 同款）。

        实现过程：移除隐藏元素与 script/style/meta/img 标签 → 按块级元素断行 →
        压缩连续空行 → 剔除邮件头之间/签名特例（Regards、外部发送提示、客户
        联系信息）后的空行 → 去首尾空行。

        :param html_content: 邮件正文 HTML。
        :return: 清洗后的正文文本。
        """
        soup = BeautifulSoup(html_content or "", "html.parser")

        # 隐藏元素直接移除
        for tag in soup.find_all(style=True):
            style_str = tag["style"].lower().replace(" ", "")
            if "display:none" in style_str or "visibility:hidden" in style_str:
                tag.decompose()
        for tag in soup(["script", "style", "meta", "img"]):
            tag.decompose()

        # 按块级元素断行收集文本
        lines: list[str] = []
        current_line: list[str] = []

        def walk(node: Any) -> None:
            if isinstance(node, str):
                if not node.strip("\r\n\t ") and "\xa0" not in node:
                    return
                current_line.append(node)
                return
            if node.name == "br":
                lines.append("".join(current_line))
                current_line.clear()
                return
            is_block = node.name in BLOCK_ELEMENTS
            if is_block and current_line:
                lines.append("".join(current_line))
                current_line.clear()
            for child in node.children:
                walk(child)
            if is_block and current_line:
                lines.append("".join(current_line))
                current_line.clear()

        walk(soup.body if soup.body else soup)
        if current_line:
            lines.append("".join(current_line))

        # 行内空白压缩（保留 \xa0 占位行）
        cleaned_lines: list[str] = []
        for line in lines:
            stripped = line.strip("\r\n\t ")
            if not stripped and "\xa0" in line:
                cleaned_lines.append("\xa0")
            elif stripped:
                cleaned_lines.append(re.sub(r"[ \t]+", " ", stripped))
            else:
                cleaned_lines.append("")

        # 连续空行/占位行压缩
        collapsed_lines: list[str] = []
        for line in cleaned_lines:
            if line in ("", "\xa0"):
                if collapsed_lines and collapsed_lines[-1] in ("", "\xa0"):
                    if line == "\xa0":
                        collapsed_lines[-1] = "\xa0"
                    continue
                collapsed_lines.append(line)
            else:
                collapsed_lines.append(line)

        # 语义空行剔除（邮件头之间/签名特例后的空行）
        final_lines: list[str] = []

        def is_header(text: str) -> bool:
            return any(text.startswith(header) for header in EMAIL_HEADER_PREFIXES)

        for i, line in enumerate(collapsed_lines):
            if line in ("", "\xa0"):
                prev_line = final_lines[-1] if final_lines else None
                next_line = None
                for j in range(i + 1, len(collapsed_lines)):
                    if collapsed_lines[j] not in ("", "\xa0"):
                        next_line = collapsed_lines[j]
                        break
                if prev_line and next_line:
                    if is_header(prev_line) and is_header(next_line):
                        continue
                    if prev_line.startswith("Regards"):
                        continue
                    if "External Sender" in prev_line and "outside your organization" in next_line:
                        continue
                    if next_line == "Customer Finance Specialist":
                        continue
                    if next_line.startswith("DID:") or next_line.startswith("Email:"):
                        continue
                final_lines.append(line)
            else:
                final_lines.append(line)

        while final_lines and final_lines[0] in ("", "\xa0"):
            final_lines.pop(0)
        while final_lines and final_lines[-1] in ("", "\xa0"):
            final_lines.pop()
        return "\n".join(final_lines)

    @classmethod
    def _collect_inline_images(
        cls, article_html: str, article_id: str, host: str
    ) -> list[SgOtrsTicketFile]:
        """
        采集邮件正文内嵌图片的附件元信息（不下载字节）。

        实现过程：遍历 img 标签的 src（相对路径补域名），从 URL 的 FileID 参数
        取文件标识；只记录下载直链等元信息，字节下载与文件名/类型确认延迟到
        拉取编排确认入库后的 finalize 阶段（避免快照跳过的单反复下载）。

        :param article_html: 邮件正文 HTML。
        :param article_id: article ID（附件归属与命名用）。
        :param host: OTRS 域名。
        :return: 内嵌图附件元信息列表（source=inline）。
        """
        soup = BeautifulSoup(article_html, "html.parser")
        img_tags = soup.find_all("img")
        if not img_tags:
            logger.info(f"SG 提取正文无内嵌图片: article_id={article_id}")
            return []
        files: list[SgOtrsTicketFile] = []
        for idx, img in enumerate(img_tags, start=1):
            src = img.get("src", "")
            if not src:
                continue
            if src.startswith("/"):
                img_url = f"https://{host}{src}"
            elif src.startswith("http"):
                img_url = src
            else:
                continue
            # OTRS 附件 URL 参数用分号分隔（parse_qs 只认 &，会把整段当单键），正则直取 FileID
            query_text = img_url.split("?", 1)[1] if "?" in img_url else ""
            file_match = re.search(r"(?:^|;|&)FileID=([^;&]+)", query_text)
            file_id = file_match.group(1) if file_match else f"unknown_{idx}"
            files.append(
                SgOtrsTicketFile(
                    file_id=file_id,
                    article_id=str(article_id),
                    source="inline",
                    download_url=img_url,
                    # 内嵌图页面不展示文件名，下载后按 Content-Disposition 回填
                    filename="",
                    content_type="",
                )
            )
        if files:
            logger.info(
                f"SG 采集内嵌图片元信息: article_id={article_id}, count={len(files)}"
            )
        return files

    @classmethod
    def _collect_zoom_attachments(cls, detail_html: str, host: str) -> list[SgOtrsTicketFile]:
        """
        采集详情页附件区的文件元信息（不下载字节）。

        实现过程：解析详情页 AgentTicketZoom HTML 中 AttachmentData Hidden 块内的
        附件链接（Action=AgentTicketAttachment;TicketID=..;ArticleID=..;FileID=N），
        链接文本即文件名（xlsx/log/word 等真附件不内嵌显示，只出现在这里）。

        :param detail_html: 详情页 HTML。
        :param host: OTRS 域名。
        :return: 附件区文件元信息列表（source=attachment）。
        """
        files: list[SgOtrsTicketFile] = []
        pattern = re.compile(
            r'(?is)href="(/otrs/index\.pl\?Action=AgentTicketAttachment;'
            r'TicketID=\d+;ArticleID=(\d+);FileID=(\d+))"[^>]*>\s*([^<]+?)\s*</a>'
        )
        for match in pattern.finditer(detail_html):
            url_path, article_id, file_id, name = (
                match.group(1),
                match.group(2),
                match.group(3),
                match.group(4).strip(),
            )
            files.append(
                SgOtrsTicketFile(
                    file_id=file_id,
                    article_id=article_id,
                    source="attachment",
                    download_url=f"https://{host}{url_path}",
                    filename=name,
                    content_type="",
                )
            )
        if files:
            logger.info(f"SG 采集附件区文件元信息: count={len(files)}")
        return files

    @classmethod
    def merge_attachment_files(cls, *groups: list[SgOtrsTicketFile]) -> list[SgOtrsTicketFile]:
        """
        合并多来源附件元信息并按 (article_id, file_id) 去重。

        优先保留页面带文件名的条目（attachment 形态），内嵌图形态兜底；
        同键冲突时 attachment 覆盖 inline（两者下载地址等价）。

        :param groups: 多个附件元信息列表（依次合并）。
        :return: 去重后的附件元信息列表（保持首次出现顺序）。
        """
        merged: dict[tuple[str, str], SgOtrsTicketFile] = {}
        for group in groups:
            for item in group or []:
                key = (str(item.article_id), str(item.file_id))
                existing = merged.get(key)
                if existing is None:
                    merged[key] = item
                    continue
                # 冲突合并：文件名/类型优先取已知值（attachment 形态页面直接给出）
                if not existing.filename and item.filename:
                    existing.filename = item.filename
                if not existing.content_type and item.content_type:
                    existing.content_type = item.content_type
        return list(merged.values())

    @classmethod
    def extract_ticket(
        cls,
        client: httpx.Client,
        cookie: str,
        *,
        ticket_no: str,
        ticket_id: str,
        host: str,
    ) -> SgOtrsTicketData:
        """
        提取单个工单完整详情（原脚本 extract_ticket 主流程同款）。

        实现过程：详情页 → 标题/工单号/Queue/Site 解析 → article ID 发现 →
        Customer widget → 邮件正文抓取清洗 → 内嵌图片下载。内部 TicketID 优先
        用列表行链接里的真实值；缺失时按显示号-1 推算兜底（OTRS 显示号与内部
        ID 差 1，原脚本 ticket_no_to_id 同款，仅兜底用）。

        :param client: 抓取用客户端。
        :param cookie: 会话 cookie。
        :param ticket_no: 显示工单号（如 00010813）。
        :param ticket_id: 列表行解析出的内部 TicketID（可为空）。
        :param host: OTRS 域名。
        :return: 工单详情数据。
        :raises SgOtrsSessionInvalidError: 会话失效（由编排层重登重试）。
        :raises RuntimeError: 详情结构异常（如找不到 article ID）。
        """
        # 内部 TicketID 兜底推算（原脚本"显示号-1"同款，仅列表链接缺失时使用）
        normalized_no = str(ticket_no or "").strip().lstrip("0") or "0"
        effective_ticket_id = str(ticket_id or "").strip()
        if not effective_ticket_id:
            try:
                effective_ticket_id = str(int(normalized_no) - 1)
            except ValueError:
                effective_ticket_id = ""
        if not effective_ticket_id:
            raise RuntimeError(f"工单内部 TicketID 缺失且无法推算: ticket_no={ticket_no}")

        ticket_url = (
            f"https://{host}/otrs/index.pl?"
            f"Action=AgentTicketZoom;TicketID={effective_ticket_id}"
        )
        response = cls._get(client, cookie, ticket_url)
        cls._ensure_not_login_page(response, f"详情页 ticket_id={effective_ticket_id}")

        ticket_soup = BeautifulSoup(response.text, "html.parser")
        page_ticket_number = cls.extract_ticket_number(ticket_soup)
        title_full, title = cls.extract_ticket_heading(ticket_soup)
        ticket_info = cls.parse_ticket_information(ticket_soup)
        queue = ticket_info.get("Queue", "")
        logger.info(
            f"SG 提取详情页完成: ticket_id={effective_ticket_id}, no={page_ticket_number}, "
            f"title={title}, queue={queue}"
        )

        article_id = cls.discover_article_id(ticket_soup, effective_ticket_id, response.text)
        if not article_id:
            raise RuntimeError(
                f"无法从详情页发现 article ID: ticket_id={effective_ticket_id}"
            )

        customer_info = cls._fetch_customer_information(client, cookie, effective_ticket_id, host)

        article_url = (
            f"https://{host}/otrs/index.pl?"
            f"Action=AgentTicketArticleContent;Subaction=HTMLView;"
            f"TicketID={effective_ticket_id};ArticleID={article_id};FileID=;"
        )
        article_response = cls._get(
            client, cookie, article_url,
            headers={
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,image/apng,*/*;q=0.8"
                ),
            },
        )
        cls._ensure_not_login_page(
            article_response, f"邮件正文 article_id={article_id}"
        )
        email_content = cls.clean_html_to_email_text(article_response.text)
        # 附件元信息两源合并：正文内嵌图 + 详情页附件区文件（只采元信息不下载）
        inline_files = cls._collect_inline_images(
            article_response.text, article_id, host
        )
        zoom_files = cls._collect_zoom_attachments(response.text, host)
        attachments = cls.merge_attachment_files(inline_files, zoom_files)
        logger.info(
            f"SG 附件元信息采集完成: ticket_id={effective_ticket_id}, "
            f"inline={len(inline_files)}, attachment={len(zoom_files)}, total={len(attachments)}"
        )

        return SgOtrsTicketData(
            ticket_no=page_ticket_number or str(ticket_no or ""),
            ticket_id=effective_ticket_id,
            article_id=article_id,
            host=host,
            title=title,
            title_full=title_full,
            queue=queue,
            ticket_information=ticket_info,
            customer_information=customer_info,
            email_content=email_content,
            attachments=attachments,
        )
