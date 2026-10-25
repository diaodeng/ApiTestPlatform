"""upload_file 内容插值（占位符渲染）测试。

覆盖渲染器单测（xlsx/csv/不支持类型/变量缺失保留原文）与
_stage_upload_files 插值接入（原件不被修改、渲染副本注入）。
"""

from pathlib import Path
import sys

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.upload_content_renderer import (
    UploadContentRenderError,
    collect_placeholders,
    render_upload_file_content,
)
from services.web_test_service import _stage_upload_files


def _make_xlsx(path: Path, rows: list[list[object]]) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    return path


def test_render_xlsx_interpolates_placeholders(tmp_path: Path):
    source = _make_xlsx(
        tmp_path / "tpl.xlsx",
        [
            ["门店", "负责人"],
            ["${storeId}", "{{owner}}"],
            ["常量", 123],
            ["=SUM(A2:A3)", None],
        ],
    )
    target = tmp_path / "out" / "tpl.xlsx"
    target.parent.mkdir()
    render_upload_file_content(source, target, {"storeId": "7581", "owner": "熊杰"})
    sheet = load_workbook(target).active
    assert sheet["A2"].value == "7581"
    assert sheet["B2"].value == "熊杰"
    assert sheet["A3"].value == "常量"
    assert sheet["B3"].value == 123
    # 公式单元格保持原样不插值
    assert sheet["A4"].value == "=SUM(A2:A3)"
    # 受控原件不被修改
    original = load_workbook(source).active
    assert original["A2"].value == "${storeId}"


def test_render_xlsx_missing_variable_keeps_placeholder(tmp_path: Path):
    source = _make_xlsx(tmp_path / "tpl.xlsx", [["${unknownVar}"]])
    target = tmp_path / "out.xlsx"
    render_upload_file_content(source, target, {"other": "x"})
    assert load_workbook(target).active["A1"].value == "${unknownVar}"


def test_render_csv_interpolates_and_writes_utf8_bom(tmp_path: Path):
    source = tmp_path / "data.csv"
    source.write_text("store,owner\n${storeId},{{owner}}\n", encoding="utf-8")
    target = tmp_path / "out.csv"
    render_upload_file_content(source, target, {"storeId": "7581", "owner": "熊杰"})
    text = target.read_text(encoding="utf-8-sig")
    assert text.startswith("store,owner\n7581,熊杰\n")


def test_render_csv_gbk_source(tmp_path: Path):
    source = tmp_path / "data.csv"
    source.write_bytes("门店,负责人\n${storeId},熊杰\n".encode("gb18030"))
    target = tmp_path / "out.csv"
    render_upload_file_content(source, target, {"storeId": "7581"})
    assert "7581,熊杰" in target.read_text(encoding="utf-8-sig")


def test_render_rejects_unsupported_suffix(tmp_path: Path):
    source = tmp_path / "doc.txt"
    source.write_text("${a}", encoding="utf-8")
    with pytest.raises(UploadContentRenderError, match="不支持内容插值"):
        render_upload_file_content(source, tmp_path / "out.txt", {"a": "1"})


def test_render_broken_xlsx_raises_readable_error(tmp_path: Path):
    source = tmp_path / "bad.xlsx"
    source.write_bytes(b"not a zip")
    with pytest.raises(UploadContentRenderError, match="内容插值失败"):
        render_upload_file_content(source, tmp_path / "out.xlsx", {})


def test_collect_placeholders_lists_all_names(tmp_path: Path):
    source = _make_xlsx(tmp_path / "tpl.xlsx", [["${a}", "{{b}}", "none", "${a}"]])
    assert collect_placeholders(source) == ["a", "b"]


def test_stage_upload_files_with_interpolation(tmp_path: Path):
    source = tmp_path / "tpl.csv"
    source.write_text("store\n${storeId}\n", encoding="utf-8")
    staged = _stage_upload_files(
        [(source, "final.csv")],
        interpolate=True,
        variables={"storeId": "7581"},
    )
    assert len(staged) == 1
    assert staged[0].name == "final.csv"
    assert staged[0].read_text(encoding="utf-8-sig") == "store\n7581\n"
    # 原件不变
    assert source.read_text(encoding="utf-8") == "store\n${storeId}\n"


def test_stage_upload_files_without_interpolation_keeps_copy_semantics(tmp_path: Path):
    source = tmp_path / "tpl.csv"
    source.write_text("store\n${storeId}\n", encoding="utf-8")
    # 不开插值时维持旧行为：按 upload_name 复制，内容原样
    staged = _stage_upload_files([(source, "final.csv")])
    assert staged[0].read_text(encoding="utf-8") == "store\n${storeId}\n"


def test_stage_upload_files_interpolation_unsupported_type_fails(tmp_path: Path):
    source = tmp_path / "doc.txt"
    source.write_text("${a}", encoding="utf-8")
    with pytest.raises(UploadContentRenderError):
        _stage_upload_files([(source, None)], interpolate=True, variables={"a": "1"})
