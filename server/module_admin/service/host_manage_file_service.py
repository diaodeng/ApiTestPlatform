"""
Host 管理的 hosts 文件核心算法层。

职责边界：
- 只负责 hosts 文件的解析、增量合并计算、原子写入、备份与 DNS 缓存刷新；
- 不访问数据库、不发起网络请求、不做业务判断；
- 同步实现（文件小、操作快），由上层 service 通过 asyncio.to_thread 包成异步调用，
  避免阻塞事件循环。

合并语义（与需求确认结论一致，Agent 侧 client_new/services/host_manage_service.py
按同一语义镜像实现，修改时必须两边同步）：
- 只增不改不删：数据库有而文件没有的启用条目 → 追加；文件有而数据库没有 → 保留；
- 停用条目：托管区内平台写入的行改为注释（不是删除），启用时再取消注释；
- 冲突：目标域名在文件中已有生效行、且其 IP 不在数据库该域名的设置集合内 →
  不写入不覆盖，仅报告冲突（entry_id 命中 force 列表时视为用户已确认，照常追加）；
- 托管区以外的内容永远不被自动修改或删除（删除只能由页面显式确认触发）。
"""

import errno
import ipaddress
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from utils.log_util import logger

# 托管区起止标记。写入托管区的行可被平台安全识别、启停与清理；
# 标记外的内容视为用户/镜像自带，平台绝不主动修改。
MANAGED_BEGIN_MARK = '# ==== API-TEST-PLATFORM MANAGED BEGIN (do not edit) ===='
MANAGED_END_MARK = '# ==== API-TEST-PLATFORM MANAGED END ===='

# hosts 行解析：ip [hostname...] [# 备注]。IP 位置允许 IPv4/IPv6。
# 域名合法性：字母数字下划线连字符点号组成，支持多级与结尾点（FQDN），允许内部域名常见下划线
_HOSTNAME_RE = re.compile(
    r'^[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*\.?$'
)

# 备份文件保留份数（hosts.atp.bak.1 为最近一次写前的备份，数字越大越旧）
BACKUP_KEEP = 5


def get_hosts_path() -> str:
    """
    获取当前系统 hosts 文件路径。
    支持通过环境变量 ATP_HOSTS_PATH 覆盖（用于测试与特殊部署场景），生产无需配置。
    :return: hosts 文件绝对路径
    """
    env_path = os.environ.get('ATP_HOSTS_PATH', '').strip()
    if env_path:
        return env_path
    if platform.system() == 'Windows':
        return os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'drivers', 'etc', 'hosts')
    return '/etc/hosts'


def is_valid_ip(value: str) -> bool:
    """
    校验 IP 合法性（IPv4/IPv6 均支持）。
    """
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def is_valid_hostname(value: str) -> bool:
    """
    校验域名合法性：1-253 位，支持多级域名、结尾点与内部域名下划线。
    """
    if not value or len(value) > 253:
        return False
    return bool(_HOSTNAME_RE.match(value))


@dataclass
class ParsedHostLine:
    """
    hosts 文件单行解析结果。
    """

    raw: str
    in_managed: bool = False
    ip: str = ''
    # 一行可能配置多个域名（hosts 原生支持），全部保留用于冲突检测与按域名删除
    hostnames: list[str] = field(default_factory=list)
    # 行尾注释
    comment: str = ''
    # 是否生效（False 表示整行被注释，停用状态）
    enabled: bool = True

    @property
    def is_entry(self) -> bool:
        """是否为可识别的解析条目行（ip + 至少一个域名）。"""
        return bool(self.ip and self.hostnames)

    @property
    def hostname(self) -> str:
        """主域名（首个），托管区写入固定单域名。"""
        return self.hostnames[0] if self.hostnames else ''


@dataclass
class HostsMergeResult:
    """
    增量合并计算结果：各动作清单 + 冲突明细，写文件前由上层确认，写文件后用于响应。
    """

    # 追加：[{entry_id, ip, hostname, remark}]
    added: list[dict] = field(default_factory=list)
    # 取消注释启用：[{entry_id, ip, hostname}]
    enabled: list[dict] = field(default_factory=list)
    # 注释停用：[{entry_id, ip, hostname}]
    disabled: list[dict] = field(default_factory=list)
    # 已与设置一致：[{entry_id, ip, hostname}]
    unchanged: list[dict] = field(default_factory=list)
    # 冲突：[{entry_id, ip, hostname, file_ips}]，file_ips=文件中该域名生效但不在设置集合内的 IP
    conflicts: list[dict] = field(default_factory=list)


