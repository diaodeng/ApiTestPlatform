"""后端应用日志探查执行器核心（backend_log_probe）。

职责（对应 wiki/features/ticket-backend-log-pull.md 设计）：
- 从运行时配置（环境变量 LOG_PROBE_RUNTIME 或本地 JSON 文件）加载端点/凭证/应用清单；
- 通过实例枚举接口查应用全部 Pod（blue/gray/green 分组）；
- 通过终端 WebSocket 在容器内执行只读命令（ls 定位日志目录 / grep 探测与拉取）；
- locate 产出"参与图谱"（app → pods/hitPods/files），fetch 拉取命中日志并落 evidence 目录。

开源合规硬约束：本模块代码零公司内容——端点、应用、目录、tid 正则全部来自运行时配置，
代码只实现通用"实例枚举 + 终端命令执行 + 日志探查"协议。

线程模型：同步实现体（socket/阻塞 IO），由上层服务用 asyncio.to_thread 包装，
禁止直接跑在 Agent 事件循环上（与 host_manage_service 同一约定）。
"""

from __future__ import annotations

import base64
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

# 运行时配置环境变量名（AI 分析任务链路由服务端经 workerEnv 注入）
RUNTIME_ENV_KEY = "LOG_PROBE_RUNTIME"

# 终端命令结束标记（服务端->客户端输出中识别）
CMD_END_MARK = "__CMD_END__"

# 日志文件名口径（与探查文件集合 find -name "*.log*" 一致）：
# 主 .log 文件与轮转分片（.log.2026-11-10 / .log.1 / .log-20261110 等），
# 排除 .gz 等压缩产物（grep 对压缩文件无实用检索价值）。
_LOG_FILE_NAME_RE = re.compile(r"\.log($|[.\-_])", re.IGNORECASE)
_LOG_EXCLUDE_SUFFIXES = (".zip", ".tar", ".bz2", ".xz", ".zst")
# gz 归档文件口径（2026-11-19 zgrep 支持）：仅认 *.log*.gz 归档形态
# （app.log.2026-11-16.gz / app.log.1.gz 等），不碰其他用途的 gz 文件。
# gz 走独立 zgrep 通道（解压检索），不与普通 log 的 grep 集合混扫。
_GZ_LOG_NAME_RE = re.compile(r"\.log[^/]*\.gz$", re.IGNORECASE)

# 默认能力上限（可被运行时配置 caps 覆盖）
DEFAULT_CAPS = {
    "locateFilesPerPod": 20,      # locate 每 Pod 最多列出的命中文件数
    "fetchLinesPerPod": 200,      # fetch 每 Pod 最多拉取的行数
    "contextLines": 0,            # fetch 命中行前后的上下文行数
    "totalBytesPerTask": 2 * 1024 * 1024,   # AI 取证链路单任务日志总字节上限（证据量级，勿调大）
    "fetchMaxBytes": 10 * 1024 * 1024,      # 页面拉取链路单任务产物上限（1M~100M，服务端配置下发）
    "podTimeoutSec": 30,          # 单 Pod 命令硬超时（秒）
    "idleTimeoutSec": 15,         # 终端输出空闲判定兜底（秒；仅 CMD_END 丢失时兜底）
    "concurrency": 3,             # Pod 级并行上限（终端 WebSocket 并发连接数，真机验证 3 稳定，可调 5）
    "podListTtlMinutes": 10,      # Pod 枚举结果缓存时长（分钟）
    "locateTimeoutSec": 40,       # locate 远程 grep 的 timeout 前缀秒数
    "smallFileMaxBytes": 209715200,  # Tier1 小文件阈值（200M）；大文件仅 fetch 追加当天分片
    "activeDirMinutes": 60,       # 活跃目录判定窗口（分钟）：目录内存在此窗口内写入的日志才算活跃
    "listFilesMaxPerApp": 100,    # list-files 每应用最多返回的文件条目数（同名跨实例聚合后）
    # locate 命中策略：first=每 Pod 首个命中文件即收（grep 被 SIGPIPE 提前终止，
    # tid 模式下"同一请求只落在一个实例"时列 19 个额外文件名无价值）；
    # list=每 Pod 列最多 locateFilesPerPod 个文件（关键字探索要看分布）；
    # auto=按查询模式自适应（tid→first，关键字→list）。可被运行时 caps 覆盖。
    "locateHitPolicy": "auto",
    # 应用内提前收（仅 first 策略生效）：首个实例命中后终止同应用其余实例
    # （排队撤销+在跑中断）。默认开；想确认同应用其他实例确实没有时关掉。
    "locateAppEarlyStop": True,
    # 深度探查（deepScan）远程 grep 超时秒数：全量文件（不限大小）单遍 grep 实测
    # 88G 目录 40-60s，2G 级分片 8-40s；给足余量避免大目录被半途掐断。
    "deepScanTimeoutSec": 240,
    # gz 归档扫描模式（2026-11-19 zgrep 支持）：auto=仅深度探查/显式圈定/按日期
    # 三个本就放宽超时链的场景附带 zgrep 扫描 *.log*.gz 归档（解压检索代价可接受）；
    # off=完全关闭（维持旧行为）；always=任何场景都附带（慎用，容器 CPU 开销大）。
    "zgrepMode": "auto",
    # gz 归档 zgrep 超时秒数（独立于 grep 超时）：gz 解压 2G 原文实测 8-40s，给足余量
    "zgrepTimeoutSec": 120,
    # 单应用最多探测的实例数（2026-11-19 12→50：部分应用实例数确实很多；
    # tid 模式 first 策略的应用内提前收是省时主力，50 实例通常只跑前几个）
    "maxProbePodsPerApp": 50,
}

# 允许在容器内执行的命令关键字（防御：配置被篡改时限制远程命令形态）
# zgrep（2026-11-19）：gz 归档解压检索，只读同 grep
_ALLOWED_REMOTE_KEYWORDS = (
    "grep", "zgrep", "ls", "find", "head", "tail", "timeout", "cd", "export", "echo", "basename", "wc", "du", "sort",
)


def _mask_secret(value: str | None, visible: int = 8) -> str:
    """凭证脱敏：仅保留前 visible 字符指纹，用于日志与异常信息。"""
    if not value:
        return "(empty)"
    return value[:visible] + "…" if len(value) > visible else value[:visible]


def _validate_remote_command(cmd: str) -> None:
    """远程命令白名单校验：必须只包含允许的只读探查命令。

    校验策略（防御配置注入写命令，同时容忍 grep 参数中的任意字符串）：
    - 先把引号串与反斜杠转义序列替换为占位符（它们是数据不是命令语法，
      避免 grep 模式里的 \\|、日期数字等被误判为管道/命令词）；
    - 再按管道/逻辑符/分号切片段，只校验每段"命令位置"的首词。
    """
    for raw_line in cmd.splitlines():
        line = raw_line.strip().rstrip(";")
        if not line or line.startswith("#"):
            continue
        # 1) 保护引号串（'...' 与 "..." 不跨行）与反斜杠转义序列
        masked = re.sub(r'"[^"\n]*"', '""', line)
        masked = re.sub(r"'[^'\n]*'", "''", masked)
        masked = re.sub(r"\\.", "XX", masked)
        # 2) 切片段并校验首词
        for seg in re.split(r"\|\||&&|[|;]", masked):
            seg = seg.strip()
            if not seg or seg.startswith("$") or seg.startswith("("):
                continue
            tokens = seg.split()
            if not tokens:
                continue
            first_word = tokens[0]
            # 变量赋值（D=xxx / FILES=$(...)）与 shell 结构词允许
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", first_word) or first_word in (
                "if", "then", "else", "elif", "fi", "for", "do", "done", "while",
                "read", "[", "[[", "test",
            ):
                continue
            base = os.path.basename(first_word.strip('"\''))
            if base not in _ALLOWED_REMOTE_KEYWORDS:
                raise ValueError(f"远程命令包含未白名单的关键字: {base}（仅允许只读探查命令）")


@dataclass
class AppConfig:
    """单个后端应用的枚举与日志目录参数（全部来自运行时配置，代码零具体值）。"""

    appCode: str
    sysCode: str
    rdmsCode: str
    domain: str
    projectCode: str = ""
    name: str = ""
    zone: str = "gz01"
    domainType: int = 1
    defaultCandidate: bool = False
    enabled: bool = True


@dataclass
class PodInfo:
    """枚举得到的单实例信息（构造终端 WS 连接所需字段）。"""

    group: str
    name: str
    podIP: str
    clusterCode: str
    namespace: str
    container: str


@dataclass
class CommandTrace:
    """单次终端命令执行轨迹（2026-11-17 命令可见性：随 ProbeResult.commands 回传，
    服务端落库、页面展示"到底是怎么查的"）。"""

    pod: str             # 实例标识（name@IP）；目录发现类命令在 Pod 语义外时为 "-"
    command: str         # 实际下发的 shell 命令全文（与 exec_in_pod 收到的完全一致）
    endReason: str = ""  # 执行结束原因（正常为空；stopped/idle_timeout/hard_timeout 等）


