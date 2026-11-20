from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.entity.vo.ticket_diag_config_vo import (
    RESOURCE_TYPE_BACKEND_APP,
    RESOURCE_TYPE_CODE_REPO,
    RESOURCE_TYPE_DATABASE,
    RESOURCE_TYPE_IDENTIFIER,
    RESOURCE_TYPE_PLAYBOOK,
    RESOURCE_TYPE_POS_LOG_PROFILE,
    RESOURCE_TYPE_SQLITE,
    TicketDiagPromptInjectionModel,
)
from modules.ticket.service.diag_config.ticket_diag_config_resolve_service import TicketDiagConfigResolveService
from utils.log_util import logger

# prompt 注入总预算（字符数）：超出按优先级裁剪
PROMPT_BUDGET_CHARS = 8000
# 字段字典注入口径（2026-11-17 按需化）：摘录只放库/表级描述行，字段明细全走
# get_database_schema 按需检索——全字段表格动辄数千字符且 AI 实际用不到几行
DB_DICT_SHOW_COLUMN_DETAIL = False
# 排查知识注入口径（2026-11-17 按需化）：摘录只放标题清单（引导 search_knowledge
# 按需取正文），top3 全文动辄占满预算且大部分与当前工单无关
KNOWLEDGE_MAX_ITEMS = 5


