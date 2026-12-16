"""SN 附件同步子服务单测：门控、差集幂等、超限跳过、留痕落库（全 mock 不外呼）。"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.sync.ticket_service_now_attachment_sync_service import (
    TicketServiceNowAttachmentSyncService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _pull_config(attachment_sync: dict | None = None) -> dict:
    """构建归一化 snowPull 配置（覆盖 attachmentSync 段）。"""
    config = TicketSyncConfigService.normalize_service_now_pull_config({})
    if attachment_sync is not None:
        config["attachmentSync"] = attachment_sync
    return config


def _snow_owned_ticket(ticket_id=5, extra=None):
    """snow_pull 来源工单替身（extra_data 可注入已有附件留痕）。"""
    return SimpleNamespace(
        ticket_id=ticket_id,
        ticket_no="SCTASK000000672796",
        extra_data=extra if extra is not None else {"external_sync": {"sourceSystem": "snow_pull"}},
    )


ATTACHMENT_META = {
    "sys_id": "att_1",
    "file_name": "808062.png",
    "content_type": "image/png",
    "size_bytes": 36322,
    "sys_created_by": "zquah@dairy-farm.com.my",
    "sys_created_on": "2026-12-08 09:49:36",
    "table_name": "sc_task",
    "table_sys_id": "sys_1",
}


class SyncTableAttachmentsTests(unittest.TestCase):
    """附件同步段入口：门控与摘要形态。"""

    def test_disabled_returns_empty(self):
        """attachmentSync 未启用时应直接返回空摘要。"""
        result = TicketServiceNowAttachmentSyncService.sync_table_attachments(
            None,
            pull_config=_pull_config(),
            table="sc_task",
            instance_url="https://snow.example.com",
            request_headers={},
            processed_records=[("sys_1", "SCTASK1")],
            page_size=200,
        )
        self.assertEqual(result, {})

    def test_no_owned_tickets_returns_zero_summary(self):
        """窗口内没有 snow_pull 来源工单时应返回零摘要（不外呼 SN）。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.TicketDao.get_ticket_by_no_sync",
            return_value=None,
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.ServiceNowTableApiUtil.request_list"
        ) as request_mock:
            result = TicketServiceNowAttachmentSyncService.sync_table_attachments(
                None,
                pull_config=_pull_config({"enabled": True}),
                table="sc_task",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "SCTASK1")],
                page_size=200,
            )
        self.assertEqual(result["queriedTickets"], 0)
        request_mock.assert_not_called()

    def test_meta_query_uses_table_sys_id_in(self):
        """元数据查询应走 sys_attachment 表 + table_sys_idIN 批查 + display_value=false。"""
        db = MagicMock()
        with patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.TicketDao.get_ticket_by_no_sync",
            return_value=_snow_owned_ticket(),
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.ServiceNowTableApiUtil.request_list",
            return_value=([ATTACHMENT_META], False),
        ) as request_mock, patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={"snowPull": {"bitableWriteback": {"enabled": True, "appToken": "app", "tableId": "tbl"}}},
        ), patch(
            "modules.ticket.service.sync.ticket_service_now_attachment_sync_service.TicketSnowBitableWritebackService.resolve_writeback_runtime_config",
            return_value={"appToken": "app", "tableId": "tbl", "appId": "id", "appSecret": "secret"},
        ):
            result = TicketServiceNowAttachmentSyncService.sync_table_attachments(
                db,
                pull_config=_pull_config({"enabled": True}),
                table="sc_task",
                instance_url="https://snow.example.com",
                request_headers={},
                processed_records=[("sys_1", "SCTASK000000672796")],
                page_size=200,
            )
        kwargs = request_mock.call_args.kwargs
        self.assertEqual(kwargs["table"], "sys_attachment")
        self.assertIn("table_sys_idINsys_1", kwargs["query"])
        self.assertFalse(kwargs["display_value"])
        # 单工单流程：记录定位失败（查不到记录）→ skipped=1、failed=0
        self.assertEqual(result["attachmentCount"], 1)
        self.assertEqual(result["skipped"], 1)