def parse_hosts_lines(text: str) -> list[ParsedHostLine]:
    """
    解析 hosts 文件文本为结构化行列表。
    :param text: hosts 文件原始内容
    :return: ParsedHostLine 列表（保留全部行，含空行与纯注释行，保证写回不丢内容）
    """
    lines: list[ParsedHostLine] = []
    in_managed = False
    for raw in text.splitlines():
        stripped = raw.strip()
        # 托管区标记行本身不作为条目，仅切换区间状态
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


def _parse_line(raw: str) -> ParsedHostLine:
    """
    解析单行：区分生效行与注释行，提取 ip/域名列表/尾注释。
    """
    line = ParsedHostLine(raw=raw)
    stripped = raw.strip()
    is_commented = stripped.startswith('#')
    content = stripped[1:].strip() if is_commented else stripped
    if is_commented:
        line.enabled = False
    if not content:
        return line
    # 先拆出尾注释，再取 ip 与域名列表
    if '#' in content:
        content, _, tail = content.partition('#')
        line.comment = tail.strip()
    tokens = content.split()
    if len(tokens) >= 2 and is_valid_ip(tokens[0]):
        line.ip = tokens[0]
        line.hostnames = [t for t in tokens[1:] if is_valid_hostname(t)]
    return line


def read_hosts_text(path: str) -> str:
    """
    读取 hosts 文件内容；文件不存在时返回空串（首次写入时自动创建）。
    """
    if not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def snapshot_lines(lines: list[ParsedHostLine]) -> list[dict]:
    """
    将解析结果转为可序列化的行快照（列表展示与 Agent 上报共用结构）。
    :return: [{ip, hostname, hostnames, comment, enabled, source, raw, in_managed}]
    """
    return [
        {
            'ip': line.ip,
            'hostname': line.hostname,
            'hostnames': line.hostnames,
            'comment': line.comment,
            'enabled': line.enabled,
            'source': 'managed' if line.in_managed else 'manual',
            'raw': line.raw,
            'in_managed': line.in_managed,
        }
        for line in lines
        if line.raw.strip()  # 空行不进入展示快照
    ]


def compute_merge(
    lines: list[ParsedHostLine],
    entries: list[dict],
    force_entry_ids: list[int] | None = None,
) -> HostsMergeResult:
    """
    增量合并计算（纯函数，不修改任何输入）。

    :param lines: 当前文件解析结果
    :param entries: 数据库期望条目 [{entry_id, ip, hostname, enabled(bool), remark}]
    :param force_entry_ids: 人工确认强制写入的条目ID（冲突放行）
    :return: HostsMergeResult
    """
    force = set(force_entry_ids or [])
    result = HostsMergeResult()

    # 文件中该域名当前生效的 IP 全集（托管区+手动区，仅生效行参与冲突判定）
    active_ip_map: dict[str, set[str]] = {}
    for line in lines:
        if line.is_entry and line.enabled:
            for name in line.hostnames:
                active_ip_map.setdefault(name, set()).add(line.ip)
    # 数据库该域名期望的启用 IP 全集
    desired_ip_map: dict[str, set[str]] = {}
    for entry in entries:
        if entry.get('enabled'):
            desired_ip_map.setdefault(entry['hostname'], set()).add(entry['ip'])
    # 托管区 (ip, hostname) → 行 的索引（含停用行，用于启停定位）
    managed_line_map: dict[tuple[str, str], ParsedHostLine] = {}
    for line in lines:
        if line.in_managed and line.is_entry:
            managed_line_map[(line.ip, line.hostname)] = line

    for entry in entries:
        entry_id = entry.get('entry_id')
        ip = entry['ip']
        hostname = entry['hostname']
        if entry.get('enabled'):
            # 文件中该域名生效但不在设置集合内的 IP（托管区/手动区都算）→ 冲突依据
            foreign_ips = active_ip_map.get(hostname, set()) - desired_ip_map.get(hostname, set())
            if (ip, hostname) in managed_line_map and managed_line_map[(ip, hostname)].enabled:
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': True})
            elif (ip, hostname) in managed_line_map and not managed_line_map[(ip, hostname)].enabled:
                result.enabled.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname})
            elif ip in active_ip_map.get(hostname, set()):
                # 域名+IP 已由手动行/其他行满足，平台不重复追加托管行
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': True})
            elif foreign_ips and entry_id not in force:
                result.conflicts.append(
                    {
                        'entry_id': entry_id,
                        'ip': ip,
                        'hostname': hostname,
                        'file_ips': sorted(foreign_ips),
                    }
                )
            else:
                result.added.append(
                    {'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'remark': entry.get('remark', '')}
                )
        else:
            # 停用条目：仅当托管区内平台写入的行仍生效时才需要注释；手动区与已注释行不动
            if (ip, hostname) in managed_line_map and managed_line_map[(ip, hostname)].enabled:
                result.disabled.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname})
            else:
                result.unchanged.append({'entry_id': entry_id, 'ip': ip, 'hostname': hostname, 'enabled': False})
    return result


