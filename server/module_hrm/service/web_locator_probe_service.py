"""定位器探针服务：编辑器生成器"验证"按钮的 Agent 下发与结果等待。

设计文档：wiki/features/web-locator-health-and-builder.md §3.1/§5.1。
职责边界：controller 只做协议与鉴权；本服务负责 Agent 校验、命令组装、
跨进程派发（公共工具 agent_send_gateway，勿直调 send_message）、同步等待
响应并解析为响应模型；不做任何数据库写入（探针只读，审计走 log_decorator）。
"""

import uuid
from typing import Any
from urllib.parse import urlsplit

from loguru import logger

from module_hrm.entity.vo.web_case_vo import (
    WebLocatorProbeRequestModel,
    WebLocatorProbeResponseModel,
    WebLocatorProbeResultItemModel,
    WebLocatorProbeSampleModel,
)
from module_qtr.util.agent_send_gateway import send_message_cross_process

# 探针总超时：Agent 侧单选择器解析超时上限 + 导航余量 + WS 往返余量。
# 探针是交互动作，用户在编辑器上等待，超时即报错不重试（前端可手动重发）。
LOCATOR_PROBE_SEND_TIMEOUT_SECONDS = 20

# 探针只允许 http/https 页面；file:// 等协议可能读到 Agent 本地文件，禁止。
_ALLOWED_URL_SCHEMES = {"http", "https"}


class WebLocatorProbeService:
    """定位器探针下发服务（异步）。"""

    @classmethod
    async def probe(
        cls,
        query_db,
        request_model: WebLocatorProbeRequestModel,
        *,
        user_name: str | None = None,
    ) -> WebLocatorProbeResponseModel:
        """执行一次定位器探针，返回逐选择器命中结果。

        实现过程：
        1. 校验 Agent 可用（agent_code 优先，agent_id 兜底）与 URL 协议白名单；
        2. 组装 webui 命令（requestType=3 整型，requestType 用字符串会被客户端
           判"请求类型错误"——与凭证刷新同款契约）经 send_message_cross_process
           下发（进程内直发 → 5008 回落本机 HTTP 网关）；
        3. 同步等待 Agent 响应并从 result 内提取业务数据（顶层自定义键会被
           AgentResponseWebUI pydantic 静默丢弃，业务数据必须放 result 内）；
        4. 拍平为响应模型；Agent 失败响应转换为带 error 的结果项或整体异常消息。
        """
        agent_code = await cls._resolve_agent_code(query_db, request_model)
        if not agent_code:
            raise ValueError("未找到可用的 Agent，请先选择在线 Agent")

        url = (request_model.url or "").strip()
        if url:
            scheme = (urlsplit(url).scheme or "").lower()
            if scheme not in _ALLOWED_URL_SCHEMES:
                raise ValueError(f"探针地址仅支持 http/https 协议：{scheme or '空'}")

        probe_id = uuid.uuid4().hex
        message = {
            # requestType 必须是 webui 的整型值 3（字符串会让客户端弹"请求类型错误"）
            "requestType": 3,
            "command": "locator_probe",
            "probeId": probe_id,
            "url": url,
            "browserSessionId": (request_model.browser_session_id or "").strip(),
            "timeoutMs": int(request_model.timeout_ms),
            "selectors": [
                {
                    "locatorType": item.locator_type,
                    "locatorValue": item.locator_value,
                }
                for item in request_model.selectors
            ],
        }
        logger.info(
            f"下发定位器探针: probe_id={probe_id}, agent_code={agent_code}, "
            f"selectors={len(message['selectors'])}, url={url or '(复用会话当前页)'}"
        )

        response = await send_message_cross_process(
            agent_code, message, timeout_seconds=LOCATOR_PROBE_SEND_TIMEOUT_SECONDS
        )
        return cls._parse_response(response, probe_id)

    @classmethod
    async def _resolve_agent_code(cls, query_db, request_model: WebLocatorProbeRequestModel) -> str:
        """解析目标 Agent 编码：agent_code 直用；agent_id 查详情兜底。"""
        agent_code = str(request_model.agent_code or "").strip()
        if agent_code:
            return agent_code
        if request_model.agent_id:
            # 复用 web_case_service 的解析路径（get_agent_detail_services 内部
            # 查询 Agent 表），这里直接惰性导入避免循环依赖。
            from module_hrm.service.web_case_service import WebCaseService

            agent = await WebCaseService._resolve_agent(query_db, request_model.agent_id, None)
            if agent is not None and getattr(agent, "agent_code", None):
                return str(agent.agent_code)
        return ""

    @classmethod
    def _parse_response(cls, response: Any, probe_id: str) -> WebLocatorProbeResponseModel:
        """把 send_message 响应拍平为探针响应模型。

        Agent webui 响应可能是 AgentResponseWebUI 对象或 dict；业务数据在
        result 内。失败响应（success=False）转 ValueError 由 controller 返回
        明确错误；Agent 侧单选择器解析异常在 result.results[].error 内逐条保留。
        """
        payload = getattr(response, "response", None)
        if payload is None and isinstance(response, dict):
            payload = response
        if payload is None:
            raise ValueError("Agent 响应为空")

        success = bool(
            getattr(payload, "success", False) if not isinstance(payload, dict) else payload.get("success", False)
        )
        message = str(
            getattr(payload, "message", "") if not isinstance(payload, dict) else payload.get("message", "") or ""
        )
        if not success:
            raise ValueError(message or "Agent 探针执行失败")

        body: dict[str, Any] = {}
        result = getattr(payload, "result", None) if not isinstance(payload, dict) else payload.get("result")
        if isinstance(result, dict) and result:
            body = result
        else:
            # 兼容旧形态：data 字段承载业务数据
            data = getattr(payload, "data", None) if not isinstance(payload, dict) else payload.get("data")
            if isinstance(data, dict):
                body = data

        if not body:
            raise ValueError("Agent 未返回探针结果数据")

        raw_results = body.get("results") if isinstance(body.get("results"), list) else []
        result_items: list[WebLocatorProbeResultItemModel] = []
        for raw in raw_results:
            if not isinstance(raw, dict):
                continue
            raw_value = raw.get("locatorValue") or {}
            raw_samples = raw.get("samples") if isinstance(raw.get("samples"), list) else []
            result_items.append(
                WebLocatorProbeResultItemModel(
                    locator_type=str(raw.get("locatorType") or raw.get("locator_type") or ""),
                    locator_value=raw_value if isinstance(raw_value, dict) else {},
                    count=raw.get("count") if isinstance(raw.get("count"), int) else None,
                    samples=[
                        WebLocatorProbeSampleModel(
                            index=int(sample.get("index") or 0),
                            text=str(sample.get("text") or ""),
                            visible=bool(sample.get("visible", False)),
                        )
                        for sample in raw_samples
                        if isinstance(sample, dict)
                    ],
                    error=str(raw.get("error")) if raw.get("error") else None,
                )
            )

        return WebLocatorProbeResponseModel(
            probe_id=str(body.get("probeId") or body.get("probe_id") or probe_id),
            page_url=str(body.get("pageUrl") or body.get("page_url") or ""),
            reused_session=bool(body.get("reusedSession") or body.get("reused_session") or False),
            results=result_items,
        )
