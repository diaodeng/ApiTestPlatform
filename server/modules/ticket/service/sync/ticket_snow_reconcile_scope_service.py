"""基于客户工单状态的 SN 常规对账候选范围。"""

import re
from typing import Any

from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget, cell_text
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_customer_status_writeback_service import TicketCustomerStatusWritebackService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.util.ticket_bitable_writeback_util import resolve_ticket_bitable_writeback_runtime_config
from modules.ticket.util.ticket_service_now_query_util import ServiceNowQueryUtil
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from utils.log_util import logger


class TicketSnowReconcileScopeService:
    """只读查询两侧现有待处理单号，候选并集由对账服务合并。"""

    PAGE_SIZE = 200
    MAX_PAGES = 200

    @staticmethod
    def required_statuses(pull: dict[str, Any]) -> frozenset[str] | None:
        """外部状态模式使用同一待处理名单；旧版内部映射模式保持原候选策略。"""
        if pull.get("handlingMode") != "external":
            return None
        required = frozenset(
            str(value).strip().casefold() for value in pull.get("requiredExternalStatuses") or [] if str(value).strip()
        )
        resolved = {
            str(value).strip().casefold() for value in pull.get("resolvedExternalStatuses") or [] if str(value).strip()
        }
        # 两个名单的交集本就无法作出可靠处理判定，禁止将歧义名单视为有效候选范围。
        if required & resolved:
            raise ValueError("SN 需要处理状态与无需处理状态配置存在冲突")
        return required

    @classmethod
    async def read_bitable_pending(cls, config: dict[str, Any], required: frozenset[str]) -> frozenset[str]:
        """按已配置客户状态列服务端过滤，只读工单号与客户状态，后缀仅用于候选匹配。"""
        pull = config.get("snowPull") or {}
        wb = pull.get("bitableWriteback") or {}
        mapping = TicketCustomerStatusWritebackService.customer_mapping(pull)
        if not wb.get("enabled") or not mapping or not required:
            logger.info("SN 对账表格候选跳过: 客户状态回写未配置或待处理名单为空")
            return frozenset()
        lookup = wb.get("lookup") or {}
        if str(lookup.get("ticketField") or "ticket_no") == "ticket_no":
            number_field = str(lookup.get("bitableField") or "工单编号").strip()
        else:
            number_field = next(
                (
                    str(item.get("bitableField") or "").strip()
                    for item in wb.get("fieldMappings") or []
                    if item.get("ticketField") == "ticket_no"
                ),
                "",
            )
        status_field = str(mapping.get("bitableField") or "").strip()
        if not number_field or not status_field:
            raise ValueError("SN 对账缺少表格工单号或客户状态列映射")

        # valueMap 与客户状态回写使用相同口径，兼容表格现存未映射的旧状态文本。
        source_values = [
            str(value).strip()
            for value in pull.get("requiredExternalStatuses") or []
            if str(value).strip().casefold() in required
        ]
        value_map = mapping.get("valueMap") or {}
        values = set(source_values) | {
            str(value).strip()
            for key, value in value_map.items()
            if str(key).strip().casefold() in required and str(value or "").strip()
        }
        async with BitableRecordService(
            BitableTarget.from_config(resolve_ticket_bitable_writeback_runtime_config(config, wb))
        ) as service:
            metadata = await service.list_fields()
            status_meta = next((item for item in metadata if item.get("field_name") == status_field), None)
            if status_meta is None or str(status_meta.get("type")) not in {"1", "3"}:
                raise ValueError("SN 对账客户状态列不存在或类型不支持")
            if str(status_meta.get("type")) == "3":
                wanted = {value.casefold() for value in values}
                # 飞书单选过滤要求真实选项名称（含大小写）；不存在的选项不能提交搜索条件。
                values = {
                    str(item.get("name") or "").strip()
                    for item in (status_meta.get("property") or {}).get("options") or []
                    if str(item.get("name") or "").strip().casefold() in wanted
                }
            rows = await service.search_records(status_field, sorted(values), field_names=[number_field, status_field])
        ticket_nos = set()
        for row in rows:
            number = cell_text(row.fields.get(number_field)).strip().upper()
            match = re.match(r"^(INC\d+|SCTASK\d+)", number)
            if match:
                ticket_nos.add(match.group())
        logger.info(f"SN 对账表格待处理范围: rows={len(rows)}, tickets={len(ticket_nos)}")
        return frozenset(ticket_nos)

    @classmethod
    def read_remote_pending(
        cls,
        *,
        table: str,
        prefix: str,
        table_config: dict[str, Any],
        required: frozenset[str],
        instance_url: str,
        headers: dict[str, str],
    ) -> frozenset[str]:
        """无更新时间窗读取 SN 当前业务范围；仅投影编号和外部状态，完整验证分页。"""
        if not required:
            return frozenset()
        result: set[str] = set()
        for query in ServiceNowQueryUtil.build_business_queries(table_config):
            seen: set[str] = set()
            offset = 0
            for _ in range(cls.MAX_PAGES):
                rows, more = ServiceNowTableApiUtil.request_list(
                    instance_url=instance_url,
                    table=table,
                    query=f"{query}^ORDERBYsys_id",
                    page_size=cls.PAGE_SIZE,
                    offset=offset,
                    headers=headers,
                    fields="number,state",
                    display_value=True,
                )
                for row in rows:
                    number = TicketExternalFactsService.text(row.get("number"))
                    state = TicketExternalFactsService.text(row.get("state"))
                    if not re.fullmatch(rf"{prefix}\d+", number) or not state or number in seen:
                        raise ValueError(f"SN 对账业务范围响应缺少有效编号或状态、编号重复: table={table}")
                    seen.add(number)
                    if state.casefold() in required:
                        result.add(number)
                if not more:
                    break
                if not rows:
                    raise ValueError(f"SN 对账业务范围分页不完整: table={table}")
                offset += len(rows)
            else:
                raise ValueError(f"SN 对账业务范围超出分页上限: table={table}")
        logger.info(f"SN 对账远端待处理范围: table={table}, tickets={len(result)}")
        return frozenset(result)
