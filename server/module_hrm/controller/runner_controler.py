import asyncio
import logging
import uuid
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from config.get_db import get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from module_hrm.dao.report_dao import ReportDao
from module_hrm.dao.run_detail_dao import RunDetailDao
from module_hrm.entity.dto.case_dto import CaseModelForApi
from module_hrm.entity.vo.case_vo import CaseModel, CaseRunModel
from module_hrm.entity.vo.report_vo import ReportListModel, ReportRunStopModel
from module_hrm.entity.vo.run_detail_vo import RunDetailDelModel, RunDetailQueryModel
from module_hrm.enums.enums import CaseRunStatus
from module_hrm.service.debugtalk_service import DebugTalkHandler, DebugTalkService
from module_hrm.service.runner.case_data_handler import CaseInfoHandle, ForwardRulesHandler, ParametersHandler
from module_hrm.service.runner.case_runner import TestRunner
from module_hrm.service.runner.runner_service import fix_orphan_running_report, run_by_async, save_run_detail
from module_task.runtime_control import is_run_alive, request_run_stop
from utils.log_util import logger
from utils.message_util import TestResultPushHandler
from utils.page_util import PageResponseModel
from utils.response_util import ResponseUtil

runnerController = APIRouter(prefix='/hrm/runner', dependencies=[Depends(LoginService.get_current_user)])


@runnerController.post("/test",
                       response_model=CaseModel,
                       dependencies=[Depends(CheckUserInterfaceAuth('hrm:case:run'))])
@log_decorator(title='运行用例', business_type=0)
async def run_test(request: Request,
                   run_info: CaseRunModel,
                   query_db: Session = Depends(get_db),
                   current_user: CurrentUserModel = Depends(LoginService.get_current_user),
                   ):
    try:
        ForwardRulesHandler.transform(query_db, run_info)
        run_info.runner = current_user.user.user_id
        run_info.feishu_robot.push = run_info.push
        if run_info.is_async:
            asyncio.create_task(run_by_async(run_info, current_user))
            data = "请耐心等待运行结果"
        else:
            data = await run_by_async(run_info, current_user)

        return ResponseUtil.success(data=data, msg=data)
    except Exception as e:
        logger.exception(e)
        report_info = ReportListModel()
        report_info.status = CaseRunStatus.failed.value
        report_info.create_by = current_user.user.user_name
        # 异步推送失败消息：推送属旁路逻辑，失败不应阻塞错误响应返回，也不应在事件循环内做同步网络 IO
        asyncio.create_task(TestResultPushHandler(run_info, report_info).push_async(
            f"【{current_user.user.user_name}】于{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}开始的测试【{run_info.report_name}】失败了!\n{e}"))
        return ResponseUtil.error(msg=str(e))


@runnerController.post("/stop",
                       dependencies=[Depends(CheckUserInterfaceAuth('hrm:case:run'))])