def apply_merge_to_lines(
    lines: list[ParsedHostLine],
    merge: HostsMergeResult,
) -> list[str]:
    """
    将合并计算结果应用到解析行上，输出新的文件行文本（纯函数，不落盘）。
    :param lines: 当前文件解析结果
    :param merge: compute_merge 的结果
    :return: 新的文件行文本列表（未变化时与原文件逐行一致）
    """
    # 拷贝行对象，避免污染调用方解析结果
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

    # 定位托管区 END 标记行（新条目插入到 END 之前，保持区结构）
    end_idx = next((i for i, ln in enumerate(new_lines) if ln.raw.strip() == MANAGED_END_MARK), None)
    if end_idx is None:
        # 文件从未建立托管区：先在文件尾部补起止标记，再插入
        if new_lines and new_lines[-1].raw.strip():
            new_lines.append(ParsedHostLine(raw=''))
        new_lines.append(ParsedHostLine(raw=MANAGED_BEGIN_MARK, in_managed=True))
        end_idx = len(new_lines)
        new_lines.append(ParsedHostLine(raw=MANAGED_END_MARK, in_managed=True))

    # 1) 注释停用（平台自己写入的行）
    for item in merge.disabled:
        idx = managed_line_map.get((item['ip'], item['hostname']))
        if idx is not None:
            line = new_lines[idx]
            line.enabled = False
            line.raw = f"# {line.ip} {line.hostname}" + (f"  # {line.comment}" if line.comment else '')
    # 2) 取消注释启用
    for item in merge.enabled:
        idx = managed_line_map.get((item['ip'], item['hostname']))
        if idx is not None:
            line = new_lines[idx]
            line.enabled = True
            line.raw = f"{line.ip} {line.hostname}" + (f"  # {line.comment}" if line.comment else '')
    # 3) 追加新条目（含冲突放行后仍需追加的）
    added_lines: list[ParsedHostLine] = []
    for item in merge.added:
        text = f"{item['ip']} {item['hostname']}" + (f"  # {item['remark']}" if item.get('remark') else '')
        added_lines.append(
            ParsedHostLine(raw=text, in_managed=True, ip=item['ip'], hostnames=[item['hostname']], enabled=True)
        )
    new_lines[end_idx:end_idx] = added_lines

    return [line.raw for line in new_lines]


def backup_hosts_file(path: str) -> None:
    """
    写入前轮转备份：hosts.atp.bak.1 为最近一次，保留 BACKUP_KEEP 份。
    文件不存在时无需备份。
    """
    if not os.path.exists(path):
        return
    # 旧备份依次后移：bak.(N-1) → bak.N ... bak.1 → bak.2
    for i in range(BACKUP_KEEP - 1, 0, -1):
        src = f'{path}.atp.bak.{i}'
        dst = f'{path}.atp.bak.{i + 1}'
        if os.path.exists(src):
            os.replace(src, dst)
    shutil.copy2(path, f'{path}.atp.bak.1')


def write_hosts_lines(path: str, new_line_texts: list[str]) -> None:
    """
    写入 hosts 文件：先备份，优先"临时文件 + os.replace"原子替换。

    Docker 容器内 /etc/hosts 是宿主机 bind-mount 的文件，rename 替换目录项会被内核
    拒绝（EBUSY: Device or resource busy）；Windows 下 hosts 被 DNS Client 等进程短暂
    占用时也会替换失败。这两类场景退化为"打开原文件就地截断重写"（保持同一 inode，
    bind-mount 可用），其余错误照常抛出。
    """
    backup_hosts_file(path)
    content = _join_hosts_content(new_line_texts)
    tmp_path = f'{path}.atp.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            f.write(content)
        os.replace(tmp_path, path)
    except OSError as exc:
        # 就地重写兜底（EBUSY=bind-mount 挂载点；EPERM/EACCES=Windows 文件被占用）
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        if exc.errno not in (errno.EBUSY, errno.EPERM, errno.EACCES):
            raise
        logger.warning(f'hosts 原子替换失败（errno={exc.errno}），退化为原文件就地重写: {path}')
        _write_in_place(path, content)


