"""Agent 侧 Host 管理服务。

职责：
- 接收服务端下发的 hosts 管理命令（requestType=8）：list=返回本机 hosts 原始文本，
  apply=按增量合并语义把服务端配置写入本机 hosts 文件；
- WebSocket 连接建立后主动拉取服务端 bootstrap 条目并本机应用（增量恢复）。

重要约束：合并语义与 server/module_admin/service/host_manage_file_service.py 完全
镜像（只增不改不删、冲突只提示、托管区标记、原子写+备份、停用即注释）。两边代码
各自独立部署无法共享包，修改任一侧的解析/合并逻辑时必须同步修改另一侧，否则会出现
服务端状态口径与 Agent 实际文件不一致。

所有文件 IO 均通过 asyncio.to_thread 包装，避免阻塞 Agent 的事件循环（Qt UI 主线程）。
"""

from __future__ import annotations

import asyncio
import ctypes
import errno
import ipaddress
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any

import httpx
from loguru import logger

# 与服务端一致的托管区起止标记（保持镜像）
MANAGED_BEGIN_MARK = '# ==== API-TEST-PLATFORM MANAGED BEGIN (do not edit) ===='
MANAGED_END_MARK = '# ==== API-TEST-PLATFORM MANAGED END ===='

_HOSTNAME_RE = re.compile(
    r'^[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*\.?$'
)
BACKUP_KEEP = 5


def get_hosts_path() -> str:
    """本机 hosts 文件路径；ATP_HOSTS_PATH 环境变量可覆盖（测试用）。"""
    env_path = os.environ.get('ATP_HOSTS_PATH', '').strip()
    if env_path:
        return env_path
    if platform.system() == 'Windows':
        return os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'drivers', 'etc', 'hosts')
    return '/etc/hosts'


def is_valid_ip(value: str) -> bool:
    """IP（IPv4/IPv6）合法性校验，与服务端一致。"""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def is_valid_hostname(value: str) -> bool:
    """域名合法性校验，与服务端一致。"""
    if not value or len(value) > 253:
        return False
    return bool(_HOSTNAME_RE.match(value))


def is_admin() -> bool:
    """当前进程是否具备管理员权限（Windows hosts 写入的前置条件）。"""
    try:
        if platform.system() == 'Windows':
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


@dataclass
class ParsedHostLine:
    """hosts 单行解析结果（与服务端镜像）。"""

    raw: str
    in_managed: bool = False
    ip: str = ''
    hostnames: list[str] = field(default_factory=list)
    comment: str = ''
    enabled: bool = True

    @property
    def is_entry(self) -> bool:
        return bool(self.ip and self.hostnames)

    @property
    def hostname(self) -> str:
        return self.hostnames[0] if self.hostnames else ''


@dataclass
class HostsMergeResult:
    """增量合并计算结果（与服务端镜像，snake 键通过 WebSocket 回传服务端）。"""

    added: list[dict] = field(default_factory=list)
    enabled: list[dict] = field(default_factory=list)
    disabled: list[dict] = field(default_factory=list)
    unchanged: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)


def _parse_line(raw: str) -> ParsedHostLine:
    """解析单行：区分生效/注释，提取 ip、域名列表与尾注释。"""
    line = ParsedHostLine(raw=raw)
    stripped = raw.strip()
    is_commented = stripped.startswith('#')
    content = stripped[1:].strip() if is_commented else stripped
    if is_commented:
        line.enabled = False
    if not content:
        return line
    if '#' in content:
        content, _, tail = content.partition('#')
        line.comment = tail.strip()
    tokens = content.split()
    if len(tokens) >= 2 and is_valid_ip(tokens[0]):
        line.ip = tokens[0]
        line.hostnames = [t for t in tokens[1:] if is_valid_hostname(t)]
    return line


def parse_hosts_lines(text: str) -> list[ParsedHostLine]:
    """解析 hosts 文本（与服务端镜像，含托管区标记状态切换）。"""
    lines: list[ParsedHostLine] = []
    in_managed = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped == MANAGED_BEGIN_MARK:
            in_managed = True
            lines.append(ParsedHostLine(raw=raw, in_managed=True))
            continue
        if stripped == MANAGED_END_MARK:
            in_managed = False
            lines.append(ParsedHostLine(raw=raw, in_managed=True))
            continue
        parsed = _parse_line(raw)
        parsed.in_managed = in_managed
        lines.append(parsed)
    return lines


