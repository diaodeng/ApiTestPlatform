"""配置任务运行域接口：只负责路由、鉴权、线程池包装和响应转换。"""

from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao
from modules.configuration_task.dao.task_dao import ConfigurationTaskVersionDao
from modules.configuration_task.entity.vo.task_vo import (
    AgentStepScreenshotModel,
    ConfigurationTaskCreateModel,
    ConfigurationTaskUpdateModel,
    RecordingAppendStageModel,
    RecordingToTemplateModel,
    StageApproveModel,
    StageReorderModel,
    StageSplitRuleModel,
    StepFragmentCreateFromVersionModel,
    StepFragmentCreateModel,
    StepFragmentInsertRefModel,
    StepFragmentRefreshRefModel,
    StepFragmentUpdateModel,
    TaskCredentialMappingSaveModel,
    TaskRunCreateModel,
    TaskRunQueryModel,
    TaskRunStopModel,
    TaskScheduleModel,
    TaskVersionCreateModel,
    TaskVersionUpdateModel,
)
from modules.configuration_task.service.artifact_access_service import (
    ConfigurationTaskArtifactAccessService,
)
from modules.configuration_task.service.artifact_service import ConfigurationTaskArtifactService
from modules.configuration_task.service.credential_mapping_service import (
    ConfigurationTaskCredentialMappingService,
)
from modules.configuration_task.service.report_service import ConfigurationTaskReportService
from modules.configuration_task.service.stage_service import ConfigurationTaskStageService
from modules.configuration_task.service.step_fragment_service import ConfigurationTaskStepFragmentService
from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService
from modules.configuration_task.service.task_schedule_service import (
    ConfigurationTaskScheduleService,
    ConfigurationTaskTemplateService,
)
from modules.configuration_task.service.task_service import ConfigurationTaskService
from modules.configuration_task.service.version_lifecycle_service import (
    ConfigurationTaskVersionLifecycleService,
)
from utils.response_util import ResponseUtil

taskController = APIRouter(prefix="/configuration-tasks", dependencies=[Depends(LoginService.get_current_user)])


def _result_response(result):
    """将任务服务结果转换成统一响应。"""
    data = getattr(result, "result", None)
    return (
        ResponseUtil.success(msg=result.message, data=data)
        if result.is_success
        else ResponseUtil.failure(msg=result.message, data=data)
    )


