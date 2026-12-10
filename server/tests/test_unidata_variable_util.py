"""大数据导数变量展开纯工具单元测试：取值序列、月份步进、渲染与护栏（无 I/O，同步用例）。"""
import pytest

from modules.unidata.util.unidata_variable_util import (
    MAX_JOB_ITEMS,
    VariableSpec,
    build_file_name,
    collect_placeholders,
    expand_matrix,
    expand_values,
    parse_variable_specs,
    render_template,
    sanitize_file_segment,
)


def _spec(**kwargs) -> VariableSpec:
    return VariableSpec(**kwargs)


def test_list_expansion_keeps_order_and_dedupes():
    """按值遍历：保持填写顺序、去重、剔除空值。"""
    spec = _spec(name="m", kind="list", values=["b", "a", "b", "", " c "])
    assert expand_values(spec) == ["b", "a", "c"]


def test_number_expansion_ascending_and_descending():
    """数值范围：升序与倒序（如月份序号 12 -> 1）。"""
    asc = _spec(name="n", kind="number", start="1", end="5", step=2)
    assert expand_values(asc) == ["1", "3", "5"]
    desc = _spec(name="n", kind="number", start="3", end="1", step=1)
    assert expand_values(desc) == ["3", "2", "1"]


def test_date_month_expansion_default_fmt():
    """日期范围按月：一整年 12 个取值，默认输出 yyyy-MM。"""
    spec = _spec(name="month", kind="date", start="2025-01-01", end="2025-12-01", step=1, unit="month")
    assert expand_values(spec) == [f"2025-{m:02d}" for m in range(1, 13)]


def test_date_month_accepts_year_month_input():
    """起止值允许只填 yyyy-MM（视作当月 1 日），匹配用户直觉。"""
    spec = _spec(name="month", kind="date", start="2025-01", end="2025-03", step=1, unit="month")
    assert expand_values(spec) == ["2025-01", "2025-02", "2025-03"]


def test_date_month_end_clamps_to_month_boundary():
    """月末起始按月步进：天数钳到目标月末（1月31日 +1月 = 2月28日）。"""
    spec = _spec(
        name="d", kind="date", start="2025-01-31", end="2025-04-30", step=1, unit="month", fmt="yyyyMMdd"
    )
    assert expand_values(spec) == ["20250131", "20250228", "20250331", "20250430"]


def test_date_day_week_year_steps_with_fmt():
    """day/week/year 步进与自定义格式 token。"""
    day = _spec(name="d", kind="date", start="2025-12-30", end="2026-01-02", step=1, unit="day", fmt="yyyy-MM-dd")
    assert expand_values(day) == ["2025-12-30", "2025-12-31", "2026-01-01", "2026-01-02"]
    week = _spec(name="w", kind="date", start="2025-01-06", end="2025-01-20", step=1, unit="week", fmt="yyyyMMdd")
    assert expand_values(week) == ["20250106", "20250113", "20250120"]
    year = _spec(name="y", kind="date", start="2024", end="2026", step=1, unit="year")
    assert expand_values(year) == ["2024", "2025", "2026"]


def test_date_descending_range():
    """倒序日期范围（如从近期月份回到年初）。"""
    spec = _spec(name="m", kind="date", start="2025-03", end="2025-01", step=1, unit="month")
    assert expand_values(spec) == ["2025-03", "2025-02", "2025-01"]


def test_parse_rejects_bad_definitions():
    """非法变量定义逐条报错：未知类型、空 list、非法日期格式、非法变量名。"""
    with pytest.raises(ValueError, match="迭代方式未知"):
        parse_variable_specs([{"name": "a", "kind": "xxx"}])
    with pytest.raises(ValueError, match="未填写任何值"):
        parse_variable_specs([{"name": "a", "kind": "list", "values": []}])
    with pytest.raises(ValueError, match="yyyy-MM-dd"):
        parse_variable_specs([{"name": "a", "kind": "date", "start": "2025/01", "end": "2025-12", "step": 1}])
    with pytest.raises(ValueError, match="变量名不合法"):
        parse_variable_specs([{"name": "1a", "kind": "list", "values": ["x"]}])
    with pytest.raises(ValueError, match="重复"):
        parse_variable_specs(
            [{"name": "a", "kind": "list", "values": ["x"]}, {"name": "a", "kind": "list", "values": ["y"]}]
        )


def test_expand_matrix_cartesian_order_and_cap():
    """笛卡尔积：按变量顺序展开（前导变量变化慢），超过单作业上限报错。"""
    specs = [
        VariableSpec(name="m", kind="list", values=["A", "B"]),
        VariableSpec(name="mo", kind="date", start="2025-01", end="2025-02", step=1, unit="month"),
    ]
    combos = expand_matrix(specs)
    assert combos == [
        {"m": "A", "mo": "2025-01"},
        {"m": "A", "mo": "2025-02"},
        {"m": "B", "mo": "2025-01"},
        {"m": "B", "mo": "2025-02"},
    ]
    big = VariableSpec(name="x", kind="list", values=[str(i) for i in range(MAX_JOB_ITEMS + 1)])
    with pytest.raises(ValueError, match="上限"):
        expand_matrix([big])


def test_render_and_placeholders():
    """${var} 渲染与占位符收集；引用未定义变量必须报错。"""
    assert collect_placeholders("WHERE mid='${mid}' AND dt LIKE '${month}%'") == {"mid", "month"}
    assert render_template("dt='${month}'", {"month": "2025-01"}) == "dt='2025-01'"
    with pytest.raises(ValueError, match="未定义变量"):
        render_template("${a}${b}", {"a": "1"})


def test_file_name_build_and_sanitize():
    """文件名模板渲染 + 非法字符清洗防目录穿越；无模板自动编号命名。"""
    name = build_file_name(
        "${template}_${mid}_${month}", {"template": "销售", "mid": "M01", "month": "2025-01"}, "销售", 1
    )
    assert name == "销售_M01_2025-01.csv"
    assert build_file_name("", {}, "销售", 7) == "销售_0007.csv"
    assert sanitize_file_segment("../evil", "fb") == "_evil"  # 点与斜杠分别被清洗，无目录穿越
    assert sanitize_file_segment("a/b\\c:d", "fb") == "a_b_c_d"
    assert build_file_name("${mid}.csv", {"mid": "x/y"}, "t", 1) == "x_y.csv"
