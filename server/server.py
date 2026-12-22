import asyncio
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI

from config.database import AsyncSessionLocal, SessionLocal, register_persistent_loop
from config.env import AppConfig
from config.get_db import init_create_table
from config.get_redis import RedisUtil
from exceptions.handle import handle_exception
from middlewares.handle import handle_middleware
from module_admin.controller.ai_config_controller import aiConfigController
from module_admin.controller.ai_prompt_template_controller import aiPromptTemplateController
from module_admin.controller.ai_provider_controller import aiProviderController
from module_admin.controller.ai_task_execution_controller import aiTaskExecutionController
from module_admin.controller.api_key_controller import apiKeyController
from module_admin.controller.cache_controller import cacheController
from module_admin.controller.captcha_controller import captchaController
from module_admin.controller.common_controller import commonController
from module_admin.controller.config_controller import configController
from module_admin.controller.dept_controller import deptController
from module_admin.controller.dict_controller import dictController
from module_admin.controller.global_config_controller import globalConfigController
from module_admin.controller.host_manage_controller import hostAgentBootstrapController, hostManageController
from module_admin.controller.job_controller import jobController
from module_admin.controller.log_controller import logController
from module_admin.controller.login_controller import loginController
from module_admin.controller.menu_controller import menuController
from module_admin.controller.notice_controller import noticeController
from module_admin.controller.oauth_admin_controller import oauthAdminController
from module_admin.controller.oauth_login_controller import accountOauthController, oauthLoginController
from module_admin.controller.online_controller import onlineController
from module_admin.controller.post_controler import postController
from module_admin.controller.role_controller import roleController
from module_admin.controller.security_2fa_controller import security2faController
from module_admin.controller.server_controller import serverController
from module_admin.controller.user_2fa_controller import user2faController
from module_admin.controller.user_config_controller import userConfigController
from module_admin.controller.user_controller import userController
from module_admin.controller.verify_2fa_controller import verify2faController
from module_admin.perms import register as register_admin_permission_defs
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from module_admin.service.global_config_service import GlobalConfigService as GlobalConfigSeedService
from module_admin.service.host_manage_recover_service import schedule_server_recover
from module_admin.service.login_2fa_service import Login2FAService
from module_admin.service.menu_sync_service import sync_registered_menus
from module_admin.service.oauth_login_service import OAuthLoginService
from module_hrm.controller.agent_controller import agentController as agentManagerController
from module_hrm.controller.api_controler import hrmApiController
from module_hrm.controller.case_controler import caseController
from module_hrm.controller.checkStatus_controler import qtrServiceStatusController
from module_hrm.controller.common_controller import hrmCommonController
from module_hrm.controller.config_controller import hrmConfigController
from module_hrm.controller.debugtalk_controller import debugtalkController
from module_hrm.controller.desktop_case_controller import (
    desktopCaseAssetController,
    desktopCaseController,
)
from module_hrm.controller.env_controller import envController
from module_hrm.controller.forward_rules_controller import forwardRulesController
from module_hrm.controller.module_common_prompt_controller import moduleCommonPromptController
from module_hrm.controller.module_controler import moduleController
from module_hrm.controller.project_controller import projectController
from module_hrm.controller.push_controller import pushController
from module_hrm.controller.qtrJob_controller import qtrJobController
from module_hrm.controller.report_controler import reportController
from module_hrm.controller.runner_controler import runnerController
from module_hrm.controller.suite_controller import suiteController
from module_hrm.controller.test_controller import mockController
from module_hrm.controller.tools_controller import toolsController
from module_hrm.controller.web_case_controller import webCaseController
from module_hrm.perms import register as register_hrm_permission_defs
from module_qtr.controller.agent_controller import agentController, startup_handler
from module_qtr.controller.agent_log_controller import agentLogController
from module_qtr.perms import register as register_agent_log_permission_defs
from modules.configuration_task.controller.agent_upload_file_controller import agentUploadFileController
from modules.configuration_task.controller.resource_controller import resourceController
from modules.configuration_task.controller.task_controller import taskController
from modules.configuration_task.perms import register as register_configuration_task_permission_defs
from modules.credential.controller.credential_controller import credentialController
from modules.intranet.controller.intranet_controller import intranetController
from modules.intranet.perms import register as register_intranet_permission_defs
from modules.jenkins.controller.jenkins_controller import jenkinsController
from modules.jenkins.perms import register as register_jenkins_permission_defs
from modules.jenkins.service.jenkins_binding_service import JenkinsBindingService
from modules.metrics.controller.metrics_collector_controller import metricsCollectorController
from modules.metrics.perms import register as register_metrics_permission_defs
from modules.metrics.service.metrics_collector_runtime_service import MetricsCollectorRuntimeService
from modules.monitor_log.controller.app_log_controller import appLogController
from modules.monitor_log.controller.exception_alert_config_controller import exceptionAlertController
from modules.monitor_log.controller.server_log_controller import serverLogController
from modules.monitor_log.perms import register as register_monitor_log_permission_defs
from modules.storage.controller.data_storage_controller import storageController
from modules.storage.perms import register as register_storage_permission_defs
from modules.ticket.controller.ticket_ai_controller import ticketAiController
from modules.ticket.controller.ticket_ai_mcp_controller import ticketAiMcpController
from modules.ticket.controller.ticket_ai_test_controller import ticketAiTestController
from modules.ticket.controller.ticket_backend_log_controller import ticketBackendLogController
from modules.ticket.controller.ticket_config_controller import ticketConfigController
from modules.ticket.controller.ticket_controller import ticketWebhookController
from modules.ticket.controller.ticket_crud_controller import ticketCrudController
from modules.ticket.controller.ticket_db_controller import ticketDbController
from modules.ticket.controller.ticket_diag_config_controller import ticketDiagConfigController
from modules.ticket.controller.ticket_issue_controller import ticketIssueController
from modules.ticket.controller.ticket_log_pull_controller import ticketLogPullController
from modules.ticket.controller.ticket_release_controller import ticketReleaseController
from modules.ticket.controller.ticket_status_summary_controller import ticketStatusSummaryController
from modules.ticket.controller.ticket_sync_controller import ticketSyncController
from modules.ticket.controller.ticket_version_controller import ticketVersionController
from modules.ticket.perms import register as register_ticket_permission_defs
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.collaboration.ticket_feishu_event_listener_service import TicketFeishuEventListenerService
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.unidata.controller.unidata_controller import unidataController
from modules.unidata.controller.unidata_datasource_controller import datasourceController
from modules.unidata.controller.unidata_job_controller import batchJobController
from modules.unidata.perms import register as register_unidata_permission_defs
from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_batch_export_service import UnidataBatchExportService
from modules.unidata.service.unidata_batch_job_service import UnidataBatchJobService
from sub_applications.handle import handle_sub_applications
from utils.common_util import worship
from utils.log_util import logger


