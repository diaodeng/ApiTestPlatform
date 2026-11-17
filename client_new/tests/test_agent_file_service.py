"""Agent 本地资源 manifest 与分片发布协议测试。"""

import base64
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.agent_file_service import AgentFileService
from services.agent_resource_storage import ResourceManifest, ResourceManifestStore, utc_now_iso


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _begin(service: AgentFileService, data: bytes, *, resource_id: str = "res-test") -> dict:
    return service.handle_command(
        {
            "requestType": 7,
            "command": "file_publish_begin",
            "resource_id": resource_id,
            "transfer_id": "transfer-test",
            "original_file_name": "demo.txt",
            "mime_type": "text/plain",
            "size": len(data),
            "sha256": _digest(data),
        }
    )


def _chunk(service: AgentFileService, data: bytes, index: int, offset: int) -> dict:
    return service.handle_command(
        {
            "requestType": 7,
            "command": "file_chunk",
            "transfer_id": "transfer-test",
            "index": index,
            "offset": offset,
            "data": base64.b64encode(data).decode("ascii"),
            "chunk_sha256": _digest(data),
        }
    )


def test_manifest_atomic_round_trip(tmp_path: Path):
    store = ResourceManifestStore(tmp_path)
    item = ResourceManifest(
        resource_id="res-1",
        locator="resources/res-1",
        original_file_name="a.txt",
        mime_type="text/plain",
        size=3,
        sha256=_digest(b"abc"),
        version=1,
        created=utc_now_iso(),
        expires=utc_now_iso(),
        last_used=utc_now_iso(),
    )
    store.save(item)
    assert store.get("res-1") == item
    document = json.loads(store.manifest_path.read_text(encoding="utf-8"))
    assert document["resources"]["res-1"]["locator"] == "resources/res-1"
    assert not list(store.data_root.glob(".resource_manifest.*.tmp"))


def test_manifest_rejects_path_escape_and_symlink(tmp_path: Path):
    store = ResourceManifestStore(tmp_path)
    with pytest.raises(ValueError):
        store.resolve_locator("../outside")
    with pytest.raises(ValueError):
        store.resolve_locator("C:/outside")
    escaped = tmp_path / "outside"
    escaped.mkdir()
    link = store.resources_root / "res-link"
    try:
        link.symlink_to(escaped, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境不支持创建符号链接")
    with pytest.raises(ValueError):
        store.resolve_locator("resources/res-link", "res-link")


def test_begin_supports_zero_size_file(tmp_path: Path):
    service = AgentFileService(root=tmp_path)
    assert _begin(service, b"")["success"]
    committed = service.handle_command(
        {"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"}
    )
    assert committed["success"]
    assert (tmp_path / "storage" / "resources" / "res-test").read_bytes() == b""


def test_publish_supports_out_of_order_and_duplicate_chunk(tmp_path: Path):
    payload = b"abcdefgh"
    service = AgentFileService(root=tmp_path, max_chunk_size=4)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload[4:], 1, 4)["success"]
    assert _chunk(service, payload[:4], 0, 0)["success"]
    duplicate = _chunk(service, payload[:4], 0, 0)
    assert duplicate["success"] and duplicate["data"]["idempotent"] is True
    committed = service.handle_command(
        {"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"}
    )
    assert committed["success"]
    assert (tmp_path / "storage" / "resources" / "res-test").read_bytes() == payload


def test_chunk_hash_mismatch_and_commit_incomplete(tmp_path: Path):
    payload = b"abcd"
    service = AgentFileService(root=tmp_path, max_chunk_size=4)
    assert _begin(service, payload)["success"]
    wrong = service.handle_command(
        {
            "requestType": 7,
            "command": "file_chunk",
            "transfer_id": "transfer-test",
            "index": 0,
            "offset": 0,
            "data": base64.b64encode(payload).decode("ascii"),
            "chunk_sha256": _digest(b"nope"),
        }
    )
    assert not wrong["success"] and wrong["error_code"] == "CHUNK_CHECKSUM_MISMATCH"
    incomplete = service.handle_command(
        {"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"}
    )
    assert not incomplete["success"] and incomplete["error_code"] == "INCOMPLETE_FILE"