@log_decorator(title='停止执行', business_type=1)
async def stop_run(request: Request,
                   stop_info: ReportRunStopModel,
                   query_db: Session = Depends(get_db),
                   current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    停止指定报告的手动执行。

    实现过程：
    1. 校验报告存在且状态为 running（9），已结束的报告返回失败提示；
    2. 两阶段判定执行实例是否存活（心跳键 hrm:run:state:{report_id} 是否存在，TTL 90s 自然过期）：
       存活 → 写入 Redis 停止标记（hrm:run:stop:{report_id}），执行循环在用例粒度轮询命中后中断并走中止收尾分支；
       不存活（孤儿报告：服务重启/执行实例崩溃）→ 直接将报告状态修正为已终止（warnings=7），
       保证点击停止必定生效、报告不会永久卡在执行中。
    3. 孤儿修正时同样写入停止标记作安全兜底（防止修正瞬间实例恰好复活消费旧标记歧义）。

    :param request: FastAPI 请求对象。
    :param stop_info: 停止请求体（reportId，兼容字符串 BIGINT）。
    :param query_db: 数据库会话。
    :param current_user: 当前登录用户，用于标记载荷记录操作人。
    :return: 停止结果响应。
    """
    try:
        report_info = await ReportDao.get_by_id(query_db, stop_info.report_id)
        if not report_info:
            return ResponseUtil.failure(msg=f"报告[{stop_info.report_id}]不存在")
        if report_info.status != CaseRunStatus.running.value:
            return ResponseUtil.failure(msg=f"报告[{stop_info.report_id}]当前状态非执行中，无需停止")

        # 孤儿判定：心跳键不存在说明执行实例已死亡（服务重启/崩溃后无法再消费停止标记）
        run_alive = is_run_alive(stop_info.report_id)
        # 无论存活与否都写停止标记：存活时供执行循环消费；孤儿时作安全兜底
        if not request_run_stop(stop_info.report_id, operator=current_user.user.user_name):
            return ResponseUtil.error(msg=f"写入停止标记失败[{stop_info.report_id}]，请检查 Redis 连接")

        if run_alive:
            logger.info(
                f"手动执行停止请求已提交：report_id={stop_info.report_id}，operator={current_user.user.user_name}"
            )
            return ResponseUtil.success(msg=f"停止指令已发送，报告[{stop_info.report_id}]将在当前用例执行完成后中断")

        # 孤儿报告分支：执行实例已不在，无人消费标记，复用公共修正方法直接置为已终止
        # （保留已有统计，test_duration 按 0 兜底；停止标记已在上方统一写入作兜底）
        fixed = await fix_orphan_running_report(
            query_db,
            stop_info.report_id,
            operator=f"手动停止（operator={current_user.user.user_name}）",
        )
        if fixed:
            return ResponseUtil.success(
                msg=f"执行实例已停止（服务重启或异常退出），报告[{stop_info.report_id}]状态已直接修正为已终止"
            )
        # 修正未生效（并发场景下已被其他入口修正）：重新拉取状态给出准确提示
        refreshed = await ReportDao.get_by_id(query_db, stop_info.report_id)
        if refreshed and refreshed.status != CaseRunStatus.running.value:
            return ResponseUtil.success(msg=f"报告[{stop_info.report_id}]已结束，无需停止")
        return ResponseUtil.error(msg=f"报告[{stop_info.report_id}]孤儿修正失败，请重试或联系管理员")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@runnerController.post("/debug",
                       response_model=PageResponseModel,
                       dependencies=[Depends(CheckUserInterfaceAuth(['hrm:api:debug', 'hrm:case:debug']))])
@log_decorator(title='调试用例', business_type=0)
async def for_debug(request: Request,
                    debug_info: CaseRunModel,
                    query_db: Session = Depends(get_db),
                    current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    try:
        ForwardRulesHandler.transform(query_db, debug_info)
        debug_info._semaphore = asyncio.Semaphore(1)
        debug_info.runner = current_user.user.user_id
        debug_info.log_level = logging.DEBUG
        debug_info.run_id = uuid.uuid4().hex
        case_data = debug_info.case_data
        if not isinstance(case_data, dict):
            case_data = case_data.model_dump(by_alias=True)
        page_query_result = CaseModelForApi(**case_data)
        data_for_run = CaseInfoHandle(query_db).from_page(page_query_result).toDebug(debug_info.env).run_data()
        case_obj = None
        async for case_obj in ParametersHandler.get_parameters_case([data_for_run]):
            case_obj = case_obj
            break

        if not case_obj: return ResponseUtil.success(msg="没有可执行的用例", data="没有可执行的用例")

        # # 读取项目debugtalk
        debugtalk_info = await DebugTalkService.project_debugtalk_map(query_db,
                                                                case_id=case_data["caseId"] or int(
                                                                    datetime.now().timestamp() * 1000000),
                                                                run_info=debug_info)
        # 调试链路与正式执行同口径的步骤默认超时（5s），防止调试请求无限挂死
        async with httpx.AsyncClient(verify=False, timeout=httpx.Timeout(debug_info.step_timeout or 5.0)) as client:
            debug_info._http_client = client
            test_runner = TestRunner(case_obj, debugtalk_info, debug_info)
            all_case_res = await test_runner.start()
        logger.info('执行成功')
        all_log = []
        steps_result = {}
        for case_result in all_case_res:
            case_run_data = case_result
            await save_run_detail(query_db, case_run_data, run_info=debug_info)

            for step in case_run_data.teststeps:
                steps_result[step.step_id] = step.result.model_dump(by_alias=True)
                all_log.append(step.result.logs)

            # all_log.append("\n".join(step_result.result.log.values()))
        data = ResponseUtil.success(data=steps_result)
        return data
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
    finally:
        DebugTalkHandler.del_run_module(debug_info.project_debugtalk_set.values())


@runnerController.get("/runHistory/{detail_id}",
                      response_model=PageResponseModel,
                      dependencies=[Depends(CheckUserInterfaceAuth(['hrm:history:detail']))])
async def run_history_detail(request: Request,
                             detail_id: int,
                             query_db: Session = Depends(get_db)):
    # 同步 DAO + 大 JSON 解压可能耗时较长，经线程池执行避免阻塞事件循环
    result = await run_in_threadpool(RunDetailDao.get_by_id, query_db, detail_id)
    run_detail = await run_in_threadpool(
        CaseInfoHandle(query_db).from_db_run_detail(result.run_detail).toPage().asCase().model_dump, by_alias=True
    )
    return ResponseUtil.success(
        data=run_detail)


@runnerController.get("/runHistoryList",
                      response_model=PageResponseModel,
                      dependencies=[
                          Depends(CheckUserInterfaceAuth(['hrm:history:list', 'hrm:case:history', 'hrm:api:history']))])
async def run_history_list(request: Request,
                           query_info: RunDetailQueryModel = Depends(RunDetailQueryModel.as_query),
                           query_db: Session = Depends(get_db),
                           current_user: CurrentUserModel = Depends(LoginService.get_current_user),
                           # data_scope_sql: DataScopeExpr = Depends(GetDataScope(HrmRunDetail, user_alias='manager')),
                           ):
    query_info.manager = current_user.user.user_id
    result = await RunDetailDao.list(query_db, query_info)
    return ResponseUtil.success(model_content=result)


@runnerController.delete("/runHistory",
                         response_model=PageResponseModel,
                         dependencies=[Depends(CheckUserInterfaceAuth(['hrm:history:delete']))])
async def run_history_del(request: Request,
                          query_info: RunDetailDelModel,
                          query_db: Session = Depends(get_db)):
    # 批量删除明细与错误记录可能耗时较长，经线程池执行避免阻塞事件循环
    result = await run_in_threadpool(RunDetailDao.delete, query_db, query_info.detail_ids)
    return ResponseUtil.success(dict_content={"msg": "删除成功"})
