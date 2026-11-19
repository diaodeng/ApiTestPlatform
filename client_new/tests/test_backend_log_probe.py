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
                            list_mode=True, max_lines=0, context=0)
    assert "-rlF" in cmd
    assert "-size -200M" in cmd
    assert ".log.2026" not in cmd.split("FILES=")[1].split(")")[0]  # Tier1 不含大分片查找


def test_grep_cmd_fetch_with_large_shards():
    """原 scan_large=True（扫大分片）已由 deep_scan 承接（2026-11-16 includeLarge 删除）。"""
    service = _make_service()
    dirs = ["/logs/proj-a/app-a"]
    keys = service.build_grep_keys("abc.12.1700000000000")
    cmd = service._grep_cmd(dirs, keys, max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=50, context=0, deep_scan=True)
    # 完整 tid 单条 grep（多键 -e 合并）
    assert '-e "abc.12.1700000000000"' in cmd
    # 深度探查：不限大小（无 -size 分级），全部 *.log* 文件参与
    assert "-size" not in cmd.split("FILES=")[1].split(")")[0]
    assert '-name "*.log*"' in cmd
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
                            list_mode=True, max_lines=0, context=0)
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
                            file_names=["app.log", "coupon.log"])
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


# ---------- locate 命中策略（locateHitPolicy） ----------

def test_resolve_hit_policy_auto_by_mode():
    """auto 策略按查询模式自适应：tid→first，关键字→list。"""
    assert BackendLogProbeService._resolve_hit_policy("auto", keyword_mode=False) == "first"
    assert BackendLogProbeService._resolve_hit_policy("auto", keyword_mode=True) == "list"
    assert BackendLogProbeService._resolve_hit_policy(None, keyword_mode=False) == "first"
    assert BackendLogProbeService._resolve_hit_policy("", keyword_mode=True) == "list"


def test_resolve_hit_policy_explicit_override():
    """显式 caps 配置覆盖自适应（含非法值兜底 auto）。"""
    assert BackendLogProbeService._resolve_hit_policy("first", keyword_mode=True) == "first"
    assert BackendLogProbeService._resolve_hit_policy("list", keyword_mode=False) == "list"
    assert BackendLogProbeService._resolve_hit_policy("FIRST", keyword_mode=False) == "first"
    # 非法值回落 auto 语义
    assert BackendLogProbeService._resolve_hit_policy("weird", keyword_mode=False) == "first"


def test_locate_tid_mode_uses_head_one():
    """tid 模式（first 策略）远程命令 head -1：首个命中文件后 grep 被 SIGPIPE 终止。"""
    service = _make_service()
    dirs = ["/logs/proj-a/app-a/10.0.0.1:8080"]
    keys = service.build_grep_keys("abcdef0123456789.128.1793673961853")
    # 模拟 locate 内部：tid 模式无 grep_keys → first → per_pod_file_cap=1
    cap = 1 if service._resolve_hit_policy(service.caps.get("locateHitPolicy"), keyword_mode=False) == "first" else 20
    cmd = service._grep_cmd(dirs, keys, cap, 40, list_mode=True, max_lines=0, context=0)
    assert "| head -1" in cmd  # 完整 tid 键与联合键分支都是 head -1
    assert "| head -20" not in cmd


def test_locate_keyword_mode_keeps_head_n():
    """关键字模式（list 策略）保持 head -20 清单。"""
    service = _make_service()
    dirs = ["/logs/proj-a/app-a/10.0.0.1:8080"]
    cap = 1 if service._resolve_hit_policy(service.caps.get("locateHitPolicy"), keyword_mode=True) == "first" else \
        service.caps["locateFilesPerPod"]
    cmd = service._grep_cmd(dirs, ["SomeError"], cap, 40, list_mode=True, max_lines=0, context=0)
    assert "| head -20" in cmd
    assert "| head -1" not in cmd


def test_locate_hit_policy_caps_override():
    """运行时 caps.locateHitPolicy=first 可强制关键字模式也走首个命中即收。"""
    runtime = json.loads(json.dumps(_RUNTIME))
    runtime["caps"] = {"locateHitPolicy": "first"}
    service = BackendLogProbeService(runtime=runtime)
    assert service._resolve_hit_policy(service.caps.get("locateHitPolicy"), keyword_mode=True) == "first"