# 生命周期事件
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        logger.info(f"{AppConfig.app_name}开始启动")
        worship()
        await init_create_table()
        # 大数据批量导出：重启后遗留的进行中任务标记失败（执行协程随进程丢失，需重新发起）
        async with AsyncSessionLocal() as export_db:
            await UnidataBatchExportService.fail_stale_tasks(export_db)
        # 登记主事件循环：供同步线程（飞书卡片回调）经 run_coroutine_threadsafe 提交导数任务
        runner.set_main_loop(asyncio.get_running_loop())
        # 主循环登记为常驻循环（循环感知会话工厂）：业务服务嵌套会话在主循环上
        # 执行时取到全局工厂，行为与历史直接用 AsyncSessionLocal 完全一致
        register_persistent_loop(asyncio.get_running_loop(), AsyncSessionLocal)
        # 大数据导数作业：同上，重启后遗留的进行中作业标记失败（可一键重试失败实例）
        async with AsyncSessionLocal() as job_db:
            await UnidataBatchJobService.fail_stale_jobs(job_db)
        register_admin_permission_defs()
        register_hrm_permission_defs()
        register_monitor_log_permission_defs()
        register_agent_log_permission_defs()
        register_ticket_permission_defs()
        register_metrics_permission_defs()
        register_unidata_permission_defs()
        register_storage_permission_defs()
        register_configuration_task_permission_defs()
        register_jenkins_permission_defs()
        register_intranet_permission_defs()
        sync_registered_menus(app)
        # 默认工作流初始化：init_default_workflow 已异步化（批1-2），事件循环内必须用
        # AsyncSession + await 调用，同步 Session 直调会拿到从未执行的协程（存量泄漏已修）；
        # 其余 3 个 ensure 仍是同步 DB 方法，继续走同步 Session。
        async with AsyncSessionLocal() as async_db:
            await TicketService.init_default_workflow(async_db)
        with SessionLocal() as db:
            TicketLogPullService.ensure_param_config_rows(db)
            JenkinsBindingService.ensure_default_param_rows(db)
            TicketAiAnalysisService.ensure_param_config_rows(db)
            AiPromptTemplateService.ensure_default_prompt_templates(db)
            # 二次认证系统参数默认值自动补齐（幂等，按 config_key 判重），无需手动执行种子SQL
            Login2FAService.ensure_param_config_rows(db)
            # 三方登录配置参数种子自动补齐（幂等，sys.login.oauth 键）
            OAuthLoginService.ensure_param_config_rows(db)
            # 全局系统配置参数种子自动补齐（幂等，跨域/同时登录/IP归属地等 sys.global.* 键）
            GlobalConfigSeedService.ensure_param_config_rows(db)
            db.commit()
        TicketLogPullService.resume_pending_records()
        TicketAiAnalysisService.resume_pending_tasks()
        app.state.redis = await RedisUtil.create_redis_pool()
        await RedisUtil.init_sys_dict(app.state.redis)
        await RedisUtil.init_sys_config(app.state.redis)
        await startup_handler(app)
        # Host 管理：服务端启动后后台增量恢复本机 hosts（create_task 派发，不阻塞启动）
        schedule_server_recover()
        TicketFeishuEventListenerService.start_from_config()
        MetricsCollectorRuntimeService.start(role="api")
        logger.info(f"{AppConfig.app_name}启动成功")
        yield
        try:
            MetricsCollectorRuntimeService.stop_all()
        except Exception:
            pass
        try:
            TicketFeishuEventListenerService.stop()
        except Exception as exc:
            logger.warning(f"飞书长连接监听停止失败: error={exc}")
        await RedisUtil.close_redis_pool(app)

    except Exception:
        # 启动异常必须完整记录并重新抛出：吞掉后 lifespan 生成器不会走到 yield，
        # uvicorn 只报误导性的 "generator didn't yield"，真实异常只能翻 stdout。
        err = traceback.format_exc()
        logger.error(f"应用启动异常:\n{err}")
        raise


