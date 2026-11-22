from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_diag_config_dao import TicketDiagConfigDao, TicketDiagConfigDaoSync
from modules.ticket.entity.do.ticket_diag_config_do import TicketDiagConfigEntry
from modules.ticket.entity.vo.ticket_diag_config_vo import (
    ENTRY_TYPE_KNOWLEDGE,
    ENTRY_TYPE_RESOURCE,
    SCOPE_PRIORITY,
    TicketDiagModuleContextModel,
)
from utils.log_util import logger


class TicketDiagConfigResolveService:
    """
    诊断配置解析合并服务。

    职责：把散落在四层作用域的条目按解析规则合并成单份模块上下文：
    - resource 类按 resource_key 高层覆盖低层（module_project > module_common > project > global）；
    - knowledge 类四层全量合并，按 sort 与标题排序；
    - 字段字典按资源中的 db_key 集合 + 模块编码筛选。
    结果供 prompt 注入与（后续）MCP 查询共用。
    """

    # 资源覆盖优先级排序用的比较键：列表按作用域优先级升序，合并时后者覆盖前者
    @classmethod
    async def resolve_module_context(
        cls,
        db: AsyncSession,
        *,
        project_id: int,
        module_code: str,
    ) -> TicketDiagModuleContextModel:
        """
        异步解析模块诊断上下文。
        :param db: 异步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :return: 合并后的模块上下文
        """
        resource_entries = await TicketDiagConfigDao.list_enabled_entries_by_scope(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_RESOURCE
        )
        knowledge_entries = await TicketDiagConfigDao.list_enabled_entries_by_scope(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_KNOWLEDGE
        )
        return cls._build_context(resource_entries, knowledge_entries, project_id, module_code)

    @classmethod
    def resolve_module_context_sync(
        cls,
        db: Session,
        *,
        project_id: int,
        module_code: str,
    ) -> TicketDiagModuleContextModel:
        """
        同步解析模块诊断上下文（AI 分析同步组装路径使用）。
        :param db: 同步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :return: 合并后的模块上下文
        """
        resource_entries = TicketDiagConfigDaoSync.list_enabled_entries_by_scope_sync(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_RESOURCE
        )
        knowledge_entries = TicketDiagConfigDaoSync.list_enabled_entries_by_scope_sync(
            db, project_id=project_id, module_code=module_code, entry_type=ENTRY_TYPE_KNOWLEDGE
        )
        return cls._build_context(resource_entries, knowledge_entries, project_id, module_code)

    @classmethod
    def _build_context(
        cls,
        resource_entries: list[TicketDiagConfigEntry],
        knowledge_entries: list[TicketDiagConfigEntry],
        project_id: int,
        module_code: str,
    ) -> TicketDiagModuleContextModel:
        """
        合并资源与知识条目并构建上下文模型。
        :param resource_entries: 作用域链内全部 resource 条目
        :param knowledge_entries: 作用域链内全部 knowledge 条目
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :return: 模块上下文
        """
        resolved_resources = cls._resolve_resource_entries(resource_entries)
        knowledge_rows = [
            cls._entry_to_row(entry)
            for entry in cls._sort_entries(knowledge_entries)
        ]
        return TicketDiagModuleContextModel(
            project_id=project_id,
            module_code=module_code,
            resolved_entries=resolved_resources,
            knowledge_entries=knowledge_rows,
            db_dict=[],
            config_digest=cls._build_digest(resolved_resources, knowledge_rows),
        )

    @classmethod
    def resolve_resource_entities(cls, entries: list[TicketDiagConfigEntry]) -> list[TicketDiagConfigEntry]:
        """按作用域优先级与同层排序选出生效的 ORM 资源条目，供其他子服务复用。"""
        ordered = sorted(
            entries,
            key=lambda e: (-SCOPE_PRIORITY.get(e.scope_type, 0), e.sort or 0, str(e.entry_id)),
        )
        selected: dict[str, TicketDiagConfigEntry] = {}
        for entry in ordered:
            selected.setdefault(cls._resource_merge_key(entry), entry)
        return list(selected.values())

    @classmethod
    def _resolve_resource_entries(cls, entries: list[TicketDiagConfigEntry]) -> list[dict[str, Any]]:
        """
        按 resource_key 高层覆盖低层合并资源条目。
        同键不同作用域时优先级高者生效；同键同作用域时按 sort 小者生效（先写者保留）。
        :param entries: 全部启用 resource 条目
        :return: 生效资源行列表
        """
        selected = cls.resolve_resource_entities(entries)
        overridden_sources: dict[str, list[str]] = {}
        selected_ids = {entry.entry_id for entry in selected}
        for entry in entries:
            key = cls._resource_merge_key(entry)
            if entry.entry_id in selected_ids:
                continue
            overridden_sources.setdefault(key, []).append(entry.scope_type)
        merged = {cls._resource_merge_key(entry): cls._entry_to_row(entry) for entry in selected}
        result = []
        for key, row in merged.items():
            if overridden_sources.get(key):
                # 标注被覆盖来源，管理页与调试时可见
                row = {**row, "overriddenSources": overridden_sources[key]}
            result.append(row)
        # 输出按作用域优先级降序 + 标题排序，最具体的在前
        result.sort(
            key=lambda r: (-SCOPE_PRIORITY.get(r.get("scopeType") or "", 0), str(r.get("title") or ""))
        )
        return result

    @classmethod
    def _resource_merge_key(cls, entry: TicketDiagConfigEntry) -> str:
        """
        计算资源覆盖合并键。
        :param entry: 资源条目
        :return: resource_type + resource_key 的合并键
        """
        resource_type = (entry.resource_type or "").strip()
        resource_key = (entry.resource_key or "").strip() or (entry.title or "").strip()
        return f"{resource_type}::{resource_key}"

    @classmethod
    def _sort_entries(cls, entries: list[TicketDiagConfigEntry]) -> list[TicketDiagConfigEntry]:
        """
        知识条目排序：sort 升序、创建时间倒序。
        :param entries: 知识条目
        :return: 排序后的列表
        """
        return sorted(entries, key=lambda e: (e.sort or 0, -(e.create_time.timestamp() if e.create_time else 0)))

    @classmethod
    def _entry_to_row(cls, entry: TicketDiagConfigEntry) -> dict[str, Any]:
        """
        条目转输出行（camelCase 与前端约定一致）。
        resource 类 content 反序列化为对象；knowledge 类保持 Markdown 原文。
        :param entry: 条目实体
        :return: 输出行
        """
        content: Any = entry.content
        if (entry.entry_type or "").strip() == ENTRY_TYPE_RESOURCE:
            try:
                content = json.loads(entry.content) if entry.content else {}
            except ValueError:
                # 存量脏数据兜底：反序列化失败时保留原文并标记，不让分析链路中断
                logger.warning(f"诊断配置条目 content JSON 解析失败，entry_id={entry.entry_id}")
                content = {"_raw": entry.content, "_parseError": True}
        return {
            "entryId": str(entry.entry_id),
            "scopeType": entry.scope_type,
            "projectId": str(entry.project_id) if entry.project_id else "0",
            "moduleCode": entry.module_code,
            "entryType": entry.entry_type,
            "resourceType": entry.resource_type,
            "resourceKey": entry.resource_key,
            "title": entry.title,
            "content": content,
            "tags": entry.tags,
            "sourceUrl": entry.source_url,
            "sort": entry.sort,
        }

    @classmethod
    def collect_db_keys(cls, resolved_resources: list[dict[str, Any]]) -> list[str]:
        """
        从生效资源中收集字段字典需要加载的 db_key 集合。
        database/sqlite 资源的 content.db_key 即字典的 db_key。
        :param resolved_resources: 生效资源行
        :return: 去重后的 db_key 列表
        """
        keys: list[str] = []
        for row in resolved_resources:
            if (row.get("resourceType") or "") not in ("database", "sqlite"):
                continue
            content = row.get("content")
            if isinstance(content, dict):
                db_key = str(content.get("dbKey") or content.get("db_key") or "").strip()
                if db_key and db_key not in keys:
                    keys.append(db_key)
        return keys

    @classmethod
    def _build_digest(cls, resolved_resources: list[dict[str, Any]], knowledge_rows: list[dict[str, Any]]) -> str:
        """对实际生效内容做稳定摘要；修改正文或字段字典时指纹必须变化。"""
        rows = resolved_resources + knowledge_rows
        if not rows:
            return ""
        # 覆盖来源只供预览标注，不属于 AI 实际生效正文；排序固定以防数据库返回顺序抖动。
        material = [
            {key: value for key, value in row.items() if key != "overriddenSources"}
            for row in rows
        ]
        material.sort(key=lambda row: (row.get("entryType", ""), row.get("entryId", "")))
        text = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def _refresh_digest_with_dict(cls, context: TicketDiagModuleContextModel) -> None:
        """字段字典增删改也属于配置版本，按当前生效字典内容重算摘要。"""
        if not context.db_dict:
            return
        material = {
            "entriesDigest": context.config_digest,
            "dbDict": sorted(
                context.db_dict,
                key=lambda row: (row.get("dbKey", ""), row.get("tableName", ""), row.get("columnName", "")),
            ),
        }
        text = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
        context.config_digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]

    @classmethod
    async def attach_db_dict(
        cls,
        db: AsyncSession,
        context: TicketDiagModuleContextModel,
    ) -> TicketDiagModuleContextModel:
        """
        按上下文中收集到的 db_key 加载字段字典行（异步）。
        :param db: 异步会话
        :param context: 已解析的模块上下文
        :return: 填充 db_dict 后的上下文
        """
        db_keys = cls.collect_db_keys(context.resolved_entries)
        rows = await TicketDiagConfigDao.list_enabled_dict_by_db_keys(db, db_keys, context.module_code)
        context.db_dict = [cls._dict_to_row(row) for row in rows]
        cls._refresh_digest_with_dict(context)
        return context

    @classmethod
    def attach_db_dict_sync(cls, db: Session, context: TicketDiagModuleContextModel) -> TicketDiagModuleContextModel:
        """
        按上下文中收集到的 db_key 加载字段字典行（同步）。
        :param db: 同步会话
        :param context: 已解析的模块上下文
        :return: 填充 db_dict 后的上下文
        """
        db_keys = cls.collect_db_keys(context.resolved_entries)
        rows = TicketDiagConfigDaoSync.list_enabled_dict_by_db_keys_sync(db, db_keys, context.module_code)
        context.db_dict = [cls._dict_to_row(row) for row in rows]
        cls._refresh_digest_with_dict(context)
        return context

    @classmethod
    def _dict_to_row(cls, row) -> dict[str, Any]:
        """
        字典实体转输出行。
        :param row: TicketDiagDbColumnDict 实体
        :return: 输出行
        """
        return {
            "dictId": str(row.dict_id),
            "dbKey": row.db_key,
            "tableName": row.table_name,
            "columnName": row.column_name,
            "columnType": row.column_type,
            "columnDesc": row.column_desc,
            "enumValues": row.enum_values,
            "relatedModuleCodes": row.related_module_codes,
        }
