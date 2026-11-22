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

# prompt 注入共享预算（字符数）：资源事实+排查手册+字段字典+知识摘录四段合计
# 一个上限，超出按优先级整条装箱裁剪（不放大幅子、不从中间硬切）。
# 注意：这是注入段落的预算，不含工单描述/日志上下文等主体内容。
PROMPT_BUDGET_CHARS = 8000
# 字段字典注入口径（2026-11-17 按需化）：MCP 开启时摘录只放库/表级描述行，字段
# 明细全走 get_database_schema 按需检索——全字段表格动辄数千字符且 AI 实际用
# 不到几行。MCP 关闭时字段明细不可按需获取，改为按相关性摘录少量关键字段行。
DB_DICT_SHOW_COLUMN_DETAIL = False
# MCP 关闭时知识正文注入策略（2026-11-22）：按工单相关性选前 3 条注入
# "标题+正文摘要"，而非只给标题清单（MCP 关闭时 AI 无法调用 search_knowledge
# 检索正文，只给标题等于没有正文）。
KNOWLEDGE_MAX_ITEMS = 5
KNOWLEDGE_MCP_OFF_MAX_ITEMS = 3
# 每条知识正文摘要的字符上限（按完整行截断，不留半句）
KNOWLEDGE_SUMMARY_MAX_CHARS = 400
# MCP 关闭时单表关键字段摘录上限
DB_DICT_MCP_OFF_COLUMNS_PER_TABLE = 8
# 相关性打分中命中工单标题的权重（远高于命中正文）
RELEVANCE_TITLE_WEIGHT = 10
RELEVANCE_TAG_WEIGHT = 5
RELEVANCE_BODY_WEIGHT = 1