# 初始化FastAPI对象
app = FastAPI(
    title=AppConfig.app_name,
    description=f"{AppConfig.app_name}接口文档",
    version=AppConfig.app_version,
    lifespan=lifespan,
)

# 挂载子应用
handle_sub_applications(app)
# 加载中间件处理方法
handle_middleware(app)
# 加载全局异常处理方法
handle_exception(app)


# 加载路由列表
controller_list = [
    {"router": loginController, "tags": ["登录模块"]},
    {"router": oauthLoginController, "tags": ["三方登录"]},
    {"router": accountOauthController, "tags": ["三方登录"]},
    {"router": oauthAdminController, "tags": ["系统管理-三方登录配置"]},
    {"router": verify2faController, "tags": ["二次认证"]},
    {"router": user2faController, "tags": ["二次认证"]},
    {"router": security2faController, "tags": ["系统管理-二次认证配置"]},
    {"router": captchaController, "tags": ["验证码模块"]},
    {"router": userController, "tags": ["系统管理-用户管理"]},
    {"router": userConfigController, "tags": ["系统管理-用户配置"]},
    {"router": roleController, "tags": ["系统管理-角色管理"]},
    {"router": menuController, "tags": ["系统管理-菜单管理"]},
    {"router": deptController, "tags": ["系统管理-部门管理"]},
    {"router": postController, "tags": ["系统管理-岗位管理"]},
    {"router": dictController, "tags": ["系统管理-字典管理"]},
    {"router": configController, "tags": ["系统管理-参数管理"]},
    {"router": globalConfigController, "tags": ["系统管理-系统配置"]},
    {"router": aiConfigController, "tags": ["系统管理-AI配置中心"]},
    {"router": aiProviderController, "tags": ["系统管理-AI Provider管理"]},
    {"router": aiTaskExecutionController, "tags": ["系统管理-AI执行审计管理"]},
    {"router": aiPromptTemplateController, "tags": ["系统管理-AI提示词管理"]},
    {"router": apiKeyController, "tags": ["系统管理-API Key管理"]},
    {"router": credentialController, "tags": ["系统管理-统一凭证管理"]},
    {"router": jenkinsController, "tags": ["Jenkins构建管理"]},
    {"router": noticeController, "tags": ["系统管理-通知公告管理"]},
    {"router": hostManageController, "tags": ["系统管理-Host管理"]},
    {"router": hostAgentBootstrapController, "tags": ["系统管理-Host管理"]},
    {"router": logController, "tags": ["系统管理-日志管理"]},
    {"router": onlineController, "tags": ["系统监控-在线用户"]},
    {"router": jobController, "tags": ["系统监控-定时任务"]},
    {"router": serverController, "tags": ["系统监控-服务监控"]},
    {"router": serverLogController, "tags": ["系统监控-服务端日志"]},
    {"router": exceptionAlertController, "tags": ["系统监控-异常告警配置"]},
    {"router": appLogController, "tags": ["系统监控-App日志"]},
    {"router": metricsCollectorController, "tags": ["系统监控-资源采集服务"]},
    {"router": resourceController, "tags": ["配置任务-资源管理"]},
    {"router": agentUploadFileController, "tags": ["配置任务-Agent上传目录"]},
    {"router": taskController, "tags": ["配置任务-任务管理"]},
    {"router": cacheController, "tags": ["系统监控-缓存监控"]},
    {"router": commonController, "tags": ["通用模块"]},
    {"router": projectController, "tags": ["HRM-项目管理"]},
    {"router": debugtalkController, "tags": ["项目管理-DebugTalk"]},
    {"router": moduleController, "tags": ["HRM-模块管理"]},
    {"router": moduleCommonPromptController, "tags": ["HRM-模块通用提示词"]},
    {"router": envController, "tags": ["HRM-环境管理"]},
    {"router": caseController, "tags": ["HRM-用例管理"]},
    {"router": runnerController, "tags": ["HRM-运行管理"]},
    {"router": reportController, "tags": ["HRM-报告管理"]},
    {"router": hrmConfigController, "tags": ["HRM-配置管理"]},
    {"router": hrmCommonController, "tags": ["HRM-common"]},
    {"router": hrmApiController, "tags": ["HRM-接口管理"]},
    {"router": qtrJobController, "tags": ["HRM-测试计划"]},
    {"router": suiteController, "tags": ["HRM-测试套件"]},
    {"router": qtrServiceStatusController, "tags": ["HRM-服务状态"]},
    {"router": agentController, "tags": ["QTR-Agent管理"]},
    {"router": agentLogController, "tags": ["QTR-Agent日志查看"]},
    {"router": mockController, "tags": ["QTR-mock管理"]},
    {"router": forwardRulesController, "tags": ["QTR-转发规则管理"]},
    {"router": agentManagerController, "tags": ["QTR-agent后台管理"]},
    {"router": pushController, "tags": ["推送配置管理"]},
    {"router": toolsController, "tags": ["工具"]},
    {"router": webCaseController, "tags": ["HRM-Web测试管理"]},
    {"router": desktopCaseAssetController, "tags": ["HRM-桌面测试资源"]},
    {"router": desktopCaseController, "tags": ["HRM-桌面测试管理"]},
    {"router": ticketCrudController, "tags": ["工单管理"]},
    {"router": ticketIssueController, "tags": ["工单问题归因"]},
    {"router": ticketSyncController, "tags": ["工单同步"]},
    {"router": ticketLogPullController, "tags": ["工单日志拉取"]},
    {"router": ticketDbController, "tags": ["工单DB在线查看"]},
    {"router": ticketBackendLogController, "tags": ["工单后端日志探查"]},
    {"router": ticketReleaseController, "tags": ["工单版本治理"]},
    {"router": ticketVersionController, "tags": ["工单版本中心"]},
    {"router": ticketAiController, "tags": ["工单AI分析"]},
    {"router": ticketAiTestController, "tags": ["工单AI测试"]},
    {"router": ticketConfigController, "tags": ["工单配置"]},
    {"router": ticketDiagConfigController, "tags": ["工单AI诊断配置"]},
    {"router": ticketAiMcpController, "tags": ["工单AI诊断MCP回调"]},
    {"router": ticketStatusSummaryController, "tags": ["工单状态总结"]},
    {"router": ticketWebhookController, "tags": ["工单消息回调"]},
    {"router": unidataController, "tags": ["大数据查询"]},
    {"router": datasourceController, "tags": ["大数据查询-数据源配置"]},
    {"router": batchJobController, "tags": ["大数据导数"]},
    {"router": storageController, "tags": ["数据存储配置"]},
    {"router": intranetController, "tags": ["内网工具箱"]},
]

for controller in controller_list:
    app.include_router(router=controller.get("router"), tags=controller.get("tags"))
