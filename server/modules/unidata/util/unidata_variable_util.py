"""大数据导数变量展开纯工具：变量取值序列、笛卡尔积、模板渲染与文件命名。

只放无数据库、无网络副作用的纯函数，供导数作业服务与执行协程按职责调用。

变量定义（kind）：
- list：按值遍历（values 一行一个，如商家编码清单）；
- number：数值范围 start~end，step 步进（step>0；start>end 时按同差值倒序）；
- date：日期范围 start~end（yyyy-MM-dd），unit=day/week/month/year 步进，
  fmt 控制输出格式（支持 yyyy/MM/dd/HH/mm/ss token，如 yyyy-MM、yyyyMMdd）。

SQL / 目录 / 文件名模板统一使用 ``${变量名}`` 占位符渲染。
"""
import calendar
import itertools
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

# 变量名限定标识符风格，避免占位符歧义
_VARIABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# 模板占位符：${name}
_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# fmt token -> strftime 映射（按长度降序替换，避免 MM/mm 混淆前先整词替换）
_FORMAT_TOKENS = (("yyyy", "%Y"), ("MM", "%m"), ("dd", "%d"), ("HH", "%H"), ("mm", "%M"), ("ss", "%S"))
# 文件名非法字符（Windows/POSIX 交集从严）与路径穿越防护
_FILENAME_BAD_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

MAX_JOB_ITEMS = 1000
MAX_VARIABLE_VALUES = 200


@dataclass
class VariableSpec:
    """单个变量的迭代定义。"""

    name: str
    kind: str  # list / number / date
    values: list[str] = field(default_factory=list)  # list 型取值
    start: str = ""  # number: 数字字符串；date: yyyy-MM-dd
    end: str = ""
    step: int = 1  # number 步长 / date 步进倍数（按 unit）
    unit: str = "month"  # date 型步进单位：day/week/month/year
    fmt: str = ""  # date 型输出格式，空则按 unit 取默认


# list 型默认不设格式；date 型按单位给默认输出格式
_DATE_DEFAULT_FMT = {"day": "yyyy-MM-dd", "week": "yyyy-MM-dd", "month": "yyyy-MM", "year": "yyyy"}
# date 跨度粗估护栏用：各单位近似天数（宁可高估一点点，精确数量展开时再校验）
_UNIT_APPROX_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


def parse_variable_specs(raw_specs: list[dict]) -> list[VariableSpec]:
    """把请求体中的变量定义列表解析为 VariableSpec 并逐条校验。

    :raises ValueError: 名称非法/重复、类型未知或取值配置不合法
    """
    specs: list[VariableSpec] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_specs or [], start=1):
        name = str(raw.get("name") or "").strip()
        if not _VARIABLE_NAME_RE.match(name):
            raise ValueError(f"第 {index} 个变量名不合法：{name or '(空)'}（仅限字母/数字/下划线，字母或下划线开头）")
        if name in seen:
            raise ValueError(f"变量名重复：{name}")
        seen.add(name)
        kind = str(raw.get("kind") or "").strip()
        spec = VariableSpec(
            name=name,
            kind=kind,
            values=[str(v).strip() for v in (raw.get("values") or []) if str(v).strip()],
            start=str(raw.get("start") or "").strip(),
            end=str(raw.get("end") or "").strip(),
            step=int(raw.get("step") or 1),
            unit=str(raw.get("unit") or "month").strip(),
            fmt=str(raw.get("fmt") or "").strip(),
        )
        if kind == "list":
            if not spec.values:
                raise ValueError(f"变量 {name}（按值遍历）未填写任何值")
            if len(spec.values) > MAX_VARIABLE_VALUES:
                raise ValueError(f"变量 {name} 取值数量超过上限 {MAX_VARIABLE_VALUES}")
        elif kind == "number":
            _parse_number(spec, name)
        elif kind == "date":
            _parse_date(spec, name)
        else:
            raise ValueError(f"变量 {name} 的迭代方式未知：{kind or '(空)'}（支持 list/number/date）")
        specs.append(spec)
    return specs


