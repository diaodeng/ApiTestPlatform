"""ServiceNow 工单对账子服务：按工单号反查 SN 真实状态，回刷"已离开拉取过滤范围"的失联工单。

直连与历史工单均按号分批核验，在锁内局部维护外部事实、解决时间与内部状态。
对账仅观察状态，正文、附件、人员路由等完整同步仍由主拉取负责。
只有跟随模式使用历史单终态名单及历史单兜底状态。

外部状态模式按 SN/表格当前待处理范围和本地待补偿记录收集候选，旧映射模式保留终态降频。

写库动作支持 dryRun 演练模式（只记录将对账出的动作，不写库），上线先演练观察差集。
"""

import asyncio
from datetime import datetime, timedelta
from time import perf_counter
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_reconcile_sheet_dao import sheet_only_numbers
from modules.ticket.dao.ticket_service_now_reconcile_dao import (
    SnowReconcileCandidate,
    SnowReconcileFocus,
    TicketServiceNowReconcileDao,
)
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_external_group_scope_service import TicketExternalGroupScopeService
from modules.ticket.service.sync.ticket_external_reconcile_sheet_service import TicketExternalReconcileSheetService
from modules.ticket.service.sync.ticket_pull_rotation_service import TicketPullRotationService
from modules.ticket.service.sync.ticket_snow_reconcile_observation_service import TicketSnowReconcileObservationService
from modules.ticket.service.sync.ticket_snow_reconcile_scope_service import TicketSnowReconcileScopeService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_reconcile_number_util import base_number, terminal_states
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil


