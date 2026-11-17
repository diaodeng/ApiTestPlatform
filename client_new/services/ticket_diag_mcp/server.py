"""工单 AI 诊断 MCP Server 主体：6 个自助取证工具 + stdio 入口。

工具清单（P1a + P1b）：
- pull_pos_logs：发起一次 POS 日志自助拉取（走服务端厂商接口链路，天然留痕），
  返回拉取记录ID；AI 可在不同机台/时间窗多次调用（预算内）。
- get_pos_log_result：轮询拉取记录状态；完成后返回日志正文（一体式，省一次调用）。
- pull_backend_logs：发起一次后端应用日志探查（locate 参与图谱 / fetch 命中正文），
  服务端受理后派发回 Agent 执行，同步等待结果返回。
- get_module_info：获取模块诊断上下文（资源映射/知识摘要/字段字典统计）。
- search_knowledge：按关键词检索排查知识条目。
- get_database_schema：获取授权范围内数据库字段字典。

整包日志检索不设 MCP 工具：任务准备阶段已把整包日志解压到工作区
source_logs/，AI 直接用 rg 本地检索（无截断、无网络开销）；服务端入库
正文（compressed_content）仅拉取时带时间窗才截取，prod 历史记录基本没有
（实测 3311 条成功记录仅 1 条入库），检索服务端存档无可检索资产。
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

from loguru import logger
from mcp.server.mcpserver import MCPServer

from services.ticket_diag_mcp.callback_client import TicketDiagCallbackClient

# 轮询 POS 拉取结果的总等待与间隔（秒）：厂商接口链路通常 10~60 秒内完成
_POLL_TOTAL_SECONDS = 120
_POLL_INTERVAL_SECONDS = 5

# 单次返回给 AI 的日志正文最大字符数（超出截断，提示 AI 缩小时间窗重拉）
_CONTENT_MAX_CHARS = 60000


def _truncate_text(text: str, max_chars: int = _CONTENT_MAX_CHARS) -> str:
    """超长文本截断并附加提示。"""
    if len(text) <= max_chars:
        return text
    return (
        f"{text[:max_chars]}\n\n[内容已截断：原始长度{len(text)}字符，"
        f"仅返回前{max_chars}字符。如需完整内容请缩小时间范围重新拉取]"
    )


class TicketDiagMcpServer:
    """工单诊断 MCP Server：包装 MCPServer 并注册 4 组工具。"""

    def __init__(self):
        self.client = TicketDiagCallbackClient.from_env()
        self.mcp = MCPServer(
            name="ticket_diag",
            instructions=(
                "工单诊断自助取证工具集。你（AI 分析 Worker）可以用这些工具在诊断过程中"
                "按需拉取 POS 日志（支持不同机台、不同时间窗多次拉取）、查询模块诊断配置、"
                "检索排查知识、查询数据库字段字典。所有拉取都通过服务端执行并留痕。"
                "POS 拉取有次数预算限制，请优先使用已有证据，确需补充证据时再拉取。"
            ),
        )
        self._register_tools()

    # ===== 工具实现（返回 AI 可读文本；任何异常都兜底成错误说明，不抛出） =====

    def _tool_pull_pos_logs(
        self,
        store_id: str,
        pos_no: int,
        log_begin_time: str = "",
        log_end_time: str = "",
        log_point_time: str = "",
        range_minutes: int = 5,
    ) -> str:
        """pull_pos_logs 实现：校验环境 → 组参数 → 回调 → 返回记录ID与指引。"""
        if not self.client.ready:
            return (
                "错误：MCP 回调环境未配置（DIAG_SERVER_BASE_URL/DIAG_TASK_TOKEN 缺失），"
                "无法自助拉取。请基于已有证据继续分析。"
            )
        payload: dict[str, Any] = {"storeId": str(store_id).strip(), "posNo": int(pos_no)}
        if log_begin_time and log_end_time:
            payload["logBeginTime"] = log_begin_time
            payload["logEndTime"] = log_end_time
        elif log_point_time:
            payload["logPointTime"] = log_point_time
            payload["rangeBeforeMinutes"] = int(range_minutes)
            payload["rangeAfterMinutes"] = int(range_minutes)
        else:
            return "错误：必须提供 logBeginTime+logEndTime（显式范围）或 logPointTime（时间点±范围分钟数）。"
        result = self.client.pull_pos_logs(payload)
        if "error" in result:
            return f"拉取失败：{result['error']}"
        record_id = str(result.get("recordId") or "")
        status = str(result.get("status") or "")
        return (
            f"拉取任务已创建并开始执行。\n"
            f"- recordId: {record_id}\n"
            f"- 当前状态: {status}\n"
            f"请立即调用 get_pos_log_result(recordId=\"{record_id}\") 等待拉取完成并获取日志内容。"
        )

    def _tool_get_pos_log_result(self, record_id: str) -> str:
        """get_pos_log_result 实现：轮询状态直到完成，然后取正文。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法查询拉取结果。"
        record_id = str(record_id).strip()
        if not record_id:
            return "错误：recordId 不能为空。"
        deadline = time.monotonic() + _POLL_TOTAL_SECONDS
        last_status = ""
        while True:
            status_result = self.client.get_pos_log_status(record_id)
            if "error" in status_result:
                return f"查询拉取状态失败：{status_result['error']}"
            last_status = str(status_result.get("status") or "")
            if bool(status_result.get("isFinished")):
                break
            if time.monotonic() >= deadline:
                return (
                    f"拉取仍在进行中（状态={last_status}，已等待{_POLL_TOTAL_SECONDS}秒）。"
                    f"可稍后再次调用 get_pos_log_result(recordId=\"{record_id}\")，"
                    f"或先基于其他证据继续分析。"
                )
            time.sleep(_POLL_INTERVAL_SECONDS)
        if not bool(status_result.get("isSuccess")):
            error_message = str(status_result.get("errorMessage") or "未知原因")
            return f"拉取已完成但失败（状态={last_status}）：{error_message}。请检查机台号/时间窗后重试。"
        if not bool(status_result.get("contentAvailable")):
            return (
                f"拉取已完成（状态={last_status}）但无日志内容："
                f"时间窗内可能没有匹配的日志条目。建议调整时间范围后重新拉取。"
            )
        content_result = self.client.get_pos_log_content(record_id)
        if "error" in content_result:
            return f"拉取完成但读取内容失败：{content_result['error']}"
        text = str(content_result.get("text") or "")
        summary = str(content_result.get("contentSummary") or "")
        matched = status_result.get("matchedEntryCount") or content_result.get("matchedEntryCount") or 0
        header = f"拉取成功（状态={last_status}，命中条目={matched}）。\n"
        if summary:
            header += f"摘要：{summary}\n\n"
        return header + _truncate_text(text)

    def _tool_get_module_info(self) -> str:
        """get_module_info 实现：模块诊断上下文（资源映射/知识摘要/字段字典统计）。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法获取模块上下文。"
        result = self.client.get_module_context()
        if "error" in result:
            return f"获取模块上下文失败：{result['error']}"
        try:
            return "模块诊断上下文：\n" + json.dumps(result, ensure_ascii=False, indent=2)[:15000]
        except Exception:
            return f"模块诊断上下文（原始）：{result}"

    def _tool_search_knowledge(self, query: str) -> str:
        """search_knowledge 实现：按关键词检索排查知识。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法检索知识。"
        result = self.client.search_knowledge(str(query).strip())
        if "error" in result:
            return f"知识检索失败：{result['error']}"
        total = result.get("total") or 0
        entries = result.get("entries") or []
        if not entries:
            return f"未检索到与\"{query}\"相关的知识条目。"
        lines = [f"共命中 {total} 条知识："]
        for idx, row in enumerate(entries, 1):
            title = row.get("title") or ""
            content = str(row.get("content") or "")
            source_url = row.get("sourceUrl") or ""
            lines.append(f"{idx}. {title}")
            if content:
                lines.append(f"   {content[:1500]}")
            if source_url:
                lines.append(f"   文档链接：{source_url}")
        return "\n".join(lines)

    def _tool_get_database_schema(self, db_key: str = "", table_name: str = "") -> str:
        """get_database_schema 实现：授权范围内的字段字典查询。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法查询数据库结构。"
        result = self.client.get_database_schema(db_key=db_key or "", table_name=table_name or "")
        if "error" in result:
            return f"查询数据库结构失败：{result['error']}"
        columns = result.get("columns") or []
        total = result.get("total") or 0
        if not columns:
            return "未查询到匹配的字段字典行（dbKey 或表名可能不在授权范围内）。"
        lines = [f"共 {total} 个字段（dbKey={db_key or '全部授权库'}，table={table_name or '全部表'}）："]
        for row in columns[:300]:
            enum_values = row.get("enumValues")
            enum_text = f" 枚举={enum_values}" if enum_values else ""
            lines.append(
                f"- {row.get('dbKey')}.{row.get('tableName')}.{row.get('columnName')}"
                f" ({row.get('columnType') or '?'}) {row.get('columnDesc') or ''}{enum_text}"
            )
        if total > 300:
            lines.append(f"[仅显示前300行，共{total}行，建议缩小 dbKey/table 范围]")
        return "\n".join(lines)

    def _tool_list_datastore_sources(self) -> str:
        """list_datastore_sources 实现：授权范围内可 AI 查询的数据源清单。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法查询数据源清单。"
        result = self.client.list_datastore_sources()
        if "error" in result:
            return f"查询数据源清单失败：{result['error']}"
        sources = result.get("sources") or []
        if not sources:
            return (
                "当前工单授权范围内没有可 AI 查询的数据源（数据库需在数据源配置开启"
                "「可用于AI分析查询」且诊断配置中登记 database 资源）。"
            )
        lines = [f"共 {len(sources)} 个可查询数据源："]
        for row in sources:
            engine = f"，默认引擎 {row.get('defaultEngine')}" if row.get("defaultEngine") else ""
            lines.append(f"- dbKey={row.get('dbKey')}（{row.get('name')}，类型 {row.get('sourceType')}{engine}）")
        lines.append("用 query_datastore(dbKey=..., sql=...) 对以上数据源执行只读查询。")
        return "\n".join(lines)

    def _tool_query_datastore(
        self, db_key: str, sql: str, max_rows: int = 100, timeout_seconds: int = 120, engine: str = ""
    ) -> str:
        """query_datastore 实现：对授权数据源执行一次只读查询。"""
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法执行数据库查询。"
        if not (db_key or "").strip():
            return "错误：dbKey 不能为空，可先用 list_datastore_sources 查看可查询数据源。"
        payload: dict[str, Any] = {
            "dbKey": (db_key or "").strip(),
            "sql": (sql or "").strip(),
            "maxRows": max(1, min(int(max_rows or 100), 100)),
            "timeoutSeconds": max(1, min(int(timeout_seconds or 120), 120)),
        }
        if (engine or "").strip():
            payload["engine"] = engine.strip()
        result = self.client.query_datastore(payload)
        if "error" in result:
            return f"数据库查询失败：{result['error']}"
        columns = result.get("columns") or []
        rows = result.get("rows") or []
        row_count = int(result.get("rowCount") or len(rows))
        truncated = bool(result.get("truncated"))
        elapsed_ms = int(result.get("elapsedMs") or 0)
        executor = str(result.get("executorAgent") or "")
        if not rows:
            return (
                f"查询完成（dbKey={payload['dbKey']}，{elapsed_ms}ms）：0 行。"
                "可检查 WHERE 条件或换用 get_database_schema 确认表/字段名。"
            )
        col_names = [c.get("name") for c in columns if c.get("name")] or (
            list(rows[0].keys()) if rows else []
        )
        lines = [
            f"查询完成（dbKey={payload['dbKey']}，{row_count} 行，{elapsed_ms}ms"
            + (f"，执行节点 {executor}" if executor else "")
            + ("，结果已截断——建议加 WHERE 收窄或提高 maxRows" if truncated else "")
            + "）："
        ]
        lines.append("| " + " | ".join(str(c) for c in col_names) + " |")
        lines.append("|" + "|".join([" --- " for _ in col_names]) + "|")
        for row in rows[:100]:
            cells = [str(row.get(c) if row.get(c) is not None else "") for c in col_names]
            lines.append("| " + " | ".join(cell[:120] for cell in cells) + " |")
        if len(rows) > 100:
            lines.append(f"[仅显示前100行，共{len(rows)}行]")
        return "\n".join(lines)

    def _tool_probe_backend_logs(
        self,
        action: str,
        tid: str = "",
        keywords: str = "",
        apps: str = "",
        max_lines: int = 0,
        context_lines: int = -1,
        date_filter: str = "",
        deep_scan: bool = False,
    ) -> str:
        """pull_backend_logs 实现：发起后端应用日志探查并等待结果（同步语义）。

        服务端受理后派发回 Agent 执行（探查只能在 Agent 所在网络跑），本工具
        阻塞等待结果返回；locate 秒级~分钟级，fetch 分钟级，deepScan 可到 10 分钟。
        :param keywords: 逗号分隔（最多5个、单键≤128字符），与 tid 二选一且优先
        :param apps: 逗号分隔应用编码；留空用探查配置候选应用全集
        """
        if not self.client.ready:
            return "错误：MCP 回调环境未配置，无法探查后端日志。"
        keyword_list = [k.strip() for k in str(keywords or "").split(",") if k.strip()]
        app_list = [a.strip() for a in str(apps or "").split(",") if a.strip()]
        payload: dict[str, Any] = {"action": str(action or "").strip()}
        if tid.strip():
            payload["tid"] = tid.strip()
        if keyword_list:
            payload["keywords"] = keyword_list
        if app_list:
            payload["apps"] = app_list
        if max_lines and max_lines > 0:
            payload["maxLines"] = int(max_lines)
        if context_lines is not None and context_lines >= 0:
            payload["contextLines"] = int(context_lines)
        if date_filter.strip():
            payload["dateFilter"] = date_filter.strip()
        if deep_scan:
            payload["deepScan"] = True
        result = self.client.probe_backend_logs(payload)
        if "error" in result:
            return f"后端日志探查失败：{result['error']}"
        success = bool(result.get("success"))
        message = str(result.get("message") or "")
        if not success:
            lines = [f"探查未成功：{message or '未知原因'}"]
            error_code = str(result.get("errorCode") or "").strip()
            if error_code:
                lines.append(f"错误码: {error_code}")
            lines.append("建议：检查 tid/关键字是否正确；探查配置或凭证问题需联系管理员（AI 无法自行修复）。")
            return "\n".join(lines)
        # 成功：按动作整理结果
        if str(action or "").strip().lower() == "locate":
            probed = result.get("probedApps") or []
            skipped = result.get("skippedApps") or []
            lines = [f"参与图谱探测完成：{len(probed)} 个应用参与探测。"]
            for row in probed:
                app_code = row.get("app") or row.get("appCode") or "?"
                hits = row.get("hits") or row.get("podCount") or 0
                lines.append(f"- {app_code}: {hits}")
            if skipped:
                lines.append("未覆盖应用（探查失败，勿臆断这些应用无异常）：")
                lines.extend(f"- {s.get('app')}: {s.get('reason')}" for s in skipped)
            lines.append("下一步：对命中的应用调 pull_backend_logs(action=\"fetch\") 拉取日志正文。")
            return "\n".join(lines)
        # fetch：汇总各应用命中
        pods = result.get("pods") or []
        total_lines = int(result.get("totalLines") or 0)
        total_bytes = int(result.get("totalBytes") or 0)
        truncated = bool(result.get("truncated"))
        lines = [
            f"日志拉取完成：命中 {total_lines} 行 / {total_bytes} 字节"
            + ("（已按行数上限截断，可缩小应用范围或调 maxLines 控制）" if truncated else "")
        ]
        for pod in pods:
            app_code = pod.get("app") or pod.get("appCode") or "?"
            pod_lines = pod.get("lines") or 0
            file_name = pod.get("contentFile") or pod.get("fileName") or ""
            lines.append(f"- {app_code}: {pod_lines} 行" + (f"，产物文件 {file_name}" if file_name else ""))
        if result.get("skippedApps"):
            lines.append("未覆盖应用（探查失败，勿臆断这些应用无异常）：")
            lines.extend(
                f"- {s.get('app')}: {s.get('reason')}" for s in (result.get("skippedApps") or [])
            )
        return "\n".join(lines)

    # ===== 工具注册 =====

    def _register_tools(self) -> None:
        """把 4 组工具注册到 MCPServer（docstring 即 AI 可见的工具说明）。"""

        @self.mcp.tool(
            name="pull_pos_logs",
            description=(
                "发起一次 POS 日志自助拉取（通过服务端厂商接口链路执行并留痕）。"
                "支持不同机台/不同时间窗多次拉取（有次数预算，默认5次/任务）。"
                "时间参数二选一：显式范围 logBeginTime+logEndTime，或时间点 logPointTime+rangeMinutes。"
                "创建成功后立即用 get_pos_log_result 轮询结果。"
            ),
        )
        def pull_pos_logs(
            store_id: str,
            pos_no: int,
            log_begin_time: str = "",
            log_end_time: str = "",
            log_point_time: str = "",
            range_minutes: int = 5,
        ) -> str:
            """
            拉取 POS 日志。
            :param store_id: 门店编号（org_no）
            :param pos_no: POS 机台编号
            :param log_begin_time: 日志开始时间（与 logEndTime 配对使用）
            :param log_end_time: 日志结束时间
            :param log_point_time: 时间点（替代范围模式，配合 rangeMinutes）
            :param range_minutes: 时间点前后回溯/延伸分钟数（默认5）
            :return: 创建结果与后续操作指引
            """
            return self._tool_pull_pos_logs(
                store_id, pos_no, log_begin_time, log_end_time, log_point_time, range_minutes
            )

        @self.mcp.tool(
            name="get_pos_log_result",
            description=(
                "等待 POS 日志拉取完成并返回日志正文（内部自动轮询，最长等待约2分钟）。"
                "拉取失败/无内容时会返回原因与建议。"
            ),
        )
        def get_pos_log_result(record_id: str) -> str:
            """
            获取 POS 拉取结果。
            :param record_id: pull_pos_logs 返回的记录ID
            :return: 状态说明与日志正文（超长时截断）
            """
            return self._tool_get_pos_log_result(record_id)

        @self.mcp.tool(
            name="get_module_info",
            description=(
                "获取当前工单所属模块的诊断上下文：授权资源映射、排查知识摘要、"
                "数据库字段字典统计等（来自服务端诊断配置，按项目/模块四层作用域解析）。"
            ),
        )
        def get_module_info() -> str:
            """获取模块诊断上下文。"""
            return self._tool_get_module_info()

        @self.mcp.tool(
            name="search_knowledge",
            description="按关键词检索本模块的排查知识条目（标题/标签/正文匹配），返回条目内容与文档链接。",
        )
        def search_knowledge(query: str) -> str:
            """
            检索排查知识。
            :param query: 检索关键词
            :return: 命中的知识条目列表
            """
            return self._tool_search_knowledge(query)

        @self.mcp.tool(
            name="get_database_schema",
            description=(
                "查询授权范围内数据库的字段字典（表/字段/类型/说明/枚举值）。"
                "dbKey/table_name 可选：留空返回全部授权内容（可能很多），建议先 get_module_info 看授权范围再按需查询。"
            ),
        )
        def get_database_schema(db_key: str = "", table_name: str = "") -> str:
            """
            查询数据库字段字典。
            :param db_key: 数据库标识（留空=全部授权库）
            :param table_name: 表名筛选（留空=全部表）
            :return: 字段字典列表
            """
            return self._tool_get_database_schema(db_key, table_name)

        @self.mcp.tool(
            name="pull_backend_logs",
            description=(
                "发起一次后端应用日志探查并等待结果（服务端受理后派发回 Agent 执行，留痕审计）。"
                "两种动作：action=locate 返回参与图谱（哪些应用实例命中证据键）；"
                "action=fetch 拉取命中日志正文（各应用命中行数摘要）。"
                "证据键二选一：tid（三段式 trace 标识）或 keywords（逗号分隔，最多5个，与 tid 同时给出时 keywords 优先）。"
                "locate 通常秒级，fetch 分钟级，deepScan=true 可到 10 分钟。"
                "探查范围默认用探查配置的候选应用全集，可用 apps 收窄。"
            ),
        )
        def pull_backend_logs(
            action: str,
            tid: str = "",
            keywords: str = "",
            apps: str = "",
            max_lines: int = 0,
            context_lines: int = -1,
            date_filter: str = "",
            deep_scan: bool = False,
        ) -> str:
            """
            探查后端应用日志。
            :param action: 探查动作：locate（参与图谱）/ fetch（拉取命中正文）
            :param tid: 三段式 trace 标识（与 keywords 二选一）
            :param keywords: 逗号分隔关键字（最多5个、单键≤128字符，-F 固定串 OR 合并）
            :param apps: 逗号分隔应用编码（留空=探查配置候选应用全集）
            :param max_lines: fetch 每应用最大行数（上限 1000）
            :param context_lines: fetch 命中行前后上下文行数（0-50；-1=用默认值）
            :param date_filter: 日期过滤（YYYY-MM-DD）：只扫文件名含该日期的文件
            :param deep_scan: 深度探查（历史 tid）：全量日志文件参与 grep，分钟级耗时
            :return: 探查结果摘要（参与图谱或各应用命中行数）
            """
            return self._tool_probe_backend_logs(
                action, tid, keywords, apps, max_lines, context_lines, date_filter, deep_scan
            )

        @self.mcp.tool(
            name="list_datastore_sources",
            description=(
                "列出当前工单授权范围内可 AI 查询的数据库（数据源）清单。"
                "每个数据源给出 dbKey/名称/类型/默认引擎，用 query_datastore 对其执行只读查询。"
                "清单为空说明该工单暂未授权任何可查询数据库，不要尝试猜测 dbKey。"
            ),
        )
        def list_datastore_sources() -> str:
            """
            列出可 AI 查询的数据源。
            :return: 数据源清单（dbKey/名称/类型/默认引擎）
            """
            return self._tool_list_datastore_sources()

        @self.mcp.tool(
            name="query_datastore",
            description=(
                "对授权数据库执行一次只读查询（单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE，写操作会被拒绝）。"
                "服务端仲裁：dbKey 必须在授权白名单内且数据源开启了 AI 查询授权，"
                "SQL 经只读护栏校验后在服务端既有链路执行（凭证不下发）。"
                "结果以 Markdown 表格返回（默认最多100行，超限显式标记截断）。"
                "字段名不确定时先用 get_database_schema 查字段字典；可查询库清单用 list_datastore_sources。"
            ),
        )
        def query_datastore(
            db_key: str,
            sql: str,
            max_rows: int = 100,
            timeout_seconds: int = 120,
            engine: str = "",
        ) -> str:
            """
            对授权数据源执行只读查询。
            :param db_key: 数据库标识（list_datastore_sources 返回的 dbKey）
            :param sql: 只读 SQL（单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE）
            :param max_rows: 最大返回行数（1-100，默认100）
            :param timeout_seconds: 查询超时秒数（1-120，默认120）
            :param engine: 查询引擎（可选 kyuubi/starrocks，留空用数据源默认引擎）
            :return: Markdown 表格结果或可读错误
            """
            return self._tool_query_datastore(db_key, sql, max_rows, timeout_seconds, engine)


    def run(self) -> None:
        """以 stdio 传输运行 MCP Server（供 codex 拉起）。"""
        if not self.client.ready:
            # 环境缺失时仍启动（工具会返回引导性错误文本），但日志明确提示
            logger.warning("ticket_diag MCP Server 启动：回调环境变量未配置，工具将返回配置错误提示")
        logger.info(
            f"ticket_diag MCP Server 启动: base={self.client.base_url or '<missing>'}, "
            f"ticket={os.environ.get('DIAG_TICKET_ID', '<missing>')}"
        )
        self.mcp.run(transport="stdio")


def main() -> None:
    """stdio 入口：日志重定向到 stderr 后启动 Server。"""
    # stdout 是 MCP JSON-RPC 通道：loguru 默认 stderr sink 已安全，这里显式确认
    logger.remove()
    logger.add(sys.stderr, level="INFO")
    try:
        TicketDiagMcpServer().run()
    except Exception as exc:
        logger.exception(f"ticket_diag MCP Server 异常退出: {exc}")
        raise


if __name__ == "__main__":
    main()
