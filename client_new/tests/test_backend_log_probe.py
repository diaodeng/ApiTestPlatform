"""后端日志探查执行器核心单测（不触网：命令构造/键生成/白名单/配置加载）。"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.backend_log_probe import probe_service as ps
from services.backend_log_probe.probe_service import (
    BackendLogProbeConfigError,
    BackendLogProbeService,
    _mask_secret,
    _validate_remote_command,
)

# 最小合法运行时配置（占位值，零公司内容）
_RUNTIME = {
    "endpoints": {"enumBaseUrl": "https://enum.example.com/api", "terminalWsBaseUrl": "wss://term.example.com"},
    "credential": {"cookie": "c=1"},
    "enumParams": {"versionType": "V1", "zone": "z1", "groups": ["g1"]},
    "logBase": "/logs",
    "tidGrepMode": "auto",
    "tidTimestampWindowMs": 5000,
    "apps": [
        {"appCode": "app-a", "sysCode": "sys-a", "rdmsCode": "app-a", "domain": "a.example.com",
         "projectCode": "proj-a", "defaultCandidate": True},
        {"appCode": "app-b", "sysCode": "sys-b", "rdmsCode": "app-b", "domain": "b.example.com",
         "projectCode": "proj-b", "defaultCandidate": False},
    ],
}


def _make_service() -> BackendLogProbeService:
    return BackendLogProbeService(runtime=json.loads(json.dumps(_RUNTIME)))


def _make_pod(idx: int = 0) -> "ps.PodInfo":
    return ps.PodInfo(group="blue", name=f"pod-{idx}", podIP=f"10.0.0.{idx}",
                      clusterCode="c1", namespace="ns", container="app")


# ---------- 配置加载 ----------

def test_runtime_from_env(monkeypatch):
    monkeypatch.setenv(ps.RUNTIME_ENV_KEY, json.dumps(_RUNTIME))
    service = BackendLogProbeService()
    assert service.enum_base_url == "https://enum.example.com/api"
    assert service.terminal_ws_host == "term.example.com"


def test_runtime_missing_raises(monkeypatch):
    monkeypatch.delenv(ps.RUNTIME_ENV_KEY, raising=False)
    monkeypatch.setattr(ps.BackendLogProbeService, "load_runtime",
                        classmethod(lambda cls: (_ for _ in ()).throw(BackendLogProbeConfigError("未找到运行时配置"))))
    with pytest.raises(BackendLogProbeConfigError):
        BackendLogProbeService(runtime=None)


def test_apps_empty_raises():
    bad = dict(_RUNTIME, apps=[])
    with pytest.raises(BackendLogProbeConfigError):
        BackendLogProbeService(runtime=bad)


# ---------- 应用解析 ----------

def test_resolve_apps_default_candidates():
    service = _make_service()
    assert [a.appCode for a in service.resolve_apps()] == ["app-a"]


def test_resolve_apps_explicit_with_unknown():
    service = _make_service()
    with pytest.raises(BackendLogProbeConfigError):
        service.resolve_apps(["app-a", "nope"])
    assert [a.appCode for a in service.resolve_apps(["app-b"])] == ["app-b"]


# ---------- grep 键生成 ----------

def test_build_grep_keys_full_mode():
    service = _make_service()
    service.tid_grep_mode = "full"
    assert service.build_grep_keys("abcdef01.12.1700000000000") == ["abcdef01.12.1700000000000"]


def test_build_grep_keys_segment_mode():
    service = _make_service()
    service.tid_grep_mode = "segment"
    assert service.build_grep_keys("abcdef01.12.1700000000000") == ["abcdef01"]


def test_build_grep_keys_auto_two_level():
    service = _make_service()
    keys = service.build_grep_keys("abcdef01.12.1700000000000")
    assert keys[0] == "abcdef01.12.1700000000000"
    primary, window = keys[1].split("\x1f")
    assert primary == "abcdef01"
    # ±5s 窗口：两个 10 位秒级候选（1700000000-5 .. 1700000000+5 → 1699999995|1700000005）
    assert window == "1699999995|1700000005"


def test_build_grep_keys_invalid_tid():
    service = _make_service()
    with pytest.raises(ValueError):
        service.build_grep_keys("not-a-tid")


# ---------- 远程命令白名单 ----------

def test_validate_remote_command_allows_readonly():
    cmd = (
        "export LC_ALL=C\n"
        'FILES=$(find "/logs/app" -maxdepth 1 -name "*.log*" -size -200M 2>/dev/null | head -60)\n'
        'timeout 40 grep -m 20 -nHF -e "abc.123.1700000000000" $FILES 2>/dev/null | head -20\n'
        'timeout 40 grep -rlF "abc" $FILES 2>/dev/null | head -20 | grep -E "1700000000\\|1700000001"\n'
        "echo __CMD_END__"
    )
    _validate_remote_command(cmd)


def test_validate_remote_command_rejects_write():
    with pytest.raises(ValueError):
        _validate_remote_command("grep -F abc /logs && rm -rf /logs")


def test_validate_remote_command_rejects_unknown_binary():
    with pytest.raises(ValueError):
        _validate_remote_command("curl http://evil.example.com")


def test_validate_remote_command_tolerates_escaped_pipe_in_pattern():
    # grep 模式中的 \| 是数据不是命令管道（历史误报回归）
    _validate_remote_command('grep -E "1700000000\\|1700000001" /logs/app/x.log')


# ---------- 凭证脱敏 ----------

def test_mask_secret():
    assert _mask_secret("abcdefghijklmnop").endswith("…")
    assert _mask_secret("abc") == "abc"
    assert _mask_secret("") == "(empty)"


# ---------- 命令构造 ----------

def test_grep_cmd_locate_small_files_only():
    service = _make_service()
    dirs = ["/logs/proj-a/app-a"]
    cmd = service._grep_cmd(dirs, ["abc"], max_files=20, timeout_sec=40,
                            list_mode=True, max_lines=0, context=0, scan_large=False)
    assert "-rlF" in cmd
    assert "-size -200M" in cmd
    assert ".log.2026" not in cmd.split("FILES=")[1].split(")")[0]  # Tier1 不含大分片查找


def test_grep_cmd_fetch_with_large_shards():
    service = _make_service()
    dirs = ["/logs/proj-a/app-a"]
    keys = service.build_grep_keys("abc.12.1700000000000")
    cmd = service._grep_cmd(dirs, keys, max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=50, context=0, scan_large=True)
    # 完整 tid 单条 grep（多键 -e 合并）
    assert '-e "abc.12.1700000000000"' in cmd
    # 大文件全量纳入（活跃主文件无日期后缀 + 当天分片，2026-11-04 修复漏扫活跃大文件）
    assert '-size +200M' in cmd
    # 联合键管道顺序：毫秒过滤在 head 之前
    lines = [seg for seg in cmd.splitlines() if "grep -E" in seg]
    assert lines and lines[0].index("grep -E") < lines[0].index("head")


# ---------- 关键字模式（独立探查页） ----------

def test_build_keyword_keys_basic():
    keys = ps.BackendLogProbeService.build_keyword_keys(["OutOfMemoryError", " 连接超时 "])
    assert keys == ["OutOfMemoryError", "连接超时"]


def test_build_keyword_keys_dedup_and_empty():
    keys = ps.BackendLogProbeService.build_keyword_keys(["err", "err", "", "  "])
    assert keys == ["err"]


def test_build_keyword_keys_too_many():
    with pytest.raises(ValueError, match="最多"):
        ps.BackendLogProbeService.build_keyword_keys([f"k{i}" for i in range(6)])


def test_build_keyword_keys_too_long():
    with pytest.raises(ValueError, match="长度超过"):
        ps.BackendLogProbeService.build_keyword_keys(["x" * 129])


def test_build_keyword_keys_empty_rejected():
    with pytest.raises(ValueError, match="不能为空"):
        ps.BackendLogProbeService.build_keyword_keys(["", " "])


def test_locate_with_keyword_keys_uses_plain_path():
    service = _make_service()
    keys = ps.BackendLogProbeService.build_keyword_keys(["OutOfMemoryError"])
    cmd = service._grep_cmd(["/logs/proj-a/app-a"], keys, max_files=20, timeout_sec=40,
                            list_mode=True, max_lines=0, context=0, scan_large=False)
    # 关键字作为固定串 -e 键参与合并 grep（plain 路径），无联合键管道
    assert '-e "OutOfMemoryError"' in cmd
    assert "grep -E" not in cmd  # 无毫秒窗二级过滤


# ---------- Pod 级并发执行 ----------

def test_run_pods_parallel_preserves_order_and_values():
    service = _make_service()
    pods = [_make_pod(i) for i in range(5)]
    # worker 返回 pod 在列表中的序号（通过 podIP 区分），验证结果按提交顺序聚合
    ip_map = {p.podIP: i for i, p in enumerate(pods)}
    results = service._run_pods_parallel(pods, lambda p: ip_map[p.podIP])
    assert results == [0, 1, 2, 3, 4]


def test_run_pods_parallel_isolates_failures():
    service = _make_service()
    pods = [_make_pod(i) for i in range(4)]

    def worker(pod):
        if pod.podIP == pods[2].podIP:
            raise RuntimeError("boom")
        return pod.podIP

    results = service._run_pods_parallel(pods, worker)
    assert results[0] == pods[0].podIP and results[1] == pods[1].podIP
    assert results[2] is None  # 失败槽位为 None，不影响其他 Pod
    assert results[3] == pods[3].podIP


def test_run_pods_parallel_empty():
    service = _make_service()
    assert service._run_pods_parallel([], lambda p: p) == []


def test_concurrency_default_is_three():
    """concurrency 默认 3（终端网关并发压力控制，真机验证 3 稳定）。"""
    assert ps.DEFAULT_CAPS["concurrency"] == 3


# ---------- 文件圈定（list-files / files 参数） ----------

def test_build_file_names_basic():
    """合法裸文件名去重保序通过。"""
    names = BackendLogProbeService.build_file_names(["app.log", " app.log ", "b.log"])
    assert names == ["app.log", "b.log"]


def test_build_file_names_rejects_path_and_injection():
    """路径分隔符/引号/管道等注入形态一律拒绝。"""
    for bad in ["../app.log", "a/b.log", "a\b.log", 'a".log', "a;b.log", "a|b.log", "a$b.log", "`id`.log"]:
        with pytest.raises(ValueError, match="文件名不合法|不支持的字符"):
            BackendLogProbeService.build_file_names([bad])


def test_build_file_names_empty_rejected():
    with pytest.raises(ValueError, match="文件选择列表为空"):
        BackendLogProbeService.build_file_names(["", "  "])


def test_build_file_names_too_many():
    with pytest.raises(ValueError, match="最多"):
        BackendLogProbeService.build_file_names([f"f{i}.log" for i in range(21)])


def test_grep_cmd_with_file_names_uses_explicit_scope():
    """files 非空时文件集合退化为 -name 显式匹配（不再按大小分级）。"""
    service = _make_service()
    dirs = ["/logs/proj-a/app-a/10.0.0.1:8080"]
    cmd = service._grep_cmd(dirs, ["kw"], max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=200, context=0,
                            scan_large=False, file_names=["app.log", "coupon.log"])
    # 显式文件名形态：-name 逐个 OR 合并，无 -size 分级
    assert '-name "app.log"' in cmd and '-name "coupon.log"' in cmd
    assert "-size" not in cmd.split("\n")[1]
    assert "grep -m 200 -nHF -e \"kw\"" in cmd


def test_locate_with_files_bypasses_cache():
    """文件圈定改变扫描范围，locate 必须绕开结果缓存。"""
    service = _make_service()
    cache = {}
    cached = {"action": "locate", "ok": True, "probedApps": [{"app": "app-a", "hitFiles": ["x"]}],
              "skippedApps": [], "pods": [], "totalLines": 0, "totalBytes": 0,
              "truncated": False, "cacheHit": False, "elapsedMs": 1, "error": ""}
    cache["999.1.1700000000000"] = cached
    result = service.locate("999.1.1700000000000", cache=cache, file_names=["app.log"])
    assert result.cacheHit is False  # 未走缓存


def test_list_files_caps_default():
    """listFilesMaxPerApp 默认上限存在。"""
    assert ps.DEFAULT_CAPS["listFilesMaxPerApp"] == 100
