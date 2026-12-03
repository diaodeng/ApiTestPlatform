"""工单仓库 ref 探测自动回填子服务（二期方案B）。

职责：定时任务（或手动触发）经 Agent 对"分支留空的仓库映射"与
"默认分支为空的版本中心记录"执行远端 ref 探测，服务端按
ticket_ref_match_util 的档位规则匹配分支/tag 后回写：

- 映射分支留空 → 写入匹配到的分支（tag 命中写 ``tag:名`` 格式，
  Agent 端 tag: 前缀约定一致）；
- 版本中心 default_branch 为空 → 只沉淀分支（tag 是快照不是分支，
  语义不符时跳过并在结果中说明）。

关键边界：
- **只补缺口不覆盖**：人工已填的分支/默认分支永远不动；
- **规则收敛在服务端**：Agent 只做只读 ls-remote（requestType=13），
  匹配逻辑与 Agent 端 branch_resolver 同档位但独立实现（服务端不能
  import client_new）；
- 探测失败/Agent 不在线的仓跳过并计数，不影响其他仓。
"""

from __future__ import annotations

from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from module_qtr.util.agent_send_gateway import send_message_cross_process
from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.dao.ticket_version_dao import TicketVersionDao
from modules.ticket.entity.do.ticket_do import TicketAiRepoMapping, TicketVersion
from modules.ticket.util.ticket_ref_match_util import match_version_ref

# Agent 探测请求类型（与 client_new RequestTypeEnum.git_ref_probe 保持一致；
# 服务端不 import client_new，模块级 int 常量副本是既有约定）
GIT_REF_PROBE_REQUEST_TYPE = 13

# 单仓探测等待上限（ls-remote 网络往返通常秒级，60s 覆盖慢网络+凭证协商）
DEFAULT_PROBE_TIMEOUT_SECONDS = 60

# 探测响应中分支/tag 列表的合理上限护栏（防异常响应撑爆内存）
_MAX_REF_LIST_SIZE = 5000


