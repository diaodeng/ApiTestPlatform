from sqlalchemy import text

from config.database import DATABASE_BACKEND, AsyncSessionLocal, Base, SessionLocal, engine
from config.seed_init_sql import auto_seed_if_needed
from utils.log_util import logger


def get_db_pro():
    """
    每一个请求处理完毕后会关闭当前连接，不同的请求使用不同的连接
    """
    current_db = SessionLocal()
    try:
        yield current_db
        current_db.commit()
    except Exception:
        current_db.rollback()
        raise
    finally:
        current_db.close()


async def async_get_db():
    """
    异步数据库会话依赖：供 async 接口使用，事务语义与 get_db_pro 完全一致：
    正常路径 commit、异常路径 rollback、最终关闭连接。
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_create_table():
    """
    应用启动时初始化数据库连接
    """
    logger.info("初始化数据库连接...")
    # 资源领域模型在 server.py 导入链中加载；这里保留显式导入，兼容直接调用初始化函数的场景。
    # Host 管理配置表：显式注册模型保证 create_all 能建出 sys_host_entry。
    from module_admin.entity.do import (
        host_manage_do as _admin_host_manage_do,  # noqa: F401
    )

    # sys_job 已无业务引用（定时任务迁移到 CeleryJobService），但初始化 SQL 仍导入
    # sys_job/sys_job_log 初始数据；显式注册模型保证 create_all 能建出该表，否则 seed 报缺表。
    from module_admin.entity.do import (
        job_do as _admin_job_do,  # noqa: F401
    )

    # 二次认证绑定表：显式注册模型保证 create_all 能建出 sys_user_2fa。
    from module_admin.entity.do import (
        user_2fa_do as _admin_user_2fa_do,  # noqa: F401
    )

    # 三方登录绑定表：显式注册模型保证 create_all 能建出 sys_user_auth。
    from module_admin.entity.do import (
        user_auth_do as _admin_user_auth_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        artifact_access_audit_do as _configuration_task_artifact_access_audit_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        resource_object_do as _configuration_task_resource_object_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        resource_transfer_do as _configuration_task_resource_transfer_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        stage_artifact_do as _configuration_task_stage_artifact_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        task_do as _configuration_task_task_do,  # noqa: F401
    )
    from modules.configuration_task.entity.do import (
        task_run_do as _configuration_task_task_run_do,  # noqa: F401
    )

    # 内网工具箱站点与书签表：显式注册模型保证 create_all 能建出该表。
    from modules.intranet.entity.do import (
        intranet_do as _intranet_do,  # noqa: F401
    )

    # Jenkins 实例与操作审计表：显式注册模型保证 create_all 能建出该表。
    from modules.jenkins.entity.do import (
        jenkins_do as _jenkins_do,  # noqa: F401
    )

    # 服务端异常事件聚合表：显式注册模型保证 create_all 能建出该表。
    from modules.monitor.entity.do import (
        exception_event_do as _monitor_exception_event_do,  # noqa: F401
    )

    # 后端日志探查拉取记录表：显式注册模型保证 create_all 能建出该表。
    from modules.ticket.entity.do import (
        ticket_backend_log_probe_record_do as _ticket_backend_log_probe_record_do,  # noqa: F401
    )

    # 工单AI诊断分层配置与字段字典表：显式注册模型保证 create_all 能建出该表。
    from modules.ticket.entity.do import (
        ticket_diag_config_do as _ticket_diag_config_do,  # noqa: F401
    )

    # 飞书群成员缓存和日志拉取待确认表，显式注册以便启动时自动建表。
    from modules.ticket.entity.do import (
        ticket_feishu_group_member_do as _ticket_feishu_group_member_do,  # noqa: F401
    )
    from modules.ticket.entity.do import (
        ticket_feishu_log_pull_pending_do as _ticket_feishu_log_pull_pending_do,  # noqa: F401
    )

    # 实例概念已合并进绑定（业务类型=jenkins 的启用绑定即实例）：
    # 旧版独立实例表已废弃；审计表结构从 instance_id 升级为 binding_id+owner_scope，
    # 旧结构的审计表直接删除（审计数据可丢弃），由下方 create_all 按新模型重建。
    _drop_legacy_jenkins_tables()
    Base.metadata.create_all(bind=engine)
    _ensure_credential_binding_owner_scope_column()
    _ensure_large_sys_config_value_column()
    _ensure_ticket_log_pull_ticket_id_nullable()
    _ensure_ticket_log_pull_record_poll_deadline_column()
    _ensure_ticket_log_pull_record_diagnosis_task_id_column()
    _ensure_backend_log_probe_record_deep_scan_columns()
    _ensure_celery_task_execution_log_trace_id_column()
    _ensure_celery_periodic_task_execution_mode_column()
    _ensure_hrm_project_business_code_column()
    _ensure_hrm_module_business_code_column()
    _ensure_ticket_role_columns()
    _ensure_ticket_classification_columns()
    _ensure_ticket_statistics_exclude_columns()
    _ensure_ai_provider_preferred_executor_column()
    _ensure_ai_provider_observability_columns()
    _ensure_ticket_ai_analysis_token_columns()
    _ensure_ticket_ai_analysis_resolved_ref_columns()
    _ensure_ai_analysis_error_code_columns()
    _ensure_ticket_ai_analysis_fingerprint_columns()
    _ensure_ticket_ai_analysis_active_lock()
    _ensure_user_config_unique_index()
    _ensure_unidata_export_task_engine_column()
    _ensure_unidata_export_task_agent_code_column()
    _ensure_unidata_export_task_name_column()
    _ensure_unidata_export_task_agent_persist_column()
    _ensure_unidata_datasource_agent_proxy_column()
    _ensure_unidata_datasource_ai_query_enabled_column()
    _ensure_credential_auth_config_browser_refresh_columns()
    logger.info("数据库连接成功")
    auto_seed_if_needed()


get_db = get_db_pro


def _ensure_large_sys_config_value_column():
    if DATABASE_BACKEND != "mysql":
        return

    try:
        with engine.begin() as connection:
            result = (
                connection.execute(
                    text(
                        """
                    SELECT DATA_TYPE
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'sys_config'
                      AND COLUMN_NAME = 'config_value'
                    """
                    )
                )
                .mappings()
                .first()
            )
            current_type = str((result or {}).get("DATA_TYPE") or "").lower()
            if current_type in {"longtext", ""}:
                return

            logger.info("检测到 sys_config.config_value 仍为短文本，升级为 LONGTEXT")
            connection.execute(
                text(
                    """
                    ALTER TABLE sys_config
                    MODIFY COLUMN config_value LONGTEXT NULL COMMENT '参数键值'
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"检查或升级 sys_config.config_value 字段失败: {exc}")


