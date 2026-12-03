"""门店候选键提取纯函数工具。

从工单的门店原文（u_site/ticketStore 快照）、报告人快照、标题描述、图片识别结构化
字段等多种来源提取"门店编码候选键"，供门店级联解析服务（ticket_store_cascade_service）
按门店配置查表仲裁。

只做无副作用的文本归一化与候选提取，不触数据库和网络。
形态谱系与命中规律见 wiki/log.md 2026-12-03 门店提取松绑分析：
- Wellcome/MO 711/San Miu 等 6 位 sap（21xxxx）：倒数第2-3-4位=3位门店号；
- 7-Eleven 系 4 位 sap（门店号3位+尾缀1位）：工单数字通常是完整 4 位 sap；
- SG 711 字母门店（3A25）、SG H&B S 系（S048）等字母编码直接精确匹配；
- 阿里云 SN 工单 u_site 为"名称+(SEHK-1449F)"形态，前导数字=完整 sap；
- 办公室/SSC 编码（SSPH/DHHK/SSID/ATHK/SS 开头）需排除，避免误命中。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 阿里云 SN 工单 u_site 中常见的办公室/SSC 编码前缀：非门店，提取候选键时直接排除。
# 命中这些前缀的括号编码/文本段不产出候选键（避免办公室位置被当成门店号查表）。
OFFICE_CODE_PREFIXES = (
    "SSPH",
    "DHHK",
    "SSID",
    "ATHK",
    "SSMY",
    "SSSG",
    "SSKH",
    "SSMO",
    "WFHK",
    "OHHK",
    "YCMO",
    "CKMO",
    "MBHK",
    "SS",
)

# 括号编码形态：（SEHK-1449F / WEHK-0476C / MNMO-0565C / SGGUA-359 等）。
_BRACKET_CODE_PATTERN = re.compile(r"\(([A-Z]{2,6}-?\d{2,4}[A-Z]?)\)")

# Store N 形态：SEHK Store 1449*2 / WEHK Store 196 / SMMO Store 023 - xxx。
_STORE_N_PATTERN = re.compile(r"(?:SEHK|WEHK|SG7E|MNHK|SMMO|SHK|MNH)\s*store\s*[#:]?\s*(\d{2,4})", re.IGNORECASE)

# 前缀编码形态：SG7E-3955 / SGGUA-359 / SG7E-3A25（数字开头字母编码）等。
_PREFIX_CODE_PATTERN = re.compile(
    r"\b(SG7E|SGGUA|MNHK|SEHK|WEHK|SMMO|SHK|SMM)[-]\s*(\d{3,4}|\d{1,2}[A-Z]\d{2}|[A-Z]\d{2,3})\b",
    re.IGNORECASE,
)

# 字母门店编码形态：3A25（SG 711 数字开头字母码）、S048（SG H&B S 系）。
# 两种子形态：字母开头+2~3位数字；1~2位数字+字母+2位数字。
_ALPHA_CODE_PATTERN = re.compile(r"\b([A-Z]\d{2,3}|\d{1,2}[A-Z]\d{2})\b")

# 办公室编码整段形态（SSPH-0002C 等）：裸数字/字母码扫描前先从文本中抹除，
# 防止办公室编号的数字段被裸数字兜底捞回误命中。
_OFFICE_CODE_SPAN_PATTERN = re.compile(
    r"\b(?:SSPH|DHHK|SSID|ATHK|SSMY|SSSG|SSKH|SSMO|WFHK|OHHK|YCMO|CKMO|MBHK)[-]?[0-9A-Z]{2,8}\b"
)

# 纯数字段提取（从任意文本），用于前导数字/裸数字 sap。
_DIGITS_PATTERN = re.compile(r"(\d+)")

# 候选键长度上下限：门店配置 sap_org_no 数字 2-6 位（prod 实测 6 位 sap=21xxxx，
# u_site 裸 6 位数字即完整 sap）；字母编码 3-4 位。
_MIN_CANDIDATE_LEN = 2
_MAX_CANDIDATE_LEN = 6


@dataclass
class StoreCandidate:
    """门店候选键：带来源标签，供级联解析按来源优先级仲裁与审计。"""

    key: str
    source: str
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """转 dict（审计落库用）。"""
        return {"key": self.key, "source": self.source, "extra": self.extra}


def _normalize_key(value: str) -> str:
    """候选键归一化：去空白、统一大写（字母编码），保留前导零。"""
    return str(value or "").strip().upper()


def _is_office_code(text: str) -> bool:
    """判断编码文本是否为办公室/SSC 编码（SSPH-0002C 等），命中则不产出候选。"""
    upper = str(text or "").upper()
    return any(upper.startswith(prefix) for prefix in OFFICE_CODE_PREFIXES)


def extract_candidates_from_store_text(store_text: str) -> list[StoreCandidate]:
    """
    从门店原文（u_site/ticketStore 快照）提取候选键。

    提取顺序（来源标签即优先级参考）：
    1. bracket_code：括号内编码的数字段（1449F→1449）与编码原文（3A25 类）；
    2. store_n：SEHK Store 1449 形态的 Store 号；
    3. prefix_code：SG7E-3955 等前缀-数字编码的数字段；
    4. leading_digits：前导数字（"0423 Mei Foo..." 形态）与裸数字 sap（1180/210062）。

    :param store_text: 门店字段原文（SN u_site 直搬值）
    :return: 去重后的候选键列表（保持提取顺序）
    """
    text = str(store_text or "").strip()
    if not text:
        return []
    # 先抹除办公室/SSC 编码整段（SSPH-0002C 等），防止其编号被裸数字兜底捞回。
    text = _OFFICE_CODE_SPAN_PATTERN.sub(" ", text)
    upper_text = text.upper()
    candidates: list[StoreCandidate] = []
    seen: set[str] = set()

    def _add(key: str, source: str, extra: dict | None = None) -> None:
        """归一化并入候选列表，空白与超长短键、重复键跳过。"""
        normalized = _normalize_key(key)
        if not normalized or len(normalized) < _MIN_CANDIDATE_LEN or len(normalized) > _MAX_CANDIDATE_LEN:
            return
        if normalized in seen:
            return
        seen.add(normalized)
        candidates.append(StoreCandidate(key=normalized, source=source, extra=extra or {}))

    # 1. 括号编码：数字段优先（1449F→1449 走 sap 精确），字母编码原文次之（3A25 类）。
    for match in _BRACKET_CODE_PATTERN.finditer(upper_text):
        code = match.group(1)
        if _is_office_code(code):
            continue
        digits = "".join(ch for ch in code if ch.isdigit())
        if digits:
            _add(digits, "bracket_code_digits", {"raw": code})
        if len(code) != len(digits):
            # 含字母的编码（3A25/1449F）同时保留去连字符的字母版原文，供字母门店精确匹配。
            _add(code.replace("-", ""), "bracket_code_raw", {"raw": code})

    # 2. Store N 形态。
    for match in _STORE_N_PATTERN.finditer(upper_text):
        _add(match.group(1), "store_n", {"raw": match.group(0).strip()})

    # 3. 前缀-数字编码（SG7E-3955 等）。
    for match in _PREFIX_CODE_PATTERN.finditer(upper_text):
        _add(match.group(2), "prefix_code", {"prefix": match.group(1).upper()})

    # 4. 前导数字 / 裸数字（1180 / 210062 / "361"）。
    # 字母码（第5步）的数字尾巴作为"弱键"提前登记，裸数字兜底时跳过（25/048 这类
    # 子串噪声不挤占候选上限，也避免误命中他店）。
    weak_digit_keys: set[str] = set()
    leading = _DIGITS_PATTERN.match(text.strip())
    if leading:
        _add(leading.group(1), "leading_digits", {})
    else:
        # 非前导形态的独立数字段（如 "SMMO Store 023 - Ocean Garden" 已被 Store N 覆盖，
        # 这里兜底"361"这类纯数字原文）。仅取 2-6 位数字段（prod 实测 6 位 sap=21xxxx，
        # u_site 裸 6 位数字即完整 sap）；字母码的数字尾巴（弱键）跳过。
        for match in _DIGITS_PATTERN.finditer(text):
            if _MIN_CANDIDATE_LEN <= len(match.group(1)) <= _MAX_CANDIDATE_LEN:
                if match.group(1) in weak_digit_keys:
                    continue
                _add(match.group(1), "bare_digits", {})

    # 5. 字母门店编码（3A25/S048）：对原文全段扫描，规避括号外遗漏。
    for match in _ALPHA_CODE_PATTERN.finditer(upper_text):
        code = match.group(1)
        if _is_office_code(code):
            continue
        _add(code, "alpha_code", {})
        digits_part = "".join(ch for ch in code if ch.isdigit())
        if digits_part and digits_part != code:
            weak_digit_keys.add(digits_part)

    return candidates


def extract_candidates_from_reporter(reporter_name: str) -> list[StoreCandidate]:
    """
    从报告人快照提取候选键。

    阿里云实测：SN 工单报告人字段直接出现 "SEHK Store 1449*2" 形态（reporter 本身
    是 SN 自动化写入的门店标识）。只认 Store N/前缀编码形态，避免把普通人名
    拆出误报数字。
    :param reporter_name: 报告人快照文本
    :return: 候选键列表（来源 reporter_store_n / reporter_prefix_code）
    """
    text = str(reporter_name or "").strip()
    if not text:
        return []
    upper_text = text.upper()
    candidates: list[StoreCandidate] = []
    seen: set[str] = set()

    def _add(key: str, source: str) -> None:
        """归一化并入候选，重复跳过。"""
        normalized = _normalize_key(key)
        if not normalized or len(normalized) < _MIN_CANDIDATE_LEN or len(normalized) > _MAX_CANDIDATE_LEN:
            return
        if normalized in seen:
            return
        seen.add(normalized)
        candidates.append(StoreCandidate(key=normalized, source=source, extra={}))

    for match in _STORE_N_PATTERN.finditer(upper_text):
        _add(match.group(1), "reporter_store_n")
    for match in _PREFIX_CODE_PATTERN.finditer(upper_text):
        _add(match.group(2), "reporter_prefix_code")
    return candidates


def extract_candidates_from_image_json(extracted_json: dict | None) -> list[StoreCandidate]:
    """
    从图片识别结构化字段提取候选键。

    图片识别缓存表 extracted_json 的 storeNo 字段（视觉模型从截图提取的门店编号/名称）
    直连级联查表，零 AI 开销。storeName 仅在纯数字/字母编码形态时采纳（"北京一店"
    这类名称不参与查表）。
    :param extracted_json: 识别结构化字段 dict（可为 None）
    :return: 候选键列表（来源 image_store_no / image_store_name）
    """
    if not isinstance(extracted_json, dict):
        return []
    candidates: list[StoreCandidate] = []

    def _add(value: str, source: str) -> None:
        """归一化并入候选；仅接受编码形态（数字/字母数字），拒绝纯名称。"""
        normalized = _normalize_key(value)
        if not normalized or len(normalized) < _MIN_CANDIDATE_LEN or len(normalized) > _MAX_CANDIDATE_LEN:
            return
        # 编码形态校验：纯数字 或 字母开头的字母数字混合（3A25/S048）。
        if not (normalized.isdigit() or re.fullmatch(r"[A-Z]\d{1,3}", normalized)):
            return
        candidates.append(StoreCandidate(key=normalized, source=source, extra={}))

    store_no = str(extracted_json.get("storeNo") or "").strip()
    if store_no:
        _add(store_no, "image_store_no")
    store_name = str(extracted_json.get("storeName") or "").strip()
    if store_name and store_name != store_no:
        _add(store_name, "image_store_name")
    return candidates


def merge_candidates(*candidate_lists: list[StoreCandidate]) -> list[StoreCandidate]:
    """
    合并多来源候选键列表，按传入顺序去重（先出现者优先）。

    :param candidate_lists: 多组候选列表（顺序即来源优先级）
    :return: 合并去重后的候选列表
    """
    merged: list[StoreCandidate] = []
    seen: set[str] = set()
    for candidates in candidate_lists:
        for candidate in candidates or []:
            normalized = _normalize_key(candidate.key)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            merged.append(
                StoreCandidate(key=normalized, source=candidate.source, extra=candidate.extra or {})
            )
    return merged
