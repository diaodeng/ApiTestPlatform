"""配置任务运行结束后的凭证自动回写回归测试。

背景：`_writeback_credential_after_finish` 曾误用 `binding.revision` 取期望版本号，
但 `AuthCredentialBinding` 没有 revision 列，导致每次自动回写都抛 AttributeError
并被外层 except 静默吞掉，配置任务的回写从未成功且无审计痕迹（生产实锤：
writebackCredentialEnabled=True 的运行结束后凭证 revision 与审计日志均无变化）。
"""

import json
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from config.database import Base
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.service import task_run_service
from modules.configuration_task.service.task_run_service import (
    ConfigurationTaskRunService,
)
from modules.credential.entity.do.credential_do import (
    AuthCredential,
    AuthCredentialBinding,
)

RUN_ID = 810000000000101
CREDENTIAL_ID = 810000000000102
BINDING_ID = 810000000000103


@pytest_asyncio.fixture
async def db_session():
    """创建回写测试所需的 SQLite 会话（凭证域两张表 + 运行表）。

    凭证域 DO 带 MySQL 排序规则（utf8_general_ci），先在原始连接注册
    排序规则别名再建引擎复用，与 ticket 域测试的既有做法一致。
    """
    import sqlite3

    from sqlalchemy.pool import StaticPool

    raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
    raw_conn.create_collation(
        "utf8_general_ci",
        lambda left, right: (left > right) - (left < right),
    )
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        future=True,
        poolclass=StaticPool,
        creator=lambda: raw_conn,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    AuthCredential.__table__,
                    AuthCredentialBinding.__table__,
                    ConfigurationTaskRun.__table__,
                ],
            )
        )
    session_maker = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_maker() as session:
        yield session
    await engine.dispose()


def _now() -> datetime:
    return datetime.now()


async def _seed_binding_and_run(db, *, writeback_enabled: bool) -> None:
    """写入凭证 6 场景的等价测试数据：凭证 revision=7 + 可回写绑定 + 已成功运行。"""
    db.add(
        AuthCredential(
            credential_id=CREDENTIAL_ID,
            credential_type="browser_storage",
            credential_name="测试凭证",
            secret_cipher_text="cipher",
            secret_mask="{}",
            enabled=1,
            revision=7,
            create_time=_now(),
            update_time=_now(),
        )
    )
    db.add(
        AuthCredentialBinding(
            binding_id=BINDING_ID,
            binding_name="测试绑定",
            credential_id=CREDENTIAL_ID,
            business_type="web_case",
            projection_type="playwright_storage",
            target_url="https://example.com",
            sharing_mode="exclusive_refresh",
            writeback_enabled=1 if writeback_enabled else 0,
            enabled=1,
            create_time=_now(),
            update_time=_now(),
        )
    )
    db.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=1,
            task_version_id=2,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="SUCCESS",
            business_status="SUCCESS",
            evidence_status="NOT_REQUIRED",
            evidence_missing_json="[]",
            run_params_json=json.dumps(
                {"credentialBindingId": str(BINDING_ID), "writebackCredentialEnabled": True}
            ),
            input_snapshot_json="{}",
            result_json="{}",
            started_at=_now(),
            ended_at=_now(),
            create_by="tester",
            create_time=_now(),
            update_by="tester",
            update_time=_now(),
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_writeback_uses_credential_revision_and_succeeds(db_session, monkeypatch):
    """回写应使用凭证的 revision 作为乐观锁期望值并成功更新凭证。

    修复前：binding.revision 不存在 → AttributeError → 凭证 revision 不变。
    """
    await _seed_binding_and_run(db_session, writeback_enabled=True)
    run = await db_session.get(ConfigurationTaskRun, RUN_ID)
    payload = {
        "runtimeDebug": {
            "persistContextFinalState": {
                "cookies": [{"name": "__token_", "value": "v", "domain": ".example.com"}],
                "origins": [],
            }
        }
    }

    called = {}

    async def _fake_writeback(db, binding_id, model, operator):
        called["binding_id"] = binding_id
        called["expected_revision"] = model.expected_revision
        # 模拟乐观锁命中：凭证 revision 更新为 expected_revision + 1
        cred = await db.get(AuthCredential, CREDENTIAL_ID)
        cred.revision = model.expected_revision + 1
        await db.commit()
        return {"success": True, "message": "浏览器状态已回写", "status": "success"}

    monkeypatch.setattr(
        task_run_service.CredentialWritebackService,
        "writeback_storage_state",
        staticmethod(_fake_writeback),
    )

    await ConfigurationTaskRunService._writeback_credential_after_finish(
        db_session, run, payload
    )

    # 期望版本号必须来自凭证（revision=7），而不是绑定（无 revision 列）
    assert called.get("expected_revision") == 7, (
        "回写期望版本号应取凭证 revision=7；若为 1 说明仍在读不存在的绑定 revision"
    )
    assert called.get("binding_id") == BINDING_ID


@pytest.mark.asyncio
async def test_writeback_skips_when_writeback_disabled(db_session, monkeypatch):
    """绑定未开启回写时应被回写服务拒绝且不更新凭证（静默分支仅记日志）。"""
    await _seed_binding_and_run(db_session, writeback_enabled=False)
    run = await db_session.get(ConfigurationTaskRun, RUN_ID)
    payload = {
        "runtimeDebug": {
            "persistContextFinalState": {
                "cookies": [{"name": "__token_", "value": "v", "domain": ".example.com"}],
                "origins": [],
            }
        }
    }

    async def _fake_writeback(db, binding_id, model, operator):
        return {
            "success": False,
            "message": "当前绑定未开启凭证回写",
            "status": "writeback_disabled",
        }

    monkeypatch.setattr(
        task_run_service.CredentialWritebackService,
        "writeback_storage_state",
        staticmethod(_fake_writeback),
    )

    # 不应抛异常（回写失败不影响运行终态）
    await ConfigurationTaskRunService._writeback_credential_after_finish(
        db_session, run, payload
    )

    cred = await db_session.get(AuthCredential, CREDENTIAL_ID)
    assert cred.revision == 7, "回写被拒绝时凭证 revision 不应变化"


@pytest.mark.asyncio
async def test_writeback_skips_when_final_state_missing(db_session, monkeypatch):
    """结束事件缺少最终浏览器状态时应跳过回写且不抛异常。"""
    await _seed_binding_and_run(db_session, writeback_enabled=True)
    run = await db_session.get(ConfigurationTaskRun, RUN_ID)

    called = {"n": 0}

    async def _fake_writeback(db, binding_id, model, operator):
        called["n"] += 1
        return {"success": True}

    monkeypatch.setattr(
        task_run_service.CredentialWritebackService,
        "writeback_storage_state",
        staticmethod(_fake_writeback),
    )

    await ConfigurationTaskRunService._writeback_credential_after_finish(
        db_session, run, {"runtimeDebug": {}}
    )

    assert called["n"] == 0, "缺少最终状态时不应调用回写服务"
