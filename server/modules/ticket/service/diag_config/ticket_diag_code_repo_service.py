from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_diag_config_dao import TicketDiagConfigDao, TicketDiagConfigDaoSync
from modules.ticket.entity.do.ticket_diag_config_do import TicketDiagConfigEntry
from modules.ticket.entity.vo.ticket_diag_config_vo import ENTRY_TYPE_RESOURCE
from modules.ticket.service.diag_config.ticket_diag_config_resolve_service import TicketDiagConfigResolveService
from modules.ticket.util.ticket_code_repo_identity_util import normalize_git_repo_identity
from utils.log_util import logger

MAX_CANDIDATE_CODE_REPOS = 100


@dataclass(frozen=True)
class TicketDiagCodeRepo:
    """面向 Agent 的候选仓库事实，不包含任何服务端或 Agent 的本地路径。"""

    repo_url: str
    app_code: str
    purpose: str
    default_branch: str
    title: str
    entry_id: str

    def to_agent_payload(self) -> dict[str, str]:
        """在下发边界序列化候选仓库事实。"""
        return {
            "repoUrl": self.repo_url,
            "appCode": self.app_code,
            "purpose": self.purpose,
            "defaultBranch": self.default_branch,
            "title": self.title,
            "entryId": self.entry_id,
        }


class TicketDiagCodeRepoService:
    """从四层诊断资源中解析本次任务的后端候选代码仓库。"""

    @classmethod
    async def list_candidates_safe_async(
        cls, db: AsyncSession, *, project_id: int, module_code: str, primary_repo_url: str
    ) -> list[TicketDiagCodeRepo]:
        """候选配置不可用时记录原因并退化为空，POS 主仓任务仍可提交。"""
        try:
            return await cls.list_candidates_async(
                db, project_id=project_id, module_code=module_code, primary_repo_url=primary_repo_url
            )
        except Exception as exc:
            logger.warning(f"后端候选仓库解析失败，跳过候选且不影响 POS 主分析: project_id={project_id}, error={exc}")
            return []

    @classmethod
    def list_candidates_safe_sync(
        cls, db: Session, *, project_id: int, module_code: str, primary_repo_url: str
    ) -> list[TicketDiagCodeRepo]:
        """同步分析入口与异步入口保持相同的候选降级语义。"""
        try:
            return cls.list_candidates_sync(
                db, project_id=project_id, module_code=module_code, primary_repo_url=primary_repo_url
            )
        except Exception as exc:
            logger.warning(f"后端候选仓库解析失败，跳过候选且不影响 POS 主分析: project_id={project_id}, error={exc}")
            return []

    @classmethod
    async def list_candidates_async(
        cls, db: AsyncSession, *, project_id: int, module_code: str, primary_repo_url: str
    ) -> list[TicketDiagCodeRepo]:
        """异步解析项目/模块范围内的启用仓库卡，不触碰 Agent 机器文件。"""
        entries = await TicketDiagConfigDao.list_enabled_entries_by_scope(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_RESOURCE
        )
        resolved = TicketDiagConfigResolveService.resolve_resource_entities(entries)
        return cls.select_candidates(resolved, primary_repo_url=primary_repo_url)

    @classmethod
    def list_candidates_sync(
        cls, db: Session, *, project_id: int, module_code: str, primary_repo_url: str
    ) -> list[TicketDiagCodeRepo]:
        """同步创建路径使用相同规则解析候选仓库。"""
        entries = TicketDiagConfigDaoSync.list_enabled_entries_by_scope_sync(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_RESOURCE
        )
        resolved = TicketDiagConfigResolveService.resolve_resource_entities(entries)
        return cls.select_candidates(resolved, primary_repo_url=primary_repo_url)

    @classmethod
    def select_candidates(
        cls, resolved_entries: list[TicketDiagConfigEntry], *, primary_repo_url: str
    ) -> list[TicketDiagCodeRepo]:
        """剔除无效地址、主仓和重复仓库，按作用域解析结果确定候选顺序。"""
        primary_identity = normalize_git_repo_identity(primary_repo_url)
        seen = {primary_identity} if primary_identity else set()
        candidates: list[TicketDiagCodeRepo] = []
        for entry in resolved_entries:
            if entry.resource_type != "code_repo":
                continue
            try:
                content = json.loads(entry.content or "{}")
            except ValueError:
                logger.warning(f"诊断仓库卡内容不是合法 JSON，跳过候选 entry_id={entry.entry_id}")
                continue
            if not isinstance(content, dict):
                continue
            repo_url = str(content.get("repoUrl") or content.get("repo_url") or "").strip()
            identity = normalize_git_repo_identity(repo_url)
            if not identity:
                logger.info(f"诊断仓库卡未填写合法地址，跳过候选 entry_id={entry.entry_id}")
                continue
            if identity in seen:
                logger.info(f"诊断仓库与主仓或已有候选重复，跳过 entry_id={entry.entry_id}")
                continue
            seen.add(identity)
            candidates.append(
                TicketDiagCodeRepo(
                    repo_url=repo_url,
                    app_code=str(content.get("appCode") or content.get("app_code") or "").strip(),
                    purpose=str(content.get("purpose") or content.get("description") or "").strip(),
                    default_branch=str(content.get("defaultBranch") or content.get("default_branch") or "").strip(),
                    title=str(entry.title or "").strip(),
                    entry_id=str(entry.entry_id),
                )
            )
            if len(candidates) >= MAX_CANDIDATE_CODE_REPOS:
                logger.warning(f"诊断候选仓库超过下发上限 {MAX_CANDIDATE_CODE_REPOS}，其余配置未下发")
                break
        return candidates