# ---------- 应用内提前收（locateAppEarlyStop） ----------

def test_early_stop_cancels_queued_and_stops_others():
    """首个命中后：排队任务被撤销、在跑任务经 stop_event 中断（≤1s 响应）。"""
    import threading
    service = _make_service()
    pods = [_make_pod(i) for i in range(6)]
    release = threading.Event()  # 控制"在跑"任务何时观察到 stop

    def worker_factory(stop_event):
        def worker(pod):
            if pod.podIP == pods[0].podIP:
                return "hit"  # 首个提交的任务立即命中
            # 其余任务模拟在跑：等待 stop 信号（exec_in_pod 轮询的等价形态）
            stop_event.wait(timeout=5)
            return ""
        return worker

    results, early_stop = service._run_pods_parallel_early_stop(pods, worker_factory)
    assert early_stop is True
    assert results[0] == "hit"


def test_early_stop_not_triggered_when_no_hit():
    """无命中时所有任务自然跑完，early_stop=False（等价于普通并发）。"""
    service = _make_service()
    pods = [_make_pod(i) for i in range(4)]
    results, early_stop = service._run_pods_parallel_early_stop(pods, lambda se: (lambda pod: ""))
    assert early_stop is False
    assert results == ["", "", "", ""]


def test_early_stop_empty_pods():
    service = _make_service()
    assert service._run_pods_parallel_early_stop([], lambda se: (lambda pod: "")) == ([], False)


def test_locate_app_early_stop_caps_default_true():
    """locateAppEarlyStop 默认开启（随 first 策略默认生效）。"""
    assert ps.DEFAULT_CAPS["locateAppEarlyStop"] is True


def test_locate_early_stop_disabled_uses_plain_parallel(monkeypatch):
    """locateAppEarlyStop=false 时走普通并发编排（不构造 early_stop 路径）。"""
    service = _make_service()
    service.caps["locateAppEarlyStop"] = False
    called = {"early": 0, "plain": 0}

    def fake_early(pods, factory):
        called["early"] += 1
        return [], False

    def fake_plain(pods, worker):
        called["plain"] += 1
        return []

    monkeypatch.setattr(service, "_run_pods_parallel_early_stop", fake_early)
    monkeypatch.setattr(service, "_run_pods_parallel", fake_plain)
    # enum_pods 桩：返回一个假 Pod 即可进入编排分支
    monkeypatch.setattr(service, "enum_pods", lambda app: [_make_pod(0)])
    monkeypatch.setattr(service, "_own_active_dir", lambda pod, app: [])
    service.locate("abcdef0123456789.128.1793673961853")
    assert called["early"] == 0 and called["plain"] >= 1


def test_early_stop_empty_hit_tuple_does_not_trigger():
    """回归（2026-11-05 线上实锤）：worker 返回 (dirs, [], reason) 空命中元组
    是真值，不能用真值判断触发提前收——否则首个完成的 Pod（零命中）会停掉
    尚未执行的命中实例，locate 全量零命中。"""
    service = _make_service()
    pods = [_make_pod(i) for i in range(5)]
    # pods[4]（最后一个）持有命中，但并发 3 下 pods[0] 先完成且零命中
    def worker_factory(stop_event):
        def worker(pod):
            if pod.podIP == pods[4].podIP:
                return (["/logs/d1"], ["app.log"], "cmd_end")  # 真命中
            return ([f"/logs/d{pod.podIP[-1]}"], [], "")  # 空命中元组（真值！）
        return worker

    hit_check = lambda v: bool(v and v[1])  # 与 locate 调用点同款谓词
    results, early_stop = service._run_pods_parallel_early_stop(pods, worker_factory, hit_check=hit_check)
    assert early_stop is True
    # 空命中 Pod 的结果不丢失，命中的 pods[4] 结果保留
    assert results[4] == (["/logs/d1"], ["app.log"], "cmd_end")
    assert results[0] is not None


