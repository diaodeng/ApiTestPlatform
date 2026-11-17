"""服务端运行日志查看服务：目录扫描、分页读取、搜索、实时增量 tail。

只读 server/logs 自身产物（按天分目录的 app-*.log / error-*.log / mock-*.log 及历史平铺文件），
数据源为本地文件系统，不含业务规则；路径白名单收敛在 logs 根目录内，杜绝任意文件读取。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from utils import log_file_reader
from utils.log_file_reader import LogFileReadError, LogLine, LogSearchHit
from utils.log_util import LOG_ROLE, log_dir, logger

# 支持的日志类型前缀（按天目录内文件名形如 {前缀}-{角色}.log，如 app-api.log / app-celery_worker.log）
LOG_TYPE_PREFIXES = ("app", "error", "mock")
# 历史平铺文件匹配（旧版按天单文件，如 2026-05-20.log / error_2026-05-20.log；
# 旧版无角色后缀的按天目录文件 app.log 同样按"前缀+可选角色段"匹配）
_LOG_TYPE_NAME_PATTERN = re.compile(r"^(app|error|mock)(?:-[A-Za-z0-9_]+)?\.log$")
# 历史平铺文件匹配
_LEGACY_DATE_PATTERN = re.compile(r"^(?:app_)?(\d{4}-\d{2}-\d{2})\.log$")
_LEGACY_PREFIX_PATTERN = re.compile(r"^(app|error|mock)_(\d{4}-\d{2}-\d{2})\.log$")
# 单次接口返回的行数上限
MAX_PAGE_SIZE = 2000
# 搜索返回命中上限
MAX_SEARCH_LIMIT = 500
# 实时 tail 单次最大返回字节
MAX_STREAM_BYTES = 262144
# 日期参数合法性校验
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _logs_root() -> Path:
    """
    获取服务端日志根目录（与 loguru 配置一致：cwd/logs）。
    :return: 日志根目录绝对路径
    """
    return Path(log_dir)


def _safe_date_dir(date: str) -> Path:
    """
    校验日期参数并解析为日志目录，防止路径穿越。
    :param date: 日期字符串 YYYY-MM-DD
    :return: 日期目录路径
    :raises LogFileReadError: 日期格式非法
    """
    if not _DATE_PATTERN.match(str(date or "")):
        raise LogFileReadError("DATE_INVALID", "日期参数格式非法，应为 YYYY-MM-DD")
    target = (_logs_root() / date).resolve()
    root = _logs_root().resolve()
    if root not in target.parents and target != root:
        raise LogFileReadError("DATE_INVALID", "日期参数越界")
    return target


def list_dates() -> list[dict]:
    """
    列出可查看的日志日期：新式按天目录 + 历史平铺文件归并。
    :return: dict 列表，含 date（YYYY-MM-DD）、source（day_dir/legacy）、fileCount
    """
    root = _logs_root()
    merged: dict[str, dict] = {}
    if root.is_dir():
        for entry in root.iterdir():
            if entry.is_dir() and _DATE_PATTERN.match(entry.name):
                file_count = sum(1 for f in entry.iterdir() if f.is_file() and f.suffix == ".log")
                if file_count > 0:
                    merged[entry.name] = {"date": entry.name, "source": "day_dir", "fileCount": file_count}
            elif entry.is_file():
                legacy = _LEGACY_DATE_PATTERN.match(entry.name) or _LEGACY_PREFIX_PATTERN.match(entry.name)
                if legacy:
                    date = legacy.group(1) if legacy.lastindex == 1 else legacy.group(2)
                    info = merged.setdefault(date, {"date": date, "source": "legacy", "fileCount": 0})
                    info["fileCount"] += 1
    dates = sorted(merged.values(), key=lambda item: item["date"], reverse=True)
    return dates


def list_files(date: str) -> list[dict]:
    """
    列出指定日期可查看的日志文件清单。
    :param date: 日期字符串 YYYY-MM-DD
    :return: dict 列表，含 name、type（复合类型：前缀或前缀-角色）、size、lineCount、mtimeMs
    :raises LogFileReadError: 日期非法
    """
    date_dir = _safe_date_dir(date)
    if not date_dir.is_dir():
        return []
    files: list[dict] = []
    for entry in sorted(date_dir.iterdir(), key=lambda f: f.name):
        if not entry.is_file() or entry.suffix != ".log" or entry.name.endswith(LINE_INDEX_SUFFIX_ALIAS):
            continue
        # 文件名形如 app-api.log / error-celery_worker.log，去掉 .log 即复合类型代码；
        # 不匹配白名单前缀的文件（行索引、临时文件等）类型置空，仅展示不可读
        name_without_suffix = entry.name.replace(".log", "")
        log_type_code = name_without_suffix if _LOG_TYPE_NAME_PATTERN.match(entry.name) else ""
        meta = log_file_reader.ensure_line_index(entry)
        files.append(
            {
                "name": entry.name,
                "type": log_type_code,
                "size": entry.stat().st_size,
                "lineCount": int(meta.get("line_count") or 0),
                "mtimeMs": int(entry.stat().st_mtime * 1000),
            }
        )
    return files


# 行索引后缀（log_file_reader.LINE_INDEX_SUFFIX 为 ".lineidx"，此处 alias 便于文件名过滤）
LINE_INDEX_SUFFIX_ALIAS = ".lineidx"


def _resolve_date_file(date: str, log_type: str) -> Path:
    """
    按日期+复合日志类型解析出日志文件绝对路径（白名单前缀校验，杜绝任意文件名）。

    复合类型格式为 "{前缀}" 或 "{前缀}-{角色}"（如 app / app-api / app-celery_worker）：
    - 前缀-{角色}：优先精确匹配该角色文件；角色文件不存在时回退"该前缀任意角色文件"，
      兼容部署角色名调整或旧日志目录（如拿 api 角色查询但目录里只有 app-celery_worker.log）。
    - 纯前缀（如 app）：优先匹配本进程角色文件（app-{LOG_ROLE}.log，兼容旧版目录里
      的无后缀文件 app.log），都没有则回退该前缀任意角色文件（单角色部署场景）。
    新式按天目录优先；目录不存在时回退历史平铺文件（app→YYYY-MM-DD.log，其余→前缀_日期.log）。

    :param date: 日期字符串
    :param log_type: 复合日志类型（app / error / mock，可带 -角色 后缀）
    :return: 文件路径
    :raises LogFileReadError: 类型不在白名单或文件不存在
    """
    type_text = str(log_type or "").strip()
    prefix, _, role = type_text.partition("-")
    if prefix not in LOG_TYPE_PREFIXES or (role and not re.fullmatch(r"[A-Za-z0-9_]+", role)):
        raise LogFileReadError("TYPE_INVALID", f"不支持的日志类型: {log_type}")
    date_dir = _safe_date_dir(date)
    if date_dir.is_dir():
        # 组装候选文件名列表：精确匹配优先，回退无后缀旧名与本进程角色名
        candidates = []
        if role:
            candidates.append(f"{prefix}-{role}.log")
            candidates.append(f"{prefix}-{LOG_ROLE}.log")
        else:
            candidates.append(f"{prefix}-{LOG_ROLE}.log")
        candidates.append(f"{prefix}.log")
        for candidate_name in candidates:
            candidate = date_dir / candidate_name
            if candidate.is_file():
                return candidate
        # 前缀任意角色回退：按文件名排序取第一个该前缀文件
        for entry in sorted(date_dir.iterdir(), key=lambda f: f.name):
            if entry.is_file() and entry.name.startswith(f"{prefix}-") and entry.suffix == ".log":
                return entry
        # 目录存在但无该前缀文件：继续走历史平铺回退，保持与旧行为一致的错误口径
    # 历史平铺文件回退：app 类型即日期同名文件，error/mock 带前缀
    legacy_name = f"{date}.log" if prefix == "app" else f"{prefix}_{date}.log"
    return _logs_root() / legacy_name


def read_page(date: str, log_type: str, page: int, page_size: int) -> dict:
    """
    分页读取日志（第 1 页为文件开头）。
    :param date: 日期
    :param log_type: 日志类型
    :param page: 页号（1 开始）
    :param page_size: 每页行数
    :return: dict，含 file/lines/totalLines/page/pageSize/totalPages
    """
    path = _resolve_date_file(date, log_type)
    lines, total = log_file_reader.read_page_lines(path, page, min(page_size, MAX_PAGE_SIZE))
    size = max(10, min(int(page_size or log_file_reader.DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    return {
        "file": f"{date}/{path.name}",
        "lines": [_line_to_dict(line) for line in lines],
        "totalLines": total,
        "page": max(1, int(page or 1)),
        "pageSize": size,
        "totalPages": max(1, -(-total // size)),
    }


def read_tail(date: str, log_type: str, tail_size: int) -> dict:
    """
    读取日志末尾若干行（首次进入页面的默认视图）。
    :param date: 日期
    :param log_type: 日志类型
    :param tail_size: 末尾行数
    :return: dict 结构同 read_page，另含 offset（末尾字节偏移，供实时增量续读）
    """
    path = _resolve_date_file(date, log_type)
    lines, total = log_file_reader.read_tail_lines(path, min(tail_size, MAX_PAGE_SIZE))
    # 末尾续读偏移取行索引中"总行数+1"处没有值，改用最后一行的行号查其偏移；
    # loguru 每行必带换行，最后一行偏移+行长≈文件大小，用行偏移保证与增量读取坐标系一致。
    offset = _offset_after_last_line(path, total)
    return {
        "file": f"{date}/{path.name}",
        "lines": [_line_to_dict(line) for line in lines],
        "totalLines": total,
        "offset": offset,
        "fileSize": path.stat().st_size,
    }


def _offset_after_last_line(path: Path, total_lines: int) -> int:
    """
    计算指定总行数之后（文件末尾）的字节偏移。
    :param path: 日志文件路径
    :param total_lines: 当前行索引记录的总行数
    :return: 文件末尾字节偏移
    """
    if total_lines <= 0:
        return 0
    # loguru 每行必带换行且行索引按行完整扫描，索引有效时文件大小即末尾偏移；
    # 读取过程中文件可能又追加了新行，增量读取从该偏移续读能自然覆盖新追加内容。
    return path.stat().st_size


def read_increment(date: str, log_type: str, offset: int) -> dict:
    """
    实时 tail 增量读取：从上次偏移继续读新增完整行。
    :param date: 日期
    :param log_type: 日志类型
    :param offset: 上次读取结束的字节偏移
    :return: dict(text, offset, fileSize)，无新内容时 text 为空串
    """
    path = _resolve_date_file(date, log_type)
    return log_file_reader.iter_new_text(path, offset, MAX_STREAM_BYTES)


def search(
    date: str,
    keywords: list[str],
    *,
    log_type: str = "",
    ignore_case: bool = True,
    limit: int = MAX_SEARCH_LIMIT,
) -> dict:
    """
    在指定日期日志中搜索关键字（rg 加速，自动 Python 降级）。
    :param date: 日期
    :param keywords: 关键字列表（任意匹配）
    :param log_type: 限定单类型；为空时搜索该日期全部类型
    :param ignore_case: 是否忽略大小写
    :param limit: 命中上限
    :return: dict(file=date, hits=[{file,lineNo,content,truncated}], total)
    """
    date_dir = _safe_date_dir(date)
    if not date_dir.is_dir():
        # 历史平铺日期：目录不存在时用根目录下三类平铺文件（可能部分缺失，按存在过滤）
        targets = [
            _logs_root() / legacy_name
            for legacy_name in (f"{date}.log", f"error_{date}.log", f"mock_{date}.log")
            if (_logs_root() / legacy_name).is_file()
        ]
        if not targets:
            raise LogFileReadError("DATE_NOT_FOUND", f"该日期无日志: {date}")
    elif log_type:
        targets = [_resolve_date_file(date, log_type)]
    else:
        targets = [
            entry
            for entry in sorted(date_dir.iterdir(), key=lambda f: f.name)
            if entry.is_file() and entry.suffix == ".log" and not entry.name.endswith(LINE_INDEX_SUFFIX_ALIAS)
        ]
    cleaned = [str(k or "").strip() for k in keywords if str(k or "").strip()]
    if not cleaned:
        raise LogFileReadError("KEYWORD_EMPTY", "搜索关键字不能为空")
    search_base = date_dir if date_dir.is_dir() else _logs_root()
    hits: list[LogSearchHit] = log_file_reader.search_keywords(
        cleaned,
        targets,
        base_dir=search_base,
        ignore_case=ignore_case,
        limit=min(limit, MAX_SEARCH_LIMIT),
    )
    return {
        "file": date,
        "hits": [
            {
                "file": hit.file,
                "lineNo": hit.line_no,
                "content": hit.content,
                "truncated": hit.truncated,
            }
            for hit in hits
        ],
        "total": len(hits),
    }


def read_line(date: str, log_type: str, line_no: int, context: int = 0) -> dict:
    """
    读取单行及可选前后上下文（搜索结果跳转、超大行展开场景）。
    :param date: 日期
    :param log_type: 日志类型
    :param line_no: 行号（1 开始）
    :param context: 前后各取的上下文行数
    :return: dict(lines=[...])
    """
    path = _resolve_date_file(date, log_type)
    if context > 0:
        lines = log_file_reader.read_keyword_context(path, line_no, context, context)
    else:
        lines = log_file_reader.read_lines_by_index(path, line_no, line_no)
    return {"lines": [_line_to_dict(line) for line in lines]}


def _line_to_dict(line: LogLine) -> dict:
    """
    LogLine 转响应 dict。
    :param line: 日志行
    :return: dict(lineNo, content, truncated, originalLength)
    """
    return {
        "lineNo": line.line_no,
        "content": line.content,
        "truncated": line.truncated,
        "originalLength": line.original_length,
    }


def ensure_monitor_log_dir_ready() -> bool:
    """
    探测日志目录是否就绪（供接口快速失败与页面提示）。
    :return: 日志根目录存在且为目录时 True
    """
    return _logs_root().is_dir()


def get_tail_offset_by_line(date: str, log_type: str, line_no: int) -> int:
    """
    获取指定行号对应的字节偏移（从分页视图无缝切实时 tail 用）。
    :param date: 日期
    :param log_type: 日志类型
    :param line_no: 行号
    :return: 字节偏移
    """
    path = _resolve_date_file(date, log_type)
    meta = log_file_reader.ensure_line_index(path)
    total = int(meta.get("line_count") or 0)
    if line_no >= total:
        return path.stat().st_size
    offsets = log_file_reader._read_line_offsets(path, line_no, line_no)
    return offsets[0][1] if offsets else os.path.getsize(path)


def log_view_audit(action: str, detail: str) -> None:
    """
    记录日志查看动作审计（谁在什么时间看了什么日志由 controller 层用户信息补充）。
    :param action: 动作（page/tail/search/stream）
    :param detail: 详情（date/type/关键字等）
    """
    logger.info(f"服务端日志查看: action={action}, {detail}")