def _write_in_place(path: str, content: str) -> None:
    """
    原文件就地重写：r+ 截断后写入同一 inode，兼容 bind-mount/被占用场景。
    文件不存在时直接新建（此时不涉及挂载点，正常走不到这里，仅防御）。
    """
    mode = 'r+' if os.path.exists(path) else 'w'
    with open(path, mode, encoding='utf-8') as f:
        f.seek(0)
        f.write(content)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def _join_hosts_content(new_line_texts: list[str]) -> str:
    """
    行文本 → 文件内容（统一补换行尾）。
    """
    content = '\n'.join(new_line_texts)
    if not content.endswith('\n'):
        content += '\n'
    return content


def remove_entry_lines(
    lines: list[ParsedHostLine], ip: str, hostname: str, include_manual: bool
) -> tuple[list[str], bool, list[dict]]:
    """
    删除条目相关行（一次遍历完成，避免分段删除互相覆盖）：
    - 托管区内精确匹配 (ip, hostname) 的平台写入行（含注释态）总是删除；
    - include_manual=True 时，托管区外同名域名的行（手动内容，含注释态）一并删除。
    :return: (新文件行文本列表, 是否删除了托管行, 实际删除的手动行明细 [{ip, hostname, raw, enabled}])
    """
    new_texts: list[str] = []
    removed_managed = False
    removed_manual: list[dict] = []
    for line in lines:
        if line.in_managed and line.is_entry and line.ip == ip and line.hostname == hostname:
            removed_managed = True
            continue
        if include_manual and not line.in_managed and line.is_entry and hostname in line.hostnames:
            removed_manual.append({'ip': line.ip, 'hostname': hostname, 'raw': line.raw, 'enabled': line.enabled})
            continue
        new_texts.append(line.raw)
    return new_texts, removed_managed, removed_manual


def find_manual_lines_by_hostname(lines: list[ParsedHostLine], hostname: str) -> list[dict]:
    """
    查找托管区外同名域名的行（用于删除前的确认弹窗展示），不修改任何内容。
    """
    return [
        {'ip': line.ip, 'hostname': hostname, 'raw': line.raw, 'enabled': line.enabled}
        for line in lines
        if not line.in_managed and line.is_entry and hostname in line.hostnames
    ]


def remove_line_exact(lines: list[ParsedHostLine], ip: str, hostname: str) -> tuple[list[str], bool]:
    """
    在整个文件（托管区+手动区）中精确删除 (ip, hostname) 匹配行（含注释态）。
    供页面确认后直接删除未纳管行/手动行使用。
    :return: (新文件行文本列表, 是否发生了删除)
    """
    new_texts: list[str] = []
    removed = False
    for line in lines:
        if line.is_entry and line.ip == ip and hostname in line.hostnames:
            removed = True
            continue
        new_texts.append(line.raw)
    return new_texts, removed


def check_writable(path: str) -> bool:
    """
    探测 hosts 文件写权限（Windows 需管理员 / Linux 需 root 或相应写权限）。
    以追加模式打开一次即关闭，不修改文件内容。
    """
    try:
        if not os.path.exists(path):
            # 文件不存在时探测目录写权限
            return os.access(os.path.dirname(path) or '.', os.W_OK)
        with open(path, 'a'):
            pass
        return True
    except OSError:
        return False


def flush_dns_cache() -> bool:
    """
    刷新系统 DNS 缓存，保证 hosts 修改立即生效。
    Windows 执行 ipconfig /flushdns；Linux 的 glibc 解析默认不缓存 hosts，无需处理。
    :return: 是否执行成功（无需执行时返回 True）
    """
    if platform.system() != 'Windows':
        return True
    try:
        completed = subprocess.run(
            ['ipconfig', '/flushdns'],
            capture_output=True,
            timeout=15,
            check=False,
        )
        return completed.returncode == 0
    except Exception:
        return False