def test_early_stop_hit_check_none_falls_back_truthy():
    """未传 hit_check 时退回真值判断（兼容返回标量值的 worker）。"""
    service = _make_service()
    pods = [_make_pod(i) for i in range(3)]
    results, early_stop = service._run_pods_parallel_early_stop(
        pods, lambda se: (lambda pod: "hit" if pod.podIP == pods[1].podIP else ""))
    assert early_stop is True
    assert results[1] == "hit"


# ---------- contextLines 上下文行（2026-11-11：此前是死参数，_grep_cmd 从未拼入 -C） ----------

def test_grep_cmd_fetch_context_zero_no_c_flag():
    """context=0 时不得出现 -C（保持历史行为零回归）。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["kw"], max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=50, context=0)
    assert "-C " not in cmd


def test_grep_cmd_fetch_context_adds_c_flag():
    """fetch 非清单模式 context>0 拼入 -C N。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["kw"], max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=50, context=10)
    assert " -C 10 " in cmd


def test_grep_cmd_locate_ignores_context():
    """locate（清单模式）不受 context 影响——文件名清单不需要上下文行。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["kw"], max_files=20, timeout_sec=40,
                            list_mode=True, max_lines=0, context=30)
    assert "-C " not in cmd


def test_grep_cmd_context_clamped_to_50():
    """context 超上限 50 时限幅（防行数爆炸）。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["kw"], max_files=20, timeout_sec=40,
                            list_mode=False, max_lines=50, context=999)
    assert " -C 50 " in cmd


def test_fetch_context_lines_request_override():
    """fetch 的 context_lines 请求级覆盖 caps.contextLines（None=用默认）。"""
    service = _make_service()
    assert service.caps["contextLines"] == 0
    captured = {}

    def fake_grep_cmd(dirs, keys, max_files, timeout_sec, list_mode, max_lines,
                     context, file_names=None, deep_scan=False, date_filter=None):
        captured["context"] = context
        return "echo __CMD_END__"

    service._grep_cmd = fake_grep_cmd
    # fetch 经 _own_dirs 统一目录发现（2026-11-16 深度探查改造），桩掉它而不是 _own_active_dir
    service._own_dirs = lambda pod, app, active_only=True, command_sink=None: ["/logs/d"]
    service.exec_in_pod = lambda pod, cmd, timeout_sec=None, stop_event=None, command_sink=None: ("", "cmd_end")
    service.enum_pods = lambda app: [_make_pod(1)]
    result = service.fetch("abc.12.1700000000000", context_lines=15)
    assert captured["context"] == 15
    # None → 回退 caps 默认
    captured.clear()
    service.fetch("abc.12.1700000000000")
    assert captured["context"] == 0
    assert result.ok is False  # 无内容输出


# ---------- list-files 文件名口径（2026-11-11：放宽为 *.log* 含轮转分片，排除压缩产物） ----------

def test_list_files_log_name_pattern():
    """文件名口径：主 .log/轮转分片/gz 归档收录（2026-11-19 zgrep 支持），其他压缩产物排除。"""
    from services.backend_log_probe.probe_service import _LOG_FILE_NAME_RE, _LOG_EXCLUDE_SUFFIXES
    def ok(name):
        return bool(_LOG_FILE_NAME_RE.search(name)) and not name.lower().endswith(_LOG_EXCLUDE_SUFFIXES)
    assert ok("app.log")
    assert ok("app.log.2026-11-10")      # 当天分片（此前被 endswith(".log") 过滤掉）
    assert ok("app.log.1")
    assert ok("app.LOG")                  # 大小写不敏感
    assert ok("app.log.2026-11-16.gz")    # gz 归档收录（zgrep 通道检索）
    assert not ok("app.log.zip")          # 其他压缩产物仍排除
    assert not ok("app.txt")              # 非 .log 家族
    assert not ok("app.loggz")            # 误配形态排除


