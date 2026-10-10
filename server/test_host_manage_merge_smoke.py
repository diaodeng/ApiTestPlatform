"""Host 管理合并算法冒烟测试（临时 hosts 文件，不触碰真实系统文件）。

覆盖场景：
1. 空文件首次应用 → 创建托管区并追加；
2. 幂等：重复应用无变化；
3. 手动行保留：文件已有、数据库没有 → 不删；同域名异 IP → 冲突不覆盖；
4. 停用 → 注释；启用 → 取消注释；
5. 删除条目：托管行删除 + 手动行确认后删除；
6. 备份轮转生效。
"""

import importlib.util
import os
import sys
import tempfile

spec = importlib.util.spec_from_file_location(
    'host_manage_file_service',
    os.path.join(os.path.dirname(__file__), 'module_admin', 'service', 'host_manage_file_service.py'),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

PASS = []
FAIL = []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(f"{'✓' if cond else '✗'} {name}" + (f' | {detail}' if detail and not cond else ''))


with tempfile.TemporaryDirectory() as tmp:
    hosts = os.path.join(tmp, 'hosts')
    os.environ['ATP_HOSTS_PATH'] = hosts

    # 场景1：文件不存在 → 首次应用，创建托管区并追加两条（同域名多 IP）
    lines = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
    entries = [
        {'entry_id': 1, 'ip': '10.1.1.1', 'hostname': 'pos.example.com', 'enabled': True, 'remark': '门店A'},
        {'entry_id': 2, 'ip': '10.1.1.2', 'hostname': 'pos.example.com', 'enabled': True, 'remark': ''},
    ]
    merge = mod.compute_merge(lines, entries, [])
    new_texts = mod.apply_merge_to_lines(lines, merge)
    check('首次应用无冲突', not merge.conflicts)
    check('首次应用追加2条', len(merge.added) == 2)
    mod.write_hosts_lines(hosts, new_texts)
    text1 = mod.read_hosts_text(hosts)
    check('托管区标记存在', mod.MANAGED_BEGIN_MARK in text1 and mod.MANAGED_END_MARK in text1)
    check('两条同域名不同IP均已写入', text1.count('pos.example.com') == 2)

    # 备份：首次写入时原文件不存在，不产生备份（正确行为）；第二次写入后必有备份
    check('首次写入无备份属正确', not os.path.exists(f'{hosts}.atp.bak.1'))

    # 场景2：幂等重放
    lines2 = mod.parse_hosts_lines(text1)
    merge2 = mod.compute_merge(lines2, entries, [])
    new_texts2 = mod.apply_merge_to_lines(lines2, merge2)
    check('重复应用无新增', not merge2.added and not merge2.conflicts)
    check('重复应用文件不变', new_texts2 == text1.splitlines())

    # 场景3：手动行保留 + 冲突检测
    with open(hosts, 'a', encoding='utf-8') as f:
        f.write('192.168.5.5 other.internal\n# 172.16.0.10 pos.example.com # 手动旧配置\n')
        f.write('172.16.0.9 pos.example.com\n')  # 同域名异 IP 的手动生效行 → 冲突源
    lines3 = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
    new_entry = {'entry_id': 3, 'ip': '10.1.1.3', 'hostname': 'pos.example.com', 'enabled': True, 'remark': ''}
    merge3 = mod.compute_merge(lines3, entries + [new_entry], [])
    check('同域名异IP触发冲突', any(c['entry_id'] == 3 for c in merge3.conflicts))
    check('冲突条目未追加', not any(i['entry_id'] == 3 for i in merge3.added))
    check('手动行不参与增删', not any('192.168.5.5' in str(i) for i in merge3.added))

    # 场景4：停用 → 注释；启用 → 取消注释
    entries_disabled = [dict(e, enabled=False) if e['entry_id'] == 1 else e for e in entries]
    lines4 = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
    merge4 = mod.compute_merge(lines4, entries_disabled, [])
    check('停用条目进入disabled动作', len(merge4.disabled) == 1 and not merge4.conflicts)
    new_texts4 = mod.apply_merge_to_lines(lines4, merge4)
    mod.write_hosts_lines(hosts, new_texts4)
    text4 = mod.read_hosts_text(hosts)
    check('停用后该行被注释', '# 10.1.1.1 pos.example.com  # 门店A' in text4)
    check('停用未删除行', text4.count('pos.example.com') >= 2)
    check('第二次写入后备份存在', os.path.exists(f'{hosts}.atp.bak.1'))
    lines5 = mod.parse_hosts_lines(text4)
    merge5 = mod.compute_merge(lines5, entries, [])
    check('重新启用进入enabled动作', len(merge5.enabled) == 1)
    new_texts5 = mod.apply_merge_to_lines(lines5, merge5)
    mod.write_hosts_lines(hosts, new_texts5)
    check('启用后取消注释', '10.1.1.1 pos.example.com' in mod.read_hosts_text(hosts))

    # 场景5：删除条目（托管行 + 确认后手动行）
    lines6 = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
    texts6, removed_managed, removed_manual = mod.remove_entry_lines(lines6, '10.1.1.1', 'pos.example.com', False)
    check('删除托管行', removed_managed and not removed_manual)
    mod.write_hosts_lines(hosts, texts6)
    lines7 = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
    manual_lines = mod.find_manual_lines_by_hostname(lines7, 'pos.example.com')
    check(
        '同名手动行被识别待确认（含注释行）',
        len(manual_lines) == 2 and {m['ip'] for m in manual_lines} == {'172.16.0.9', '172.16.0.10'},
    )
    texts7, rm2, rm3 = mod.remove_entry_lines(lines7, '10.1.1.1', 'pos.example.com', True)
    check('确认后同名手动行一并删除', rm2 is False and len(rm3) == 2)
    mod.write_hosts_lines(hosts, texts7)
    final_text = mod.read_hosts_text(hosts)
    check('手动 other.internal 行仍保留', '192.168.5.5 other.internal' in final_text)
    check('同名手动行已删除', '172.16.0.9' not in final_text and '172.16.0.10' not in final_text)

    # 场景6：文件行精确删除（remove_line_exact）
    lines8 = mod.parse_hosts_lines(final_text)
    texts8, removed8 = mod.remove_line_exact(lines8, '10.1.1.2', 'pos.example.com')
    check('精确删除文件行', removed8)

    # 场景7：备份轮转（连写6次，保留5份）
    for i in range(6):
        cur = mod.parse_hosts_lines(mod.read_hosts_text(hosts))
        mod.write_hosts_lines(hosts, [line.raw for line in cur])
    backups = [f'{hosts}.atp.bak.{i}' for i in range(1, 6)]
    check('备份保留5份', all(os.path.exists(b) for b in backups) and not os.path.exists(f'{hosts}.atp.bak.6'))

    # 场景8：os.replace 被 EBUSY 拒绝（Docker bind-mount 场景）→ 退化为原文件就地重写
    before_stat = os.stat(hosts)
    _orig_replace = os.replace

    def _ebusy_replace(src, dst, **kwargs):
        if dst == hosts:
            raise OSError(16, 'Device or resource busy')
        return _orig_replace(src, dst, **kwargs)

    os.replace = _ebusy_replace
    try:
        mod.write_hosts_lines(hosts, ['127.0.0.1 localhost', mod.MANAGED_BEGIN_MARK, '10.2.2.2 ebusy.example.com', mod.MANAGED_END_MARK])
    finally:
        os.replace = _orig_replace
    after_stat = os.stat(hosts)
    text8 = mod.read_hosts_text(hosts)
    check('EBUSY 就地重写成功', '10.2.2.2 ebusy.example.com' in text8 and 'localhost' in text8)
    check('EBUSY 临时文件已清理', not os.path.exists(f'{hosts}.atp.tmp'))
    check('EBUSY 保持同一inode', before_stat.st_ino == after_stat.st_ino or after_stat.st_ino == 0)

    # 场景9：其他 OSError（如 EIO）不兜底、原样抛出
    def _eio_replace(src, dst, **kwargs):
        if dst == hosts:
            raise OSError(5, 'I/O error')
        return _orig_replace(src, dst, **kwargs)

    os.replace = _eio_replace
    raised = False
    try:
        mod.write_hosts_lines(hosts, ['x y'])
    except OSError as exc:
        raised = exc.errno == 5
    finally:
        os.replace = _orig_replace
    check('非兜底错误码原样抛出', raised)

print(f'\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项')
sys.exit(1 if FAIL else 0)
