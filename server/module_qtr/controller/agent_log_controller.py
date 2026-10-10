"""Agent 运行日志查看接口：在线客户端清单、日志文件清单、增量读取、关键字搜索。

controller 只做协议、鉴权与转发编排；Agent 通道封装在 agent_log_proxy_service，
本机读取逻辑在 client_new/services/agent_log_service.py（requestType=9，只读）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from module_qtr.service.agent_log_proxy_service import AgentLogProxyService
from module_qtr.service.agent_service import agents
from utils.log_util import logger
from utils.response_util import ResponseUtil

agentLogController = APIRouter(prefix="/qtr/agent-log", dependencies=[Depends(LoginService.get_current_user)])


class AgentLogSearchRequest(BaseModel):
    """Agent 日志关键字搜索请求体。"""

    agent_code: str = Field(..., alias="agentCode", description="Agent 编码")
    name: str = Field(..., description="日志文件名")
    keywords: list[str] = Field(..., min_length=1, description="关键字列表（任意匹配）")
    ignore_case: bool = Field(True, alias="ignoreCase", description="是否忽略大小写")
    limit: int = Field(200, ge=1, le=200, description="命中上限")

    model_config = {"populate_by_name": True}


@agentLogController.get(
    "/agents",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:agentlog:view"))],
)
async def get_log_agents(request: Request):
    """
    获取可查看日志的在线 Agent 清单接口。
    :param request: 请求对象
    :return: agent_code 列表与在线状态
    """
    try:
        # 连接池即在线事实源：只回当前已连接的 agent_code
        online_codes = sorted(str(code) for code in agents.keys())
        return ResponseUtil.success(data={"agents": online_codes})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@agentLogController.get(
    "/{agent_code}/files",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:agentlog:view"))],
)
async def get_agent_log_files(request: Request, agent_code: str):
    """
    获取指定 Agent 的日志文件清单接口。
    :param request: 请求对象
    :param agent_code: Agent 编码
    :return: 文件列表，含名称、大小、修改时间
    """
    try:
        result = await AgentLogProxyService.list_files(agent_code)
        AgentLogProxyService.log_view_audit(agent_code, "files", f"file_count={len(result.get('files') or [])}")
        return ResponseUtil.success(data=result)
    except RuntimeError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@agentLogController.get(
    "/{agent_code}/content",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:agentlog:view"))],
)
async def get_agent_log_content(
    request: Request,
    agent_code: str,
    name: str = Query(..., description="日志文件名"),
    offset: int = Query(..., ge=0, description="上次读取结束的字节偏移"),
):
    """
    增量读取 Agent 日志接口：前端定时轮询实现准实时。
    :param request: 请求对象
    :param agent_code: Agent 编码
    :param name: 日志文件名
    :param offset: 字节偏移
    :return: dict(text, offset, fileSize, rotated)
    """
    try:
        result = await AgentLogProxyService.read_increment(agent_code, name, offset)
        return ResponseUtil.success(data=result)
    except RuntimeError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@agentLogController.get(
    "/{agent_code}/page",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:agentlog:view"))],
)
async def get_agent_log_page(
    request: Request,
    agent_code: str,
    name: str = Query(..., description="日志文件名"),
    page: int = Query(1, description="页码（1-based，负数表示倒数第 N 页，-1 为最后一页）"),
    page_size: int = Query(500, ge=1, le=2000, alias="pageSize", description="每页行数"),
    order: str = Query("asc", pattern="^(asc|desc)$", description="行排序：asc 正序 / desc 倒序（最新在前）"),
):
    """
    分页读取 Agent 日志接口（浏览模式）：真实行号，支持任意页跳转。
    与增量实时模式互补：浏览模式回看历史，实时模式追新。
    :param request: 请求对象
    :param agent_code: Agent 编码
    :param name: 日志文件名
    :param page: 页码
    :param page_size: 每页行数
    :param order: 行排序方向
    :return: dict(lines, page, pageSize, totalLines, fileSize, hasMore, truncated)
    """
    try:
        result = await AgentLogProxyService.read_page(agent_code, name, page, page_size, order)
        return ResponseUtil.success(data=result)
    except RuntimeError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@agentLogController.post(
    "/{agent_code}/search",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:agentlog:view"))],
)
async def search_agent_logs(request: Request, agent_code: str, search_object: AgentLogSearchRequest):
    """
    Agent 日志关键字搜索接口（在 Agent 本机扫描，日志不出客户端）。
    :param request: 请求对象
    :param agent_code: Agent 编码
    :param search_object: 搜索请求体
    :return: 命中列表
    """
    try:
        if search_object.agent_code != agent_code:
            return ResponseUtil.error(msg="请求体 agentCode 与路径不一致")
        result = await AgentLogProxyService.search(
            agent_code,
            search_object.name,
            search_object.keywords,
            ignore_case=search_object.ignore_case,
            limit=search_object.limit,
        )
        AgentLogProxyService.log_view_audit(
            agent_code, "search", f"name={search_object.name}, keywords={search_object.keywords}"
        )
        return ResponseUtil.success(data=result)
    except RuntimeError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