def read_hosts_text(path: str) -> str:
    """读取 hosts 文本；文件不存在返回空串。"""
    if not os.path.exists(path):
        return ''
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def compute_merge(lines: list[ParsedHostLine], entries: list[dict], force_entry_ids: list[int] | None) -> HostsMergeResult:
    """增量合并计算（与服务端 compute_merge 完全镜像的纯函数）。"""
    force = set(force_entry_ids or [])
    result = HostsMergeResult()

    active_ip_map: dict[str, set[str]] = {}
    for line in lines:
        if line.is_entry and line.enabled:
            for name in line.hostnames:
                active_ip_map.setdefault(name, set()).add(line.ip)
    desired_ip_map: dict[str, set[str]] = {}
    for entry in entries:
        if entry.get('enabled'):
            desired_ip_map.setdefault(entry['hostname'], set()).add(entry['ip'])
    managed_line_map: dict[tuple[str, str], ParsedHostLine] = {}
    for line in lines:
        if line.in_managed and line.is_entry:
            managed_line_map[(line.ip, line.hostname)] = line

    for entry in entries:
        entry_id = entry.get('entry_id')
        ip = entry['ip']
        hostname = entry['hostname']
        if entry.get('enabled'):
            foreign_ips = active_ip_map.get(hostname, set()) - desired_ip_map.get(hostname, set())
            if (ip, hostname) in managed_line_map and managed_line_map[(ip, hostname)].enabled:
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': True})
            elif (ip, hostname) in managed_line_map and not managed_line_map[(ip, hostname)].enabled:
                result.enabled.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname})
            elif ip in active_ip_map.get(hostname, set()):
                # 域名+IP 已由手动行满足，不重复追加托管行
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': True})
            elif foreign_ips and entry_id not in force:
                result.conflicts.append(
                    {'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'file_ips': sorted(foreign_ips)}
                )
            else:
                result.added.append(
                    {'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'remark': entry.get('remark', '')}
                )
        else:
            if (ip, hostname) in managed_line_map and managed_line_map[(ip, hostname)].enabled:
                result.disabled.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname})
            else:
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': False})
    return result


def apply_merge_to_lines(lines: list[ParsedHostLine], merge: HostsMergeResult) -> list[str]:
    """把合并结果落到行文本（与服务端镜像：停用注释、启用取消注释、新增插入 END 前）。"""
    new_lines: list[ParsedHostLine] = [
        ParsedHostLine(
            raw=src.raw,
            in_managed=src.in_managed,
            ip=src.ip,
            hostnames=list(src.hostnames),
            comment=src.comment,
            enabled=src.enabled,
        )
        for src in lines
    ]
    managed_line_map = {}
    for idx, line in enumerate(new_lines):
        if line.in_managed and line.is_entry:
            managed_line_map[(line.ip, line.hostname)] = idx

    end_idx = next((i for i, ln in enumerate(new_lines) if ln.raw.strip() == MANAGED_END_MARK), None)
    if end_idx is None:
        if new_lines and new_lines[-1].raw.strip():
            new_lines.append(ParsedHostLine(raw=''))
        new_lines.append(ParsedHostLine(raw=MANAGED_BEGIN_MARK, in_managed=True))
        end_idx = len(new_lines)
        new_lines.append(ParsedHostLine(raw=MANAGED_END_MARK, in_managed=True))

    for item in merge.disabled:
        idx = managed_line_map.get((item['ip'], item['hostname']))
        if idx is not None:
            line = new_lines[idx]
            line.enabled = False
            line.raw = f"# {line.ip} {line.hostname}" + (f"  # {line.comment}" if line.comment else '')
    for item in merge.enabled:
        idx = managed_line_map.get((item['ip'], item['hostname']))
        if idx is not None:
            line = new_lines[idx]
            line.enabled = True
            line.raw = f"{line.ip} {line.hostname}" + (f"  # {line.comment}" if line.comment else '')
    added_lines: list[ParsedHostLine] = []
    for item in merge.added:
        text = f"{item['ip']} {item['hostname']}" + (f"  # {item['remark']}" if item.get('remark') else '')
        added_lines.append(
            ParsedHostLine(raw=text, in_managed=True, ip=item['ip'], hostnames=[item['hostname']], enabled=True)
        )
    new_lines[end_idx:end_idx] = added_lines
    return [line.raw for line in new_lines]


