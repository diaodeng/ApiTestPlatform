"""配置任务定时触发运行任务。

在「系统监控 → 定时任务」创建任务时使用以下调用目标：
    module_task.scheduler_configuration.trigger_configuration_task_run

任务参数（JSON）：
    {"task_id": 123, "agent_code": "agent-xxx", "version_no": 3}
    - task_id 必填；
    - agent_code / version_no 可选，覆盖任务定时配置中的默认值；
    - cron 由调度器驱动，本任务只负责执行一次运行。
"""

from config.database import JobAsyncSessionLocal
from module_task.runtime_control import TaskStopRequestedError, is_task_stop_requested
from utils.log_util import logger

from .task_register import register_job


@register_job("module_task.scheduler_configuration.trigger_configuration_task_run")
async def trigger_configuration_task_run(*args, **kwargs):
    """按任务参数触发一次配置任务运行。

    配合「配置任务」的定时执行使用：到点后按参数触发指定配置任务执行一次。
    也可以单独创建定时任务（调用目标为本任务键）来定时驱动配置任务。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | taskId | 数字 | 是 | 无 | 配置任务 ID（配置任务列表中的任务ID） |
    | agentCode | 字符串 | 否 | 定时配置默认值 | 覆盖本次执行的 Agent 编码 |
    | versionNo | 数字 | 否 | 定时配置默认值 | 覆盖本次执行的版本号 |

    参数支持驼峰与下划线两种写法（taskId/task_id 等）。

    **参数示例：**

    ```json
    {"taskId": 123, "agentCode": "agent-xxx", "versionNo": 3}
    ```

    **注意事项：**
    - taskId 必填，缺失或非数字时任务直接失败。
    - agentCode/versionNo 仅覆盖本次运行，不回写配置任务的定时配置。

    详细文档：web/public/docs/job_tasks.md 的「配置任务定时触发」小节
    """
    from modules.configuration_task.service.task_schedule_service import ConfigurationTaskScheduleService

    task_stop_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_stop_id and is_task_stop_requested(task_stop_id):
        raise TaskStopRequestedError("任务已手动终止")

    task_id_text = kwargs.get("task_id") or kwargs.get("taskId") or ""
    try:
        task_id = int(task_id_text)
    except (TypeError, ValueError):
        raise ValueError("任务参数 task_id 必须是数字") from None

    overrides = {}
    if kwargs.get("agent_code"):
        overrides["agent_code"] = str(kwargs["agent_code"]).strip()
    if kwargs.get("version_no") or kwargs.get("versionNo"):
        overrides["version_no"] = int(kwargs.get("version_no") or kwargs.get("versionNo"))

    # 配置任务链路已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动；
    # 异步会话必须在同一事件循环内创建和使用，不允许同步 with 持有 AsyncSession。
    async with JobAsyncSessionLocal() as db:
        result = await ConfigurationTaskScheduleService.trigger_scheduled_run(db, task_id, **overrides)
    if not result.get("is_success"):
        logger.warning(f"定时触发配置任务运行失败: task_id={task_id}, message={result.get('message')}")
    return result