class TicketRepoRefProbeService:
    """仓库 ref 探测与缺口回填编排服务（只补空、不覆盖、失败跳过）。"""

    @classmethod
    async def pick_probe_agent_code(cls, db: AsyncSession) -> str:
        """解析探测使用的 Agent 编码：AI 分析配置优先，其次任一在线 Agent。

        复用 TicketAiAnalysisService._resolve_agent_code_async 的既有语义
        （方法内导入避免主服务与子服务互相加载）。
        :param db: 异步数据库会话
        :return: Agent 编码；无可用 Agent 返回空串
        """
        from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

        return await TicketAiAnalysisService._resolve_agent_code_async(db, None)

    @classmethod
    async def probe_repo_refs_async(
        cls,
        db: AsyncSession,
        agent_code: str,
        repo_url: str,
        timeout_seconds: int = DEFAULT_PROBE_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """经 Agent 对指定仓库执行只读 ls-remote，返回归一化的分支/tag 列表。

        实现过程：
        1. 组消息 ``{"requestType": 13, "action": "probe", "repoUrl": ...}``
           经 send_message_cross_process 下发（Celery worker 场景自动回落
           HTTP 网关，与凭证刷新/配置任务同通道）；
        2. 响应归一兼容三种形态（dict / 模型对象 / 非法结构），与
           backend_log_probe_service._normalize_response 同口径；
        3. 分支/tag 列表截断护栏，防止异常响应撑爆内存。

        :param db: 异步数据库会话（当前未直接使用，保留以对齐同域方法签名）
        :param agent_code: 目标 Agent 编码
        :param repo_url: 远端 Git 仓库地址
        :param timeout_seconds: 等待 Agent 响应的超时秒数
        :return: {success, branches, tags, branchCount, tagCount} 或 {success: False, message}
        """
        target = str(repo_url or "").strip()
        if not agent_code:
            return {"success": False, "message": "无可用 Agent"}
        if not target:
            return {"success": False, "message": "repo_url 为空"}
        message = {
            "requestType": GIT_REF_PROBE_REQUEST_TYPE,
            "action": "probe",
            "repoUrl": target,
        }
        try:
            response = await send_message_cross_process(agent_code, message, timeout_seconds=timeout_seconds)
        except Exception as exc:
            logger.warning(f"Git ref 探测下发异常 | repo_url={target[:200]}, error={exc}")
            return {"success": False, "message": f"探测下发异常: {exc}"}
        return cls._normalize_probe_response(response, target)

    @classmethod
    def _normalize_probe_response(cls, response: Any, repo_url: str) -> dict[str, Any]:
        """归一化 Agent 响应为统一结果 dict（不吞错，保留状态码便于排障）。

        response.response 三种形态都兼容（同 backend_log_probe_service 教训）：
        - dict：跨进程 HTTP 网关链路 json.loads 后的载荷；
        - 模型对象（hasattr model_dump）：同进程链路装配的模型；
        - 其他：按失败处理并保留原始 message。
        """
        from module_hrm.enums.enums import AgentResponseEnum

        status_code = getattr(response, "status_code", None)
        if status_code == AgentResponseEnum.SUCCESS.value:
            payload = getattr(response, "response", None)
            if isinstance(payload, dict):
                data = payload
            elif hasattr(payload, "model_dump"):
                data = payload.model_dump(by_alias=True, exclude_none=True)
            else:
                data = None
            if isinstance(data, dict) and data.get("success"):
                branches = [str(item) for item in (data.get("branches") or []) if str(item or "").strip()]
                tags = [str(item) for item in (data.get("tags") or []) if str(item or "").strip()]
                if len(branches) > _MAX_REF_LIST_SIZE:
                    branches = branches[:_MAX_REF_LIST_SIZE]
                if len(tags) > _MAX_REF_LIST_SIZE:
                    tags = tags[:_MAX_REF_LIST_SIZE]
                return {
                    "success": True,
                    "branches": branches,
                    "tags": tags,
                    "branchCount": len(branches),
                    "tagCount": len(tags),
                }
            message = str((data or {}).get("message") or "Agent 返回探测失败")[:300]
            return {"success": False, "message": message}
        message = getattr(response, "message", None) or getattr(response, "response", None) or ""
        return {
            "success": False,
            "errorCode": f"AGENT_STATUS_{status_code}",
            "message": f"Agent 探测失败（status={status_code}）: {str(message)[:300]}",
        }

    @classmethod
    async def run_gap_backfill_async(
        cls,
        db: AsyncSession,
        *,
        batch_size: int = 20,
        timeout_seconds: int = DEFAULT_PROBE_TIMEOUT_SECONDS,
        trigger_source: str = "scheduler",
    ) -> dict[str, Any]:
        """主入口：探测缺口仓库并自动回填映射分支与版本中心默认分支。

        实现过程：
        1. 解析探测 Agent（配置优先→在线兜底），无可用 Agent 整轮跳过；
        2. 汇集缺口：映射分支留空（enabled + repo_url 非空）+ 版本中心
           default_branch 为空（confirmed + enabled）；按 repo_url 合并去重；
        3. 逐仓探测远端 refs → 服务端 match_version_ref 匹配；
        4. 回写（只补空不覆盖）：
           - 映射 branch_name 为空 → 写匹配分支（tag 命中写 ``tag:名``）；
           - 版本 default_branch 为空 → 只写分支（tag 命中跳过并说明）；
        5. 每仓明细进 details 供任务结果审计，失败计数不中断。

        :param db: 异步数据库会话
        :param batch_size: 单轮最多处理的映射/版本缺口数量
        :param timeout_seconds: 单仓探测等待上限（秒）
        :param trigger_source: 触发来源（scheduler/manual），仅用于审计
        :return: {probedRepoCount, filledMappingCount, filledVersionCount,
                  skipCount, skipReasons, details}
        """
        agent_code = await cls.pick_probe_agent_code(db)
        if not agent_code:
            return {
                "probedRepoCount": 0,
                "filledMappingCount": 0,
                "filledVersionCount": 0,
                "skipCount": 0,
                "skipReasons": ["无可用 Agent（配置与在线列表均为空）"],
                "details": [],
            }

        mappings = await TicketAiDao.list_mappings_missing_branch_async(db, limit=max(1, int(batch_size)))
        versions = await TicketVersionDao.list_versions_missing_default_branch_async(
            db, limit=max(1, int(batch_size))
        )
        if not mappings and not versions:
            logger.info("Git ref 自动回填：无分支留空映射、无默认分支缺失版本，本轮无事可做")
            return {
                "probedRepoCount": 0,
                "filledMappingCount": 0,
                "filledVersionCount": 0,
                "skipCount": 0,
                "skipReasons": [],
                "details": [],
            }

        # 按 repo_url 合并去重；同一仓库记录涉及的映射与版本，供一次探测多处回填
        repo_targets: dict[str, dict[str, Any]] = {}
        for mapping in mappings:
            repo_url = str(mapping.repo_url or "").strip()
            if not repo_url:
                continue
            entry = repo_targets.setdefault(
                repo_url, {"mappings": [], "versions": [], "version_keys": set()}
            )
            entry["mappings"].append(mapping)
        for version in versions:
            # 版本中心缺口需要经该项目下任一启用映射拿到 repo_url；版本本身不存仓库地址
            repo_url = await cls._resolve_repo_url_for_version(db, version)
            if not repo_url:
                continue
            entry = repo_targets.setdefault(
                repo_url, {"mappings": [], "versions": [], "version_keys": set()}
            )
            entry["versions"].append(version)
            entry["version_keys"].add(str(version.version_key or ""))

        details: list[dict[str, Any]] = []
        skip_reasons: list[str] = []
        filled_mapping_count = 0
        filled_version_count = 0
        probed_count = 0

        for repo_url, entry in repo_targets.items():
            probe = await cls.probe_repo_refs_async(db, agent_code, repo_url, timeout_seconds)
            if not probe.get("success"):
                skip_count_note = str(probe.get("message") or "探测失败")
                skip_reasons.append(f"{repo_url[:150]}: {skip_count_note}")
                details.append(
                    {
                        "repoUrl": repo_url,
                        "action": "skipped",
                        "reason": skip_count_note,
                    }
                )
                continue
            probed_count += 1
            branches = list(probe.get("branches") or [])
            tags = list(probe.get("tags") or [])
            detail: dict[str, Any] = {
                "repoUrl": repo_url,
                "action": "probed",
                "branchCount": probe.get("branchCount") or 0,
                "tagCount": probe.get("tagCount") or 0,
                "mappingUpdates": [],
                "versionUpdates": [],
            }
            # 映射回填：branch_name 空才写（只补缺口）
            for mapping in entry["mappings"]:
                version_key = await cls._get_version_key_for_mapping(db, mapping)
                matched = match_version_ref(branches, tags, version_key)
                if not matched.name:
                    detail["mappingUpdates"].append(
                        {
                            "mappingId": str(mapping.mapping_id),
                            "result": "no_match",
                            "fallback": "default",
                        }
                    )
                    continue
                # tag 命中按 Agent 端 tag: 前缀约定写入；分支直接写名
                fill_value = f"tag:{matched.name}" if matched.ref_type == "tag" else matched.name
                await TicketAiDao.update_repo_mapping_async(
                    db, mapping.mapping_id, {"branch_name": fill_value}
                )
                filled_mapping_count += 1
                detail["mappingUpdates"].append(
                    {
                        "mappingId": str(mapping.mapping_id),
                        "result": "filled",
                        "refType": matched.ref_type,
                        "source": matched.source,
                        "value": fill_value,
                    }
                )
                logger.info(
                    f"映射分支自动回填 | mapping_id={mapping.mapping_id}, "
                    f"repo_url={repo_url[:150]}, value={fill_value}, source={matched.source}"
                )
            # 版本中心回填：default_branch 空才写；tag 是快照不是分支，跳过
            for version in entry["versions"]:
                matched = match_version_ref(branches, tags, version.version_key)
                if not matched.name:
                    detail["versionUpdates"].append(
                        {
                            "versionId": str(version.version_id),
                            "versionKey": version.version_key,
                            "result": "no_match",
                            "fallback": "default",
                        }
                    )
                    continue
                if matched.ref_type == "tag":
                    detail["versionUpdates"].append(
                        {
                            "versionId": str(version.version_id),
                            "versionKey": version.version_key,
                            "result": "tag_skipped",
                            "reason": "tag 是代码快照，版本中心默认分支只沉淀分支",
                        }
                    )
                    continue
                await TicketVersionDao.update_version(
                    db, version.version_id, {"default_branch": matched.name}
                )
                filled_version_count += 1
                detail["versionUpdates"].append(
                    {
                        "versionId": str(version.version_id),
                        "versionKey": version.version_key,
                        "result": "filled",
                        "source": matched.source,
                        "value": matched.name,
                    }
                )
                logger.info(
                    f"版本中心默认分支自动沉淀 | version_id={version.version_id}, "
                    f"version_key={version.version_key}, branch={matched.name}, source={matched.source}"
                )
            details.append(detail)

        return {
            "probedRepoCount": probed_count,
            "filledMappingCount": filled_mapping_count,
            "filledVersionCount": filled_version_count,
            "skipCount": len(skip_reasons),
            "skipReasons": skip_reasons,
            "details": details,
        }

    @classmethod
    async def _get_version_key_for_mapping(cls, db: AsyncSession, mapping: TicketAiRepoMapping) -> str:
        """经映射的版本中心 ID 取版本标识（versionKey 供档位匹配）。

        版本不存在/版本键为空返回空串——match_version_ref 对空 token 回退
        默认分支档位，不会误匹配。
        :param db: 异步数据库会话
        :param mapping: 仓库映射实体
        :return: 版本标识；取不到返回空串
        """
        version_id = mapping.version_id
        if not version_id:
            return ""
        version = await TicketVersionDao.get_version_by_id(db, int(version_id))
        if not version:
            return ""
        return str(version.version_key or "").strip()

    @classmethod
    async def _resolve_repo_url_for_version(cls, db: AsyncSession, version: TicketVersion) -> str:
        """为默认分支缺失的版本解析可探测的仓库地址。

        版本中心本身不存仓库地址，取该项目下任一启用映射的 repo_url
        （优先默认映射）；无映射的版本无法探测，返回空串由调用方跳过。
        :param db: 异步数据库会话
        :param version: 版本实体
        :return: 仓库地址；取不到返回空串
        """
        from sqlalchemy import select

        stmt = (
            select(TicketAiRepoMapping)
            .where(
                TicketAiRepoMapping.project_id == version.project_id,
                TicketAiRepoMapping.enabled.is_(True),
                TicketAiRepoMapping.repo_url.isnot(None),
                TicketAiRepoMapping.repo_url != "",
            )
            .order_by(TicketAiRepoMapping.is_default.desc(), TicketAiRepoMapping.update_time.desc())
            .limit(1)
        )
        mapping = (await db.execute(stmt)).scalars().first()
        if not mapping:
            return ""
        return str(mapping.repo_url or "").strip()