def backup_hosts_file(path: str) -> None:
    """写入前轮转备份（与服务端一致，保留 BACKUP_KEEP 份）。"""
    if not os.path.exists(path):
        return
    for i in range(BACKUP_KEEP - 1, 0, -1):
        src = f'{path}.atp.bak.{i}'
        dst = f'{path}.atp.bak.{i + 1}'
        if os.path.exists(src):
            os.replace(src, dst)
    shutil.copy2(path, f'{path}.atp.bak.1')


def write_hosts_lines(path: str, new_line_texts: list[str]) -> None:
    """写入：备份 → 优先临时文件+os.replace 原子替换，失败退化为原文件就地重写。

    与服务端镜像：Docker bind-mount 的 /etc/hosts 无法 rename（EBUSY）；Windows 下
    hosts 被 DNS Client 等进程占用时替换也可能失败（EPERM/EACCES），两类场景用
    r+ 截断重写保持同一 inode 兜底，其余错误照常抛出。
    """
    backup_hosts_file(path)
    content = _join_hosts_content(new_line_texts)
    tmp_path = f'{path}.atp.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            f.write(content)
        os.replace(tmp_path, path)
    except OSError as exc:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        if exc.errno not in (errno.EBUSY, errno.EPERM, errno.EACCES):
            raise
        logger.warning(f'hosts 原子替换失败（errno={exc.errno}），退化为原文件就地重写: {path}')
        _write_in_place(path, content)


def _write_in_place(path: str, content: str) -> None:
    """原文件就地重写（r+ 截断，保持同一 inode）；文件不存在时新建。"""
    mode = 'r+' if os.path.exists(path) else 'w'
    with open(path, mode, encoding='utf-8') as f:
        f.seek(0)
        f.write(content)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def _join_hosts_content(new_line_texts: list[str]) -> str:
    """行文本 → 文件内容（统一补换行尾）。"""
    content = '\n'.join(new_line_texts)
    if not content.endswith('\n'):
        content += '\n'
    return content


def check_writable(path: str) -> bool:
    """以追加模式探测写权限（不修改内容）。"""
    try:
        if not os.path.exists(path):
            return os.access(os.path.dirname(path) or '.', os.W_OK)
        with open(path, 'a'):
            pass
        return True
    except OSError:
        return False


def flush_dns_cache() -> bool:
    """Windows 刷新 DNS 缓存；Linux 无需处理。"""
    if platform.system() != 'Windows':
        return True
    try:
        completed = subprocess.run(['ipconfig', '/flushdns'], capture_output=True, timeout=15, check=False)
        return completed.returncode == 0
    except Exception:
        return False


