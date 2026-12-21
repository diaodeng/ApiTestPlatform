"""SN/SG 共享的表格候选读取与仅表格工单的客户状态回写。"""

import asyncio
from dataclasses import dataclass

from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget, cell_text
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_customer_status_writeback_service import TicketCustomerStatusWritebackService
from modules.ticket.service.sync.ticket_pull_rotation_service import TicketPullRotationService
from modules.ticket.util.ticket_bitable_writeback_util import resolve_ticket_bitable_writeback_runtime_config
from modules.ticket.util.ticket_reconcile_number_util import base_number, terminal_states, valid_number
from utils.log_util import logger


@dataclass
class SheetNumber:
    """仅表格候选，按原始编号轮转。"""

    ticket_no: str


@dataclass(frozen=True)
class SheetStatus:
    """表格记录的临时回写快照，批内序号仅用于关联回执，不入库。"""

    ticket_id: int
    ticket_no: str
    extra_data: dict


class TicketExternalReconcileSheetService:
    """以外部查验结果为唯一写入来源，表格只提供候选。"""

    @staticmethod
    def select_batch(numbers: list[str], rotation: dict, limit: int, local_count: int) -> list[SheetNumber]:
        """共享单轮上限。两侧均有积压时为表格预留配额，限额为一时按缓存交替。"""
        if not numbers:
            return []
        quota = max(1, limit // 5, limit - local_count)
        if limit == 1 and local_count:
            # 交替轮转数据库和表格，数据库位置由上次核验时间决定。
            slots = TicketPullRotationService.select(
                [SheetNumber("sheet"), SheetNumber("db")],
                {**rotation, "sheetScope": rotation["sheetScope"] + "_slot"},
                1,
            )
            TicketPullRotationService.advance({**rotation, "sheetScope": rotation["sheetScope"] + "_slot"}, slots)
            if slots[0].ticket_no == "db":
                return []
        return TicketPullRotationService.select([SheetNumber(n) for n in numbers], rotation, quota)

    @staticmethod
    async def read_pending(config: dict, *, sg: bool) -> frozenset[str]:
        """扫描编号非空行，按终态排除，保留同组原始编号以便精确定位。"""
        pull = config["sgPull" if sg else "snowPull"]
        wb = pull.get("bitableWriteback") or {}
        mapping = TicketCustomerStatusWritebackService.customer_mapping(pull)
        lookup = wb.get("lookup") or {}
        if (
            not wb.get("enabled")
            or not mapping
            or lookup.get("ticketField", "ticket_no") != "ticket_no"
            or lookup.get("mode", "field_match") != "field_match"
        ):
            logger.info(f"外部对账跳过表格候选: sg={sg}, 未启用客户状态按号回写")
            return frozenset()
        number = lookup.get("bitableField") or "工单编号"
        status = mapping.get("bitableField")
        target = BitableTarget.from_config(resolve_ticket_bitable_writeback_runtime_config(config, wb))
        async with BitableRecordService(target) as service:
            fields = {item["field_name"]: item for item in await service.list_fields()}
            if number not in fields or str(fields.get(status, {}).get("type")) not in {"1", "3"}:
                raise ValueError("对账表格编号或客户状态字段配置无效")
            rows = await service.search_records(number, [], field_names=[number, status], nonempty=True)
        terminal = terminal_states(pull)
        mapped = {
            str(v).strip().casefold()
            for k, v in (mapping.get("valueMap") or {}).items()
            if k.strip().casefold() in terminal and str(v or "").strip()
        }
        numbers, active = set(), set()
        for row in rows:
            raw = cell_text(row.fields.get(number)).strip()
            if valid_number(raw, sg):
                numbers.add(raw)
                if cell_text(row.fields.get(status)).strip().casefold() not in terminal | mapped:
                    active.add(base_number(raw))
        pending = frozenset(n for n in numbers if base_number(n) in active)
        logger.info(f"外部对账表格范围: sg={sg}, rows={len(rows)}, pending={len(pending)}")
        return pending

    @staticmethod
    def write_confirmed(config: dict, states: dict[str, str], *, sg: bool) -> int:
        """只回写已确认的客户状态，不创建工单或触发内部流程。"""
        tickets = [
            SheetStatus(i, n, {"external_field_mapping": {"customerExternalStatus": value}})
            for i, (n, value) in enumerate(states.items(), 1)
            if value
        ]
        if not tickets:
            return 0
        results = asyncio.run(
            TicketCustomerStatusWritebackService.write_batch_async(
                config=config, tickets=tickets, scene="sg_pull" if sg else "snow_pull"
            )
        )
        failed = 0
        for ticket in tickets:
            result = results.get(ticket.ticket_id)
            if not result or result.failed:
                failed += 1
                logger.warning(
                    f"仅表格工单回写失败: no={ticket.ticket_no}, reason={result.reason if result else 'no_result'}"
                )
        return failed
