"""ServiceNow 编码查询纯工具，供工单拉取与独立候选扫描共享。"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from modules.ticket.util.sync_util import SyncUtil


class ServiceNowQueryUtil:
    """只处理查询与时间窗口，不包含业务状态、分组或网络访问规则。"""

    @classmethod
    def build_queries(cls, pull_config: dict, table_config: dict) -> list[str]:
        """保留拉取链路既有的窗口倍数、UTC 时间和排序覆盖语义。"""
        overrides = cls._read_overrides(table_config)
        window_start = cls.resolve_window_start(pull_config)
        window_clause = f"sys_updated_on>={window_start.strftime('%Y-%m-%d %H:%M:%S')}"
        if not overrides:
            return [f"{window_clause}^ORDERBYDESCsys_updated_on"]
        if not SyncUtil.to_bool(pull_config.get("overrideApplyWindow"), True):
            return overrides
        result: list[str] = []
        for item in overrides:
            # 与旧拉取行为一致：首个排序段之后的内容由统一排序替代。
            base = item.split("^ORDERBY", 1)[0]
            result.append(f"{base}^{window_clause}^ORDERBYDESCsys_updated_on")
        return result

    @classmethod
    def build_business_queries(cls, table_config: dict) -> list[str]:
        """提取显式业务条件，仅移除独立 AND 更新时间项；歧义查询拒绝执行。

        queryOverride 必须提供非空字符串或列表。排序不参与候选范围；遇到与
        OR/NQ 混用的更新时间条件拒绝处理，避免移除后改变查询布尔语义。
        允许分组 OR 链与独立 AND 时间项共存；时间项参与 OR 时拒绝移除。
        分组、处理人、状态等业务条件保持配置原意，不推断或扩展业务范围。
        """
        overrides = cls._read_overrides(table_config)
        if not overrides:
            raise ValueError("ServiceNow 业务范围必须配置非空 queryOverride")
        queries: list[str] = []
        for query in overrides:
            clauses = [part for part in query.split("^") if part]
            conditions = [part for part in clauses if not part.startswith(("ORDERBY", "GROUPBY"))]
            has_time = any(cls._is_update_time_clause(part) for part in conditions)
            if has_time and any(part.startswith("NQ") for part in conditions):
                raise ValueError("ServiceNow 更新时间条件不能与 NQ 混用，请配置独立业务范围")
            business: list[str] = []
            for index, clause in enumerate(conditions):
                if cls._is_update_time_clause(clause):
                    if clause.startswith("OR") or (
                        index + 1 < len(conditions) and conditions[index + 1].startswith("OR")
                    ):
                        raise ValueError("ServiceNow 更新时间条件不能参与 OR 分支，请配置独立业务范围")
                    continue
                business.append(clause)
            if not business:
                raise ValueError("ServiceNow queryOverride 去除时间与排序后必须保留业务范围")
            queries.append("^".join(business))
        return queries

    @staticmethod
    def _is_update_time_clause(clause: str) -> bool:
        """识别完整字段名后的时间操作符，包含 ServiceNow RELATIVE 表达式。"""
        # 分支前缀仅用于识别并拒绝，绝不尝试改写分支内部表达式。
        plain = re.sub(r"^(?:OR|NQ)", "", clause)
        return bool(re.match(r"^sys_updated_on(?:[!<>=]|RELATIVE|NOTON|ON|BETWEEN)", plain))

    @staticmethod
    def _read_overrides(table_config: dict) -> list[str]:
        """按既有规则读取单条或多条查询，忽略空白行。"""
        raw_override = table_config.get("queryOverride")
        values = raw_override if isinstance(raw_override, list) else [raw_override]
        return [str(item or "").strip() for item in values if str(item or "").strip()]

    @staticmethod
    def resolve_window_start(pull_config: dict[str, Any]) -> datetime:
        """计算当前 UTC 时间减窗口分钟数乘重叠倍数，返回无时区 UTC 时间。"""
        window_minutes = int(pull_config.get("windowMinutes") or 30)
        multiplier = int(pull_config.get("windowOverlapMultiplier") or 3)
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        return now_utc - timedelta(minutes=window_minutes * multiplier)
