"""大数据查询结果导出单元测试：纯工具字节构建与导出服务格式路由（无 I/O，同步用例）。"""
import io
import re
from datetime import datetime

import openpyxl
import pytest
from pydantic import ValidationError

from modules.unidata.entity.vo.unidata_vo import UnidataExportRequestModel, UnidataQueryColumnModel
from modules.unidata.service.unidata_export_service import UnidataExportService
from modules.unidata.util.unidata_export_util import build_csv_bytes, build_export_filename, build_xlsx_bytes


def _columns() -> list[UnidataQueryColumnModel]:
    """三列样本：数值列、文本列、可空列。"""
    return [
        UnidataQueryColumnModel(name="id", type="bigint"),
        UnidataQueryColumnModel(name="name", type="string"),
        UnidataQueryColumnModel(name="remark", type="string"),
    ]


def _rows() -> list[dict]:
    """样本行：覆盖数字、逗号、引号、None 与未声明键。"""
    return [
        {"id": 1, "name": "订单,一号", "remark": None},
        {"id": 2.5, "name": '中文"引号"', "remark": "备注二", "extra": "ignored"},
    ]


def test_build_export_filename_by_format():
    filename = build_export_filename("xlsx", now=datetime(2026, 9, 30, 17, 15, 0))
    assert re.fullmatch(r"大数据查询结果_20260930_171500\.xlsx", filename)
    assert build_export_filename("csv", now=datetime(2026, 9, 30, 17, 15, 0)).endswith(".csv")


def test_build_export_filename_rejects_unknown_format():
    with pytest.raises(ValueError):
        build_export_filename("pdf")


def test_build_csv_bytes_writes_bom_header_and_rows():
    """CSV 应带 UTF-8 BOM（Excel 直开不乱码），None/缺失键输出空串，逗号引号按需转义。"""
    payload = build_csv_bytes(["id", "name", "remark"], _rows())
    assert payload.startswith(b"\xef\xbb\xbf")
    lines = payload.decode("utf-8-sig").split("\r\n")
    assert lines[0] == "id,name,remark"
    assert lines[1] == '1,"订单,一号",'
    assert lines[2] == '2.5,"中文""引号""",备注二'


def test_build_xlsx_bytes_readable_and_typed():
    """xlsx 应可回读：表头、数字类型保留、None 输出空单元格、未声明键忽略。"""
    payload = build_xlsx_bytes(["id", "name", "remark"], _rows())
    sheet = openpyxl.load_workbook(io.BytesIO(payload))["查询结果"]
    assert [cell.value for cell in sheet[1]] == ["id", "name", "remark"]
    assert sheet.cell(row=2, column=1).value == 1
    assert sheet.cell(row=3, column=1).value == 2.5
    assert sheet.cell(row=2, column=3).value in (None, "")
    assert sheet.cell(row=3, column=2).value == '中文"引号"'
    assert sheet.max_row == 3


def test_build_xlsx_bytes_sanitizes_illegal_control_chars():
    """字符串中的 Excel 非法控制字符应被剥离，而不是抛 IllegalCharacterError。"""
    payload = build_xlsx_bytes(["name"], [{"name": "bad\x00value"}])
    sheet = openpyxl.load_workbook(io.BytesIO(payload))["查询结果"]
    assert sheet.cell(row=2, column=1).value == "badvalue"


def test_export_service_routes_format_and_rejects_invalid():
    """服务层按格式路由到对应构建器；非法格式与空列给出业务错误。"""
    filename, payload = UnidataExportService.export_result(
        UnidataExportRequestModel(format="csv", columns=_columns(), rows=_rows())
    )
    assert filename.endswith(".csv")
    assert payload.startswith(b"\xef\xbb\xbf")

    filename, payload = UnidataExportService.export_result(
        UnidataExportRequestModel(format="xlsx", columns=_columns(), rows=_rows())
    )
    assert filename.endswith(".xlsx")
    assert payload[:2] == b"PK"  # xlsx 本质是 zip 包

    with pytest.raises(ValueError):
        UnidataExportService.export_result(
            UnidataExportRequestModel(format="pdf", columns=_columns(), rows=_rows())
        )
    with pytest.raises(ValueError):
        UnidataExportService.export_result(UnidataExportRequestModel(format="xlsx", columns=[], rows=[]))


def test_export_request_model_caps_rows():
    """行数上限与查询 maxRows 对齐（10000），超出在契约层拒绝。"""
    with pytest.raises(ValidationError):
        UnidataExportRequestModel(format="xlsx", columns=_columns(), rows=[{"id": index} for index in range(10001)])
