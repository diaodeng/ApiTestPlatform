# pos_info_format.py
"""POS 启动提示统一格式化工具。

只做无副作用的纯文本拼装：本地/服务端两侧信息面板行、差异明细行。
弹窗文案与运行日志共用，保证两处口径一致。
"""
from model.config import PosParamsModel

# 参与一致性比对的字段与展示名（顺序即展示顺序）。
# 与 PosStartContext.is_mismatch 的比对字段保持一致，新增字段两处同步。
_COMPARE_FIELDS: tuple[tuple[str, str], ...] = (
    ("venderNo", "商家"),
    ("orgNo", "门店"),
    ("sapOrgNo", "门店SAP"),
    ("posId", "POS"),
    ("posType", "类型"),
    ("posGroupNo", "机台组"),
)

# POS 类型枚举展示名。
_POS_TYPE_NAMES = {"1": "POS", "2": "SCO", "4": "Combined"}


def pos_type_display(pos_type) -> str:
    """POS 类型编码转展示名，未知编码原样展示。"""
    text = str(pos_type or "").strip()
    return _POS_TYPE_NAMES.get(text, text or "-")


def format_pos_params_line(prefix: str, params: PosParamsModel | None, env: str = "") -> str:
    """
    拼一侧（本地或服务端）参数面板行。

    :param prefix: 行首标识，如"本地"/"服务端"
    :param params: POS 参数模型，None 时输出"无"
    :param env: 环境标识（pos.ini 的 pos_env），仅本地侧使用
    :return: 单行文本，字段缺失用"-"占位
    """
    if not params:
        suffix = f" 环境:{env or '-'}" if env else ""
        return f"[{prefix}] 无{suffix}".rstrip()
    return (
        f"[{prefix}] 环境:{env or '-'} 商家:{params.venderNo or '-'} "
        f"门店:{params.orgNo or '-'}(sap:{params.sapOrgNo or '-'}) "
        f"POS:{params.posId or '-'} 类型:{pos_type_display(params.posType)} "
        f"机台组:{params.posGroupNo or '-'}"
    )


def format_diff_lines(local_params: PosParamsModel | None, remote_params: PosParamsModel | None) -> str:
    """
    拼两侧参数差异明细（多行）。

    :return: 有差异时返回"差异:字段A: x→y；字段B: x→y"文本，无差异或参数缺失返回空串
    """
    if not local_params or not remote_params:
        return ""
    diffs = []
    for field, label in _COMPARE_FIELDS:
        local_value = str(getattr(local_params, field, "") or "")
        remote_value = str(getattr(remote_params, field, "") or "")
        if local_value != remote_value:
            local_show = local_value or "-"
            remote_show = remote_value or "-"
            # 类型字段转展示名，便于阅读
            if field == "posType":
                local_show = pos_type_display(local_value)
                remote_show = pos_type_display(remote_value)
            diffs.append(f"{label}: {local_show}→{remote_show}")
    return f"差异: {'；'.join(diffs)}" if diffs else ""
