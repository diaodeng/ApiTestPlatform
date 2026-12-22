"""
Host 管理主服务：数据库事实源维护 + 目标机器 hosts 文件的增量应用编排。

职责边界：
- 本文件：目标归一化、条目校验、CRUD 编排、一致性状态计算、应用/删除流程编排；
- host_manage_file_service：hosts 文件纯算法（解析/合并/写盘/备份），同步实现，
  本服务统一用 asyncio.to_thread 包装调用，绝不阻塞事件循环；
- host_manage_agent_service：Agent 目标的转发（经现有 WebSocket 命令通道）；
- host_manage_recover_service：启动/上线等自动恢复触发点的编排。

合并与删除语义（与需求确认结论一致）：
- 数据库是唯一事实源，文件是投影；恢复只增不改不删、冲突只提示；
- 删除 = 删库 + 清理平台写入的托管行；同名手动行需页面二次确认后才删除。
"""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from config.database import loop_bound_session_factory
from module_admin.dao.sys_host_dao import SysHostDao
from module_admin.entity.do.host_manage_do import SysHostEntry
from module_admin.entity.vo.host_manage_vo import (
    HostEntryAddModel,
    HostEntryDeleteModel,
    HostEntryEditModel,
    HostEntryStatusModel,
    HostEntryVoModel,
    HostFileLineDeleteModel,
    HostFileLineModel,
    HostListQueryModel,
    HostListResultModel,
)
from module_admin.service.host_manage_agent_service import HostManageAgentService
from module_admin.service.host_manage_file_service import (
    HostsMergeResult,
    ParsedHostLine,
    apply_merge_to_lines,
    check_writable,
    compute_merge,
    find_manual_lines_by_hostname,
    flush_dns_cache,
    get_hosts_path,
    is_valid_hostname,
    is_valid_ip,
    parse_hosts_lines,
    read_hosts_text,
    remove_entry_lines,
    remove_line_exact,
    snapshot_lines,
    write_hosts_lines,
)
from module_qtr.service import agent_service as agent_link
from utils.log_util import logger

# 目标类型取值
TARGET_SERVER = 'server'
TARGET_AGENT = 'agent'


