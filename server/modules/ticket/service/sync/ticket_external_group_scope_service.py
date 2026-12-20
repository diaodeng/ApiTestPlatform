"""ServiceNow queryOverride 中 assignment_group 子句的安全提取工具。"""
import re
from typing import Any

from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from utils.log_util import logger


class TicketExternalGroupScopeService:
    """只提取可验证分组条件；不将解析失败解释为范围外。"""

    _ALLOWED_GROUP = re.compile(
        r"(?:assignment_group\.nameLIKE[^\^]+|assignment_groupDYNAMIC[A-Za-z0-9_-]+)", re.IGNORECASE
    )

    @classmethod
    def extract_group_clauses(cls, query_override: Any) -> list[str]:
        """仅接受独立连续的分组 OR 链；AND 多组、NQ 和混合 OR 返回未知。"""
        rows = query_override if isinstance(query_override, list) else [query_override]
        clauses: list[str] = []
        for row in rows:
            query = str(row or "").strip()
            if not query:
                continue
            if "^NQ" in query.upper() or query.upper().startswith("NQ"):
                return []
            terms = [term for term in query.split("^") if term]
            group_indexes = [index for index, term in enumerate(terms) if "assignment_group" in term.lower()]
            if not group_indexes:
                return []
            first, last = group_indexes[0], group_indexes[-1]
            if terms[first].startswith("OR") or group_indexes != list(range(first, last + 1)):
                return []
            if last + 1 < len(terms) and terms[last + 1].startswith("OR"):
                return []
            for index in group_indexes:
                raw_term = terms[index]
                if index > first and not raw_term.startswith("OR"):
                    return []
                term = raw_term.removeprefix("OR")
                if not cls._ALLOWED_GROUP.fullmatch(term):
                    return []
                clauses.append(term)
        return list(dict.fromkeys(clauses))

    @classmethod
    def confirm_records(
        cls,
        *,
        records: list[dict[str, Any]],
        query_override: Any,
        instance_url: str,
        table: str,
        headers: dict[str, str],
    ) -> list[dict[str, Any]]:
        """分组子句分别按 sys_idIN 批量 GET 确认，任何失败保持范围未知。"""
        clauses = cls.extract_group_clauses(query_override)
        record_ids = [str(item.get("sys_id") or "").strip() for item in records]
        record_ids = list(dict.fromkeys(item for item in record_ids if re.fullmatch(r"[A-Za-z0-9_-]+", item)))
        if not clauses or not record_ids:
            return records
        matched_ids: set[str] = set()
        try:
            for clause in clauses:
                # 每个子查询都限定相同记录集合，不让 OR 影响 sys_id 范围。
                found, has_more = ServiceNowTableApiUtil.request_list(
                    instance_url=instance_url,
                    table=table,
                    query=f"sys_idIN{','.join(record_ids)}^{clause}",
                    page_size=len(record_ids),
                    offset=0,
                    headers=headers,
                    fields="sys_id",
                    display_value=False,
                )
                # Table API 的 has_more 由页满近似判断。全部目标 ID 命中时已完成查询。
                ids = [str(item.get("sys_id") or "").strip() for item in found]
                found_ids = set(ids)
                if (len(ids) != len(found_ids) or not found_ids.issubset(record_ids)
                        or (has_more and found_ids != set(record_ids))):
                    logger.warning(f"SN分组范围查询返回不完整，保留未知: table={table}")
                    return records
                matched_ids.update(found_ids)
        except Exception as exc:
            logger.warning(f"SN分组范围确认失败，保留上次判定: table={table}, error={exc}")
            return records
        return [
            {**item, "externalGroupInScope": str(item.get("sys_id") or "").strip() in matched_ids}
            if str(item.get("sys_id") or "").strip() in record_ids else item
            for item in records
        ]

    @classmethod
    def build_verification_queries(cls, sys_id: str, query_override: Any) -> list[str]:
        """为每个 OR 分组条件分别构造 sys_id AND group 子句，避免编码查询优先级歧义。"""
        record_id = str(sys_id or "").strip()
        if not record_id:
            return []
        return [
            f"sys_id={record_id}^{clause}"
            for clause in cls.extract_group_clauses(query_override)
        ]

    @classmethod
    def build_verification_query(cls, query_override: Any) -> str | None:
        """把同一 queryOverride 中所有分组条件以 OR 组合，供展示或诊断。"""
        clauses = cls.extract_group_clauses(query_override)
        if not clauses:
            return None
        return "^OR".join(clauses)
