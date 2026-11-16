"""
工单轻量 AI 失败补偿服务（方案B）。

定时扫描审计表中时间窗内的超时失败记录（error_code=AI_TIMEOUT），按工单聚合去重后
重新执行对应轻量 AI 任务。设计要点（2026-11-03 与用户确认）：

1. 只取最新失败：同一工单同任务类型的多条失败记录只补最新一条，更早的视为被覆盖；
2. 用新数据重跑：入参从工单当前行读取，不回放审计 request_payload 旧参；
3. 幂等多层防重：审计后继成功记录跳过 → 工单侧同源缓存命中跳过 → 活跃工单剔除；
4. 重试上限：以审计表中重试来源记录数作为天然计数器，超过上限不再自动补偿；
5. 不写旧记录：失败审计保持历史事实不变，补偿结果以新审计记录呈现。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from config.database import SessionLocal
from module_admin.dao.ai_task_execution_dao import AiTaskExecutionDao
from module_admin.entity.do.ai_task_execution_do import SysAiTaskExecution
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger

# 补偿执行在审计表中的来源类型标识：同时充当重试次数的计数依据
RETRY_SOURCE_TYPE = "light_ai_retry"

# 默认允许补偿的任务类型白名单：统一提取/翻译/标题总结（其余任务触发链路不同，
# 状态总结与分类有独立触发语义，知识提炼依赖时间线上下文，均不适合无脑重放）
DEFAULT_RETRY_TASK_TYPES = ("ticket_sync_extract", "ticket_translate", "ticket_title_summary")


@dataclass
class LightAiRetrySummary:
    """单轮补偿执行摘要。"""

    candidateCount: int = 0
    skippedAlreadySuccess: int = 0
    skippedRetryLimit: int = 0
    skippedActive: int = 0
    skippedMissing: int = 0
    skippedCacheHit: int = 0
    successCount: int = 0
    failedCount: int = 0
    details: list[dict[str, Any]] = field(default_factory=list)


class TicketLightAiRetryService:
    """工单轻量 AI 超时失败定时补偿服务。"""

    @classmethod
    def run_light_ai_retry(
        cls,
        *,
        window_hours: int = 48,
        batch_size: int = 50,
        max_retry_per_ticket: int = 3,
        active_minutes: int = 30,
        sync_scene: str = "external_sync",
        current_user_name: str | None = None,
    ) -> dict[str, Any]:
        """
        执行一轮轻量AI超时失败补偿。
        :param window_hours: 失败扫描时间窗（小时）
        :param batch_size: 单轮最大候选工单数
        :param max_retry_per_ticket: 单工单单任务最大补偿次数
        :param active_minutes: 活跃保护窗口（分钟），最近N分钟内更新过的工单跳过
        :param sync_scene: 统一提取重跑使用的同步场景语义
        :param current_user_name: 操作人名称（定时链路为system）
        :return: 补偿摘要字典
        """
        summary = LightAiRetrySummary()
        active_cutoff = datetime.now() - timedelta(minutes=active_minutes)
        # 独立短会话承载整轮扫描与工单读取，避免依赖请求会话
        with SessionLocal() as db:
            candidates = AiTaskExecutionDao.get_timeout_failed_candidates(
                db,
                window_hours=window_hours,
                batch_size=batch_size * 4,
                task_types=DEFAULT_RETRY_TASK_TYPES,
            )
            # 按工单聚合去重：同 (task_type, source_ref) 只取最新一条失败记录
            picked: dict[tuple[str, str], SysAiTaskExecution] = {}
            for row in candidates:
                key = (str(row.task_type or ""), str(row.source_ref or ""))
                if key not in picked:
                    picked[key] = row
            summary.candidateCount = len(picked)
            logger.info(
                f"轻量AI补偿扫描完成: 窗口={window_hours}h, 失败记录={len(candidates)}, "
                f"聚合后候选工单={len(picked)}, 批上限={batch_size}"
            )

            for (task_type, ticket_no), failed_row in list(picked.items())[:batch_size]:
                detail = cls._retry_single(
                    db,
                    task_type=task_type,
                    ticket_no=ticket_no,
                    failed_row=failed_row,
                    max_retry_per_ticket=max_retry_per_ticket,
                    active_cutoff=active_cutoff,
                    sync_scene=sync_scene,
                    current_user_name=current_user_name,
                    summary=summary,
                )
                summary.details.append(detail)

        result = {
            "candidateCount": summary.candidateCount,
            "skippedAlreadySuccess": summary.skippedAlreadySuccess,
            "skippedRetryLimit": summary.skippedRetryLimit,
            "skippedActive": summary.skippedActive,
            "skippedMissing": summary.skippedMissing,
            "skippedCacheHit": summary.skippedCacheHit,
            "successCount": summary.successCount,
            "failedCount": summary.failedCount,
            "details": summary.details[:20],
        }
        logger.info(
            f"轻量AI补偿执行结束: 候选={result['candidateCount']}, 成功={result['successCount']}, "
            f"失败={result['failedCount']}, 已成功跳过={result['skippedAlreadySuccess']}, "
            f"达上限跳过={result['skippedRetryLimit']}, 活跃跳过={result['skippedActive']}, "
            f"缺失跳过={result['skippedMissing']}, 缓存命中跳过={result['skippedCacheHit']}"
        )
        return result

    @classmethod
    def _retry_single(
        cls,
        db: Session,
        *,
        task_type: str,
        ticket_no: str,
        failed_row: SysAiTaskExecution,
        max_retry_per_ticket: int,
        active_cutoff: datetime,
        sync_scene: str,
        current_user_name: str | None,
        summary: LightAiRetrySummary,
    ) -> dict[str, Any]:
        """
        对单个候选工单执行补偿判定与重跑。
        :return: 单条补偿结果明细（含跳过原因）
        """
        detail: dict[str, Any] = {
            "taskType": task_type,
            "ticketNo": ticket_no,
            "action": "skipped",
            "reason": "",
        }
        # 过滤①：该失败记录之后同工单同任务已出现过成功记录 → 已补偿成功
        if AiTaskExecutionDao.has_later_success(
            db, task_type=task_type, source_ref=ticket_no, after_time=failed_row.create_time
        ):
            summary.skippedAlreadySuccess += 1
            detail["reason"] = "已有更晚成功记录"
            return detail
        # 过滤②：历史补偿次数达上限 → 留人工处理，防止对持续超时工单无限循环
        retry_count = AiTaskExecutionDao.count_retry_executions(
            db, task_type=task_type, source_ref=ticket_no, retry_source_type=RETRY_SOURCE_TYPE
        )
        if retry_count >= max_retry_per_ticket:
            summary.skippedRetryLimit += 1
            detail["reason"] = f"补偿次数已达上限({retry_count})"
            return detail
        # 读取工单当前行（补偿用新数据，不回放旧参）
        ticket = TicketDao.get_ticket_by_no_sync(db, ticket_no)
        if not ticket:
            summary.skippedMissing += 1
            detail["reason"] = "工单不存在或已删除"
            return detail
        # 过滤③：活跃保护——最近被同步/编辑过的工单跳过，避免与进行中的同步链路并发写覆盖
        ticket_update_time = getattr(ticket, "update_time", None)
        if ticket_update_time and ticket_update_time > active_cutoff:
            summary.skippedActive += 1
            detail["reason"] = "工单近期有更新，本轮跳过"
            return detail

        try:
            executed = cls._execute_retry(db, ticket=ticket, task_type=task_type, sync_scene=sync_scene,
                                          current_user_name=current_user_name or "system")
        except Exception as exc:
            summary.failedCount += 1
            detail["action"] = "failed"
            detail["reason"] = str(exc)[:200]
            logger.warning(f"轻量AI补偿执行异常: task_type={task_type}, ticket_no={ticket_no}, error={exc}")
            return detail

        if executed.get("cache_hit"):
            summary.skippedCacheHit += 1
            detail["reason"] = "工单侧缓存命中，无需重跑"
            return detail
        if executed.get("success"):
            summary.successCount += 1
            detail["action"] = "success"
        else:
            summary.failedCount += 1
            detail["action"] = "failed"
            detail["reason"] = str(executed.get("error") or "补偿执行失败")[:200]
        return detail

    @classmethod
    def _execute_retry(
        cls,
        db: Session,
        *,
        ticket,
        task_type: str,
        sync_scene: str,
        current_user_name: str,
    ) -> dict[str, Any]:
        """
        按任务类型重跑一次轻量AI（使用工单当前数据），结果写回工单并落审计。
        :return: 执行结果字典（success/cache_hit/error）
        """
        ticket_id = getattr(ticket, "ticket_id", None)
        title_text = str(getattr(ticket, "title", "") or "").strip()
        description_text = str(getattr(ticket, "description", "") or "").strip()

        if task_type == "ticket_sync_extract":
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            cached_state = (
                extra_data.get("ai_sync_extract") if isinstance(extra_data.get("ai_sync_extract"), dict) else {}
            )
            # 映射快照与主链路同口径：补偿重跑的指纹判断也只看业务键白名单。
            mapping_snapshot = (
                extra_data.get("external_field_mapping")
                if isinstance(extra_data.get("external_field_mapping"), dict)
                else None
            )
            result, meta = TicketLightAiService.extract_ticket_sync_fields(
                db,
                title=title_text,
                description=description_text,
                source_type=RETRY_SOURCE_TYPE,
                source_id=ticket_id,
                source_ref=str(getattr(ticket, "ticket_no", "") or ""),
                current_user_name=current_user_name,
                sync_scene=sync_scene,
                cached_extract_state=cached_state,
                mapping_snapshot=mapping_snapshot,
            )
            if meta.get("skipped"):
                return {"success": False, "error": "场景开关未启用或内容为空，已跳过"}
            if meta.get("cacheHit"):
                return {"success": True, "cache_hit": True}
            # 提取成功：按同步链路同口径写回工单 extra_data 与结构化字段
            cls._apply_extract_result(db, ticket=ticket, result=result, meta=meta)
            return {"success": bool(meta.get("success")), "error": meta.get("error")}

        if task_type == "ticket_translate":
            # 已有译文的工单不再重跑（可能由后续编辑产生的正常翻译已覆盖）
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            if str(extra_data.get("ai_translation") or "").strip():
                return {"success": True, "cache_hit": True}
            translated_text, meta = TicketLightAiService.translate_ticket_description(
                db,
                title=title_text,
                content=description_text,
                source_type=RETRY_SOURCE_TYPE,
                source_id=ticket_id,
                source_ref=str(getattr(ticket, "ticket_no", "") or ""),
                current_user_name=current_user_name,
            )
            if meta.get("skipped"):
                return {"success": False, "error": "翻译开关未启用或原文为空，已跳过"}
            # 口径：返回值为译文（失败时回退原文），以 meta.translated_text 判定真实成功
            translated_text = str(meta.get("translated_text") or "").strip()
            success = bool(translated_text)
            if success:
                ticket.extra_data = {
                    **(dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}),
                    "ai_translation": translated_text,
                    "ai_translation_source_hash": SyncUtil.text_sha256(description_text),
                }
                db.commit()
            return {"success": success, "error": meta.get("error")}

        if task_type == "ticket_title_summary":
            summary_text, meta = TicketLightAiService.summarize_ticket_title(
                db,
                description=description_text,
                source_type=RETRY_SOURCE_TYPE,
                source_id=ticket_id,
                source_ref=str(getattr(ticket, "ticket_no", "") or ""),
                current_user_name=current_user_name,
            )
            if meta.get("skipped"):
                return {"success": False, "error": "标题总结开关未启用或描述为空，已跳过"}
            success = bool(str(summary_text or "").strip()) and not meta.get("error")
            if success:
                extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
                ticket.extra_data = {
                    **extra_data,
                    "title_summary": {"mode": "ai_extract", "title": str(summary_text).strip()},
                }
                db.commit()
            return {"success": success, "error": meta.get("error")}

        return {"success": False, "error": f"不支持补偿的任务类型: {task_type}"}

    @classmethod
    def _apply_extract_result(
        cls,
        db: Session,
        *,
        ticket,
        result: dict[str, Any],
        meta: dict[str, Any],
    ) -> None:
        """
        将补偿提取结果按同步链路口径写回工单（extra_data.ai_sync_extract + 基础字段）。

        仅在提取成功时写回；字段语义与 ticket_sync_post_process_service 的落库口径一致，
        但不触发任何通知/自动化等副作用。
        :param db: 数据库会话
        :param ticket: 工单数据库对象
        :param result: 归一化后的提取结果
        :param meta: 提取元信息（含sourceHash/promptHash）
        """
        if not meta.get("success"):
            return
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        extra_data["ai_sync_extract"] = {
            "result": result,
            "meta": {
                "sourceHash": meta.get("sourceHash"),
                "promptHash": meta.get("promptHash"),
                "success": True,
                "provider_code": meta.get("provider_code"),
                "prompt_code": meta.get("prompt_code"),
            },
        }
        # 与同步链路一致：提取出的分类/门店等基础字段回写工单本体（仅覆盖为空字段，防覆盖人工编辑）
        if result.get("categoryName") and not str(getattr(ticket, "category_name", "") or "").strip():
            ticket.category_name = result["categoryName"]
        if result.get("store") and not str(getattr(ticket, "merchant_name", "") or "").strip():
            ticket.merchant_name = result["store"]
        ticket.extra_data = extra_data
        db.commit()
