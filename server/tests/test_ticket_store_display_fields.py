"""工单门店展示字段提取测试。

覆盖 _extract_ticket_store_info 的数据来源优先级与边界：
1. external_sync.source（外部同步快照）优先；
2. log_pull_hints（日志拉取提示）兜底；
3. sourceStoreCode（store_code/SAP 空间）绝不作为门店展示字段输出；
4. 非法/缺失 extra_data 返回空串。
"""

from modules.ticket.service.core.ticket_service import TicketService, _extract_ticket_store_info


def test_store_info_from_external_sync_source():
    """external_sync.source 中的 storeName/storeId 应被提取。"""
    extra_data = {
        "external_sync": {
            "source": {
                "storeName": "北京一店",
                "storeId": "550944",
                "sourceStoreCode": "SAP_1001",
            }
        }
    }
    assert _extract_ticket_store_info(extra_data) == {"storeName": "北京一店", "storeId": "550944"}


def test_store_info_fallback_to_log_pull_hints():
    """无同步快照时回退 log_pull_hints，兼容蛇形键名。"""
    extra_data = {
        "log_pull_hints": {
            "storeName": "上海旗舰店",
            "store_id": "330",
        }
    }
    assert _extract_ticket_store_info(extra_data) == {"storeName": "上海旗舰店", "storeId": "330"}


def test_store_info_source_priority_over_hints():
    """同步快照与 hints 同时存在时以同步快照为准。"""
    extra_data = {
        "external_sync": {"source": {"storeName": "同步门店", "storeId": "111"}},
        "log_pull_hints": {"storeName": "提示门店", "storeId": "222"},
    }
    assert _extract_ticket_store_info(extra_data) == {"storeName": "同步门店", "storeId": "111"}


def test_store_info_excludes_source_store_code():
    """sourceStoreCode（store_code 空间）不能被当成 storeName/storeId 输出。"""
    extra_data = {
        "external_sync": {"source": {"sourceStoreCode": "SAP_1001"}},
        "log_pull_hints": {"sourceStoreCode": "SAP_1001"},
    }
    assert _extract_ticket_store_info(extra_data) == {"storeName": "", "storeId": ""}


def test_store_info_missing_or_invalid_extra_data():
    """extra_data 缺失或非字典时返回空串，不抛异常。"""
    assert _extract_ticket_store_info(None) == {"storeName": "", "storeId": ""}
    assert _extract_ticket_store_info("not-dict") == {"storeName": "", "storeId": ""}
    assert _extract_ticket_store_info({}) == {"storeName": "", "storeId": ""}


def test_decorate_ticket_item_outputs_store_fields():
    """装饰函数应把门店字段挂到行数据顶层，供列表/详情直接展示。"""
    item = {
        "ticketId": 1,
        "ticketNo": "T1",
        "extraData": {
            "external_sync": {"source": {"storeName": "北京一店", "storeId": "550944"}}
        },
    }
    TicketService._decorate_ticket_item(item)
    assert item["storeName"] == "北京一店"
    assert item["storeId"] == "550944"