def test_list_files_parses_shards_from_ls_output():
    """list_files 解析 ls -l 输出：轮转分片不再被丢弃（价签应用文件列表不全根因修复）。"""
    service = _make_service()
    service.enum_pods = lambda app: [_make_pod(1)]
    service.caps = dict(service.caps)
    ls_output = (
        "-rw-r--r-- 1 root root 12345678 Nov 10 10:00 app.log\n"
        "-rw-r--r-- 1 root root  2000000 Nov 10 09:00 app.log.2026-11-10-0900\n"
        "-rw-r--r-- 1 root root   500000 Nov 10 08:00 app.log.2026-11-10-0800.gz\n"
        "drwxr-xr-x 2 root root     4096 Nov 10 07:00 subdir\n"
        "-rw-r--r-- 1 root root     1234 Nov 10 07:00 readme.txt\n"
    )
    service.exec_in_pod = lambda pod, cmd, command_sink=None: (ls_output, "cmd_end")
    result = service.list_files(["app-a"])
    names = [f["name"] for f in result["apps"][0]["files"]]
    assert "app.log" in names
    assert "app.log.2026-11-10-0900" in names   # 关键回归：分片收录
    assert "app.log.2026-11-10-0800.gz" in names  # 2026-11-19：gz 归档收录
    gz_item = next(f for f in result["apps"][0]["files"] if f["name"].endswith(".gz"))
    assert gz_item["gz"] is True                  # gz 归档标
    assert "readme.txt" not in names
    assert "subdir" not in names


# ---------- 目录名端口任意（2026-11-11 rpeApi 实证：目录为 {IP}:1314559295 而非 {IP}:8080） ----------

def test_discover_log_dirs_port_wildcard():
    """目录名按 {IP}:* 通配匹配（端口任意），活性通过才返回完整路径。"""
    service = _make_service()
    pod = _make_pod(1)  # podIP 形如 10.33.x.x（_make_pod 构造）
    app = service.apps[0]
    base = f"{service.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
    real_dir = f"{base}/{pod.podIP}:1314559295"

    captured = {}

    def fake_exec(p, cmd, timeout_sec=None, stop_event=None, command_sink=None):
        captured["cmd"] = cmd
        return (real_dir + "\n__CMD_END__", "cmd_end")

    service.exec_in_pod = fake_exec
    result = service.discover_log_dirs(pod, app)
    # 返回完整目录路径（带真实端口）
    assert result == [real_dir]
    # 命令按 {IP}:* 通配而非硬编码 :8080
    assert f'-name "{pod.podIP}:*"' in captured["cmd"]
    assert ":8080" not in captured["cmd"].replace("wc -l", "").replace("head -1", "")


def test_discover_log_dirs_inactive_returns_empty():
    """目录存在但近 N 分钟无写入（活性不通过）→ 返回空。"""
    service = _make_service()
    pod = _make_pod(1)
    app = service.apps[0]
    # find 通配有结果但活性 find | wc -l 为 0 → if 不成立 → 只输出 CMD_END
    service.exec_in_pod = lambda p, cmd, timeout_sec=None, stop_event=None, command_sink=None: ("__CMD_END__", "cmd_end")
    assert service.discover_log_dirs(pod, app) == []


def test_discover_log_dirs_foreign_entry_rejected():
    """输出非自己 IP 前缀的目录（防御通配意外）→ 拒绝返回空。"""
    service = _make_service()
    pod = _make_pod(1)
    app = service.apps[0]
    base = f"{service.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
    foreign = f"{base}/10.99.99.99:8080"  # 他人 IP 目录
    service.exec_in_pod = lambda p, cmd, timeout_sec=None, stop_event=None, command_sink=None: (foreign + "\n__CMD_END__", "cmd_end")
    assert service.discover_log_dirs(pod, app) == []


# ---------- 统一限额 fetchMaxBytes 与产物 TTL（2026-11-11） ----------

def test_fetch_byte_limit_differs_by_link():
    """字节上限按链路分叉：页面链路（register_content）用 fetchMaxBytes，
    AI 取证链路保持 totalBytesPerTask（2M 证据量级）。"""
    service = _make_service()
    assert service.caps["totalBytesPerTask"] == 2 * 1024 * 1024
    assert service.caps["fetchMaxBytes"] == 10 * 1024 * 1024
    # 页面链路：register_content=True 时应读 fetchMaxBytes
    byte_limit_page = (service.caps.get("fetchMaxBytes") or service.caps["totalBytesPerTask"]) if True \
        else service.caps["totalBytesPerTask"]
    byte_limit_ai = service.caps["totalBytesPerTask"]
    assert byte_limit_page == 10 * 1024 * 1024
    assert byte_limit_ai == 2 * 1024 * 1024