@dataclass
class ProbeResult:
    """locate/fetch 的统一结果（JSON 序列化后返回调用方/AI）。"""

    action: str
    ok: bool = False
    probedApps: list[dict] = field(default_factory=list)
    skippedApps: list[dict] = field(default_factory=list)
    pods: list[dict] = field(default_factory=list)
    # 本次执行实际下发的终端命令轨迹（2026-11-17）：按执行顺序追加，
    # locate/fetch 主 grep、假阳性二次确认、目录发现、list-files 都在其中
    commands: list[CommandTrace] = field(default_factory=list)
    totalLines: int = 0
    totalBytes: int = 0
    truncated: bool = False
    cacheHit: bool = False
    elapsedMs: int = 0
    error: str = ""
    # 用户手动停止标记（2026-11-19）：置位后应用循环不再派发新应用、在跑命令中断，
    # 返回的已是部分结果；随结果回传供前端提示"已停止"
    stopped: bool = False
    # 凭证失效标记（2026-11-19）：应用循环里实例枚举抛凭证类 NetworkError 时置位
    # （异常本身被循环捕获进 skippedApps，不外抛），随结果顶层回传，
    # Agent 服务端据此补 errorCode=CREDENTIAL_EXPIRED 让前端醒目提示
    credentialExpired: bool = False

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "ok": self.ok,
            "probedApps": self.probedApps,
            "skippedApps": self.skippedApps,
            "pods": self.pods,
            "commands": [
                {"pod": c.pod, "command": c.command, "endReason": c.endReason}
                for c in self.commands
            ],
            "totalLines": self.totalLines,
            "totalBytes": self.totalBytes,
            "truncated": self.truncated,
            "cacheHit": self.cacheHit,
            "elapsedMs": self.elapsedMs,
            "error": self.error,
            "credentialExpired": self.credentialExpired,
            "stopped": self.stopped,
        }


class BackendLogProbeConfigError(Exception):
    """配置缺失/非法（对应 CLI 退出码 3）。"""


class BackendLogProbeNetworkError(Exception):
    """网络/握手失败（对应 CLI 退出码 4）。

    :param credential_related: True=失败由凭证失效/未登录引起（实例枚举返回
        401/登录页等），上层据此置 errorCode=CREDENTIAL_EXPIRED 让前端醒目提示，
        而不是把原因埋进"跳过应用"折叠区。
    """

    def __init__(self, message: str, credential_related: bool = False):
        super().__init__(message)
        self.credential_related = credential_related


