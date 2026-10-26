"""数据查询数据源配置服务单元测试：CRUD 校验、密码保密、sys_config 迁移幂等（sqlite 内存库）。"""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config.database import Base
from modules.unidata.dao.unidata_datasource_dao import UnidataDatasourceDao
from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.entity.vo.unidata_datasource_vo import (
    UnidataDatasourceQueryModel,
    UnidataDatasourceSaveModel,
    UnidataDatasourceTestModel,
)
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_db_adapter import UnidataDbAdapter
from utils.api_key_util import ApiKeyUtil


@pytest.fixture
async def db_session():
    """sqlite 内存库会话：只建数据源表（SysConfig 带 MySQL collation，sqlite 无法建，读取侧统一 mock）。"""
    engine = create_async_engine("sqlite+aiosqlite://", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[UnidataDatasource.__table__])
        )
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with session_maker() as session:
        yield session
    await engine.dispose()


def _patch_legacy_config(monkeypatch, payload: dict | None):
    """打桩 sys_config 读取：返回指定 JSON 载荷（或 None 表示配置行不存在）。"""
    from module_admin.dao.config_dao import ConfigDao

    async def _fake_get(cls, db, key):
        if payload is None:
            return None
        return SimpleNamespace(
            config_name="大数据查询数据源配置",
            config_key=key,
            config_value=json.dumps(payload, ensure_ascii=False),
        )

    monkeypatch.setattr(ConfigDao, "get_config_detail_by_key", classmethod(_fake_get))


@pytest.fixture(autouse=True)
def _no_legacy_config(monkeypatch):
    """默认打桩 sys_config 读取为「无配置」：内存库不建 sys_config 表（其列带 MySQL collation）。

    服务在新增/编辑前也会做一次存量迁移检查，因此所有用例都需要该桩；
    迁移专项用例在自己的函数体内重新打桩即可覆盖。
    """
    _patch_legacy_config(monkeypatch, None)


def _save_model(source_type: str = "mysql", code: str = "local_mysql", password: str = "secret123", **overrides):
    """构造直连类型保存模型的便捷工厂；unidata 类型由 overrides 覆盖网关字段。"""
    payload = {
        "source_code": code,
        "source_name": "本地 MySQL",
        "source_type": source_type,
        "host": "127.0.0.1",
        "port": 3306,
        "username": "root",
        "password": password,
        "db_name": "dmall_order",
    }
    payload.update(overrides)
    return UnidataDatasourceSaveModel(**payload)


async def test_create_mysql_datasource_encrypts_password_and_hides_from_response(db_session):
    """新增直连数据源：密码必须以密文落库，响应模型不含密码字段仅 hasPassword 标记。"""
    datasource_id = await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")
    row = await UnidataDatasourceDao.get_by_id(db_session, int(datasource_id))
    assert row is not None
    assert row.password_cipher and row.password_cipher != "secret123"
    assert ApiKeyUtil.decrypt_api_key(row.password_cipher) == "secret123"
    page = await UnidataDatasourceService.list_page(db_session, UnidataDatasourceQueryModel())
    dumped = page.rows[0].model_dump(by_alias=True)
    assert dumped["hasPassword"] is True
    assert "password" not in dumped and "passwordCipher" not in dumped
    assert dumped["sourceType"] == "mysql"
    # 更新时间要能回传（此前只返回创建时间，列表「更新时间」列展示错误）
    assert dumped["updateTime"]