class TicketServiceNowReconcileService:
    """
    ServiceNow 工单对账服务（独立子服务，定时任务与手动触发共用）。

    与拉取服务的关系：只复用拉取服务的公开能力（凭证解析形态、记录转换、单条入库），
    不反向依赖；对账查询刻意不带 queryOverride/增量窗口（这是与拉取链路的本质区别）。
    """

    # 工单号前缀 → SN 表名映射（对账反查按表分批 numberIN）
    TABLE_PREFIX_BY_NAME = {
        "incident": "INC",
        "sc_task": "SCTASK",
    }
    # 摘要样例上限：dryRun 与审计日志只保留前 N 条明细，防大差集刷爆日志
    MAX_SUMMARY_SAMPLES = 20

    @classmethod
    def run_service_now_reconcile_services(
        cls,
        db: Session,
        *,
        trigger_source: str,
        current_user: CurrentUserModel | None = None,
        service_now_reconcile_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        执行 ServiceNow 工单对账：候选单按号反查 SN，回刷失联状态。

        :param db: 数据库会话。
        :param trigger_source: 触发来源，支持 manual/scheduler。
        :param current_user: 当前用户，定时任务场景可为空（用 system 用户）。
        :param service_now_reconcile_override: 任务级覆盖配置（支持 reconcile 嵌套或平铺写法）。
        :return: 执行结果摘要。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        pull_config = TicketSyncConfigService.normalize_service_now_pull_config(config.get("snowPull"))
        reconcile_config = pull_config.get("reconcile") or {}
        # 任务级覆盖：嵌套 reconcile 对象或平铺驼峰/下划线键，覆盖后重新归一化兜底
        if isinstance(service_now_reconcile_override, dict) and service_now_reconcile_override:
            nested = (
                service_now_reconcile_override.get("reconcile")
                if isinstance(service_now_reconcile_override.get("reconcile"), dict)
                else service_now_reconcile_override
            )
            merged = {**reconcile_config, **(nested or {})}
            reconcile_config = TicketSyncConfigService.normalize_service_now_reconcile_config(merged)
        # 强制状态同步（任务参数 forceStatusSync）：不入 reconcile 归一化白名单，单独从覆盖里读，
        # 守卫跳过"文本未变化"拦截（订正/修复场景，snow_pull 来源单与 legacy 单双轨同口径）
        override_force = (
            service_now_reconcile_override.get("forceStatusSync")
            if isinstance(service_now_reconcile_override, dict)
            else None
        )
        if (
            override_force is None
            and isinstance(service_now_reconcile_override, dict)
            and isinstance(service_now_reconcile_override.get("reconcile"), dict)
        ):
            override_force = service_now_reconcile_override["reconcile"].get("forceStatusSync")
        force_status_sync = SyncUtil.to_bool(override_force, False)

        summary: dict[str, Any] = {
            "triggerSource": trigger_source,
            "skipped": False,
            "dryRun": bool(reconcile_config.get("dryRun")),
            "probedCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "missingSetCount": 0,
            "legacyClosedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
            "samples": [],
        }

        # 配置完整性检查：对账可独立于 snowPull.enabled 运行（凭证与实例地址共用）
        enabled_check_errors: list[str] = []
        if not reconcile_config.get("enabled"):
            logger.info(f"ServiceNow 工单对账已跳过: reconcile.enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "ServiceNow 对账未启用"}
        if not str(pull_config.get("instanceUrl") or "").strip():
            enabled_check_errors.append("instanceUrl")
        if not str(pull_config.get("credentialBindingId") or "").strip():
            enabled_check_errors.append("credentialBindingId")
        if (force_status_sync or pull_config.get("handlingMode") != "external") and not reconcile_config.get(
            "candidateStatuses"
        ):
            enabled_check_errors.append("reconcile.candidateStatuses")
        if enabled_check_errors:
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": f"ServiceNow 对账配置不完整: {', '.join(enabled_check_errors)}",
                "configErrors": enabled_check_errors,
            }

        instance_url = str(pull_config.get("instanceUrl") or "").strip().rstrip("/")
        try:
            auth_headers = CredentialResolveService.resolve_http_headers_sync(
                db,
                pull_config.get("credentialBindingId"),
                target_url=instance_url,
            )
        except Exception as exc:
            logger.error(
                f"ServiceNow 对账凭证绑定解析失败: binding_id={pull_config.get('credentialBindingId')}, error={exc}"
            )
            summary["failedCount"] += 1
            summary["failures"].append({"reason": "credential_resolve_failed", "detail": str(exc)})
            return summary
        request_headers = {"Accept": "application/json", "User-Agent": "api-test-platform-snow-reconcile/1.0"}
        request_headers.update(auth_headers)

        # 对账范围、状态决策和回写使用同一份本轮配置。
        observation_config = {**config, "snowPull": {**pull_config, "reconcile": reconcile_config}}
        db.rollback()
        try:
            # 显式强制订正保留历史候选口径；日常外部模式由客户状态名单确定关注范围。
            required = None if force_status_sync else TicketSnowReconcileScopeService.required_statuses(pull_config)
        except Exception as exc:
            logger.exception(f"SN 对账客户状态范围查询失败: error={exc}")
            summary["failedCount"] += 1
            summary["failures"].append({"reason": "active_scope_failed", "detail": str(exc)})
            return summary

        try:
            bitable_pending = (
                asyncio.run(
                    TicketExternalReconcileSheetService.read_pending(
                        observation_config,
                        sg=False,
                    )
                )
                if required is not None
                else frozenset()
            )
        except Exception as exc:
            logger.exception(f"SN表格候选读取失败，继续核验库内工单: error={exc}")
            summary["failedCount"] += 1
            summary["failures"].append({"reason":"sheet_scope_failed","detail":str(exc)})
            bitable_pending = frozenset()

        # 对账遍历所有已配置表（含未启用拉取的表：表停拉后存量单仍需闭环终态）
        for table_config in pull_config.get("tables") or []:
            table = str((table_config or {}).get("table") or "").strip()
            if not table:
                continue
            if not table_config.get("enabled"):
                logger.info(f"ServiceNow 对账覆盖未启用拉取的表: table={table}（存量单仍参与终态回刷）")
            try:
                focus = None
                prefix = cls.TABLE_PREFIX_BY_NAME.get(table)
                if required is not None and prefix:
                    remote_pending = frozenset()
                    # 空业务范围不能无限制查询 SN；停拉表仍按本地及表格在办单按号核验。
                    if table_config.get("enabled") and table_config.get("queryOverride"):
                        remote_pending = TicketSnowReconcileScopeService.read_remote_pending(
                            table=table,
                            prefix=prefix,
                            table_config=table_config,
                            required=required,
                            instance_url=instance_url,
                            headers=request_headers,
                        )
                    else:
                        logger.info(f"SN 对账远端在办范围跳过: table={table}, 未启用或未配置业务查询")
                    table_pending = frozenset(no for no in bitable_pending if no.startswith(prefix))
                    focus = SnowReconcileFocus(
                        remote_pending | table_pending, required, terminal_states(pull_config), table_pending
                    )
                    logger.info(
                        f"SN 对账客户状态范围: table={table}, remote={len(remote_pending)}, "
                        f"bitable={len(table_pending)}, union={len(focus.ticket_nos)}"
                    )
                table_summary = cls._reconcile_single_table(
                    db,
                    table=table,
                    table_config=table_config,
                    pull_config=pull_config,
                    reconcile_config=reconcile_config,
                    instance_url=instance_url,
                    request_headers=request_headers,
                    config=observation_config,
                    force_status_sync=force_status_sync,
                    focus=focus,
                )
                cls._merge_summary(summary, table_summary)
            except Exception as exc:
                # 包含 DB 连接超时或失效事务，先回滚再处理下一张表。
                db.rollback()
                logger.exception(f"ServiceNow 对账单表失败: table={table}, error={exc}")
                summary["failedCount"] += 1
                summary["failures"].append({"table": table, "reason": str(exc)})

        logger.info(
            f"ServiceNow 工单对账完成: trigger={trigger_source}, dryRun={summary['dryRun']}, "
            f"probed={summary.get('probedCount')} synced={summary.get('syncedCount')} "
            f"legacyClosed={summary.get('legacyClosedCount')} missingSet={summary.get('missingSetCount')} "
            f"skipped={summary.get('skippedCount')} failed={summary.get('failedCount')}"
        )
        return summary

    @classmethod
    def _merge_summary(cls, summary: dict[str, Any], table_summary: dict[str, Any]) -> None:
        """把单表对账摘要合并进总摘要（累加计数、合并原因与失败明细）。"""
        for count_key in (
            "probedCount",
            "syncedCount",
            "skippedCount",
            "missingSetCount",
            "legacyClosedCount",
            "failedCount",
        ):
            summary[count_key] = int(summary.get(count_key) or 0) + int(table_summary.get(count_key) or 0)
        for reason, count in (table_summary.get("skipReasons") or {}).items():
            summary["skipReasons"][reason] = int(summary["skipReasons"].get(reason) or 0) + int(count)
        summary.setdefault("failures", []).extend(table_summary.get("failures") or [])
        summary.setdefault("samples", []).extend(table_summary.get("samples") or [])
        summary["samples"] = summary["samples"][: cls.MAX_SUMMARY_SAMPLES]

    @classmethod
    def _reconcile_single_table(
        cls,
        db: Session,
        *,
        table: str,
        table_config: dict[str, Any],
        pull_config: dict[str, Any],
        reconcile_config: dict[str, Any],
        instance_url: str,
        request_headers: dict[str, str],
        config: dict[str, Any],
        force_status_sync: bool = False,
        focus: SnowReconcileFocus | None = None,
    ) -> dict[str, Any]:
        """按批次执行候选查询、远端状态和范围查询、短事务更新及飞书批量回写。"""
        summary = {
            "probedCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "missingSetCount": 0,
            "legacyClosedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
            "samples": [],
        }
        prefix = cls.TABLE_PREFIX_BY_NAME.get(table)
        if not prefix:
            summary["skipReasons"]["table_prefix_unregistered"] = 1
            return summary
        batch_size = min(max(int(reconcile_config.get("batchSize") or 50), 1), 200)
        candidate_started = perf_counter()
        candidates = cls._collect_reconcile_candidates(
            db,
            prefix=prefix,
            candidate_statuses=reconcile_config.get("candidateStatuses") or [],
            min_age_minutes=int(reconcile_config.get("minAgeMinutes") or 0),
            legacy_enabled=bool(reconcile_config.get("legacyEnabled")),
            reconcile_config=reconcile_config,
            focus=focus,
        )
        db.rollback()
        logger.info(
            f"ServiceNow 对账候选收集完成: table={table}, candidates={len(candidates)}, batch={batch_size}, "
            f"elapsedMs={int((perf_counter() - candidate_started) * 1000)}"
        )
        dry_run = bool(reconcile_config.get("dryRun"))
        # 仅表格工单独立分批，不把本轮因轮转而未选中的数据库工单当作缺失。
        if focus and focus.sheet_numbers:
            available = sheet_only_numbers(db, focus.sheet_numbers)
            db.rollback()
            rotation = {**pull_config, "sheetScope": table, "dryRun": dry_run}
            limit = min(max(SyncUtil.safe_int(reconcile_config.get("maxCandidates")) or 500, 1), 5000)
            selected = TicketExternalReconcileSheetService.select_batch(available, rotation, limit, len(candidates))
            standalone = [entry.ticket_no for entry in selected]
            candidates = candidates[: limit - len(standalone)]
            for offset in range(0, len(standalone), batch_size):
                numbers = standalone[offset : offset + batch_size]
                try:
                    found = cls._probe_scoped(numbers, table, table_config, batch_size, instance_url, request_headers)
                    states = {}
                    for number, row in found.items():
                        facts = TicketExternalFactsService.refresh_customer_status(
                            {
                                "snowTable": table,
                                "ticketStatus": TicketExternalFactsService.text(row["state"]),
                                "externalGroupInScope": row.get("externalGroupInScope"),
                            }
                        )
                        states[number] = facts["customerExternalStatus"]
                    summary["probedCount"] += len(numbers)
                    summary["skippedCount"] += len(numbers) - len(found)
                    logger.info(
                        f"SN仅表格核验: table={table}, found={len(found)}, "
                        f"保留未找到={len(numbers) - len(found)}, dryRun={dry_run}"
                    )
                    if not dry_run:
                        summary["failedCount"] += TicketExternalReconcileSheetService.write_confirmed(
                            config, states, sg=False
                        )
                except Exception as exc:
                    summary["failedCount"] += len(numbers)
                    summary["failures"].append({"table": table, "reason": str(exc)})
                    logger.exception(f"SN仅表格核验失败: table={table}, error={exc}")
            if len(available) > len(selected):
                TicketPullRotationService.advance(rotation, selected)
        for offset in range(0, len(candidates), batch_size):
            batch = candidates[offset : offset + batch_size]
            batch_started = perf_counter()
            try:
                records = cls._probe_scoped(
                    [item.ticket_no for item in batch], table, table_config, batch_size, instance_url, request_headers
                )
                probe_ms = int((perf_counter() - batch_started) * 1000)
                summary["probedCount"] += len(batch)
                if dry_run:
                    for item in batch:
                        found = item.ticket_no in records
                        action = "snow_pull_sync" if found and item.tracked else "legacy_probe"
                        if found and item.tracked:
                            summary["syncedCount"] += 1
                        elif not found and base_number(item.ticket_no) != item.ticket_no:
                            action = "suffix_not_found"
                        elif not found and item.tracked and not item.terminal:
                            action = "transfered"
                            summary["missingSetCount"] += 1
                        if len(summary["samples"]) < cls.MAX_SUMMARY_SAMPLES:
                            summary["samples"].append({"ticketNo": item.ticket_no, "action": action})
                    continue
                db_started = perf_counter()
                observations = TicketSnowReconcileObservationService.apply_batch(
                    db,
                    candidates=batch,
                    records=records,
                    table=table,
                    config=config,
                    force=force_status_sync,
                )
                db_ms = int((perf_counter() - db_started) * 1000)
            except Exception as exc:
                db.rollback()
                summary["failedCount"] += len(batch)
                summary["failures"].append({"table": table, "batchOffset": offset, "reason": str(exc)})
                logger.exception(f"SN对账批次失败: table={table}, offset={offset}, count={len(batch)}, error={exc}")
                continue

            by_id = {item.ticket_id: item for item in batch}
            summary["skippedCount"] += len(batch) - len(observations)
            for observation in observations:
                item = by_id[observation.ticket.ticket_id]
                if observation.transferred:
                    summary["missingSetCount"] += 1
                elif item.tracked and item.ticket_no in records:
                    summary["syncedCount"] += 1
                elif not item.tracked and observation.internal_changed:
                    key = "legacyClosedCount" if item.ticket_no in records else "missingSetCount"
                    summary[key] += 1
            # 无论数据库状态是否变化，都核验目标列，补偿历史的回写失败。
            write_started = perf_counter()
            try:
                results = TicketSnowReconcileObservationService.writeback_observations(db, observations, config)
                for item in observations:
                    ticket = item.ticket
                    result = results.get(ticket.ticket_id)
                    if result and result.failed:
                        summary["failedCount"] += 1
                        summary["failures"].append({"ticketNo": ticket.ticket_no, "reason": result.reason})
                        logger.warning(f"SN对账字段回写失败: no={ticket.ticket_no}, reason={result.reason}")
            except Exception as exc:
                db.rollback()
                summary["failedCount"] += len(observations)
                summary["failures"].append({"table": table, "batchOffset": offset, "reason": str(exc)})
                logger.exception(f"SN对账回写阶段失败: table={table}, offset={offset}, error={exc}")
            logger.info(
                f"SN对账批次完成: table={table}, offset={offset}, observed={len(observations)}, "
                f"probeMs={probe_ms}, dbMs={db_ms}, writebackMs={int((perf_counter() - write_started) * 1000)}, "
                f"elapsedMs={int((perf_counter() - batch_started) * 1000)}"
            )
        return summary

    @classmethod
    def _collect_reconcile_candidates(
        cls,
        db: Session,
        *,
        prefix: str,
        candidate_statuses: list[str],
        min_age_minutes: int,
        legacy_enabled: bool,
        reconcile_config: dict[str, Any] | None = None,
        focus: SnowReconcileFocus | None = None,
    ) -> list[SnowReconcileCandidate]:
        """收集有界候选，已跟踪 SN 跨内部状态对账，legacy 只参与配置的活动/终态。"""
        settings = reconcile_config or {}
        terminal_statuses = settings.get("terminalStatuses", ["closed", "rejected"])
        terminal_statuses = terminal_statuses if isinstance(terminal_statuses, list) else ["closed", "rejected"]
        statuses = list(dict.fromkeys([*candidate_statuses, *terminal_statuses]))
        max_candidates = min(max(SyncUtil.safe_int(settings.get("maxCandidates")) or 500, 1), 5000)
        terminal_hours = min(max(SyncUtil.safe_int(settings.get("terminalRecheckHours")) or 24, 1), 720)
        cutoff = datetime.now() - timedelta(minutes=min_age_minutes) if min_age_minutes > 0 else None
        return TicketServiceNowReconcileDao.list_candidates(
            db,
            prefix=prefix,
            statuses=statuses,
            cutoff=cutoff,
            legacy_enabled=legacy_enabled,
            limit=max_candidates,
            terminal_statuses=terminal_statuses,
            terminal_cutoff=(datetime.now() - timedelta(hours=terminal_hours)).isoformat(timespec="seconds"),
            focus=focus,
        )

    @classmethod
    def _probe_scoped(cls, numbers, table, table_config, batch_size, instance_url, headers):
        """原号优先；完整响应中缺失的字母尾号仅补查一次，按真实编号确认组范围。"""
        options = {"table": table, "batch_size": batch_size, "instance_url": instance_url, "request_headers": headers}
        found = cls._probe_service_now_records(candidate_nos=numbers, **options)
        retry = sorted({base_number(n) for n in numbers if n not in found} - set(numbers))
        if retry:
            logger.info(f"SN对账去字母后缀复查: table={table}, count={len(retry)}")
            found.update(cls._probe_service_now_records(candidate_nos=retry, **options))
        scoped = TicketExternalGroupScopeService.confirm_records(
            records=list(found.values()),
            query_override=table_config.get("queryOverride"),
            instance_url=instance_url,
            table=table,
            headers=headers,
        )
        by_number = {str(row["number"]): row for row in scoped}
        return {n: by_number[key] for n in numbers if (key := n if n in found else base_number(n)) in by_number}

    @classmethod
    def _probe_service_now_records(
        cls,
        *,
        table: str,
        candidate_nos: list[str],
        batch_size: int,
        instance_url: str,
        request_headers: dict[str, str],
    ) -> dict[str, dict[str, Any]]:
        """
        分批 numberIN 反查 SN 真实记录。

        :return: {工单号: SN 记录}（查不到的工单号不在结果中）。
        """
        records_by_no: dict[str, dict[str, Any]] = {}
        for start in range(0, len(candidate_nos), batch_size):
            batch = candidate_nos[start : start + batch_size]
            query = f"numberIN{','.join(batch)}"
            try:
                records, _has_more = ServiceNowTableApiUtil.request_list(
                    instance_url=instance_url,
                    table=table,
                    query=query,
                    page_size=batch_size,
                    offset=0,
                    headers=request_headers,
                    fields="sys_id,number,state,assignment_group,assigned_to,sys_updated_on,resolved_at,closed_at",
                    display_value=True,
                )
            except Exception as exc:
                # 批次查询失败：该批工单按"本轮不可判"跳过，不误判为缺失（缺失判定必须以查到为依据）
                logger.error(f"ServiceNow 对账反查批次失败: table={table}, batch_size={len(batch)}, error={exc}")
                raise
            for record in records:
                number = str(record.get("number") or "").strip()
                if number not in batch or number in records_by_no or not str(record.get("state") or "").strip():
                    raise ValueError("SN 对账结果缺少有效工单号或状态、重复或超出本批范围，禁止判定转出")
                records_by_no[number] = record
            if _has_more and not all(number in records_by_no for number in batch):
                raise ValueError("SN 对账查询存在未读分页，禁止判定转出")
        return records_by_no
