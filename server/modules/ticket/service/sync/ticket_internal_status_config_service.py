"""内部状态策略配置与旧规则的无写入迁移。"""

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from modules.ticket.service.sync.ticket_sync_condition_evaluator import validate_ticket_condition_syntax
from modules.ticket.util.sync_util import SyncUtil


class StatusRule(BaseModel):
    """同优先级保持配置顺序，条件沿用工单表达式引擎。"""

    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    priority: int = Field(default=100, ge=0, le=99999)
    source: Literal["both", "snow_pull", "sg_pull"] = "both"
    event: Literal[
        "create",
        "empty",
        "reentry",
        "transfer",
        "resolved",
        "closed",
        "external",
        "customer",
        "assigned",
        "group",
        "enter",
    ] = "reentry"
    condition: str = ""
    action: Literal["set", "keep", "map"] = "set"
    target: str = "handle_one"
    migrated: Literal["", "snow", "assignment"] = ""

    @model_validator(mode="after")
    def validate_rule(self):
        """禁止拼错动作、空的状态编码和无条件持续覆盖。"""
        try:
            validate_ticket_condition_syntax(self.condition)
        except SyntaxError as exc:
            raise ValueError(f"状态规则 {self.name} 语法错误: {exc}") from exc
        if self.action == "set":
            check_code(self.target)
        return self


def check_code(code: str) -> str:
    """只接收状态编码，支持用户扩展编码。"""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,49}", code):
        raise ValueError("内部状态请填写有效状态编码")
    return code


Mode = Literal["event_driven", "initialize_only", "follow_external"]


class InternalStatusPolicy(BaseModel):
    """两个来源各选同步模式，共用规则集。"""

    model_config = ConfigDict(str_strip_whitespace=True)
    snow_pull: Mode = "event_driven"
    sg_pull: Mode = "event_driven"
    initialMode: Literal["map", "fixed"] = "map"
    defaultStatus: str = "handle_one"
    reentryEnabled: bool = True
    reentryStatus: str = "handle_one"
    rules: list[StatusRule] = Field(default_factory=list)

    @field_validator("defaultStatus", "reentryStatus")
    @classmethod
    def valid_code(cls, value: str) -> str:
        """校验初始化与回流默认编码。"""
        return check_code(value)


def normalize_status_policy(config: dict) -> dict:
    """旧配置仅转换一次。已有新策略（包括用户删除了全部规则）时不再恢复旧规则。"""
    if config.get("internalStatusPolicy") is not None:
        return InternalStatusPolicy.model_validate(config["internalStatusPolicy"]).model_dump()
    policy = InternalStatusPolicy()
    sn = (config.get("snowPull") or {}).get("statusEvents") or {}
    if sn:
        tables = sn.get("tables") or ["incident", "sc_task"]
        excluded = [str(k).strip().casefold() for k in sn.get("excludeStates") or ["Resolved", "Closed", "Canceled"]]
        parts = [
            f"source_table in {json.dumps(tables, ensure_ascii=False)}",
            "external_group_in_scope == True",
            "external_assigned_to_empty == True",
            "external_state_is_terminal == False",
            f"externalStatusLower not in {json.dumps(excluded, ensure_ascii=False)}",
        ]
        keywords = [str(k).strip() for k in sn.get("groupNameKeywords") or [] if str(k).strip()]
        if keywords:
            parts.append(
                "("
                + " or ".join(
                    f"contains(external_assignment_group, {json.dumps(k, ensure_ascii=False)})" for k in keywords
                )
                + ")"
            )
        policy.rules.append(
            StatusRule(
                name="SN · 1",
                source="snow_pull",
                priority=10,
                event="enter",
                migrated="snow",
                enabled=SyncUtil.to_bool(sn.get("enabled"), False),
                condition=" and ".join(parts),
                target=sn.get("status") or "handle_one",
            )
        )
    assignments = config.get("ticketAssignments") or {}
    for index, rule in enumerate(assignments.get("rules") or [], 1):
        if isinstance(rule, dict) and str(rule.get("status") or "").strip():
            policy.rules.append(
                StatusRule(
                    name=rule.get("name") or f"#{index}",
                    priority=20 + index,
                    event="enter",
                    migrated="assignment",
                    enabled=SyncUtil.to_bool(assignments.get("enabled"), False),
                    target=rule["status"],
                    condition=rule.get("condition") or "",
                )
            )
    return policy.model_dump()
