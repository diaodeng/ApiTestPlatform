"""最终内部人员身份的纯读取与一致性校验，不读取外部人员快照。"""

from dataclasses import dataclass
from typing import Any

# 角色和字段名共享同一入口，通知与圈人规则不再各自猜测外部邮箱来源。
ROLE_COLUMNS = {
    "currentAssignee": ("current_assignee_id", "current_assignee_name"),
    "firstLine": ("first_line_assignee_id", "first_line_assignee_name"),
    "internalOwner": ("internal_owner_id", "internal_owner_name"),
}
ROLE_ALIASES = {
    "assignee": "currentAssignee",
    "currentassignee": "currentAssignee",
    "current_assignee": "currentAssignee",
    "ticketassignee": "currentAssignee",
    "first_line": "firstLine",
    "firstline": "firstLine",
    "first_line_assignee": "firstLine",
    "firstlineassignee": "firstLine",
    "internal_owner": "internalOwner",
    "internalowner": "internalOwner",
}
for _role, (_id_column, _name_column) in ROLE_COLUMNS.items():
    for _field in (_id_column, _name_column, _name_column.replace("_name", "_email")):
        ROLE_ALIASES[_field] = _role
    for _suffix in ("id", "name", "email"):
        ROLE_ALIASES[f"{_role}{_suffix}".lower()] = _role
ROLE_ALIASES.update(
    {"firstlineassigneeemail": "firstLine", "firstlineassigneename": "firstLine", "firstlineassigneeid": "firstLine"}
)


@dataclass(frozen=True)
class FinalAssignmentIdentity:
    """以当前 ORM 槽位为准的身份，邮箱仅来自完全一致的 assignment_identity。"""

    role: str
    user_id: int | None
    name: str
    email: str
    snapshot_matches: bool


def normalize_user_id(value: Any) -> int | None:
    """归一化字符串和整数用户 ID，保持 BIGINT 精度，非法 ID 不参与匹配。"""
    try:
        result = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return result if result > 0 else None


def assignment_role(value: str) -> str:
    """将通知角色或圈人字段名转换为内部角色，报告人不属于内部槽位。"""
    return ROLE_ALIASES.get(str(value or "").strip().lower(), "")


def read_final_assignment_identity(ticket: Any, role_or_field: str) -> FinalAssignmentIdentity | None:
    """验证角色的快照 ID、名称均与当前 ORM 一致后才读取邮箱，空 ID 的纯邮箱人也校验名称。"""
    role = assignment_role(role_or_field)
    if not role:
        return None
    id_column, name_column = ROLE_COLUMNS[role]
    user_id = normalize_user_id(getattr(ticket, id_column, None))
    name = str(getattr(ticket, name_column, "") or "").strip()
    extra = getattr(ticket, "extra_data", None)
    identities = extra.get("assignment_identity") if isinstance(extra, dict) else None
    snapshot = identities.get(role) if isinstance(identities, dict) else None
    snapshot_user_id = snapshot.get("userId") if isinstance(snapshot, dict) else None
    snapshot_id = normalize_user_id(snapshot_user_id)
    id_matches = snapshot_id == user_id if user_id else snapshot_user_id in (None, "")
    matches = (
        isinstance(snapshot, dict)
        and "userId" in snapshot
        and "name" in snapshot
        and id_matches
        and str(snapshot.get("name") or "").strip() == name
        and bool(name)
    )
    email = str(snapshot.get("email") or "").strip().lower() if matches else ""
    return FinalAssignmentIdentity(role, user_id, name, email, bool(matches))
