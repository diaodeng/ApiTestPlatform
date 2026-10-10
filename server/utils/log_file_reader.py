"""通用日志文件读取工具：行索引、分页读取、倒序取尾、关键字搜索。

无状态、无数据库、无外部网络副作用的纯工具能力，供服务端日志查看、
后续工单日志 LogService 迁移等跨链路场景共用。

行索引设计参照 modules.ticket.service.log_pull.ticket_log_service.LogService：
为日志文件建立"行号 -> 字节偏移"索引文件（.lineidx），之后任意行区间可 O(1) seek 读取，
避免查看大日志时全量扫描。索引文件带 size/mtime/encoding 校验，文件变化自动重建。
"""

from __future__ import annotations

import codecs
import json
import re
import shutil
import subprocess
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from utils.log_util import logger

# 行索引文件后缀
LINE_INDEX_SUFFIX = ".lineidx"
# 行索引结构版本，字段含义变化时递增以触发重建
LINE_INDEX_ENCODING_VERSION = 1
# 单行内容最大字符数，超过则截断，避免超大行导致 JSON 序列化与前端渲染卡顿
MAX_LINE_LENGTH = 102400
# 默认单页行数
DEFAULT_PAGE_SIZE = 500
# 默认搜索命中上限
DEFAULT_SEARCH_LIMIT = 200
# 搜索进程保护超时秒数
SEARCH_TIMEOUT_SECONDS = 30


class LogFileReadError(Exception):
    """日志文件读取失败业务异常，message 可直接展示给用户。"""

    def __init__(self, code: str, message: str):
        """
        :param code: 错误码，如 FILE_NOT_FOUND / PATH_INVALID
        :param message: 可直接展示的错误描述
        """
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class LogLine:
    """单行日志内容。"""

    line_no: int
    content: str
    truncated: bool
    original_length: int


@dataclass(frozen=True)
class LogSearchHit:
    """单条搜索命中。"""

    file: str
    line_no: int
    content: str
    truncated: bool


def _detect_file_encoding(path: Path) -> str:
    """
    读取文件头部样本探测文本编码，utf-8 优先，中文环境回退 gb 系。
    :param path: 文件路径
    :return: 编码名称
    """
    try:
        with path.open("rb") as file_obj:
            sample = file_obj.read(65536)
    except OSError:
        return "utf-8"
    if not sample:
        return "utf-8"
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        codecs.getincrementaldecoder("utf-8")("strict").decode(sample, final=False)
        return "utf-8"
    except UnicodeDecodeError:
        pass
    for fallback_encoding in ("gb18030", "gbk", "big5"):
        try:
            codecs.getincrementaldecoder(fallback_encoding)("strict").decode(sample, final=False)
            return fallback_encoding
        except UnicodeDecodeError:
            continue
    return "utf-8"


def _line_index_path(path: Path) -> Path:
    """
    获取日志文件对应的行索引文件路径。
    :param path: 日志文件路径
    :return: 行索引路径（同目录同名 + .lineidx）
    """
    return path.with_name(f"{path.name}{LINE_INDEX_SUFFIX}")


def ensure_line_index(path: Path) -> dict:
    """
    确保日志文件存在"行号 -> 字节偏移"索引，文件未变化时直接复用已有索引。
    :param path: 日志文件路径
    :return: 索引元数据 dict，含 size/mtime_ns/line_count/encoding
    :raises LogFileReadError: 文件不存在或不可读
    """
    if not path.is_file():
        raise LogFileReadError("FILE_NOT_FOUND", f"日志文件不存在: {path.name}")
    stat = path.stat()
    index_path = _line_index_path(path)
    detected_encoding = _detect_file_encoding(path)
    if index_path.exists():
        try:
            with index_path.open("r", encoding="utf-8") as file_obj:
                meta = json.loads(file_obj.readline() or "{}")
            if (
                meta.get("size") == stat.st_size
                and meta.get("mtime_ns") == stat.st_mtime_ns
                and meta.get("encoding_version") == LINE_INDEX_ENCODING_VERSION
                and meta.get("encoding") == detected_encoding
            ):
                return meta
        except Exception as exc:
            logger.warning(f"读取日志行索引失败，将重建索引，path={path}，reason={exc}")

    logger.info(f"开始构建日志行索引，path={path}，size={stat.st_size}")
    line_count = 0
    index_path.parent.mkdir(parents=True, exist_ok=True)
    temp_index_path = index_path.with_name(f"{index_path.name}.tmp")
    with path.open("rb") as source, temp_index_path.open("w", encoding="utf-8", newline="\n") as temp_index_file:
        while True:
            offset = source.tell()
            line = source.readline()
            if not line:
                break
            line_count += 1
            temp_index_file.write(f"{offset}\n")
    meta = {
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "line_count": line_count,
        "encoding": detected_encoding,
        "encoding_version": LINE_INDEX_ENCODING_VERSION,
        "created_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
    }
    with index_path.open("w", encoding="utf-8", newline="\n") as index_file:
        index_file.write(json.dumps(meta, ensure_ascii=False) + "\n")
        with temp_index_path.open("r", encoding="utf-8") as temp_index_file:
            shutil.copyfileobj(temp_index_file, index_file)
    temp_index_path.unlink(missing_ok=True)
    logger.info(f"日志行索引构建完成，path={path}，line_count={line_count}")
    return meta


