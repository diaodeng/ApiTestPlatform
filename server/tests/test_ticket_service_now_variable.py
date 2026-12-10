"""
ServiceNow sc_task 表单变量拉取子服务测试。

覆盖：request_item 引用解析（link 直取/回查兜底）、mtom 二段查询拼装、
order 排序、空值过滤与异常不阻断语义。
"""

from unittest.mock import patch

from modules.ticket.service.sync.ticket_service_now_variable_service import TicketServiceNowVariableService


def _http_response(status_code: int, result: object):
    """构造 httpx.Response 形状的最小桩（只用到 status_code/json）。"""

    class _FakeResponse:
        def __init__(self):
            self.status_code = status_code
            self.text = "stub"

        def json(self):
            return {"result": result}

    return _FakeResponse()


class TestResolveRequestItemSysId:
    """父单 RITM sys_id 解析测试。"""

    def test_resolves_from_record_link_without_refetch(self):
        """record.request_item 带 link 时直接截取 sys_id，不再回查 SCTASK 详情。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get"
        ) as http_mock:
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={"Authorization": "Basic test"},
                task_sys_id="task_sys_1",
                request_item_ref={
                    "display_value": "RITM000000552449",
                    "link": "https://snow.example.com/api/now/table/sc_req_item/6125637d93c99354263bbbe97bba10af",
                },
            )
        assert result == ""
        # 只有 mtom 一段请求（无回查 SCTASK 详情），且值记录为空
        assert http_mock.call_count == 1
        assert http_mock.call_args.args[0].endswith("/api/now/table/sc_item_option_mtom")
        assert http_mock.call_args.kwargs["params"]["sysparm_query"] == (
            "request_item=6125637d93c99354263bbbe97bba10af"
        )

    def test_refetches_task_detail_when_ref_missing(self):
        """引用缺失时回查 SCTASK 详情拿 request_item link（二段都打桩）。"""

        def fake_get(url, **_kwargs):
            if "/sc_task/" in url:
                return _http_response(
                    200,
                    {"request_item": {"link": "https://snow.example.com/api/now/table/sc_req_item/abc123"}},
                )
            return _http_response(200, [])

        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get",
            side_effect=fake_get,
        ) as http_mock:
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={},
                task_sys_id="task_sys_1",
                request_item_ref=None,
            )
        assert result == ""
        assert http_mock.call_count == 2


class TestFetchVariablesText:
    """mtom 二段查询与文本拼装测试。"""

    def test_joins_values_ordered_and_skips_empty(self):
        """变量值按 order 升序拼接、空值剔除；order 同值时按 sys_id 稳定排序。"""

        def fake_get(url, **kwargs):
            if "sc_item_option_mtom" in url:
                return _http_response(
                    200,
                    [
                        {"sc_item_option": {"link": "https://x/api/now/table/sc_item_option/opt_2"}},
                        {"sc_item_option": {"link": "https://x/api/now/table/sc_item_option/opt_1"}},
                    ],
                )
            query = kwargs["params"]["sysparm_query"]
            result = []
            if "opt_1" in query:
                result.append({"sys_id": "opt_1", "order": "1", "value": "OPEN REQUEST: Add flat key"})
            if "opt_2" in query:
                result.append({"sys_id": "opt_2", "order": "3", "value": "Hi all,\n\nPlease add the flat key"})
                result.append({"sys_id": "opt_3", "order": "2", "value": ""})
            return _http_response(200, result)

        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get",
            side_effect=fake_get,
        ):
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={},
                task_sys_id="task_sys_1",
                request_item_ref={"link": "https://x/api/now/table/sc_req_item/ritm_1"},
            )
        assert result == "OPEN REQUEST: Add flat key\nHi all,\n\nPlease add the flat key"

    def test_returns_empty_when_mtom_fails(self):
        """mtom 查询失败时应返回空串（不抛异常，不阻断工单入库）。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get",
            return_value=_http_response(403, {"error": {"message": "Not Authorized"}}),
        ):
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={},
                task_sys_id="task_sys_1",
                request_item_ref={"link": "https://x/api/now/table/sc_req_item/ritm_1"},
            )
        assert result == ""

    def test_returns_empty_when_option_query_fails(self):
        """第二段变量值查询失败时同样返回空串并告警。"""

        def fake_get(url, **_kwargs):
            if "sc_item_option_mtom" in url:
                return _http_response(200, [{"sc_item_option": {"link": "https://x/api/now/table/sc_item_option/opt_1"}}])
            return _http_response(403, {"error": {"message": "Not Authorized"}})

        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get",
            side_effect=fake_get,
        ):
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={},
                task_sys_id="task_sys_1",
                request_item_ref={"link": "https://x/api/now/table/sc_req_item/ritm_1"},
            )
        assert result == ""

    def test_returns_empty_without_ritm(self):
        """引用解析不了（无 link 且回查失败）时返回空串，不发起 mtom 查询。"""
        with patch(
            "modules.ticket.service.sync.ticket_service_now_variable_service.httpx.get",
            return_value=_http_response(403, {}),
        ) as http_mock:
            result = TicketServiceNowVariableService.fetch_variables_text(
                instance_url="https://snow.example.com",
                request_headers={},
                task_sys_id="task_sys_1",
                request_item_ref="RITM000000552449",
            )
        assert result == ""
        # 仅一次 SCTASK 详情回查（403 后放弃），无 mtom 查询
        assert http_mock.call_count == 1
        assert "/sc_task/" in http_mock.call_args.args[0]
