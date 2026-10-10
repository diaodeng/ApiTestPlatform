"""Agent 本机运行日志只读服务（requestType=9）。

供服务端 Web 端远程查看 client_new 自身运行日志：只允许读取 logs 目录内的
.log 文件，三个命令均为只读，不做任何写入与删除。

命令契约（服务端 ↔ Agent 载荷统一 snake 键）：
- action=log_files：列出日志文件清单 → {success, data:{files:[{name,size,mtime_ms}]}}
- action=log_read：按文件名+offset 读增量文本 → {success, data:{text, offset, file_size, rotated}}
- action=log_search：关键字扫描（任意匹配，fixed-strings 语义）→ {success, data:{hits, total, truncated, scanned_lines}}

业务数据统一收在 data 字段：响应经服务端 AgentResponseWebUI 模型中转（extra=ignore，
仅保留声明字段），顶层业务字段会被丢弃，与 requestType=7 资源协议的 data 契约对齐。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from utils.common import get_client_root_dir
from utils.logger import log as logger

# 日志目录基准：与 utils/logger.py 完全一致（打包态为 exe 所在目录，源码态为项目根）
LOG_DIR = Path(get_client_root_dir()) / "logs"

# 单次增量读取最大字节数
MAX_READ_BYTES = 262144
# 搜索最大命中数
MAX_SEARCH_HITS = 200
# 搜索单行最大返回字符数
MAX_SEARCH_LINE_CHARS = 2048
# 单文件大小上限（control.log 可能很大，读取只按 offset 增量，不受此限；列目录仅提示）
SUPPORTED_SUFFIX = ".log"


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
        统一入口：按 action 分发到具体命令。
        :param message: 服务端下发的请求载荷，含 action 与命令参数
        :return: 结构化结果，success=False 时带 message
        """
        action = str(message.get("action") or "").strip()
        try:
            if action == "log_files":
                return cls._wrap(cls.list_files())
            if action == "log_read":
                return cls._wrap(cls.read_increment(message))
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
        :param message: 含 name（文件名）、offset（上次读取结束偏移）
        :return: {success, text, offset, file_size, rotated}
                 rotated=True 表示文件已轮转/重建（偏移越界），调用方应从 0 重读
        """
        name = str(message.get("name") or "")
        path = _resolve_log_file(name)
        offset = max(0, int(message.get("offset") or 0))
        file_size = path.stat().st_size
        if offset > file_size:
            # 文件被按天轮转（新文件比旧偏移小）或被 retention 清理：要求从头重读
            logger.info(f"Agent 日志偏移越界判定为已轮转: name={name}, offset={offset}, size={file_size}")
            return {"success": True, "text": "", "offset": 0, "file_size": file_size, "rotated": True}
        if offset == file_size:
            return {"success": True, "text": "", "offset": offset, "file_size": file_size, "rotated": False}
        read_size = min(MAX_READ_BYTES, file_size - offset)
        with path.open("rb") as file_obj:
            file_obj.seek(offset)
            raw = file_obj.read(read_size)
        text = raw.decode("utf-8", errors="replace")
        # 截到最后一个完整换行，半行留给下次，避免输出撕裂
        last_newline = text.rfind("\n")
        if last_newline >= 0:
            text = text[: last_newline + 1]
            new_offset = offset + len(text.encode("utf-8", errors="replace"))
        else:
            # 无完整新行：保守等待，偏移不推进
            text = ""
            new_offset = offset
        return {"success": True, "text": text, "offset": new_offset, "file_size": file_size, "rotated": False}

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
