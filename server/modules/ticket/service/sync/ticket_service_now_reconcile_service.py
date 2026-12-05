"""ServiceNow 工单对账子服务：按工单号反查 SN 真实状态，回刷"已离开拉取过滤范围"的失联工单。

背景（设计见 wiki/features/ticket-snow-pull-design.md 对账章节）：
snowPull 日常增量按 queryOverride 过滤 + sys_updated_on 窗口拉取，工单一旦在 SN 侧
转出过滤范围（返给用户 Resolved、关闭 Closed/Canceled、改组），拉取链路永远看不到它，
内部状态就冻结在工作态（处理中/待验证等），永远到不了返给用户/已关闭。

对账思路（方案 B'）：拿内部"候选状态"的 SN 来源工单号，按 numberIN 直接反查 SN
（不带任何组/状态过滤，SN 一定返回真实状态），命中则把真实状态回刷：
- snowPull 来源单（extra_data 含 service_now_pull 标记）：走完整入库管线
  （build sync object → 快照/冲突去重 → sync_external_ticket → 延后后处理），状态映射、
  人员规则（含状态槽位）全复用既有链路；
- legacy 来源单（多维表格等历史链路入库，无 service_now_pull 标记）：仅终态回刷——
  SN 标准状态只有 6 档，无法表达业务细粒度状态，为防"客户验收 Pending"这类
  wait_verify 状态被 SN 的 Resolved 打粗成 wait_user，只有状态映射结果落在
  legacyFinalStatuses（默认 closed）时才直接改状态（不动其他字段）；
- 反查不到（SN 侧被删等极端场景）：置 reconcile.missingStatus（默认 wait_user）。

写库动作支持 dryRun 演练模式（只记录将对账出的动作，不写库），上线先演练观察差集。
"""
from datetime import datetime, timedelta
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketStatusHistory
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from modules.ticket.service.sync.ticket_sync_status_guard_service import TicketSyncStatusGuardService
from modules.ticket.util.sync_util import SyncUtil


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
        if not reconcile_config.get("candidateStatuses"):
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

        # legacy 终态判定依赖全局 statusMappings（SN 状态文本 → 内部状态码），词汇完全配置化
        status_mappings = config.get("statusMappings") if isinstance(config.get("statusMappings"), list) else []
        fallback_user = current_user or TicketServiceNowPullService.build_system_current_user()
        deferred_current_user_payload = (
            TicketServiceNowPullService.build_system_current_user_payload()
            if current_user is None
            else TicketServiceNowPullService.normalize_current_user_payload(current_user.model_dump())
        )
        # 必填字段派生与拉取链路同源（影响 build sync object 的必填校验口径）
        required_fields = (
            TicketSyncConfigService.derive_snow_required_fields_from_external_field_model(
                config.get("externalFieldModel")
            )
            or TicketSyncConfigService.derive_required_fields_from_external_field_model(
                config.get("externalFieldModel")
            )
        )

        # 对账遍历所有已配置表（含未启用拉取的表：表停拉后存量单仍需闭环终态）
        for table_config in pull_config.get("tables") or []:
            table = str((table_config or {}).get("table") or "").strip()
            if not table:
                continue
            if not table_config.get("enabled"):
                logger.info(f"ServiceNow 对账覆盖未启用拉取的表: table={table}（存量单仍参与终态回刷）")
            try:
                table_summary = cls._reconcile_single_table(
                    db,
                    table=table,
                    table_config=table_config,
                    pull_config=pull_config,
                    reconcile_config=reconcile_config,
                    status_mappings=status_mappings,
                    instance_url=instance_url,
                    request_headers=request_headers,
                    required_fields=required_fields,
                    fallback_user=fallback_user,
                    deferred_current_user_payload=deferred_current_user_payload,
                    summary=summary,
                )
                cls._merge_summary(summary, table_summary)
            except Exception as exc:
                # 表级异常（网络/认证等）：记入摘要后结束该表，不阻断其他表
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
        status_mappings: list[dict[str, Any]],
        instance_url: str,
        request_headers: dict[str, str],
        required_fields: list[str] | None,
        fallback_user: CurrentUserModel,
        deferred_current_user_payload: dict[str, Any],
        summary: dict[str, Any],
    ) -> dict[str, Any]:
        """
        对账单张 SN 表：收集候选单 → 分批 numberIN 反查 → 按来源双轨回刷。

        :return: 该表的执行摘要。
        """
        table_summary: dict[str, Any] = {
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
            # 未登记前缀的表无法从工单号判定归属，跳过并告警（新表需登记映射）
            logger.warning(f"ServiceNow 对账跳过未登记前缀映射的表: table={table}")
            table_summary["skipReasons"]["table_prefix_unregistered"] = 1
            return table_summary

        candidate_statuses = reconcile_config.get("candidateStatuses") or []
        batch_size = int(reconcile_config.get("batchSize") or 50)
        candidates = cls._collect_reconcile_candidates(
            db,
            prefix=prefix,
            candidate_statuses=candidate_statuses,
            min_age_minutes=int(reconcile_config.get("minAgeMinutes") or 0),
            legacy_enabled=bool(reconcile_config.get("legacyEnabled")),
        )
        table_summary["probedCount"] = len(candidates)
        if not candidates:
            return table_summary
        logger.info(f"ServiceNow 对账候选收集完成: table={table}, candidates={len(candidates)}")

        # 分批 numberIN 反查（刻意不带 queryOverride/窗口：对账语义就是"无视过滤条件的真实状态"）
        records_by_no = cls._probe_service_now_records(
            table=table,
            candidate_nos=[item["ticketNo"] for item in candidates],
            batch_size=batch_size,
            instance_url=instance_url,
            request_headers=request_headers,
        )

        for candidate in candidates:
            ticket_no = candidate["ticketNo"]
            record = records_by_no.get(ticket_no)
            try:
                if record is None:
                    # 反查不到：SN 侧已删除等极端场景，置配置的兜底状态
                    cls._apply_missing_status(
                        db,
                        candidate=candidate,
                        reconcile_config=reconcile_config,
                        dry_run=bool(reconcile_config.get("dryRun")),
                        summary=table_summary,
                    )
                elif candidate["source"] == "snow_pull":
                    # snowPull 来源单：走完整入库管线（状态映射/人员规则/快照去重/后处理全复用）
                    TicketServiceNowPullService.sync_single_record(
                        db,
                        record=record,
                        table=table,
                        pull_config=pull_config,
                        table_config=table_config,
                        automation_model=None,
                        required_fields=required_fields,
                        fallback_user=fallback_user,
                        deferred_current_user_payload=deferred_current_user_payload,
                        force_sync=False,
                        summary=table_summary,
                    )
                else:
                    # legacy 来源单（多维表格等）：仅终态回刷，防 SN 标准状态打粗业务细粒度状态
                    cls._apply_legacy_final_status(
                        db,
                        candidate=candidate,
                        record=record,
                        reconcile_config=reconcile_config,
                        status_mappings=status_mappings,
                        dry_run=bool(reconcile_config.get("dryRun")),
                        summary=table_summary,
                    )
            except Exception as exc:
                logger.exception(f"ServiceNow 对账单条处理失败: table={table}, ticket_no={ticket_no}, error={exc}")
                table_summary["failedCount"] += 1
                table_summary["failures"].append({"ticketNo": ticket_no, "table": table, "reason": str(exc)})
        return table_summary

    @classmethod
    def _collect_reconcile_candidates(
        cls,
        db: Session,
        *,
        prefix: str,
        candidate_statuses: list[str],
        min_age_minutes: int,
        legacy_enabled: bool,
    ) -> list[dict[str, Any]]:
        """
        收集对账候选工单（内部库，只查轻量列，不拉 extra_data 大字段）。

        双轨来源判定：extra_data 含 service_now_pull 标记 → snow_pull 来源；
        否则（多维表格等历史链路）→ legacy 来源。

        :return: [{"ticketId", "ticketNo", "status", "source"}]。
        """
        cutoff = datetime.now() - timedelta(minutes=min_age_minutes) if min_age_minutes > 0 else None
        # 基础过滤：未删除 + 候选状态白名单 + 工单号前缀（判定 SN 表归属）+ 保护期
        base_filters = [
            Ticket.del_flag == "0",
            Ticket.status.in_(candidate_statuses),
            Ticket.ticket_no.like(f"{prefix}%"),
        ]
        if cutoff is not None:
            base_filters.append(Ticket.update_time < cutoff)
        like_snow_pull = Ticket.extra_data.like("%service_now_pull%")

        snow_pull_rows = (
            db.query(Ticket.ticket_id, Ticket.ticket_no, Ticket.status)
            .filter(*base_filters, like_snow_pull)
            .all()
        )
        candidates: list[dict[str, Any]] = [
            {"ticketId": row.ticket_id, "ticketNo": row.ticket_no, "status": row.status, "source": "snow_pull"}
            for row in snow_pull_rows
        ]
        if legacy_enabled:
            legacy_rows = (
                db.query(Ticket.ticket_id, Ticket.ticket_no, Ticket.status)
                .filter(*base_filters, ~like_snow_pull)
                .all()
            )
            candidates.extend(
                {"ticketId": row.ticket_id, "ticketNo": row.ticket_no, "status": row.status, "source": "legacy"}
                for row in legacy_rows
            )
        return candidates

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
            batch = candidate_nos[start: start + batch_size]
            query = f"numberIN{','.join(batch)}"
            try:
                records, _has_more = TicketServiceNowPullService.request_service_now_records(
                    instance_url=instance_url,
                    table=table,
                    query=query,
                    page_size=batch_size,
                    offset=0,
                    headers=request_headers,
                )
            except Exception as exc:
                # 批次查询失败：该批工单按"本轮不可判"跳过，不误判为缺失（缺失判定必须以查到为依据）
                logger.error(f"ServiceNow 对账反查批次失败: table={table}, batch_size={len(batch)}, error={exc}")
                raise
            for record in records:
                number = str(record.get("number") or "").strip()
                if number:
                    records_by_no[number] = record
        return records_by_no

    @classmethod
    def _apply_missing_status(
        cls,
        db: Session,
        *,
        candidate: dict[str, Any],
        reconcile_config: dict[str, Any],
        dry_run: bool,
        summary: dict[str, Any],
    ) -> None:
        """
        反查不到工单的处理：置配置的兜底状态（missingStatus，留空则跳过）。
        """
        missing_status = str(reconcile_config.get("missingStatus") or "").strip()
        if not missing_status:
            prior = int(summary["skipReasons"].get("missing_status_empty") or 0)
            summary["skipReasons"]["missing_status_empty"] = prior + 1
            return
        current_status = str(candidate.get("status") or "").strip()
        if current_status == missing_status:
            prior = int(summary["skipReasons"].get("missing_status_same") or 0)
            summary["skipReasons"]["missing_status_same"] = prior + 1
            return
        reason = f"SN对账: SN侧反查未找到该工单({candidate['ticketNo']})，自动置为兜底状态"
        if dry_run:
            summary["missingSetCount"] += 1
            summary["samples"].append(
                {
                    "ticketNo": candidate["ticketNo"],
                    "source": candidate["source"],
                    "action": "missing",
                    "to": missing_status,
                }
            )
            return
        # missing 置态不走状态守卫（SN 侧查不到工单本身即状态信号）；沉淀空 state 保持口径连续
        cls._apply_direct_status_update(
            db, candidate=candidate, new_status=missing_status, reason=reason, sn_state_text=""
        )
        summary["missingSetCount"] += 1
        summary["samples"].append(
            {
                "ticketNo": candidate["ticketNo"],
                "source": candidate["source"],
                "action": "missing",
                "to": missing_status,
            }
        )

    @classmethod
    def _apply_legacy_final_status(
        cls,
        db: Session,
        *,
        candidate: dict[str, Any],
        record: dict[str, Any],
        reconcile_config: dict[str, Any],
        status_mappings: list[dict[str, Any]],
        dry_run: bool,
        summary: dict[str, Any],
    ) -> None:
        """
        legacy 来源单（多维表格等历史链路）的终态回刷：
        SN state 文本走 statusMappings 映射，结果落在 legacyFinalStatuses 名单内才直接改状态。

        不走完整入库管线的原因：SN 标准状态只有 6 档，完整管线会把多维表格维护的
        业务细粒度状态（如 wait_verify 客户验收挂起）打粗；终态回刷只动 status 一个字段。
        """
        legacy_final_statuses = reconcile_config.get("legacyFinalStatuses") or []
        state_text = str(record.get("state") or "").strip()
        resolved_status = TicketSyncFieldMappingService.resolve_status_by_external_value(
            status_text=state_text,
            status_mappings=status_mappings,
        )
        resolved_status = str(resolved_status or "").strip()
        current_status = str(candidate.get("status") or "").strip()
        if not resolved_status or resolved_status not in legacy_final_statuses:
            # 未落在终态名单（如 Resolved）：跳过，保留多维表格侧细粒度状态
            prior = int(summary["skipReasons"].get("legacy_not_final") or 0)
            summary["skipReasons"]["legacy_not_final"] = prior + 1
            return
        if resolved_status == current_status:
            prior = int(summary["skipReasons"].get("legacy_status_same") or 0)
            summary["skipReasons"]["legacy_status_same"] = prior + 1
            return
        # SN 状态文本变更守卫：上次对账已回刷过相同 state（snowReconcile.lastSnState 沉淀）且
        # 内部状态被人工改过时，不再用 SN 旧终态复写内部状态；SN state 真的变化才回刷。
        # 守卫判定需要存量实体的 extra_data（candidate dict 只有 status 字段），此处回查一次；
        # db 会话不可用（单测桩场景）时保守放行，不影响演练记录动作的既有语义。
        guard_keep = False
        if db is not None:
            guard_ticket = TicketDao.get_ticket_by_id_sync(db, candidate["ticketId"])
            guard_keep, _guard_reason, _guard_previous_state = (
                TicketSyncStatusGuardService.evaluate_reconcile_flow(
                    ticket=guard_ticket,
                    sn_state_text=state_text,
                )
            )
        if guard_keep:
            prior = int(summary["skipReasons"].get("legacy_guard_keep_internal") or 0)
            summary["skipReasons"]["legacy_guard_keep_internal"] = prior + 1
            logger.info(
                f"SN对账状态守卫拦截 legacy 终态复写: ticket_no={candidate['ticketNo']}, "
                f"SN state 未变化({state_text!r}), 保留内部状态({current_status!r})"
            )
            return
        reason = f"SN对账: SN侧状态为 {state_text or '空'}（legacy终态回刷），自动置为 {resolved_status}"
        if dry_run:
            summary["legacyClosedCount"] += 1
            summary["samples"].append(
                {
                    "ticketNo": candidate["ticketNo"],
                    "source": candidate["source"],
                    "action": "legacy_final",
                    "from": current_status,
                    "to": resolved_status,
                    "snState": state_text,
                }
            )
            return
        cls._apply_direct_status_update(
            db,
            candidate=candidate,
            new_status=resolved_status,
            reason=reason,
            sn_state_text=state_text,
        )
        summary["legacyClosedCount"] += 1
        summary["samples"].append(
            {
                "ticketNo": candidate["ticketNo"],
                "source": candidate["source"],
                "action": "legacy_final",
                "from": current_status,
                "to": resolved_status,
                "snState": state_text,
            }
        )

    @classmethod
    def _apply_direct_status_update(
        cls,
        db: Session,
        *,
        candidate: dict[str, Any],
        new_status: str,
        reason: str,
        sn_state_text: str = "",
        status_guard_kept: bool = False,
    ) -> None:
        """
        对账直改状态（不走入库管线）：更新 status + 审计 extra_data.snowReconcile +
        关闭旧状态历史并写入新状态段（与工单服务状态流转同口径）。

        :param sn_state_text: 本次对账读到的 SN state 文本，沉淀进 snowReconcile.lastSnState
            供下次守卫比较（SN 状态文本变更守卫的判定依据）。
        :param status_guard_kept: 本次守卫是否拦截（missing 置态场景恒为 False）。
        """
        ticket = TicketDao.get_ticket_by_id_sync(db, candidate["ticketId"])
        if ticket is None:
            logger.warning(f"SN对账直改状态失败: 工单不存在 ticket_id={candidate['ticketId']}")
            return
        previous_status = str(ticket.status or "").strip()
        now = datetime.now()
        extra_data = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        reconcile_audit = extra_data.get("snowReconcile") if isinstance(extra_data.get("snowReconcile"), dict) else {}
        reconcile_audit = {
            **reconcile_audit,
            "fromStatus": previous_status,
            "toStatus": new_status,
            "reason": reason,
            "probedAt": SyncUtil.now_iso(),
        }
        # 守卫口径连续性：无论本次是否回刷，都沉淀本次 SN state 文本，保证下次比较用的是最近一次探查值
        reconcile_audit = TicketSyncStatusGuardService.build_reconcile_audit_patch(
            base_audit=reconcile_audit,
            sn_state_text=sn_state_text,
            kept_internal=status_guard_kept,
        )
        extra_data["snowReconcile"] = reconcile_audit
        TicketDao.update_ticket_sync(db, ticket.ticket_id, {"status": new_status, "extra_data": extra_data})
        # 状态历史：先关闭当前未结束段（结算停留时长），再写入对账置态新段（operator=system）
        TicketDao.close_open_status_history_sync(db, ticket.ticket_id, now)
        TicketDao.add_status_history_sync(
            db,
            TicketStatusHistory(
                ticket_id=ticket.ticket_id,
                from_status=previous_status or None,
                to_status=new_status,
                operator_id=0,
                operator_name="system",
                started_at=now,
                comment=reason,
            ),
        )
        logger.info(
            f"SN对账直改状态完成: ticket_no={candidate['ticketNo']}, "
            f"{previous_status} -> {new_status}, 原因={reason}"
        )
