"""附件回写主流程回归：保留真实编排，仅隔离数据库与外部飞书依赖。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock
from urllib.parse import quote

import pytest
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.controller import ticket_crud_controller
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableReadResult, BitableRecord, BitableTarget
from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


@pytest.fixture
def writeback_env(monkeypatch):
    """提供 SG 来源附件与目标表；记录定位、计划、转换、diff、留痕均执行真实实现。"""
    writeback = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
        {
            "enabled": True,
            "dryRun": False,
            "appId": "target_app",
            "appSecret": "target_secret",
            "appToken": "target_token",
            "tableId": "target_table",
            "fieldMappings": [{"bitableField": "附件", "ticketField": "", "valueType": "attachment"}],
        }
    )
    config = {
        "feishuAuth": {"appId": "source_app", "appSecret": "source_secret"},
        "sgPull": {"bitableWriteback": writeback},
    }
    ticket = Ticket(
        ticket_id=1,
        ticket_no="SG-TEST-1",
        title="附件回归测试",
        status="processing",
        extra_data={
            "sg_otrs_attachments": {
                "attachments": [
                    {"name": "source.png", "mediaKey": "source_key", "size": 4, "contentType": "image/png"},
                ]
            }
        },
    )
    env = SimpleNamespace(
        config=config,
        writeback=writeback,
        ticket=ticket,
        db=MagicMock(spec=Session),
        load=Mock(return_value=config),
        lookup=AsyncMock(
            return_value={
                "data": {
                    "items": [
                        {"record_id": "rec_found", "fields": {"工单编号": "SG-TEST-1"}},
                    ]
                }
            }
        ),
        read=AsyncMock(
            return_value={
                "附件": [
                    {"file_token": "manual_token", "name": "manual.pdf", "size": 8, "type": "application/pdf"},
                ]
            }
        ),
        meta=AsyncMock(return_value=[{"field_name": "附件", "type": 17, "ui_type": "Attachment"}]),
        download=AsyncMock(return_value=(b"data", "image/png")),
        upload=Mock(return_value="uploaded_token"),
        update=AsyncMock(),
        create=AsyncMock(return_value={"data": {"record": {"record_id": "rec_created"}}}),
        persist=Mock(),
    )
    client = MagicMock(spec=BitableRecordService)
    client.target = BitableTarget("target_token", "target_table", "target_app", "target_secret")
    client.request_count = 0

    async def _fake_get_records(ids):
        """缓存校验按当前 search_records 返回值动态命中：ID 在返回记录中即复用。"""
        known = {record.record_id: record for record in (client.search_records.return_value or [])}
        return BitableReadResult(
            records={record_id: known[record_id] for record_id in ids if record_id in known},
            absent={record_id for record_id in ids if record_id not in known},
        )

    client.get_records = AsyncMock(side_effect=_fake_get_records)
    client.search_records = AsyncMock(
        return_value=[
            BitableRecord(
                "rec_found",
                {
                    "工单编号": "SG-TEST-1",
                    "附件": [
                        {"file_token": "manual_token", "name": "manual.pdf", "size": 8, "type": "application/pdf"}
                    ],
                },
            )
        ]
    )
    client.__aenter__.return_value = client
    client.__aexit__.return_value = False
    env.record_service = client

    def _save_state(db, *, ticket_id, state, expected_ticket_no=""):
        """模拟 DAO 锁内合并：把 snow_bitable_writeback 状态并入替身工单后返回。"""
        if expected_ticket_no and str(env.ticket.ticket_no) != expected_ticket_no:
            return None
        extra = dict(env.ticket.extra_data if isinstance(env.ticket.extra_data, dict) else {})
        current = extra.get("snow_bitable_writeback")
        current = current if isinstance(current, dict) else {}
        extra["snow_bitable_writeback"] = {**current, **state}
        env.ticket.extra_data = extra
        env.persist(ticket_id, state)
        return env.ticket

    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_snow_bitable_writeback_service.TicketBitableWritebackDao.save_state",
        _save_state,
    )
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config_sync", env.load)
    monkeypatch.setattr(TicketCommentMediaUrlService, "get_uploaded_file_async", env.download)
    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_snow_bitable_writeback_service.BitableRecordService",
        lambda target: client,
    )
    monkeypatch.setattr(TicketSyncNotifyService, "get_bitable_record_fields_async", env.read)
    monkeypatch.setattr(TicketSyncNotifyService, "query_bitable_fields_async", env.meta)
    monkeypatch.setattr(TicketSyncNotifyService, "upload_bitable_attachment", env.upload)
    monkeypatch.setattr(TicketSyncNotifyService, "update_bitable_record_fields_async", env.update)
    monkeypatch.setattr(TicketSyncNotifyService, "create_bitable_record_async", env.create)
    monkeypatch.setattr(
        TicketSyncNotifyService,
        "_batch_get_bitable_record_shared_urls_async",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        TicketSnowBitableWritebackService, "_resolve_record_shared_url_async", AsyncMock(return_value="")
    )
    return env


def _assert_no_attachment_side_effects(env):
    """被演练或守卫拦截时，禁止读取源文件、上传素材和写入目标记录。"""
    env.download.assert_not_awaited()
    env.upload.assert_not_called()
    env.update.assert_not_awaited()
    env.create.assert_not_awaited()


@pytest.mark.parametrize("record_exists", [True, False], ids=["update", "create"])
async def test_dry_run_never_downloads_or_uploads(writeback_env, record_exists):
    """演练更新和新增均只展示追加计划，不能下载、上传或伪造文件 token。"""
    env = writeback_env
    env.writeback["dryRun"] = True
    if not record_exists:
        # 定位器搜索无命中：隔离为缺失场景
        env.record_service.search_records = AsyncMock(return_value=[])

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert summary["reason"] == "dry_run"
    assert summary["dryRun"] is True
    preview = summary["wouldUpdate" if record_exists else "wouldCreate"]["附件"]
    assert preview == {"wouldAppend": [{"name": "source.png", "size": 4}], "existingCount": int(record_exists)}
    # 定位器已返回现值字段，主回写复用 match.fields 不再单独读现值
    env.read.assert_not_awaited()
    _assert_no_attachment_side_effects(env)


async def test_first_match_without_cache_keeps_manual_attachments(writeback_env):
    """首次按工单号命中已有行时读取本轮现值，并保留人工附件 token。"""
    env = writeback_env
    assert "snow_bitable_writeback" not in env.ticket.extra_data

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert summary["updated"] is True
    assert summary["recordId"] == "rec_found"
    env.record_service.search_records.assert_awaited_once_with("工单编号", ["SG-TEST-1"])
    # 定位器已带现值字段，主回写不再单独读取记录现值
    env.read.assert_not_awaited()
    env.download.assert_awaited_once_with(app_id="source_app", app_secret="source_secret", file_key="source_key")
    env.upload.assert_called_once_with(
        app_id="target_app",
        app_secret="target_secret",
        app_token="target_token",
        file_bytes=b"data",
        filename="source.png",
        content_type="image/png",
    )
    env.update.assert_awaited_once_with(
        config={
            "appId": "target_app",
            "appSecret": "target_secret",
            "appToken": "target_token",
            "tableId": "target_table",
        },
        record_id="rec_found",
        fields={"附件": [{"file_token": "manual_token"}, {"file_token": "uploaded_token"}]},
    )
    env.create.assert_not_awaited()
    assert env.ticket.extra_data["snow_bitable_writeback"]["recordId"] == "rec_found"
    env.persist.assert_called_once()


async def test_locator_failure_blocks_all_writes(writeback_env):
    """定位失败必须停在定位处，不能把未知现值当空列继续上传或覆盖。"""
    env = writeback_env
    # 定位器搜索异常：主回写捕获后按 lookup_failed_no_create 跳过
    env.record_service.search_records = AsyncMock(side_effect=RuntimeError("read current fields failed"))
    # 同时提供文本变化，验证定位失败会阻止整条记录更新。
    env.writeback["fieldMappings"].append({"bitableField": "标题", "ticketField": "title", "valueType": "text"})

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert summary["skipped"] is True
    assert summary["reason"].startswith("lookup_failed_no_create")
    env.read.assert_not_awaited()
    env.meta.assert_not_awaited()
    _assert_no_attachment_side_effects(env)


async def test_create_disabled_blocks_attachment_upload(writeback_env):
    """记录不存在且禁止新增时，在获取元数据和处理附件之前退出。"""
    env = writeback_env
    env.writeback["createWhenMissing"] = False
    # 定位器搜索无命中：隔离为缺失场景
    env.record_service.search_records = AsyncMock(return_value=[])

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert summary["reason"] == "record_not_found_and_create_disabled"
    env.read.assert_not_awaited()
    env.meta.assert_not_awaited()
    _assert_no_attachment_side_effects(env)


async def test_duplicate_guard_blocks_attachment_upload(writeback_env, monkeypatch):
    """隔离定位结果为缺失，验证真实近期新增守卫先于附件上传生效。"""
    env = writeback_env
    env.ticket.extra_data["snow_bitable_writeback"] = {
        "recordId": "rec_recent",
        "created": True,
        "lastWritebackAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    # 正常定位会优先回退缓存；此处单独控制定位结果以覆盖新增分支的守卫顺序。
    from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
        BitableRecordLookupResult,
        TicketBitableRecordLocatorService,
    )

    locate = AsyncMock(return_value=BitableRecordLookupResult(missing={"1"}))
    monkeypatch.setattr(TicketBitableRecordLocatorService, "locate_records", locate)

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert summary["skipped"] is True
    assert summary["reason"].startswith("recent_create_guard_hit:")
    locate.assert_awaited_once()
    env.read.assert_not_awaited()
    env.meta.assert_not_awaited()
    _assert_no_attachment_side_effects(env)


@pytest.mark.parametrize("sync_scene", ["sg_pull", "snow_pull"])
async def test_attachment_mapping_accepts_empty_ticket_field(writeback_env, sync_scene):
    """附件映射不依赖内部字段，SG 与 SN 配置入口均保留空 ticketField 并执行回写。"""
    env = writeback_env
    assert env.writeback["fieldMappings"][0]["ticketField"] == ""
    if sync_scene == "snow_pull":
        env.config["snowPull"] = {"bitableWriteback": env.writeback}

    summary = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene=sync_scene,
    )

    assert summary["updated"] is True
    assert not summary.get("buildNotes")
    env.download.assert_awaited_once()
    env.upload.assert_called_once()
    env.update.assert_awaited_once()


async def test_second_round_reuses_remote_filename_without_upload(writeback_env):
    """连续执行两轮：第二轮真实读取远端新现值，同名附件不重复上传或更新。"""
    env = writeback_env
    first = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )
    assert first["updated"] is True
    # 飞书读取形态带文件名，不能直接把上轮仅有 token 的写入形态当成现值。
    env.ticket.extra_data["snow_bitable_writeback"].update(appToken="target_token", tableId="target_table")
    env.writeback["lookup"]["mode"] = "record_id"
    env.record_service.get_records = AsyncMock(
        return_value=BitableReadResult(
            records={
                "rec_found": BitableRecord(
                    "rec_found",
                    {
                        "工单编号": "SG-TEST-1",
                        "附件": [
                            {"file_token": "manual_token", "name": "manual.pdf", "size": 8, "type": "application/pdf"},
                            {"file_token": "uploaded_token", "name": "source.png", "size": 4, "type": "image/png"},
                        ],
                    },
                )
            }
        )
    )
    env.record_service.search_records.return_value = []
    env.download.reset_mock()
    env.upload.reset_mock()
    env.update.reset_mock()

    second = await TicketSnowBitableWritebackService.writeback_for_ticket_async(
        env.db,
        env.ticket,
        sync_scene="sg_pull",
    )

    assert second["updated"] is False
    assert second["created"] is False
    assert second["reason"] in {"no_writable_fields", "no_diff"}
    # 第二轮缓存命中走 get_records 校验，不再反查
    assert env.record_service.search_records.await_count == 1
    env.record_service.get_records.assert_awaited_once()
    _assert_no_attachment_side_effects(env)


async def test_controller_loads_config_with_async_session(monkeypatch):
    """控制器必须 await 异步配置加载，并以来源应用凭证读取附件字节。"""
    db = AsyncMock(spec=AsyncSession)
    ticket = Ticket(
        ticket_id=1,
        ticket_no="SG-TEST-1",
        extra_data={
            "sg_otrs_attachments": {
                "attachments": [
                    {"name": "截图.png", "mediaKey": "source_key", "contentType": "image/png"},
                ]
            },
        },
    )
    get_ticket = AsyncMock(return_value=ticket)
    load = AsyncMock(return_value={"feishuAuth": {"appId": "source_app", "appSecret": "source_secret"}})
    sync_load = Mock(side_effect=AssertionError("AsyncSession 不能调用同步配置入口"))
    download = AsyncMock(return_value=(b"image-data", "image/png"))
    monkeypatch.setattr(TicketDao, "get_ticket_by_id", get_ticket)
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config", load)
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config_sync", sync_load)
    monkeypatch.setattr(TicketCommentMediaUrlService, "get_uploaded_file_async", download)

    response = await ticket_crud_controller.get_ticket_sg_attachment(
        Request({"type": "http"}),
        ticket_id=1,
        index=0,
        query_db=db,
    )

    get_ticket.assert_awaited_once_with(db, 1)
    load.assert_awaited_once_with(db)
    sync_load.assert_not_called()
    download.assert_awaited_once_with(app_id="source_app", app_secret="source_secret", file_key="source_key")
    assert response.status_code == 200
    assert response.body == b"image-data"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-disposition"] == f"attachment; filename*=UTF-8''{quote('截图.png')}"