def test_stat_returns_metadata_without_file_content(tmp_path: Path):
    payload = b"stat-content"
    service = AgentFileService(root=tmp_path)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]
    result = service.handle_command({"requestType": 7, "command": "file_stat", "resource_id": "res-test"})
    assert result["success"]
    assert result["data"]["size"] == len(payload)
def test_stat_rehashes_file_and_rejects_modified_content(tmp_path: Path):
    """等长替换（大小不变、内容被改）时，file_stat 和 file_read 都必须拒绝。

    校验顺序是先比大小再比摘要，等长替换是唯一能命中 CHECKSUM_MISMATCH
    的场景，也是更隐蔽的篡改形态（长度不变但内容不同）。
    """
    payload = b"original-content"
    service = AgentFileService(root=tmp_path)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]

    resource_path = tmp_path / "storage" / "resources" / "res-test"
    # 等长替换：16 字节换 16 字节，绕过大小校验直达摘要校验
    resource_path.write_bytes(b"modified-content")

    stat = service.handle_command({"requestType": 7, "command": "file_stat", "resource_id": "res-test"})
    assert not stat["success"]
    assert stat["error_code"] == "CHECKSUM_MISMATCH"

    read = service.handle_command({"requestType": 7, "command": "file_read", "resource_id": "res-test"})
    assert not read["success"]
    assert read["error_code"] == "CHECKSUM_MISMATCH"
    assert "data" not in read


def test_stat_rejects_size_changed_content(tmp_path: Path):
    """文件长度变化时先命中大小校验，返回 SIZE_MISMATCH。"""
    payload = b"original-content"
    service = AgentFileService(root=tmp_path)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]

    resource_path = tmp_path / "storage" / "resources" / "res-test"
    resource_path.write_bytes(b"changed-content")

    stat = service.handle_command({"requestType": 7, "command": "file_stat", "resource_id": "res-test"})
    assert not stat["success"]
    assert stat["error_code"] == "SIZE_MISMATCH"


def test_read_validates_expected_size_and_sha256(tmp_path: Path):
    """file_read 支持服务端期望元数据校验，失败时不返回正文。"""
    payload = b"expected-content"
    service = AgentFileService(root=tmp_path)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]

    wrong = service.handle_command(
        {
            "requestType": 7,
            "command": "file_read",
            "resource_id": "res-test",
            "expectedSize": len(payload) + 1,
            "expectedSha256": _digest(payload),
        }
    )
    assert not wrong["success"]
    assert wrong["error_code"] == "SIZE_MISMATCH"
    assert "data" not in wrong

    valid = service.handle_command(
        {
            "requestType": 7,
            "command": "file_read",
            "resource_id": "res-test",
            "expected_size": len(payload),
            "expected_sha256": _digest(payload),
        }
    )
    assert valid["success"]
    assert base64.b64decode(valid["data"]["data"]) == payload


def test_read_success_updates_last_used_without_frozen_error(tmp_path: Path):
    """file_read 成功后应更新 last_used；ResourceManifest 为 frozen dataclass，不允许原地赋值。"""
    payload = b"frozen-manifest-content"
    service = AgentFileService(root=tmp_path)
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]

    result = service.handle_command({"requestType": 7, "command": "file_read", "resource_id": "res-test"})
    assert result["success"], result.get("error_message")
    assert base64.b64decode(result["data"]["data"]) == payload

    manifest = ResourceManifestStore(tmp_path).get("res-test")
    assert manifest is not None
    assert manifest.last_used >= manifest.created


def test_extend_evidence_ttl_renews_and_is_idempotent(tmp_path: Path):
    """存量资源续期：expires 重算为 now+TTL，幂等重复执行结果一致。"""
    service = AgentFileService(root=tmp_path)
    payload = b"evidence-bytes"
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command(
        {"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"}
    )["success"]

    store = ResourceManifestStore(tmp_path)
    before = store.get("res-test")
    assert before is not None

    renewed = service.extend_evidence_ttl(30 * 86400)
    assert renewed == 1
    after = store.get("res-test")
    assert after.expires != before.expires

    # 幂等：同一 expires 再次执行不再计数
    second = service.extend_evidence_ttl(30 * 86400)
    assert second == 0
    assert store.get("res-test").expires == after.expires

    # 文件本体不被触碰
    assert (tmp_path / "storage" / "resources" / "res-test").read_bytes() == payload


