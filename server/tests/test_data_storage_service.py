"""数据存储配置服务单元测试：密码加密拆分、运行时解析与渠道校验（DB 用内存库，网络打桩）。"""
import json

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.storage.entity.do.data_storage_do import DataStorageConfig
from modules.storage.entity.vo.data_storage_vo import DataStorageSaveModel, StorageSftpFieldModel
from modules.storage.service.data_storage_service import DataStorageService


@pytest_asyncio.fixture
async def db_session():
    """创建存储配置测试所需的 SQLite 会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[DataStorageConfig.__table__]))
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _save_model(**overrides) -> DataStorageSaveModel:
    payload = {
        "storage_name": "审计SFTP",
        "storage_type": "sftp",
        "sftp": {
            "host": "10.0.0.9",
            "port": 2222,
            "username": "audit",
            "password": "S3cret!",
            "base_dir": "/data/audit",
        },
        "enabled": True,
        "remark": "",
    }
    payload.update(overrides)
    return DataStorageSaveModel(**payload)


async def test_create_splits_plain_and_encrypted_fields(db_session):
    """创建：非敏感字段进 config_json，密码走密文列；响应模型不回传密码。"""
    config_id = await DataStorageService.create_storage(db_session, _save_model(), "tester")
    await db_session.commit()
    row = await db_session.get(DataStorageConfig, int(config_id))
    plain = json.loads(row.config_json)
    assert plain == {"host": "10.0.0.9", "port": 2222, "username": "audit", "baseDir": "/data/audit"}
    assert "S3cret!" not in row.config_json
    assert row.secret_cipher and "S3cret!" not in row.secret_cipher

    public = DataStorageService.build_public_row(row)
    assert public.has_password is True
    assert "password" not in public.model_dump(by_alias=True)


async def test_resolve_sftp_config_decrypts_runtime_only(db_session):
    """按 config_id 解析运行时 SftpConfig：密码解密只在内存值对象中。"""
    from modules.storage.entity.vo.data_storage_vo import DataStorageQueryModel

    config_id = await DataStorageService.create_storage(db_session, _save_model(), "tester")
    await db_session.commit()
    config = await DataStorageService.resolve_sftp_config_by_id(db_session, int(config_id))
    assert (config.host, config.port, config.username, config.password) == ("10.0.0.9", 2222, "audit", "S3cret!")
    assert config.base_directory == "/data/audit"

    # 列表页不报错，验证常规查询链路
    page = await DataStorageService.list_page(db_session, DataStorageQueryModel())
    assert page["total"] == 1

    # 停用后拒绝解析（导数渠道校验口径）
    row = await db_session.get(DataStorageConfig, int(config_id))
    row.enabled = "0"
    await db_session.commit()
    with pytest.raises(ValueError, match="已停用"):
        await DataStorageService.resolve_sftp_config_by_id(db_session, int(config_id))


async def test_edit_empty_password_keeps_secret(db_session):
    """编辑：密码留空沿用旧密文；填写则覆盖。"""
    config_id = await DataStorageService.create_storage(db_session, _save_model(), "tester")
    await db_session.commit()
    old_cipher = (await db_session.get(DataStorageConfig, int(config_id))).secret_cipher

    edit_model = _save_model(sftp=StorageSftpFieldModel(host="10.0.0.10", username="audit", password="", base_dir="/d"))
    await DataStorageService.update_storage(db_session, int(config_id), edit_model, "tester")
    await db_session.commit()
    row = await db_session.get(DataStorageConfig, int(config_id))
    assert row.secret_cipher == old_cipher
    config = await DataStorageService.resolve_sftp_config_by_id(db_session, int(config_id))
    assert config.host == "10.0.0.10" and config.password == "S3cret!"


async def test_duplicate_name_rejected(db_session):
    """同类型名称判重（下拉以名称辨认，重名易误选）。"""
    await DataStorageService.create_storage(db_session, _save_model(), "tester")
    await db_session.commit()
    with pytest.raises(ValueError, match="同名"):
        await DataStorageService.create_storage(db_session, _save_model(), "other")