class TicketDiagConfigPromptService:
    """
    诊断配置 prompt 注入服务。

    把解析后的模块上下文渲染成三段 Markdown 段落（资源清单/字段字典摘录/
    排查知识），在 AI 分析 _build_prompt 中追加注入。
    预算语义（2026-11-22）：
    - 资源清单（含排查手册）与字段字典/知识摘录共享 PROMPT_BUDGET_CHARS 总预算；
    - MCP 开启：知识只给标题清单、字典只给库/表描述，正文/字段明细按需走 MCP 工具；
    - MCP 关闭：按工单相关性注入知识正文摘要与关键字段摘录（无工具可按需取，
      不注入就成了死数据）；超预算的候选整条跳过并记录省略数量，不做中间截断。
    渲染发生在任务创建时并随 diagInjection 快照落库，重试沿用任务快照口径。
    """

    @classmethod
    async def build_injection_async(
        cls,
        db,
        *,
        project_id: int,
        module_code: str,
        mcp_enabled: bool = False,
        ticket_text: str = "",
    ) -> TicketDiagPromptInjectionModel:
        """
        异步构建注入段落：解析 + 字典加载 + 渲染一步完成。
        :param db: 异步会话（AsyncSession）
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :param mcp_enabled: 本次任务是否启用 MCP 自助取证（决定知识/字典注入口径）
        :param ticket_text: 工单相关性匹配文本（标题/描述/标签拼接）
        :return: 三段落注入模型
        """
        context = await TicketDiagConfigResolveService.resolve_module_context(
            db, project_id=project_id, module_code=module_code
        )
        context = await TicketDiagConfigResolveService.attach_db_dict(db, context)
        return cls.render_injection(context, mcp_enabled=mcp_enabled, ticket_text=ticket_text)

    @classmethod
    def build_injection_sync(
        cls,
        db: Session,
        *,
        project_id: int,
        module_code: str,
        mcp_enabled: bool = False,
        ticket_text: str = "",
    ) -> TicketDiagPromptInjectionModel:
        """
        同步构建注入段落：解析 + 字典加载 + 渲染一步完成。
        :param db: 同步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :param mcp_enabled: 本次任务是否启用 MCP 自助取证（决定知识/字典注入口径）
        :param ticket_text: 工单相关性匹配文本（标题/描述/标签拼接）
        :return: 三段落注入模型
        """
        context = TicketDiagConfigResolveService.resolve_module_context_sync(
            db, project_id=project_id, module_code=module_code
        )
        TicketDiagConfigResolveService.attach_db_dict_sync(db, context)
        return cls.render_injection(context, mcp_enabled=mcp_enabled, ticket_text=ticket_text)

    @classmethod
    def join_injection_blocks(cls, diag_injection: dict[str, Any] | None, *, mcp_enabled: bool = True) -> str:
        """
        把注入模型的三段落拼成单个 Markdown 块（供 _build_prompt 消费）。
        空配置返回空串，保证 prompt 结构与未注入版本一致。
        注入段落已在任务创建时按当时的 MCP 状态定稿；本方法的 mcp_enabled 剔除
        逻辑仅作为历史快照兜底（旧快照可能仍带工具尾注），正常新任务段落本身
        不含悬空引用。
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

    # MCP 未启用时需要从注入段落中剔除的工具名引用（悬空引用防御，历史快照兜底）
    _MCP_TOOL_NAME_PATTERN = re.compile(
        r"(search_knowledge|get_database_schema|list_datastore_sources|query_datastore|pull_pos_logs|pull_backend_logs)"
    )

    @classmethod
    def _strip_mcp_tool_references(cls, block: str) -> str:
        """
        MCP 关闭只剔除平台生成的工具尾注，不删资源事实或 Playbook 步骤。
        实现过程：平台只生成三个尾注：字典明细提示、数据库查询提示、
        知识正文检索提示。人工内容即使含有工具名也保持原样。
        :param block: 单段注入文本
        :return: 剔除后的文本
        """
        if not block or not cls._MCP_TOOL_NAME_PATTERN.search(block):
            return block
        hint_markers = (
            "字段明细不内嵌（共 ",
            "如需查询业务数据佐证（订单/支付/库存状态等）",
            "以上为排查经验标题清单，正文不内嵌；",
        )
        kept_lines = [
            line for line in block.splitlines()
            if not (cls._MCP_TOOL_NAME_PATTERN.search(line) and any(marker in line for marker in hint_markers))
        ]
        return "\n".join(kept_lines).strip()

    @classmethod
    def render_injection(
        cls,
        context,
        *,
        mcp_enabled: bool = False,
        ticket_text: str = "",
    ) -> TicketDiagPromptInjectionModel:
        """
        渲染注入段落（共享预算四段装箱）。
        实现过程：资源段（含手册）先按原口径渲染并预留预算；剩余预算给字段
        字典与知识摘录，MCP 关闭时按工单相关性选内容、整条装箱放不下即跳过。
        :param context: TicketDiagModuleContextModel 模块上下文
        :param mcp_enabled: 本次任务是否启用 MCP（决定知识/字典注入口径）
        :param ticket_text: 工单相关性匹配文本
        :return: 三段落注入模型
        """
        if not context.resolved_entries and not context.knowledge_entries and not context.db_dict:
            return TicketDiagPromptInjectionModel(config_digest="")
        resource_section = cls._render_resource_section(context.resolved_entries)
        # 共享预算：资源段已用掉的字符从总预算扣除，剩余给字典+知识段分摊。
        remaining_budget = max(PROMPT_BUDGET_CHARS - len(resource_section), 0)
        db_dict_section = cls._render_db_dict_section(
            context.db_dict,
            mcp_enabled=mcp_enabled,
            ticket_text=ticket_text,
            budget=remaining_budget,
        )
        knowledge_budget = max(remaining_budget - len(db_dict_section), 0)
        knowledge_section = cls._render_knowledge_section(
            context.knowledge_entries,
            mcp_enabled=mcp_enabled,
            ticket_text=ticket_text,
            budget=knowledge_budget,
        )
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
        facts_text = "\n".join(lines).strip()
        if not playbook_text:
            return facts_text[:PROMPT_BUDGET_CHARS]
        # 手册是有序取证指引，不得因为资源卡排在前面就被总预算截断。
        playbook_text = cls._limit_playbook_text(playbook_text, PROMPT_BUDGET_CHARS)
        facts_budget = max(PROMPT_BUDGET_CHARS - len(playbook_text) - 2, 0)
        facts_text = facts_text[:facts_budget].rstrip()
        return "\n\n".join(part for part in (facts_text, playbook_text) if part)

    @staticmethod
    def _limit_playbook_text(text: str, budget: int) -> str:
        """超额时按完整行保留手册内容，避免从步骤中间截断语义。"""
        kept: list[str] = []
        used = 0
        for line in text.splitlines():
            size = len(line) + (1 if kept else 0)
            if used + size > budget:
                break
            kept.append(line)
            used += size
        return "\n".join(kept).strip()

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

    # ---------- 相关性打分（MCP 关闭时的知识/字段摘录选材） ----------

    @staticmethod
    def _split_ticket_terms(ticket_text: str) -> tuple[set[str], str]:
        """把工单匹配文本拆成（短语集合, 全文小写）。

        实现过程：中文按 2-gram 提取高频短语候选，英文/数字按词切分；
        标题命中权重高、正文命中权重低，避免长描述淹没标题信号。
        """
        text = str(ticket_text or "").strip().lower()
        if not text:
            return set(), ""
        # 英文/数字词
        words = set(re.findall(r"[a-z0-9_]{2,}", text))
        # 中文 2-gram：覆盖"促销""礼券"等业务短语
        cjk_pattern = re.compile(r"[\u4e00-\u9fff]{2,}")
        bigrams = set()
        for segment in cjk_pattern.findall(text):
            for i in range(len(segment) - 1):
                bigrams.add(segment[i : i + 2])
        return words | bigrams, text

    @classmethod
    def _relevance_score(cls, row: dict[str, Any], ticket_text: str) -> tuple[int, int]:
        """知识条目相关性得分：(命中分, -sort)。

        标题命中 > 标签命中 > 正文命中；同分按 sort 升序（配置的人工优先级）
        稳定排序，保证相同输入得到相同快照。
        """
        terms, full_text = cls._split_ticket_terms(ticket_text)
        if not terms and not full_text:
            return (0, -(row.get("sort") or 0))
        title = str(row.get("title") or "").strip().lower()
        tags_text = str(row.get("tags") or "").strip().lower()
        content = str(row.get("content") or "").strip().lower()
        score = 0
        if terms:
            score += RELEVANCE_TITLE_WEIGHT * len(terms & cls._extract_terms(title))
            score += RELEVANCE_TAG_WEIGHT * len(terms & cls._extract_terms(tags_text))
            score += RELEVANCE_BODY_WEIGHT * len(terms & cls._extract_terms(content))
        elif full_text:
            # 无可拆词时退化为包含匹配
            if title and title in full_text:
                score += RELEVANCE_TITLE_WEIGHT
            if tags_text and tags_text in full_text:
                score += RELEVANCE_TAG_WEIGHT
        return (score, -(row.get("sort") or 0))

    @staticmethod
    def _extract_terms(text: str) -> set[str]:
        """对单条候选文本提取同样的词/2-gram 集合，用于交集命中计数。"""
        text = str(text or "").strip().lower()
        if not text:
            return set()
        words = set(re.findall(r"[a-z0-9_]{2,}", text))
        cjk_pattern = re.compile(r"[\u4e00-\u9fff]{2,}")
        bigrams = set()
        for segment in cjk_pattern.findall(text):
            for i in range(len(segment) - 1):
                bigrams.add(segment[i : i + 2])
        return words | bigrams

    @classmethod
    def _rank_knowledge_rows(cls, knowledge: list[dict[str, Any]], ticket_text: str) -> list[dict[str, Any]]:
        """按相关性降序 + sort 升序稳定排序知识条目（原列表顺序做最终兜底）。"""
        ordered = sorted(
            enumerate(knowledge),
            key=lambda pair: (-cls._relevance_score(pair[1], ticket_text)[0],
                              pair[1].get("sort") or 0,
                              pair[0]),
        )
        return [row for _index, row in ordered]

    @staticmethod
    def _summary_by_lines(text: str, budget: int) -> str:
        """按完整行截断摘要到预算内，不留半句（无行结构时退化为整段判断）。"""
        text = str(text or "").strip()
        if len(text) <= budget:
            return text
        kept: list[str] = []
        used = 0
        for line in text.splitlines():
            size = len(line) + (1 if kept else 0)
            if used + size > budget:
                break
            kept.append(line)
            used += size
        return "\n".join(kept).strip()

    # ---------- 字段字典段 ----------

    @classmethod
    def _render_db_dict_section(
        cls,
        db_dict: list[dict[str, Any]],
        *,
        mcp_enabled: bool = False,
        ticket_text: str = "",
        budget: int = PROMPT_BUDGET_CHARS,
    ) -> str:
        """
        渲染字段字典摘录段落（双口径）。

        MCP 开启（按需化口径）：只输出库级/表级描述行 + 字段总量统计，字段明细
        通过 get_database_schema 工具按 db_key/table_name 按需查询。
        MCP 关闭：无工具可按需取，按工单相关性挑命中表摘录少量关键字段行
        （字段名/类型/含义/枚举），命中不足的表仍只给描述行。
        :param db_dict: 字典行
        :param mcp_enabled: 是否启用 MCP
        :param ticket_text: 工单相关性文本
        :param budget: 与知识段共享的剩余预算
        :return: Markdown 段落，无数据时空串
        """
        if not db_dict:
            return ""
        lines: list[str] = []
        specials = [r for r in db_dict if r.get("columnName") in ("__db__", "__table__")]
        columns = [r for r in db_dict if r.get("columnName") not in ("__db__", "__table__")]
        for row in specials:
            scope_label = "库" if row.get("columnName") == "__db__" else "表"
            lines.append(f"- [{scope_label}] {row.get('dbKey')}.{row.get('tableName')}：{row.get('columnDesc')}")
        if mcp_enabled:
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
            text = "\n".join(lines).strip()
            if not text:
                return ""
            query_hint = (
                "如需查询业务数据佐证（订单/支付/库存状态等），可先用 list_datastore_sources "
                "查看当前授权的可查询数据库，再用 query_datastore(dbKey=..., sql=...) "
                "执行只读查询（单条 SELECT，写操作被拒绝）。"
            )
            return (text + "\n\n" + query_hint)[:budget].strip() if budget > 0 else ""
        # MCP 关闭：按相关性摘录关键字段（整行装箱，超预算整表跳过）。
        # 只展开"命中工单文本"的表：未命中表保留描述行，不展开无关字段。
        lines = cls._limit_lines(lines, budget)
        used = sum(len(line) + 1 for line in lines) if lines else 0
        terms, _full = cls._split_ticket_terms(ticket_text)

        def _column_score(row: dict[str, Any]) -> int:
            """列相关性得分：字段名/含义/表名命中工单文本的词数。"""
            haystack = " ".join(
                str(row.get(key) or "") for key in ("columnName", "columnDesc", "tableName", "dbKey")
            ).lower()
            return len(terms & cls._extract_terms(haystack))

        if columns and terms and budget > used:
            ranked = cls._rank_dict_rows_only(cls._rank_dict_columns(columns, ticket_text))
            picked_by_table: dict[str, list[dict[str, Any]]] = {}
            for row in ranked:
                if _column_score(row) <= 0:
                    continue
                table_key = f"{row.get('dbKey')}.{row.get('tableName')}"
                bucket = picked_by_table.setdefault(table_key, [])
                if len(bucket) < DB_DICT_MCP_OFF_COLUMNS_PER_TABLE:
                    bucket.append(row)
            detail_lines: list[str] = []
            for table_key, rows in picked_by_table.items():
                if not rows:
                    continue
                detail_lines.append(f"关键字段（{table_key}）：")
                for row in rows:
                    enum_text = cls._render_enum(row.get("enumValues"))
                    enum_part = f"；枚举：{enum_text}" if enum_text else ""
                    detail_lines.append(
                        f"  - {row.get('columnName')}（{row.get('columnType')}）："
                        f"{row.get('columnDesc')}{enum_part}"
                    )
            if detail_lines:
                detail_block = "\n".join(detail_lines)
                if used + len(detail_block) + 1 <= budget:
                    lines.append("")
                    lines.append(detail_block)
                    used += len(detail_block) + 1
                # 装不下整块时整块跳过：不做中间截断。
        text = "\n".join(lines).strip()
        return text[:budget] if budget > 0 else ""

    @classmethod
    def _rank_dict_columns(cls, columns: list[dict[str, Any]], ticket_text: str) -> list[dict[str, Any]]:
        """字段行按与工单文本的命中相关性排序；无关字段按原顺序排在后面。"""
        terms, _full = cls._split_ticket_terms(ticket_text)

        def score(row: dict[str, Any]) -> int:
            if not terms:
                return 0
            haystack = " ".join(
                str(row.get(key) or "") for key in ("columnName", "columnDesc", "tableName", "dbKey")
            ).lower()
            return len(terms & cls._extract_terms(haystack))

        return sorted(enumerate(columns), key=lambda pair: (-score(pair[1]), pair[0]))
        # 返回值由调用方解包：此处固定返回 (下标, 行) 排序结果，调用方取 row。

    @staticmethod
    def _rank_dict_rows_only(ranked_pairs: list[tuple[int, dict[str, Any]]]) -> list[dict[str, Any]]:
        """把 (下标, 行) 排序结果还原为纯行列表。"""
        return [row for _index, row in ranked_pairs]

    @staticmethod
    def _limit_lines(lines: list[str], budget: int) -> list[str]:
        """按整行装箱限制行列表到预算内。"""
        kept: list[str] = []
        used = 0
        for line in lines:
            size = len(line) + (1 if kept else 0)
            if used + size > budget:
                break
            kept.append(line)
            used += size
        return kept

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

    # ---------- 排查知识段 ----------

    @classmethod
    def _render_knowledge_section(
        cls,
        knowledge: list[dict[str, Any]],
        *,
        mcp_enabled: bool = False,
        ticket_text: str = "",
        budget: int = PROMPT_BUDGET_CHARS,
    ) -> str:
        """
        渲染排查知识段落（双口径）。

        MCP 开启（按需化口径）：只输出标题清单，正文通过 search_knowledge 工具
        按关键词检索获取。
        MCP 关闭：无工具可按需取正文，按工单相关性选前 3 条注入"标题+正文摘要"；
        剩余条目仅列标题并注明正文未注入；单条摘要与整段都按预算整条装箱，
        装不下的条目整条跳过并记录省略数量，不做中间截断。
        :param knowledge: 知识行
        :param mcp_enabled: 是否启用 MCP
        :param ticket_text: 工单相关性文本
        :param budget: 可用预算
        :return: Markdown 段落，无知识时空串
        """
        if not knowledge:
            return ""
        if budget <= 0:
            return ""
        if mcp_enabled:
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
            return "\n".join(lines)[:budget].strip()
        # MCP 关闭：相关性排序取前 N 条，标题+正文摘要整条装箱。
        ranked = cls._rank_knowledge_rows(knowledge, ticket_text)
        lines = []
        used = 0
        omitted = 0
        included = 0
        for row in ranked:
            if included >= KNOWLEDGE_MCP_OFF_MAX_ITEMS:
                omitted += 1
                continue
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            body = cls._knowledge_body_text(row)
            summary = cls._summary_by_lines(body, KNOWLEDGE_SUMMARY_MAX_CHARS) if body else ""
            item_text = f"### {title}" if summary else f"- {title}"
            if summary:
                item_text += f"\n{summary}"
            size = len(item_text) + (2 if lines else 1)
            if used + size > budget:
                # 装不下整条：跳过并计数，不截断。
                omitted += 1
                continue
            lines.append(item_text)
            used += size
            included += 1
        if not lines:
            return ""
        if omitted:
            lines.append(f"（另有 {omitted} 条经验未注入：超出本次预算，可按需让平台检索。）")
        else:
            lines.append("以上为与当前工单相关性最高的经验摘录，供排查参考。")
        return "\n\n".join(lines).strip()

    @staticmethod
    def _knowledge_body_text(row: dict[str, Any]) -> str:
        """提取知识条目正文（content 为 Markdown 原文，无则返回空）。"""
        content = row.get("content")
        if isinstance(content, dict):
            return str(content.get("text") or content.get("content") or "").strip()
        return str(content or "").strip()