class SyncSingleTicketTests(unittest.TestCase):
    """单工单上传流程：差集幂等、超限跳过、留痕落库。"""

    def test_all_uploaded_skips_early(self):
        """差集为空（全部已上传）应直接返回不复位记录（reused 累加）。"""
        ticket = _snow_owned_ticket(extra={
            "external_sync": {"sourceSystem": "snow_pull"},
            "service_now_attachments": {"uploadedSysIds": ["att_1"]},
        })
        summary = {"queriedTickets": 1, "attachmentCount": 1, "uploaded": 0, "reused": 0,
                   "skipped": 0, "skippedOversize": 0, "failed": 0}
        with patch.object(
            TicketServiceNowAttachmentSyncService, "_locate_record_id", return_value=("rec_1", "")
        ) as locate_mock:
            TicketServiceNowAttachmentSyncService._sync_single_ticket(
                None,
                ticket=ticket,
                items=[ATTACHMENT_META],
                bitable_field="(IT)工单附件",
                writeback={},
                runtime_config={"appToken": "app", "tableId": "tbl", "appId": "id", "appSecret": "secret"},
                instance_url="https://snow.example.com",
                pull_config={},
                summary=summary,
            )
        locate_mock.assert_not_called()
        self.assertEqual(summary["reused"], 1)

    def test_oversize_skipped(self):
        """超 20 MiB 附件应跳过并计 skippedOversize，不下载不上传。"""
        ticket = _snow_owned_ticket()
        oversize = {**ATTACHMENT_META, "sys_id": "att_big", "size_bytes": 21 * 1024 * 1024}
        summary = {"queriedTickets": 1, "attachmentCount": 1, "uploaded": 0, "reused": 0,
                   "skipped": 0, "skippedOversize": 0, "failed": 0}
        def close_metadata_coroutine(coro):
            """超限用例不执行外呼，显式关闭被替换执行器接收的协程。"""
            coro.close()
            return {}

        with patch.object(
            TicketServiceNowAttachmentSyncService, "_locate_record_id", return_value=("rec_1", "")
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_run_coroutine_sync", side_effect=close_metadata_coroutine
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_download_attachment_bytes"
        ) as download_mock:
            TicketServiceNowAttachmentSyncService._sync_single_ticket(
                None,
                ticket=ticket,
                items=[oversize],
                bitable_field="(IT)工单附件",
                writeback={},
                runtime_config={"appToken": "app", "tableId": "tbl", "appId": "id", "appSecret": "secret"},
                instance_url="https://snow.example.com",
                pull_config={},
                summary=summary,
            )
        self.assertEqual(summary["skippedOversize"], 1)
        download_mock.assert_not_called()

    def test_upload_and_persist_state(self):
        """正常上传：下载→上传→PUT 合并 token→留痕 commit（uploadedSysIds 更新）。"""
        ticket = _snow_owned_ticket()
        db = MagicMock()
        summary = {"queriedTickets": 1, "attachmentCount": 1, "uploaded": 0, "reused": 0,
                   "skipped": 0, "skippedOversize": 0, "failed": 0}

        def _run_coroutine_side_effect(coro):
            """按协程名分发返回值（元数据/现值读取/上传/更新）。"""
            coro.close()
            name = coro.__qualname__
            if "_load_field_meta_async" in name:
                return {"(IT)工单附件": {"type": 17, "ui_type": "Attachment"}}
            if "_read_record_fields_async" in name:
                return {"(IT)工单附件": [{"fileToken": "tok_old", "name": "existing.png"}]}
            if "_upload_attachment_async" in name:
                return "tok_new"
            if "update_bitable_record_fields_async" in name:
                return True
            raise AssertionError(f"unexpected coroutine: {name}")

        with patch.object(
            TicketServiceNowAttachmentSyncService, "_locate_record_id", return_value=("rec_1", "")
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_run_coroutine_sync",
            side_effect=_run_coroutine_side_effect,
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_download_attachment_bytes",
            return_value=(b"png-bytes", "image/png"),
        ):
            TicketServiceNowAttachmentSyncService._sync_single_ticket(
                db,
                ticket=ticket,
                items=[ATTACHMENT_META],
                bitable_field="(IT)工单附件",
                writeback={},
                runtime_config={"appToken": "app", "tableId": "tbl", "appId": "id", "appSecret": "secret"},
                instance_url="https://snow.example.com",
                pull_config={},
                summary=summary,
            )
        self.assertEqual(summary["uploaded"], 1)
        db.commit.assert_called_once()
        state = ticket.extra_data["service_now_attachments"]
        self.assertEqual(state["uploadedSysIds"], ["att_1"])
        self.assertEqual(state["attachments"][0]["sysId"], "att_1")
        self.assertEqual(state["attachments"][0]["name"], "808062.png")

    def test_attachment_field_type_guard(self):
        """目标列不是附件列（type≠17）时应告警跳过，不下载不上传。"""
        ticket = _snow_owned_ticket()
        summary = {"queriedTickets": 1, "attachmentCount": 1, "uploaded": 0, "reused": 0,
                   "skipped": 0, "skippedOversize": 0, "failed": 0}

        def _run_coroutine_side_effect(coro):
            coro.close()
            name = coro.__qualname__
            if "_load_field_meta_async" in name:
                return {"(IT)工单附件": {"type": 1, "ui_type": "Text"}}
            if "_read_record_fields_async" in name:
                return {}
            raise AssertionError(f"unexpected coroutine: {name}")

        with patch.object(
            TicketServiceNowAttachmentSyncService, "_locate_record_id", return_value=("rec_1", "")
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_run_coroutine_sync",
            side_effect=_run_coroutine_side_effect,
        ), patch.object(
            TicketServiceNowAttachmentSyncService, "_download_attachment_bytes"
        ) as download_mock:
            TicketServiceNowAttachmentSyncService._sync_single_ticket(
                None,
                ticket=ticket,
                items=[ATTACHMENT_META],
                bitable_field="(IT)工单附件",
                writeback={},
                runtime_config={"appToken": "app", "tableId": "tbl", "appId": "id", "appSecret": "secret"},
                instance_url="https://snow.example.com",
                pull_config={},
                summary=summary,
            )
        self.assertEqual(summary["skipped"], 1)
        download_mock.assert_not_called()


class AttachmentConfigNormalizeTests(unittest.TestCase):
    """attachmentSync 配置归一化。"""

    def test_default_config(self):
        """默认配置：关 + 默认列名。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({})
        self.assertFalse(config["attachmentSync"]["enabled"])
        self.assertEqual(config["attachmentSync"]["bitableField"], "(IT)工单附件")

    def test_custom_field_and_enabled(self):
        """自定义列名与开启开关归一化生效。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({
            "attachmentSync": {"enabled": True, "bitableField": "自定义附件列"}
        })
        self.assertTrue(config["attachmentSync"]["enabled"])
        self.assertEqual(config["attachmentSync"]["bitableField"], "自定义附件列")

    def test_blank_field_falls_back_to_default(self):
        """手写空列名应回退默认列名（防写坏映射）。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({
            "attachmentSync": {"bitableField": "  "}
        })
        self.assertEqual(config["attachmentSync"]["bitableField"], "(IT)工单附件")


if __name__ == "__main__":
    unittest.main()