@taskController.get("", dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:list"))])
async def list_tasks(
    request: Request,
    keyword: str = "",
    limit: int = 50,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询配置任务列表。"""
    data = await ConfigurationTaskService.list_tasks(query_db, keyword, limit)
    return ResponseUtil.success(data=data)


@taskController.post("", dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:add"))])
async def create_task(
    request: Request,
    model: ConfigurationTaskCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """创建配置任务。"""
    result = await ConfigurationTaskService.create_task(query_db, model, current_user)
    return _result_response(result)


@taskController.get(
    "/runs",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_all_task_runs(
    request: Request,
    task_run_query: TaskRunQueryModel = Depends(),
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询全部运行记录；任务ID为可选筛选条件。

    注意：必须注册在 GET /{task_id} 之前，否则 "/runs" 会被单段
    路径参数路由捕获，task_id="runs" 转 int 触发 422。
    isPage=true 时走标准分页（rows/total/pageNum/pageSize/hasNext），
    否则保持旧行为按 limit 返回列表。
    """
    if task_run_query.is_page:
        data = await ConfigurationTaskRunService.list_runs_paged(
            query_db,
            task_run_query.page_num,
            task_run_query.page_size,
            task_run_query.task_id,
            task_run_query.agent_code,
            task_run_query.status,
            task_run_query.trigger_type,
        )
        return ResponseUtil.success(model_content=data)
    data = await ConfigurationTaskRunService.list_runs(
        query_db,
        task_run_query.task_id,
        task_run_query.agent_code,
        task_run_query.status,
        task_run_query.limit,
        task_run_query.trigger_type,
    )
    return ResponseUtil.success(data=data)


@taskController.get(
    "/fragments",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:list"))],
)
async def list_step_fragments(
    request: Request,
    keyword: str = "",
    category: str = "",
    status: str = "",
    limit: int = 100,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询步骤片段列表（含引用计数）。

    注意：必须注册在 GET /{task_id} 之前，否则 "/fragments" 会被单段
    路径参数路由捕获，task_id="fragments" 转 int 触发 422。
    """
    data = await ConfigurationTaskStepFragmentService.list_fragments(
        query_db, keyword=keyword, category=category, status=status, limit=limit
    )
    return ResponseUtil.success(data=data)


@taskController.get(
    "/fragments/categories",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:list"))],
)
async def list_step_fragment_categories(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询片段已使用的分类标签（筛选下拉）。"""
    data = await ConfigurationTaskStepFragmentService.list_categories(query_db)
    return ResponseUtil.success(data=data)


@taskController.get(
    "/fragments/{fragment_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:query"))],
)
async def get_step_fragment(
    request: Request,
    fragment_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询片段详情（含引用位置）。"""
    result = await ConfigurationTaskStepFragmentService.get_fragment(query_db, fragment_id)
    return _result_response(result)


@taskController.post(
    "/fragments",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:add"))],
)
async def create_step_fragment(
    request: Request,
    model: StepFragmentCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """手工创建步骤片段。"""
    result = await ConfigurationTaskStepFragmentService.create_fragment(
        query_db,
        fragment_name=model.fragment_name,
        steps=model.steps,
        category=model.category,
        description=model.description,
        mode=model.mode,
        variables=model.variables,
        remark=model.remark,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.put(
    "/fragments/{fragment_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:edit"))],
)
async def update_step_fragment(
    request: Request,
    fragment_id: int,
    model: StepFragmentUpdateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """更新片段；steps/variables 变化会递增 revision 供引用方检测。"""
    result = await ConfigurationTaskStepFragmentService.update_fragment(
        query_db,
        fragment_id,
        fragment_name=model.fragment_name,
        category=model.category,
        description=model.description,
        mode=model.mode,
        steps=model.steps,
        variables=model.variables,
        status=model.status,
        remark=model.remark,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.delete(
    "/fragments/{fragment_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:delete"))],
)
async def delete_step_fragment(
    request: Request,
    fragment_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """删除片段；存在版本阶段引用时拒绝。"""
    result = await ConfigurationTaskStepFragmentService.delete_fragment(
        query_db, fragment_id, operator=ConfigurationTaskStepFragmentService._operator(current_user)
    )
    return _result_response(result)


@taskController.post(
    "/fragments/from-version",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:fragment:add"))],
)
async def create_step_fragment_from_version(
    request: Request,
    model: StepFragmentCreateFromVersionModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """把版本中某个阶段（或一组 stepIds）沉淀为片段（复制语义，与源版本解耦）。"""
    try:
        version_id = int(model.version_id)
    except (TypeError, ValueError):
        return ResponseUtil.failure(msg="版本 ID 不合法")
    result = await ConfigurationTaskStepFragmentService.create_from_version(
        query_db,
        version_id=version_id,
        fragment_name=model.fragment_name,
        stage_key=model.stage_key,
        step_ids=model.step_ids,
        category=model.category,
        description=model.description,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.get(
    "/versions/{version_id}/fragment-refs",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_version_fragment_refs(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询版本的片段引用状态（编辑器同步提示数据源）。"""
    data = await ConfigurationTaskStepFragmentService.list_version_fragment_refs(query_db, version_id)
    return ResponseUtil.success(data=data)


@taskController.post(
    "/versions/{version_id}/fragment-refs/insert",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def insert_fragment_ref(
    request: Request,
    version_id: int,
    model: StepFragmentInsertRefModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """把片段作为草稿版本的新阶段插入（步骤展开追加到版本末尾）。"""
    result = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        query_db,
        version_id=version_id,
        fragment_id=int(model.fragment_id),
        stage_key=model.stage_key,
        stage_name=model.stage_name,
        variables_override=model.variables_override,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/fragment-refs/{stage_key}/refresh",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def refresh_fragment_ref(
    request: Request,
    version_id: int,
    stage_key: str,
    model: StepFragmentRefreshRefModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """把引用阶段的步骤刷新为片段当前内容（显式同步）。"""
    result = await ConfigurationTaskStepFragmentService.refresh_fragment_ref(
        query_db,
        version_id=version_id,
        stage_key=stage_key,
        variables_override=model.variables_override,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/fragment-refs/{stage_key}/detach",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def detach_fragment_ref(
    request: Request,
    version_id: int,
    stage_key: str,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """解除片段引用：阶段降级为普通阶段，步骤原样保留。"""
    result = await ConfigurationTaskStepFragmentService.detach_fragment_ref(
        query_db,
        version_id=version_id,
        stage_key=stage_key,
        operator=ConfigurationTaskStepFragmentService._operator(current_user),
    )
    return _result_response(result)


@taskController.get("/{task_id}", dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))])
async def get_task(
    request: Request,
    task_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询任务详情。"""
    data = await ConfigurationTaskService.get_task(query_db, task_id)
    return ResponseUtil.success(data=data) if data else ResponseUtil.failure(msg="任务不存在")


@taskController.put("/{task_id}", dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))])
async def update_task(
    request: Request,
    task_id: int,
    model: ConfigurationTaskUpdateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """更新任务基础信息。"""
    result = await ConfigurationTaskService.update_task(query_db, task_id, model, current_user)
    return _result_response(result)


@taskController.post(
    "/{task_id}/versions",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def create_task_version(
    request: Request,
    task_id: int,
    model: TaskVersionCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """创建任务版本草稿。"""
    result = await ConfigurationTaskService.create_version(query_db, task_id, model, current_user)
    return _result_response(result)


@taskController.get(
    "/{task_id}/versions",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_task_versions(
    request: Request,
    task_id: int,
    limit: int = 50,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询任务版本列表。"""
    data = await ConfigurationTaskService.list_versions(query_db, task_id, limit)
    return ResponseUtil.success(data=data)


@taskController.get(
    "/versions/{version_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def get_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询版本详情。"""
    data = await ConfigurationTaskService.get_version(query_db, version_id)
    return ResponseUtil.success(data=data) if data else ResponseUtil.failure(msg="版本不存在")


@taskController.put(
    "/versions/{version_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def update_task_version(
    request: Request,
    version_id: int,
    model: TaskVersionUpdateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """更新版本草稿。"""
    result = await ConfigurationTaskService.update_version(query_db, version_id, model, current_user)
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/publish",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:publish"))],
)
async def publish_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """发布任务版本。"""
    result = await ConfigurationTaskService.publish_version(query_db, version_id, current_user)
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/copy",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def copy_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """复制任意版本为新草稿（步骤/绑定/变量/阶段切分一并复制）。"""
    result = await ConfigurationTaskVersionLifecycleService.copy_version(query_db, version_id, current_user)
    return _result_response(result)


@taskController.delete(
    "/versions/{version_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def delete_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """删除版本草稿（仅草稿且无运行记录）。"""
    result = await ConfigurationTaskVersionLifecycleService.delete_version(query_db, version_id, current_user)
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/deprecate",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:publish"))],
)
async def deprecate_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """废弃已发布版本（下架，不可再运行，保留追溯）。"""
    result = await ConfigurationTaskVersionLifecycleService.deprecate_version(query_db, version_id, current_user)
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/unpublish",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:publish"))],
)
async def unpublish_task_version(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """撤销发布：回退为草稿；仅允许从未运行过的版本。"""
    result = await ConfigurationTaskVersionLifecycleService.unpublish_version(query_db, version_id, current_user)
    return _result_response(result)


@taskController.get(
    "/{task_id}/credential-mappings",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_task_credential_mappings(
    request: Request,
    task_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询任务的系统凭证映射。"""
    data = await ConfigurationTaskCredentialMappingService.list_mappings(query_db, task_id)
    return ResponseUtil.success(data=data)


