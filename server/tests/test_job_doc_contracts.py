"""定时任务使用说明契约测试。

约束所有已注册任务必须按统一模板编写 docstring（参数表/参数示例/注意事项），
防止新增或改造任务时漏写使用说明，导致前端问号帮助出现"暂无说明"。
测试桩任务（scheduler_test/scheduler_promo 前缀）按 TEST_STUB_TASK_PREFIXES 豁免。
"""

import pytest

from module_task import scheduler_configuration, scheduler_maintenance, scheduler_qtr, scheduler_test  # noqa: F401
from module_task.job_doc_util import (
    BUSINESS_TASK_PREFIXES,
    REQUIRED_DOC_MARKERS,
    TEST_STUB_TASK_PREFIXES,
    extract_doc_example_json,
    extract_doc_title,
    get_task_doc,
    list_registered_task_options,
)
from module_task.task_register import JOB_REGISTRY


def _is_stub(task_key: str) -> bool:
    return any(task_key.startswith(prefix) for prefix in TEST_STUB_TASK_PREFIXES)


def _all_business_tasks() -> list[tuple[str, object]]:
    """返回全部业务任务键与函数对象，测试桩豁免。"""
    items = [(key, func) for key, func in JOB_REGISTRY.items() if not _is_stub(key)]
    assert items, "未发现任何业务任务，请确认 scheduler 模块已正常导入"
    return items


def test_business_tasks_have_doc():
    """全部业务任务必须有非空 docstring。"""
    missing = [key for key, func in _all_business_tasks() if not get_task_doc(func)]
    assert not missing, f"以下任务缺少使用说明 docstring：{missing}"


def test_business_tasks_doc_follow_template():
    """业务任务 docstring 必须包含模板标记：参数表、参数示例、注意事项。"""
    problems = []
    for key, func in _all_business_tasks():
        doc = get_task_doc(func) or ""
        problems.extend(f"{key} 缺少「{marker}」" for marker in REQUIRED_DOC_MARKERS if marker not in doc)
        if "```json" not in doc:
            problems.append(f"{key} 缺少 ```json 参数示例代码块")
    assert not problems, "任务 docstring 不符合模板要求：\n" + "\n".join(problems)


def test_business_tasks_doc_example_json_parseable():
    """docstring 中的参数示例必须是可解析的 JSON（前端复制填入后可直接使用）。"""
    import json

    problems = []
    for key, func in _all_business_tasks():
        doc = get_task_doc(func) or ""
        example = extract_doc_example_json(doc)
        if example is None:
            problems.append(f"{key} 未提取到 json 示例")
            continue
        try:
            parsed = json.loads(example)
        except Exception:
            problems.append(f"{key} 的 json 示例无法解析：{example[:80]}")
            continue
        # 示例必须是 JSON 对象，任务参数编辑框只接受对象
        if not isinstance(parsed, dict):
            problems.append(f"{key} 的 json 示例不是对象类型")
    assert not problems, "任务参数示例不符合要求：\n" + "\n".join(problems)


def test_business_tasks_doc_points_to_full_doc():
    """业务任务 docstring 末尾必须指明完整文档位置。"""
    problems = []
    for key, func in _all_business_tasks():
        doc = get_task_doc(func) or ""
        if "job_tasks.md" not in doc:
            problems.append(f"{key} 未标注详细文档位置（应指向 web/public/docs/job_tasks.md）")
    assert not problems, "任务 docstring 缺少完整文档指引：\n" + "\n".join(problems)


def test_business_task_prefixes_cover_registry():
    """注册表中的任务必须要么是业务任务前缀、要么是测试桩前缀，防止新模块漏归类。"""
    known_prefixes = BUSINESS_TASK_PREFIXES + TEST_STUB_TASK_PREFIXES
    unclassified = [
        key for key in JOB_REGISTRY if not any(key.startswith(prefix) for prefix in known_prefixes)
    ]
    assert not unclassified, (
        f"以下任务的模块前缀未在 job_doc_util 归类（业务或测试桩）：{unclassified}；"
        "新增任务模块请同步更新 job_doc_util 的前缀常量"
    )


def test_stub_tasks_have_brief_doc():
    """测试桩任务也要求一句话 docstring，保证下拉里每个任务都有说明。"""
    from module_task import scheduler_promo  # noqa: F401

    problems = []
    for key, func in JOB_REGISTRY.items():
        if not _is_stub(key):
            continue
        if not get_task_doc(func):
            problems.append(key)
    assert not problems, f"以下测试桩任务缺少一句话说明：{problems}"


def test_business_tasks_doc_first_line_is_title():
    """业务任务 docstring 首行必须是任务标题（用户可读中文名），供下拉展示，不得以模板标记开头。"""
    problems = []
    for key, func in _all_business_tasks():
        doc = get_task_doc(func)
        title = extract_doc_title(doc)
        if not title:
            problems.append(f"{key} 首行未提取到标题（首行不能是 **参数：** 等模板标记）")
    assert not problems, "任务 docstring 缺少首行标题：\n" + "\n".join(problems)


def test_list_registered_task_options_cover_registry():
    """任务下拉选项必须覆盖全部注册键且 value/label 齐全。"""
    options = list_registered_task_options()
    option_map = {opt["value"]: opt["label"] for opt in options}
    missing = [key for key in JOB_REGISTRY if key not in option_map]
    assert not missing, f"下拉选项缺少任务：{missing}"
    bad_shape = [
        opt for opt in options
        if not isinstance(opt.get("label"), str) or not opt.get("label").strip()
    ]
    assert not bad_shape, f"下拉选项 label 非法：{bad_shape}"


@pytest.mark.parametrize("doc,expected", [
    ("说明 ```json\n{\"a\": 1}\n``` 结束", '{"a": 1}'),
    ("无代码块", None),
    ("```json\n{}\n```\n```json\n{\"b\": 2}\n```", "{}"),
    (None, None),
])
def test_extract_doc_example_json(doc, expected):
    """提取第一个 json 代码块的基础行为。"""
    assert extract_doc_example_json(doc) == expected


@pytest.mark.parametrize("doc,expected", [
    ("清理测试报告定时任务。\n\n按报告 ID 删除。", "清理测试报告定时任务"),
    ("同步工单数据\n\n**参数：**", "同步工单数据"),
    ("**参数：**\n| 参数 |", None),
    ("", None),
    (None, None),
])
def test_extract_doc_title(doc, expected):
    """标题提取：取第一个非空行并去掉行尾句号，模板标记开头视为未写标题。"""
    assert extract_doc_title(doc) == expected
