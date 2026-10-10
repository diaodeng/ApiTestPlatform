"""工单同步元数据纯维护工具。

`mark_automation_step` 原属 TicketSyncAutomationService，2026-10-07 日志拉取失败
收敛链路（service/log_pull 域）需要复用它；而 sync 域自动化服务在模块级依赖
log_pull 服务（自动化触发拉取），log_pull 反向导入会形成循环依赖。
该方法是对同步元数据 dict 的纯变更、无数据库与外部网络副作用，按依赖方向下沉到 util。
"""
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from typing import Any

from modules.ticket.util.sync_util import SyncUtil


class SyncStateUtil:
    """工单同步元数据（extra_data.external_sync.sync_state）的纯函数维护工具。"""

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        """
        递归转换自动化审计值，确保 JSON 扩展字段不包含 ORM 或时间对象。

        :param value: 任意输入值。
        :return: 可 JSON 序列化的等价值。
        """
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if hasattr(value, "to_payload"):
            return SyncStateUtil._json_safe_value(value.to_payload())
        if hasattr(value, "model_dump"):
            return SyncStateUtil._json_safe_value(value.model_dump(mode="json"))
        if is_dataclass(value):
            return SyncStateUtil._json_safe_value(asdict(value))
        if isinstance(value, dict):
            return {str(key): SyncStateUtil._json_safe_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [SyncStateUtil._json_safe_value(item) for item in value]
        return value

    @classmethod
    def mark_automation_step(
        cls,
        meta: dict[str, Any],
        *,
        step: str,
        status: str,
        detail: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """
        更新同步自动化步骤状态。

        语义与原 TicketSyncAutomationService.mark_automation_step 完全一致：
        保留步骤既有字段、刷新 status/updated_at/detail/error，并按被标记步骤
        与全部步骤状态收敛 automation.status（failed/running/completed）。

        :param meta: 同步元数据。
        :param step: 步骤名称。
        :param status: 步骤状态。
        :param detail: 步骤详情。
        :param error: 错误信息。
        :return: 更新后的同步元数据。
        """
        sync_state = meta.get("sync_state") if isinstance(meta.get("sync_state"), dict) else {}
        automation = sync_state.get("automation") if isinstance(sync_state.get("automation"), dict) else {}
        steps = automation.get("steps") if isinstance(automation.get("steps"), dict) else {}
        previous = steps.get(step) if isinstance(steps.get(step), dict) else {}
        steps[step] = {
            **previous,
            "status": status,
            "updated_at": SyncUtil.now_iso(),
            "detail": cls._json_safe_value(detail),
            "error": error,
        }
        automation["steps"] = steps
        automation["current_step"] = step
        if error:
            automation["last_error"] = error
        if status == "failed":
            automation["status"] = "failed"
        elif any((item or {}).get("status") in {"queued", "running", "submitted"} for item in steps.values()):
            automation["status"] = "running"
        else:
            automation["status"] = "completed"
        sync_state["automation"] = automation
        meta["sync_state"] = sync_state
        return meta