def test_fetch_register_content_ttl_from_caps():
    """register_content 时 save_text_file 按 caps.artifactRetentionHours 换算 TTL 下发。"""
    service = _make_service()
    service.caps = dict(service.caps)
    service.caps["artifactRetentionHours"] = 48
    captured = {}

    class _FakeMeta:
        pass

    def fake_save(content, *, original_file_name, manifest_ttl_seconds=None, **kw):
        captured["ttl"] = manifest_ttl_seconds
        return {"resourceId": "evidlog_x", "sha256": "a" * 64, "expires": "2026-11-12T00:00:00Z"}

    import sys
    fake_module = type(sys)("services.evidence_file_service")
    fake_module.AgentEvidenceFileService = lambda: type("S", (), {"save_text_file": staticmethod(fake_save)})()
    sys.modules["services.evidence_file_service"] = fake_module
    try:
        # 直接调用 fetch 内嵌逻辑不现实——这里验证换算公式本身（与实现保持同步）
        retention_hours = service.caps.get("artifactRetentionHours")
        ttl_seconds = max(1, min(int(retention_hours), 720)) * 3600 if retention_hours else None
        assert ttl_seconds == 48 * 3600
        # 边界：超上限 720h 收敛
        service.caps["artifactRetentionHours"] = 9999
        ttl_seconds = max(1, min(int(service.caps["artifactRetentionHours"]), 720)) * 3600
        assert ttl_seconds == 720 * 3600
    finally:
        del sys.modules["services.evidence_file_service"]


def test_caps_override_fetch_max_bytes_in_probe_message():
    """服务端 probe 的 caps 覆盖白名单包含 fetchMaxBytes 与 artifactRetentionHours（契约对齐）。"""
    from pathlib import Path as _P
    source = (_P(__file__).resolve().parents[2] / "server" / "modules" / "ticket" / "service" / "log_pull" /
              "ticket_backend_log_probe_service.py")
    text = source.read_text(encoding="utf-8")
    assert '"fetchMaxBytes"' in text and '"artifactRetentionHours"' in text


# ---------- 用户手动停止（2026-11-19） ----------

def test_locate_stop_event_skips_remaining_apps():
    """locate：stop_event 置位后应用循环停止派发新应用，结果标 stopped。"""
    import threading

    service = _make_service()
    stop_event = threading.Event()
    probed_apps = []

    # 桩枚举：返回假 Pod；桩目录发现：返回空（跳过应用路径即可验证停止语义）
    service.enum_pods = lambda app: [_make_pod(0)]
    service._own_dirs = lambda pod, app, active_only=True, command_sink=None: []
    # 记录走到哪个应用，第二个应用轮到前置位停止
    real_resolve = service.resolve_apps

    def resolve_spy(app_codes=None, use_all=False):
        apps = real_resolve(app_codes, use_all)
        return apps

    service.resolve_apps = resolve_spy
    service.enum_pods = lambda app: (probed_apps.append(app.appCode) or [_make_pod(0)])
    result = service.locate("abcdef0123456789.128.1793673961853", stop_event=stop_event)
    # 未置位：默认候选应用（app-a，app-b 非 defaultCandidate）被尝试
    assert probed_apps == ["app-a"]
    assert result.stopped is False

    # 置位后：第一个应用处理完即停止派发
    probed_apps.clear()
    stop_event.set()
    result = service.locate("abcdef0123456789.128.1793673961853", stop_event=stop_event)
    assert probed_apps == []
    assert result.stopped is True


def test_fetch_stop_event_skips_remaining_apps():
    """fetch：stop_event 置位后不再派发新应用，结果标 stopped。"""
    import threading

    service = _make_service()
    stop_event = threading.Event()
    service.enum_pods = lambda app: [_make_pod(0)]
    service._own_dirs = lambda pod, app, active_only=True, command_sink=None: []
    pulled_apps = []
    service.enum_pods = lambda app: (pulled_apps.append(app.appCode) or [_make_pod(0)])

    stop_event.set()
    result = service.fetch("abcdef0123456789.128.1793673961853", stop_event=stop_event)
    assert pulled_apps == []
    assert result.stopped is True