def _read_line_offsets(path: Path, start: int, end: int) -> list[tuple[int, int]]:
    """
    从行索引中读取指定行范围的字节偏移。
    :param path: 日志文件路径
    :param start: 起始行号（1 开始）
    :param end: 结束行号（含）
    :return: (行号, 字节偏移) 列表
    """
    offsets: list[tuple[int, int]] = []
    index_path = _line_index_path(path)
    with index_path.open("r", encoding="utf-8") as index_file:
        next(index_file, None)
        for line_no, raw_offset in enumerate(index_file, start=1):
            if line_no < start:
                continue
            if line_no > end:
                break
            try:
                offsets.append((line_no, int(raw_offset.strip())))
            except ValueError:
                logger.warning(f"日志行索引偏移非法，path={path}，line={line_no}")
    return offsets


def read_lines_by_index(path: Path, start: int, end: int) -> list[LogLine]:
    """
    基于行索引读取指定行区间，不扫描整份日志；超长行截断。
    :param path: 日志文件路径
    :param start: 起始行号（1 开始）
    :param end: 结束行号（含）
    :return: LogLine 列表
    :raises LogFileReadError: 文件不存在
    """
    meta = ensure_line_index(path)
    total = int(meta.get("line_count") or 0)
    if total <= 0 or end < start:
        return []
    normalized_start = max(int(start or 1), 1)
    normalized_end = min(int(end or total), total)
    offsets = _read_line_offsets(path, normalized_start, normalized_end)
    encoding = str(meta.get("encoding") or "utf-8")
    result: list[LogLine] = []
    with path.open("rb") as source:
        for line_no, offset in offsets:
            source.seek(offset)
            content = source.readline().decode(encoding, errors="replace")
            original_length = len(content)
            if original_length > MAX_LINE_LENGTH:
                truncated_content = content[:MAX_LINE_LENGTH]
                last_newline = truncated_content.rfind("\n")
                if last_newline > 0:
                    truncated_content = truncated_content[:last_newline]
                result.append(LogLine(line_no, truncated_content, True, original_length))
            else:
                result.append(LogLine(line_no, content.rstrip("\r\n"), False, original_length))
    return result


def read_tail_lines(path: Path, tail_size: int) -> tuple[list[LogLine], int]:
    """
    读取文件末尾指定行数的日志（倒序查看的主要入口）。
    :param path: 日志文件路径
    :param tail_size: 期望取回的末尾行数
    :return: (LogLine 列表，文件总行数)
    :raises LogFileReadError: 文件不存在
    """
    meta = ensure_line_index(path)
    total = int(meta.get("line_count") or 0)
    if total <= 0:
        return [], 0
    size = max(1, min(int(tail_size or DEFAULT_PAGE_SIZE), 5000))
    start = max(total - size + 1, 1)
    return read_lines_by_index(path, start, total), total


