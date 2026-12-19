"""多维表格回写运行时配置合并与工单字段读取的纯工具。"""

from datetime import datetime
from typing import Any


def resolve_ticket_bitable_writeback_runtime_config(
    config: dict[str, Any], writeback: dict[str, Any]
) -> dict[str, str]:
    """按独立回写配置、公共配置、飞书凭证的优先级合并运行时配置。

    参数：
        config: 完整同步配置。
        writeback: 当前业务的 bitableWriteback 配置段。

    返回：
        可直接构造 BitableTarget 的平铺运行时配置。
    """
    if not isinstance(config, dict):
        config = {}
    if not isinstance(writeback, dict):
        writeback = {}
    feishu_auth = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
    bitable_common = config.get("bitableCommon") if isinstance(config.get("bitableCommon"), dict) else {}
    runtime: dict[str, str] = {
        "appToken": str(writeback.get("appToken") or "").strip(),
        "tableId": str(writeback.get("tableId") or "").strip(),
    }
    for key in ("appToken", "tableId"):
        if not runtime[key]:
            runtime[key] = str(bitable_common.get(key) or "").strip()
    for key in ("appId", "appSecret"):
        runtime[key] = str(writeback.get(key) or "").strip()
        if not runtime[key]:
            runtime[key] = str(bitable_common.get(key) or "").strip()
        if not runtime[key]:
            runtime[key] = str(feishu_auth.get(key) or "").strip()
    return runtime


def read_ticket_field_value(ticket: Any, field_name: str) -> Any:
    """读内部工单字段值：ORM 列名 → extra_data 顶层键 → external_field_mapping 嵌套键 → external_sync 嵌套键。

    第三层回退依据：SN/SG 拉取把 currentAssigneeEmail/firstLineAssigneeEmail 等映射快照
    统一存在 external_field_mapping 嵌套层，回写/附件链路按该键取值必须穿透嵌套层。
    第四层回退依据（2026-12-19）：SN/SG 拉取的来源标识落在外部同步元数据
    `extra_data.external_sync.sourceSystem`（snow_pull/sg_pull），工单来源列回写按该键取值
    需穿透 external_sync 嵌套层；放在最后保证业务快照键优先、不被元数据同名键遮蔽。
    """
    field_name = str(field_name or "").strip()
    if not field_name:
        return None
    if hasattr(ticket, field_name):
        return getattr(ticket, field_name)
    extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
    if field_name in extra_data:
        return extra_data.get(field_name)
    external_mapping = extra_data.get("external_field_mapping")
    if isinstance(external_mapping, dict) and field_name in external_mapping:
        return external_mapping.get(field_name)
    external_sync = extra_data.get("external_sync")
    if isinstance(external_sync, dict) and field_name in external_sync:
        return external_sync.get(field_name)
    return None


def read_ticket_field_text(ticket: Any, field_name: str) -> str:
    """读内部工单字段值的文本形态（datetime 转标准文本，其余 strip）。"""
    value = read_ticket_field_value(ticket, field_name)
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


__all__ = [
    "read_ticket_field_text",
    "read_ticket_field_value",
    "resolve_ticket_bitable_writeback_runtime_config",
]