def test_extend_evidence_ttl_empty_manifest_returns_zero(tmp_path: Path):
    """空 manifest 续期直接返回 0，不报错。"""
    service = AgentFileService(root=tmp_path)
    assert service.extend_evidence_ttl(30 * 86400) == 0
    assert service.extend_evidence_ttl("not-a-number") == 0


# ---------- file_read 分页（2026-11-11：探查产物大文件分页查看） ----------

def _prepare_resource(service: AgentFileService, payload: bytes) -> None:
    """经 begin/chunk/commit 受控通道准备一个可读资源。"""
    assert _begin(service, payload)["success"]
    assert _chunk(service, payload, 0, 0)["success"]
    assert service.handle_command({"requestType": 7, "command": "file_publish_commit", "transfer_id": "transfer-test"})["success"]


def test_file_read_paged_returns_window_and_cursor(tmp_path: Path):
    """带 offset/length 分页读取：返回本页字节 + totalSize/nextOffset/hasMore。"""
    payload = b"0123456789abcdef"  # 16 字节
    service = AgentFileService(root=tmp_path)
    _prepare_resource(service, payload)

    page1 = service.handle_command({
        "requestType": 7, "command": "file_read", "resource_id": "res-test",
        "offset": 0, "length": 10,
    })
    assert page1["success"]
    data = page1["data"]
    assert base64.b64decode(data["data"]) == b"0123456789"
    assert data["size"] == 10
    assert data["totalSize"] == 16
    assert data["nextOffset"] == 10
    assert data["hasMore"] is True

    page2 = service.handle_command({
        "requestType": 7, "command": "file_read", "resource_id": "res-test",
        "offset": 10, "length": 10,
    })
    assert page2["success"]
    data2 = page2["data"]
    # 末页只返回剩余 6 字节
    assert base64.b64decode(data2["data"]) == b"abcdef"
    assert data2["size"] == 6
    assert data2["nextOffset"] is None
    assert data2["hasMore"] is False


def test_file_read_paged_whole_file_when_length_exceeds(tmp_path: Path):
    """length 超过文件大小时返回全文件（不报错），hasMore=False。"""
    payload = b"short"
    service = AgentFileService(root=tmp_path)
    _prepare_resource(service, payload)
    result = service.handle_command({
        "requestType": 7, "command": "file_read", "resource_id": "res-test",
        "offset": 0, "length": 100,
    })
    assert result["success"]
    data = result["data"]
    assert base64.b64decode(data["data"]) == payload
    assert data["totalSize"] == 5
    assert data["hasMore"] is False


def test_file_read_paged_rejects_tampered_content(tmp_path: Path):
    """分页模式下 expected_sha256 仍校验整文件摘要——篡改必被拒。"""
    payload = b"original-content"
    service = AgentFileService(root=tmp_path)
    _prepare_resource(service, payload)
    # 篡改受控资源文件
    (tmp_path / "storage" / "resources" / "res-test").write_bytes(b"tampered-content")
    result = service.handle_command({
        "requestType": 7, "command": "file_read", "resource_id": "res-test",
        "offset": 0, "length": 8, "expected_sha256": _digest(payload),
    })
    assert not result["success"]
    assert result["error_code"] == "CHECKSUM_MISMATCH"


def test_file_read_without_offset_keeps_whole_read_behavior(tmp_path: Path):
    """不带 offset 的旧调用=整读（向后兼容），响应无分页字段也不破坏。"""
    payload = b"legacy-whole-read"
    service = AgentFileService(root=tmp_path)
    _prepare_resource(service, payload)
    result = service.handle_command({"requestType": 7, "command": "file_read", "resource_id": "res-test"})
    assert result["success"]
    assert base64.b64decode(result["data"]["data"]) == payload
    assert "totalSize" not in result["data"]  # 整读不掺分页字段（旧消费方零感知）
