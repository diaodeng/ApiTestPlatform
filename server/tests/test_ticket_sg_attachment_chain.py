"""
SG 工单附件链路测试。

覆盖：附件元信息采集（内嵌图/附件区两源合并去重）、附件签名与快照哈希纳入、
附件最终化形态分流（直连/飞书 mediaKey）、SG 附件收集分组、回写附件列转换
（幂等复用/新文件上传/类型守卫）、附件 token 相等比较（只增不改防环）。
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from modules.ticket.entity.vo.ticket_sg_otrs_vo import SgOtrsTicketFile
from modules.ticket.service.attachment.ticket_attachment_url_service import (
    TicketAttachmentUrlService,
)
from modules.ticket.service.attachment.ticket_sg_attachment_read_service import (
    SgStoredAttachment,
    TicketSgAttachmentReadService,
)
from modules.ticket.service.sync.ticket_bitable_attachment_writeback_service import (
    TicketBitableAttachmentWritebackService,
)
from modules.ticket.service.sync.ticket_sg_otrs_detail_service import (
    TicketSgOtrsDetailService,
)
from modules.ticket.service.sync.ticket_sg_pull_service import TicketSgPullService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
    TicketSnowBitableWritebackService,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


def _inline_file(file_id: str, article_id: str = "139719") -> SgOtrsTicketFile:
    """构造内嵌图元信息条目。"""
    return SgOtrsTicketFile(
        file_id=file_id,
        article_id=article_id,
        source="inline",
        download_url=f"https://x.example/otrs/index.pl?Action=AgentTicketAttachment;ArticleID={article_id};FileID={file_id}",
    )


def _attachment_file(file_id: str, name: str, article_id: str = "139719") -> SgOtrsTicketFile:
    """构造附件区文件元信息条目。"""
    return SgOtrsTicketFile(
        file_id=file_id,
        article_id=article_id,
        source="attachment",
        download_url=f"https://x.example/otrs/index.pl?Action=AgentTicketAttachment;ArticleID={article_id};FileID={file_id}",
        filename=name,
    )


class TestCollectAttachmentMeta:
    """附件元信息签名采集测试。"""

    def test_collect_meta_fields(self):
        """签名应含 articleId/fileId/source/filename 四字段。"""
        meta = TicketSgPullService._collect_attachment_meta(
            [_inline_file("2"), _attachment_file("5", "report.xlsx")]
        )
        assert meta == [
            {"articleId": "139719", "fileId": "2", "source": "inline", "filename": ""},
            {"articleId": "139719", "fileId": "5", "source": "attachment", "filename": "report.xlsx"},
        ]

    def test_collect_meta_empty(self):
        """空附件返回空签名列表。"""
        assert TicketSgPullService._collect_attachment_meta([]) == []

    def test_snapshot_hash_includes_attachment_meta(self):
        """附件清单变化应改变快照哈希（存量单自动补附件的机制依据）。"""
        base_payload = {"ticketNo": "00012172", "title": "t"}
        hash_no_att = TicketSgPullService._build_snapshot_hash(base_payload, [])
        hash_with_att = TicketSgPullService._build_snapshot_hash(
            base_payload, [{"articleId": "1", "fileId": "5", "source": "attachment", "filename": "a.xlsx"}]
        )
        hash_att_changed = TicketSgPullService._build_snapshot_hash(
            base_payload, [{"articleId": "1", "fileId": "6", "source": "attachment", "filename": "b.xlsx"}]
        )
        assert hash_no_att != hash_with_att
        assert hash_with_att != hash_att_changed
        # 同清单哈希稳定（幂等）
        assert hash_with_att == TicketSgPullService._build_snapshot_hash(
            base_payload, [{"articleId": "1", "fileId": "5", "source": "attachment", "filename": "a.xlsx"}]
        )


class TestMergeAttachmentFiles:
    """附件两源合并去重测试。"""

    def test_merge_dedup_by_article_and_file(self):
        """同 (articleId, fileId) 去重；attachment 文件名覆盖 inline 空名。"""
        inline = _inline_file("5")
        attachment = _attachment_file("5", "report.xlsx")
        merged = TicketSgOtrsDetailService.merge_attachment_files([inline], [attachment])
        assert len(merged) == 1
        assert merged[0].filename == "report.xlsx"

    def test_merge_keeps_distinct(self):
        """不同 fileId/不同 article 均保留。"""
        merged = TicketSgOtrsDetailService.merge_attachment_files(
            [_inline_file("2"), _inline_file("3", article_id="139838")],
            [_attachment_file("5", "a.xlsx")],
        )
        assert {(f.article_id, f.file_id) for f in merged} == {
            ("139719", "2"),
            ("139838", "3"),
            ("139719", "5"),
        }


class TestCollectZoomAttachments:
    """详情页附件区解析测试。"""

    def test_parse_attachment_links(self):
        """解析 AttachmentData 块内链接，文件名取 <a> 文本。"""
        html = (
            '<div class="AttachmentData Hidden"><div class="Attachment InnerContent">'
            '<div class="AttachmentElement"><h3>'
            '<a href="/otrs/index.pl?Action=AgentTicketAttachment;'
            'TicketID=12171;ArticleID=139719;FileID=5" target="AttachmentWindow">'
            'Ops_Aggregated_20261213.xlsx</a></h3><p></p></div></div></div>'
        )
        files = TicketSgOtrsDetailService._collect_zoom_attachments(html, "x.example")
        assert len(files) == 1
        assert files[0].file_id == "5"
        assert files[0].article_id == "139719"
        assert files[0].filename == "Ops_Aggregated_20261213.xlsx"
        assert files[0].source == "attachment"
        assert files[0].download_url.startswith("https://x.example/otrs/")

    def test_no_attachment_block(self):
        """无附件块返回空列表。"""
        assert TicketSgOtrsDetailService._collect_zoom_attachments("<div>NoData</div>", "x.example") == []


class TestCollectInlineImages:
    """正文内嵌图元信息采集测试。"""

    def test_collect_inline_meta_no_download(self):
        """只采元信息不下载：content 恒空、URL 完整、file_id 取 FileID 参数。"""
        html = (
            '<img src="/otrs/index.pl?Action=AgentTicketAttachment;'
            'Subaction=HTMLView;TicketID=1;ArticleID=99;FileID=2">'
        )
        files = TicketSgOtrsDetailService._collect_inline_images(html, "99", "x.example")
        assert len(files) == 1
        assert files[0].file_id == "2"
        assert files[0].source == "inline"
        assert files[0].content == b""
        assert files[0].download_url == (
            "https://x.example/otrs/index.pl?Action=AgentTicketAttachment;"
            "Subaction=HTMLView;TicketID=1;ArticleID=99;FileID=2"
        )


class TestCollectTicketExtraAttachments:
    """工单附件收集接口 SG 分组测试。"""

    def test_sg_group_normalized(self):
        """SG 附件归入 sg_otrs_attachments 分组并归一化字段。"""
        extra = {
            "sg_otrs_attachments": {
                "attachments": [
                    {"name": "a.png", "mediaKey": "k1", "size": 10, "contentType": "image/png"},
                    {"name": "b.xlsx", "url": "https://x/a.xlsx", "size": 5, "contentType": "application/vnd.ms-excel"},
                    {"name": "", "mediaKey": "k2"},
                ]
            }
        }
        result = TicketAttachmentUrlService.collect_ticket_extra_attachments(extra)
        sg_items = result["sg_otrs_attachments"]
        assert len(sg_items) == 2
        assert sg_items[0] == {"name": "a.png", "size": 10, "contentType": "image/png", "mediaKey": "k1"}
        assert sg_items[1] == {"name": "b.xlsx", "size": 5, "contentType": "application/vnd.ms-excel", "url": "https://x/a.xlsx"}

    def test_bitable_group_untouched(self):
        """多维表格附件分组保持原口径。"""
        extra = {"bitable_attachments": {"列A": [{"fileToken": "t1", "name": "f.png", "size": 1, "type": "png/png"}]}}
        result = TicketAttachmentUrlService.collect_ticket_extra_attachments(extra)
        assert result["列A"][0]["fileToken"] == "t1"

    def test_no_attachments(self):
        """无附件返回空字典。"""
        assert TicketAttachmentUrlService.collect_ticket_extra_attachments({}) == {}
        assert TicketAttachmentUrlService.collect_ticket_extra_attachments(None) == {}


class TestAttachmentValueEqual:
    """回写附件列 token 相等比较测试（只增不改防环核心）。"""

    def test_write_shape_vs_read_shape_equal(self):
        """写入形态 [file_token] 与现值形态 [file_token,name,size,type] 按 token 集合判定相等。"""
        write_value = [{"file_token": "t1"}]
        current_value = [{"file_token": "t1", "name": "a.png", "size": 9, "type": "png/png"}]
        assert TicketSnowBitableWritebackService._bitable_value_equal(write_value, current_value) is True

    def test_different_tokens_not_equal(self):
        """token 集合不同判定不等（触发追加写）。"""
        assert (
            TicketSnowBitableWritebackService._bitable_value_equal(
                [{"file_token": "t1"}],
                [{"file_token": "t2", "name": "b.xlsx", "size": 1, "type": "xlsx"}],
            )
            is False
        )

    def test_non_attachment_value_falls_back(self):
        """非附件结构不受新分支影响（人员/文本口径保持）。"""
        assert (
            TicketSnowBitableWritebackService._bitable_value_equal(
                [{"id": "ou_1"}], [{"id": "ou_1"}]
            )
            is True
        )
        assert TicketSnowBitableWritebackService._bitable_value_equal("a", "a") is True
        assert TicketSnowBitableWritebackService._bitable_value_equal("a", None) is False

    def test_empty_list_treated_as_attachment(self):
        """空列表视为附件空集合：目标空=现值空相等。"""
        assert TicketSnowBitableWritebackService._bitable_value_equal([], []) is True
        assert (
            TicketSnowBitableWritebackService._bitable_value_equal([], [{"file_token": "t1", "name": "x"}])
            is False
        )


class TestAttachmentWritebackConversion:
    """通过附件子服务公开入口验证计划、上传与共享读取。"""

    def _ticket_with_sg_attachments(self, items: list[dict]) -> SimpleNamespace:
        """构造仅包含附件转换所需字段的工单替身。"""
        return SimpleNamespace(
            ticket_id=1,
            ticket_no="00012172",
            extra_data={"sg_otrs_attachments": {"attachments": items}},
        )

    def _field_meta(self, ui_type: str = "Attachment", ftype: str = "17") -> dict:
        """构造目标附件列元数据。"""
        return {"附件": {"type": ftype, "type_name": "", "ui_type": ui_type}}

    async def test_no_sg_attachments_returns_none(self):
        """无来源附件时计划为空，转换不下载、不上传且不覆盖目标列。"""
        ticket = self._ticket_with_sg_attachments([])
        plan = TicketBitableAttachmentWritebackService.build_plan(ticket, "附件", self._field_meta(), None)
        with (
            patch.object(TicketSgAttachmentReadService, "fetch_bytes", new_callable=AsyncMock) as fetch,
            patch.object(TicketSyncNotifyService, "upload_bitable_attachment") as upload,
        ):
            result = await TicketBitableAttachmentWritebackService.convert(
                ticket=ticket, bitable_field="附件", plan=plan, sync_config={}, runtime_config={},
            )
        assert plan.existing_tokens == []
        assert plan.pending == []
        assert result is None
        fetch.assert_not_awaited()
        upload.assert_not_called()

    def test_wrong_column_type_guarded(self):
        """目标不是附件列时计划构建明确报错，阻止后续上传与写入。"""
        ticket = self._ticket_with_sg_attachments([{"name": "a.png", "mediaKey": "k1"}])
        meta = {"附件": {"type": "1", "type_name": "Text", "ui_type": "Text"}}
        with pytest.raises(ValueError, match="目标不是附件列"):
            TicketBitableAttachmentWritebackService.build_plan(ticket, "附件", meta, [])

    async def test_existing_file_reused_by_name(self):
        """已有同名文件时计划保留 token，转换返回 None 避免无差异覆盖。"""
        ticket = self._ticket_with_sg_attachments([{"name": "a.png", "mediaKey": "k1"}])
        current_value = [{"file_token": "tok_old", "name": "a.png", "size": 1, "type": "image/png"}]
        plan = TicketBitableAttachmentWritebackService.build_plan(
            ticket, "附件", self._field_meta(), current_value,
        )
        with (
            patch.object(TicketSgAttachmentReadService, "fetch_bytes", new_callable=AsyncMock) as fetch,
            patch.object(TicketSyncNotifyService, "upload_bitable_attachment") as upload,
        ):
            result = await TicketBitableAttachmentWritebackService.convert(
                ticket=ticket, bitable_field="附件", plan=plan, sync_config={}, runtime_config={},
            )
        assert plan.existing_tokens == ["tok_old"]
        assert plan.pending == []
        assert result is None
        fetch.assert_not_awaited()
        upload.assert_not_called()

    async def test_new_file_uploaded_and_merged(self):
        """真实转换执行线程池上传，合并现值 token 且仅下载新增文件。"""
        ticket = self._ticket_with_sg_attachments(
            [{"name": "a.png", "mediaKey": "k1"}, {"name": "new.xlsx", "mediaKey": "k2"}]
        )
        current_value = [{"file_token": "tok_old", "name": "a.png", "size": 1, "type": "image/png"}]
        plan = TicketBitableAttachmentWritebackService.build_plan(
            ticket, "附件", self._field_meta(), current_value,
        )
        sync_config = {"feishuAuth": {"appId": "source_app", "appSecret": "source_secret"}}
        runtime_config = {"appId": "target_app", "appSecret": "target_secret", "appToken": "target_token"}
        with (
            patch.object(
                TicketSgAttachmentReadService, "fetch_bytes",
                new=AsyncMock(return_value=(b"data", "application/vnd.ms-excel")),
            ) as fetch,
            patch.object(TicketSyncNotifyService, "upload_bitable_attachment", return_value="tok_new") as upload,
        ):
            result = await TicketBitableAttachmentWritebackService.convert(
                ticket=ticket, bitable_field="附件", plan=plan,
                sync_config=sync_config, runtime_config=runtime_config,
            )
        assert result == [{"file_token": "tok_old"}, {"file_token": "tok_new"}]
        fetch.assert_awaited_once_with(SgStoredAttachment(name="new.xlsx", media_key="k2"), sync_config)
        upload.assert_called_once_with(
            app_id="target_app", app_secret="target_secret", app_token="target_token",
            file_bytes=b"data", filename="new.xlsx", content_type="application/vnd.ms-excel",
        )

    async def test_url_form_downloaded(self):
        """共享读取入口支持直连 URL，并去除 Content-Type 的参数部分。"""
        request = httpx.Request("GET", "https://example.com/b.png")
        response = httpx.Response(
            200, request=request, content=b"img-bytes", headers={"Content-Type": "image/png; charset=x"},
        )
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        with patch(
            "modules.ticket.service.attachment.ticket_sg_attachment_read_service.httpx.AsyncClient"
        ) as mock_client:
            mock_client.return_value.__aenter__ = AsyncMock(return_value=client)
            mock_client.return_value.__aexit__ = AsyncMock(return_value=False)
            content, content_type = await TicketSgAttachmentReadService.fetch_bytes(
                SgStoredAttachment(name="b.png", url="https://example.com/b.png"), {},
            )
        assert content == b"img-bytes"
        assert content_type == "image/png"
        client.get.assert_awaited_once_with("https://example.com/b.png")


class TestDispositionFilename:
    """Content-Disposition 文件名提取测试。"""

    def test_utf8_encoded_first(self):
        """优先取 filename*=utf-8'' 编码形态。"""
        disposition = "attachment; filename=\"image-1.png\"; filename*=utf-8''image-1.png"
        assert TicketSgPullService._extract_disposition_filename(disposition) == "image-1.png"

    def test_plain_fallback(self):
        """无编码形态回退普通 filename。"""
        assert TicketSgPullService._extract_disposition_filename('attachment; filename="a b.xlsx"') == "a b.xlsx"

    def test_empty(self):
        """空头返回空串。"""
        assert TicketSgPullService._extract_disposition_filename("") == ""