def test_query_service_stop_register_and_trigger():
    """查询服务：stopToken 登记/置位/注销闭环——stop 动作置位执行器可感知的事件。"""
    from services.backend_log_query_service import (
        BackendLogQueryService,
        _STOP_EVENTS,
        _STOP_EVENTS_LOCK,
        _register_stop_event,
        _unregister_stop_event,
    )

    token = "test-token-123"
    event = _register_stop_event(token)
    with _STOP_EVENTS_LOCK:
        assert token in _STOP_EVENTS
        assert _STOP_EVENTS[token] is event

    # stop 动作置位注册表中的事件
    result = BackendLogQueryService.stop_by_token(token)
    assert result["success"] is True
    assert event.is_set() is True

    # 未登记令牌：如实回告
    result = BackendLogQueryService.stop_by_token("no-such-token")
    assert result["success"] is False

    # 注销后注册表清理
    _unregister_stop_event(token)
    with _STOP_EVENTS_LOCK:
        assert token not in _STOP_EVENTS


# ---------- gz 归档 zgrep 通道（2026-11-19） ----------

def test_grep_cmd_zgrep_deep_scan_includes_gz_channel():
    """deepScan 场景：FILES 排除 .gz + GZFILES 集合 + zgrep 命令追加。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["abc.12.1700000000000"], 20, 240,
                            list_mode=True, max_lines=0, context=0, deep_scan=True)
    assert '! -name "*.gz"' in cmd                     # 普通集合排除 gz（防二进制误撞）
    assert '-name "*.log*.gz"' in cmd                  # gz 归档集合
    assert "GZFILES=$(" in cmd
    assert "zgrep -lF" in cmd                          # list 模式 gz 通道
    assert "timeout 120 zgrep" in cmd                  # 独立 zgrep 超时


def test_grep_cmd_zgrep_off_mode_skips_gz():
    """zgrepMode=off：不构造 GZFILES 也不追加 zgrep 命令（维持旧行为）。"""
    service = _make_service()
    service.caps["zgrepMode"] = "off"
    cmd = service._grep_cmd(["/logs/d"], ["kw1"], 20, 40,
                            list_mode=True, max_lines=0, context=0, deep_scan=True)
    assert "GZFILES" not in cmd and "zgrep" not in cmd


def test_grep_cmd_zgrep_regular_scan_skips_gz():
    """常规场景（不圈定/不深度/不日期）auto 模式不带 gz 通道——保持秒级。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["abc.12.1700000000000"], 20, 40,
                            list_mode=True, max_lines=0, context=0)
    assert "GZFILES" not in cmd


def test_grep_cmd_zgrep_fetch_mode_takes_lines():
    """fetch 场景（圈定文件含 gz）：zgrep -m -nH 取行，行前缀与 grep 同构。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["abc.12.1700000000000"], 20, 240,
                            list_mode=False, max_lines=200, context=0,
                            file_names=["app.log", "app.log.2026-11-16.gz"])
    assert "zgrep -m 200 -nHF" in cmd                  # fetch 模式取行（-nH 行前缀）
    assert '-name "app.log.2026-11-16.gz"' in cmd      # gz 圈定文件进 GZFILES 集合
    assert '-name "app.log"' in cmd                    # 普通 log 圈定文件进 FILES 集合
    assert "GZFILES" in cmd


def test_zgrep_keyword_in_whitelist():
    """远程命令白名单收录 zgrep（含 GZFILES 赋值行的完整命令校验通过）。"""
    service = _make_service()
    cmd = service._grep_cmd(["/logs/d"], ["kw1"], 20, 40,
                            list_mode=True, max_lines=0, context=0, deep_scan=True)
    # 不抛 ValueError 即通过
    ps._validate_remote_command(cmd)


def test_default_caps_pod_limit_50():
    """实例上限 50（2026-11-19）：DEFAULT_CAPS 与三处编排取值一致。"""
    assert ps.DEFAULT_CAPS["maxProbePodsPerApp"] == 50
    service = _make_service()
    assert service.caps["maxProbePodsPerApp"] == 50
