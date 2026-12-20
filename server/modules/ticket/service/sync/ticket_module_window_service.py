"""模块回填专用的飞书增量读取。"""
from collections.abc import Iterator
from time import time_ns
from typing import Any

from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketModuleWindowService:
    """按飞书最后更新时间倒序读取，固定本轮边界，禁止失败时回退全表。"""

    @staticmethod
    def iter_recent(
        runtime: dict[str, Any], *, ticket_field: str, module_field: str,
        minutes: int, batch_size: int, updated_field: str = "",
    ) -> Iterator[dict[str, Any]]:
        """自动识别最后更新时间列，服务端粗筛后按毫秒精确截取闭区间。"""
        if not 1 <= minutes <= 10080 or not 1 <= batch_size <= 100:
            raise ValueError("回看分钟应为 1~10080，批大小应为 1~100")
        end_ms = time_ns() // 1_000_000
        start_ms = end_ms - minutes * 60_000
        fields = TicketSyncNotifyService.query_bitable_fields(runtime)
        names = [
            field["field_name"] for field in fields
            if str(field.get("type")) == "1002" and field.get("field_name")
        ]
        if not updated_field and len(names) == 1:
            updated_field = names[0]
        if updated_field not in names:
            raise ValueError("请在飞书添加最后更新时间列，多列时用 updatedAtField 指定具体列名")
        # ExactDate 可能按文档时区截到自然日。包含起点当天及之后日期，跨日也不丢起点。
        condition = {"field_name": updated_field, "value": ["ExactDate", str(start_ms)]}
        config = {
            **runtime, "pageSize": batch_size,
            "filterFormula": {
                "conjunction": "or",
                "conditions": [{**condition, "operator": op} for op in ("is", "isGreater")],
            },
        }
        logger.info(f"模块增量回填窗口: startMs={start_ms} endMs={end_ms} batchSize={batch_size}")
        previous = None
        for record in TicketSyncNotifyService.iter_bitable_records(
            config, field_names=[ticket_field, module_field, updated_field],
            descending_field=updated_field, hydrate_urls=False,
        ):
            raw = (record.get("fields") or {}).get(updated_field)
            if not str(raw).isdigit() or len(str(raw)) != 13:
                raise ValueError("飞书最后更新时间不是毫秒时间戳，停止本轮回填")
            modified = int(raw)
            if previous is not None and modified > previous:
                raise ValueError("飞书最后更新时间未按倒序返回，停止本轮回填")
            previous = modified
            if modified < start_ms:
                break
            if modified <= end_ms:
                yield record
