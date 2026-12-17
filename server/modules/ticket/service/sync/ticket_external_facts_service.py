"""外部事实归一化与客户状态派生，保持内部人员和外部快照隔离。"""
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ExternalTicketFacts:
    """本轮明确观察到的外部事实；None 表示来源没有返回，不能当作空值。"""

    source_system: str
    source_table: str
    status_text: str
    assignment_group: str
    assigned_to: str | None
    group_in_scope: bool | None
    terminal: bool
    state_code: str

    def condition_fields(self) -> dict[str, Any]:
        """生成规则引擎的标准条件字段。"""
        return {
            "source_system": self.source_system,
            "source_table": self.source_table,
            "external_status_text": self.status_text,
            "external_assignment_group": self.assignment_group,
            "external_assigned_to": self.assigned_to,
            "external_assigned_to_empty": self.assigned_to == "" if self.assigned_to is not None else None,
            "external_group_in_scope": self.group_in_scope,
            "external_state_is_terminal": self.terminal,
            "external_state_code": self.state_code,
        }


class TicketExternalFactsService:
    """只处理来源事实，不查询数据库、不改内部人员。"""

    @staticmethod
    def text(value: Any) -> str:
        """提取引用字段显示值，明确空显示值不得回退为旧引用 ID。"""
        if isinstance(value, dict):
            value = value.get("display_value", value.get("value", ""))
        return str(value if value is not None else "").strip()

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any], source: str = "") -> ExternalTicketFacts:
        """从标准快照还原事实；终态按表区分并兼容 SN 显示值及代码。"""
        table = cls.text(mapping.get("snowTable"))
        status = cls.text(mapping.get("ticketStatus"))
        terminal_values = {"resolved", "closed", "canceled", "cancelled"}
        if table == "sc_task":
            terminal_values = {
                "complete",
                "closed complete",
                "closed incomplete",
                "closed skipped",
                "closed cancelled",
                "closed canceled",
            }
        return ExternalTicketFacts(
            source_system=source,
            source_table=table,
            status_text=status,
            assignment_group=cls.text(mapping.get("externalAssignmentGroup", mapping.get("internalOwner"))),
            assigned_to=cls.text(mapping["externalAssignedTo"]) if "externalAssignedTo" in mapping else None,
            group_in_scope=(
                mapping.get("externalGroupInScope")
                if isinstance(mapping.get("externalGroupInScope"), bool)
                else None
            ),
            terminal=(
                status.casefold() in terminal_values
                or str(mapping.get("externalStateCode") or "").strip() in terminal_values
            ),
            state_code=cls.text(mapping.get("externalStateCode")),
        )

    @classmethod
    def refresh_customer_status(cls, mapping: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
        """对确认转出范围的非终态 incident/sc_task 派生 transfered，未知范围保留上次值。

        实现过程：
        1. incident 与 sc_task 都参与派生（2026-12-17 放开：服务单转组同样对客户表现为 transfered）；
        2. 终态判定由 from_mapping 按表区分：incident 用 Resolved/Closed/Canceled 等标准终态，
           sc_task 用 Complete/Closed Complete/Closed Incomplete 等服务单终态；
        3. 范围未知（None）时保留上次客户状态，查无记录侧由调用方保证不传入伪造范围。
        """
        result = dict(mapping)
        facts = cls.from_mapping(mapping)
        if facts.source_table in ("incident", "sc_task") and not facts.terminal:
            if facts.group_in_scope is False:
                result["customerExternalStatus"] = "transfered"
                return result
            if facts.group_in_scope is None and previous and "customerExternalStatus" in previous:
                result["customerExternalStatus"] = previous["customerExternalStatus"]
                return result
        result["customerExternalStatus"] = facts.status_text
        return result