@taskController.put(
    "/{task_id}/credential-mappings",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def save_task_credential_mappings(
    request: Request,
    task_id: int,
    model: TaskCredentialMappingSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """批量替换式保存任务的系统凭证映射（独立于版本快照，发布后可改）。"""
    result = await ConfigurationTaskCredentialMappingService.save_mappings(query_db, task_id, model, current_user)
    return _result_response(result)


@taskController.post(
    "/{task_id}/runs",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:run"))],
)
async def create_task_run(
    request: Request,
    task_id: int,
    model: TaskRunCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """创建配置任务运行并同步执行。"""
    result = await ConfigurationTaskRunService.create_run_and_execute(query_db, task_id, model, current_user)
    return _result_response(result)


@taskController.get(
    "/{task_id}/runs",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_task_runs(
    request: Request,
    task_id: int,
    task_run_query: TaskRunQueryModel = Depends(),
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询任务运行列表。isPage=true 时走标准分页，否则按 limit 返回列表。"""
    if task_run_query.is_page:
        data = await ConfigurationTaskRunService.list_runs_paged(
            query_db,
            task_run_query.page_num,
            task_run_query.page_size,
            str(task_id),
            task_run_query.agent_code,
            task_run_query.status,
            task_run_query.trigger_type,
        )
        return ResponseUtil.success(model_content=data)
    data = await ConfigurationTaskRunService.list_runs(query_db,
        str(task_id),
        task_run_query.agent_code,
        task_run_query.status,
        task_run_query.limit,
        task_run_query.trigger_type,)
    return ResponseUtil.success(data=data)


@taskController.post(
    "/runs/{task_run_id}/confirm",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:run"))],
)
async def confirm_task_run(
    request: Request,
    task_run_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """手动登录确认继续：登录完成后下发 continue_run_case 续跑。"""
    result = await ConfigurationTaskRunService.confirm_run(query_db, task_run_id, current_user)
    return _result_response(result)


@taskController.post(
    "/runs/{task_run_id}/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:run"))],
)
async def stop_task_run(
    request: Request,
    task_run_id: int,
    model: TaskRunStopModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """停止或取消运行。"""
    result = await ConfigurationTaskRunService.stop_run(query_db, task_run_id, model, current_user)
    return _result_response(result)


@taskController.get(
    "/runs/{task_run_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def get_task_run(
    request: Request,
    task_run_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询运行详情。"""
    data = await ConfigurationTaskRunService.get_run(query_db, task_run_id)
    return ResponseUtil.success(data=data) if data else ResponseUtil.failure(msg="运行记录不存在")


@taskController.post(
    "/versions/{version_id}/stages",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def save_version_stages(
    request: Request,
    version_id: int,
    rules: list[StageSplitRuleModel],
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """保存版本阶段切分；仅草稿可改。"""
    version = await ConfigurationTaskVersionDao.get_version(query_db, version_id)
    if not version:
        return ResponseUtil.failure(msg="版本不存在")
    result = await ConfigurationTaskStageService.save_version_stages(
        query_db,
        version,
        rules,
        ConfigurationTaskStageService._operator(current_user),
    )
    return _result_response(result)


@taskController.get(
    "/versions/{version_id}/stages",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_version_stages(
    request: Request,
    version_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询版本阶段定义。"""
    stages = await ConfigurationTaskStageDao.list_version_stages(query_db, version_id)
    return ResponseUtil.success(data=[ConfigurationTaskStageService.to_stage_def_model(row) for row in stages])


@taskController.post(
    "/versions/{version_id}/stages/append-recording",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def append_recording_stage(
    request: Request,
    version_id: int,
    model: RecordingAppendStageModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """把一条录制会话追加为草稿版本的新阶段（步骤拼接到版本末尾）。"""
    result = await ConfigurationTaskTemplateService.append_recording_stage(
        query_db, str(version_id), model, current_user
    )
    return _result_response(result)


@taskController.post(
    "/versions/{version_id}/stages/reorder",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def reorder_version_stages(
    request: Request,
    version_id: int,
    model: StageReorderModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """按提交顺序重排版本阶段（仅草稿；reorderSteps=True 时同步重排步骤序列）。"""
    result = await ConfigurationTaskTemplateService.reorder_version_stages(
        query_db, str(version_id), model.stage_keys, current_user, reorder_steps=model.reorder_steps
    )
    return _result_response(result)


@taskController.get(
    "/runs/{task_run_id}/stages",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def list_run_stages(
    request: Request,
    task_run_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询运行阶段列表。"""
    data = await ConfigurationTaskStageService.list_run_stages(query_db, task_run_id)
    return ResponseUtil.success(data=data)


@taskController.post(
    "/runs/stages/{run_stage_id}/approve",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:approve"))],
)
async def approve_run_stage(
    request: Request,
    run_stage_id: int,
    model: StageApproveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """审批 WRITE 阶段（通过或拒绝）。"""
    result = await ConfigurationTaskStageService.approve_stage(query_db, run_stage_id, model, current_user)
    return _result_response(result)


@taskController.post(
    "/runs/stages/{run_stage_id}/retry",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:run"))],
)
async def retry_run_stage(
    request: Request,
    run_stage_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """重试失败阶段；WRITE 阶段重试需重新审批。"""
    result = await ConfigurationTaskStageService.retry_stage(query_db, run_stage_id, current_user)
    return _result_response(result)


@taskController.get(
    "/runs/{task_run_id}/artifacts",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:artifact:query"))],
)
async def list_run_artifacts(
    request: Request,
    task_run_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """按任务和运行归属查询运行产物元数据。"""
    success, message, data = await ConfigurationTaskArtifactAccessService.list_artifacts(query_db,
        task_run_id,
        current_user,)
    return ResponseUtil.success(msg=message, data=data) if success else ResponseUtil.failure(msg=message)

@taskController.get(
    "/artifacts/{artifact_id}/preview",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:artifact:preview"))],
)
async def preview_artifact(
    request: Request,
    artifact_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """按 artifact_id 受控预览安全 MIME 产物正文。"""
    result = await ConfigurationTaskArtifactAccessService.access_artifact(query_db,
        artifact_id,
        current_user,
        "preview",)
    if not result.is_success or not result.result:
        return ResponseUtil.failure(
            msg=result.message,
            dict_content={"errorCode": result.error_code or "ARTIFACT_ACCESS_FAILED"},
        )
    content = result.result
    return StreamingResponse(
        iter([content.content]),
        media_type=content.mime_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(content.file_name)}",
            "Content-Length": str(content.file_size),
            "X-Artifact-Id": str(content.artifact_id),
            "X-Artifact-SHA256": content.sha256,
            "X-Content-Type-Options": "nosniff",
        },
    )


@taskController.get(
    "/artifacts/{artifact_id}/download",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:artifact:download"))],
)
async def download_artifact(
    request: Request,
    artifact_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """按 artifact_id 受控下载产物正文，不接受 resourceId 或 objectKey 授权。"""
    result = await ConfigurationTaskArtifactAccessService.access_artifact(query_db,
        artifact_id,
        current_user,
        "download",)
    if not result.is_success or not result.result:
        return ResponseUtil.failure(
            msg=result.message,
            dict_content={"errorCode": result.error_code or "ARTIFACT_ACCESS_FAILED"},
        )
    content = result.result
    return StreamingResponse(
        iter([content.content]),
        media_type=content.mime_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(content.file_name)}",
            "Content-Length": str(content.file_size),
            "X-Artifact-Id": str(content.artifact_id),
            "X-Artifact-SHA256": content.sha256,
            "X-Content-Type-Options": "nosniff",
        },
    )


@taskController.post(
    "/runs/artifacts/agent-report",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:artifact:upload"))],
)
async def agent_report_step_artifact(
    request: Request,
    model: AgentStepScreenshotModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """Agent 上报步骤截图/日志产物。"""
    result = await ConfigurationTaskArtifactService.register_agent_screenshot(query_db, model, current_user)
    return _result_response(result)


@taskController.post(
    "/runs/{task_run_id}/report",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:report:generate"))],
)
async def generate_run_report(
    request: Request,
    task_run_id: int,
    notify_feishu: bool = False,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """生成并归档运行报告（Word 兼容文件），可选飞书通知。"""
    result = await ConfigurationTaskReportService.generate_run_report(
        task_run_id, current_user, notify_feishu=notify_feishu
    )
    return _result_response(result)


@taskController.post(
    "/templates/from-recording",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def convert_recording_to_version(
    request: Request,
    model: RecordingToTemplateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """把录制会话转成任务版本草稿（录制→模板转换器）。"""
    result = await ConfigurationTaskTemplateService.convert_recording_to_version(query_db, model, current_user)
    return _result_response(result)


@taskController.get(
    "/{task_id}/schedule",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:query"))],
)
async def get_task_schedule(
    request: Request,
    task_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询任务定时触发配置。"""
    data = await ConfigurationTaskScheduleService.get_schedule(query_db, task_id)
    return ResponseUtil.success(data=data)


@taskController.put(
    "/{task_id}/schedule",
    dependencies=[Depends(CheckUserInterfaceAuth("configuration_task:task:edit"))],
)
async def save_task_schedule(
    request: Request,
    task_id: int,
    model: TaskScheduleModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """保存任务定时触发配置（启用时校验版本与 Agent 可用）。"""
    result = await ConfigurationTaskScheduleService.save_schedule(query_db, task_id, model, current_user)
    return _result_response(result)
