import re

from config.env import AppConfig


class TicketWebLinkUtil:
    """
    平台工单详情页链接生成工具。

    背景：飞书手机端接入后，工单详情页需要支持在飞书 WebView 内直接打开
    （/ticket/detail/:ticketId 独立路由页，已完成手机模式适配）。飞书卡片
    "查看工单"按钮与群推送消息模板此前使用 ticket.ticket_url（外部系统链接），
    本工具在配置了平台前端根地址（WEB_BASE_URL）时优先生成平台详情页链接，
    未配置时返回空串，由调用方回退原外部链接，保持零行为变化。
    """

    # 站内详情路径模板（hash 路由）：{ticket_id} 由调用方替换
    _DETAIL_PATH_TEMPLATE = '/#/ticket/detail/{ticket_id}'

    @classmethod
    def build_ticket_detail_url(cls, ticket_id) -> str:
        """
        生成平台工单详情页完整链接。

        实现过程：
        1. 读取 AppConfig.web_base_url，去首尾空白与末尾斜杠；
        2. 未配置（空串）时返回空串，调用方回退外部链接；
        3. ticket_id 仅接受正整数（含数字字符串），防注入非法路径段；
        4. 拼接 {base}/#/ticket/detail/{id} 返回。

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