class BackendLogProbeService:
    """执行器核心：配置加载 → Pod 枚举 → 终端命令执行 → locate/fetch 编排。"""

    def __init__(self, runtime: dict[str, Any] | None = None):
        """
        :param runtime: 运行时配置 dict；None 时从环境变量/本地文件加载。
        """
        self.runtime = runtime if runtime is not None else self.load_runtime()
        endpoints = self.runtime.get("endpoints") or {}
        self.enum_base_url = (endpoints.get("enumBaseUrl") or "").rstrip("/")
        ws_base = (endpoints.get("terminalWsBaseUrl") or "")
        self.terminal_ws_host = ws_base.replace("wss://", "").replace("https://", "").rstrip("/")
        if not self.enum_base_url or not self.terminal_ws_host:
            raise BackendLogProbeConfigError("endpoints.enumBaseUrl / endpoints.terminalWsBaseUrl 未配置")
        cookie = (self.runtime.get("credential") or {}).get("cookie") or ""
        if not cookie:
            raise BackendLogProbeConfigError("credential.cookie 未配置（实例枚举需要完整登录 Cookie）")
        self.cookie = cookie
        self.enum_params = self.runtime.get("enumParams") or {}
        self.log_base = (self.runtime.get("logBase") or "/web/logs/app").rstrip("/")
        self.log_globs = self.runtime.get("logGlobs") or "*.log"
        self.tid_grep_mode = self.runtime.get("tidGrepMode") or "auto"
        self.tid_timestamp_window_ms = int(self.runtime.get("tidTimestampWindowMs") or 5000)
        caps = dict(DEFAULT_CAPS)
        caps.update(self.runtime.get("caps") or {})
        self.caps = caps
        self.apps = self._load_apps()
        # Pod 枚举缓存：{appCode: (时间戳, [PodInfo])}
        self._pod_cache: dict[str, tuple[float, list[PodInfo]]] = {}

    # ---------- 配置加载 ----------

    @classmethod
    def load_runtime(cls) -> dict[str, Any]:
        """运行时配置加载：优先环境变量 LOG_PROBE_RUNTIME（JSON），回退本地文件。"""
        raw = os.environ.get(RUNTIME_ENV_KEY, "").strip()
        if raw:
            try:
                return json.loads(raw)
            except json.JSONDecodeError as exc:
                raise BackendLogProbeConfigError(f"{RUNTIME_ENV_KEY} 环境变量不是合法 JSON: {exc}") from exc
        # 本地开发回退：模块目录旁 runtime.json（不提交 git，见 .gitignore 约定）
        local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime.json")
        if os.path.exists(local):
            with open(local, encoding="utf-8") as fh:
                return json.load(fh)
        raise BackendLogProbeConfigError(
            f"未找到运行时配置：请设置环境变量 {RUNTIME_ENV_KEY} 或提供 {local}"
        )

    def _load_apps(self) -> list[AppConfig]:
        apps_raw = self.runtime.get("apps") or []
        apps = []
        for item in apps_raw:
            if not item.get("enabled", True):
                continue
            apps.append(AppConfig(
                appCode=str(item.get("appCode") or ""),
                sysCode=str(item.get("sysCode") or ""),
                rdmsCode=str(item.get("rdmsCode") or item.get("appCode") or ""),
                domain=str(item.get("domain") or ""),
                projectCode=str(item.get("projectCode") or ""),
                name=str(item.get("name") or ""),
                zone=str(item.get("zone") or self.enum_params.get("zone") or "gz01"),
                domainType=int(item.get("domainType", 1)),
                defaultCandidate=bool(item.get("defaultCandidate", False)),
            ))
        if not apps:
            raise BackendLogProbeConfigError("apps 应用清单为空（运行时配置 apps 数组）")
        return apps

    def resolve_apps(self, app_codes: list[str] | None = None, use_all: bool = False) -> list[AppConfig]:
        """按显式列表解析应用；未指定时取 defaultCandidate 全集。"""
        if app_codes:
            by_code = {a.appCode: a for a in self.apps}
            unknown = [c for c in app_codes if c not in by_code]
            if unknown:
                raise BackendLogProbeConfigError(f"未注册的应用: {unknown}（可用: {sorted(by_code)}）")
            return [by_code[c] for c in app_codes]
        if use_all:
            return list(self.apps)
        defaults = [a for a in self.apps if a.defaultCandidate]
        return defaults or list(self.apps)

    # ---------- Pod 枚举 ----------

    def enum_pods(self, app: AppConfig) -> list[PodInfo]:
        """查询应用全部实例（分组来自 enumParams.groups，默认 blue/gray/green）。"""
        cached = self._pod_cache.get(app.appCode)
        ttl = self.caps["podListTtlMinutes"] * 60
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        groups = self.enum_params.get("groups") or ["blue", "gray", "green"]
        version_type = self.enum_params.get("versionType") or "RTA"
        pods: list[PodInfo] = []
        for group in groups:
            params = {
                "versionType": version_type,
                "app_code": app.appCode,
                "sys_code": app.sysCode,
                "rdms_code": app.rdmsCode,
                "domain": app.domain,
                "domain_type": str(app.domainType),
                "zone": app.zone,
                "group": group,
                "podIP": "",
                "phase": "",
                "env": "prod",
                "_t": str(int(time.time() * 1000)),
            }
            url = f"{self.enum_base_url}?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers={
                "Accept": "application/json",
                "Cookie": self.cookie,
                "Origin": f"https://{urllib.parse.urlparse(self.enum_base_url).netloc}",
                "User-Agent": "Mozilla/5.0",
            })
            try:
                with urllib.request.urlopen(req, timeout=20, context=ssl.create_default_context()) as resp:
                    data = json.loads(resp.read())
            except urllib.error.HTTPError as exc:
                # HTTP 401/403：登录态失效的强特征，标记为凭证类失败（前端醒目提示）
                credential_related = exc.code in (401, 403)
                logger.warning(
                    f"实例枚举失败 app={app.appCode} group={group}: HTTP {exc.code}（凭证类={credential_related}）"
                )
                raise BackendLogProbeNetworkError(
                    f"实例枚举请求失败 app={app.appCode} group={group}: HTTP {exc.code}"
                    f"（{'探查凭证已过期或无效，请到探查配置页刷新凭证；' if credential_related else ''}"
                    f"凭证 fingerprint={_mask_secret(self.cookie)}）",
                    credential_related=credential_related,
                ) from exc
            except Exception as exc:
                logger.warning(f"实例枚举失败 app={app.appCode} group={group}: {type(exc).__name__}")
                raise BackendLogProbeNetworkError(
                    f"实例枚举请求失败 app={app.appCode} group={group}: {exc}（凭证 fingerprint={_mask_secret(self.cookie)}）"
                ) from exc
            if str(data.get("flag")) not in ("20000", "200"):
                # 业务失败：msg 含未登录/登录过期等字样时也视为凭证类失败
                #（部分网关 302 到登录页后返回 200 + 登录提示文案）
                msg_text = str(data.get("msg") or "")
                credential_related = any(kw in msg_text for kw in ("未登录", "登录过期", "登录失效", "请重新登录", "token"))
                raise BackendLogProbeNetworkError(
                    f"实例枚举业务失败 app={app.appCode} group={group}: flag={data.get('flag')} msg={msg_text}"
                    + ("（探查凭证已过期或无效，请到探查配置页刷新凭证）" if credential_related else ""),
                    credential_related=credential_related,
                )
            for inst in (data.get("data") or {}).get("results") or []:
                container = ((inst.get("containers") or [{}])[0].get("name")
                             or (inst.get("labels") or {}).get("app") or "")
                pods.append(PodInfo(
                    group=group,
                    name=inst.get("name") or "",
                    podIP=inst.get("podIP") or "",
                    clusterCode=inst.get("clusterCode") or "",
                    namespace=inst.get("namespace") or "",
                    container=container,
                ))
        self._pod_cache[app.appCode] = (time.time(), pods)
        return pods

    # ---------- 终端 WS 执行 ----------

    def exec_in_pod(self, pod: PodInfo | None, shell_cmd: str, timeout_sec: int | None = None,
                    stop_event: threading.Event | None = None,
                    command_sink: list | None = None) -> tuple[str, str]:
        """在容器内执行 shell 命令，返回 (输出文本, 结束原因)。

        实现：RFC6455 最小客户端（文本帧），CMD_END 标记优先，空闲/硬超时兜底。
        同步阻塞实现，上层负责 to_thread 包装。
        :param timeout_sec: 覆盖 caps.podTimeoutSec 的本次连接硬超时（大文件 grep
            单遍 17-40s，30s 默认硬超时会掐断，大文件链路须放宽）。
        :param stop_event: 外部终止信号（应用内提前收：首个 Pod 命中后中断其余
            在跑任务）。读循环本就是 1 秒超时轮询，置位后立即关 socket 返回
            "stopped"；远端终端会话随连接关闭被服务端回收，与 idle/hard_timeout
            中断同一机制，无残留进程。
        :param command_sink: 命令轨迹收集列表（2026-11-17 命令可见性）：非 None 时
            本次执行的 (实例标识, 命令全文, 结束原因) 追加进去，随 ProbeResult.commands
            回传供页面展示"到底是怎么查的"。locate/fetch 编排层传入共享列表收集全部命令。
        """
        _validate_remote_command(shell_cmd)
        host = self.terminal_ws_host
        qs = "cmd=sh&cmd=-c&cmd=" + urllib.parse.quote(shell_cmd)
        path = (f"/api/cluster/{pod.clusterCode}/terminal?namespace={pod.namespace}"
                f"&pod={urllib.parse.quote(pod.name)}&container={urllib.parse.quote(pod.container)}&{qs}")
        timeout_s = timeout_sec or self.caps["podTimeoutSec"]
        idle_s = self.caps["idleTimeoutSec"]
        try:
            sock = socket.create_connection((host, 443), timeout=timeout_s)
        except Exception as exc:
            raise BackendLogProbeNetworkError(f"终端连接失败 pod={pod.name}: {exc}") from exc
        try:
            tls = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            key = base64.b64encode(os.urandom(16)).decode()
            tls.sendall((
                f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                f"Origin: https://{host}\r\n\r\n"
            ).encode())
            handshake = b""
            tls.settimeout(timeout_s)
            while b"\r\n\r\n" not in handshake:
                chunk = tls.recv(4096)
                if not chunk:
                    raise BackendLogProbeNetworkError(f"终端握手连接关闭 pod={pod.name}")
                handshake += chunk
            status = handshake.split(b"\r\n")[0].decode("utf-8", "replace")
            if " 101 " not in status:
                raise BackendLogProbeNetworkError(f"终端握手被拒 pod={pod.name}: {status}")
            buf = handshake.split(b"\r\n\r\n", 1)[1]
            deadline = time.time() + timeout_s
            last_data = time.time()
            reason = ""
            tls.settimeout(1.0)
            while True:
                if stop_event is not None and stop_event.is_set():
                    reason = "stopped"
                    break
                if CMD_END_MARK.encode() in buf:
                    reason = "cmd_end"
                    break
                if time.time() > deadline:
                    reason = "hard_timeout"
                    break
                if buf and time.time() - last_data > idle_s:
                    reason = "idle"
                    break
                try:
                    chunk = tls.recv(65536)
                    if not chunk:
                        reason = "closed"
                        break
                    buf += chunk
                    last_data = time.time()
                except TimeoutError:
                    # Python 3.10+: socket.timeout 是 TimeoutError 别名（ruff UP041）
                    continue
            output = self._strip_ws_frames(buf).split(CMD_END_MARK)[0]
            if command_sink is not None:
                pod_label = f"{pod.name}@{pod.podIP}" if pod is not None else "-"
                command_sink.append(CommandTrace(pod=pod_label, command=shell_cmd, endReason=reason))
            return output, reason
        finally:
            try:
                sock.close()
            except Exception:
                pass

    @staticmethod
    def _strip_ws_frames(raw: bytes) -> str:
        """解析服务端->客户端未掩码帧，拼接文本 payload（close 帧停止）。"""
        out: list[str] = []
        i, n = 0, len(raw)
        while i + 2 <= n:
            b0, b1 = raw[i], raw[i + 1]
            opcode = b0 & 0x0F
            masked = (b1 & 0x80) != 0
            ln = b1 & 0x7F
            i += 2
            if ln == 126:
                if i + 2 > n:
                    break
                ln = int.from_bytes(raw[i:i + 2], "big")
                i += 2
            elif ln == 127:
                if i + 8 > n:
                    break
                ln = int.from_bytes(raw[i:i + 8], "big")
                i += 8
            if masked:
                i += 4
            if i + ln > n:
                out.append(raw[i:].decode("utf-8", "replace"))
                break
            payload = raw[i:i + ln]
            i += ln
            if opcode in (0x1, 0x0, 0x2):
                out.append(payload.decode("utf-8", "replace"))
            elif opcode == 0x8:
                break
        return "".join(out)

    # ---------- 目录发现 ----------

    def discover_log_dirs(self, pod: PodInfo, app: AppConfig,
                          command_sink: list | None = None) -> list[str]:
        """定位该 Pod 视角下**属于自己 IP** 的活跃日志目录。

        实测依据（2026-11-04）：NFS 共享存储在不同 Pod 上的挂载视图**不一致**——
        同一 base 目录，.133 视角只见 5 个目录、.137 视角只见 1 个（只有自己）、
        .204 视角见 4 个，且互不重叠。因此"从首个 Pod 列全目录共享给所有 Pod"的
        旧策略会系统性漏掉大多数 Pod 的日志目录（用户在页面搜不到日志的直接根因）。
        修复：改为从**每个 Pod 自己**的视角检查自己 IP 的目录（等价 Pod 内 `log`
        命令行为），天然规避挂载视图差异；活性过滤（find -mmin）保留。

        目录名形态为 `{podIP}:{port}`（2026-11-11 rpeApi 实证端口非 8080 而是
        随机实例端口 1314559295），故按 `{podIP}:*` 通配匹配自己 IP 的目录，
        不再硬编码端口。
        :param command_sink: 命令轨迹收集列表（透传 exec_in_pod，见其 docstring）。
        """
        base = f"{self.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
        active_min = self.caps.get("activeDirMinutes", 60)
        own_prefix = pod.podIP
        own_glob = f"{own_prefix}:*"
        # 先 find 通配自己 IP 的目录（端口任意），再对命中的第一个目录判活性
        cmd = (
            "export LC_ALL=C\n"
            f'OWN_DIR=$(find "{base}" -maxdepth 1 -type d -name "{own_glob}" 2>/dev/null | head -1)\n'
            f'if [ -n "$OWN_DIR" ] && [ "$(find "$OWN_DIR" -maxdepth 1 -name "*.log*" '
            f'-mmin -{active_min} 2>/dev/null | wc -l)" -gt 0 ]; then echo "$OWN_DIR"; fi\n'
            f"echo {CMD_END_MARK}"
        )
        out, _ = self.exec_in_pod(pod, cmd, command_sink=command_sink)
        entries = [line.strip() for line in out.splitlines() if line.strip()]
        # 输出是完整目录路径（find 结果），校验前缀仍属自己 IP（防通配意外）
        for entry in entries:
            if entry.startswith(f"{base}/{own_prefix}:"):
                return [entry]
        return []

    # ---------- grep 键构造 ----------

    def build_grep_keys(self, tid_full: str) -> list[str]:
        """按 tidGrepMode 构造 grep 键序列。

        返回键统一为固定字符串（配合 grep -F），其中"第一段+毫秒窗"联合键用两级
        过滤表达：先按第一段 grep，再管道过滤毫秒前缀（见 _grep_cmd 的 chained 处理）。
        键格式约定：普通键=固定串；联合键=元组字符串 "primary\\x1ffilter"（\\x1f 分隔）。
        """
        parts = tid_full.split(".")
        if len(parts) != 3:
            raise ValueError(f"tid 必须是三段式（设备标识.span.毫秒）: {tid_full}")
        seg1, _span, ts = parts
        mode = self.tid_grep_mode
        if mode == "full":
            return [tid_full]
        if mode == "segment":
            return [seg1]
        # auto：完整 tid 精确 → 第一段 + 毫秒窗两级过滤（±windowMs，秒级前缀固定串）
        keys = [tid_full]
        try:
            ts13 = int(ts[:13])
        except ValueError:
            return keys
        low = (ts13 - self.tid_timestamp_window_ms) // 1000
        high = (ts13 + self.tid_timestamp_window_ms) // 1000
        # 联合键：第一段固定串 \x1f 毫秒前缀固定串（grep -F 两级管道）
        window = f"{low}|{high}" if low != high else str(low)
        keys.append(f"{seg1}\x1f{window}")
        return keys

    # ---------- 关键字模式（独立探查页：任意 tid/关键字检索，不依赖工单） ----------

    # 关键字单键长度上限（防超长串撑爆命令行；日志行级匹配无需长键）
    KEYWORD_MAX_LENGTH = 128
    # 关键字模式单次最多并查的键数（多关键字=OR 语义，由 -e 多键合并实现）
    KEYWORD_MAX_COUNT = 5

    @classmethod
    def build_keyword_keys(cls, keywords: list[str]) -> list[str]:
        """构造关键字模式的 grep 键（纯固定串，-e 多键 OR 合并，走 plain 键路径）。

        与 tid 模式的区别：无三段校验、无毫秒窗联合键、原样作为 grep -F 固定串。
        安全性：键经 _grep_cmd 的引号包裹 + _validate_remote_command 白名单校验
        （引号串先被占位符保护再切分，键内容不参与命令语法）。
        """
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in keywords or []:
            key = str(raw or "").strip()
            if not key:
                continue
            if len(key) > cls.KEYWORD_MAX_LENGTH:
                raise ValueError(f"关键字长度超过 {cls.KEYWORD_MAX_LENGTH} 字符上限: {key[:20]}…")
            if key not in seen:
                seen.add(key)
                cleaned.append(key)
        if not cleaned:
            raise ValueError("关键字不能为空")
        if len(cleaned) > cls.KEYWORD_MAX_COUNT:
            raise ValueError(f"关键字最多 {cls.KEYWORD_MAX_COUNT} 个: {cleaned}")
        return cleaned

    # ---------- locate / fetch ----------

    @classmethod
    def _resolve_hit_policy(cls, caps_value: str | None, keyword_mode: bool) -> str:
        """解析 locate 命中策略。

        :param caps_value: 运行时 caps.locateHitPolicy（first/list/auto/空）
        :param keyword_mode: 是否关键字模式
        :return: 生效策略 "first"（每 Pod 首个命中文件即收）或 "list"（列满 locateFilesPerPod）
        """
        policy = str(caps_value or "auto").strip().lower()
        if policy in ("first", "list"):
            return policy
        # auto（含非法值兜底）：tid 模式同一请求只落在一个实例，首个命中文件已足够
        # 证明"该应用参与"；关键字模式可能命中多文件，保留清单供用户看分布/圈定。
        return "list" if keyword_mode else "first"

    # 显式文件名约束：防通配符/路径分隔符/引号注入 find -name 参数
    FILE_NAME_MAX_LENGTH = 128
    FILE_NAME_MAX_COUNT = 20
    # 文件名仅允许安全字符（日志文件名形态：字母数字 . - _）；通配符由 find -name 自身语义处理不了注入
    _FILE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

    @classmethod
    def build_file_names(cls, files: list[str]) -> list[str]:
        """校验并归一化用户选择的文件名（裸文件名，不含目录）。

        - 去重保序、剔空白；
        - 拒绝路径分隔符与引号/反引号/$（防注入 find 参数）；
        - 上限 FILE_NAME_MAX_COUNT 个（防止命令行爆炸，页面下拉本身也限流）。
        """
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in files or []:
            name = str(raw or "").strip()
            if not name:
                continue
            if "/" in name or "\\" in name or any(c in name for c in "\"'`$;|&"):
                raise ValueError(f"文件名不合法（须为不含路径的裸文件名）: {name[:60]}")
            if len(name) > cls.FILE_NAME_MAX_LENGTH:
                raise ValueError(f"文件名长度超过 {cls.FILE_NAME_MAX_LENGTH} 字符上限: {name[:20]}…")
            if not cls._FILE_NAME_PATTERN.match(name):
                raise ValueError(f"文件名包含不支持的字符（仅允许字母数字._-开头为字母数字）: {name[:60]}")
            if name not in seen:
                seen.add(name)
                cleaned.append(name)
        if not cleaned:
            raise ValueError("文件选择列表为空")
        if len(cleaned) > cls.FILE_NAME_MAX_COUNT:
            raise ValueError(f"选择的文件最多 {cls.FILE_NAME_MAX_COUNT} 个: {len(cleaned)}")
        return cleaned

    def _build_file_scope_expr(self, dirs: list[str],
                               file_names: list[str] | None = None,
                               deep_scan: bool = False,
                               date_filter: str | None = None,
                               gz_scope: bool = False) -> str:
        """构造文件集合表达式（分级扫描的性能护栏）。

        实测依据（2026-11-03）：单目录 138 文件 88G，其中 >200M 大文件约 8 个占 95% 体积，
        全量 grep 物理 40-60s；限 <200M 小文件后 93-692ms。因此：
        - Tier1（默认）：find -size -{smallMaxBytes} 取小文件集合，秒级；
        - file_names 非空：退化为显式文件名列表（用户在页面圈定范围），不再按大小分级——
          用户显式选择即视为知情，超时链由调用方按圈定文件放宽（2026-11-16 起
          includeLarge 已删除，显式圈定即自动放宽，无独立开关）。
        - deep_scan=true（2026-11-16 深度探查）：历史 tid 场景——文件**不限大小**且目录
          **不限活性窗口**（dirs 由调用方传全量目录而非活跃目录），全部 *.log* 文件参与
          grep；分钟级耗时由 deepScanTimeoutSec 护栏。
        - date_filter（2026-11-16 按日期拉取）：非空时对文件集合按文件名含日期串过滤
          （兼容 2026-11-16/2026_11_16/20261116 三种形态）；等于 Agent 本机今天时反向
          过滤——只保留文件名**不含**日期串的文件（今天日志在活跃主文件，无日期后缀）。
        - gz_scope（2026-11-19 zgrep 支持）：True=构造 gz 归档集合（*.log*.gz）；
          False=构造普通 log 集合并显式排除 .gz（防 grep 对压缩内容二进制误撞）。
          两套集合由调用方分别拼入 grep / zgrep 两条命令通道。
        返回 shell 表达式（$FILES/$GZFILES 就绪的形式，调用方拼入 grep 参数位）。
        """
        # 日期过滤管道段（2026-11-16）：文件名含日期串三形态 OR 合并；今天=反向（不含日期）
        date_pipe = ""
        if date_filter:
            digits = date_filter.replace("-", "")
            date_re = f"{date_filter}|{date_filter.replace('-', '_')}|{digits}"
            if digits == time.strftime("%Y%m%d"):
                # 选了今天：今天的日志在无日期后缀的活跃主文件里，反向过滤
                #（gz 归档都带历史日期，反向过滤天然不会命中今天的归档，口径一致）
                date_pipe = f' | grep -vE "{date_re}"'
            else:
                date_pipe = f' | grep -E "{date_re}"'
        dir_args = " ".join(f'"{d}"' for d in dirs[:6])
        if gz_scope:
            # gz 归档集合：仅 *.log*.gz 形态（归档口径见 _GZ_LOG_NAME_RE）；
            # gz 文件本身都是历史轮转产物，无"小文件分级"概念，不限大小。
            # 圈定模式：gz 圈定文件按 -name 显式匹配（同普通 log 圈定语义）。
            if file_names:
                gz_names = [n for n in file_names if n.lower().endswith(".gz")]
                if not gz_names:
                    return "true"
                name_args = " -o ".join(f'-name "{n}"' for n in gz_names[:20])
                return f'find {dir_args} -maxdepth 1 \\( {name_args} \\) 2>/dev/null{date_pipe} | head -80'
            return f'find {dir_args} -maxdepth 1 -name "*.log*.gz" 2>/dev/null{date_pipe} | head -100'
        # 显式文件名优先：按名匹配（-name 模式来自 list-files 清单，去掉了目录前缀，
        # 同名文件在多实例目录下都会命中——多实例日志聚合语义）。
        # gz 结尾的圈定文件不进普通 log 集合（它们走 gz_scope 集合）。
        if file_names:
            log_names = [n for n in file_names if not n.lower().endswith(".gz")]
            if not log_names:
                return "true"
            dir_args = " ".join(f'"{d}"' for d in dirs[:6])
            name_args = " -o ".join(f'-name "{n}"' for n in log_names[:20])
            return f'find {dir_args} -maxdepth 1 \\( {name_args} \\) 2>/dev/null{date_pipe} | head -80'
        if deep_scan:
            # 深度探查：不限大小，全部日志文件；显式排除 .gz 压缩产物
            #（gz 归档由 gz_scope 集合单独走 zgrep 通道——grep 对压缩内容只会二进制乱撞）
            return (f'find {dir_args} -maxdepth 1 -name "*.log*" ! -name "*.gz" '
                    f'2>/dev/null{date_pipe} | head -200')
        max_bytes = self.caps.get("smallFileMaxBytes", 200 * 1024 * 1024)
        mb = max_bytes // (1024 * 1024)
        expr = (f'find {dir_args} -maxdepth 1 -name "*.log*" ! -name "*.gz" '
                f'-size -{mb}M 2>/dev/null{date_pipe} | head -60')
        return expr

    def _zgrep_enabled(self, deep_scan: bool, file_names: list[str] | None = None,
                       date_filter: str | None = None) -> bool:
        """gz 归档 zgrep 通道开关判定（caps.zgrepMode，2026-11-19）。

        - off：关闭；
        - always：任何场景都附带；
        - auto（默认）：仅深度探查/显式圈定（圈定可能是归档文件）/按日期三个
          本就放宽超时链的场景附带——常规活跃小文件扫描保持秒级不受影响。
        圈定文件全是普通 log（无 .gz）时不启用（没东西可扫）。
        """
        mode = str(self.caps.get("zgrepMode", "auto") or "auto").lower()
        if mode == "off":
            return False
        if mode == "always":
            return True
        if file_names and not any(n.lower().endswith(".gz") for n in file_names):
            return False
        return bool(deep_scan or file_names or date_filter)

    def _grep_cmd(self, dirs: list[str], keys: list[str], max_files: int, timeout_sec: int,
                  list_mode: bool, max_lines: int, context: int,
                  file_names: list[str] | None = None, deep_scan: bool = False,
                  date_filter: str | None = None) -> str:
        """构造多目录 grep 命令（只读白名单命令拼接 + 分级文件集合）。

        keys 元素两种形态（build_grep_keys 约定）：
        - 固定串：作为 -e 键参与合并 grep；
        - "primary\\x1ffilter"：第一段 + 毫秒窗两级过滤（无法合并进 -F 多键，单独一条）。
        file_names 非空时文件集合退化为显式文件名匹配（用户圈定范围）。
        context>0 时非清单模式加 -C 上下文行（fetch 专用；-m 限的是匹配行数，
        上下文行不计入，head 上限相应放宽避免截断）。
        性能依据（2026-11-03 实测）：小文件(<200M)集合 grep 秒级；大分片 2.1G 单文件 8-12s，
        逐文件 -m 提前终止，命中行越靠前越快。
        gz 归档通道（2026-11-19）：_zgrep_enabled 判定开启时，追加第二条 zgrep 命令
        扫 *.log*.gz 归档集合（独立 zgrepTimeoutSec 超时）；行前缀 文件名:行号: 与
        grep 输出同构，前端零改动。
        """
        lines = ["export LC_ALL=C"]
        files_expr = self._build_file_scope_expr(dirs, file_names, deep_scan, date_filter)
        lines.append(f"FILES=$({files_expr})")
        # gz 归档集合与 zgrep 超时（独立通道；未启用时不构造 GZFILES 变量省终端往返）
        zgrep_sec = 0
        gz_enabled = self._zgrep_enabled(deep_scan, file_names, date_filter)
        if gz_enabled:
            gz_expr = self._build_file_scope_expr(dirs, file_names, deep_scan, date_filter,
                                                  gz_scope=True)
            lines.append(f"GZFILES=$({gz_expr})")
            zgrep_sec = max(5, min(int(self.caps.get("zgrepTimeoutSec", 120)), 600))
        head = f"| head -{max_files}" if list_mode else f"| head -{max_lines}"
        # 上下文行护栏：仅 fetch（非清单模式）生效，上限 50 防止行数爆炸
        ctx = max(0, min(int(context or 0), 50)) if not list_mode else 0
        ctx_flag = f" -C {ctx}" if ctx > 0 else ""

        # 1) 固定串键合并为一次 grep（-e 多键），只扫一遍文件集合
        plain_keys = [k for k in keys if "\x1f" not in k]
        if plain_keys:
            e_args = " ".join(f'-e "{k}"' for k in plain_keys)
            flags = "-rlF" if list_mode else f"-m {max_lines} -nHF"
            lines.append(f'timeout {timeout_sec} grep {flags}{ctx_flag} {e_args} $FILES 2>/dev/null {head}')
            # gz 归档通道：zgrep 同键合并扫 GZFILES（list_mode 用 -l 列命中归档，
            # fetch 用 -m -nH 取行，行前缀与 grep 同构）；zgrep 无 -r（集合已由 find 展开）
            if gz_enabled:
                zflags = "-lF" if list_mode else f"-m {max_lines} -nHF"
                lines.append(
                    f'timeout {zgrep_sec} zgrep {zflags}{ctx_flag} {e_args} $GZFILES 2>/dev/null {head}'
                )

        # 2) 联合键（第一段+毫秒窗）：第一段 grep 管道过滤毫秒前缀。
        # 管道顺序必须是"过滤在 head 之前"：head 先满会吃掉未过滤的行，
        # 同设备的其他请求行会把 -m 名额耗尽，毫秒窗过滤后输出恒空。
        # ⚠️ context 加在一级 grep 上；二级 -E 毫秒窗过滤会把上下文行吃掉，
        # 所以联合键模式下上下文行仅当窗口前缀恰好兼容时保留（取舍：保过滤正确性优先）。
        for key in keys:
            if "\x1f" not in key:
                continue
            primary, window = key.split("\x1f", 1)
            alt = window.replace("|", "\\|")
            flags = "-rlF" if list_mode else f"-m {max_lines} -nHF"
            line = f'timeout {timeout_sec} grep {flags}{ctx_flag} "{primary}" $FILES 2>/dev/null'
            if not list_mode:
                line += f' | grep -E "{alt}"'
            line += head
            lines.append(line)
            # gz 归档通道（联合键）：zgrep 一级固定串 + grep -E 毫秒窗二级过滤，同构管道
            if gz_enabled:
                if list_mode:
                    zline = f'timeout {zgrep_sec} zgrep -lF "{primary}" $GZFILES 2>/dev/null'
                else:
                    zline = (f'timeout {zgrep_sec} zgrep -F "{primary}" $GZFILES 2>/dev/null'
                            f' | grep -E "{alt}"')
                zline += head
                lines.append(zline)

        lines.append(f"echo {CMD_END_MARK}")
        return "\n".join(lines)

    def _own_active_dir(self, pod: PodInfo, app: AppConfig,
                        command_sink: list | None = None) -> list[str]:
        """从 Pod 自身视角确认自己 IP 的活跃日志目录（挂载视图差异的根治路径）。

        返回 [目录] 或 []（目录不存在或活性窗口内无写入）。
        :param command_sink: 命令轨迹收集列表（透传 exec_in_pod，见其 docstring）。
        """
        try:
            return self.discover_log_dirs(pod, app, command_sink=command_sink)
        except BackendLogProbeNetworkError:
            # 单 Pod 终端失败不阻断应用级探查（其他 Pod 可正常探测）
            return []

    def _own_dirs(self, pod: PodInfo, app: AppConfig, active_only: bool = True,
                  command_sink: list | None = None) -> list[str]:
        """从 Pod 自身视角列出自己 IP 的日志目录（挂载视图差异统一入口）。

        :param active_only: True=仅活性窗口内有写入的目录（常规探查）；
            False=不限活性（deepScan 深度探查历史 tid，目录可能多天无写入）。
        :param command_sink: 命令轨迹收集列表（透传 exec_in_pod，见其 docstring）。
        """
        base = f"{self.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
        own_glob = f"{pod.podIP}:*"
        if active_only:
            try:
                return self.discover_log_dirs(pod, app, command_sink=command_sink)
            except BackendLogProbeNetworkError:
                # 单 Pod 终端失败不阻断应用级探查（其他 Pod 可正常探测）
                return []
        # 全量目录（不限活性）：find 通配自己 IP 的目录，逐个回显
        cmd = (
            "export LC_ALL=C\n"
            f'find "{base}" -maxdepth 1 -type d -name "{own_glob}" 2>/dev/null\n'
            f"echo {CMD_END_MARK}"
        )
        try:
            out, _ = self.exec_in_pod(pod, cmd, command_sink=command_sink)
        except BackendLogProbeNetworkError:
            return []
        entries = [line.strip() for line in out.splitlines() if line.strip()]
        # 校验前缀仍属自己 IP（防通配意外），取第一个目录（单实例单目录形态）
        for entry in entries:
            if entry.startswith(f"{base}/{pod.podIP}:"):
                return [entry]
        return []

    def _run_pods_parallel(self, pods: list[PodInfo], worker):
        """Pod 级并发执行（caps.concurrency 线程池，保持提交顺序聚合结果）。

        :param worker: callable(pod) -> T（各 Pod 独立、无共享状态；内部自行吞掉
            单 Pod 异常返回失败形态，本方法只兜底防御性捕获）
        :return: 按 pods 提交顺序排列的结果列表（失败 Pod 的槽位为 None）
        """
        if not pods:
            return []
        max_workers = max(1, min(int(self.caps.get("concurrency", 3)), len(pods)))
        results: list[Any] = [None] * len(pods)
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {pool.submit(worker, pod): i for i, pod in enumerate(pods)}
            for future in as_completed(future_map):
                idx = future_map[future]
                try:
                    results[idx] = future.result()
                except Exception as exc:  # pragma: no cover - worker 已吞异常，防御兜底
                    logger.warning(f"Pod 探测任务异常 pod={pods[idx].name}: {type(exc).__name__}: {exc}")
                    results[idx] = None
        return results

    def _run_pods_parallel_early_stop(self, pods: list[PodInfo], worker_factory,
                                      hit_check=None):
        """Pod 级并发执行 + 应用内提前收（locateHitPolicy=first 的 tid 场景专用）。

        语义：任一 Pod 返回**命中**结果即视为"该应用已确认参与"——tid 只落在一个
        实例，其余实例的结果（大概率全量空扫）无价值，立即终止：
        - 未开跑任务：future.cancel()（线程池排队任务直接撤销）；
        - 在跑任务：worker_factory 创建 worker 时绑定的 stop_event 被置位，
          exec_in_pod 读循环轮询到后关 socket 返回（≤1s 延迟）。

        ⚠️ 命中判定必须用 hit_check 显式谓词，不能用返回值真值判断——worker 返回
        元组 (dirs, files, reason)，空命中元组也是真值，会导致首个完成的 Pod
        （哪怕零命中）误触发提前收（2026-11-05 线上实锤：tid 所在实例还没轮到
        执行就被停，locate 全量零命中）。

        :param worker_factory: callable(stop_event) -> worker(pod) -> T；
            每个应用调用一次，worker 闭包内须响应 stop_event（exec_in_pod 透传）。
        :param hit_check: callable(value) -> bool 命中判定谓词；None 时退回真值判断
            （仅适合 worker 返回非容器/非元形态值的场景）。
        :return: (results, early_stop)——results 同 _run_pods_parallel 保序（未完成
            任务槽位 None）；early_stop=True 表示发生了提前收。
        """
        if not pods:
            return [], False
        if hit_check is None:
            hit_check = bool
        max_workers = max(1, min(int(self.caps.get("concurrency", 3)), len(pods)))
        results: list[Any] = [None] * len(pods)
        early_stop = False
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_map = {}
            stop_event = threading.Event()
            worker = worker_factory(stop_event)
            for i, pod in enumerate(pods):
                future_map[pool.submit(worker, pod)] = i
            for future in as_completed(future_map):
                idx = future_map[future]
                try:
                    value = future.result()
                except Exception as exc:  # pragma: no cover - worker 已吞异常，防御兜底
                    logger.warning(f"Pod 探测任务异常 pod={pods[idx].name}: {type(exc).__name__}: {exc}")
                    results[idx] = None
                    continue
                results[idx] = value
                # 首个命中：确认应用参与，终止其余任务（含排队与在跑）
                if not early_stop and hit_check(value):
                    early_stop = True
                    stop_event.set()
                    cancelled = sum(1 for f in future_map if f is not future and f.cancel())
                    remaining = sum(1 for f in future_map if f is not future and not f.cancel()
                                    and not f.done())
                    if cancelled or remaining:
                        logger.info(
                            f"应用内提前收：首个实例已命中，取消排队任务 {cancelled} 个、"
                            f"中断在跑任务 {remaining} 个"
                        )
        return results, early_stop

    def _probe_app_dirs(self, app: AppConfig) -> tuple[list[PodInfo], list[str], list[str]]:
        """兼容保留：枚举 Pod + 从首个 Pod 视角发现目录（旧调用方逐步迁移）。

        ⚠️ 实测共享存储挂载视图不一致，locate/fetch 已改为逐 Pod 发现（_own_active_dir），
        本方法仅供 list-apps 等只关心"有没有日志目录"的轻量链路使用。
        """
        pods = self.enum_pods(app)
        if not pods:
            return pods, [], [f"app={app.appCode} 无存活实例"]
        errors: list[str] = []
        try:
            dirs = self.discover_log_dirs(pods[0], app)
        except BackendLogProbeNetworkError as exc:
            return pods, [], [str(exc)]
        if not dirs:
            base = f"{self.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
            errors.append(f"app={app.appCode} 未发现活跃日志目录（base={base}，窗口内无写入）")
        return pods, dirs, errors

    def locate(self, tid_full: str, app_codes: list[str] | None = None,
               use_all: bool = False, cache: dict | None = None,
               grep_keys: list[str] | None = None,
               file_names: list[str] | None = None,
               deep_scan: bool = False,
               pod_ips: list[str] | None = None,
               date_filter: str | None = None,
               stop_event: threading.Event | None = None) -> ProbeResult:
        """参与图谱探测：全候选应用逐个 grep -rl，不提前退出。

        :param tid_full: 三段式 tid（与 grep_keys 二选一；同时给定时 grep_keys 优先）
        :param grep_keys: 关键字模式键（build_keyword_keys 产物，纯固定串 OR 合并）
        :param file_names: 用户圈定的文件名列表（裸文件名；空=默认分级文件集合）
        :param deep_scan: 深度探查（2026-11-16）：文件不限大小、目录不限活性窗口，
            全量 *.log* 参与 grep——专供历史 tid（如 3 天前的日志躺在已不活跃的
            大文件里，常规圈定永远扫不到）；耗时分钟级，超时链由 deepScanTimeoutSec 放宽。
        :param pod_ips: 实例 IP 白名单（2026-11-16）：locate 结果回传 dirs 含命中实例，
            从探测结果行发起拉取时按此收窄范围，只扫已确认参与该 tid 的实例。
        :param date_filter: 日期过滤（2026-11-16）：只扫文件名含该日期的文件
            （2026-11-16/2026_11_16/20261116 三形态；等于 Agent 本机今天时反向——
            只扫无日期后缀的活跃主文件）。
        :param stop_event: 外部停止信号（2026-11-19 用户手动停止）：置位后应用循环
            停止派发新应用、exec_in_pod 中断在跑命令（≤1s），返回已完成的真实结果
            （真实中断非断连——远端终端会话随连接关闭被回收，Pod 内无残留进程）。
        """
        t0 = time.time()
        result = ProbeResult(action="locate")
        # 缓存键：关键字模式用键串（同 tid 互不冲突）；文件圈定/deepScan/IP 圈定改变扫描
        # 范围，必须绕开缓存（同键不同范围命中结果不可复用）
        cache_key = ";".join(sorted(grep_keys)) if grep_keys else tid_full
        if file_names or deep_scan or pod_ips or date_filter:
            cache_key = None
        if cache is not None and cache_key and cache_key in cache:
            cached = cache[cache_key]
            cached["cacheHit"] = True
            return ProbeResult(**{k: v for k, v in cached.items() if k in ProbeResult.__dataclass_fields__})
        keys_ere = self.build_keyword_keys(grep_keys) if grep_keys else self.build_grep_keys(tid_full)
        selected_files = self.build_file_names(file_names) if file_names else None
        # 命中策略（2026-11-05）：tid 模式同一请求只落在一个实例，每 Pod 首个命中文件
        # 即可证明"该应用参与"——grep 管道 head -1 会在首个文件名输出后被 SIGPIPE
        # 提前终止，省掉继续扫其余文件找第 2~20 个文件名的时间；关键字模式保留清单
        # （用户要看命中分布、从清单圈定文件）。caps.locateHitPolicy 可强制覆盖。
        hit_policy = self._resolve_hit_policy(self.caps.get("locateHitPolicy"), keyword_mode=bool(grep_keys))
        per_pod_file_cap = 1 if hit_policy == "first" else self.caps["locateFilesPerPod"]
        # 应用内提前收（2026-11-05）：first 策略下首个实例命中即确认"该应用参与"，
        # 其余实例（大概率全量空扫）立即终止——排队任务撤销、在跑任务经 stop_event
        # 中断（exec_in_pod 读循环 ≤1s 响应）。caps.locateAppEarlyStop 可关闭
        #（排查需求：想确认同应用其他实例确实没有时关掉）。
        app_early_stop = hit_policy == "first" and bool(self.caps.get("locateAppEarlyStop", True))
        # IP 白名单归一化（2026-11-16）：去空白剔空保序；合法形态在 Server 端已校验，
        # 这里只做集合过滤，非白名单 IP 的 Pod 直接不枚举任务
        ip_filter = {str(ip).strip() for ip in (pod_ips or []) if str(ip).strip()} or None
        # 远程 grep 超时：deepScan 放宽（全量文件单遍 40-60s+，40s 默认会掐断）
        grep_sec = self.caps["locateTimeoutSec"] if not deep_scan else \
            max(self.caps["locateTimeoutSec"], int(self.caps.get("deepScanTimeoutSec", 240)))
        # gz 归档通道（2026-11-19）：启用时 grep 超时无关（zgrep 有独立 timeout 前缀），
        # 但连接硬超时（podTimeoutSec 兜底）需容纳两通道串行——locate 编排默认 30s
        # 硬超时在深度探查已放宽，这里仅对 zgrep 场景再放宽
        zgrep_on_locate = self._zgrep_enabled(deep_scan, selected_files, date_filter)
        for app in self.resolve_apps(app_codes, use_all):
            # 用户手动停止（2026-11-19）：置位后不再派发新应用，已收结果直接返回
            if stop_event is not None and stop_event.is_set():
                result.stopped = True
                logger.info(f"locate 用户停止：剩余应用不再派发（已探到 {len(result.probedApps)} 个应用）")
                break
            try:
                pods = self.enum_pods(app)
                if not pods:
                    result.skippedApps.append({"app": app.appCode, "reason": "无存活实例"})
                    continue
                # IP 白名单过滤（2026-11-16）：locate 确认参与实例后，拉取链路只扫这些实例
                if ip_filter:
                    pods = [p for p in pods if p.podIP in ip_filter]
                    if not pods:
                        result.skippedApps.append({
                            "app": app.appCode,
                            "reason": f"IP 白名单内无存活实例（podIps={sorted(ip_filter)}）",
                        })
                        continue
                # 挂载视图差异（2026-11-04 实测）：每个 Pod 只能看到部分目录——
                # 必须逐 Pod 在其自身视角 grep 自己 IP 的目录，单 Pod 扫全目录会漏。
                # Pod 间任务独立，走线程池并发（caps.concurrency，默认 3）。
                probe_pods = pods[: self.caps["maxProbePodsPerApp"]]

                def _make_worker(local_stop):
                    # 应用内提前收事件与用户手动停止事件合并（2026-11-19）：任一置位
                    # 即中断在跑命令。联合事件由后台 watch 线程驱动——local_stop 置位
                    # 或用户 stop_event 置位时联动 set；watch 线程随 _joint 置位退出，
                    # exec_in_pod 读循环 1s 轮询 wait()，中断延迟 ≤1s。
                    if stop_event is not None:
                        _joint = threading.Event()

                        def _joint_watcher():
                            while not _joint.is_set():
                                if local_stop.wait(0.5) or stop_event.is_set():
                                    _joint.set()
                                    return
                        threading.Thread(target=_joint_watcher, daemon=True).start()
                        worker_stop = _joint
                    else:
                        worker_stop = local_stop

                    def _locate_pod(pod: PodInfo) -> tuple[list[str], list[str], str]:
                        dirs = self._own_dirs(pod, app, active_only=not deep_scan,
                                              command_sink=result.commands)
                        if not dirs:
                            return [], [], ""
                        cmd = self._grep_cmd(dirs, keys_ere, per_pod_file_cap,
                                             grep_sec, list_mode=True,
                                             max_lines=0, context=0,
                                             file_names=selected_files, deep_scan=deep_scan,
                                             date_filter=date_filter)
                        out, reason = self.exec_in_pod(pod, cmd, stop_event=worker_stop,
                                                       timeout_sec=(max(grep_sec, int(self.caps.get("zgrepTimeoutSec", 120))) + 30)
                                                       if zgrep_on_locate else None,
                                                       command_sink=result.commands)
                        # 相对路径前缀 "./" 剥离（removeprefix 不伤绝对路径开头的 /，
                        # 旧 lstrip("./") 会把绝对路径的 / 一并剥掉导致前端展示残缺）
                        files = [line.strip().removeprefix("./") for line in out.splitlines()
                                 if line.strip() and ".log" in line]
                        # 假阳性二次确认（2026-11-16 线上实锤）：tid 模式联合键（第一段+
                        # 毫秒窗）在 list_mode 丢弃毫秒窗过滤，第一段撞车会把"同设备其他
                        # 请求"的文件误报为命中。对每个候选文件补一次完整 tid 精确 grep，
                        # 确认为空的文件丢弃（关键字模式无联合键不受影响，跳过确认）。
                        if files and grep_keys is None:
                            confirmed: list[str] = []
                            # 确认命令限 20 个文件防命令行爆炸（first 策略每 Pod 至多 1 个）
                            file_args = " ".join(f'"{f}"' for f in files[:20])
                            # gz 归档文件用 zgrep 确认（grep 对压缩内容无效会误杀真实命中）：
                            # 按扩展名分派 grep/zgrep，同一循环覆盖两类文件
                            confirm_cmd = (
                                "export LC_ALL=C\n"
                                f'for f in {file_args}; do '
                                f'case "$f" in '
                                f'*.gz) timeout {min(int(self.caps.get("zgrepTimeoutSec", 120)), 60)} zgrep -qF "{tid_full}" "$f" 2>/dev/null ;; '
                                f'*) timeout {min(grep_sec, 60)} grep -qF "{tid_full}" "$f" 2>/dev/null ;; '
                                f'esac '
                                f"&& echo \"$f\"; done\n"
                                f"echo {CMD_END_MARK}"
                            )
                            cout, _ = self.exec_in_pod(pod, confirm_cmd, stop_event=worker_stop,
                                                       command_sink=result.commands)
                            confirmed_set = {line.strip() for line in cout.splitlines()
                                             if line.strip() and ".log" in line}
                            # 保留通过完整 tid 确认的文件（保序）；全部被否=该 Pod 无真实命中
                            files = [f for f in files if f in confirmed_set]
                        return dirs, files, reason
                    return _locate_pod

                hit_files: list[str] = []
                seen_dirs: list[str] = []
                reason = ""
                early_stop = False
                if app_early_stop:
                    # 显式命中谓词：files 非空才算命中——(dirs, [], "stopped") 等
                    # 空命中元组不能触发提前收（否则会停掉尚未执行的命中实例）
                    pod_results, early_stop = self._run_pods_parallel_early_stop(
                        probe_pods, _make_worker, hit_check=lambda v: bool(v and v[1]))
                else:
                    pod_results = self._run_pods_parallel(probe_pods, _make_worker(threading.Event()))
                for pod_item in pod_results:
                    if pod_item is None:
                        continue
                    dirs, files, pod_reason = pod_item
                    if pod_reason:
                        reason = pod_reason
                    if dirs:
                        seen_dirs.extend(dirs)
                        hit_files.extend(files)
                if not seen_dirs:
                    base = f"{self.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
                    result.skippedApps.append({
                        "app": app.appCode,
                        "reason": f"全部 {len(pods)} 实例均未发现自己 IP 的活跃日志目录（base={base}）",
                    })
                    continue
                # 去重保序（first 策略下每 Pod 最多 1 个文件，聚合后即"命中实例数"上限）
                dedup_files = list(dict.fromkeys(hit_files))
                result.probedApps.append({
                    "app": app.appCode, "name": app.name, "pods": len(pods),
                    "hitFiles": dedup_files[:per_pod_file_cap],
                    "hitPolicy": hit_policy,
                    "earlyStop": early_stop,
                    "dirs": list(dict.fromkeys(seen_dirs)),
                    "endReason": reason,
                })
            except (BackendLogProbeConfigError, BackendLogProbeNetworkError, ValueError) as exc:
                # 凭证类失败标记到结果顶层（异常不外抛，仍按跳过应用记录明细），
                # Agent 服务端据此补 errorCode=CREDENTIAL_EXPIRED 供前端醒目提示
                if isinstance(exc, BackendLogProbeNetworkError) and getattr(exc, "credential_related", False):
                    result.credentialExpired = True
                result.skippedApps.append({"app": app.appCode, "reason": str(exc)})
        result.ok = any(a.get("hitFiles") for a in result.probedApps)
        # 用户停止标记随结果回传（前端提示"已停止，结果为部分结果"）
        if stop_event is not None and stop_event.is_set():
            result.stopped = True
        result.elapsedMs = int((time.time() - t0) * 1000)
        if cache is not None and cache_key:
            cache[cache_key] = result.to_dict()
        return result

    def fetch(self, tid_full: str, app_codes: list[str] | None = None,
              evidence_dir: str | None = None, max_lines: int | None = None,
              grep_keys: list[str] | None = None,
              file_names: list[str] | None = None,
              register_content: bool = False,
              context_lines: int | None = None,
              deep_scan: bool = False,
              pod_ips: list[str] | None = None,
              date_filter: str | None = None,
              stop_event: threading.Event | None = None) -> ProbeResult:
        """拉取命中日志（行数上限 caps 控制）。

        :param tid_full: 三段式 tid（与 grep_keys 二选一；同时给定时 grep_keys 优先）
        :param grep_keys: 关键字模式键（build_keyword_keys 产物）
        :param file_names: 用户圈定的文件名列表（裸文件名；按 -name 匹配不看大小，
            圈定文件含大分片时自动放宽超时链）
        :param register_content: 是否把产物登记为 Agent 受控资源（页面查看链路：
            pods 行回传 resourceId/sha256/expires，服务端凭此走 file_read 取回正文；
            AI 取证链路走 evidence_dir 落盘，不需要本开关）
        :param context_lines: 命中行前后上下文行数（None 用 caps.contextLines 默认；
            页面请求可覆盖，执行器内再限幅 0-50）。
        :param deep_scan: 深度探查（2026-11-16）：文件不限大小、目录不限活性窗口，
            全量 *.log* 参与 grep——专供历史 tid；耗时分钟级。
        :param pod_ips: 实例 IP 白名单（2026-11-16）：从探测结果行发起拉取时收窄
            实例范围，只拉已确认参与该 tid 的实例（避免全实例重扫一遍）。
        :param date_filter: 日期过滤（2026-11-16）：只扫文件名含该日期的文件
            （三形态兼容；等于 Agent 本机今天时反向——只扫无日期后缀的活跃主文件）。
        """
        t0 = time.time()
        result = ProbeResult(action="fetch")
        per_pod_lines = min(max_lines or self.caps["fetchLinesPerPod"], 1000)
        if grep_keys:
            keys_ere = self.build_keyword_keys(grep_keys)
            # 落盘文件名：多关键字取首键摘要（安全字符约束同 tid）
            id_label = re.sub(r"[^A-Za-z0-9._-]", "_", grep_keys[0])[:40] or "kw"
        else:
            keys_ere = self.build_grep_keys(tid_full)
            id_label = re.sub(r"[^A-Za-z0-9._-]", "_", tid_full)[:60]
        selected_files = self.build_file_names(file_names) if file_names else None
        ip_filter = {str(ip).strip() for ip in (pod_ips or []) if str(ip).strip()} or None
        # 超时链放宽条件（2026-11-16 includeLarge 删除）：深度探查（全量文件）或
        # 显式圈定文件（圈定的可能是任意大小的大分片）都自动放宽，无独立开关
        wide_timeout = deep_scan or bool(selected_files)
        # gz 归档通道（2026-11-19）：启用时连接硬超时纳入 zgrep 时长
        #（grep + zgrep 两通道串行执行，总时长是两者之和）
        zgrep_on = self._zgrep_enabled(deep_scan, selected_files, date_filter)
        zgrep_sec_fetch = max(5, min(int(self.caps.get("zgrepTimeoutSec", 120)), 600)) if zgrep_on else 0
        for app in self.resolve_apps(app_codes):
            # 用户手动停止（2026-11-19）：置位后不再派发新应用，已拉内容直接返回
            if stop_event is not None and stop_event.is_set():
                result.stopped = True
                logger.info(f"fetch 用户停止：剩余应用不再派发（已拉 {result.totalLines} 行）")
                break
            try:
                pods = self.enum_pods(app)
                if not pods:
                    result.skippedApps.append({"app": app.appCode, "reason": "无存活实例"})
                    continue
                # IP 白名单过滤（2026-11-16）：只拉已确认参与该 tid 的实例
                if ip_filter:
                    pods = [p for p in pods if p.podIP in ip_filter]
                    if not pods:
                        result.skippedApps.append({
                            "app": app.appCode,
                            "reason": f"IP 白名单内无存活实例（podIps={sorted(ip_filter)}）",
                        })
                        continue
                # 挂载视图差异：逐 Pod 在其自身视角 grep 自己 IP 的目录（同 locate）。
                # 联合键（第一段+毫秒窗）在大分片上是全文件扫，代价过高：
                # 放宽超时链时仅 plain 键（完整 tid）参与大文件扫描。
                # Pod 间任务独立，走线程池并发（caps.concurrency，默认 3）。
                plain_only_keys = [k for k in keys_ere if "\x1f" not in k] if wide_timeout else keys_ere
                grep_sec = self.caps["locateTimeoutSec"]
                if wide_timeout:
                    # 大文件链路：联合键在大分片上是全文件扫，只保留完整 tid 精确键；
                    # grep 超时对齐 deepScan 放宽（全量文件单遍 40-60s+）
                    grep_sec = max(grep_sec, int(self.caps.get("deepScanTimeoutSec", 240)))
                # 连接硬超时同步放宽（1.8G 单遍 grep 实测 17s+，30s 默认会掐断）
                exec_sec = self.caps["podTimeoutSec"]
                if wide_timeout:
                    exec_sec = max(exec_sec, grep_sec + 30)
                    # gz 归档通道串行追加 zgrep 时长（两通道共用一次 exec_in_pod 连接）
                    if zgrep_sec_fetch:
                        exec_sec = max(exec_sec, grep_sec + zgrep_sec_fetch + 30)
                probe_pods = pods[: self.caps["maxProbePodsPerApp"]]

                def _fetch_pod(pod: PodInfo) -> tuple[str, str]:
                    dirs = self._own_dirs(pod, app, active_only=not deep_scan,
                                          command_sink=result.commands)
                    if not dirs:
                        return "", ""
                    # 上下文行数：请求级覆盖 > caps 默认（_grep_cmd 内限幅 0-50）
                    ctx = self.caps["contextLines"] if context_lines is None else context_lines
                    cmd = self._grep_cmd(dirs, plain_only_keys, self.caps["locateFilesPerPod"],
                                         grep_sec, list_mode=False,
                                         max_lines=per_pod_lines, context=ctx,
                                         file_names=selected_files,
                                         deep_scan=deep_scan, date_filter=date_filter)
                    out, reason = self.exec_in_pod(pod, cmd, timeout_sec=exec_sec,
                                                   stop_event=stop_event,
                                                   command_sink=result.commands)
                    return out.rstrip(), reason

                content_parts: list[str] = []
                reason = ""
                for out, pod_reason in self._run_pods_parallel(probe_pods, _fetch_pod):
                    if pod_reason:
                        reason = pod_reason
                    if out:
                        content_parts.append(out)
                content = "\n".join(content_parts)
                # 行数/字节统计与 evidence 落盘解耦（旧实现仅在落盘分支累加，
                # 页面无 evidence 目录时 ok 恒 False、显示"无命中内容"）
                if content:
                    n_lines = content.count("\n") + 1
                    n_bytes = len(content.encode("utf-8"))
                    result.totalLines += n_lines
                    result.totalBytes += n_bytes
                    # 字节上限按链路分叉（2026-11-11 统一限额收编）：
                    # 页面查看链路（register_content）用 fetchMaxBytes（默认 10M，服务端配置下发）；
                    # AI 取证链路保持 totalBytesPerTask（2M 证据量级，AI 只需少量证据行）
                    byte_limit = (self.caps.get("fetchMaxBytes") or self.caps["totalBytesPerTask"]) \
                        if register_content else self.caps["totalBytesPerTask"]
                    if result.totalBytes > byte_limit:
                        result.truncated = True
                if content and evidence_dir:
                    app_dir = os.path.join(evidence_dir, app.appCode)
                    os.makedirs(app_dir, exist_ok=True)
                    file_path = os.path.join(app_dir, f"tid-{id_label}.log")
                    with open(file_path, "w", encoding="utf-8") as fh:
                        fh.write(content + "\n")
                    rel = os.path.relpath(file_path, os.path.dirname(evidence_dir))
                    result.pods.append({
                        "app": app.appCode, "lines": content.count("\n") + 1,
                        "bytes": len(content.encode("utf-8")), "endReason": reason,
                        "contentFile": rel,
                    })
                elif content:
                    result.pods.append({"app": app.appCode, "lines": content.count("\n") + 1,
                                        "bytes": len(content.encode("utf-8")), "endReason": reason})
                # 页面查看链路：产物登记为 Agent 受控资源（manifest + resources/{id}），
                # 服务端/前端凭 resourceId+sha256 走 file_read 取回正文。登记失败只
                # 记日志不阻断 fetch 结果（页面仍显示行数，只是无"查看"入口）。
                if content and register_content:
                    try:
                        from services.evidence_file_service import AgentEvidenceFileService

                        # 产物存活时长：caps.artifactRetentionHours（服务端配置下发，小时），
                        # 未传用组件默认 24h；范围护栏 1~720h（30 天）
                        retention_hours = self.caps.get("artifactRetentionHours")
                        ttl_seconds = None
                        if retention_hours:
                            ttl_seconds = max(1, min(int(retention_hours), 720)) * 3600
                        meta = AgentEvidenceFileService().save_text_file(
                            content.encode("utf-8"),
                            original_file_name=f"{app.appCode}-{id_label}.log",
                            manifest_ttl_seconds=ttl_seconds,
                        ) if ttl_seconds else AgentEvidenceFileService().save_text_file(
                            content.encode("utf-8"),
                            original_file_name=f"{app.appCode}-{id_label}.log",
                        )
                        if result.pods:
                            result.pods[-1]["resourceId"] = meta["resourceId"]
                            result.pods[-1]["sha256"] = meta["sha256"]
                            result.pods[-1]["expires"] = meta["expires"]
                    except Exception as exc:  # pragma: no cover - 登记失败旁路
                        logger.warning(f"探查产物资源登记失败（忽略，页面无查看入口）: app={app.appCode}, error={exc}")
            except (BackendLogProbeConfigError, BackendLogProbeNetworkError, ValueError) as exc:
                # 凭证类失败标记到结果顶层（同 locate，前端醒目提示凭证过期）
                if isinstance(exc, BackendLogProbeNetworkError) and getattr(exc, "credential_related", False):
                    result.credentialExpired = True
                result.skippedApps.append({"app": app.appCode, "reason": str(exc)})
        result.ok = result.totalLines > 0
        # 用户停止标记随结果回传（前端提示"已停止，结果为部分结果"）
        if stop_event is not None and stop_event.is_set():
            result.stopped = True
        result.elapsedMs = int((time.time() - t0) * 1000)
        return result

    # ---------- list-files ----------

    def list_files(self, app_codes: list[str] | None = None,
                   use_all: bool = False) -> dict:
        """列出候选应用各自视角下的日志文件清单（页面文件选择下拉数据源）。

        聚合语义（用户决策 2026-11-05）：同应用多实例下**同名文件去重合并**，
        不按 IP 展示——用户只知道要搜哪个文件名，不知道（也不需要知道）该文件
        在哪个 IP 上；fetch 时按文件名 -name 匹配会自然覆盖持有该文件的全部实例。
        大小取该文件名跨实例的**最大值**（活跃主文件在各实例体积可能不同，
        取最大值更能提示"这是个大文件"）。
        """
        t0 = time.time()
        apps_out: list[dict] = []
        skipped: list[dict] = []
        commands: list[CommandTrace] = []  # 命令轨迹（2026-11-17）：list-files 的 ls 命令也回传
        for app in self.resolve_apps(app_codes, use_all):
            try:
                pods = self.enum_pods(app)
                if not pods:
                    skipped.append({"app": app.appCode, "reason": "无存活实例"})
                    continue
                probe_pods = pods[: self.caps["maxProbePodsPerApp"]]
                active_min = self.caps.get("activeDirMinutes", 60)

                def _list_pod(pod: PodInfo) -> list[tuple[str, int, str]]:
                    # 只列自己 IP 的活跃目录（挂载视图差异根治路径，同 locate/fetch）；
                    # 目录名端口任意（2026-11-11 rpeApi 实证非 8080），按 {IP}:* 通配
                    own_prefix = pod.podIP
                    base = f"{self.log_base}/{app.projectCode or app.sysCode}/{app.appCode}"
                    # find 通配自己 IP 的目录取第一个，活性通过后 ls -l 该目录；
                    # --time-style=long-iso 输出"2026-11-16 10:00:00"（GNU ls，解析可靠），
                    # busybox 等不支持该参数时 ls 报错退出，回退普通 ls -l 英文月份格式
                    cmd = (
                        "export LC_ALL=C\n"
                        f'OWN_DIR=$(find "{base}" -maxdepth 1 -type d '
                        f'-name "{own_prefix}:*" 2>/dev/null | head -1)\n'
                        f'if [ -n "$OWN_DIR" ] && [ "$(find "$OWN_DIR" -maxdepth 1 -name "*.log*" '
                        f'-mmin -{active_min} 2>/dev/null | wc -l)" -gt 0 ]; then '
                        f'ls -l --time-style=long-iso "$OWN_DIR" 2>/dev/null '
                        f'|| ls -l "$OWN_DIR" 2>/dev/null; fi\n'
                        f"echo {CMD_END_MARK}"
                    )
                    out, _ = self.exec_in_pod(pod, cmd, command_sink=commands)
                    entries: list[tuple[str, int, str]] = []
                    for line in out.splitlines():
                        # long-iso 形如：-rw-r--r-- 1 root root 12345678 2026-11-16 10:00 app.log
                        # 英文月份形如：-rw-r--r-- 1 root root 12345678 Nov  5 10:00 app.log
                        parts = line.split()
                        if len(parts) < 8:
                            continue
                        if not parts[0].startswith("-"):
                            continue
                        # 口径与探查文件集合一致：主 .log 文件、轮转分片（app.log.2026-11-10 /
                        # app.log.1 等）与 gz 归档（app.log.2026-11-16.gz，2026-11-19 起
                        # zgrep 通道可检索）都要列出；仍排除 .zip/.tar 等其他压缩产物。
                        name = parts[-1]
                        if not _LOG_FILE_NAME_RE.search(name):
                            continue
                        if name.lower().endswith(_LOG_EXCLUDE_SUFFIXES):
                            continue
                        try:
                            size = int(parts[4])
                        except ValueError:
                            continue
                        # 修改时间：long-iso 格式（第5/6列=日期+时间）优先；
                        # 英文月份格式（Nov  5 10:00）拼为 "Nov 5 10:00" 原样展示
                        mtime = ""
                        if len(parts) >= 8 and len(parts[-3]) == 10 and parts[-3][4] == "-":
                            mtime = f"{parts[-3]} {parts[-2]}"
                        elif len(parts) >= 8:
                            mtime = f"{parts[-4]} {parts[-3]} {parts[-2]}"
                        entries.append((name, size, mtime))
                    return entries

                merged: dict[str, tuple[int, str]] = {}
                for entries in self._run_pods_parallel(probe_pods, _list_pod):
                    if not entries:
                        continue
                    for name, size, mtime in entries:
                        # 同名跨实例去重合并，大小取最大值（时间取首个非空，跨实例差异无意义）
                        if name not in merged or size > merged[name][0]:
                            merged[name] = (size, mtime or merged.get(name, (0, ""))[1])
                files = [
                    {"name": n, "sizeBytes": s, "mtime": m,
                     "large": s > self.caps.get("smallFileMaxBytes", 200 * 1024 * 1024),
                     # gz 归档标（2026-11-19）：前端打"压"标签；大小是压缩包体积，
                     # 解压后内容更大，zgrep 检索耗时独立于普通 log 的超时链
                     "gz": bool(_GZ_LOG_NAME_RE.search(n))}
                    for n, (s, m) in sorted(merged.items(), key=lambda kv: (-kv[1][0], kv[0]))
                ][: self.caps.get("listFilesMaxPerApp", 100)]
                apps_out.append({"app": app.appCode, "name": app.name, "files": files})
            except (BackendLogProbeConfigError, BackendLogProbeNetworkError, ValueError) as exc:
                skipped.append({"app": app.appCode, "reason": str(exc)})
        return {
            "success": any(a.get("files") for a in apps_out),
            "apps": apps_out,
            "skippedApps": skipped,
            "commands": [{"pod": c.pod, "command": c.command, "endReason": c.endReason} for c in commands],
            "elapsedMs": int((time.time() - t0) * 1000),
        }

    # ---------- list-apps ----------

    def list_apps(self) -> list[dict]:
        """应用清单（供 AI 决策与前端下拉）。"""
        return [{
            "appCode": a.appCode, "name": a.name, "sysCode": a.sysCode,
            "projectCode": a.projectCode, "domain": a.domain,
            "defaultCandidate": a.defaultCandidate,
        } for a in self.apps]
