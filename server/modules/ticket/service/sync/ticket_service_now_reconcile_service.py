"""ServiceNow 工单对账子服务：按工单号反查 SN 真实状态，回刷"已离开拉取过滤范围"的失联工单。

直连与历史工单都按号核验。外部事实、解决时间与内部状态分开处理。
直连正常观察进入同步管线，历史单、确认不可见走锁内局部决策。
只有跟随模式使用历史单终态名单及历史单兜底状态。

候选按已跟踪 SN 标记与配置状态有界收集，并按 lastCheckedAt 轮转、对终态降频。

写库动作支持 dryRun 演练模式（只记录将对账出的动作，不写库），上线先演练观察差集。
"""
import asyncio
from datetime import datetime, timedelta
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_service_now_reconcile_dao import TicketServiceNowReconcileDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_external_group_scope_service import TicketExternalGroupScopeService
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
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
        # 强制状态同步（任务参数 forceStatusSync）：不入 reconcile 归一化白名单，单独从覆盖里读，
        # 守卫跳过"文本未变化"拦截（订正/修复场景，snow_pull 来源单与 legacy 单双轨同口径）
        override_force = service_now_reconcile_override.get("forceStatusSync") if isinstance(
            service_now_reconcile_override, dict
        ) else None
        if override_force is None and isinstance(service_now_reconcile_override, dict) and isinstance(
            service_now_reconcile_override.get("reconcile"), dict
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
                    config=config,
                    force_status_sync=force_status_sync,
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
        config: dict[str, Any] | None = None,
        force_status_sync: bool = False,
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
            reconcile_config=reconcile_config,
        )
        table_summary["probedCount"] = len(candidates)
        # 候选是轻量值快照，HTTP 前结束读事务，不在外部请求期间持有数据库事务。
        db.rollback()
        if not candidates:
            return table_summary
        logger.info(f"ServiceNow 对账候选收集完成: table={table}, candidates={len(candidates)}")

        # 分批 numberIN 反查（刻意不带 queryOverride/窗口：对账语义就是"无视过滤条件的真实状态"）
        try:
            records_by_no = cls._probe_service_now_records(
                table=table,
                candidate_nos=[item["ticketNo"] for item in candidates],
                batch_size=batch_size,
                instance_url=instance_url,
                request_headers=request_headers,
            )
        except Exception as exc:
            # 网络失败只记录未知及尝试时间，绝不把整批工单判为 missing。
            if not bool(reconcile_config.get("dryRun")):
                for candidate in candidates:
                    cls._stamp_checked(db, candidate, error=str(exc))
            raise

        dry_run = bool(reconcile_config.get("dryRun"))
        writeback_config = {**(config or {}), "snowPull": pull_config}
        for candidate in candidates:
            ticket_no = candidate["ticketNo"]
            record = records_by_no.get(ticket_no)
            committed = False
            error = ""
            counters_before = {
                key: table_summary[key]
                for key in ("syncedCount", "missingSetCount", "legacyClosedCount")
            }
            samples_before = len(table_summary["samples"])
            try:
                if record is not None:
                    record = cls._attach_external_group_scope(
                        record, ticket_no=ticket_no, table_config={**table_config, "table": table},
                        instance_url=instance_url, request_headers=request_headers, batch_size=batch_size,
                    )
                if record is None and candidate["source"] == "snow_pull":
                    # 存量直连单确认不可见：仅派生客户状态，保留内部流转和上次外部原文。
                    if candidate.get("handlingRequired") is False or (candidate.get("handlingRequired") is None and (
                        candidate["status"] in TicketSyncConfigService.default_resolved_statuses()
                        or candidate["status"] in (reconcile_config.get("terminalStatuses") or [])
                    )):
                        if not dry_run:
                            cls._stamp_checked(db, candidate)
                            committed = True
                        logger.info(f"SN 已终结工单不可见，跳过转出: id={candidate['ticketId']}")
                        continue
                    if dry_run:
                        table_summary["missingSetCount"] += 1
                        table_summary["samples"].append({"ticketNo": ticket_no, "action": "transfered"})
                    else:
                        snapshot = cls._mark_transferred(
                            db, candidate, pull_config, status_mappings, reconcile_config, config=config,
                        )
                        if snapshot:
                            table_summary["missingSetCount"] += 1
                            db.commit()
                            committed = True
                            TicketPullSnapshotService.write_fields(
                                db, snapshot, "snow_pull", TicketPullSnapshotService.STATE_FIELDS, pull_config,
                            )
                        else:
                            db.rollback()
                    continue
                if candidate["source"] == "snow_pull":
                    # 演练不进入会提交、派发后处理或外部回写的同步管线，只记录同步意图。
                    if dry_run:
                        table_summary["syncedCount"] += 1
                        table_summary["samples"].append(
                            {"ticketNo": ticket_no, "source": candidate["source"], "action": "snow_pull_sync"}
                        )
                    else:
                        failures_before = table_summary["failedCount"]
                        TicketServiceNowPullService.sync_single_record(
                            db, record=record, table=table, pull_config=pull_config,
                            table_config=table_config, automation_model=None, required_fields=required_fields,
                            fallback_user=fallback_user, deferred_current_user_payload=deferred_current_user_payload,
                            force_sync=False, summary=table_summary, request_headers=request_headers,
                            force_status_sync=force_status_sync,
                        )
                        # 完整管线会捕获异常并写摘要，调用方仍必须结束失败事务。
                        if table_summary["failedCount"] > failures_before:
                            error = str(table_summary["failures"][-1].get("reason") or "snow_sync_failed")
                            db.rollback()
                            continue
                elif dry_run:
                    table_summary["samples"].append({"ticketNo": ticket_no, "action": "legacy_probe"})
                if not dry_run:
                    snapshot = cls._persist_probe(
                        db, candidate=candidate, record=record, table=table,
                        config={**(config or {}), "snowPull": {**pull_config, "reconcile": reconcile_config},
                                "statusMappings": status_mappings}, force=force_status_sync,
                    )
                    if candidate["source"] == "legacy" and snapshot.status != candidate["status"]:
                        table_summary["legacyClosedCount" if record else "missingSetCount"] += 1
                    db.commit()
                    committed = True
                    if record is None or candidate["source"] == "legacy":
                        # 历史单按字段定向回写，不创建记录。
                        try:
                            cls._writeback_customer_status(ticket=snapshot, config=writeback_config)
                            if record is not None or snapshot.status != candidate["status"]:
                                TicketPullSnapshotService.write_fields(
                                    db, snapshot, "snow_pull", frozenset({"resolved_at", "status"}), pull_config,
                                )
                        except Exception as writeback_exc:
                            table_summary["failedCount"] += 1
                            table_summary["failures"].append(
                                {"ticketNo": ticket_no, "reason": f"customer_status_writeback_failed: {writeback_exc}"}
                            )
                            logger.warning(f"SN对账客户状态回写失败: ticket_no={ticket_no}, error={writeback_exc}")
            except Exception as exc:
                db.rollback()
                error = str(exc)
                if not committed:
                    table_summary.update(counters_before)
                    del table_summary["samples"][samples_before:]
                logger.exception(f"ServiceNow 对账单条处理失败: table={table}, ticket_no={ticket_no}, error={exc}")
                table_summary["failedCount"] += 1
                table_summary["failures"].append({"ticketNo": ticket_no, "table": table, "reason": error})
            finally:
                if not dry_run and not committed:
                    try:
                        cls._stamp_checked(db, candidate, error=error)
                    except Exception as stamp_exc:
                        db.rollback()
                        logger.warning(f"ServiceNow 对账探查时间留痕失败: ticket_no={ticket_no}, error={stamp_exc}")
        return table_summary

    @classmethod
    def _mark_transferred(
        cls, db: Session, candidate: dict, pull: dict, mappings: list, reconcile: dict, *, config: dict | None = None,
    ) -> Ticket | None:
        """锁内排除已完结、已转出、来源或工单号已变化的工单。"""
        ticket = TicketServiceNowReconcileDao.get_latest_for_update(db, candidate["ticketId"])
        extra = dict(getattr(ticket, "extra_data", None) or {})
        fields = dict(extra.get("external_field_mapping") or {})
        terminal = set(TicketSyncConfigService.default_resolved_statuses()) | set(reconcile.get("terminalStatuses") or [])
        required = fields.get("handlingRequired")
        if (not ticket or ticket.ticket_no != candidate["ticketNo"] or required is False
                or (required is None and ticket.status in terminal | {"transfered"})
                or fields.get("customerExternalStatus") == "transfered"
                or ("revision" in candidate and candidate["revision"] != (extra.get("external_sync") or {}).get("revision"))
                or (extra.get("external_sync") or {}).get("sourceSystem") != "snow_pull"):
            logger.info(f"SN 不可见工单跳过: id={candidate['ticketId']}, 原因=已终结、已转出或来源变化")
            return None
        now = datetime.now()
        fields["customerExternalStatus"] = "transfered"
        fields["externalGroupInScope"] = None
        updates = {"extra_data": extra}
        extra["external_field_mapping"] = fields
        TicketStatusTransitionService.observe(
            db, ticket, updates, {**(config or {}), "snowPull": pull, "statusMappings": mappings},
            "snow_pull", now, missing=True,
        )
        extra["snowReconcile"] = {
            **(extra.get("snowReconcile") or {}), "lastCheckedAt": now.isoformat(timespec="microseconds"),
            "lastProbeFound": False, "lastError": "", "reason": "transfered",
        }
        TicketDao.update_ticket_sync(db, ticket.ticket_id, updates)
        logger.info(f"SN 按号核验确认转出: id={ticket.ticket_id}")
        return ticket

    @classmethod
    def _attach_external_group_scope(
        cls,
        record: dict[str, Any],
        *,
        ticket_no: str,
        table_config: dict[str, Any],
        instance_url: str,
        request_headers: dict[str, str],
        batch_size: int,
    ) -> dict[str, Any]:
        """沿用当前表 queryOverride 的组子句核验范围，无法核验时保持未知。"""
        clauses = TicketExternalGroupScopeService.extract_group_clauses(table_config.get("queryOverride"))
        result = dict(record)
        if not clauses:
            result["externalGroupInScope"] = None
            return result
        sys_id = str(record.get("sys_id") or "").strip()
        if not sys_id:
            result["externalGroupInScope"] = None
            return result
        for clause in clauses:
            try:
                rows, _ = TicketServiceNowPullService.request_service_now_records(
                    instance_url=instance_url,
                    table=str(table_config.get("table") or "incident"),
                    query=f"sys_id={sys_id}^{clause}",
                    page_size=min(max(batch_size, 1), 200),
                    offset=0,
                    headers=request_headers,
                )
            except Exception as exc:
                logger.warning(f"SN对账分组核验失败，范围保持未知: ticket_no={ticket_no}, error={exc}")
                result["externalGroupInScope"] = None
                return result
            if any(str(item.get("sys_id") or "").strip() == sys_id for item in rows):
                result["externalGroupInScope"] = True
                return result
        result["externalGroupInScope"] = False
        return result

    @classmethod
    def _persist_probe(
        cls, db: Session, *, candidate: dict[str, Any], record: dict[str, Any] | None, table: str,
        config: dict | None = None, force: bool = False,
    ) -> Ticket:
        """短事务合并本次事实与对账审计，返回脱离会话的回写快照；missing 保留有效事实。"""
        ticket = TicketServiceNowReconcileDao.get_latest_for_update(db, candidate["ticketId"])
        if ticket is None:
            raise LookupError("对账工单已不存在")
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        previous = extra.get("external_field_mapping")
        previous = dict(previous) if isinstance(previous, dict) else {}
        mapping = dict(previous)
        if record is not None:
            mapping.update({"snowTable": table, "snowRecordId": TicketExternalFactsService.text(record.get("sys_id"))})
            for source, target in (("state", "ticketStatus"), ("assignment_group", "externalAssignmentGroup"),
                                   ("assigned_to", "externalAssignedTo")):
                if source in record:
                    mapping[target] = TicketExternalFactsService.text(record[source])
            mapping["externalGroupInScope"] = record.get("externalGroupInScope")
            mapping = TicketExternalFactsService.refresh_customer_status(mapping, previous)
        elif "ticketStatus" in mapping and "customerExternalStatus" not in mapping:
            # 查无记录不能证明转组；仅按上次原文补齐客户状态，不拿旧范围值推导 transfered。
            mapping["customerExternalStatus"] = previous["ticketStatus"]
        if mapping:
            extra["external_field_mapping"] = mapping
        audit = dict(extra.get("snowReconcile")) if isinstance(extra.get("snowReconcile"), dict) else {}
        audit.update({
            "lastCheckedAt": datetime.now().isoformat(timespec="microseconds"),
            "lastProbeFound": record is not None,
            "lastError": "",
        })
        if record is not None and "state" in record:
            audit["lastSnState"] = TicketExternalFactsService.text(record["state"])
        extra["snowReconcile"] = audit
        updates = {"extra_data": extra}
        # SN 直连单已在主同步或相同快照入口决策，不重复消费。历史单只在观察可靠时更新。
        if candidate.get("source") == "legacy" and config:
            TicketStatusTransitionService.observe(
                db, ticket, updates, config, "snow_pull", datetime.now(), missing=record is None,
                force=force, legacy=True,
            )
        TicketDao.update_ticket_sync(db, ticket.ticket_id, updates)
        # 普通瞬态 ORM 快照只用于回写定位，避免 commit 后 ORM 懒加载重新开启事务跨 HTTP。
        snapshot = Ticket(**{column.name: getattr(ticket, column.name) for column in Ticket.__table__.columns})
        for field, value in updates.items():
            setattr(snapshot, field, value)
        return snapshot

    @classmethod
    def _writeback_customer_status(cls, *, ticket: Ticket, config: dict[str, Any]) -> dict[str, Any]:
        """提交后只更新客户状态映射列，禁止新增记录、通知或附件处理。"""
        pull_config = config.get("snowPull") or {}
        writeback = pull_config.get("bitableWriteback") or {}
        if not writeback.get("enabled"):
            logger.info(f"SN对账客户状态回写跳过: ticket_no={ticket.ticket_no}, reason=bitableWriteback未启用")
            return {"skipped": True, "reason": "disabled"}
        field = cls._customer_status_bitable_field(pull_config)
        mapping = (ticket.extra_data or {}).get("external_field_mapping") or {}
        if not field or "customerExternalStatus" not in mapping:
            # 留痕说明（2026-12-17 排查教训）：此前该分支静默返回，客户状态列空白时日志无任何痕迹
            logger.info(
                f"SN对账客户状态回写跳过: ticket_no={ticket.ticket_no}, "
                f"reason=customer_status_unavailable, bitableField={field or '-'}, "
                f"mappingHasKey={'customerExternalStatus' in mapping}"
            )
            return {"skipped": True, "reason": "customer_status_unavailable"}
        result = asyncio.run(TicketSnowBitableWritebackService.writeback_existing_field_async(
            config=config, ticket=ticket, bitable_field=field,
            value=mapping["customerExternalStatus"], dry_run=bool(writeback.get("dryRun", True)),
        ))
        # 被调方各 skip 分支统一留 INFO 痕迹（成功更新由定向回写内部记录，异常由调用方 except 兜底）
        if isinstance(result, dict) and result.get("skipped"):
            logger.info(
                f"SN对账客户状态回写跳过: ticket_no={ticket.ticket_no}, "
                f"reason={result.get('reason')}, bitableField={field}"
            )
        return result

    @classmethod
    def _customer_status_bitable_field(cls, pull_config: dict[str, Any]) -> str:
        """从已有 SN 回写字段配置中定位客户状态列，不新增公共配置语义。"""
        writeback = pull_config.get("bitableWriteback") if isinstance(pull_config.get("bitableWriteback"), dict) else {}
        for item in writeback.get("fieldMappings") or []:
            if not isinstance(item, dict):
                continue
            target = str(item.get("ticketField") or item.get("internalField") or "").strip()
            normalized = target.replace(".", "_").casefold()
            if normalized in {"customerexternalstatus", "external_field_mapping_customerexternalstatus"}:
                return str(item.get("bitableField") or "").strip()
        return ""

    @classmethod
    def _stamp_checked(cls, db: Session, candidate: dict[str, Any], error: str = "") -> None:
        """并发安全地只更新 snowReconcile.lastCheckedAt，避免整块 JSON 覆盖其它域。"""
        ticket = TicketServiceNowReconcileDao.get_latest_for_update(db, candidate["ticketId"])
        if ticket is None:
            return
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        audit = dict(extra.get("snowReconcile")) if isinstance(extra.get("snowReconcile"), dict) else {}
        audit["lastCheckedAt"] = datetime.now().isoformat(timespec="microseconds")
        audit["lastError"] = error
        audit["lastProbeFound"] = None
        extra["snowReconcile"] = audit
        TicketDao.update_ticket_sync(db, ticket.ticket_id, {"extra_data": extra})
        db.commit()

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
    ) -> list[dict[str, Any]]:
        """收集有界候选，已跟踪 SN 跨内部状态对账，legacy 只参与配置的活动/终态。"""
        settings = reconcile_config or {}
        terminal_statuses = settings.get("terminalStatuses", ["closed", "rejected"])
        terminal_statuses = terminal_statuses if isinstance(terminal_statuses, list) else ["closed", "rejected"]
        statuses = list(dict.fromkeys([*candidate_statuses, *terminal_statuses]))
        max_candidates = min(max(SyncUtil.safe_int(settings.get("maxCandidates")) or 500, 1), 5000)
        terminal_hours = min(max(SyncUtil.safe_int(settings.get("terminalRecheckHours")) or 24, 1), 720)
        cutoff = datetime.now() - timedelta(minutes=min_age_minutes) if min_age_minutes > 0 else None
        rows = TicketServiceNowReconcileDao.list_candidates(
            db, prefix=prefix, statuses=statuses, cutoff=cutoff, legacy_enabled=legacy_enabled,
            limit=max_candidates, terminal_statuses=terminal_statuses,
            terminal_cutoff=(datetime.now() - timedelta(hours=terminal_hours)).isoformat(timespec="seconds"),
        )
        return [
            {"ticketId": row.ticket_id, "ticketNo": row.ticket_no, "status": row.status,
             "handlingRequired": getattr(row, "handling_required", None),
             "revision": getattr(row, "revision", None), "source": "snow_pull" if row.tracked else "legacy"}
            for row in rows
        ]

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
                if number not in batch or number in records_by_no:
                    raise ValueError("SN 对账结果缺少有效工单号、重复或超出本批范围，禁止判定转出")
                records_by_no[number] = record
            if _has_more and not all(number in records_by_no for number in batch):
                raise ValueError("SN 对账查询存在未读分页，禁止判定转出")
        return records_by_no