def read_page_lines(path: Path, page: int, page_size: int) -> tuple[list[LogLine], int]:
    """
    按页读取日志行，页号从 1 开始，第 1 页为文件开头。
    :param path: 日志文件路径
    :param page: 页号（1 开始）
    :param page_size: 每页行数
    :return: (LogLine 列表，文件总行数)
    :raises LogFileReadError: 文件不存在
    """
    meta = ensure_line_index(path)
    total = int(meta.get("line_count") or 0)
    if total <= 0:
        return [], 0
    size = max(10, min(int(page_size or DEFAULT_PAGE_SIZE), 2000))
    normalized_page = max(1, int(page or 1))
    start = (normalized_page - 1) * size + 1
    if start > total:
        return [], total
    return read_lines_by_index(path, start, start + size - 1), total


def locate_keyword(keyword: str) -> int | None:
    """
    在行索引中定位关键字第一次出现的行号（用于搜索结果跳转预读，当前未使用保留）。
    :param keyword: 关键字
    :return: 行号，未找到返回 None
    """
    del keyword
    return None


def _locate_rg_executable() -> str | None:
    """
    定位 ripgrep 可执行文件。
    :return: 可执行文件路径，未找到返回 None
    """
    return shutil.which("rg") or shutil.which("rg.exe") or shutil.which("ripgrep") or shutil.which("ripgrep.exe")


_RG_LINE_PATTERN = re.compile(r"^(.+?):(\d+):(.*)$", re.DOTALL)
# rg --max-columns-preview 在超长行末尾附加的说明文本
_RG_OMITTED_SUFFIX = re.compile(r"\s+\[\.\.\. omitted end of long line\]$")


def search_keywords(
    keywords: list[str],
    target_files: list[Path],
    *,
    base_dir: Path,
    ignore_case: bool = False,
    limit: int = DEFAULT_SEARCH_LIMIT,
) -> list[LogSearchHit]:
    """
    使用 ripgrep 在指定文件列表中搜索关键字（任意匹配，fixed-strings 模式）。
    未找到 rg 时自动降级为 Python 逐文件扫描。
    :param keywords: 关键字列表（至少一个）
    :param target_files: 待搜索文件绝对路径列表
    :param base_dir: rg 进程工作目录（相对路径输出以此为基准）
    :param ignore_case: 是否忽略大小写
    :param limit: 最大返回命中数
    :return: 命中列表
    """
    cleaned_keywords = [str(k or "").strip() for k in keywords if str(k or "").strip()]
    cleaned_files = [f for f in target_files if f.is_file()]
    if not cleaned_keywords or not cleaned_files:
        return []
    executable = _locate_rg_executable()
    if executable:
        return _search_by_rg(cleaned_keywords, cleaned_files, base_dir, ignore_case, limit)
    return _search_by_python(cleaned_keywords, cleaned_files, ignore_case, limit)


