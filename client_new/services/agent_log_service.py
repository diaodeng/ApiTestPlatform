"""Agent 本机运行日志只读服务（requestType=9）。

供服务端 Web 端远程查看 client_new 自身运行日志：只允许读取 logs 目录内的
.log 文件，四个命令均为只读，不做任何写入与删除。

命令契约（服务端 ↔ Agent 载荷统一 snake 键）：
- action=log_files：列出日志文件清单 → {success, data:{files:[{name,size,mtime_ms}]}}
- action=log_read：按文件名+offset 读增量文本 → {success, data:{text, offset, file_size, rotated}}
- action=log_page：按页码读行区间（浏览模式翻页）
  → {success, data:{lines, page, page_size, total_lines, file_size, has_more}}
- action=log_search：关键字扫描（任意匹配，fixed-strings 语义）→ {success, data:{hits, total, truncated, scanned_lines}}

业务数据统一收在 data 字段：响应经服务端 AgentResponseWebUI 模型中转（extra=ignore，
仅保留声明字段），顶层业务字段会被丢弃，与 requestType=7 资源协议的 data 契约对齐。
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from utils.common import get_client_root_dir
from utils.logger import log as logger

# 日志目录基准：与 utils/logger.py 完全一致（打包态为 exe 所在目录，源码态为项目根）
LOG_DIR = Path(get_client_root_dir()) / "logs"

# 单次增量读取最大字节数
MAX_READ_BYTES = 262144
# 增量读取遇到无换行窗口时的最大扩展窗口：日志存在数百 KB 的单行（任务下发 payload
# 全量记录），256KB 窗口装不下会导致"永远找不到换行"，在此上限内扩窗尽量避免撕裂行
MAX_LINE_WINDOW_BYTES = 1024 * 1024
# 搜索最大命中数
MAX_SEARCH_HITS = 200
# 搜索单行最大返回字符数
MAX_SEARCH_LINE_CHARS = 2048
# 单文件大小上限（control.log 可能很大，读取只按 offset 增量，不受此限；列目录仅提示）
SUPPORTED_SUFFIX = ".log"

# 分页默认页大小与上限
PAGE_SIZE_DEFAULT = 500
PAGE_SIZE_MAX = 2000
# 分页单行返回字符上限（日志中存在数百 KB 的单行 payload，不截断会撑爆 WebSocket 响应与前端渲染）
PAGE_LINE_MAX_CHARS = 4096
# 分页单次响应字节软上限：达到后停止追加行，剩余部分翻页续读，防止单响应过大
PAGE_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
# 行索引缓存：{文件绝对路径: (建立索引时的文件大小, [各行起始字节偏移])}
# 文件追加变大时增量扩展、变小（轮转/清理）时重建，避免每次翻页全文件扫描
_LINE_INDEX_CACHE: dict[str, tuple[int, list[int]]] = {}


def _resolve_log_file(name: str) -> Path:
    """
    校验文件名并解析为 logs 目录内的绝对路径（白名单：仅 logs 目录内 *.log，防路径穿越）。
    :param name: 日志文件名（如 2026-10-10.log / control.log）
    :return: 文件绝对路径
    :raises ValueError: 文件名非法或越界
    """
    cleaned = str(name or "").strip()
    if not cleaned or "\\" in cleaned or "/" in cleaned or ":" in cleaned or cleaned.startswith("."):
        raise ValueError(f"日志文件名非法: {name}")
    if not cleaned.endswith(SUPPORTED_SUFFIX):
        raise ValueError(f"仅支持读取 {SUPPORTED_SUFFIX} 日志文件: {name}")
    target = (LOG_DIR / cleaned).resolve()
    root = LOG_DIR.resolve()
    if root not in target.parents:
        raise ValueError("日志文件路径越界")
    return target


class AgentLogService:
    """Agent 本机运行日志只读命令处理器。"""

    @classmethod
    async def handle_request(cls, message: dict) -> dict:
        """
        统一入口：按 action 分发到具体命令（异步门面）。

        四个命令的实现体均为同步文件 IO（log_search 最长可扫描 60 秒、
        log_page 首次翻页需全文件建行索引），若直接在事件循环内执行会阻塞
        Agent WebSocket 收发与心跳，导致服务端误判离线并断开连接，
        因此统一放入线程池执行。
        :param message: 服务端下发的请求载荷，含 action 与命令参数
        :return: 结构化结果，success=False 时带 message
        """
        return await asyncio.to_thread(cls.handle_request_sync, message)

    @classmethod
    def handle_request_sync(cls, message: dict) -> dict:
        """
        统一入口的同步实现体：按 action 分发到具体命令。
        :param message: 服务端下发的请求载荷，含 action 与命令参数
        :return: 结构化结果，success=False 时带 message
        """
        action = str(message.get("action") or "").strip()
        try:
            if action == "log_files":
                return cls._wrap(cls.list_files())
            if action == "log_read":
                return cls._wrap(cls.read_increment(message))
            if action == "log_page":
                return cls._wrap(cls.page(message))
            if action == "log_search":
                return cls._wrap(cls.search(message))
            return {"success": False, "message": f"未知日志命令: {action or '(空)'}"}
        except ValueError as e:
            return {"success": False, "message": str(e)}
        except FileNotFoundError:
            return {"success": False, "message": "日志文件不存在"}
        except OSError as e:
            logger.error(f"Agent 日志命令执行失败: action={action}, error={e}")
            return {"success": False, "message": f"日志读取失败: {e}"}

    @staticmethod
    def _wrap(result: dict) -> dict:
        """
        把命令结果包装为 {success, data} 契约：业务数据收进 data 字段，
        避免顶层业务字段被服务端 AgentResponseWebUI 模型（extra=ignore）丢弃。
        :param result: 命令原始结果
        :return: 包装后响应
        """
        return {"success": bool(result.get("success", True)), "data": result}

    @staticmethod
    def list_files() -> dict:
        """
        列出 logs 目录一层内的 .log 文件清单。
        :return: {success, log_dir不存在标志, files:[{name,size,mtime_ms}]}
        """
        files: list[dict] = []
        if LOG_DIR.is_dir():
            for entry in sorted(LOG_DIR.iterdir(), key=lambda p: p.name):
                if not entry.is_file() or not entry.name.endswith(SUPPORTED_SUFFIX):
                    continue
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                files.append(
                    {
                        "name": entry.name,
                        "size": stat.st_size,
                        "mtime_ms": int(stat.st_mtime * 1000),
                    }
                )
        return {"success": True, "files": files}

    @staticmethod
    def read_increment(message: dict) -> dict:
        """
        从指定字节偏移读取新增完整文本（实时 tail 核心，与 loguru 写入并行安全）。

        大行处理：日志中存在远超 MAX_READ_BYTES 的单行（如任务下发 payload 全量记录）。
        读取窗口内找不到换行符时，若窗口已读到文件当前末尾（说明整行尚未写完或行确实
        超长），则截断输出该半行并推进偏移——否则偏移将永久卡死在大行起点，之后所有
        日志（含后续正常小行）都无法再被读到。只有"窗口内无换行且后面还有更多字节"
        （半行内容必然还有下文）才保守等待、不推进偏移。

        :param message: 含 name（文件名）、offset（上次读取结束偏移）
        :return: {success, text, offset, file_size, rotated, truncated_line}
                 rotated=True 表示文件已轮转/重建（偏移越界），调用方应从 0 重读；
                 truncated_line=True 表示本次输出以被截断的超长半行结尾，调用方可提示
        """
        name = str(message.get("name") or "")
        path = _resolve_log_file(name)
        offset = max(0, int(message.get("offset") or 0))
        file_size = path.stat().st_size
        if offset > file_size:
            # 文件被按天轮转（新文件比旧偏移小）或被 retention 清理：要求从头重读
            logger.info(f"Agent 日志偏移越界判定为已轮转: name={name}, offset={offset}, size={file_size}")
            return {
                "success": True,
                "text": "",
                "offset": 0,
                "file_size": file_size,
                "rotated": True,
                "truncated_line": False,
            }
        if offset == file_size:
            return {
                "success": True,
                "text": "",
                "offset": offset,
                "file_size": file_size,
                "rotated": False,
                "truncated_line": False,
            }
        read_size = min(MAX_READ_BYTES, file_size - offset)
        with path.open("rb") as file_obj:
            file_obj.seek(offset)
            raw = file_obj.read(read_size)
        text = raw.decode("utf-8", errors="replace")
        truncated_line = False
        last_newline = text.rfind("\n")
        if last_newline < 0:
            # 窗口内无换行：可能是超长单行（行长远超 MAX_READ_BYTES），扩窗重读一次，
            # 尽量把整行读进来；此前版本在此场景直接"保守等待"，偏移永久卡死在大行起点
            expand_to = min(MAX_LINE_WINDOW_BYTES, file_size - offset)
            if expand_to > read_size:
                with path.open("rb") as file_obj:
                    file_obj.seek(offset)
                    raw = file_obj.read(expand_to)
                text = raw.decode("utf-8", errors="replace")
                last_newline = text.rfind("\n")
                read_size = expand_to
            if last_newline < 0:
                # 扩窗后仍无换行：行已超过 1MB 上限（或整行尚未写完）。
                # 若窗口已到文件末尾，输出半行并推进偏移，避免永久卡死（行尾撕裂由
                # 下一轮增量自然衔接）；若后面还有字节，保守等待下次读取
                if offset + read_size >= file_size:
                    truncated_line = True
                    new_offset = offset + len(text.encode("utf-8", errors="replace"))
                    logger.warning(
                        f"Agent 日志增量读取遇到超长半行已截断输出: name={name}, offset={offset}, window={read_size}"
                    )
                else:
                    new_offset = offset
                return {
                    "success": True,
                    "text": "" if new_offset == offset else text,
                    "offset": new_offset,
                    "file_size": file_size,
                    "rotated": False,
                    "truncated_line": truncated_line,
                }
        # 有完整换行（或扩窗后找到了换行）：截到最后一个完整换行，半行留给下次
        text = text[: last_newline + 1]
        new_offset = offset + len(text.encode("utf-8", errors="replace"))
        return {
            "success": True,
            "text": text,
            "offset": new_offset,
            "file_size": file_size,
            "rotated": False,
            "truncated_line": truncated_line,
        }

    @staticmethod
    def _get_line_offsets(path: Path, file_size: int) -> list[int]:
        """
        获取（必要时构建）"行号 -> 字节偏移"索引。
        索引按文件绝对路径缓存，附建立时的文件大小：大小一致直接复用；
        文件已变化（追加/轮转/清理）时全量重扫。日志文件通常 MB 级，
        1MB/块顺序扫描毫秒级完成，正确性优先于增量优化。
        :param path: 日志文件绝对路径
        :param file_size: 当前文件大小（调用前 stat 得到）
        :return: 行起始偏移数组（下标=0-based 行号，首元素恒为 0；
                 末元素为最后一行起始偏移；文件行数即数组长度）
        """
        key = str(path)
        cached = _LINE_INDEX_CACHE.get(key)
        if cached and cached[0] == file_size:
            return cached[1]
        if cached:
            logger.info(f"Agent 日志行索引随文件变化重建: {path.name}, cached_size={cached[0]}, now={file_size}")
        offsets = [0]
        chunk_size = 1024 * 1024
        with path.open("rb") as file_obj:
            position = 0
            while True:
                chunk = file_obj.read(chunk_size)
                if not chunk:
                    break
                idx = 0
                while True:
                    nl = chunk.find(b"\n", idx)
                    if nl < 0:
                        break
                    offsets.append(position + nl + 1)
                    idx = nl + 1
                position += len(chunk)
                if len(offsets) > 4_000_000:
                    # 防御：异常膨胀的索引（单文件超 400 万行）中止并提示
                    logger.warning(f"Agent 日志行索引超过上限: {path.name}, lines={len(offsets)}")
                    raise ValueError("日志文件行数超出索引上限")
        _LINE_INDEX_CACHE[key] = (file_size, offsets)
        return offsets

    @staticmethod
    def page(message: dict) -> dict:
        """
        按页码读取行区间（浏览模式翻页），行号为文件内真实行号（1-based）。
        :param message: 含 name、page（1-based，负数表示倒数第 N 页）、page_size、order（asc/desc）
                        order=desc 时返回该页内行按行号倒序（最新的在前）
        :return: {success, lines:[{line_no,content,truncated}], page, page_size, total_lines, file_size, has_more}
        """
        name = str(message.get("name") or "")
        path = _resolve_log_file(name)
        file_size = path.stat().st_size
        page_size = max(1, min(int(message.get("page_size") or PAGE_SIZE_DEFAULT), PAGE_SIZE_MAX))
        order = "desc" if str(message.get("order") or "asc").lower() == "desc" else "asc"
        offsets = AgentLogService._get_line_offsets(path, file_size)
        # 文件以 \n 结尾时，索引末元素指向 EOF 会多出一个幻影空行（该"行"无内容），
        # 直接剔除，保证 total_lines 与编辑器/日志工具的真实行数一致
        if len(offsets) > 1 and offsets[-1] >= file_size:
            offsets = offsets[:-1]
        total_lines = len(offsets)
        req_page = int(message.get("page") or 1)
        if req_page < 0:
            # 负数页码 = 倒数第 N 页（-1 为最后一页），浏览模式默认从最近日志开始
            page = max(1, (total_lines + page_size - 1) // page_size + req_page + 1)
        else:
            page = max(1, req_page)
        max_page = max(1, (total_lines + page_size - 1) // page_size)
        if page > max_page:
            page = max_page
        start_line = (page - 1) * page_size
        end_line = min(start_line + page_size, total_lines)
        lines: list[dict] = []
        response_bytes = 0
        truncated_flag = False
        if start_line < total_lines:
            with path.open("rb") as file_obj:
                for line_no in range(start_line + 1, end_line + 1):
                    line_start = offsets[line_no - 1]
                    line_end = offsets[line_no] if line_no < total_lines else file_size
                    file_obj.seek(line_start)
                    raw = file_obj.read(min(line_end - line_start, PAGE_LINE_MAX_CHARS * 4 + 8))
                    text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    # 单行超限（如数百 KB 的 payload 行）截断返回，标记 truncated 供前端提示
                    over_limit = (
                        line_end - line_start > PAGE_LINE_MAX_CHARS * 4 + 8 or len(text) > PAGE_LINE_MAX_CHARS
                    )
                    if over_limit:
                        text = text[:PAGE_LINE_MAX_CHARS]
                        truncated_flag = True
                    lines.append({"line_no": line_no, "content": text, "truncated": over_limit})
                    response_bytes += len(text.encode("utf-8", errors="replace"))
                    if response_bytes >= PAGE_MAX_RESPONSE_BYTES and line_no < end_line:
                        truncated_flag = True
                        break
        has_more = end_line < total_lines
        return {
            "success": True,
            "lines": lines if order == "asc" else list(reversed(lines)),
            "page": page,
            "page_size": page_size,
            "total_lines": total_lines,
            "file_size": file_size,
            "has_more": has_more,
            "truncated": truncated_flag,
        }

    @staticmethod
    def search(message: dict) -> dict:
        """
        在指定日志文件中扫描关键字（任意匹配，忽略大小写可选）。
        :param message: 含 name、keywords（str 或 list）、ignore_case、limit
        :return: {success, hits:[{name,line_no,content}], total, truncated, scanned_lines}
        """
        name = str(message.get("name") or "")
        path = _resolve_log_file(name)
        raw_keywords = message.get("keywords") or []
        if isinstance(raw_keywords, str):
            raw_keywords = [raw_keywords]
        keywords = [str(k or "").strip() for k in raw_keywords if str(k or "").strip()]
        if not keywords:
            return {"success": False, "message": "搜索关键字不能为空"}
        ignore_case = bool(message.get("ignore_case", True))
        limit = max(1, min(int(message.get("limit") or MAX_SEARCH_HITS), MAX_SEARCH_HITS))

        normalized = [k.lower() for k in keywords] if ignore_case else keywords
        hits: list[dict] = []
        truncated = False
        scanned_lines = 0
        started_at = time.monotonic()
        with path.open("rb") as file_obj:
            for line_no, raw_line in enumerate(file_obj, start=1):
                scanned_lines = line_no
                try:
                    text = raw_line.decode("utf-8", errors="replace")
                except Exception:
                    continue
                compare = text.lower() if ignore_case else text
                if any(k in compare for k in normalized):
                    content = text.rstrip("\r\n")
                    if len(content) > MAX_SEARCH_LINE_CHARS:
                        content = content[:MAX_SEARCH_LINE_CHARS]
                        truncated_flag = True
                    else:
                        truncated_flag = False
                    hits.append({"name": name, "line_no": line_no, "content": content, "truncated": truncated_flag})
                    if len(hits) >= limit:
                        truncated = True
                        break
                # 保护：单次扫描超过 60 秒中止（大文件全量扫描兜底）
                if line_no % 20000 == 0 and time.monotonic() - started_at > 60:
                    truncated = True
                    logger.warning(f"Agent 日志搜索超时中止: name={name}, scanned={line_no}")
                    break
        return {
            "success": True,
            "hits": hits,
            "total": len(hits),
            "truncated": truncated,
            "scanned_lines": scanned_lines,
        }
