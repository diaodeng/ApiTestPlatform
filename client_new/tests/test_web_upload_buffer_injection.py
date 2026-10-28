"""upload_file buffer 注入与上传文件留存测试。

背景：此前按磁盘路径注入后 finally 毫秒级清理暂存副本，而 Chromium 构建
fileUpload 请求体时才真正读盘，竞态失败即 net::ERR_FILE_NOT_FOUND（步骤
passed 假成功）。修复后统一读成 buffer 注入，并把实际注入文件留存到
storage/upload_history/{run_id}/step-{n}/ 供事后核对插值结果。
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.agent_resource_storage import ResourceManifestStore
from services.web_test_service import (
    WebTestService,
    _cleanup_upload_staging,
    _guess_upload_mime_type,
    _persist_upload_history,
    _stage_upload_files,
)


def _make_page_with_input() -> tuple[MagicMock, AsyncMock]:
    page = MagicMock()
    locator = AsyncMock()
    page.locator.return_value = locator
    return page, locator


def _run_execute_upload_action(svc_module, page, locator, params=None, **overrides):
    """monkeypatch 资源解析后调用 _execute_action 的 upload_file 分支。"""
    kwargs = {
        "timeout_ms": 5000,
        "runtime_options": {},
        "step": {"stepIndex": 12},
        "run_id": 2065460711549952,
    }
    kwargs.update(overrides)
    return asyncio.run(
        svc_module.WebTestService._execute_action(
            page,
            locator,
            "upload_file",
            params if params is not None else {},
            **kwargs,
        )
    )


def test_guess_upload_mime_type_common_suffixes():
    assert _guess_upload_mime_type("a.xlsx") == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    # Windows mimetypes 注册表把 .csv 归到 application/vnd.ms-excel，不强断具体值
    assert _guess_upload_mime_type("a.csv") in {"text/csv", "application/vnd.ms-excel"}
    assert _guess_upload_mime_type("no-ext") == "application/octet-stream"


def test_stage_upload_files_returns_copy_with_original_name(tmp_path: Path):
    source = tmp_path / "2065460285754368"
    source.write_bytes(b"raw-content")

    staged = _stage_upload_files(
        [(source, "动支原因HNB.xlsx")],
        interpolate=False,
        variables={},
    )

    assert len(staged) == 1
    assert staged[0].name == "动支原因HNB.xlsx"
    assert staged[0].read_bytes() == b"raw-content"
    assert staged[0] != source
    _cleanup_upload_staging(staged)
    assert not staged[0].exists()


def test_stage_upload_files_passthrough_when_no_rename_needed(tmp_path: Path):
    """文件名一致且未插值时直接使用原路径，不产生临时副本。"""
    source = tmp_path / "same.xlsx"
    source.write_bytes(b"data")

    staged = _stage_upload_files([(source, None)], interpolate=False, variables={})

    assert staged == [source]


def test_execute_action_upload_file_buffer_and_history(tmp_path: Path, monkeypatch):
    """核心契约：set_input_files 收到 buffer 结构；留存文件落地且摘要正确。"""
    from services import web_test_service as svc

    source = tmp_path / "res-file"
    source.write_bytes(b"excel-bytes-123")
    page, locator = _make_page_with_input()

    monkeypatch.setattr(
        svc,
        "_resolve_upload_file_entries",
        lambda params, options: [(source, "case.xlsx")],
    )
    # 留存目录指向临时根，避免污染真实 Agent/repo 目录
    monkeypatch.setattr(
        svc,
        "ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )

    result = _run_execute_upload_action(svc, page, locator)

    # 1) buffer 注入断言：payload 是 dict 结构，含文件字节
    call_args = locator.set_input_files.call_args
    assert call_args is not None
    payload = call_args.args[0]
    assert isinstance(payload, list) and len(payload) == 1
    entry = payload[0]
    assert entry["name"] == "case.xlsx"
    assert entry["mimeType"].startswith("application/vnd.openxmlformats")
    assert entry["buffer"] == b"excel-bytes-123"

    # 2) 留存摘要断言
    assert result is not None and "uploadFiles" in result
    summary = result["uploadFiles"][0]
    assert summary["fileName"] == "case.xlsx"
    assert summary["fileSize"] == len(b"excel-bytes-123")
    assert summary["sha256"] == hashlib.sha256(b"excel-bytes-123").hexdigest()
    assert summary["interpolated"] is False

    # 3) 留存文件真实落地且内容一致
    history_dir = tmp_path / "storage" / "upload_history" / "2065460711549952" / "step-12"
    files = list(history_dir.glob("*_case.xlsx"))
    assert len(files) == 1
    assert files[0].read_bytes() == b"excel-bytes-123"


def test_execute_action_upload_file_interpolated_history(tmp_path: Path, monkeypatch):
    """插值开启时留存的是渲染后文件，摘要标记 interpolated=True。"""
    from services import web_test_service as svc

    source = tmp_path / "res-file.csv"
    source.write_text("store,code\n${storeId},100\n", encoding="utf-8")
    page, locator = _make_page_with_input()

    monkeypatch.setattr(
        svc,
        "_resolve_upload_file_entries",
        lambda params, options: [(source, "case.csv")],
    )
    monkeypatch.setattr(
        svc,
        "ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )

    result = _run_execute_upload_action(
        svc,
        page,
        locator,
        params={"interpolateContent": True},
        runtime_options={"variables": {"storeId": "S002"}},
        step={"stepIndex": 3},
        run_id=1,
    )

    payload = locator.set_input_files.call_args.args[0]
    # 渲染器按 newline="" 写出，Windows 上为 \r\n；按行比较忽略换行差异
    assert payload[0]["buffer"].decode("utf-8-sig").splitlines() == [
        "store,code",
        "S002,100",
    ]

    summary = result["uploadFiles"][0]
    assert summary["interpolated"] is True
    history_file = next(
        (tmp_path / "storage" / "upload_history" / "1" / "step-3").glob("*_case.csv")
    )
    assert history_file.read_text(encoding="utf-8-sig").splitlines() == [
        "store,code",
        "S002,100",
    ]


def test_execute_action_upload_file_interpolate_manifest_resource_id_name(
    tmp_path: Path, monkeypatch
):
    """manifest 资源 ID 落盘名（无扩展名）+ original_file_name=xlsx 不再误判。

    回归：此前插值扩展名校验用受控路径 suffix（资源 ID 落盘名无扩展名），
    合法 xlsx 被报「不支持内容插值」；现按注入文件名（original_file_name）判断。
    """
    from services import web_test_service as svc

    # 模拟 manifest 落盘形态：文件名就是资源 ID，无扩展名
    source = tmp_path / "2065489922399232"
    source.write_text("store,code\n${storeId},100\n", encoding="utf-8")
    page, locator = _make_page_with_input()

    monkeypatch.setattr(
        svc,
        "_resolve_upload_file_entries",
        lambda params, options: [(source, "cash_reason_HNB.csv")],
    )
    monkeypatch.setattr(
        svc,
        "ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )

    result = _run_execute_upload_action(
        svc,
        page,
        locator,
        params={"interpolateContent": True},
        runtime_options={"variables": {"storeId": "S002"}},
        step={"stepIndex": 12},
        run_id=2,
    )

    # 未抛"不支持内容插值"，且按 csv 渲染成功
    payload = locator.set_input_files.call_args.args[0]
    assert payload[0]["name"] == "cash_reason_HNB.csv"
    assert payload[0]["buffer"].decode("utf-8-sig").splitlines() == [
        "store,code",
        "S002,100",
    ]
    assert result["uploadFiles"][0]["interpolated"] is True


def test_execute_action_upload_file_interpolate_rejects_unsupported_type(
    tmp_path: Path, monkeypatch
):
    """注入文件名扩展名不支持时仍报错（防护不因基准切换而失效）。"""
    from services import web_test_service as svc
    from services.upload_content_renderer import UploadContentRenderError

    source = tmp_path / "2065489922399233"
    source.write_bytes(b"binary")
    page, locator = _make_page_with_input()

    monkeypatch.setattr(
        svc,
        "_resolve_upload_file_entries",
        lambda params, options: [(source, "case.pdf")],
    )
    monkeypatch.setattr(
        svc,
        "ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )

    with pytest.raises(UploadContentRenderError, match="不支持内容插值"):
        _run_execute_upload_action(
            svc,
            page,
            locator,
            params={"interpolateContent": True},
            step={"stepIndex": 1},
            run_id=3,
        )


def test_persist_upload_history_survives_single_file_failure(
    tmp_path: Path, monkeypatch
):
    """单文件留存失败不阻断其余文件留存。"""
    monkeypatch.setattr(
        "services.web_test_service.ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )
    ok = tmp_path / "ok.txt"
    ok.write_bytes(b"fine")
    missing = tmp_path / "missing.txt"  # 不存在 → read_bytes 失败

    summaries = _persist_upload_history(
        [(ok, "ok.txt"), (missing, "missing.txt")],
        run_id=9,
        step_index=2,
        interpolate=False,
    )

    assert len(summaries) == 1
    assert summaries[0]["fileName"] == "ok.txt"
    assert (tmp_path / "storage" / "upload_history" / "9" / "step-2" / "01_ok.txt").exists()


def test_execute_action_upload_file_interpolate_xlsx_manifest_resource_id_name(
    tmp_path: Path, monkeypatch
):
    """xlsx 渲染：manifest 资源 ID 落盘名（无扩展名）不再被 openpyxl 拒开。

    回归：openpyxl 按扩展名做入口校验（不看内容），直接 load_workbook
    无扩展名的落盘文件报「openpyxl does not support file format」；
    现渲染前经带 .xlsx 扩展名的临时副本打开。
    """
    from openpyxl import Workbook

    from services import web_test_service as svc

    # 构造真实 xlsx 内容，落盘为资源 ID 名（无扩展名）
    source = tmp_path / "2065489922399232"
    wb = Workbook()
    ws = wb.active
    ws.append(["門店編碼", "原因編碼"])
    ws.append(["${storeId}", "101"])
    ws.append(["${storeId}", "100"])
    wb.save(source)
    page, locator = _make_page_with_input()

    monkeypatch.setattr(
        svc,
        "_resolve_upload_file_entries",
        lambda params, options: [(source, "cash_reason_HNB.xlsx")],
    )
    monkeypatch.setattr(
        svc,
        "ResourceManifestStore",
        lambda root=None: ResourceManifestStore(tmp_path),
    )

    result = _run_execute_upload_action(
        svc,
        page,
        locator,
        params={"interpolateContent": True},
        runtime_options={"variables": {"storeId": "S396"}},
        step={"stepIndex": 12},
        run_id=4,
    )

    payload = locator.set_input_files.call_args.args[0]
    assert payload[0]["name"] == "cash_reason_HNB.xlsx"
    # 渲染产物是合法 xlsx 且第一列已替换
    from io import BytesIO

    wb_out = Workbook()  # noqa: F841 占位避免误读
    from openpyxl import load_workbook

    rendered = load_workbook(BytesIO(payload[0]["buffer"]))
    rows = list(rendered.active.iter_rows(values_only=True))
    assert rows[1][0] == "S396"
    assert rows[2][0] == "S396"
    assert result["uploadFiles"][0]["interpolated"] is True
