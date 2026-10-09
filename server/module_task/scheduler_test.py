from datetime import datetime

from utils.log_util import logger

from .task_register import register_job


@register_job("module_task.scheduler_test.job")
def job(*args, **kwargs):
    """
    调度链路最小测试任务（测试桩）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | 任意 | 任意 | 否 | 无 | 参数原样打印到日志，用于最小化验证调度链路 |

    **参数示例：**

    ```json
    {"hello": "world"}
    ```

    **注意事项：**
    - 仅打印日志，不产生业务数据。

    详细文档：web/public/docs/job_tasks.md 的「测试桩任务」小节
    """
    logger.info(args)
    logger.info(kwargs)
    logger.info(f"{datetime.now()}执行了")
