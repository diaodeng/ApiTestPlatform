"""ServiceNow 手动拉取业务编排，所有覆盖仅在当前调用内生效。"""

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.entity.vo.ticket_service_now_manual_pull_vo import (
    ServiceNowManualPullRequestModel,
    ServiceNowManualPullResponseModel,
)
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from utils.log_util import logger


class TicketServiceNowManualPullService:
    """独立于多维表格 manual-run 的 ServiceNow 手动拉取入口。"""

    @classmethod
    def run(
        cls, request: ServiceNowManualPullRequestModel, current_user: CurrentUserModel
    ) -> ServiceNowManualPullResponseModel:
        """在线程内创建、提交或回滚并关闭同步会话，执行所选表的单轮拉取。"""
        selected = {row.table: row for row in request.tables if row.enabled}
        logger.info(
            f"ServiceNow 手动拉取开始: tables={list(selected)}, "
            f"override_window={request.override_apply_window}"
        )
        with SessionLocal() as db:
            try:
                config = TicketSyncConfigService.load_sync_config_sync(db)
                pull_config = TicketSyncConfigService.normalize_service_now_pull_config(config.get("snowPull"))
                configured_tables = {row["table"]: dict(row) for row in pull_config["tables"]}
                unknown = sorted(set(selected) - set(configured_tables))
                if unknown:
                    raise ValueError(f"未配置的 ServiceNow 表：{', '.join(unknown)}")
                # 必须显式停用未选表：归一化会补齐默认表，不能只发送选中的行。
                for table_name, table_config in configured_tables.items():
                    request_row = selected.get(table_name)
                    table_config["enabled"] = request_row is not None
                    if request_row is not None and request_row.query_override is not None:
                        table_config["queryOverride"] = request_row.query_override
                pull_config["enabled"] = True
                pull_config["tables"] = list(configured_tables.values())
                if request.override_apply_window is not None:
                    pull_config["overrideApplyWindow"] = request.override_apply_window
                result = TicketServiceNowPullService.run_service_now_pull_services(
                    db,
                    trigger_source="manual",
                    current_user=current_user,
                    service_now_pull_override=pull_config,
                )
                summary = ServiceNowManualPullResponseModel.model_validate(result)
                db.commit()
            except Exception:
                db.rollback()
                raise
        logger.info(
            f"ServiceNow 手动拉取结束: tables={list(selected)}, skipped={summary.skipped}, "
            f"queried={summary.recordCount}, synced={summary.syncedCount}, failed={summary.failedCount}"
        )
        return summary
