"""静态内部人员身份解析，供人员规则和人员池兜底共同使用。"""
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from module_admin.entity.do.user_do import SysUser
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketAssignmentIdentityService:
    """解析系统用户和纯邮箱人员。"""

    @classmethod
    def resolve_person(cls, db: Session, person: Any) -> dict[str, Any] | None:
        """返回同一身份的 ID、名称、邮箱，解析失败不拼接旧人字段。"""
        if not isinstance(person, dict):
            return None
        user_id = SyncUtil.safe_int(person.get("userId")) or 0
        email = str(person.get("email") or "").strip()
        if user_id > 0:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.user_id == user_id,
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                )
                .first()
            )
            if user:
                return {
                    "userId": user.user_id,
                    "name": user.nick_name or user.user_name,
                    "email": email or str(user.email or "").strip(),
                    "source": "system_user",
                }
            logger.warning(f"工单人员映射引用的用户不存在或已停用: userId={user_id}")
            return None
        if not email:
            return None
        user = (
            db.query(SysUser)
            .filter(
                SysUser.status == "0",
                SysUser.del_flag == "0",
                func.lower(SysUser.email) == email.lower(),
            )
            .first()
        )
        if user:
            return {
                "userId": user.user_id,
                "name": user.nick_name or user.user_name,
                "email": email,
                "source": "email_matched_user",
            }
        # 纯外部邮箱人：本系统无账号，ID 置空、名称取邮箱前缀（用户确认口径），邮箱保留供圈人
        return {
            "userId": None,
            "name": email.split("@", 1)[0] or email,
            "email": email,
            "source": "external_email",
        }

