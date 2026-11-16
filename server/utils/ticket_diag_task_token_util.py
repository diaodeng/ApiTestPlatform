from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from jose import JWTError, jwt

from config.env import JwtConfig
from utils.log_util import logger

# 任务 token 的 audience/type 固定值：与登录 token 隔离，防止互相冒用
_TASK_TOKEN_AUDIENCE = "ticket-diag-mcp"
_TASK_TOKEN_TYPE = "diag_task"


class TicketDiagTaskTokenUtil:
    """
    工单 AI 诊断任务短期 token 工具。

    用途：AI 分析任务下发到 Agent 时随 payload 附带一个绑定 taskId 的短期
    token，Agent 侧的 MCP Server 子进程通过环境变量获得它，回调服务端
    /ticket/ai-diagnosis/mcp/* 接口时以此鉴权。安全边界：

    - 短期有效（默认 2 小时，覆盖任务超时上限 + 重试余量）；
    - 绑定单个 taskId：校验时必须匹配 payload 中的 task_id，任务间不能互用；
    - 与用户登录 token 使用相同密钥但不同 aud/type，登录 token 无法冒充。
    """

    # 默认有效期（分钟）：2 小时
    DEFAULT_EXPIRE_MINUTES = 120

    @classmethod
    def create_task_token(cls, task_id: int | str, expire_minutes: int = DEFAULT_EXPIRE_MINUTES) -> str:
        """
        签发诊断任务 token。
        :param task_id: AI 分析任务ID
        :param expire_minutes: 有效期分钟数
        :return: JWT 字符串
        """
        now = datetime.now(timezone.utc)
        payload = {
            "sub": str(task_id),
            "task_id": str(task_id),
            "aud": _TASK_TOKEN_AUDIENCE,
            "typ": _TASK_TOKEN_TYPE,
            "iat": now,
            "exp": now + timedelta(minutes=expire_minutes),
        }
        return jwt.encode(payload, JwtConfig.jwt_secret_key, algorithm=JwtConfig.jwt_algorithm)

    @classmethod
    def verify_task_token(cls, token: str, task_id: int | str) -> dict[str, Any]:
        """
        校验任务 token 并确认与目标 taskId 绑定。
        :param token: 请求携带的 JWT
        :param task_id: 目标任务ID（必须与 token 中 task_id 一致）
        :return: 解码后的 claims
        :raises ValueError: token 无效、过期或与任务不匹配
        """
        try:
            claims = jwt.decode(
                token,
                JwtConfig.jwt_secret_key,
                algorithms=[JwtConfig.jwt_algorithm],
                audience=_TASK_TOKEN_AUDIENCE,
            )
        except JWTError as e:
            raise ValueError(f"诊断任务token无效：{e}") from e
        if claims.get("typ") != _TASK_TOKEN_TYPE:
            raise ValueError("诊断任务token类型不匹配")
        if str(claims.get("task_id") or "") != str(task_id):
            raise ValueError("诊断任务token与当前任务不匹配")
        return claims

    @classmethod
    def extract_task_id(cls, token: str) -> str | None:
        """
        从 token 中提取 taskId（不校验签名完整性，仅用于日志诊断）。
        :param token: JWT 字符串
        :return: taskId 或 None
        """
        try:
            claims = jwt.decode(
                token,
                JwtConfig.jwt_secret_key,
                algorithms=[JwtConfig.jwt_algorithm],
                audience=_TASK_TOKEN_AUDIENCE,
                options={"verify_exp": False},
            )
            return str(claims.get("task_id") or "") or None
        except JWTError as e:
            logger.warning(f"诊断任务token解析失败：{e}")
            return None
