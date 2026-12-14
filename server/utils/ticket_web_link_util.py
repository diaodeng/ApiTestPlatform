import re
from urllib.parse import urlsplit

from loguru import logger

from config.env import AppConfig


class TicketWebLinkUtil:
    """
    平台工单详情页链接生成工具。

    背景：飞书手机端接入后，工单详情页需要支持在飞书 WebView 内直接打开
    （/ticket/detail/:ticketId 独立路由页，已完成手机模式适配）。飞书卡片
    "查看工单"按钮与群推送消息模板此前使用 ticket.ticket_url（外部系统链接），
    本工具在配置了平台前端根地址（WEB_BASE_URL）时优先生成平台详情页链接，
    未配置时返回空串，由调用方回退原外部链接，保持零行为变化。

    路径形态说明：链接必须用 history 形式（{base}/ticket/detail/{id}，无 #）。
    飞书对纯文本消息里的裸链接做识别时在 # 处截断（hash 部分丢失，实际打开
    https://host/），SPA 再兜到 /index → 自动登录后 redirect 也成了 /index，
    回不到详情页。history 形式由前端 index.html 内联脚本改写为 hash 形式
    （与 oauth callback 改写同一先例），SPA hash 路由无需任何改动。
    """

    # 站内详情路径模板（history 形式，无 #；前端 index.html 负责改写为 hash 供 vue-router 命中）
    _DETAIL_PATH_TEMPLATE = '/ticket/detail/{ticket_id}'

    # 飞书域名白名单：feishuRecordUrl 只认飞书多维表格链接，防止其他链路把外部
    # 系统链接误写进留痕键后被当成飞书链接（防御性加固，当前两处留痕构造上必是飞书域）
    _FEISHU_URL_HOST_SUFFIXES = ('.feishu.cn', '.larksuite.com', '.feishu.cn')

    @classmethod
    def build_ticket_detail_url(cls, ticket_id) -> str:
        """
        生成平台工单详情页完整链接。

        实现过程：
        1. 读取 AppConfig.web_base_url，去首尾空白与末尾斜杠；
        2. 未配置（空串）时返回空串，调用方回退外部链接；
        3. ticket_id 仅接受正整数（含数字字符串），防注入非法路径段；
        4. 拼接 {base}/ticket/detail/{id}（history 形式）返回。

        :param ticket_id: 工单 ID（int 或数字字符串）
        :return: 完整详情页链接；未配置 web_base_url 或 ticket_id 非法时返回空串
        """
        base = str(getattr(AppConfig, 'web_base_url', '') or '').strip().rstrip('/')
        if not base:
            return ''
        normalized_id = str(ticket_id or '').strip()
        # 仅接受纯数字 ID，防止外部数据带入非法路径段
        if not re.fullmatch(r'\d+', normalized_id):
            return ''
        return f'{base}{cls._DETAIL_PATH_TEMPLATE.format(ticket_id=normalized_id)}'

    @classmethod
    def extract_feishu_record_url(cls, ticket) -> str:
        """
        从工单留痕数据中提取飞书多维表格记录链接（模板变量 feishuRecordUrl 取值）。

        实现过程：
        1. 依次读取两处飞书专用留痕（按写入时间与可靠性排序）：
           a. extra_data.external_field_mapping.bitableRecordUrl —— bitable 拉取落库时写入；
           b. extra_data.snow_bitable_writeback.recordUrl —— SN/SG 回写多维表格成功后补查留痕。
           ⚠️ 不取 external_sync.source.recordUrl：该键是"来源系统记录链接"（SN/SG 拉取
           单写入的是 SN/SG 外部链接，仅 bitable 拉取恰好是飞书链接），不能作为飞书链接依据。
        2. 候选值校验：以 http:// 或 https:// 开头（record_id 拼不成完整链接，与现有
           "不伪造不可访问链接"口径一致）且 host 属于飞书域名白名单，双条件同时满足才返回；
        3. 全部取不到时打 info 日志提示（不报错、不中断），返回空串；
           模板侧空串不渲染（调用方按各自模板口径处理）。

        :param ticket: 工单 ORM 实体（需含 extra_data 属性）
        :return: 飞书记录链接；取不到值时返回空串
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        # 两处飞书专用留痕按优先级逐个取值，前一处有有效链接即短路返回
        candidates = []
        field_mapping = extra_data.get('external_field_mapping')
        if isinstance(field_mapping, dict):
            candidates.append(field_mapping.get('bitableRecordUrl'))
        writeback = extra_data.get('snow_bitable_writeback')
        if isinstance(writeback, dict):
            candidates.append(writeback.get('recordUrl'))
        for candidate in candidates:
            text = str(candidate or '').strip()
            # 校验 1：完整 http/https 链接
            if not (text.startswith('http://') or text.startswith('https://')):
                continue
            # 校验 2：host 属飞书域名白名单（防御非飞书链接误入留痕键）
            hostname = urlsplit(text).hostname or ''
            if any(hostname.endswith(suffix) for suffix in cls._FEISHU_URL_HOST_SUFFIXES):
                return text
        # 取不到值只做日志提示，不抛错（模板变量空值是合法状态）
        ticket_no = str(getattr(ticket, 'ticket_no', '') or '')
        logger.info(f'模板变量 feishuRecordUrl 无值(工单无飞书记录链接留痕): ticket_no={ticket_no}')
        return ''
