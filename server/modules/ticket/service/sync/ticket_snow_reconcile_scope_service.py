"""基于客户工单状态的 SN 常规对账候选范围。"""

import re
from typing import Any

from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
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
                    if not re.fullmatch(rf"{prefix}[0-9]+[A-Za-z]*", number) or not state or number in seen:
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