def _parse_number(spec: VariableSpec, name: str) -> int:
    """校验数值范围：start/end 为整数，step>0，跨度展开后不超上限。"""
    try:
        start, end = int(spec.start), int(spec.end)
    except (TypeError, ValueError):
        raise ValueError(f"变量 {name}（数值范围）的起止值必须是整数") from None
    if spec.step <= 0:
        raise ValueError(f"变量 {name}（数值范围）步长必须大于 0")
    count = (abs(end - start) // spec.step) + 1
    if count > MAX_VARIABLE_VALUES:
        raise ValueError(f"变量 {name} 取值数量超过上限 {MAX_VARIABLE_VALUES}，请加大步长")
    return count


def _parse_date(spec: VariableSpec, name: str) -> None:
    """校验日期范围：起止 yyyy-MM-dd，unit 合法，跨度展开后不超上限。"""
    if spec.unit not in _DATE_DEFAULT_FMT:
        raise ValueError(f"变量 {name}（日期范围）步进单位未知：{spec.unit}（支持 day/week/month/year）")
    try:
        start, end = _parse_date_value(spec.start), _parse_date_value(spec.end)
    except ValueError:
        raise ValueError(f"变量 {name}（日期范围）起止值需为 yyyy-MM-dd 完整日期") from None
    if spec.step <= 0:
        raise ValueError(f"变量 {name}（日期范围）步进必须大于 0")
    # 粗略跨度护栏：按单位近似天数估算数量，超出直接拒绝（精确数量在展开时再校验）
    unit_days = _UNIT_APPROX_DAYS[spec.unit]
    approx = abs((end - start).days) // (spec.step * unit_days) + 1
    if approx > MAX_VARIABLE_VALUES:
        raise ValueError(f"变量 {name} 取值数量超过上限 {MAX_VARIABLE_VALUES}，请缩小时间范围或加大步进")
    if not spec.fmt:
        spec.fmt = _DATE_DEFAULT_FMT[spec.unit]


def _parse_date_value(text: str) -> date:
    """解析完整日期；容忍 yyyy-MM（视作 01 日）与纯 yyyy（视作 1 月 1 日），便于按年/月填写。"""
    normalized = (text or "").strip()
    if re.fullmatch(r"\d{4}", normalized):
        normalized += "-01-01"
    elif re.fullmatch(r"\d{4}-\d{2}", normalized):
        normalized += "-01"
    return datetime.strptime(normalized, "%Y-%m-%d").date()


def expand_values(spec: VariableSpec) -> list[str]:
    """把一个变量的迭代定义展开为有序取值列表（字符串，直接渲染进 SQL）。"""
    if spec.kind == "list":
        # 保持填写顺序、去重并过滤空值（parse 阶段已清洗，这里对直接构造的 spec 兜底）
        return list(dict.fromkeys(v.strip() for v in spec.values if v and v.strip()))
    if spec.kind == "number":
        start, end, step = int(spec.start), int(spec.end), spec.step
        if start <= end:
            return [str(v) for v in range(start, end + 1, step)]
        # 倒序范围：差值按 step 递减（如 12 -> 1）
        return [str(v) for v in range(start, end - 1, -step)]
    # date：从起始锚点按 k×step 绝对位移（1月31日 按月步进 = 2/28、3/31，避免递推漂移）
    start, end, step = _parse_date_value(spec.start), _parse_date_value(spec.end), spec.step
    ascending = start <= end
    sign = 1 if ascending else -1
    result = []
    k = 0
    fmt = spec.fmt or _DATE_DEFAULT_FMT[spec.unit]
    while True:
        current = _offset_from_anchor(start, sign * step * k, spec.unit)
        if (current > end) if ascending else (current < end):
            break
        result.append(_format_date(current, fmt))
        k += 1
        if len(result) > MAX_VARIABLE_VALUES:
            raise ValueError(f"变量 {spec.name} 取值数量超过上限 {MAX_VARIABLE_VALUES}，请缩小时间范围或加大步进")
    return result


def _offset_from_anchor(anchor: date, delta: int, unit: str) -> date:
    """从锚点日期按单位位移 delta 个单位（月份天数不足时钳到月末）。"""
    if unit == "day":
        return anchor + timedelta(days=delta)
    if unit == "week":
        return anchor + timedelta(weeks=delta)
    if unit == "year":
        return _shift_months(anchor, delta * 12)
    return _shift_months(anchor, delta)


def _shift_months(current: date, months: int) -> date:
    """按月位移，目标月天数不足时钳到月末（如 1月31日 +1月 = 2月28日）。"""
    total = current.year * 12 + (current.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _format_date(value: date, fmt: str) -> str:
    """把 fmt token（yyyy/MM/dd/HH/mm/ss）翻译为 strftime 后格式化。"""
    strftime_fmt = fmt
    for token, directive in _FORMAT_TOKENS:
        strftime_fmt = strftime_fmt.replace(token, directive)
    return value.strftime(strftime_fmt)


def expand_matrix(specs: list[VariableSpec]) -> list[dict[str, str]]:
    """笛卡尔积展开全部变量组合（按变量定义顺序做最外层优先的字典序展开）。

    :raises ValueError: 无变量（至少一个）、组合数超过单作业上限
    """
    if not specs:
        raise ValueError("至少配置一个迭代变量")
    value_lists = [(spec.name, expand_values(spec)) for spec in specs]
    names = [name for name, _ in value_lists]
    combos = list(itertools.product(*[values for _, values in value_lists]))
    if len(combos) > MAX_JOB_ITEMS:
        raise ValueError(
            f"变量组合共 {len(combos):,} 个，超过单作业上限 {MAX_JOB_ITEMS}，请收窄商家清单或时间范围"
        )
    return [dict(zip(names, combo, strict=True)) for combo in combos]


def collect_placeholders(text: str) -> set[str]:
    """收集模板文本中出现的全部 ${var} 变量名（供提交前完整性校验）。"""
    return set(_PLACEHOLDER_RE.findall(text or ""))


def render_template(text: str, mapping: dict[str, str]) -> str:
    """把 ${var} 替换为映射值；引用了未定义变量直接报错（宁可提交失败，不可带病执行）。"""
    missing = collect_placeholders(text) - set(mapping)
    if missing:
        raise ValueError(f"模板引用了未定义变量：{'、'.join(sorted(missing))}")
    return _PLACEHOLDER_RE.sub(lambda m: str(mapping.get(m.group(1), "")), text or "")


def sanitize_file_segment(text: str, fallback: str) -> str:
    """清洗文件名片段：去除路径分隔与非法字符，防止模板值带出目录穿越。"""
    cleaned = _FILENAME_BAD_RE.sub("_", (text or "").strip()).strip(".")
    return cleaned or fallback


def build_file_name(template: str, mapping: dict[str, str], fallback_prefix: str, seq: int) -> str:
    """按文件名模板生成 CSV 文件名（模板用 ${var} 占位，不带模板时退化为 前缀_序号.csv）。

    :param template: 文件名模板（如 {占位说明见 render_template}，不含扩展名时自动补 .csv）
    """
    if not (template or "").strip():
        return f"{fallback_prefix}_{seq:04d}.csv"
    rendered = render_template(template, mapping)
    # 去掉模板里可能自带的 .csv 扩展名，统一由本函数补齐
    stem = rendered[:-4] if rendered.lower().endswith(".csv") else rendered
    safe_stem = sanitize_file_segment(stem, f"{fallback_prefix}_{seq:04d}")
    return f"{safe_stem}.csv"


def preview_item_count(specs: list[VariableSpec], template_count: int) -> int:
    """预览实例总数 = 模板数 × 变量组合数（超上限时抛错，与创建口径一致）。"""
    total = template_count
    for spec in specs:
        total *= len(expand_values(spec))
    if total > MAX_JOB_ITEMS:
        raise ValueError(f"实例总数 {total:,} 超过单作业上限 {MAX_JOB_ITEMS}")
    return total
