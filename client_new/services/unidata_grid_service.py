"""生产查询执行节点服务（requestType=10，与服务端 RequestTypeEnum.unidata_grid 对齐）。

职责：接收服务端派发的大数据网关请求，在本机（用户电脑，与生产网关网络可达，
见 wiki/features/unidata-grid-worker.md）代为执行并回传结果。

安全边界：
- 仅允许转发 /api/v1/ 前缀的大数据网关接口（白名单，防止被当作通用 HTTP 代理）；
- 鉴权头（如 Authorization: Bearer <API Key>）由服务端按统一凭证投影经 TLS 下发，
  仅在内存中使用：不落盘、不写日志、不回传给服务端以外的任何地方；
- SQL 与结果只在内存中透传，日志只记路径/状态码/耗时，不记录请求体（避免 SQL 进本机日志）。
"""
import time

import httpx
from loguru import logger

# 允许代执行的网关路径前缀
ALLOWED_PATH_PREFIX = "/api/v1/"
# 读超时上限（服务端派单超时=查询超时+缓冲，此处再兜底钳制）
MAX_TIMEOUT_SECONDS = 900.0
# 进程内累计执行次数（供客户端状态展示与排障）
executed_count = 0


class UnidataGridService:
    """生产查询执行节点：网关请求代执行器。"""

    @classmethod
    async def handle_request(cls, message_data: dict) -> dict:
        """服务端命令入口（requestType=10）。

        :param message_data: 去掉 requestType/request_id 后的载荷
                             {action, gateway_request: {base_url, headers, method, path, params, json, timeout_seconds}}
        :return: {success, message, data: {status_code, body, elapsed_ms}}
        """
        action = (message_data or {}).get("action", "")
        if action == "ping":
            # 服务端能力探测：只回一个最轻量的存活应答，不访问任何网关
            return {"success": True, "message": "pong"}
        if action != "gateway_request":
            logger.warning(f"执行节点收到未知 action: {action}")
            return {"success": False, "message": f"未知 action: {action}"}
        request = message_data.get("gateway_request") if isinstance(message_data.get("gateway_request"), dict) else {}
        base_url = str((request or {}).get("base_url") or "").strip()
        headers = request.get("headers") if isinstance(request.get("headers"), dict) else {}
        path = str((request or {}).get("path") or "").strip()
        method = str((request or {}).get("method") or "GET").upper()
        params = request.get("params") if isinstance(request.get("params"), dict) else None
        json_body = request.get("json") if isinstance(request.get("json"), dict) else None
        try:
            timeout_seconds = min(max(float((request or {}).get("timeout_seconds") or 630.0), 1.0), MAX_TIMEOUT_SECONDS)
        except (TypeError, ValueError):
            timeout_seconds = 630.0
        if not base_url.startswith(("http://", "https://")):
            return {"success": False, "message": "网关地址缺失或不合法"}
        if not path.startswith(ALLOWED_PATH_PREFIX):
            return {"success": False, "message": f"仅允许代执行 {ALLOWED_PATH_PREFIX} 前缀的大数据网关接口"}
        started = time.monotonic()
        try:
            # 连接建立用短超时快速失败（网络不通时不长时间挂起），读超时跟随查询超时
            timeout = httpx.Timeout(connect=10.0, read=timeout_seconds, write=30.0, pool=30.0)
            async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout) as client:
                response = await client.request(method, path, params=params, json=json_body)
        except httpx.HTTPError as exc:
            logger.warning(f"执行节点访问大数据网关失败: path={path} error={type(exc).__name__}: {exc}")
            return {"success": False, "message": f"无法访问大数据网关（{type(exc).__name__}）：{exc}"}
        elapsed_ms = int((time.monotonic() - started) * 1000)
        global executed_count
        executed_count += 1
        # 日志脱敏：只记方法/路径/状态/耗时，不记鉴权头与请求体（SQL）
        logger.info(f"执行节点已代执行网关请求: method={method} path={path} status={response.status_code} elapsedMs={elapsed_ms}")
        return {
            "success": True,
            "message": "",
            "data": {
                "status_code": response.status_code,
                "body": cls._parse_body(response),
                "elapsed_ms": elapsed_ms,
            },
        }

    @classmethod
    def _parse_body(cls, response: httpx.Response):
        """解析网关响应体：JSON 优先，非 JSON（如 HTML 错误页）截断为文本。"""
        try:
            return response.json()
        except ValueError:
            return (response.text or "")[:2000]