def _ensure_ticket_log_pull_ticket_id_nullable():
    if DATABASE_BACKEND != "mysql":
        return

    try:
        with engine.begin() as connection:
            result = (
                connection.execute(
                    text(
                        """
                    SELECT IS_NULLABLE
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'ticket_log_pull_record'
                      AND COLUMN_NAME = 'ticket_id'
                    """
                    )
                )
                .mappings()
                .first()
            )
            is_nullable = str((result or {}).get("IS_NULLABLE") or "").upper()
            if is_nullable == "YES":
                return

            logger.info("检测到 ticket_log_pull_record.ticket_id 仍为非空，升级为可空")
            connection.execute(
                text(
                    """
                    ALTER TABLE ticket_log_pull_record
                    MODIFY COLUMN ticket_id BIGINT NULL COMMENT '工单ID'
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_log_pull_record.ticket_id 字段失败: {exc}")


def _ensure_ticket_log_pull_record_diagnosis_task_id_column():
    """
    为 ticket_log_pull_record 补齐 diagnosis_task_id 字段，兼容旧库。
    该列承载 AI 自助拉取（ai_self_service 场景）的任务关联，审计追溯用。
    """
    if DATABASE_BACKEND != "mysql":
        return

    try:
        with engine.begin() as connection:
            result = (
                connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'ticket_log_pull_record'
                          AND COLUMN_NAME = 'diagnosis_task_id'
                        """
                    )
                )
                .mappings()
                .first()
            )
            if result:
                return
            logger.info("检测到 ticket_log_pull_record 缺少 diagnosis_task_id 列，自动补齐")
            connection.execute(
                text(
                    """
                    ALTER TABLE ticket_log_pull_record
                    ADD COLUMN diagnosis_task_id VARCHAR(32) NULL
                    COMMENT '发起本次拉取的AI分析任务ID（ai_self_service场景回填，审计追溯用）'
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_log_pull_record.diagnosis_task_id 字段失败: {exc}")


def _ensure_backend_log_probe_record_deep_scan_columns():
    """
    为 ticket_backend_log_probe_record 补齐 deep_scan / pod_ips 字段，兼容旧库
    （2026-11-16 深度探查 + 实例 IP 圈定功能新增列）。
    """
    if DATABASE_BACKEND != "mysql":
        return

    try:
        with engine.begin() as connection:
            for column_ddl in (
                "ADD COLUMN deep_scan TINYINT(1) NOT NULL DEFAULT 0 "
                "COMMENT '是否深度探查（文件不限大小/目录不限活性）'",
                "ADD COLUMN pod_ips VARCHAR(1024) NULL "
                "COMMENT '实例IP白名单（逗号分隔；空=不过滤）'",
                "ADD COLUMN date_filter VARCHAR(20) NULL "
                "COMMENT '日期过滤（YYYY-MM-DD；空=全部文件）'",
            ):
                column_name = column_ddl.split("ADD COLUMN ", 1)[1].split(" ")[0]
                result = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_backend_log_probe_record'
                              AND COLUMN_NAME = :column_name
                            """
                        ),
                        {"column_name": column_name},
                    )
                    .mappings()
                    .first()
                )
                if result:
                    continue
                logger.info(f"检测到 ticket_backend_log_probe_record 缺少 {column_name} 列，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket_backend_log_probe_record {column_ddl}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_backend_log_probe_record 深度探查字段失败: {exc}")


