"""Agent 侧 Git ref 探测请求处理（requestType=13，二期方案B）。

职责：接收服务端下发的探测请求（action=probe），对指定仓库执行只读
`git ls-remote` 返回分支/tag 列表；匹配规则收敛在服务端
（ticket_repo_ref_probe_service + ticket_ref_match_util），Agent 只做
"列引用"这一件事，不做任何智能匹配与回写。

探测目标是服务端下发的 repo_url（或 Agent 本地仓库路径），凭证走本机
凭据管理器（与 AI 分析 bare clone 兜底同要求）。实现完全复用
branch_resolver.list_remote_refs（60s 有界、禁交互凭证、隐藏窗口），
无新增网络/文件语义。
"""

from __future__ import annotations

from loguru import logger

from services.ticket_ai_repos.branch_resolver import list_remote_refs

# requestType=13 的 action 白名单（预留扩展：后续可加 compare 等只读动作）
_SUPPORTED_ACTIONS = ("probe",)


class GitRefProbeService:
    """Git ref 探测执行器：只读 ls-remote，不 fetch、不 clone、不写本地仓库。"""

    @classmethod
    async def handle_request(cls, message_data: dict) -> dict:
        """处理服务端下发的探测请求，返回统一结构结果。

        请求参数：action（当前仅 probe）、repoUrl（远端 Git 地址；也接受
        repo_path 传本地仓库路径，取其 origin）。
        响应结构：成功 {"success": True, "branches": [...], "tags": [...],
        "branchCount": n, "tagCount": m}；失败 {"success": False, "message": ...}。
        """
        action = str(message_data.get("action") or "probe").strip()
        if action not in _SUPPORTED_ACTIONS:
            return {"success": False, "message": f"不支持的 action: {action}（可选 {_SUPPORTED_ACTIONS}）"}
        # 服务端下发键为 repoUrl（camelCase 别名兼容 repo_url）
        target = str(message_data.get("repoUrl") or message_data.get("repo_url") or "").strip()
        if not target:
            return {"success": False, "message": "repoUrl 不能为空"}
        try:
            # 同步阻塞子进程（ls-remote 网络往返），必须进线程池不阻塞事件循环
            import asyncio

            refs = await asyncio.to_thread(list_remote_refs, target)
        except Exception as exc:
            logger.warning(f"Git ref 探测失败: target={target[:200]}, error={exc}")
            return {"success": False, "message": f"探测失败: {exc}"}
        logger.info(
            f"Git ref 探测完成: target={target[:200]}, branches={len(refs.branches)}, tags={len(refs.tags)}"
        )
        return {
            "success": True,
            "branches": list(refs.branches),
            "tags": list(refs.tags),
            "branchCount": len(refs.branches),
            "tagCount": len(refs.tags),
        }