class HostManageService:
    """处理服务端 hosts 管理命令与上线增量恢复。"""

    @classmethod
    async def handle_request(cls, message_data: dict) -> dict:
        """
        服务端命令入口（requestType=8）。

        :param message_data: 去掉 requestType/request_id 后的载荷 {action, entries?, force_entry_ids?}
        :return: 结构化结果，list→{success, path, writable, raw}；apply→{success, added...}
        """
        action = (message_data or {}).get('action', '')
        if action == 'list':
            return await asyncio.to_thread(cls._snapshot_sync)
        if action == 'apply':
            entries = message_data.get('entries') or []
            force_entry_ids = message_data.get('force_entry_ids') or []
            return await cls.apply_entries(entries, force_entry_ids)
        logger.warning(f'Host 管理收到未知 action: {action}')
        return {'success': False, 'message': f'未知 action: {action}'}

    @classmethod
    def _snapshot_sync(cls) -> dict:
        """读取本机 hosts 快照（同步，调用方需在线程池中执行）。"""
        path = get_hosts_path()
        return {
            'success': True,
            'path': path,
            'writable': check_writable(path),
            'admin': is_admin(),
            'raw': read_hosts_text(path),
        }

    @classmethod
    async def apply_entries(cls, entries: list[dict], force_entry_ids: list[int] | None = None) -> dict:
        """
        按增量合并语义应用条目到本机 hosts 文件（不删不改托管区外内容）。

        :param entries: 服务端期望条目 [{entry_id, ip, hostname, enabled, remark}]
        :param force_entry_ids: 冲突放行条目
        :return: {success, added, enabled, disabled, unchanged, conflicts, writable, flushed, message}
        """

        def _apply_sync() -> dict:
            path = get_hosts_path()
            if not check_writable(path):
                return {
                    'success': False,
                    'added': [],
                    'enabled': [],
                    'disabled': [],
                    'unchanged': [],
                    'conflicts': [],
                    'writable': False,
                    'flushed': False,
                    'message': '本机对 hosts 文件无写权限（Windows 需以管理员身份运行客户端）',
                }
            lines = parse_hosts_lines(read_hosts_text(path))
            merge = compute_merge(lines, entries, force_entry_ids)
            new_texts = apply_merge_to_lines(lines, merge)
            changed = new_texts != [line.raw for line in lines]
            flushed = False
            if changed:
                write_hosts_lines(path, new_texts)
                flushed = flush_dns_cache()
                logger.info(
                    f'Agent hosts 已应用: added={len(merge.added)}, enabled={len(merge.enabled)}, '
                    f'disabled={len(merge.disabled)}, conflicts={len(merge.conflicts)}, flushed={flushed}'
                )
            else:
                logger.info('Agent hosts 已是期望状态，无需写入')
            return {
                'success': True,
                'added': merge.added,
                'enabled': merge.enabled,
                'disabled': merge.disabled,
                'unchanged': merge.unchanged,
                'conflicts': merge.conflicts,
                'writable': True,
                'flushed': flushed,
                'message': '',
            }

        try:
            return await asyncio.to_thread(_apply_sync)
        except Exception as exc:
            logger.exception(f'Agent hosts 应用异常: {exc}')
            return {'success': False, 'message': f'应用异常：{exc}'}

    @classmethod
    async def pull_and_recover_from_server(cls, ws_uri: str) -> None:
        """
        WebSocket 连接建立后的上线增量恢复：从服务端拉取该 Agent 的启用条目并本机应用。

        通过 WS 地址推导服务端 HTTP 基址（ws→http / wss→https），调用
        GET /system/hosts/bootstrap/agent-entries?agentCode=<code>。任何失败只记日志，
        绝不影响连接与消息循环。
        """
        try:
            agent_code = ws_uri.rstrip('/').split('/')[-1]
            base = _http_base_from_ws_uri(ws_uri)
            if not base or not agent_code:
                logger.warning(f'Host 恢复跳过：无法从 WS 地址推导服务端 HTTP 基址: {ws_uri}')
                return
            url = f'{base}/system/hosts/bootstrap/agent-entries'
            async with httpx.AsyncClient(verify=False, timeout=10) as client:
                resp = await client.get(url, params={'agentCode': agent_code})
                resp.raise_for_status()
                body = resp.json()
            if body.get('code') != 200:
                logger.warning(f'Host 恢复跳过：服务端返回异常 code={body.get("code")}, msg={body.get("msg")}')
                return
            entries = (body.get('data') or {}).get('entries') or []
            if not entries:
                logger.info('Host 恢复跳过：服务端未配置该 Agent 的启用条目')
                return
            logger.info(f'Host 上线恢复开始: agent_code={agent_code}, entries={len(entries)}')
            result = await cls.apply_entries(entries, [])
            logger.info(f'Host 上线恢复完成: success={result.get("success")}, message={result.get("message")}')
        except Exception as exc:
            logger.warning(f'Host 上线恢复失败（不影响连接）: error={exc}')


def _http_base_from_ws_uri(ws_uri: str) -> str:
    """
    从 WebSocket 地址推导 HTTP 基址。
    ws://host:port/path → http://host:port；wss:// → https://。
    """
    match = re.match(r'^(wss?)://([^/]+)', (ws_uri or '').strip())
    if not match:
        return ''
    scheme = 'https' if match.group(1) == 'wss' else 'http'
    return f'{scheme}://{match.group(2)}'
