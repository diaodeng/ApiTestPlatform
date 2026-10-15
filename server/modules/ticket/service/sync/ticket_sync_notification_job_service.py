from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketSyncNotificationJobService:
    """
    工单同步通知任务编排服务。

    该服务只负责读取同步自动化配置并编排人员催办、汇总统计等通知任务；
    具体飞书、多维表格、本地统计和推送发送逻辑仍由 TicketSyncNotifyService 承接。
    """

    @classmethod
    def _normalize_person_override(
        cls,
        person_config: dict[str, Any],
        override: dict[str, Any],
        trigger_source: str,
    ) -> dict[str, Any]:
        """
        合并任务级覆盖配置并归一化圈人相关键。

        覆盖值来自定时任务 kwargs，receivers/receiverRules 可能为原始字符串或列表，
        需在合并后统一归一化，保证运行代码拿到的是规范结构。

        :param person_config: 全局归一化后的催办配置。
        :param override: 任务级覆盖项（非空字段优先）。
        :param trigger_source: 触发来源（用于日志）。
        :return: 合并并归一化后的配置。
        """
        normalized_override = {
            str(key): value
            for key, value in override.items()
            if value is not None and str(value).strip() != ""
        }
        if not normalized_override:
            return person_config
        merged = {**person_config, **normalized_override}
        if "receivers" in normalized_override:
            merged["receivers"] = TicketGroupMentionRuleService.normalize_receivers(
                normalized_override["receivers"]
            )
        if "receiverRules" in normalized_override:
            merged["receiverRules"] = TicketGroupMentionRuleService.normalize_rules(
                normalized_override["receiverRules"]
            )
        if "circleMode" in normalized_override:
            mode = str(normalized_override["circleMode"] or "").strip().lower()
            merged["circleMode"] = mode if mode in {"person", "rule"} else "person"
        logger.info(
            f"人员催办使用任务级配置覆盖: trigger={trigger_source}, "
            f"override_keys={list(normalized_override.keys())}"
        )
        return merged

    @classmethod
    def preview_person_reminder_services(
        cls,
        db: Session,
        *,
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """
        预览人维度催办统计。

        :param db: 数据库会话。
        :param user_id: 可选用户ID。
        :param email: 可选邮箱。
        :return: 统计结果。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        person_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "personReminder",
            TicketSyncConfigService.default_person_reminder_config(),
        )
        return TicketSyncNotifyService.preview_person_overdue_statistics(
            db,
            config=person_config,
            user_id=user_id,
            email=email,
        )

    @classmethod
    def run_person_reminder_services(
        cls,
        db: Session,
        *,
        trigger_source: str,
        user_id: int | None = None,
        email: str | None = None,
        is_all: bool = False,
        person_config_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        执行人维度催办通知。

        :param db: 数据库会话。
        :param trigger_source: 触发来源。
        :param user_id: 可选用户ID。
        :param email: 可选邮箱。
        :param is_all: 是否直接统计所有。
        :param person_config_override: 定时任务传入的人员催办配置覆盖项，非空字段优先于全局参数配置。
        :return: 执行结果摘要。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        person_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "personReminder",
            TicketSyncConfigService.default_person_reminder_config(),
        )
        if isinstance(person_config_override, dict):
            person_config = cls._normalize_person_override(person_config, person_config_override, trigger_source)
        return TicketSyncNotifyService.run_person_overdue_reminder(
            db,
            config=person_config,
            trigger_source=trigger_source,
            user_id=user_id,
            email=email,
            is_all=is_all,
        )

    @classmethod
    def run_summary_report_services(
        cls,
        db: Session,
        *,
        trigger_source: str,
        start_time: Any | None = None,
        end_time: Any | None = None,
    ) -> dict[str, Any]:
        """
        执行工单汇总统计通知。

        :param db: 数据库会话。
        :param trigger_source: 触发来源，支持 manual/scheduler。
        :param start_time: 可选统计开始时间。
        :param end_time: 可选统计结束时间。
        :return: 执行结果摘要。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        summary_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "summaryReport",
            TicketSyncConfigService.default_summary_report_config(),
        )
        summary_config["statisticsMode"] = str(summary_config.get("statisticsMode") or "snapshot").strip().lower()
        parsed_start_time = TicketSyncNotifyService.parse_datetime_value(start_time)
        parsed_end_time = TicketSyncNotifyService.parse_datetime_value(end_time)
        return TicketSyncNotifyService.run_ticket_summary_report(
            db,
            config=summary_config,
            trigger_source=trigger_source,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
        )

    @classmethod
    async def preview_person_reminder_services_async(
        cls,
        db: AsyncSession,
        *,
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """预览人维度催办统计（异步主方法，配置读取与数据收集走 async 链）。"""
        config = await TicketSyncConfigService.load_sync_config(db)
        person_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "personReminder",
            TicketSyncConfigService.default_person_reminder_config(),
        )
        return await TicketSyncNotifyService.preview_person_overdue_statistics_async(
            db,
            config=person_config,
            user_id=user_id,
            email=email,
        )

    @classmethod
    async def run_person_reminder_services_async(
        cls,
        db: AsyncSession,
        *,
        trigger_source: str,
        user_id: int | None = None,
        email: str | None = None,
        is_all: bool = False,
        person_config_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行人维度催办通知（异步主方法：飞书外发走 async 链，推送渠道经桥接）。"""
        config = await TicketSyncConfigService.load_sync_config(db)
        person_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "personReminder",
            TicketSyncConfigService.default_person_reminder_config(),
        )
        if isinstance(person_config_override, dict):
            person_config = cls._normalize_person_override(person_config, person_config_override, trigger_source)
        return await TicketSyncNotifyService.run_person_overdue_reminder_async(
            db,
            config=person_config,
            trigger_source=trigger_source,
            user_id=user_id,
            email=email,
            is_all=is_all,
        )

    @classmethod
    async def run_summary_report_services_async(
        cls,
        db: AsyncSession,
        *,
        trigger_source: str,
        start_time: Any | None = None,
        end_time: Any | None = None,
    ) -> dict[str, Any]:
        """执行工单汇总统计通知（异步主方法：统计与飞书外发走 async 链，AI 解读经桥接）。"""
        config = await TicketSyncConfigService.load_sync_config(db)
        summary_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "summaryReport",
            TicketSyncConfigService.default_summary_report_config(),
        )
        summary_config["statisticsMode"] = str(summary_config.get("statisticsMode") or "snapshot").strip().lower()
        parsed_start_time = TicketSyncNotifyService.parse_datetime_value(start_time)
        parsed_end_time = TicketSyncNotifyService.parse_datetime_value(end_time)
        return await TicketSyncNotifyService.run_ticket_summary_report_async(
            db,
            config=summary_config,
            trigger_source=trigger_source,
            start_time=parsed_start_time,
            end_time=parsed_end_time,
        )

    @classmethod
    async def run_version_registration_check_services_async(
        cls,
        db: AsyncSession,
        *,
        trigger_source: str,
        config_override: dict[str, Any] | None = None,
        registered_ticket_nos_override: set[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """
        执行工单版本登记对账通知。

        实现过程：读取同步自动化配置中的 versionRegistrationCheck 段，
        按「本段 → bitableCommon → feishuAuth」继承公共连接配置后交给独立对账服务执行。

        :param db: 异步数据库会话。
        :param trigger_source: 触发来源 scheduler/manual。
        :param config_override: 定时任务/接口传入的覆盖配置，非空字段优先。
        :param registered_ticket_nos_override: 联调用已登记集合覆盖。
        :param dry_run: 试运行开关，只对比不发送。
        :return: 执行结果摘要。
        """
        from modules.ticket.service.sync.ticket_version_registration_check_service import (
            TicketVersionRegistrationCheckService,
        )

        config = await TicketSyncConfigService.load_sync_config(db)
        check_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            config,
            "versionRegistrationCheck",
            TicketSyncConfigService.default_version_registration_check_config(),
        )
        if isinstance(config_override, dict):
            # 覆盖项合并后重跑一遍归一化，保证任务 kwargs 传入的字符串/别名取值可用。
            check_config = TicketSyncConfigService.normalize_version_registration_check_config(
                {**check_config, **{key: value for key, value in config_override.items() if value is not None}}
            )
        return await TicketVersionRegistrationCheckService.run_version_registration_check_async(
            db,
            config=check_config,
            trigger_source=trigger_source,
            registered_ticket_nos_override=registered_ticket_nos_override,
            dry_run=dry_run,
        )

    @classmethod
    async def preview_mention_rule_services_async(
        cls,
        db: AsyncSession,
        *,
        ticket_no: str,
        scene: str = "group_push",
    ) -> dict[str, Any]:
        """
        预览圈人规则解析结果（不发送）。

        按 scene 二选一：
        - group_push：对 groupPush.mentionRules 求值（群推送 @ 谁）；
        - person_reminder：对 personReminder.receiverRules 求值（催办发给谁）。

        :param db: 异步数据库会话。
        :param ticket_no: 工单号。
        :param scene: 预览场景 group_push / person_reminder。
        :return: 预览结果（命中规则、目标解析明细、最终收件人、是否回退现状）。
        """
        from modules.ticket.dao.ticket_dao import TicketDao
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        ticket = await TicketDao.get_ticket_by_no(db, ticket_no)
        if not ticket:
            raise ValueError(f"工单不存在: {ticket_no}")
        config = await TicketSyncConfigService.load_sync_config(db)
        workflow_status = await TicketDao.get_workflow_status_by_code(db, str(ticket.status or "").strip())
        status_name = str(getattr(workflow_status, "name", "") or "").strip()

        if scene == "person_reminder":
            person_config = TicketSyncConfigService.resolve_bitable_runtime_config(
                config,
                "personReminder",
                TicketSyncConfigService.default_person_reminder_config(),
            )
            rules = person_config.get("receiverRules") if isinstance(person_config.get("receiverRules"), list) else []
            preview = TicketGroupMentionRuleService.build_preview(
                db,
                ticket=ticket,
                rules=rules,
                hit_strategy=TicketGroupMentionRuleService.HIT_STRATEGY_FIRST,
                status_name=status_name,
            )
            preview["circleMode"] = str(person_config.get("circleMode") or "person")
            preview["receivers"] = person_config.get("receivers") or []
            preview["dataSource"] = person_config.get("dataSource") or "bitable"
            preview["ruleConfigured"] = bool(rules)
            return preview

        group_config = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
        rules = group_config.get("mentionRules") if isinstance(group_config.get("mentionRules"), list) else []
        preview = TicketGroupMentionRuleService.build_preview(
            db,
            ticket=ticket,
            rules=rules,
            hit_strategy=TicketGroupMentionRuleService.normalize_hit_strategy(
                group_config.get("mentionRuleHitStrategy")
            ),
            status_name=status_name,
        )
        preview["ruleConfigured"] = bool(rules)
        return preview
