"""定时任务使用说明读取工具。

从 JOB_REGISTRY 中已注册任务函数的 docstring 读取使用说明，
统一做去缩进处理，供接口层直接返回给前端渲染。

docstring 编写约定（同步维护于 AGENTS.md 与 web/public/docs/job_tasks.md）：
- 第一段：一句话功能描述 + 行为说明（默认值逻辑、调用模式等）；
- ``**参数：**``：Markdown 参数表（参数名/类型/必填/默认值/说明），
  覆盖全部 kwargs 别名，并注明系统注入字段（如 ``_task_id``）无需填写；
- ``**参数示例：**``：一个 ```json 代码块，内容可直接填入任务参数编辑框；
- ``**注意事项：**``：跳过条件、通知行为、常见坑；
- 末行：``详细文档：web/public/docs/job_tasks.md 的「任务中文名」小节``。
"""

import inspect
from typing import Any

# 无使用说明的测试桩任务注册键前缀：契约测试按此跳过，前端按 hasDoc=false 显示提示
TEST_STUB_TASK_PREFIXES = (
    "module_task.scheduler_test.",
    "module_task.scheduler_promo.",
)

# 判定为"业务任务"的模块前缀：这些前缀下的任务必须按模板编写 docstring
BUSINESS_TASK_PREFIXES = (
    "module_task.scheduler_maintenance.",
    "module_task.scheduler_configuration.",
    "module_task.scheduler_qtr.",
)

# docstring 中必须出现的模板标记（业务任务契约校验用）
REQUIRED_DOC_MARKERS = ("参数：", "参数示例", "注意事项")


def get_task_doc(func: Any) -> str | None:
    """
    读取任务函数的 docstring 并做去缩进处理。

    实现过程：
    1. 使用 inspect.getdocs 获取原始 docstring；
    2. 去掉首尾空行并统一清理每行行首的公共缩进（def 在类/模块内时的缩进差异），
       保证 Markdown 表格和代码块顶格可渲染。

    :param func: 已注册的任务函数对象。
    :return: 清理后的 Markdown 文本；无 docstring 时返回 None。
    """
    raw_doc = inspect.getdoc(func)
    if not raw_doc or not raw_doc.strip():
        return None
    return inspect.cleandoc(raw_doc)


def extract_doc_example_json(doc: str | None) -> str | None:
    """
    从说明文本中提取第一个 json 代码块内容，供前端"复制参数示例"使用。

    实现过程：按 ```json 围栏切分，取第一对围栏之间的原文并去除首尾空白。

    :param doc: 说明 Markdown 文本。
    :return: JSON 示例字符串；未找到代码块时返回 None。
    """
    if not doc:
        return None
    marker = "```json"
    start = doc.find(marker)
    if start < 0:
        return None
    body_start = start + len(marker)
    end = doc.find("```", body_start)
    if end < 0:
        return None
    example = doc[body_start:end].strip()
    return example or None


def list_registered_task_docs(task_keys: list[str] | None = None) -> dict[str, str]:
    """
    批量读取已注册任务的说明文本。

    :param task_keys: 指定任务键列表；为空时返回全部已注册任务。
    :return: taskKey 到说明文本的映射，无 docstring 的任务不出现在结果中。
    """
    from module_task import scheduler_configuration, scheduler_maintenance, scheduler_qtr, scheduler_test  # noqa: F401
    from module_task.task_register import JOB_REGISTRY

    keys = task_keys if task_keys is not None else list(JOB_REGISTRY.keys())
    docs: dict[str, str] = {}
    for key in keys:
        func = JOB_REGISTRY.get(key)
        if func is None:
            continue
        doc = get_task_doc(func)
        if doc:
            docs[key] = doc
    return docs