def _ensure_ticket_log_pull_record_poll_deadline_column():
    """
    为 ticket_log_pull_record 补齐 poll_deadline_at 字段，兼容旧库。
    """
    if DATABASE_BACKEND != "mysql":
        return

    try:
        with engine.begin() as connection:
            result = (
                connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'ticket_log_pull_record'
                          AND COLUMN_NAME = 'poll_deadline_at'
                        """
                    )
                )
                .mappings()
                .first()
            )
            if result:
                return
            logger.info("检测到 ticket_log_pull_record 缺少 poll_deadline_at 列，自动补齐")
            connection.execute(
                text(
                    """
                    ALTER TABLE ticket_log_pull_record
                    ADD COLUMN poll_deadline_at DATETIME NULL COMMENT '轮询截止时间'
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_log_pull_record.poll_deadline_at 字段失败: {exc}")


def _ensure_celery_task_execution_log_trace_id_column():
    """
    为 celery_task_execution_log 补齐 trace_id 字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                result = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'celery_task_execution_log'
                              AND COLUMN_NAME = 'trace_id'
                            """
                        )
                    )
                    .mappings()
                    .first()
                )
                if result:
                    return
                logger.info("检测到 celery_task_execution_log 缺少 trace_id 列，自动补齐")
                connection.execute(
                    text(
                        """
                        ALTER TABLE celery_task_execution_log
                        ADD COLUMN trace_id VARCHAR(64) NULL COMMENT '任务链路追踪ID' AFTER celery_task_id
                        """
                    )
                )
                return

            rows = connection.execute(text("PRAGMA table_info(celery_task_execution_log)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            if "trace_id" in existing_columns:
                return
            logger.info("检测到 sqlite celery_task_execution_log.trace_id 缺少，自动补齐")
            connection.execute(text("ALTER TABLE celery_task_execution_log ADD COLUMN trace_id VARCHAR(64)"))
    except Exception as exc:
        logger.warning(f"检查或升级 celery_task_execution_log.trace_id 字段失败: {exc}")


def _ensure_celery_periodic_task_execution_mode_column():
    """
    为 celery_periodic_task 补齐 execution_mode 字段，兼容旧库。
    """
    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                result = (
                    connection.execute(
                        text(
                            """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'celery_periodic_task'
                          AND COLUMN_NAME = 'execution_mode'
                        """
                        )
                    )
                    .mappings()
                    .first()
                )
                if result:
                    return
                logger.info("检测到 celery_periodic_task 缺少 execution_mode 列，自动补齐")
                connection.execute(
                    text(
                        """
                        ALTER TABLE celery_periodic_task
                        ADD COLUMN execution_mode VARCHAR(16) NOT NULL DEFAULT 'thread'
                        COMMENT '执行方式：thread/process'
                        AFTER queue_name
                        """
                    )
                )
                return

            if DATABASE_BACKEND == "sqlite":
                rows = connection.execute(text("PRAGMA table_info(celery_periodic_task)")).mappings().all()
                if any(str(row.get("name") or "") == "execution_mode" for row in rows):
                    return
                logger.info("检测到 sqlite celery_periodic_task 缺少 execution_mode 列，自动补齐")
                connection.execute(
                    text(
                        """
                        ALTER TABLE celery_periodic_task
                        ADD COLUMN execution_mode VARCHAR(16) NOT NULL DEFAULT 'thread'
                        """
                    )
                )
    except Exception as exc:
        logger.warning(f"检查或升级 celery_periodic_task.execution_mode 字段失败: {exc}")


def _ensure_hrm_project_business_code_column():
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                result = (
                    connection.execute(
                        text(
                            """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'hrm_project'
                          AND COLUMN_NAME = 'project_code'
                        """
                        )
                    )
                    .mappings()
                    .first()
                )
                if not result:
                    connection.execute(
                        text(
                            """
                            ALTER TABLE hrm_project
                            ADD COLUMN project_code VARCHAR(128) NULL COMMENT '项目业务码'
                            AFTER project_id
                            """
                        )
                    )
            else:
                rows = connection.execute(text("PRAGMA table_info(hrm_project)")).mappings().all()
                if not any(str(row.get("name") or "") == "project_code" for row in rows):
                    connection.execute(text("ALTER TABLE hrm_project ADD COLUMN project_code VARCHAR(128)"))
    except Exception as exc:
        logger.warning(f"检查或升级 hrm_project.project_code 字段失败: {exc}")


def _ensure_hrm_module_business_code_column():
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                result = (
                    connection.execute(
                        text(
                            """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'hrm_module'
                          AND COLUMN_NAME = 'module_code'
                        """
                        )
                    )
                    .mappings()
                    .first()
                )
                if not result:
                    connection.execute(
                        text(
                            """
                            ALTER TABLE hrm_module
                            ADD COLUMN module_code VARCHAR(128) NULL COMMENT '模块业务码'
                            AFTER module_id
                            """
                        )
                    )
            else:
                rows = connection.execute(text("PRAGMA table_info(hrm_module)")).mappings().all()
                if not any(str(row.get("name") or "") == "module_code" for row in rows):
                    connection.execute(text("ALTER TABLE hrm_module ADD COLUMN module_code VARCHAR(128)"))
    except Exception as exc:
        logger.warning(f"检查或升级 hrm_module.module_code 字段失败: {exc}")


def _ensure_ticket_role_columns():
    """
    为工单主表补齐 1线人员和内部负责人字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("first_line_assignee_id", "BIGINT", "1线人员ID", "first_line_assignee_name"),
        ("first_line_assignee_name", "VARCHAR(100)", "1线人员名称", "internal_owner_id"),
        ("internal_owner_id", "BIGINT", "内部工单负责人ID", "internal_owner_name"),
        ("internal_owner_name", "VARCHAR(100)", "内部工单负责人名称", None),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                existing_columns = {
                    row["COLUMN_NAME"]
                    for row in connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                for column_name, column_type, _comment, after_column in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info("检测到 ticket.%s 缺少，自动补齐", column_name)
                    after_clause = f" AFTER {after_column}" if after_column and after_column in existing_columns else ""
                    connection.execute(
                        text(
                            f"""
                            ALTER TABLE ticket
                            ADD COLUMN {column_name} {column_type} NULL COMMENT '{_comment}'{after_clause}
                            """
                        )
                    )
                return

            rows = connection.execute(text("PRAGMA table_info(ticket)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _comment, _ in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite ticket.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket 角色字段失败: {exc}")


def _ensure_ticket_classification_columns():
    """
    为工单主表补齐分类统计字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("issue_type_id", "VARCHAR(64)", "工单类型编码", "category_name"),
        ("issue_type_name", "VARCHAR(128)", "工单类型名称", "issue_type_id"),
        ("root_cause_type", "VARCHAR(128)", "根因分类", "is_problem"),
        ("solution_type", "VARCHAR(128)", "解决方式", "root_cause_type"),
        ("resolution_code", "VARCHAR(64)", "关闭结果编码", "solution_type"),
        ("resolution_name", "VARCHAR(128)", "关闭结果名称", "resolution_code"),
        ("problem_pattern_code", "VARCHAR(128)", "细分问题类型编码", "resolution_name"),
        ("problem_pattern_name", "VARCHAR(256)", "细分问题类型名称", "problem_pattern_code"),
        ("problem_pattern_confidence", "INT", "细分问题类型置信度，0-100", "problem_pattern_name"),
        ("problem_pattern_source", "VARCHAR(32)", "细分问题类型来源", "problem_pattern_confidence"),
        ("problem_pattern_verified", "TINYINT(1)", "细分问题类型是否人工确认", "problem_pattern_source"),
        ("problem_pattern_verified_by", "VARCHAR(100)", "细分问题类型确认人", "problem_pattern_verified"),
        ("problem_pattern_verified_at", "DATETIME", "细分问题类型确认时间", "problem_pattern_verified_by"),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                existing_columns = {
                    row["COLUMN_NAME"]
                    for row in connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                for column_name, column_type, _comment, after_column in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info(f"检测到 ticket.{column_name} 缺少，自动补齐")
                    after_clause = f" AFTER {after_column}" if after_column and after_column in existing_columns else ""
                    connection.execute(
                        text(
                            f"""
                            ALTER TABLE ticket
                            ADD COLUMN {column_name} {column_type} NULL COMMENT '{_comment}'{after_clause}
                            """
                        )
                    )
                    existing_columns.add(column_name)
                return

            rows = connection.execute(text("PRAGMA table_info(ticket)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _comment, _ in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite ticket.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket 分类统计字段失败: {exc}")


def _ensure_ticket_statistics_exclude_columns():
    """
    为工单主表补齐统计排除标记字段，兼容旧库。

    statistics_excluded 仅影响统计口径（意外批量新增等场景的口径剔除），
    与 del_flag 软删除语义不同：被排除工单仍在列表正常流转。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("statistics_excluded", "TINYINT(1)", "统计排除标记，1 时所有统计链路跳过该工单", "issue_relation_type"),
        ("statistics_excluded_at", "DATETIME", "统计排除标记时间", "statistics_excluded"),
        ("statistics_excluded_by", "VARCHAR(100)", "统计排除标记操作人", "statistics_excluded_at"),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                existing_columns = {
                    row["COLUMN_NAME"]
                    for row in connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                for column_name, column_type, _comment, after_column in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info(f"检测到 ticket.{column_name} 缺少，自动补齐")
                    after_clause = f" AFTER {after_column}" if after_column and after_column in existing_columns else ""
                    default_clause = " NOT NULL DEFAULT 0" if column_name == "statistics_excluded" else ""
                    by_default_clause = " NOT NULL DEFAULT ''" if column_name == "statistics_excluded_by" else ""
                    alter_sql = (
                        f"ADD COLUMN {column_name} {column_type}"
                        f"{default_clause}{by_default_clause} NULL COMMENT '{_comment}'{after_clause}"
                    )
                    connection.execute(text(f"ALTER TABLE ticket {alter_sql}"))
                    existing_columns.add(column_name)
                return

            rows = connection.execute(text("PRAGMA table_info(ticket)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _comment, _ in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite ticket.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket 统计排除字段失败: {exc}")


def _ensure_ai_provider_preferred_executor_column():
    """
    为 sys_ai_provider 补齐 preferred_executor 字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                row = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'sys_ai_provider'
                              AND COLUMN_NAME = 'preferred_executor'
                            """
                        )
                    )
                    .mappings()
                    .first()
                )
                if row:
                    return
                logger.info("检测到 sys_ai_provider 缺少 preferred_executor，自动补齐")
                connection.execute(
                    text(
                        """
                        ALTER TABLE sys_ai_provider
                        ADD COLUMN preferred_executor VARCHAR(64) NULL COMMENT 'Provider默认执行器'
                        """
                    )
                )
                return

            rows = connection.execute(text("PRAGMA table_info(sys_ai_provider)")).mappings().all()
            if any(str(item.get("name") or "") == "preferred_executor" for item in rows):
                return
            logger.info("检测到 sqlite sys_ai_provider 缺少 preferred_executor，自动补齐")
            connection.execute(text("ALTER TABLE sys_ai_provider ADD COLUMN preferred_executor VARCHAR(64)"))
    except Exception as exc:
        logger.warning(f"检查或升级 sys_ai_provider.preferred_executor 字段失败: {exc}")


def _ensure_ai_provider_observability_columns():
    """
    为 sys_ai_provider 补齐可观测上报字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("observability_enabled", "TINYINT(1) NOT NULL DEFAULT 0", "是否启用可观测上报", "AFTER worker_env"),
        ("observability_endpoint", "VARCHAR(500) NULL", "OTLP上报端点基础地址", "AFTER observability_enabled"),
        ("observability_auth_type", "VARCHAR(32) NULL", "可观测鉴权类型：bearer/basic", "AFTER observability_endpoint"),
        ("observability_api_key_prefix", "VARCHAR(128) NULL", "可观测密钥掩码前缀", "AFTER observability_auth_type"),
        ("observability_api_key_cipher_text", "TEXT NULL", "可观测鉴权密钥密文", "AFTER observability_api_key_prefix"),
        (
            "observability_service_name",
            "VARCHAR(128) NULL",
            "OTLP service.name",
            "AFTER observability_api_key_cipher_text",
        ),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                rows = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'sys_ai_provider'
                            """
                        )
                    )
                    .mappings()
                    .all()
                )
                existing_columns = {str(row.get("COLUMN_NAME") or "") for row in rows}
                for column_name, column_type, column_comment, column_position in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info(f"检测到 sys_ai_provider 缺少 {column_name} 列，自动补齐")
                    connection.execute(
                        text(
                            f"""
                            ALTER TABLE sys_ai_provider
                            ADD COLUMN {column_name} {column_type} COMMENT '{column_comment}' {column_position}
                            """
                        )
                    )
                    existing_columns.add(column_name)
                return

            rows = connection.execute(text("PRAGMA table_info(sys_ai_provider)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _column_comment, _column_position in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite sys_ai_provider.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE sys_ai_provider ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 sys_ai_provider 可观测字段失败: {exc}")


def _ensure_ticket_ai_analysis_token_columns():
    """
    为 ticket_ai_analysis_task 补齐 Token 统计与审计关联字段，兼容旧库。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("audit_execution_id", "BIGINT", "AI审计执行ID", "AFTER analysis_context"),
        ("input_token_count", "INT", "输入Token数", "AFTER audit_execution_id"),
        ("output_token_count", "INT", "输出Token数", "AFTER input_token_count"),
        ("total_token_count", "INT", "总Token数", "AFTER output_token_count"),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                rows = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_ai_analysis_task'
                            """
                        )
                    )
                    .mappings()
                    .all()
                )
                existing_columns = {str(row.get("COLUMN_NAME") or "") for row in rows}
                for column_name, column_type, column_comment, column_position in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info(f"检测到 ticket_ai_analysis_task 缺少 {column_name} 列，自动补齐")
                    connection.execute(
                        text(
                            f"""
                            ALTER TABLE ticket_ai_analysis_task
                            ADD COLUMN {column_name} {column_type} COMMENT '{column_comment}' {column_position}
                            """
                        )
                    )
                    existing_columns.add(column_name)
                return

            rows = connection.execute(text("PRAGMA table_info(ticket_ai_analysis_task)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _column_comment, _column_position in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite ticket_ai_analysis_task.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket_ai_analysis_task ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_ai_analysis_task token 统计字段失败: {exc}")


def _ensure_ticket_ai_analysis_resolved_ref_columns():
    """
    为 ticket_ai_analysis_task 补齐 ref 解析事实三列（2026-12-03 一期回传），兼容旧库。

    Agent 回传本次实际使用的分支/tag（repoResolution），任务历史展示需要；
    旧库无这三列时，ORM 全列查询会在启动阶段抛 Unknown column 并被 lifespan
    兜底吞掉（表现为 generator didn't yield），故启动时自动补齐。
    :return: 无
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    column_specs = [
        ("resolved_branch_name", "VARCHAR(200)", "实际使用的分支或tag（tag:名称）", "AFTER branch_name"),
        ("resolved_ref_type", "VARCHAR(20)", "实际ref类型：branch/tag", "AFTER resolved_branch_name"),
        (
            "resolved_ref_source",
            "VARCHAR(40)",
            "实际ref来源：explicit/version_branch/version_tag/default",
            "AFTER resolved_ref_type",
        ),
    ]

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                rows = (
                    connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_ai_analysis_task'
                            """
                        )
                    )
                    .mappings()
                    .all()
                )
                existing_columns = {str(row.get("COLUMN_NAME") or "") for row in rows}
                for column_name, column_type, column_comment, column_position in column_specs:
                    if column_name in existing_columns:
                        continue
                    logger.info(f"检测到 ticket_ai_analysis_task 缺少 {column_name} 列，自动补齐")
                    connection.execute(
                        text(
                            f"""
                            ALTER TABLE ticket_ai_analysis_task
                            ADD COLUMN {column_name} {column_type} COMMENT '{column_comment}' {column_position}
                            """
                        )
                    )
                    existing_columns.add(column_name)
                return

            rows = connection.execute(text("PRAGMA table_info(ticket_ai_analysis_task)")).mappings().all()
            existing_columns = {str(row.get("name") or "") for row in rows}
            for column_name, column_type, _column_comment, _column_position in column_specs:
                if column_name in existing_columns:
                    continue
                logger.info(f"检测到 sqlite ticket_ai_analysis_task.{column_name} 缺少，自动补齐")
                connection.execute(text(f"ALTER TABLE ticket_ai_analysis_task ADD COLUMN {column_name} {column_type}"))
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_ai_analysis_task ref 解析事实字段失败: {exc}")


def _ensure_ai_analysis_error_code_columns():
    """
    为工单 AI 任务和 AI 审计表补齐结构化错误码字段，兼容旧库。
    :return: 无
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    table_specs = {
        "ticket_ai_analysis_task": "失败错误码",
        "sys_ai_task_execution": "失败错误码",
    }
    try:
        with engine.begin() as connection:
            for table_name, column_comment in table_specs.items():
                if DATABASE_BACKEND == "mysql":
                    exists = connection.execute(
                        text(
                            """
                            SELECT 1
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = :table_name
                              AND COLUMN_NAME = 'error_code'
                            LIMIT 1
                            """
                        ),
                        {"table_name": table_name},
                    ).first()
                else:
                    columns = connection.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
                    exists = any(str(row.get("name") or "") == "error_code" for row in columns)
                if exists:
                    continue
                logger.info(f"检测到 {table_name} 缺少 error_code 列，自动补齐")
                if DATABASE_BACKEND == "mysql":
                    connection.execute(
                        text(
                            f"ALTER TABLE {table_name} ADD COLUMN error_code VARCHAR(100) NULL "
                            f"COMMENT '{column_comment}'"
                        )
                    )
                else:
                    connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN error_code VARCHAR(100)"))
    except Exception as exc:
        logger.warning(f"检查或升级 AI 分析错误码字段失败: {exc}")


def _ensure_ticket_ai_analysis_fingerprint_columns():
    """
    为工单 AI 任务补齐请求指纹字段及成功结果唯一索引，兼容旧库。
    :return: 无
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                existing_columns = {
                    str(row.get("COLUMN_NAME") or "")
                    for row in connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_ai_analysis_task'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                if "request_fingerprint" not in existing_columns:
                    logger.info("检测到 ticket_ai_analysis_task 缺少 request_fingerprint，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE ticket_ai_analysis_task ADD COLUMN request_fingerprint VARCHAR(64) NULL "
                            "COMMENT '分析请求指纹' AFTER total_token_count"
                        )
                    )
                if "success_fingerprint" not in existing_columns:
                    logger.info("检测到 ticket_ai_analysis_task 缺少 success_fingerprint，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE ticket_ai_analysis_task ADD COLUMN success_fingerprint VARCHAR(64) NULL "
                            "COMMENT '成功结果唯一指纹' AFTER request_fingerprint"
                        )
                    )
                index_rows = (
                    connection.execute(
                        text(
                            """
                        SELECT INDEX_NAME
                        FROM information_schema.STATISTICS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'ticket_ai_analysis_task'
                        """
                        )
                    )
                    .mappings()
                    .all()
                )
                index_names = {str(row.get("INDEX_NAME") or "") for row in index_rows}
                if "idx_ticket_ai_task_request_fingerprint" not in index_names:
                    connection.execute(
                        text(
                            "CREATE INDEX idx_ticket_ai_task_request_fingerprint "
                            "ON ticket_ai_analysis_task (request_fingerprint)"
                        )
                    )
                if "uk_ticket_ai_task_success_fingerprint" not in index_names:
                    connection.execute(
                        text(
                            "CREATE UNIQUE INDEX uk_ticket_ai_task_success_fingerprint "
                            "ON ticket_ai_analysis_task (success_fingerprint)"
                        )
                    )
                return

            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(ticket_ai_analysis_task)")).mappings().all()
            }
            if "request_fingerprint" not in columns:
                logger.info("检测到 sqlite ticket_ai_analysis_task 缺少 request_fingerprint，自动补齐")
                connection.execute(
                    text("ALTER TABLE ticket_ai_analysis_task ADD COLUMN request_fingerprint VARCHAR(64)")
                )
            if "success_fingerprint" not in columns:
                logger.info("检测到 sqlite ticket_ai_analysis_task 缺少 success_fingerprint，自动补齐")
                connection.execute(
                    text("ALTER TABLE ticket_ai_analysis_task ADD COLUMN success_fingerprint VARCHAR(64)")
                )
            index_names = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA index_list(ticket_ai_analysis_task)")).mappings().all()
            }
            if "idx_ticket_ai_task_request_fingerprint" not in index_names:
                connection.execute(
                    text(
                        "CREATE INDEX idx_ticket_ai_task_request_fingerprint "
                        "ON ticket_ai_analysis_task (request_fingerprint)"
                    )
                )
            if "uk_ticket_ai_task_success_fingerprint" not in index_names:
                connection.execute(
                    text(
                        "CREATE UNIQUE INDEX uk_ticket_ai_task_success_fingerprint "
                        "ON ticket_ai_analysis_task (success_fingerprint)"
                    )
                )
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_ai_analysis_task 指纹字段失败: {exc}")


def _ensure_ticket_ai_analysis_active_lock():
    """
    为工单 AI 任务表补齐活跃任务指纹锁字段及唯一索引，兼容旧库。

    活跃锁用于数据库级防重：任务进入 created/running 时写入请求指纹，
    终态置 NULL。唯一索引对 NULL 不去重，实现"同指纹最多一个活跃任务"。
    迁移时会把存量任务的活跃锁统一清空，避免历史执行中数据阻塞新任务。
    :return: 无
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                existing_columns = {
                    str(row.get("COLUMN_NAME") or "")
                    for row in connection.execute(
                        text(
                            """
                            SELECT COLUMN_NAME
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_ai_analysis_task'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                if "active_lock" not in existing_columns:
                    logger.info("检测到 ticket_ai_analysis_task 缺少 active_lock，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE ticket_ai_analysis_task ADD COLUMN active_lock VARCHAR(64) NULL "
                            "COMMENT '活跃任务指纹锁（created/running 时等于请求指纹，终态置空）' "
                            "AFTER success_fingerprint"
                        )
                    )
                # 补列后先清理存量值再建唯一索引，避免历史脏数据阻塞迁移。
                connection.execute(text("UPDATE ticket_ai_analysis_task SET active_lock = NULL"))
                index_names = {
                    str(row.get("INDEX_NAME") or "")
                    for row in connection.execute(
                        text(
                            """
                            SELECT INDEX_NAME
                            FROM information_schema.STATISTICS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'ticket_ai_analysis_task'
                            """
                        )
                    )
                    .mappings()
                    .all()
                }
                if "uk_ticket_ai_task_active_lock" not in index_names:
                    connection.execute(
                        text(
                            "CREATE UNIQUE INDEX uk_ticket_ai_task_active_lock ON ticket_ai_analysis_task (active_lock)"
                        )
                    )
                return

            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(ticket_ai_analysis_task)")).mappings().all()
            }
            if "active_lock" not in columns:
                logger.info("检测到 sqlite ticket_ai_analysis_task 缺少 active_lock，自动补齐")
                connection.execute(text("ALTER TABLE ticket_ai_analysis_task ADD COLUMN active_lock VARCHAR(64)"))
            connection.execute(text("UPDATE ticket_ai_analysis_task SET active_lock = NULL"))
            index_names = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA index_list(ticket_ai_analysis_task)")).mappings().all()
            }
            if "uk_ticket_ai_task_active_lock" not in index_names:
                connection.execute(
                    text("CREATE UNIQUE INDEX uk_ticket_ai_task_active_lock ON ticket_ai_analysis_task (active_lock)")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 ticket_ai_analysis_task 活跃锁字段失败: {exc}")


def _ensure_unidata_export_task_engine_column():
    """
    为批量导出任务表补齐 engine 列（执行引擎），兼容已按旧结构建表的环境。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_export_task'
                          AND COLUMN_NAME = 'engine'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_export_task 缺少 engine，自动补齐")
                    connection.execute(
                        text("ALTER TABLE unidata_export_task ADD COLUMN engine VARCHAR(16) NOT NULL DEFAULT ''")
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_export_task)")).mappings().all()
            }
            if "engine" not in columns:
                logger.info("检测到 sqlite unidata_export_task 缺少 engine，自动补齐")
                connection.execute(
                    text("ALTER TABLE unidata_export_task ADD COLUMN engine VARCHAR(16) NOT NULL DEFAULT ''")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_export_task 引擎字段失败: {exc}")


def _ensure_unidata_export_task_agent_code_column():
    """
    为批量导出任务表补齐 agent_code 列（指定执行节点），兼容已按旧结构建表的环境。

    执行节点代理类型的大批量导出需要把「页面手动指定的节点」固定下来，
    避免每批随机换机器；空串表示每批自动随机选择在线节点。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_export_task'
                          AND COLUMN_NAME = 'agent_code'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_export_task 缺少 agent_code，自动补齐")
                    connection.execute(
                        text("ALTER TABLE unidata_export_task ADD COLUMN agent_code VARCHAR(64) NOT NULL DEFAULT ''")
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_export_task)")).mappings().all()
            }
            if "agent_code" not in columns:
                logger.info("检测到 sqlite unidata_export_task 缺少 agent_code，自动补齐")
                connection.execute(
                    text("ALTER TABLE unidata_export_task ADD COLUMN agent_code VARCHAR(64) NOT NULL DEFAULT ''")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_export_task 执行节点字段失败: {exc}")


def _ensure_unidata_export_task_agent_persist_column():
    """为批量导出任务表补齐 agent_persist 列（二期执行节点留档状态 JSON），兼容已有任务表。"""
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_export_task'
                          AND COLUMN_NAME = 'agent_persist'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_export_task 缺少 agent_persist，自动补齐")
                    connection.execute(text("ALTER TABLE unidata_export_task ADD COLUMN agent_persist JSON NULL"))
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_export_task)")).mappings().all()
            }
            if "agent_persist" not in columns:
                logger.info("检测到 sqlite unidata_export_task 缺少 agent_persist，自动补齐")
                connection.execute(text("ALTER TABLE unidata_export_task ADD COLUMN agent_persist JSON"))
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_export_task 执行节点留档字段失败: {exc}")


def _ensure_unidata_export_task_name_column():
    """为批量导出任务表补齐 task_name 列，兼容已有任务表结构。"""
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_export_task'
                          AND COLUMN_NAME = 'task_name'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_export_task 缺少 task_name，自动补齐")
                    connection.execute(
                        text("ALTER TABLE unidata_export_task ADD COLUMN task_name VARCHAR(64) NOT NULL DEFAULT ''")
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_export_task)")).mappings().all()
            }
            if "task_name" not in columns:
                logger.info("检测到 sqlite unidata_export_task 缺少 task_name，自动补齐")
                connection.execute(
                    text("ALTER TABLE unidata_export_task ADD COLUMN task_name VARCHAR(64) NOT NULL DEFAULT ''")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_export_task 自定义名称字段失败: {exc}")


def _ensure_unidata_datasource_agent_proxy_column():
    """
    为数据查询数据源表补齐 use_agent_proxy 列（是否走执行节点代理），兼容已按旧结构建表的环境。

    存量 unidata_grid 类型（类型即代表走代理）在读取时按「类型或开关」双条件判定，
    因此补列后无需数据迁移即可保持既有行为。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_datasource'
                          AND COLUMN_NAME = 'use_agent_proxy'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_datasource 缺少 use_agent_proxy，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE unidata_datasource "
                            "ADD COLUMN use_agent_proxy VARCHAR(1) NOT NULL DEFAULT '0'"
                        )
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_datasource)")).mappings().all()
            }
            if "use_agent_proxy" not in columns:
                logger.info("检测到 sqlite unidata_datasource 缺少 use_agent_proxy，自动补齐")
                connection.execute(
                    text("ALTER TABLE unidata_datasource ADD COLUMN use_agent_proxy VARCHAR(1) NOT NULL DEFAULT '0'")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_datasource 执行节点代理字段失败: {exc}")


def _ensure_unidata_datasource_ai_query_enabled_column():
    """
    为数据查询数据源表补齐 ai_query_enabled 列（是否可用于AI分析查询），兼容已按旧结构建表的环境。

    默认 '0'（不开放）：AI 查询权限是独立于页面查询的显式授权，存量数据源不因补列自动开放；
    需要在数据源配置页逐个开启。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'unidata_datasource'
                          AND COLUMN_NAME = 'ai_query_enabled'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql unidata_datasource 缺少 ai_query_enabled，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE unidata_datasource "
                            "ADD COLUMN ai_query_enabled VARCHAR(1) NOT NULL DEFAULT '0'"
                        )
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(text("PRAGMA table_info(unidata_datasource)")).mappings().all()
            }
            if "ai_query_enabled" not in columns:
                logger.info("检测到 sqlite unidata_datasource 缺少 ai_query_enabled，自动补齐")
                connection.execute(
                    text("ALTER TABLE unidata_datasource ADD COLUMN ai_query_enabled VARCHAR(1) NOT NULL DEFAULT '0'")
                )
    except Exception as exc:
        logger.warning(f"检查或升级 unidata_datasource AI查询授权字段失败: {exc}")


def _drop_legacy_jenkins_tables():
    """
    清理 Jenkins 旧版表结构（仅针对昨天版本部署过的库，幂等）：
    - jenkins_instance：实例概念已合并进绑定（业务类型=jenkins 的启用绑定即实例），整表废弃；
    - jenkins_build_audit：主键口径从 instance_id 升级为 binding_id+owner_scope，
      审计数据可丢弃，检测到旧结构（存在 instance_id 列）时删除，由 create_all 按新模型重建。
    必须在 Base.metadata.create_all 之前执行。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                # 旧实例表直接废弃
                connection.execute(text("DROP TABLE IF EXISTS `jenkins_instance`"))
                # 旧结构审计表（含 instance_id 列）删除重建
                audit_column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'jenkins_build_audit'
                          AND COLUMN_NAME = 'instance_id'
                        """
                    )
                ).first()
                if audit_column_row:
                    logger.info("检测到 jenkins_build_audit 为旧结构（instance_id），删除后按新模型重建")
                    connection.execute(text("DROP TABLE `jenkins_build_audit`"))
            else:
                # sqlite：查 sqlite_master 判断表存在与旧列
                audit_exists = connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table' AND name='jenkins_build_audit'")
                ).first()
                connection.execute(text("DROP TABLE IF EXISTS jenkins_instance"))
                if audit_exists:
                    columns = {
                        row[1]
                        for row in connection.execute(text("PRAGMA table_info(jenkins_build_audit)").fetchall())
                    }
                    if "instance_id" in columns:
                        logger.info("检测到 jenkins_build_audit 为旧结构（instance_id），删除后按新模型重建")
                        connection.execute(text("DROP TABLE jenkins_build_audit"))
    except Exception as exc:  # noqa: BLE001 —— 清理失败不阻断启动（新库无旧表属正常）
        logger.warning(f"Jenkins 旧表清理跳过: {exc}")


def _ensure_credential_binding_owner_scope_column():
    """
    为凭证绑定表补齐 owner_scope 列（shared=共享/personal=个人），兼容旧库。
    个人绑定仅 Jenkins 自助链路当前使用；存量行默认 shared，语义不变。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'auth_credential_binding'
                          AND COLUMN_NAME = 'owner_scope'
                        """
                    )
                ).first()
                if column_row:
                    return
                logger.info("检测到 auth_credential_binding.owner_scope 缺少，自动补齐")
                connection.execute(
                    text(
                        "ALTER TABLE auth_credential_binding "
                        "ADD COLUMN owner_scope VARCHAR(16) NOT NULL DEFAULT 'shared' "
                        "COMMENT '绑定归属范围：shared=共享/personal=个人'"
                    )
                )
            else:
                columns = {
                    row[1]
                    for row in connection.execute(text("PRAGMA table_info(auth_credential_binding)").fetchall())
                }
                if "owner_scope" in columns:
                    return
                connection.execute(
                    text(
                        "ALTER TABLE auth_credential_binding "
                        "ADD COLUMN owner_scope VARCHAR(16) NOT NULL DEFAULT 'shared'"
                    )
                )
    except Exception as exc:  # noqa: BLE001 —— 加列失败不阻断启动
        logger.warning(f"auth_credential_binding.owner_scope 加列跳过: {exc}")


def _ensure_credential_auth_config_browser_refresh_columns():
    """
    为凭证认证配置表补齐 browser_refresh 自动刷新所需的两列，兼容旧库。

    refresh_execution_mode：浏览器刷新执行形态（auto=先纯请求后页面兜底/probe=纯请求/page=页面）；
    refresh_probe_urls：纯请求模式探活 URL 列表（JSON 数组），为空时服务端按
    browser_start_url → storageState.origins → cookie 域逐级推导。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                column_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'auth_credential_auth_config'
                          AND COLUMN_NAME = 'refresh_execution_mode'
                        """
                    )
                ).first()
                if column_row is None:
                    logger.info("检测到 mysql auth_credential_auth_config 缺少 refresh_execution_mode，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE auth_credential_auth_config "
                            "ADD COLUMN refresh_execution_mode VARCHAR(16) NOT NULL DEFAULT 'auto' "
                            "COMMENT 'browser_refresh执行形态：auto=先纯请求后页面兜底/probe=纯请求/page=页面' "
                            "AFTER target_host_patterns"
                        )
                    )
                probe_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'auth_credential_auth_config'
                          AND COLUMN_NAME = 'refresh_probe_urls'
                        """
                    )
                ).first()
                if probe_row is None:
                    logger.info("检测到 mysql auth_credential_auth_config 缺少 refresh_probe_urls，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE auth_credential_auth_config "
                            "ADD COLUMN refresh_probe_urls JSON NULL "
                            "COMMENT '纯请求模式探活URL列表，空时按起始地址/storageState/cookie域推导' "
                            "AFTER refresh_execution_mode"
                        )
                    )
                assertions_row = connection.execute(
                    text(
                        """
                        SELECT COLUMN_NAME
                        FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_NAME = 'auth_credential_auth_config'
                          AND COLUMN_NAME = 'refresh_probe_assertions'
                        """
                    )
                ).first()
                if assertions_row is None:
                    logger.info("检测到 mysql auth_credential_auth_config 缺少 refresh_probe_assertions，自动补齐")
                    connection.execute(
                        text(
                            "ALTER TABLE auth_credential_auth_config "
                            "ADD COLUMN refresh_probe_assertions JSON NULL "
                            "COMMENT '探活有效性断言（可多条全过才算有效），留空时仅看HTTP 200' "
                            "AFTER refresh_probe_urls"
                        )
                    )
                return
            columns = {
                str(row.get("name") or "")
                for row in connection.execute(
                    text("PRAGMA table_info(auth_credential_auth_config)")
                ).mappings().all()
            }
            if "refresh_execution_mode" not in columns:
                logger.info("检测到 sqlite auth_credential_auth_config 缺少 refresh_execution_mode，自动补齐")
                connection.execute(
                    text("ALTER TABLE auth_credential_auth_config ADD COLUMN refresh_execution_mode VARCHAR(16) NOT NULL DEFAULT 'auto'")
                )
            if "refresh_probe_urls" not in columns:
                logger.info("检测到 sqlite auth_credential_auth_config 缺少 refresh_probe_urls，自动补齐")
                connection.execute(
                    text("ALTER TABLE auth_credential_auth_config ADD COLUMN refresh_probe_urls JSON NULL")
                )
            if "refresh_probe_assertions" not in columns:
                logger.info("检测到 sqlite auth_credential_auth_config 缺少 refresh_probe_assertions，自动补齐")
                connection.execute(
                    text("ALTER TABLE auth_credential_auth_config ADD COLUMN refresh_probe_assertions JSON NULL")
                )
    except Exception as exc:
        logger.warning(f"检查或升级凭证认证配置浏览器刷新字段失败: {exc}")


def _ensure_user_config_unique_index():
    """
    为用户配置表补齐唯一索引，兼容旧库或create_all未创建约束的环境。
    """
    if DATABASE_BACKEND not in {"mysql", "sqlite"}:
        return

    try:
        with engine.begin() as connection:
            if DATABASE_BACKEND == "mysql":
                index_row = (
                    connection.execute(
                        text(
                            """
                            SELECT INDEX_NAME
                            FROM information_schema.STATISTICS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'sys_user_config'
                              AND INDEX_NAME = 'uk_sys_user_config_user_type_key'
                            """
                        )
                    )
                    .mappings()
                    .first()
                )
                if index_row:
                    return
                logger.info("检测到 sys_user_config 缺少唯一索引，自动补齐")
                connection.execute(
                    text(
                        """
                        ALTER TABLE sys_user_config
                        ADD UNIQUE KEY uk_sys_user_config_user_type_key (user_id, config_type, config_key)
                        """
                    )
                )
                return

            indexes = connection.execute(text("PRAGMA index_list(sys_user_config)")).mappings().all()
            if any(str(row.get("name") or "") == "uk_sys_user_config_user_type_key" for row in indexes):
                return
            logger.info("检测到 sqlite sys_user_config 缺少唯一索引，自动补齐")
            connection.execute(
                text(
                    """
                    CREATE UNIQUE INDEX uk_sys_user_config_user_type_key
                    ON sys_user_config (user_id, config_type, config_key)
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"检查或升级 sys_user_config 唯一索引失败: {exc}")
