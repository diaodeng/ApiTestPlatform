"""由同一份快照渲染待确认卡及点击后的终态卡。"""

from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import LogPullPreview
from modules.ticket.util.feishu_log_pull_util import split_days

EXPIRE_MINUTES = 10


def build_log_pull_card(preview: LogPullPreview, pending_id: int, result: str = "") -> dict:
    """只把申请 ID 和动作发给按钮，不采信客户端传入的执行参数。"""
    target = preview.target
    days = split_days(preview.begin, preview.end)
    lines = [
        f"工单　{preview.ticket_no or '未关联（独立拉取）'}",
        f"环境　{target.environment_label}（{target.environment}）",
        f"商家　{target.vendor_name}（{target.vendor}）",
        f"门店　{target.store_name or '未命名'}（按 {'org_no' if target.by_org else 'sap_org_no'} 匹配）",
        f"sap_org_no　{target.sap_org_no or '未配置'}　　org_no　{target.org_no}",
        f"机台　{preview.pos_no}（仅校验编号格式）",
        f"POS 日志　共 {len(days)} 个任务",
        *(f"{start:%Y-%m-%d %H:%M:%S} 至 {end:%H:%M:%S}" for start, end in days),
        "拉完继续分析　" + (f"是（{preview.agent or preview.provider}）" if preview.resume else "否"),
        "补全来源　" + ("、".join(preview.supplemented) or "参数均来自本次消息"),
        result or f"请核对以上全部信息。仅发起人可操作，{EXPIRE_MINUTES} 分钟内有效。",
    ]
    elements = [{"tag": "div", "text": {"tag": "plain_text", "content": "\n".join(lines)}}]
    if not result:
        for op, label, style in (("confirm", "确认拉取", "primary"), ("cancel", "取消", "default")):
            elements.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": label},
                    "type": style,
                    "behaviors": [
                        {
                            "type": "callback",
                            "value": {
                                "cardAction": "log_pull",
                                "pendingId": str(pending_id),
                                "op": op,
                            },
                        }
                    ],
                }
            )
    return {
        "schema": "2.0",
        "config": {"wide_screen_mode": True, "update_multi": True},
        "header": {
            "title": {"tag": "plain_text", "content": "日志拉取申请" if result else "请确认日志拉取参数"},
            "template": "grey" if result else "blue",
        },
        "body": {"direction": "vertical", "elements": elements},
    }