def _search_by_rg(
    keywords: list[str],
    target_files: list[Path],
    base_dir: Path,
    ignore_case: bool,
    limit: int,
) -> list[LogSearchHit]:
    """
    ripgrep 搜索实现：单进程多 -e 表达式，输出解析为命中。
    :param keywords: 关键字列表
    :param target_files: 文件绝对路径列表
    :param base_dir: 工作目录
    :param ignore_case: 是否忽略大小写
    :param limit: 命中上限
    :return: 命中列表
    """
    command = [
        _locate_rg_executable() or "rg",
        "-n",
        "--no-heading",
        "--with-filename",
        "--color",
        "never",
        "--fixed-strings",
        "--max-columns",
        "4096",
        "--max-columns-preview",
    ]
    if ignore_case:
        command.append("--ignore-case")
    for keyword in keywords:
        command.extend(["-e", keyword])
    command.extend(["--", *[str(f) for f in target_files]])
    hits: list[LogSearchHit] = []
    try:
        completed = subprocess.run(
            command,
            cwd=str(base_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SEARCH_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning(f"rg 日志搜索执行失败，降级为 Python 扫描，reason={exc}")
        return _search_by_python(keywords, target_files, ignore_case, limit)
    for raw_line in completed.stdout.splitlines():
        match = _RG_LINE_PATTERN.match(raw_line)
        if not match:
            continue
        content = _RG_OMITTED_SUFFIX.sub("", match.group(3))
        hits.append(
            LogSearchHit(
                file=match.group(1).replace("\\", "/"),
                line_no=int(match.group(2)),
                content=content,
                truncated=_RG_OMITTED_SUFFIX.search(match.group(3)) is not None,
            )
        )
        if len(hits) >= limit:
            break
    return hits


def _search_by_python(
    keywords: list[str],
    target_files: list[Path],
    ignore_case: bool,
    limit: int,
) -> list[LogSearchHit]:
    """
    Python 逐文件扫描降级实现，无 rg 环境时使用。
    :param keywords: 关键字列表
    :param target_files: 文件绝对路径列表
    :param ignore_case: 是否忽略大小写
    :param limit: 命中上限
    :return: 命中列表
    """
    hits: list[LogSearchHit] = []
    normalized = [k.lower() for k in keywords] if ignore_case else keywords
    for file_path in target_files:
        try:
            with file_path.open("rb") as file_obj:
                for line_no, raw_line in enumerate(file_obj, start=1):
                    try:
                        text = raw_line.decode("utf-8", errors="replace")
                    except Exception:
                        continue
                    compare = text.lower() if ignore_case else text
                    if any(k in compare for k in normalized):
                        hits.append(
                            LogSearchHit(
                                file=str(file_path).replace("\\", "/"),
                                line_no=line_no,
                                content=text.rstrip("\r\n")[:MAX_LINE_LENGTH],
                                truncated=len(text) > MAX_LINE_LENGTH,
                            )
                        )
                        if len(hits) >= limit:
                            return hits
        except OSError as exc:
            logger.warning(f"Python 日志搜索读取文件失败，path={file_path}，reason={exc}")
    return hits


def iter_new_text(path: Path, offset: int, max_bytes: int = 262144) -> dict:
    """
    从指定字节偏移读取文件新增文本（实时 tail 核心）：只读文件末尾新增部分，不全量扫描。
    :param path: 日志文件路径
    :param offset: 上次读取结束的字节偏移，0 表示从头读
    :param max_bytes: 单次最多返回的字节数
    :return: dict(text=新增文本, offset=新偏移, file_size=当前文件大小, truncated=是否因上限截断)
    :raises LogFileReadError: 文件不存在
    """
    if not path.is_file():
        raise LogFileReadError("FILE_NOT_FOUND", f"日志文件不存在: {path.name}")
    file_size = path.stat().st_size
    normalized_offset = max(0, int(offset or 0))
    if normalized_offset > file_size:
        # 文件被轮转/清理导致偏移越界，要求调用方从头重读
        raise LogFileReadError("OFFSET_INVALID", "文件已变化，偏移失效")
    encoding = _detect_file_encoding(path)
    read_size = min(max(1, int(max_bytes or 262144)), 1048576)
    with path.open("rb") as file_obj:
        file_obj.seek(normalized_offset)
        raw = file_obj.read(read_size)
    text = raw.decode(encoding, errors="replace")
    # 截到最后一个完整换行，剩余半行留给下次读取，避免输出撕裂的半行
    last_newline = text.rfind("\n")
    if last_newline >= 0:
        text = text[: last_newline + 1]
        new_offset = normalized_offset + len(text.encode(encoding, errors="replace"))
    else:
        # 没有完整行（或末尾正好无换行），仅在未到文件尾时保守等待
        if normalized_offset + len(raw) < file_size:
            text = ""
        new_offset = normalized_offset + len(raw if text else b"")
    return {
        "text": text,
        "offset": new_offset,
        "file_size": file_size,
        "truncated": len(raw) >= read_size and last_newline < 0,
    }


def read_keyword_context(path: Path, line_no: int, before: int = 2, after: int = 2) -> list[LogLine]:
    """
    读取指定行号前后若干行上下文。
    :param path: 日志文件路径
    :param line_no: 中心行号（1 开始）
    :param before: 前置行数
    :param after: 后置行数
    :return: LogLine 列表
    :raises LogFileReadError: 文件不存在
    """
    meta = ensure_line_index(path)
    total = int(meta.get("line_count") or 0)
    if total <= 0:
        return []
    start = max(1, int(line_no) - max(0, before))
    end = min(total, int(line_no) + max(0, after))
    return read_lines_by_index(path, start, end)


def tail_buffer(lines: list[LogLine], max_lines: int) -> list[LogLine]:
    """
    截取列表末尾若干行（环形缓冲语义）。
    :param lines: 原始行列表
    :param max_lines: 保留的末尾行数
    :return: 截断后的行列表
    """
    if max_lines <= 0 or len(lines) <= max_lines:
        return lines
    return list(deque(lines, maxlen=max_lines))
