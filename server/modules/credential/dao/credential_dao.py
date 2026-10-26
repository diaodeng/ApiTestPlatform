from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.credential.entity.do.credential_do import (
    AuthCredential,
    AuthCredentialAuthConfig,
    AuthCredentialBinding,
    AuthCredentialLease,
    AuthCredentialOperationLog,
)


async def commit_session(db: AsyncSession | Session) -> None:
    """会话类型自适应提交：同步 Session 的 commit() 返回 None，不能 await。"""
    if isinstance(db, AsyncSession):
        await db.commit()
    else:
        db.commit()


async def rollback_session(db: AsyncSession | Session) -> None:
    """会话类型自适应回滚。"""
    if isinstance(db, AsyncSession):
        await db.rollback()
    else:
        db.rollback()


class CredentialDao:
    """凭证管理数据访问层（异步），只承担 ORM 查询与持久化。

    说明：get_credential / get_binding 被 configuration_task 等未迁移域在同步
    链路调用，保留同步变体（*_sync）；全部域收口后删除（阶段6）。
    """

    @classmethod
    async def get_credential(cls, db: AsyncSession | Session, credential_id: int):
        """会话类型自适应：同步 Session（未迁移域）自动走同步变体，避免 await 同步结果。"""
        if not isinstance(db, AsyncSession):
            return cls.get_credential_sync(db, credential_id)
        stmt = select(AuthCredential).where(
            AuthCredential.credential_id == credential_id, AuthCredential.del_flag == "0"
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_credential_sync(cls, db: Session, credential_id: int):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(AuthCredential)
            .filter(AuthCredential.credential_id == credential_id, AuthCredential.del_flag == "0")
            .first()
        )

    @classmethod
    async def list_credentials(
        cls,
        db: AsyncSession,
        keyword: str = "",
        enabled: bool | None = None,
        credential_type: str | None = None,
        auth_mode: str | None = None,
        last_refresh_status: str | None = None,
    ):
        """凭证列表查询（全量，内部链路与调度使用）。"""
        stmt = cls._build_credential_list_stmt(keyword, enabled, credential_type, auth_mode, last_refresh_status)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    def _build_credential_list_stmt(
        cls,
        keyword: str = "",
        enabled: bool | None = None,
        credential_type: str | None = None,
        auth_mode: str | None = None,
        last_refresh_status: str | None = None,
    ):
        """构建凭证列表查询语句：条件集中在此，全量与分页共用，避免口径漂移。"""
        stmt = select(AuthCredential).where(AuthCredential.del_flag == "0")
        if keyword:
            stmt = stmt.where(AuthCredential.credential_name.like(f"%{keyword}%"))
        if enabled is not None:
            stmt = stmt.where(AuthCredential.enabled == enabled)
        if credential_type:
            stmt = stmt.where(AuthCredential.credential_type == credential_type)
        if auth_mode:
            stmt = stmt.where(AuthCredential.auth_mode == auth_mode)
        if last_refresh_status:
            stmt = stmt.where(AuthCredential.last_refresh_status == last_refresh_status)
        return stmt.order_by(AuthCredential.credential_id.desc())

    @classmethod
    async def page_credentials(
        cls,
        db: AsyncSession,
        query,
    ) -> tuple[list, int]:
        """凭证列表分页查询：返回 (当页 ORM 实体列表, 总数)。

        实体而非 dict：service 的 to_model 需要逐行查 auth_config 组装安全响应，
        dict 重建会丢 ORM 关联能力；count 复用筛选条件、去掉 order_by。
        """
        stmt = cls._build_credential_list_stmt(
            query.keyword,
            query.enabled,
            getattr(query, "credential_type", None),
            getattr(query, "auth_mode", None),
            getattr(query, "last_refresh_status", None),
        )
        total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar() or 0
        page_stmt = stmt.offset((max(int(query.page_num), 1) - 1) * int(query.page_size)).limit(int(query.page_size))
        rows = (await db.execute(page_stmt)).scalars().all()
        return list(rows), int(total)

    @classmethod
    async def add_credential(cls, db: AsyncSession | Session, values: dict) -> AuthCredential:
        """会话类型自适应：同步 Session（未迁移域）走同步 flush。"""
        row = AuthCredential(**values)
        db.add(row)
        if isinstance(db, AsyncSession):
            await db.flush()
        else:
            db.flush()
        return row

    @classmethod
    async def update_credential(
        cls, db: AsyncSession | Session, credential_id: int, values: dict, expected_revision: int | None = None
    ) -> bool:
        """会话类型自适应：同步 Session（未迁移域）走同步 execute，避免 await 同步结果。"""
        stmt = update(AuthCredential).where(
            AuthCredential.credential_id == credential_id, AuthCredential.del_flag == "0"
        )
        if expected_revision is not None:
            stmt = stmt.where(AuthCredential.revision == expected_revision)
        if isinstance(db, AsyncSession):
            result = await db.execute(stmt.values(**values))
        else:
            result = db.execute(stmt.values(**values))
        return result.rowcount == 1

    @classmethod
    async def get_auth_config(cls, db: AsyncSession | Session, credential_id: int):
        """会话类型自适应：同步 Session（未迁移域）走同步 query。"""
        if not isinstance(db, AsyncSession):
            return (
                db.query(AuthCredentialAuthConfig)
                .filter(AuthCredentialAuthConfig.credential_id == credential_id)
                .first()
            )
        stmt = select(AuthCredentialAuthConfig).where(
            AuthCredentialAuthConfig.credential_id == credential_id
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def save_auth_config(cls, db: AsyncSession | Session, credential_id: int, values: dict) -> None:
        """会话类型自适应：同步 Session（未迁移域）走同步 query/execute。"""
        row = await cls.get_auth_config(db, credential_id)
        if row:
            stmt = (
                update(AuthCredentialAuthConfig)
                .where(AuthCredentialAuthConfig.auth_config_id == row.auth_config_id)
                .values(**{**values, "update_time": datetime.now()})
            )
            if isinstance(db, AsyncSession):
                await db.execute(stmt)
            else:
                db.execute(stmt)
        else:
            db.add(AuthCredentialAuthConfig(credential_id=credential_id, **values))

    @classmethod
    async def get_binding(cls, db: AsyncSession | Session, binding_id: int):
        """会话类型自适应：同步 Session（未迁移域）自动走同步变体，避免 await 同步结果。"""
        if not isinstance(db, AsyncSession):
            return cls.get_binding_sync(db, binding_id)
        stmt = select(AuthCredentialBinding).where(
            AuthCredentialBinding.binding_id == binding_id, AuthCredentialBinding.del_flag == "0"
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_binding_sync(cls, db: Session, binding_id: int):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(AuthCredentialBinding)
            .filter(AuthCredentialBinding.binding_id == binding_id, AuthCredentialBinding.del_flag == "0")
            .first()
        )

    @classmethod
    def _build_binding_list_stmt(
        cls,
        keyword: str = "",
        business_type: str | None = None,
        credential_id: int | str | None = None,
        projection_type: str | None = None,
        enabled: bool | None = None,
    ):
        """构建绑定列表查询语句：条件集中在此，全量与分页共用，避免口径漂移。"""
        stmt = select(AuthCredentialBinding).where(AuthCredentialBinding.del_flag == "0")
        if keyword:
            stmt = stmt.where(AuthCredentialBinding.binding_name.like(f"%{keyword}%"))
        if business_type:
            stmt = stmt.where(AuthCredentialBinding.business_type == business_type)
        if credential_id:
            stmt = stmt.where(AuthCredentialBinding.credential_id == int(credential_id))
        if projection_type:
            stmt = stmt.where(AuthCredentialBinding.projection_type == projection_type)
        if enabled is not None:
            stmt = stmt.where(AuthCredentialBinding.enabled == enabled)
        return stmt.order_by(AuthCredentialBinding.binding_id.desc())

    @classmethod
    async def list_bindings(
        cls,
        db: AsyncSession,
        business_type: str | None = None,
    ):
        """绑定列表查询（全量，binding-options 等内部链路使用）。"""
        stmt = cls._build_binding_list_stmt(business_type=business_type)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def page_bindings(
        cls,
        db: AsyncSession,
        query,
    ) -> tuple[list, int]:
        """绑定列表分页查询：返回 (当页 ORM 实体列表, 总数)。

        实体而非 dict：service 的 to_model 需要逐行查凭证摘要组装响应。
        """
        stmt = cls._build_binding_list_stmt(
            getattr(query, "keyword", "") or "",
            getattr(query, "business_type", None),
            getattr(query, "credential_id", None),
            getattr(query, "projection_type", None),
            getattr(query, "enabled", None),
        )
        total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar() or 0
        page_stmt = stmt.offset((max(int(query.page_num), 1) - 1) * int(query.page_size)).limit(int(query.page_size))
        rows = (await db.execute(page_stmt)).scalars().all()
        return list(rows), int(total)

    @classmethod
    async def get_first_enabled_binding_by_credential(cls, db: AsyncSession, credential_id: int):
        """取凭证第一个启用绑定，供浏览器刷新确定回写目标与凭证忙检查。"""
        stmt = (
            select(AuthCredentialBinding)
            .where(
                AuthCredentialBinding.credential_id == credential_id,
                AuthCredentialBinding.enabled.is_(True),
                AuthCredentialBinding.del_flag == "0",
            )
            .order_by(AuthCredentialBinding.binding_id)
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_binding(cls, db: AsyncSession | Session, values: dict) -> AuthCredentialBinding:
        """会话类型自适应：同步 Session（未迁移域）走同步 flush。"""
        row = AuthCredentialBinding(**values)
        db.add(row)
        if isinstance(db, AsyncSession):
            await db.flush()
        else:
            db.flush()
        return row

    @classmethod
    async def update_binding(cls, db: AsyncSession | Session, binding_id: int, values: dict) -> bool:
        """会话类型自适应：同步 Session（未迁移域）走同步 execute，避免 await 同步结果。"""
        stmt = (
            update(AuthCredentialBinding)
            .where(AuthCredentialBinding.binding_id == binding_id, AuthCredentialBinding.del_flag == "0")
            .values(**values)
        )
        if isinstance(db, AsyncSession):
            result = await db.execute(stmt)
        else:
            result = db.execute(stmt)
        return result.rowcount == 1

    @classmethod
    async def add_operation_log(cls, db: AsyncSession | Session, values: dict) -> None:
        """审计日志写入；db.add 对两种会话语义一致，无需分流。"""
        db.add(AuthCredentialOperationLog(**values))

    @classmethod
    async def list_operation_logs(cls, db: AsyncSession, credential_id: int | None = None, limit: int = 100):
        """查询脱敏审计日志，DAO 不返回凭证明文。"""
        stmt = select(AuthCredentialOperationLog)
        if credential_id is not None:
            stmt = stmt.where(AuthCredentialOperationLog.credential_id == credential_id)
        stmt = stmt.order_by(
            AuthCredentialOperationLog.create_time.desc(), AuthCredentialOperationLog.operation_id.desc()
        ).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def list_active_leases(cls, db: AsyncSession, credential_id: int | None = None):
        """查询当前未过期租约。"""
        stmt = select(AuthCredentialLease).where(AuthCredentialLease.expires_at > datetime.now())
        if credential_id is not None:
            stmt = stmt.where(AuthCredentialLease.credential_id == credential_id)
        stmt = stmt.order_by(AuthCredentialLease.expires_at.asc())
        return (await db.execute(stmt)).scalars().all()
