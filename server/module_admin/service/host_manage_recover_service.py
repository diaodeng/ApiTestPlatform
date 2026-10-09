"""
Host 管理自动恢复触发点编排。

三个触发点（与需求确认结论一致，恢复 = 增量合并：只增不改不删、冲突只提示）：
1. 服务端启动（lifespan 调用 recover_server_entries_async，后台任务不阻塞启动）；
2. Agent 上线（Agent 侧连接建立后主动拉取 bootstrap 条目并本机应用，
   见 client_new/services/host_manage_service.py —— 拉取模式天然规避了
   module_qtr ↔ module_admin 的反向依赖）；
3. 页面「重新应用」按钮（走 HostManageService.apply_host_entries_services）。

本文件只负责第 1 点的启动编排。
"""

import asyncio

from module_admin.service.host_manage_service import HostManageService
from utils.log_util import logger


async def recover_server_entries_async() -> None:
    """
    服务端启动恢复入口：以后台任务方式执行本机 hosts 增量恢复。

    必须用 asyncio.create_task 派发（不能 await 阻塞 lifespan，也不能用
    run_in_threadpool——内部是异步 DB 会话）；异常在 HostManageService 内部消化，
    这里再兜一层保证不影响启动流程。
    """
    try:
        await HostManageService.recover_server_entries()
    except Exception as exc:
        logger.warning(f'服务端 hosts 启动恢复任务异常（不影响启动）: error={exc}')


def schedule_server_recover() -> None:
    """
    在运行中的事件循环内派发恢复任务（供 lifespan 调用，同步接口、立即返回）。
    """
    asyncio.get_running_loop().create_task(recover_server_entries_async())
