import asyncio
import inspect
import time
from datetime import datetime

from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from module_hrm.entity.vo.case_vo import CaseRunModel
from module_hrm.entity.vo.push_vo import FeishuRobotModel
from module_hrm.service.runner.runner_service import run_by_async
from module_task.runtime_control import TaskStopRequestedError, is_task_stop_requested
from utils.log_util import logger

from .task_register import register_job


@register_job("module_task.scheduler_qtr.job_sys_info")
def job_sys_info(*args, **kwargs):
    """
    系统信息采集测试任务（测试桩）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无参数） | - | - | - | 仅调用一次系统统计采集 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 仅用于验证调度链路，不产生业务数据。

    详细文档：web/public/docs/job_tasks.md 的「测试桩任务」小节
    """

@register_job("module_task.scheduler_qtr.job")
def job(*args, **kwargs):
    """
    调度链路测试任务（测试桩）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | 任意 | 任意 | 否 | 无 | 参数原样打印到日志，用于验证调度与参数传递 |

    **参数示例：**

    ```json
    {"hello": "world"}
    ```

    **注意事项：**
    - 仅打印日志，不产生业务数据。

    详细文档：web/public/docs/job_tasks.md 的「测试桩任务」小节
    """
    # logger.info(args)
    # logger.info(kwargs)
    time.sleep(1)
    logger.info(f"执行了测试方法: {args}  {kwargs}")

@register_job("module_task.scheduler_qtr.test_error")
def test_error(*args, **kwargs):
    """
    异常捕获测试任务（测试桩）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | 任意 | 任意 | 否 | 无 | 内部抛出 TypeError 并捕获，用于验证异常日志记录 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 仅用于验证失败状态记录链路，不产生业务数据。

    详细文档：web/public/docs/job_tasks.md 的「测试桩任务」小节
    """
    # logger.info(args)
    # logger.info(kwargs)
    try:
        raise TypeError("测试执行异常哈")
    except Exception:

        logger.info(f"执行了异常测试方法: {args}  {kwargs}")

@register_job("module_task.scheduler_qtr.test_error2")
def test_error2(*args, **kwargs):
    """
    延时异常捕获测试任务（测试桩）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | 任意 | 任意 | 否 | 无 | 延时 5 秒后抛出 TypeError 并捕获，用于验证运行中任务的异常记录 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 仅用于验证失败状态记录链路，不产生业务数据。

    详细文档：web/public/docs/job_tasks.md 的「测试桩任务」小节
    """
    try:
        time.sleep(5)
        raise TypeError("测试执行异常哈2")
    except Exception:

        logger.info(f"执行了异常测试方法2: {args}  {kwargs}")

@register_job("module_task.scheduler_qtr.job_run_test")
def job_run_test(*args, **kwargs):
    """
    执行用例测试任务（QTR 任务页专用调用目标）。

    按 ID 集合执行接口/模型/套件/项目测试，生成测试报告，并可选推送结果到飞书。
    「QTR → 定时任务」页面的编辑弹窗即以本任务为固定调用目标，参数可视化填写。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | userName | 字符串 | 是 | 无 | 执行人用户名，用于记录与权限上下文 |
    | runner | 数字 | 是 | 无 | 执行人用户ID（旧文档写的 userId 实际映射到此字段） |
    | deptId | 数字 | 否 | 无 | 执行人部门ID |
    | ids | 数组 | 是 | 无 | 执行的数据源 ID 列表 |
    | runType | 数字 | 否 | 1 | 数据源类型：1=用例 2=模块 4=套件 8=项目 16=API 32=调试用例 |
    | env | 数字 | 是 | 无 | 环境 ID |
    | reportName | 字符串 | 否 | 定时执行 | 报告名称（系统自动追加执行时间后缀） |
    | repeatNum | 数字 | 否 | 1 | 重复执行次数 |
    | concurrent | 数字 | 否 | 1 | 并发数（同时执行的用例数） |
    | runBySort | 布尔 | 否 | false | 是否按顺序执行；true 时建议 concurrent=1 |
    | push | 布尔 | 否 | false | 推送总开关 |
    | feishuRobot | 对象 | 否 | 不推送 | 飞书推送配置：url（机器人 token 最后一段）、secret、keywords、atUserId、push |
    | forwardConfig | 对象 | 否 | 不转发 | 转发配置：forward、agentId、forwardRuleIds |

    **参数示例：**

    ```json
    {"userName": "panda", "runner": 4, "ids": [1791140478180352], "runType": 1, "env": 20,
     "reportName": "定时执行", "push": false, "feishuRobot": {"url": "xxxxxxxx", "push": true}}
    ```

    **注意事项：**
    - 系统会自动注入 _task_id，无需在参数中填写。
    - 仅 feishuRobot.push=true 时才推送报告；url 填机器人 webhook 地址的最后一段。
    - forwardConfig.forward=true 时按 agentId 或 forwardRuleIds 转发到 Agent 执行。

    详细文档：web/public/docs/job_tasks.md 的「执行用例测试」小节
    """
    logger.debug(f"定时任务调用了测试方法：{__name__}.{inspect.currentframe().f_back.f_code.co_name}")
    logger.debug(f"任务执行参数: {args}  {kwargs}")
    try:
        logger.info("测试任务执行开始")
        task_id = int(kwargs.get("_task_id") or 0)
        if task_id and is_task_stop_requested(task_id):
            raise TaskStopRequestedError("任务已手动终止")
        data = CaseRunModel(**kwargs)
        if task_id:
            data.global_vars["_task_id"] = task_id
        new_data_format = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        user_info_module = UserInfoModel()
        user_info_module.user_name = data.user_name
        user_info_module.user_id = data.runner
        user_info_module.dept_id = data.dept_id
        user_info = user_info_module.model_dump(by_alias=True)
        logger.info(f"用户信息：{user_info}")
        user_module = CurrentUserModel(
            **{"permissions": [], "roles": [], "user": user_info})

        data.report_name = f'{data.report_name}{new_data_format}'

        if kwargs.get("feishuRobot"):
            feishu_bot_config = FeishuRobotModel(**kwargs.get("feishuRobot"))
            data.feishu_robot = feishu_bot_config

        logger.info(f"准备执行测试：{data.model_dump_json()}")
        # asyncio.create_task(run_test_in_background(data, user_module))

        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        task = asyncio.ensure_future(run_by_async(data, user_module))
        new_loop.run_until_complete(task)
        new_loop.stop()
        new_loop.close()
        logger.info(f"测试任务执行完成：{data.report_name}-{data.report_id}")
    except TaskStopRequestedError as e:
        logger.warning(f"测试任务已中止：{e}")
    except Exception as e:
        logger.error(f"执行测试任务失败：{e}")
        logger.exception(e)

