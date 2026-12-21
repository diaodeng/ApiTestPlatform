"""对账编号与外部终态判定，保留原始工单号和前导零。"""

import re


def base_number(number: str) -> str:
    """只移除数字之后连续的 ASCII 字母，不截断其它人工备注。"""
    return re.sub(r"(?<=[0-9])[A-Za-z]+$", "", number)


def valid_number(number: str, sg: bool) -> bool:
    """严格区分两个外部系统的工单编号。"""
    return bool(re.fullmatch(r"[0-9]+[A-Za-z]*" if sg else r"(?:INC|SCTASK)[0-9]+[A-Za-z]*", number))


def terminal_states(pull: dict) -> frozenset[str]:
    """外部终态按来源配置，空值和未知状态仍需查验。"""
    return frozenset(
        {
            "transfered",
            *(str(v).strip().casefold() for v in pull.get("resolvedExternalStatuses") or [] if str(v).strip()),
        }
    )
