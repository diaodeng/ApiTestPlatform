"""工单 DB 在线查看的路径与文件校验纯工具。

职责边界：只做路径归一化、后缀/文件头校验和 SQL 标识符转义，不访问数据库、不读写文件内容。
设计目标：杜绝前端传入任意路径导致越权读取工单解压目录之外的文件。
"""
from __future__ import annotations

from pathlib import Path

# 允许在线查看的数据库文件后缀（统一小写比较）
DB_FILE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".db3", ".s3db", ".sl3"}

# SQLite 数据库文件固定文件头，用于排除"后缀是 .db 但其实是文本/压缩包"的误判
SQLITE_FILE_HEADER = b"SQLite format 3\x00"

# 数据库附带文件后缀：这些文件不单独出现在文件列表里，但只读打开失败时需要一起复制
DB_COMPANION_SUFFIXES = ("-wal", "-shm", "-journal")


def normalize_relative_path(raw_path: str | None) -> str:
    """
    归一化前端传入的相对路径：统一分隔符、去掉首尾空白与开头的 ./。

    :param raw_path: 前端传入的原始相对路径
    :return: 归一化后的相对路径
    :raises ValueError: 路径为空时抛出
    """
    text = str(raw_path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    if not text:
        raise ValueError("数据库文件路径不能为空")
    return text


def is_db_file_name(path: Path) -> bool:
    """
    判断文件是否具备数据库文件后缀，并排除 -wal/-shm/-journal 附带文件。

    :param path: 文件路径
    :return: 是否可能是数据库文件
    """
    name = path.name.lower()
    if name.endswith(DB_COMPANION_SUFFIXES):
        return False
    return path.suffix.lower() in DB_FILE_SUFFIXES


def is_sqlite_file(path: Path) -> bool:
    """
    通过文件头判断是否为标准 SQLite 数据库文件。

    :param path: 文件路径
    :return: 文件头匹配时为 True
    """
    try:
        if not path.is_file() or path.stat().st_size < len(SQLITE_FILE_HEADER):
            return False
        with path.open("rb") as file_obj:
            return file_obj.read(len(SQLITE_FILE_HEADER)) == SQLITE_FILE_HEADER
    except OSError:
        return False


def resolve_db_path(extract_dir: Path, relative_path: str) -> Path:
    """
    把相对路径解析为解压目录内的真实数据库文件路径，并做越权与格式校验。

    校验顺序：相对路径 -> 目录归属 -> 符号链接 -> 文件存在 -> 后缀 -> 文件头。
    :param extract_dir: 解压根目录
    :param relative_path: 前端传入的相对路径
    :return: 通过校验的数据库文件绝对路径
    :raises ValueError: 任一项校验失败时抛出中文业务提示
    """
    normalized = normalize_relative_path(relative_path)
    candidate = Path(normalized)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("数据库文件路径不合法")

    root = extract_dir.resolve()
    target = (root / candidate).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("数据库文件路径不在当前日志解压目录内") from exc

    if target.is_symlink():
        raise ValueError("不允许查看符号链接形式的数据库文件")
    if not target.is_file():
        raise ValueError(f"数据库文件不存在：{normalized}")
    if not is_db_file_name(target):
        raise ValueError("仅支持 .db / .sqlite / .sqlite3 等 SQLite 数据库文件")
    if not is_sqlite_file(target):
        raise ValueError("该文件不是标准 SQLite 数据库（文件头不匹配），无法在线打开")
    return target


def quote_identifier(name: str) -> str:
    """
    转义 SQLite 标识符（表名/字段名），用双引号包裹并转义内部双引号。

    :param name: 原始标识符
    :return: 可安全拼接进 SQL 的标识符
    """
    return '"' + str(name or "").replace('"', '""') + '"'


def build_friendly_size(size: int) -> str:
    """
    把字节数格式化为易读文本，用于错误提示。

    :param size: 字节数
    :return: 如 512 B / 12.3 KB / 1.2 GB
    """
    value = float(max(int(size or 0), 0))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"