from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.credential.entity.do.credential_do import (
    AuthCredential,
    AuthCredentialAuthConfig,
    AuthCredentialBinding,
    AuthCredentialLease,
    AuthCredentialOperationLog,
)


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
    async def list_credentials(cls, db: AsyncSession, keyword: str = "", enabled: bool | None = None):
        stmt = select(AuthCredential).where(AuthCredential.del_flag == "0")
        if keyword:
            stmt = stmt.where(AuthCredential.credential_name.like(f"%{keyword}%"))
        if enabled is not None:
            stmt = stmt.where(AuthCredential.enabled == enabled)
        stmt = stmt.order_by(AuthCredential.credential_id.desc())
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_credential(cls, db: AsyncSession, values: dict) -> AuthCredential:
        row = AuthCredential(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_credential(
        cls, db: AsyncSession, credential_id: int, values: dict, expected_revision: int | None = None
    ) -> bool:
        stmt = update(AuthCredential).where(
            AuthCredential.credential_id == credential_id, AuthCredential.del_flag == "0"
        )
        if expected_revision is not None:
            stmt = stmt.where(AuthCredential.revision == expected_revision)
        result = await db.execute(stmt.values(**values))
        return result.rowcount == 1

    @classmethod
    async def get_auth_config(cls, db: AsyncSession, credential_id: int):
        stmt = select(AuthCredentialAuthConfig).where(
            AuthCredentialAuthConfig.credential_id == credential_id
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def save_auth_config(cls, db: AsyncSession, credential_id: int, values: dict) -> None:
        row = await cls.get_auth_config(db, credential_id)
        if row:
            await db.execute(
                update(AuthCredentialAuthConfig)
                .where(AuthCredentialAuthConfig.auth_config_id == row.auth_config_id)
                .values(**{**values, "update_time": datetime.now()})
            )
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
    async def list_bindings(cls, db: AsyncSession, business_type: str | None = None):
        stmt = select(AuthCredentialBinding).where(AuthCredentialBinding.del_flag == "0")
        if business_type:
            stmt = stmt.where(AuthCredentialBinding.business_type == business_type)
        stmt = stmt.order_by(AuthCredentialBinding.binding_id.desc())
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_binding(cls, db: AsyncSession, values: dict) -> AuthCredentialBinding:
        row = AuthCredentialBinding(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_binding(cls, db: AsyncSession, binding_id: int, values: dict) -> bool:
        result = await db.execute(
            update(AuthCredentialBinding)
            .where(AuthCredentialBinding.binding_id == binding_id, AuthCredentialBinding.del_flag == "0")
            .values(**values)
        )
        return result.rowcount == 1

    @classmethod
    async def add_operation_log(cls, db: AsyncSession, values: dict) -> None:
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
