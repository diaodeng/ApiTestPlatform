from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.entity.vo.common_vo import CrudResponseModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent, TicketMessage, TicketStatusHistory
from modules.ticket.entity.vo.ticket_vo import (
    TicketExternalSyncUpsertModel,
)
from modules.ticket.enums.ticket_enums import TicketEventType
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.core.ticket_version_service import TicketVersionService
from modules.ticket.service.sync.ticket_automation_scope_service import TicketAutomationScopeService
from modules.ticket.service.sync.ticket_external_bitable_email_service import TicketExternalBitableEmailService
from modules.ticket.service.sync.ticket_external_classification_mapping_service import (
    TicketExternalClassificationMappingService,
)
from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService
from modules.ticket.service.sync.ticket_sync_comment_service import TicketSyncCommentService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_delivery_service import TicketSyncDeliveryService
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_common_util import (
    user_id as _user_id,
)
from modules.ticket.util.ticket_common_util import (
    user_name as _user_name,
)
from utils.common_util import CamelCaseUtil
from utils.log_util import logger


class TicketSyncService:
    """
    工单外部同步服务，统一处理外部推送、内网拉取和同步后自动化状态追踪。

    本服务只承接"数据交付"主链路：外部字段映射、范围判定、规则分类、upsert 入库、
    版本校验、评论入库和同步元数据落库；AI 统一提取、翻译、AI 分类、自动化
    （拉日志/AI 分析）、向量刷新和发布状态收敛统一由
    ``TicketSyncPostProcessService.execute_deferred_sync_post_process`` 延后执行，
    所有调用方在入库成功后负责投递延后后处理任务（Celery 优先，降级本地后台线程）。

    已提取的子服务（见对应文件，调用方应直接依赖对应子服务）：
    - TicketSyncConfigService (ticket_sync_config_service.py): 配置管理
    - TicketSyncPostProcessService (ticket_sync_post_process_service.py): 延后后处理编排
    - SyncUtil (util/sync_util.py): 通用工具方法
    后续仅剩外部同步入库主编排仍在本服务内。
    """

    PUBLISH_STATUS_PROCESSING_AI = "processing_ai"

    @classmethod
    def sync_external_ticket(
        cls,
        db: Session,
        sync_object: TicketExternalSyncUpsertModel,
        current_user: CurrentUserModel,
        sync_scene: str = "external_sync",
        force_status_sync: bool = False,
        *,
        retry_insert: bool = True,
    ) -> CrudResponseModel:
        """
        外部工单同步入库（纯数据交付），AI 与自动化统一交由延后后处理执行。

        :param db: 数据库会话。
        :param sync_object: 外部同步入参。
        :param current_user: 当前登录用户。
        :param retry_insert: 直连工单首次插入并发冲突时只允许重试一次。
        :param sync_scene: 同步触发场景，支持 external_sync/remote_pull/bitable_pull。
        :param force_status_sync: 强制状态同步（SN/SG 任务参数 forceStatusSync）：守卫跳过
            "文本未变化"拦截，内部状态按本次映射结果落库（订正/修复场景用）。
        :return: 同步结果，AI 与自动化已转后台处理。
        """
        ticket = TicketDao.get_ticket_by_no_sync(db, sync_object.ticket_no)
        config = TicketSyncConfigService.load_sync_config_sync(db)
        if ticket is not None and sync_scene in {"snow_pull", "sg_pull"}:
            # 选人前重读最新行，避免同时拉取或人工改派后仍使用旧人员。
            ticket = TicketDao.get_ticket_for_update_sync(db, ticket.ticket_id)
        if sync_scene in ("external_sync", "bitable_pull"):
            sync_object = TicketExternalBitableEmailService.enrich_person_emails(config, sync_object, ticket)
        apply_external_mappings = sync_scene != "remote_pull"
        detected = TicketSyncAutomationService.detect_fields(
            db,
            sync_object,
            config,
            apply_external_mappings=apply_external_mappings,
            # 库内存量工单（更新场景）：支撑人员规则条件注入 internal_* 库内字段
            # 与池槽位粘性守卫（同规则命中保留库内人员现值不重新池选）
            existing_ticket=ticket,
        )
        scope_decision = TicketAutomationScopeService.evaluate_detected_module(config, detected)
        scope_allowed = scope_decision.eligible
        sync_extra_data = TicketAutomationScopeService.attach_audit_data(
            sync_object.extra_data,
            scope_decision,
        )

        # 模块映射审计写入 extra_data
        module_result = (detected or {}).get("moduleMappingResult") if isinstance(detected, dict) else None
        if module_result is not None:
            if not isinstance(sync_extra_data, dict):
                sync_extra_data = {}
            sync_extra_data["module_mapping"] = {
                "mappingMatched": module_result.mapping_matched,
                "mappedModuleId": module_result.mapped_module_id,
                "mappedModuleCode": module_result.mapped_module_code,
                "mappedModuleName": module_result.mapped_module_name,
                "resolvedModuleId": module_result.resolved_module_id,
                "resolvedModuleCode": module_result.resolved_module_code,
                "resolvedModuleName": module_result.resolved_module_name,
                "matchedBy": module_result.matched_by,
                "matchedAt": SyncUtil.now_iso(),
            }

        sync_object = sync_object.model_copy(update={"extra_data": sync_extra_data})
        logger.info(
            f"外部工单同步自动化范围判定: ticket_no={sync_object.ticket_no}, scene={sync_scene}, "
            f"eligible={scope_allowed}, module_id={scope_decision.module_id}, "
            f"module_name={scope_decision.module_name!r}, matched_by={scope_decision.matched_by}, "
            f"matched_value={scope_decision.matched_value!r}, reason={scope_decision.reason}"
        )
        raw_title = str(sync_object.title or "").strip()
        existing_title = str(ticket.title or "").strip() if ticket else ""
        # 主入库阶段不做 AI 提取，先用兜底标题快速入库；标题 AI 总结由延后后处理补齐。
        resolved_title = raw_title or existing_title or str(sync_object.description or "").strip()[:100]
        if not resolved_title:
            resolved_title = sync_object.ticket_no
        if resolved_title != raw_title:
            sync_object = sync_object.model_copy(update={"title": resolved_title})
        title_meta: dict[str, Any] = {"mode": "raw", "title": raw_title}
        if not raw_title and existing_title:
            title_meta = {"mode": "keep_existing", "title": existing_title}
        elif not raw_title:
            title_meta = {"mode": "fallback", "fallback_title": resolved_title}

        # 外部字段工单类型映射是纯规则匹配（无外部 IO），属于数据交付语义，在主链路执行；
        # AI 分类按场景开关在延后后处理执行，人工类型优先于外部映射，外部映射优先于 AI。
        external_classification_match = None
        if str(getattr(ticket, "classification_source", "") or "").strip() != "manual":
            external_classification_match = TicketExternalClassificationMappingService.match(config, sync_object)
            if external_classification_match:
                extra_data = dict(sync_object.extra_data or {}) if isinstance(sync_object.extra_data, dict) else {}
                extra_data["external_classification"] = {
                    "ruleId": external_classification_match.rule_id,
                    "sourceField": external_classification_match.source_field,
                    "sourceValue": external_classification_match.source_value,
                    "operator": external_classification_match.operator,
                    "matchedAt": SyncUtil.now_iso(),
                }
                sync_object = sync_object.model_copy(update={
                    "issue_type_id": external_classification_match.issue_type_id,
                    "issue_type_name": external_classification_match.issue_type_name,
                    "extra_data": extra_data,
                })
                logger.info(
                    f"外部字段工单类型映射命中: ticket_no={sync_object.ticket_no}, "
                    f"rule_id={external_classification_match.rule_id}, "
                    f"issue_type={external_classification_match.issue_type_id}"
                )

        previous_status = str(getattr(ticket, "status", "") or "").strip() if ticket else ""
        # 分派通知的变更判定基准：更新前的人员三字段（新建工单时为 None，视为"变化"）
        previous_assignment = (
            (
                getattr(ticket, "current_assignee_id", None),
                getattr(ticket, "current_assignee_name", None),
                getattr(ticket, "first_line_assignee_id", None),
                getattr(ticket, "first_line_assignee_name", None),
                getattr(ticket, "internal_owner_id", None),
                getattr(ticket, "internal_owner_name", None),
            )
            if ticket
            else None
        )
        payload, meta, revision = TicketSyncPayloadService.build_upsert_payload(
            db,
            ticket,
            sync_object,
            detected,
            current_user,
            sync_scene=sync_scene,
            sync_config=config,
            force_status_sync=force_status_sync,
        )
        if external_classification_match:
            payload["classification_source"] = "external_mapping"
            payload["classification_rule_id"] = external_classification_match.rule_id
            payload["classification_updated_at"] = datetime.now()
        # 内部身份与外部人员快照分开：规则结果不能覆写来源系统的原始邮箱。
        assignment_result = (detected or {}).get("ticketAssignmentResult") if isinstance(detected, dict) else None
        if assignment_result:
            assignment_extra = (
                dict(payload.get("extra_data")) if isinstance(payload.get("extra_data"), dict) else {}
            )
            identities = dict(assignment_extra.get("assignment_identity") or {})
            for role, person in (assignment_result.get("roles") or {}).items():
                if isinstance(person, dict):
                    identities[role] = {
                        "ruleKey": (assignment_result.get("matchedRule") or {}).get("semanticKey"),
                        "userId": person.get("userId"),
                        "name": str(person.get("name") or "").strip(),
                        "email": str(person.get("email") or "").strip(),
                    }
            assignment_extra["assignment_identity"] = identities
            rule = assignment_result.get("matchedRule") or {}
            # 留痕=人员所有权凭证（2026-12-18 口径）：仅真实落了人员槽位才写留痕；
            # 纯状态命中（roles 空）不留痕，避免无人员语义的留痕解锁所有权守卫
            if assignment_result.get("roles"):
                assignment_extra["assignment_rule_mark"] = {
                    "rule": str(rule.get("name") or "").strip(),
                    "semanticKey": str(rule.get("semanticKey") or "").strip(),
                    "appliedAt": SyncUtil.now_iso(),
                }
            payload["extra_data"] = assignment_extra
        # 状态快照与发布状态占位：延后后处理按 sourceStatusBefore 判断状态变化类触发，
        # 群推送在 AI/自动化完成前不对外发布。
        meta["sourceStatusBefore"] = previous_status
        meta = TicketSyncGroupPushService.set_publish_state(
            meta,
            ready=False,
            status=cls.PUBLISH_STATUS_PROCESSING_AI,
            reason="工单已入库，等待后台后处理完成",
            ai_task_status="pending",
        )
        extra_data = dict(payload.get("extra_data") or {}) if isinstance(payload.get("extra_data"), dict) else {}
        extra_data = TicketSyncPayloadService.attach_meta(extra_data, meta)
        payload["extra_data"] = extra_data
        if title_meta and title_meta.get("mode") != "raw":
            extra_data = dict(payload.get("extra_data") or {}) if isinstance(payload.get("extra_data"), dict) else {}
            extra_data["title_summary"] = title_meta
            payload["extra_data"] = extra_data
        now = datetime.now()
        try:
            detected_version_key = str(payload.pop("_detected_affected_version_key", "") or "").strip()
            created = ticket is None
            if created:
                try:
                    ticket = Ticket(**payload)
                    ticket = TicketDao.add_ticket_sync(db, ticket)
                except IntegrityError as exc:
                    # 并发批次（如多维表格拉取双实例重叠）同时查重-插入同一 ticket_no 时，
                    # 后提交方在查重阶段看不到对方未提交事务，插入撞 ticket_no 唯一键。
                    # 回滚后回查已存在的工单，转 update 路径重放本同步，保证 upsert 幂等。
                    db.rollback()
                    raced_ticket = TicketDao.get_ticket_by_no_sync(db, sync_object.ticket_no)
                    if raced_ticket is None:
                        raise
                    logger.warning(
                        f"外部工单同步插入撞唯一键，已回查转更新重试: ticket_no={sync_object.ticket_no}, "
                        f"scene={sync_scene}, error={exc}"
                    )
                    ticket = raced_ticket
                    if sync_scene in {"snow_pull", "sg_pull"}:
                        # 唯一键冲突时丢弃旧选人结果，在已创建的记录上重算。
                        if not retry_insert:
                            raise
                        return cls.sync_external_ticket(
                            db, sync_object, current_user, sync_scene, force_status_sync, retry_insert=False,
                        )
                    created = False
                    TicketDao.update_ticket_sync(db, ticket.ticket_id, payload)
                    ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
                else:
                    TicketDao.add_status_history_sync(
                        db,
                        TicketStatusHistory(
                            ticket_id=ticket.ticket_id,
                            from_status=None,
                            to_status=ticket.status,
                            operator_id=_user_id(current_user),
                            operator_name=_user_name(current_user),
                            started_at=now,
                            comment="外部同步创建工单",
                        ),
                    )
                    TicketDao.add_message_sync(
                        db,
                        TicketMessage(
                            ticket_id=ticket.ticket_id,
                            role="system",
                            message_type="sync_import",
                            content=(
                                f"外部同步创建工单\n\n{sync_object.title}\n\n{sync_object.description or ''}".strip()
                            ),
                            attachments={"source": meta.get("source"), "revision": revision},
                            reference_type="sync",
                            created_by_id=_user_id(current_user),
                            created_by_name=_user_name(current_user),
                            create_time=now,
                        ),
                    )
            else:
                if sync_scene in {"snow_pull", "sg_pull"}:
                    TicketStatusTransitionService.record(db, ticket, payload, now)
                TicketDao.update_ticket_sync(db, ticket.ticket_id, payload)
                ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
            # 本方法为同步实现（sync_external_ticket 大编排），必须调用同步版；
            # 误调 async 版会返回未 await 的 coroutine，版本校验与回写静默失效。
            TicketVersionService.validate_ticket_version_ids_sync(db, ticket)
            if not ticket.affected_version_id and detected_version_key:
                TicketVersionService.assign_detected_ticket_version_sync(
                    db,
                    ticket,
                    version_type="affected",
                    version_key=detected_version_key,
                    source=sync_scene,
                )
            TicketDao.add_event_sync(
                db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=(
                        TicketEventType.TICKET_UPDATED.value if not created else TicketEventType.TICKET_CREATED.value
                    ),
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="外部工单同步导入" if created else "外部工单同步更新",
                    event_data={
                        "syncRevision": revision,
                        "sourceSystem": meta.get("sourceSystem"),
                        "sourceRecordId": meta.get("sourceRecordId"),
                        "detected": detected,
                    },
                    create_time=now,
                ),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        # 排查过程/一线回复/远端评论入库属于数据交付语义，保留在主链路；
        # 幂等键保证重复同步不重复入库。
        step_reason_summary = None
        try:
            ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
            if sync_scene == "remote_pull":
                step_reason_summary = TicketSyncCommentService.sync_remote_payload_comments(
                    db,
                    ticket=ticket,
                    sync_object=sync_object,
                )
                if step_reason_summary.get("skipped"):
                    step_reason_summary = TicketSyncCommentService.sync_step_reason_comments(
                        db,
                        ticket=ticket,
                        sync_object=sync_object,
                    )
            else:
                step_reason_summary = TicketSyncCommentService.sync_step_reason_comments(
                    db,
                    ticket=ticket,
                    sync_object=sync_object,
                )
            if step_reason_summary and not step_reason_summary.get("skipped"):
                db.commit()
        except Exception as exc:
            db.rollback()
            logger.warning(
                f"外部工单同步排查过程入库失败: ticket_no={sync_object.ticket_no}, scene={sync_scene}, error={exc}"
            )

        # 工单→人员映射分派通知（ticketAssignments.notifyOnAssign）：
        # 仅分派实际生效（新建工单或人员字段发生变化）时提醒，且只圈"变更后落在规则映射人身上"的角色；
        # 通知失败只记日志，不影响同步结果。
        try:
            assignment_result = (detected or {}).get("ticketAssignmentResult") if isinstance(detected, dict) else None
            if assignment_result:
                current_assignment = (
                    payload.get("current_assignee_id"),
                    payload.get("current_assignee_name"),
                    payload.get("first_line_assignee_id"),
                    payload.get("first_line_assignee_name"),
                    payload.get("internal_owner_id"),
                    payload.get("internal_owner_name"),
                )
                assignment_changed = created or previous_assignment != current_assignment
                if assignment_changed:
                    # 变更后角色：新建=规则全部角色；更新=与同步前快照不同且当前值就是规则映射人的角色
                    changed_roles = TicketSyncGroupPushService.resolve_assignment_changed_roles(
                        assignment_result,
                        previous_assignment=previous_assignment,
                        current_assignment=current_assignment,
                    )
                    ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
                    TicketSyncGroupPushService.notify_ticket_assignment(
                        db,
                        ticket=ticket,
                        meta=meta,
                        assignment_result=assignment_result,
                        sync_scene=sync_scene,
                        changed_roles=changed_roles,
                    )
                    db.commit()
        except Exception as exc:
            db.rollback()
            logger.warning(
                f"工单人员分派通知失败（不影响同步结果）: ticket_no={sync_object.ticket_no}, error={exc}"
            )

        result = TicketService.get_ticket_detail_services_sync(
            db, ticket.ticket_id
        ) or CamelCaseUtil.transform_result(ticket)
        result["syncSummary"] = TicketSyncDeliveryService.extract_sync_summary(result.get("extraData"))
        result["syncDeferred"] = True
        if step_reason_summary:
            result["syncStepReason"] = step_reason_summary
        return CrudResponseModel(
            is_success=True,
            message="外部工单同步成功（AI与自动化已转后台处理）",
            result=result,
        )
