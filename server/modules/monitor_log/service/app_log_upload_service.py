"""App 运行日志上传与查看服务。

App 端在用户授权（sys_user_config: app/log_upload_enabled.enabled=true）后手动上传
运行日志全文；服务端按用户落盘到 data/app_logs/{user_id}/，供 Web 端管理员查看。
仅存文本，不含请求体与 token（由 App 端 logger 机制保证）。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from module_admin.dao.user_config_dao import UserConfigDao
from utils.log_util import logger

# 存储根目录：server/data/app_logs（与工单日志 data/logs 同级独立目录）
BASE_DIR = Path(__file__).resolve().parents[3] / "data" / "app_logs"
# 单份日志大小上限（App 端日志文件本身约 200KB 旋转，留裕量）
MAX_LOG_TEXT_CHARS = 2_000_000
# 每用户保留的最新上传份数
KEEP_UPLOADS_PER_USER = 5
# 配置键：与 App 端 mine.vue 的开关写入保持一致
LOG_PERM_CONFIG_TYPE = "app"
LOG_PERM_CONFIG_KEY = "log_upload_enabled"
# 文件名安全校验（含日期时间与用户前缀，杜绝路径注入）
_FILE_NAME_PATTERN = re.compile(r"^\d{8}_\d{6}\.log$")


class AppLogUploadRequired(Exception):
    """用户未授权上传时的业务异常，message 可直接展示。"""

    def __init__(self, message: str = "未开启日志上传授权，请先在 App 个人中心开启"):
        super().__init__(message)
        self.message = message


def _user_dir(user_id: int) -> Path:
    """
    获取指定用户的日志存储目录。
    :param user_id: 用户ID
    :return: 目录路径
    """
    return BASE_DIR / str(int(user_id))


def is_upload_enabled(db: Session, user_id: int) -> bool:
    """
    校验用户是否已开启日志上传授权。
    :param db: 数据库会话
    :param user_id: 用户ID
    :return: 授权开启返回 True
    """
    config = UserConfigDao.get_user_config(db, user_id, LOG_PERM_CONFIG_TYPE, LOG_PERM_CONFIG_KEY)
    if not config or not config.config_value:
        return False
    try:
        value = json.loads(config.config_value) if isinstance(config.config_value, str) else config.config_value
        return bool(value and value.get("enabled"))
    except (ValueError, TypeError):
        return False


def save_upload(db: Session, user_id: int, user_name: str, log_text: str, reason: str) -> dict:
    """
    保存一次 App 日志上传：授权校验 → 落盘 → 清理历史超量份。
    :param db: 数据库会话
    :param user_id: 上传用户ID
    :param user_name: 上传用户名（元数据记录用）
    :param log_text: 日志全文
    :param reason: 上传原因备注
    :return: dict(file, size, uploadedAt)
    :raises AppLogUploadRequired: 未授权
    :raises ValueError: 内容为空或超限
    """
    if not is_upload_enabled(db, user_id):
        raise AppLogUploadRequired()
    text = str(log_text or "")
    if not text.strip():
        raise ValueError("日志内容为空")
    if len(text) > MAX_LOG_TEXT_CHARS:
        # 超限时保留最近的尾部（排查最关心最新日志）
        text = text[-MAX_LOG_TEXT_CHARS:]
        logger.warning(f"App 日志上传超限截断保留尾部: user_id={user_id}, chars={len(text)}")

    user_dir = _user_dir(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    file_name = f"{now.strftime('%Y%m%d_%H%M%S')}.log"
    target = user_dir / file_name
    target.write_text(text, encoding="utf-8")

    # 写元数据（与日志同目录 json，方便 Web 端列表展示）
    meta = {
        "userId": user_id,
        "userName": user_name,
        "reason": str(reason or ""),
        "uploadedAt": now.isoformat(sep=" ", timespec="seconds"),
        "size": len(text),
    }
    (user_dir / f"{file_name}.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 清理历史：仅保留最新 KEEP_UPLOADS_PER_USER 份
    _cleanup_old_uploads(user_dir, KEEP_UPLOADS_PER_USER)
    logger.info(f"App 日志上传成功: user_id={user_id}, user_name={user_name}, file={file_name}, size={len(text)}")
    return {"file": file_name, "size": len(text), "uploadedAt": meta["uploadedAt"]}


def _cleanup_old_uploads(user_dir: Path, keep: int) -> None:
    """
    清理用户目录中超出保留份数的旧上传（含元数据文件）。
    :param user_dir: 用户目录
    :param keep: 保留份数
    """
    uploads = sorted(
        (f for f in user_dir.glob("*.log") if _FILE_NAME_PATTERN.match(f.name)),
        key=lambda f: f.name,
        reverse=True,
    )
    for old in uploads[keep:]:
        old.unlink(missing_ok=True)
        old.with_name(f"{old.name}.meta.json").unlink(missing_ok=True)


def list_users_with_uploads(db: Session | None = None) -> list[dict]:
    """
    列出有上传日志的用户清单（按最近上传时间倒序）。
    :param db: 预留参数（当前列表来自文件系统，不需要 DB）
    :return: dict 列表，含 userId、latestAt、count
    """
    del db
    users: list[dict] = []
    if not BASE_DIR.is_dir():
        return users
    for user_dir in BASE_DIR.iterdir():
        if not user_dir.is_dir() or not user_dir.name.isdigit():
            continue
        uploads = [f for f in user_dir.glob("*.log") if _FILE_NAME_PATTERN.match(f.name)]
        if not uploads:
            continue
        latest = max(uploads, key=lambda f: f.name)
        users.append(
            {
                "userId": int(user_dir.name),
                "count": len(uploads),
                "latestAt": _read_uploaded_at(latest),
                "latestFile": latest.name,
            }
        )
    return sorted(users, key=lambda u: u["latestAt"], reverse=True)


def _read_uploaded_at(log_file: Path) -> str:
    """
    从元数据读取上传时间，缺失时回退文件 mtime。
    :param log_file: 日志文件路径
    :return: 时间字符串
    """
    meta_path = log_file.with_name(f"{log_file.name}.meta.json")
    try:
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return str(meta.get("uploadedAt") or "")
    except Exception:
        pass
    return datetime.fromtimestamp(log_file.stat().st_mtime).isoformat(sep=" ", timespec="seconds")


def list_uploads(user_id: int) -> list[dict]:
    """
    列出指定用户的历次上传清单（倒序）。
    :param user_id: 用户ID
    :return: dict 列表，含 file、size、uploadedAt、reason、userName
    """
    user_dir = _user_dir(user_id)
    if not user_dir.is_dir():
        return []
    result: list[dict] = []
    for log_file in sorted(
        (f for f in user_dir.glob("*.log") if _FILE_NAME_PATTERN.match(f.name)),
        key=lambda f: f.name,
        reverse=True,
    ):
        meta = {}
        meta_path = log_file.with_name(f"{log_file.name}.meta.json")
        try:
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        result.append(
            {
                "file": log_file.name,
                "size": log_file.stat().st_size,
                "uploadedAt": meta.get("uploadedAt") or _read_uploaded_at(log_file),
                "reason": meta.get("reason") or "",
                "userName": meta.get("userName") or "",
            }
        )
    return result


def read_upload(user_id: int, file_name: str, *, tail_chars: int = 200_000) -> dict:
    """
    读取指定上传日志内容（默认只取尾部，避免一次渲染超大文本）。
    :param user_id: 用户ID
    :param file_name: 文件名（YYYYMMDD_HHMMSS.log）
    :param tail_chars: 尾部字符数上限
    :return: dict(content, truncated, size)
    :raises ValueError: 文件名非法或不存在
    """
    cleaned = str(file_name or "").strip()
    if not _FILE_NAME_PATTERN.match(cleaned):
        raise ValueError("文件名非法")
    target = _user_dir(user_id) / cleaned
    if not target.is_file():
        raise ValueError("日志文件不存在")
    text = target.read_text(encoding="utf-8", errors="replace")
    size = len(text)
    truncated = size > tail_chars
    return {
        "content": text[-tail_chars:] if truncated else text,
        "truncated": truncated,
        "size": size,
    }
