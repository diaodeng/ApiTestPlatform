from __future__ import annotations

from pypinyin import Style, lazy_pinyin

from utils.log_util import logger


def build_name_pinyin_fields(name: str) -> tuple[str, str]:
    """
    计算姓名的拼音全拼与拼音首字母（小写、无分隔符）。

    实现过程：
    1. 用 pypinyin lazy_pinyin 逐字转换，非中文字符（字母/数字等）原样保留参与拼接；
    2. 全拼 = 各片段小写、剔除空白后拼接（如 熊杰 → xiongjie；Chung Tang → chungtang）；
    3. 首字母 = 每个汉字片段取 style=FIRST_LETTER 首字母、英文单词逐词取首字母拼接
       （如 熊杰 → xj；Chung Tang → ct；Michael Lo → ml）。

    :param name: 原始姓名文本。
    :return: (拼音全拼, 拼音首字母) 二元组；入参为空时返回 ("", "")。
    """
    normalized = str(name or "").strip()
    if not normalized:
        return "", ""
    try:
        full_parts = lazy_pinyin(normalized, style=Style.NORMAL, errors=lambda item: [item.lower()])
        initial_parts = lazy_pinyin(normalized, style=Style.FIRST_LETTER, errors=lambda item: [item.lower()])
        # 全拼：剔除所有空白后拼接（英文名 Chung Tang → chungtang，与用户连打习惯一致）
        full = "".join(ch for part in full_parts for ch in str(part) if not ch.isspace())
        initials: list[str] = []
        for part in initial_parts:
            # 每个片段可能是：单个汉字的首字母（如 "x"）或非汉字原文（如 "chung tang"）。
            # 对原文按词拆分后逐词取首字母（Chung Tang → ct）；汉字片段单字符取自身。
            text = str(part).strip().lower()
            if not text:
                continue
            initials.extend(token[0] for token in text.split() if token)
        initial = "".join(initials)
        return full, initial
    except Exception as exc:
        # 拼音转换失败不应阻断同步主链路，降级为空串（该成员退化为仅姓名/邮箱可搜）
        logger.warning(f"姓名拼音转换失败，降级为空: name={normalized}, error={exc}")
        return "", ""
