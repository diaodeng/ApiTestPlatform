"""
飞书链接工具（TicketWebLinkUtil）测试。

覆盖：平台详情页链接生成（既有）+ 飞书记录链接提取 extract_feishu_record_url
（两处飞书专用留痕取值优先级/http 前缀校验/飞书域名白名单/无留痕返回空串）。
"""

from types import SimpleNamespace

from utils.ticket_web_link_util import TicketWebLinkUtil


class TestExtractFeishuRecordUrl:
    """extract_feishu_record_url：模板变量 feishuRecordUrl 取值。"""

    def _ticket(self, extra_data=None):
        return SimpleNamespace(ticket_no="INC00002500001", extra_data=extra_data or {})

    def test_field_mapping_priority_first(self):
        """第一优先级：external_field_mapping.bitableRecordUrl（bitable 拉取留痕）。"""
        ticket = self._ticket({
            "external_field_mapping": {"bitableRecordUrl": "https://example.feishu.cn/record/a"},
            "snow_bitable_writeback": {"recordUrl": "https://example.feishu.cn/record/c"},
        })
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == "https://example.feishu.cn/record/a"

    def test_source_record_url_not_used(self):
        """external_sync.source.recordUrl 不参与取值：SN/SG 拉取单该键是外部链接，非飞书链接。"""
        ticket = self._ticket({
            "external_sync": {"source": {"recordUrl": "https://dfiretailgroup.service-now.com/nav_to.do?uri=x"}},
        })
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == ""

    def test_writeback_trace_fallback(self):
        """第二优先级：snow_bitable_writeback.recordUrl（SN/SG 回写补查留痕）。"""
        ticket = self._ticket({"snow_bitable_writeback": {"recordUrl": "https://example.feishu.cn/record/c"}})
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == "https://example.feishu.cn/record/c"

    def test_non_feishu_host_rejected(self):
        """host 不在飞书域名白名单（如误写入的 SN 链接）：拒认返回空串。"""
        ticket = self._ticket({
            "snow_bitable_writeback": {
                "recordUrl": "https://dfiretailgroup.service-now.com/nav_to.do?uri=sc_task.do?sys_id=x"
            }
        })
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == ""

    def test_larksuite_host_accepted(self):
        """海外飞书域（larksuite.com）同样认可。"""
        ticket = self._ticket({
            "external_field_mapping": {"bitableRecordUrl": "https://example.larksuite.com/record/a"}
        })
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == "https://example.larksuite.com/record/a"

    def test_record_id_only_rejected(self):
        """只有 recordId（非完整 URL）不算链接：不伪造，返回空串。"""
        ticket = self._ticket({"snow_bitable_writeback": {"recordId": "recXyz123"}})
        assert TicketWebLinkUtil.extract_feishu_record_url(ticket) == ""

    def test_no_trace_returns_empty(self):
        """无任何留痕：返回空串（info 日志提示，不报错）。"""
        assert TicketWebLinkUtil.extract_feishu_record_url(self._ticket()) == ""

    def test_non_dict_extra_data_ignored(self):
        """extra_data 非字典（脏数据）：按无留痕处理返回空串。"""
        assert TicketWebLinkUtil.extract_feishu_record_url(self._ticket("bad")) == ""