class HostManageService:
    """
    Host 管理业务编排服务。
    """

    @classmethod
    def _normalize_target(cls, target_type: str, agent_code: str) -> tuple[str, str]:
        """
        归一化并校验目标参数。
        :return: (target_type, agent_code)；target=server 时 agent_code 恒为空串
        :raises ValueError: 目标类型非法或 agent 目标缺少编码
        """
        target_type = (target_type or TARGET_SERVER).strip()
        agent_code = (agent_code or '').strip()
        if target_type not in (TARGET_SERVER, TARGET_AGENT):
            raise ValueError(f'不支持的目标类型：{target_type}')
        if target_type == TARGET_AGENT and not agent_code:
            raise ValueError('Agent 目标必须指定 agentCode')
        if target_type == TARGET_SERVER:
            agent_code = ''
        return target_type, agent_code

    @classmethod
    def _validate_entry(cls, ip: str, hostname: str) -> None:
        """
        校验 IP 与域名格式。
        :raises ValueError: 格式非法
        """
        if not ip or not is_valid_ip(ip):
            raise ValueError(f'IP 格式非法：{ip}（支持 IPv4/IPv6）')
        if not hostname or not is_valid_hostname(hostname):
            raise ValueError(f'域名格式非法：{hostname}')

    @classmethod
    def _entries_payload(cls, entries: list) -> list[dict]:
        """
        数据库条目 → 下发/合并统一载荷（snake 键，服务端与 Agent 共用同一形状）。
        """
        return [
            {
                'entry_id': entry.entry_id,
                'ip': entry.ip,
                'hostname': entry.hostname,
                'enabled': bool(entry.enabled),
                'remark': entry.remark or '',
            }
            for entry in entries
        ]

    @classmethod
    async def _get_local_snapshot(cls) -> dict:
        """
        读取服务端本机 hosts 快照（文件 IO 走线程池，不阻塞事件循环）。
        :return: {path, writable, lines: list[ParsedHostLine]}
        """

        def _read_sync() -> dict:
            path = get_hosts_path()
            lines = parse_hosts_lines(read_hosts_text(path))
            return {'path': path, 'writable': check_writable(path), 'lines': lines}

        return await asyncio.to_thread(_read_sync)

    @classmethod
    async def _get_target_snapshot(cls, target_type: str, agent_code: str) -> dict:
        """
        获取目标 hosts 快照：本机直读；Agent 转发取回原始文本后用同一解析器解析，
        保证服务端状态计算口径唯一。
        :return: {path, writable, reachable, message, lines: list[ParsedHostLine]}
        :raises RuntimeError: Agent 转发失败（超时/返回失败）
        """
        if target_type == TARGET_SERVER:
            snapshot = await cls._get_local_snapshot()
            return {'reachable': True, 'message': '', **snapshot}
        # Agent 目标：离线直接短路，避免无谓超时等待
        if agent_code not in agent_link.agents:
            return {
                'path': '',
                'writable': False,
                'reachable': False,
                'message': f'Agent[{agent_code}] 离线，无法实时读取其 hosts 文件',
                'lines': [],
            }
        payload = await HostManageAgentService.request_agent_snapshot(agent_code)
        lines = await asyncio.to_thread(parse_hosts_lines, payload.get('raw', ''))
        return {
            'path': payload.get('path', ''),
            'writable': bool(payload.get('writable', False)),
            'reachable': True,
            'message': '',
            'lines': lines,
        }

    @classmethod
    def _build_status_map(cls, merge: HostsMergeResult) -> dict[int, HostEntryStatusModel]:
        """
        把合并计算结果转成 entry_id → 状态 的映射：
        conflict=冲突 pending=待生效 applied=已生效 disabled=已按设置停用。
        """
        status_map: dict[int, HostEntryStatusModel] = {}
        for conflict in merge.conflicts:
            status_map[conflict['entry_id']] = HostEntryStatusModel(
                status='conflict',
                conflict_file_ips=conflict.get('file_ips', []),
                message=f"文件中该域名已生效指向 {', '.join(conflict.get('file_ips', []))}，与设置不一致，未自动覆盖",
            )
        for item in merge.added + merge.enabled + merge.disabled:
            status_map[item['entry_id']] = HostEntryStatusModel(
                status='pending', conflict_file_ips=[], message='配置已保存，执行应用后写入 hosts 文件'
            )
        for item in merge.unchanged:
            status_map[item['entry_id']] = HostEntryStatusModel(
                status='applied' if item.get('enabled', True) else 'disabled',
                conflict_file_ips=[],
                message='',
            )
        return status_map

    @classmethod
    async def get_host_list_services(cls, query_db: AsyncSession, query: HostListQueryModel) -> dict:
        """
        查询某目标的 Host 配置列表：数据库条目 + 实时文件比对状态 + 文件未纳管行。
        """
        target_type, agent_code = cls._normalize_target(query.target_type, query.agent_code)
        rows = await SysHostDao.get_entries_by_target(query_db, target_type, agent_code)
        try:
            snapshot = await cls._get_target_snapshot(target_type, agent_code)
        except RuntimeError as exc:
            snapshot = {'path': '', 'writable': False, 'reachable': False, 'message': str(exc), 'lines': []}
            logger.warning(f'读取目标 hosts 快照失败: target={target_type}/{agent_code}, error={exc}')

        entries_payload = cls._entries_payload(rows)
        merge = await asyncio.to_thread(compute_merge, snapshot['lines'], entries_payload, [])
        status_map = cls._build_status_map(merge)
        entry_models = [
            HostEntryVoModel(
                **_entry_to_vo_fields(row),
                status=status_map.get(
                    row.entry_id, HostEntryStatusModel(status='pending', message='状态待确认')
                ),
            )
            for row in rows
        ]
        # 未纳管行：文件中存在、但域名不属于任何数据库条目的解析行（含托管区孤儿行与手动行）
        db_hostnames = {row.hostname for row in rows}
        unmanaged = [
            HostFileLineModel(**item)
            for item in snapshot_lines(snapshot['lines'])
            if item['ip'] and item['hostnames'] and not (set(item['hostnames']) & db_hostnames)
        ]
        return HostListResultModel(
            target_type=target_type,
            agent_code=agent_code,
            hosts_path=snapshot['path'],
            writable=snapshot['writable'],
            reachable=snapshot['reachable'],
            message=snapshot['message'],
            entries=entry_models,
            unmanaged_lines=unmanaged,
        ).model_dump(by_alias=True)

    @classmethod
    async def get_target_list_services(cls, query_db: AsyncSession) -> list[dict]:
        """
        目标选择器数据：服务端本机 + 在线 Agent + 数据库中已有配置的 Agent（离线标注）。
        """
        targets = [
            {'targetType': TARGET_SERVER, 'agentCode': '', 'agentName': '服务端本机', 'online': True}
        ]
        # 数据库中出现过配置的 Agent 目标（含离线，仅展示，文件操作不可用）
        rows = await SysHostDao.get_entries_by_target(query_db, TARGET_AGENT)
        seen: dict[str, dict] = {}
        for row in rows:
            if row.agent_code and row.agent_code not in seen:
                seen[row.agent_code] = {
                    'targetType': TARGET_AGENT,
                    'agentCode': row.agent_code,
                    'agentName': row.agent_code,
                    'online': row.agent_code in agent_link.agents,
                }
        # 当前在线但还没有任何配置的 Agent，也进入可选列表
        for online_code in list(agent_link.agents.keys()):
            if online_code not in seen:
                seen[online_code] = {
                    'targetType': TARGET_AGENT,
                    'agentCode': online_code,
                    'agentName': online_code,
                    'online': True,
                }
        targets.extend(seen.values())
        return targets

    @classmethod
    async def add_host_entry_services(cls, query_db: AsyncSession, add_model: HostEntryAddModel, operator: str) -> dict:
        """
        新增条目：先落库（唯一键查重），再对目标执行一次增量应用；应用失败不回滚，
        条目保持待生效，靠后续恢复机制收敛。
        """
        target_type, agent_code = cls._normalize_target(add_model.target_type, add_model.agent_code)
        ip = (add_model.ip or '').strip()
        hostname = (add_model.hostname or '').strip().lower()
        cls._validate_entry(ip, hostname)
        duplicate = await SysHostDao.get_entry_by_unique_key(query_db, target_type, agent_code, hostname, ip)
        if duplicate:
            raise ValueError(f'该目标下已存在相同配置：{hostname} → {ip}')
        entry = SysHostEntry(
            target_type=target_type,
            agent_code=agent_code,
            ip=ip,
            hostname=hostname,
            remark=(add_model.remark or '').strip(),
            enabled=1 if add_model.enabled in (None, True) else 0,
            create_by=operator,
            update_by=operator,
        )
        await SysHostDao.add_entry_dao(query_db, entry)
        await query_db.commit()
        logger.info(f'Host 条目已落库: id={entry.entry_id}, target={target_type}/{agent_code}, {hostname}→{ip}')
        # 落库后立即尝试收敛一次（顺带补齐此前待生效的条目）
        apply_result = await cls._apply_target_quiet(query_db, target_type, agent_code, [])
        status = 'pending'
        message = apply_result.get('message', '')
        conflicts: list[dict] = []
        if apply_result.get('applied'):
            status_map = cls._build_status_map(apply_result['merge'])
            entry_status = status_map.get(entry.entry_id)
            if entry_status is not None:
                status = entry_status.status
                message = entry_status.message or ''
            conflicts = list(apply_result['merge'].conflicts)
        return {
            'entryId': entry.entry_id,
            'status': status,
            'applied': bool(apply_result.get('applied')),
            'message': message,
            'conflicts': conflicts,
        }

    @classmethod
    async def edit_host_entry_services(
        cls, query_db: AsyncSession, edit_model: HostEntryEditModel, operator: str
    ) -> dict:
        """
        编辑条目：仅允许修改备注与启停状态（改域名/IP 需删除重建，避免绕过冲突检测）。
        启停变化会触发一次增量应用（托管行注释/取消注释）。
        """
        entry = await SysHostDao.get_entry_by_id(query_db, edit_model.entry_id)
        if not entry:
            raise ValueError(f'条目不存在或已被删除：entryId={edit_model.entry_id}')
        entry.remark = (edit_model.remark if edit_model.remark is not None else entry.remark or '').strip()
        entry.enabled = 1 if edit_model.enabled in (None, True) else 0
        entry.update_by = operator
        await query_db.commit()
        logger.info(f'Host 条目已更新: id={entry.entry_id}, enabled={entry.enabled}, operator={operator}')
        apply_result = await cls._apply_target_quiet(query_db, entry.target_type, entry.agent_code, [])
        return {
            'entryId': entry.entry_id,
            'applied': bool(apply_result.get('applied')),
            'message': apply_result.get('message', ''),
        }

    @classmethod
    async def delete_host_entry_services(cls, query_db: AsyncSession, model: HostEntryDeleteModel) -> dict:
        """
        删除条目（两段式确认）：
        - 第一段：删库 + 清理托管区内平台写入的精确行；若存在同名手动行，返回
          needConfirm=True 与行明细，不动手动内容；
        - 第二段（confirmManual=True，此时库记录已删，靠兜底定位字段）：连手动行一并删除。
        """
        entry = await SysHostDao.get_entry_by_id(query_db, model.entry_id)
        if entry:
            target_type, agent_code = cls._normalize_target(entry.target_type, entry.agent_code)
            hostname, ip = entry.hostname, entry.ip
        else:
            # 二次确认阶段：条目已删，用兜底字段定位
            target_type, agent_code = cls._normalize_target(model.target_type, model.agent_code)
            hostname, ip = (model.hostname or '').strip().lower(), ''
            if not hostname:
                raise ValueError(f'条目不存在且缺少定位参数：entryId={model.entry_id}')
        # 1) 删数据库记录（事实源先行）
        if entry:
            await SysHostDao.delete_entry_dao(query_db, entry.entry_id)
            await query_db.commit()
            logger.info(f'Host 条目已删除: id={model.entry_id}, target={target_type}/{agent_code}, {hostname}→{ip}')
        # 2) 文件清理：目标不可达时保留待办提示，不中断删除流程
        try:
            snapshot = await cls._get_target_snapshot(target_type, agent_code)
        except RuntimeError as exc:
            return {
                'needConfirm': False,
                'manualLines': [],
                'removedManaged': False,
                'removedManual': [],
                'message': f'数据库记录已删除，但目标不可达未清理文件，可待其上线后使用"删除文件行"：{exc}',
            }
        new_texts, removed_managed, removed_manual = [None], False, []
        need_confirm = False
        lines: list[ParsedHostLine] = snapshot['lines']
        # 第一段：先查同名手动行；存在且未确认时不动文件，返回明细等待页面确认
        manual_lines = await asyncio.to_thread(find_manual_lines_by_hostname, lines, hostname)
        if manual_lines and not model.confirm_manual:
            need_confirm = True
        else:
            new_texts, removed_managed, removed_manual = await asyncio.to_thread(
                remove_entry_lines, lines, ip, hostname, bool(model.confirm_manual)
            )
        changed = bool(removed_managed or removed_manual)
        message = ''
        if changed:
            if not snapshot['writable']:
                message = '目标对 hosts 文件无写权限，文件内容未清理'
            else:
                await asyncio.to_thread(write_hosts_lines, snapshot['path'], new_texts)
                await asyncio.to_thread(flush_dns_cache)
        elif need_confirm:
            message = '数据库记录已删除；文件中还存在同名手动配置，确认后将与平台写入行一并删除'
        elif ip:
            message = '托管区内未找到平台写入行（可能已被清理）'
        logger.info(
            f'Host 删除文件清理完成: target={target_type}/{agent_code}, hostname={hostname}, '
            f'removedManaged={removed_managed}, removedManual={len(removed_manual)}, needConfirm={need_confirm}'
        )
        return {
            'needConfirm': need_confirm,
            'manualLines': manual_lines,
            'removedManaged': removed_managed,
            'removedManual': removed_manual,
            'message': message,
        }

    @classmethod
    async def apply_host_entries_services(cls, query_db: AsyncSession, apply_model) -> dict:
        """
        重新应用（增量恢复）：把数据库中该目标的全部条目按合并语义写入 hosts 文件。
        """
        target_type, agent_code = cls._normalize_target(apply_model.target_type, apply_model.agent_code)
        return await cls._apply_target_quiet(query_db, target_type, agent_code, apply_model.force_entry_ids or [])

    @classmethod
    async def _apply_target_quiet(
        cls, query_db: AsyncSession, target_type: str, agent_code: str, force_entry_ids: list[int]
    ) -> dict:
        """
        执行一次目标收敛：内部使用；异常转为结构化结果而不向上抛。
        """
        try:
            return await cls._apply_target(query_db, target_type, agent_code, force_entry_ids)
        except (RuntimeError, ValueError) as exc:
            logger.warning(f'Host 应用未完成: target={target_type}/{agent_code}, error={exc}')
            return {'applied': False, 'message': str(exc), 'merge': None, 'writable': False}

    @classmethod
    async def _apply_target(
        cls, query_db: AsyncSession, target_type: str, agent_code: str, force_entry_ids: list[int]
    ) -> dict:
        """
        对目标执行增量合并并写盘（或转发 Agent 执行）。
        :return: {applied, writable, message, merge: HostsMergeResult}
        :raises RuntimeError: Agent 不可达或转发失败
        """
        rows = await SysHostDao.get_entries_by_target(query_db, target_type, agent_code)
        entries_payload = cls._entries_payload(rows)
        if target_type == TARGET_SERVER:
            snapshot = await cls._get_local_snapshot()
            if not snapshot['writable']:
                return {'applied': False, 'writable': False, 'message': '服务端对 hosts 文件无写权限', 'merge': None}
            merge = await asyncio.to_thread(compute_merge, snapshot['lines'], entries_payload, force_entry_ids)
            original_texts = [line.raw for line in snapshot['lines']]
            new_texts = await asyncio.to_thread(apply_merge_to_lines, snapshot['lines'], merge)
            if new_texts != original_texts:
                await asyncio.to_thread(write_hosts_lines, snapshot['path'], new_texts)
                await asyncio.to_thread(flush_dns_cache)
                logger.info(
                    f'服务端 hosts 已应用: added={len(merge.added)}, enabled={len(merge.enabled)}, '
                    f'disabled={len(merge.disabled)}, conflicts={len(merge.conflicts)}'
                )
            else:
                logger.info('服务端 hosts 已是期望状态，无需写入')
            return {'applied': True, 'writable': True, 'message': '', 'merge': merge}
        # Agent 目标：转发执行，Agent 侧返回同构（snake 键）的合并结果
        if agent_code not in agent_link.agents:
            raise RuntimeError(f'Agent[{agent_code}] 离线，无法应用 hosts 配置')
        payload = await HostManageAgentService.request_agent_apply(agent_code, entries_payload, force_entry_ids)
        merge = HostsMergeResult(
            added=list(payload.get('added', [])),
            enabled=list(payload.get('enabled', [])),
            disabled=list(payload.get('disabled', [])),
            unchanged=list(payload.get('unchanged', [])),
            conflicts=list(payload.get('conflicts', [])),
        )
        logger.info(
            f'Agent hosts 应用完成: agent={agent_code}, added={len(merge.added)}, '
            f'enabled={len(merge.enabled)}, disabled={len(merge.disabled)}, conflicts={len(merge.conflicts)}'
        )
        return {'applied': True, 'writable': bool(payload.get('writable', True)), 'message': '', 'merge': merge}

    @classmethod
    async def delete_file_line_services(cls, query_db: AsyncSession, model: HostFileLineDeleteModel) -> dict:
        """
        直接删除 hosts 文件中的某一行（页面确认后的显式动作，覆盖未纳管行清理场景）。
        """
        target_type, agent_code = cls._normalize_target(model.target_type, model.agent_code)
        ip, hostname = (model.ip or '').strip(), (model.hostname or '').strip().lower()
        cls._validate_entry(ip, hostname)
        try:
            snapshot = await cls._get_target_snapshot(target_type, agent_code)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        if not snapshot['writable']:
            raise ValueError('目标对 hosts 文件无写权限，无法删除')
        new_texts, removed = await asyncio.to_thread(remove_line_exact, snapshot['lines'], ip, hostname)
        if removed:
            await asyncio.to_thread(write_hosts_lines, snapshot['path'], new_texts)
            await asyncio.to_thread(flush_dns_cache)
            logger.info(f'hosts 文件行已删除: target={target_type}/{agent_code}, {hostname}→{ip}')
        return {'removed': removed, 'message': '' if removed else '文件中未找到匹配行（可能已被删除）'}

    @classmethod
    async def get_agent_bootstrap_entries_services(cls, query_db: AsyncSession, agent_code: str) -> dict:
        """
        Agent 上线拉取：返回该 Agent 的启用条目，供其本机执行增量恢复。
        """
        agent_code = (agent_code or '').strip()
        if not agent_code:
            raise ValueError('agentCode 不能为空')
        rows = await SysHostDao.get_enabled_entries_by_target(query_db, TARGET_AGENT, agent_code)
        return {
            'agentCode': agent_code,
            'entries': [
                {'entry_id': row.entry_id, 'ip': row.ip, 'hostname': row.hostname, 'remark': row.remark or ''}
                for row in rows
            ],
        }

    @classmethod
    async def recover_server_entries(cls) -> dict:
        """
        服务端启动时的本机增量恢复：把数据库中 target=server 的条目合并到 hosts 文件。
        使用独立数据库会话（启动钩子没有请求级会话），异常只记日志不影响启动。
        会话走循环感知工厂：启动后台任务所在循环不固定，按当前循环自动选池。
        """
        async with loop_bound_session_factory()() as db:
            try:
                rows = await SysHostDao.get_entries_by_target(db, TARGET_SERVER)
                if not rows:
                    logger.info('Host 恢复跳过：服务端目标无任何配置')
                    return {'applied': False, 'message': '无配置'}
                result = await cls._apply_target(db, TARGET_SERVER, '', [])
                logger.info(
                    f'服务端 hosts 启动恢复完成: applied={result["applied"]}, '
                    f'added={len(result["merge"].added) if result.get("merge") else 0}'
                )
                return {'applied': result['applied'], 'message': result.get('message', '')}
            except Exception as exc:
                logger.warning(f'服务端 hosts 启动恢复失败（不影响启动）: error={exc}')
                return {'applied': False, 'message': str(exc)}


def _entry_to_vo_fields(row: SysHostEntry) -> dict:
    """
    ORM 条目 → 响应字段字典（驼峰别名由 VO 模型的别名生成器处理）。
    """
    return {
        'entry_id': row.entry_id,
        'target_type': row.target_type,
        'agent_code': row.agent_code,
        'ip': row.ip,
        'hostname': row.hostname,
        'remark': row.remark or '',
        'enabled': bool(row.enabled),
        'create_by': row.create_by,
        'create_time': row.create_time,
        'update_by': row.update_by,
        'update_time': row.update_time,
    }