class TicketDiagConfigPromptService:
    """
    诊断配置 prompt 注入服务。

    把解析后的模块上下文渲染成三段 Markdown 段落（资源清单/字段字典摘录/
    排查知识），在 AI 分析 _build_prompt 中追加注入。所有段落有字符预算，
    超出按优先级裁剪，避免配置膨胀挤占分析上下文。
    """

    @classmethod
    async def build_injection_async(
        cls,
        db,
        *,
        project_id: int,
        module_code: str,
    ) -> TicketDiagPromptInjectionModel:
        """
        异步构建注入段落：解析 + 字典加载 + 渲染一步完成。
        :param db: 异步会话（AsyncSession）
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :return: 三段落注入模型
        """
        context = await TicketDiagConfigResolveService.resolve_module_context(
            db, project_id=project_id, module_code=module_code
        )
        context = await TicketDiagConfigResolveService.attach_db_dict(db, context)
        return cls.render_injection(context)

    @classmethod
    def build_injection_sync(
        cls,
        db: Session,
        *,
        project_id: int,
        module_code: str,
    ) -> TicketDiagPromptInjectionModel:
        """
        同步构建注入段落：解析 + 字典加载 + 渲染一步完成。
        :param db: 同步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :return: 三段落注入模型
        """
        context = TicketDiagConfigResolveService.resolve_module_context_sync(
            db, project_id=project_id, module_code=module_code
        )
        TicketDiagConfigResolveService.attach_db_dict_sync(db, context)
        return cls.render_injection(context)

    @classmethod
    def join_injection_blocks(cls, diag_injection: dict[str, Any] | None, *, mcp_enabled: bool = True) -> str:
        """
        把注入模型的三段落拼成单个 Markdown 块（供 _build_prompt 消费）。
        空配置返回空串，保证 prompt 结构与未注入版本一致。
        :param diag_injection: TicketDiagPromptInjectionModel 的 dict/模型
        :param mcp_enabled: 本次任务是否启用 MCP 自助取证；未启用时剔除引用
            search_knowledge/get_database_schema/list_datastore_sources/query_datastore
            等 MCP 工具的尾注指引，避免 AI 尝试调用不存在的工具（悬空引用）。
        :return: 拼接后的 Markdown 文本，无内容时为空串
        """
        if not diag_injection:
            return ""
        if isinstance(diag_injection, TicketDiagPromptInjectionModel):
            model = diag_injection
        elif isinstance(diag_injection, str):
            # 已拼接过的完整文本（幂等保护）：直接原样返回
            return diag_injection
        else:
            try:
                model = TicketDiagPromptInjectionModel.model_validate(diag_injection)
            except ValueError:
                logger.warning("诊断配置注入段落快照格式异常，跳过注入")
                return ""
        blocks = [model.resource_section, model.db_dict_section, model.knowledge_section]
        if not mcp_enabled:
            blocks = [cls._strip_mcp_tool_references(block) for block in blocks]
        text = "\n\n".join(block for block in blocks if block and block.strip()).strip()
        if not text:
            return ""
        return (
            "## 模块诊断知识（资源清单 / 字段字典 / 排查经验）\n\n"
            "以下内容由平台配置中心提供，是当前工单所属项目与模块的业务事实，"
            "排查时优先参考，但仍需结合日志与代码验证。\n\n"
            f"{text}"
        )

    # MCP 未启用时需要从注入段落中剔除的工具名引用（悬空引用防御）
    _MCP_TOOL_NAME_PATTERN = re.compile(
        r"(search_knowledge|get_database_schema|list_datastore_sources|query_datastore|pull_pos_logs|pull_backend_logs)"
    )

    @classmethod
    def _strip_mcp_tool_references(cls, block: str) -> str:
        """
        剔除注入段落中引用 MCP 工具的尾注/指引行。
        实现过程：按行检查，包含 MCP 工具名的"指引类"行（如"正文通过
        search_knowledge 工具按关键词检索获取"）直接删除；资源清单正文
        不含工具名，不受影响。get_database_schema 按需查询指引、数据库
        自助查询指引在 MCP 关闭时同样无意义，一并剔除。
        :param block: 单段注入文本
        :return: 剔除后的文本
        """
        if not block or not cls._MCP_TOOL_NAME_PATTERN.search(block):
            return block
        kept_lines = [
            line
            for line in block.splitlines()
            if not cls._MCP_TOOL_NAME_PATTERN.search(line)
        ]
        return "\n".join(kept_lines).strip()

    @classmethod
    def render_injection(cls, context) -> TicketDiagPromptInjectionModel:
        """
        渲染注入段落。
        :param context: TicketDiagModuleContextModel 模块上下文
        :return: 三段落注入模型
        """
        if not context.resolved_entries and not context.knowledge_entries and not context.db_dict:
            return TicketDiagPromptInjectionModel(config_digest="")
        resource_section = cls._render_resource_section(context.resolved_entries)
        db_dict_section = cls._render_db_dict_section(context.db_dict)
        knowledge_section = cls._render_knowledge_section(context.knowledge_entries)
        return TicketDiagPromptInjectionModel(
            resource_section=resource_section,
            db_dict_section=db_dict_section,
            knowledge_section=knowledge_section,
            config_digest=context.config_digest,
        )

    @classmethod
    def _render_resource_section(cls, resources: list[dict[str, Any]]) -> str:
        """
        渲染资源清单段落：按资源类型分组输出，后端应用/数据库/POS档案/业务标识。
        :param resources: 生效资源行
        :return: Markdown 段落，无资源时空串
        """
        if not resources:
            return ""
        type_order = [
            (RESOURCE_TYPE_BACKEND_APP, "后端应用"),
            (RESOURCE_TYPE_DATABASE, "数据库"),
            (RESOURCE_TYPE_SQLITE, "POS本地库"),
            (RESOURCE_TYPE_POS_LOG_PROFILE, "POS日志档案"),
            (RESOURCE_TYPE_CODE_REPO, "代码仓库"),
            (RESOURCE_TYPE_IDENTIFIER, "业务标识"),
        ]
        lines: list[str] = []
        for resource_type, label in type_order:
            rows = [r for r in resources if (r.get("resourceType") or "") == resource_type]
            if not rows:
                continue
            lines.append(f"### {label}")
            if resource_type == RESOURCE_TYPE_CODE_REPO:
                # 代码仓库挂应用渲染：声明了 appCode 的仓库并入对应应用行下，
                # 未声明的保持独立行，AI 直接看到"应用→仓库"对应关系
                lines.extend(cls._render_code_repo_section(rows))
            else:
                for row in rows:
                    line = cls._render_resource_row(row)
                    if line:
                        lines.append(line)
        # Playbook 段落（阶段四）：结构化排查步骤清单，正交旁路——无条目时整段缺席，
        # 行为与未实施前完全一致
        playbook_text = cls._render_playbook_section(
            [r for r in resources if (r.get("resourceType") or "") == RESOURCE_TYPE_PLAYBOOK]
        )
        if playbook_text:
            lines.append(playbook_text)
        text = "\n".join(lines).strip()
        return text[:PROMPT_BUDGET_CHARS]

    @classmethod
    def _render_code_repo_section(cls, rows: list[dict[str, Any]]) -> list[str]:
        """
        渲染代码仓库清单：声明了 appCode 的仓库挂到对应应用行下，未声明的独立成行。
        仓库地址/默认分支/用途为机器可读事实字段，存在时追加展示，帮助 AI 精确定位
        "应用↔仓库↔分支"对应关系（分支解析仍以仓库映射表为准，此处仅认知参考）。
        :param rows: code_repo 资源行
        :return: 渲染行列表
        """
        attached: dict[str, list[str]] = {}
        standalone: list[str] = []
        for row in rows:
            content = row.get("content")
            content_map = content if isinstance(content, dict) else {}
            app_code = str(content_map.get("appCode") or content_map.get("app_code") or "").strip()
            title = str(row.get("title") or "").strip()
            description = str(content_map.get("description") or content_map.get("desc") or "").strip()
            purpose = str(content_map.get("purpose") or "").strip()
            repo_url = str(content_map.get("repoUrl") or content_map.get("repo_url") or "").strip()
            default_branch = str(content_map.get("defaultBranch") or content_map.get("default_branch") or "").strip()
            scope_label = str(row.get("scopeType") or "").strip()
            repo_line = f"**{title}**"
            # 用途说明优先于通用描述：purpose 是人工沉淀的"什么时候用这个仓库"语义
            if purpose:
                repo_line += f"—— {purpose}"
            elif description:
                repo_line += f"—— {description}"
            # 机器可读事实：仓库地址与默认分支（存在才追加，避免空字段噪音）
            fact_parts = []
            if repo_url:
                fact_parts.append(f"仓库={repo_url}")
            if default_branch:
                fact_parts.append(f"默认分支={default_branch}")
            if fact_parts:
                repo_line += f" [{'，'.join(fact_parts)}]"
            if scope_label:
                repo_line += f"（来源：{scope_label}）"
            if app_code:
                attached.setdefault(app_code, []).append(repo_line)
            else:
                standalone.append(f"- {repo_line}")
        lines: list[str] = []
        if standalone:
            lines.extend(standalone)
        for app_code, repo_lines in attached.items():
            lines.append(f"- 应用 `{app_code}` 关联仓库：")
            lines.extend(f"  - {text}" for text in repo_lines)
        return lines

    @classmethod
    def _render_playbook_section(cls, playbooks: list[dict[str, Any]]) -> str:
        """
        渲染 Playbook 段落：结构化排查步骤（适用场景 + 有序步骤清单）。

        注入口径（按需化）：只注入标题/适用场景/步骤标题与一行要点，AI 判断
        场景匹配后按步骤执行；步骤 detail 过长时截断，防止多 Playbook 挤爆预算。
        :param playbooks: playbook 资源行
        :return: Markdown 段落，无条目时空串
        """
        if not playbooks:
            return ""
        lines: list[str] = ["", "### 排查手册（Playbook）", ""]
        lines.append(
            "以下为人工沉淀的排查步骤清单；若工单场景与「适用」描述匹配，建议按步骤顺序取证，"
            "步骤中的取证手段可结合现有工具（日志拉取/后端探查/数据库查询）执行："
        )
        for row in playbooks[:5]:
            title = str(row.get("title") or "").strip()
            content = row.get("content")
            if not isinstance(content, dict):
                continue
            applies_to = str(content.get("appliesTo") or content.get("applies_to") or "").strip()
            head = f"- **{title}**"
            if applies_to:
                head += f"（适用：{applies_to}）"
            lines.append(head)
            steps = content.get("steps")
            if not isinstance(steps, list):
                continue
            for idx, step in enumerate(steps[:10], start=1):
                if not isinstance(step, dict):
                    continue
                step_title = str(step.get("title") or "").strip()
                if not step_title:
                    continue
                detail = str(step.get("detail") or step.get("Detail") or "").strip()
                tool_hints = step.get("toolHints") or step.get("tool_hints") or []
                hint_text = ""
                if isinstance(tool_hints, list) and tool_hints:
                    hint_text = f"[手段：{'、'.join(str(h) for h in tool_hints[:3])}]"
                detail_text = f"：{detail[:120]}" if detail else ""
                lines.append(f"  {idx}. {step_title}{hint_text}{detail_text}")
        return "\n".join(lines).strip()

    @classmethod
    def _render_resource_row(cls, row: dict[str, Any]) -> str:
        """
        渲染单条资源行：标题 + 描述 + 关键属性。
        :param row: 资源行
        :return: Markdown 行
        """
        title = str(row.get("title") or "").strip()
        content = row.get("content")
        parts = [f"- **{title}**"]
        if isinstance(content, dict):
            # 关键标识优先：应用编码/数据库名/标识名
            for key, label in (
                ("appCode", "应用编码"),
                ("app_code", "应用编码"),
                ("dbKey", "数据库标识"),
                ("db_key", "数据库标识"),
                ("name", "标识名"),
            ):
                value = str(content.get(key) or "").strip()
                if value and (key not in ("appCode", "dbKey") or value not in parts[-1]):
                    parts.append(f"{label}={value}")
                    break
            description = str(content.get("description") or content.get("desc") or "").strip()
            if description:
                parts.append(f"—— {description}")
        # 标注来源作用域，帮助 AI 判断可信度与排查范围
        parts.append(f"（来源：{row.get('scopeType')}）")
        return " ".join(parts)

    @classmethod
    def _render_db_dict_section(cls, db_dict: list[dict[str, Any]]) -> str:
        """
        渲染字段字典摘录段落（按需化口径）。

        只输出库级/表级描述行 + 字段总量统计，字段明细不再注入（全量表格动辄
        数千字符，AI 实际用到的只有几行）——需要字段时通过 get_database_schema
        工具按 db_key/table_name 按需查询，与 MCP 自助取证工具闭环。
        :param db_dict: 字典行
        :return: Markdown 段落，无数据时空串
        """
        if not db_dict:
            return ""
        lines: list[str] = []
        # 先输出库级与表级描述行，再统计字段行
        specials = [r for r in db_dict if r.get("columnName") in ("__db__", "__table__")]
        columns = [r for r in db_dict if r.get("columnName") not in ("__db__", "__table__")]
        for row in specials:
            scope_label = "库" if row.get("columnName") == "__db__" else "表"
            lines.append(f"- [{scope_label}] {row.get('dbKey')}.{row.get('tableName')}：{row.get('columnDesc')}")
        if columns:
            table_count: dict[str, int] = {}
            for row in columns:
                table_key = f"{row.get('dbKey')}.{row.get('tableName')}"
                table_count[table_key] = table_count.get(table_key, 0) + 1
            lines.append("")
            lines.append(
                "字段明细不内嵌（共 "
                + str(len(columns))
                + " 个字段，"
                + "、".join(f"{k}({v})" for k, v in table_count.items())
                + "），需要时通过 get_database_schema 工具按 dbKey/table 查询。"
            )
        if not DB_DICT_SHOW_COLUMN_DETAIL:
            text = "\n".join(lines).strip()
            # 追加数据库自助查询指引（阶段四）：其中部分 dbKey 可能同时开放了
            # AI 只读查询（数据源配置开启），真实可查清单由 list_datastore_sources
            # 工具返回——prompt 只给指引不内嵌连接信息，保持与库配置解耦。
            query_hint = (
                "如需查询业务数据佐证（订单/支付/库存状态等），可先用 list_datastore_sources "
                "查看当前授权的可查询数据库，再用 query_datastore(dbKey=..., sql=...) "
                "执行只读查询（单条 SELECT，写操作被拒绝）。"
            )
            return (text + "\n\n" + query_hint).strip()[:PROMPT_BUDGET_CHARS] if text else query_hint
        # 历史全字段路径保留（配置开关打开时恢复旧行为）
        shown = columns[:40]
        if shown:
            lines.append("")
            lines.append("| 库 | 表 | 字段 | 类型 | 含义 | 枚举 |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for row in shown:
                enum_text = cls._render_enum(row.get("enumValues"))
                lines.append(
                    f"| {row.get('dbKey')} | {row.get('tableName')} | {row.get('columnName')} "
                    f"| {row.get('columnType')} | {row.get('columnDesc')} | {enum_text} |"
                )
        text = "\n".join(lines).strip()
        return text[:PROMPT_BUDGET_CHARS]

    @classmethod
    def _render_enum(cls, enum_values: Any) -> str:
        """
        渲染枚举值列表为紧凑文本。
        :param enum_values: 枚举值 [{"value":"4","meaning":"..."}]
        :return: "4=含义; 1=含义" 形式文本
        """
        if not enum_values or not isinstance(enum_values, list):
            return ""
        parts = [
            f"{item.get('value')}={item.get('meaning')}"
            for item in enum_values[:6]
            if isinstance(item, dict)
        ]
        return "; ".join(parts)

    @classmethod
    def _render_knowledge_section(cls, knowledge: list[dict[str, Any]]) -> str:
        """
        渲染排查知识段落（按需化口径）：只输出标题清单引导按需检索。

        top3 全文注入动辄占满预算且大部分与当前工单无关；标题清单让 AI 知道
        有哪些经验条目，正文通过 search_knowledge 工具按关键词取，与 MCP
        自助取证工具闭环。
        :param knowledge: 知识行
        :return: Markdown 段落，无知识时空串
        """
        if not knowledge:
            return ""
        lines: list[str] = []
        shown_count = 0
        for row in knowledge[:KNOWLEDGE_MAX_ITEMS]:
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            shown_count += 1
            lines.append(f"- {title}")
        if shown_count == 0:
            return ""
        lines.append(
            "以上为排查经验标题清单，正文不内嵌；需要某条经验的详细内容时，"
            "通过 search_knowledge 工具按关键词检索获取。"
        )
        return "\n".join(lines).strip()