async def test_create_reuses_code_after_soft_delete(db_session):
    """软删后同编码可重建：编码唯一约束下软删行仍占位，重建前必须清理，否则插入抛 IntegrityError。"""
    first_id = int(await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester"))
    await UnidataDatasourceService.remove_datasource(db_session, first_id)
    assert (await UnidataDatasourceService.list_page(db_session, UnidataDatasourceQueryModel())).total == 0
    # 同编码重建必须成功（清理软删行，而不是抛数据库唯一约束错误）
    await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")
    page = await UnidataDatasourceService.list_page(db_session, UnidataDatasourceQueryModel())
    assert page.total == 1 and page.rows[0].source_code == "local_mysql"
    # 软删行应被物理清理，不残留第二行同编码记录（否则唯一约束会挡住后续重建）
    rows = list((await db_session.execute(select(UnidataDatasource))).scalars().all())
    assert len(rows) == 1 and rows[0].del_flag == "0"


async def test_update_switching_to_db_type_requires_password(db_session):
    """网关类型改直连类型且未填密码、库存也没有密码时必须拒绝（否则落库为不可用的直连配置）。"""
    datasource_id = int(
        await UnidataDatasourceService.create_datasource(
            db_session,
            _save_model(
                source_type="unidata",
                base_url="https://uatopen-d.rta-os.com",
                workbench_code="ddw_trade",
                credential_binding_id="3",
                host="",
                port=None,
                username="",
                password="",
            ),
            operator="tester",
        )
    )
    with pytest.raises(ValueError, match="必须设置数据库密码"):
        await UnidataDatasourceService.update_datasource(
            db_session, datasource_id, _save_model(password=""), operator="tester"
        )


async def test_create_validates_required_fields_by_type(db_session):
    """按类型联动校验必填项：缺主机/缺凭证/缺服务名/直连缺密码都必须被拦截。"""
    with pytest.raises(ValueError, match="数据库主机"):
        await UnidataDatasourceService.create_datasource(
            db_session, _save_model(host=""), operator="tester"
        )
    with pytest.raises(ValueError, match="数据库密码"):
        await UnidataDatasourceService.create_datasource(
            db_session, _save_model(password=""), operator="tester"
        )
    with pytest.raises(ValueError, match="统一凭证"):
        await UnidataDatasourceService.create_datasource(
            db_session,
            _save_model(
                source_type="unidata",
                base_url="https://uatopen-d.rta-os.com",
                workbench_code="ddw_trade",
                credential_binding_id="",
                host="",
                port=None,
                username="",
                password="",
            ),
            operator="tester",
        )
    with pytest.raises(ValueError, match="服务名"):
        await UnidataDatasourceService.create_datasource(
            db_session, _save_model(source_type="oracle", db_name=""), operator="tester"
        )


async def test_create_rejects_duplicate_code(db_session):
    """编码唯一：重复编码创建被拒绝并提示。"""
    await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")
    with pytest.raises(ValueError, match="已存在"):
        await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")


async def test_update_keeps_password_when_blank(db_session):
    """编辑时密码留空沿用旧密文；填新密码则密文更新且可解密回原文。"""
    datasource_id = int(await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester"))
    old_cipher = (await UnidataDatasourceDao.get_by_id(db_session, datasource_id)).password_cipher
    await UnidataDatasourceService.update_datasource(
        db_session, datasource_id, _save_model(source_name="改名", password=""), operator="tester"
    )
    row = await UnidataDatasourceDao.get_by_id(db_session, datasource_id)
    assert row.password_cipher == old_cipher and row.name == "改名"
    await UnidataDatasourceService.update_datasource(
        db_session, datasource_id, _save_model(password="new-pass"), operator="tester"
    )
    row = await UnidataDatasourceDao.get_by_id(db_session, datasource_id)
    assert row.password_cipher != old_cipher
    assert ApiKeyUtil.decrypt_api_key(row.password_cipher) == "new-pass"


async def test_get_enabled_datasource_rejects_disabled_and_missing(db_session):
    """停用/不存在数据源给明确中文错误。"""
    datasource_id = int(await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester"))
    await UnidataDatasourceService.update_datasource(
        db_session, datasource_id, _save_model(enabled=False), operator="tester"
    )
    with pytest.raises(ValueError, match="已停用"):
        await UnidataDatasourceService.get_enabled_datasource(db_session, "local_mysql")
    with pytest.raises(ValueError, match="未配置"):
        await UnidataDatasourceService.get_enabled_datasource(db_session, "no_such_source")


async def test_migrate_from_sys_config_is_idempotent(db_session, monkeypatch):
    """存量 sys_config JSON 首次访问迁移进表；再次访问不重复迁移。"""
    payload = {
        "sources": [
            {
                "code": "uat",
                "name": "UAT 大数据",
                "baseUrl": "https://uatopen-d.rta-os.com",
                "workbenchCode": "ddw_trade",
                "credentialBindingId": "3",
                "defaultEngine": "kyuubi",
                "enabled": True,
                "remark": "UAT 环境",
            }
        ]
    }
    _patch_legacy_config(monkeypatch, payload)
    options = await UnidataDatasourceService.list_enabled_options(db_session)
    assert len(options) == 1
    migrated = options[0]
    assert migrated.code == "uat" and migrated.source_type == "unidata"
    assert migrated.default_engine == "kyuubi"
    # 幂等：第二次访问不新增（数量保持 1）
    again = await UnidataDatasourceService.list_enabled_options(db_session)
    assert len(again) == 1


async def test_test_connection_falls_back_to_saved_cipher(db_session, monkeypatch):
    """已保存数据源测试连接且表单密码留空时，应沿用库存密文交给适配器。"""
    datasource_id = await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")
    captured = {}

    def fake_test_connection(cls, ds, timeout_seconds):
        captured["cipher"] = ds.password_cipher
        return True, ""

    monkeypatch.setattr(UnidataDbAdapter, "test_connection_sync", classmethod(fake_test_connection))
    form = _save_model(password="")
    # SaveModel 不含 datasource_id，测试连接模型单独补（camelCase 别名与 by_name 均可）
    test_model = UnidataDatasourceTestModel(**form.model_dump(by_alias=True), datasourceId=str(datasource_id))
    result = await UnidataDatasourceService.test_connection(db_session, test_model)
    assert result["success"] is True
    assert ApiKeyUtil.decrypt_api_key(captured["cipher"]) == "secret123"


async def test_get_enabled_unidata_source_rejects_db_type(db_session):
    """网关专用取数对直连类型给明确指引（引擎探测/大批量导出不接受直连数据源）。"""
    await UnidataDatasourceService.create_datasource(db_session, _save_model(), operator="tester")
    with pytest.raises(ValueError, match="直连类型"):
        await UnidataDatasourceService.get_enabled_unidata_source(db_session, "local_mysql")
