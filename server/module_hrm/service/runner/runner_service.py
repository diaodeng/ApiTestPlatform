import asyncio
import gc
import multiprocessing
import os
import platform
import threading
import time
from collections import defaultdict
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.dao.case_dao import CaseDao
from module_hrm.dao.env_dao import EnvDao
from module_hrm.dao.report_dao import ReportDao
from module_hrm.dao.run_detail_dao import RunDetailDao
from module_hrm.dao.run_error_dao import RunErrorDao
from module_hrm.entity.do.case_do import HrmCase
from module_hrm.entity.do.suite_do import QtrSuite, QtrSuiteDetail
from module_hrm.entity.vo.case_vo import CaseRunModel, ProjectDebugtalkInfoModel
from module_hrm.entity.vo.case_vo_detail_for_run import TestCase
from module_hrm.entity.vo.env_vo import EnvModel
from module_hrm.entity.vo.report_vo import ReportCreatModel, ReportListModel
from module_hrm.entity.vo.run_detail_vo import HrmRunDetailModel
from module_hrm.enums.enums import (
    CaseRunStatus,
    CaseStatusEnum,
    DataType,
    QtrDataStatusEnum,
    RunTypeEnum,
)
from module_hrm.service.debugtalk_service import DebugTalkHandler, DebugTalkService
from module_hrm.service.runner.case_data_handler import CaseInfoHandle, ParametersHandler
from module_hrm.service.runner.case_runner import TestRunner
from module_hrm.service.runner.run_error_service import build_run_error_records, mark_case_run_failed
from module_task.runtime_control import (
    RUN_STATE_HEARTBEAT_SECONDS,
    RUN_STATE_TTL_SECONDS,
    TaskStopRequestedError,
    clear_run_state,
    filter_alive_run_states,
    is_run_stop_requested,
    is_task_stop_requested,
    refresh_run_state,
    request_run_stop,
)
from utils.log_util import logger
from utils.message_util import TestResultPushHandler
from utils.metrics.task_memory import get_task_memory_observer
from utils.snowflake import snowIdWorker

logger.info(f"平台信息：{platform.platform()}")
if "WSL" in str(platform.platform()):
    multiprocessing.set_start_method("spawn")


def build_run_detail_info(case_data, run_info) -> tuple[HrmRunDetailModel | None, list]:
    if case_data.case_id and isinstance(case_data.case_id, int):  # 没有ID的请求信息不记录
        # 保存前清空不必要的信息，减少数据存储
        case_data.config.variables = []
        case_data.config.headers = []
        # case_data.config.parameters = None

        for step in case_data.teststeps:
            step.variables = []

        run_detail_obj = HrmRunDetailModel()
        run_detail_obj.detail_id = snowIdWorker.get_id()
        run_detail_obj.manager = run_info.runner
        run_detail_obj.run_id = case_data.case_id
        run_detail_obj.report_id = run_info.report_id
        run_detail_obj.run_type = run_info.run_type
        run_detail_obj.run_name = case_data.config.name
        run_detail_obj.run_start_time = datetime.fromtimestamp(case_data.config.result.start_time_stamp)
        run_detail_obj.run_end_time = datetime.fromtimestamp(case_data.config.result.end_time_stamp)
        logger.debug(f"用例{case_data.config.name}执行完成时间，stamp：{case_data.config.result.end_time_stamp}")
        logger.debug(f"用例{case_data.config.name}执行完成时间，format：{case_data.config.result.end_time_iso}")
        logger.debug(f"用例{case_data.config.name}执行完成时间，case 耗时：{case_data.config.result.duration}")
        run_detail_obj.run_duration = case_data.config.result.duration
        run_detail_obj.run_detail = case_data.model_dump_json(by_alias=True)
        run_detail_obj.status = case_data.config.result.status
        return run_detail_obj, build_run_error_records(
            case_data,
            run_info,
            run_detail_obj.detail_id,
            run_detail_obj.run_name,
        )
    return None, []


async def save_run_detail(query_db, case_data, run_info):
    run_detail_obj, run_error_objs = build_run_detail_info(case_data, run_info)
    if run_detail_obj:
        run_detail = RunDetailDao.create(query_db, run_detail_obj)
        if run_error_objs:
            await RunErrorDao.create_bulk(query_db, run_error_objs)
            await run_in_threadpool(query_db.commit)
        return run_detail


async def run_by_single(
    case_data,
    run_info: CaseRunModel = None,
    semaphore: asyncio.Semaphore = None,
    debugtalk_info: ProjectDebugtalkInfoModel = None,
) -> list[TestCase]:
    # test_case = CaseInfoHandle(query_db).from_db(index).toRun(env_obj).run_data()
    test_case = case_data
    case_res_datas = []
    if not test_case.status == CaseStatusEnum.normal.value:
        status = CaseRunStatus.xfailed
        if test_case.status == CaseStatusEnum.xfailed.value:
            status = CaseRunStatus.xfailed
        elif test_case.status == CaseStatusEnum.xpassed.value:
            status = CaseRunStatus.xpassed
        elif test_case.status == CaseStatusEnum.skipped.value:
            status = CaseRunStatus.skipped

        test_case.config.result.status = status.value
        test_case.config.result.success = True
        test_case.config.result.start_time_stamp = datetime.now().timestamp()
        test_case.config.result.end_time_stamp = datetime.now().timestamp()
        for step in test_case.teststeps:
            step.result.success = True
            step.result.status = status.value
            step.result.logs.before_request = f"用例状态为[{status.name}]不执行"
        case_res_datas = [test_case]
    else:
        # func_map = debugtalk_info.func_map
        runner = TestRunner(test_case, debugtalk_info, run_info)
        case_res_datas = await runner.start()
    return case_res_datas


async def run_by_batch(run_info: CaseRunModel, user=None) -> list[bool | int]:
    """
    批量组装用例数据
    :param test_list:
    :param base_url: str: 环境地址
    :param type: str：用例级别
    :param mode: boolean：True 同步 False: 异步
    :return: tuple[int, int, int]
    """

    async def get_case_data(query_db: Session, all_cases, data_type, ids: list):
        tmp_case_info_query = (
            query_db.query(HrmCase.project_id, HrmCase.module_id, HrmCase.case_id)
            .filter(HrmCase.status != CaseStatusEnum.disabled.value)
            .filter(HrmCase.type == DataType.case.value)
        )
        if data_type == RunTypeEnum.project.value:
            tmp_case_info_query = tmp_case_info_query.filter(HrmCase.project_id.in_(ids))
        elif data_type == RunTypeEnum.model.value:
            tmp_case_info_query = tmp_case_info_query.filter(HrmCase.module_id.in_(ids))
        else:
            tmp_case_info_query = tmp_case_info_query.filter(HrmCase.case_id.in_(ids))
        tmp_case_info_query = await run_in_threadpool(tmp_case_info_query.all)
        for project_id, _module_id, case_id in tmp_case_info_query:
            all_cases[project_id].append(case_id)

    success = True
    total_count: int = 0
    success_count: int = 0
    failed_count: int = 0
    all_cases = defaultdict(list)
    with SessionLocal() as query_db:
        if run_info.run_type == RunTypeEnum.suite.value:
            all_suite_orm = await run_in_threadpool(
                query_db.query(QtrSuite).filter(QtrSuite.suite_id.in_(run_info.ids)).order_by(QtrSuite.order_num).all
            )
            for suite_orm in all_suite_orm:
                if run_info.run_by_sort:
                    all_suite_content_orm = await run_in_threadpool(
                        query_db.query(QtrSuiteDetail)
                        .filter(QtrSuiteDetail.suite_id == suite_orm.suite_id)
                        .filter(QtrSuiteDetail.status == QtrDataStatusEnum.normal.value)
                        .order_by(QtrSuiteDetail.order_num)
                        .all
                    )
                    for suite_content_orm in all_suite_content_orm:
                        suite_data_id = suite_content_orm.data_id
                        data_type = suite_content_orm.data_type
                        await get_case_data(query_db, all_cases, data_type, [suite_data_id])
                else:
                    all_case_item = await run_in_threadpool(
                        query_db.query(QtrSuiteDetail.data_id)
                        .filter(QtrSuiteDetail.suite_id == suite_orm.suite_id)
                        .filter(QtrSuiteDetail.data_type == DataType.case.value)
                        .filter(QtrSuiteDetail.status == QtrDataStatusEnum.normal.value)
                        .order_by(QtrSuiteDetail.order_num)
                        .all
                    )
                    await get_case_data(
                        query_db, all_cases, RunTypeEnum.case.value, [case_item[0] for case_item in all_case_item]
                    )

                    all_not_case_item: list[type[QtrSuiteDetail]] = await run_in_threadpool(
                        query_db.query(QtrSuiteDetail)
                        .filter(QtrSuiteDetail.suite_id == suite_orm.suite_id)
                        .filter(QtrSuiteDetail.data_type != DataType.case.value)
                        .filter(QtrSuiteDetail.status == QtrDataStatusEnum.normal.value)
                        .order_by(QtrSuiteDetail.order_num)
                        .all
                    )
                    for not_case_item in all_not_case_item:
                        run_type = (
                            RunTypeEnum.project.value
                            if not_case_item.data_type == RunTypeEnum.project.value
                            else RunTypeEnum.model.value
                        )

                        await get_case_data(query_db, all_cases, run_type, [not_case_item.data_id])
        else:
            await get_case_data(query_db, all_cases, run_info.run_type, run_info.ids)
        env_orm = await run_in_threadpool(EnvDao.get_env_by_id, query_db, run_info.env)
    env_obj = EnvModel.model_validate(env_orm)

    def _check_run_stop() -> None:
        """
        统一检查手动终止请求：定时任务链路按 task_id（Celery 停止标记），
        手动执行链路按 report_id（报告页停止按钮写入的标记）。命中即抛中止异常。
        """
        task_id = int((run_info.global_vars or {}).get("_task_id") or 0)
        if task_id and is_task_stop_requested(task_id):
            raise TaskStopRequestedError("任务已手动终止")
        report_id = int(run_info.report_id or 0)
        if report_id and report_id > 0 and is_run_stop_requested(report_id):
            raise TaskStopRequestedError("执行已手动停止")

    try:
        limit = httpx.Limits(max_connections=100, max_keepalive_connections=50)
        # client 级默认超时：未启用步骤级超时的请求兜底，避免请求无限等待占死信号量槽位。
        # 注意：case_runner 中步骤未启用超时时曾显式传 timeout=None，会覆盖为无限等待（已实测验证），
        # 因此 case_runner 侧同步改为传 run_info.step_timeout，此处两者口径一致（默认 5s）。
        default_timeout = httpx.Timeout(run_info.step_timeout or 5.0)
        async with httpx.AsyncClient(limits=limit, http2=True, timeout=default_timeout) as client:
            run_info._http_client = client
            for project_id, ids in all_cases.items():  # 按项目执行
                _check_run_stop()
                if not ids:
                    continue

                with SessionLocal() as db:
                    debugtalk_info = await DebugTalkService.project_debugtalk_map(db, project_id, run_info=run_info)

                res_data = await run_by_concurrent(list(ids), env_obj, run_info, debugtalk_info)
                total_count += res_data[0]
                success_count += res_data[1]
                failed_count += res_data[2]
    except TaskStopRequestedError:
        # 手动终止请求必须原样向上抛出，交给 run_by_async 的中止分支处理报告状态，
        # 不能落入下方 except Exception 被当作执行失败吞掉
        raise
    except Exception as e:
        logger.error(f"运行用例失败，错误信息：{e}")
        logger.exception(e)
        success = False
        # ReportDao.update(query_db, run_info.report_id, 0, total_count, CaseRunStatus.failed)
        # raise e

    finally:
        DebugTalkHandler.del_run_module(run_info.project_debugtalk_set.values())
        # 全量 GC 可能停顿数百毫秒，放线程池执行避免阻塞事件循环
        await run_in_threadpool(gc.collect)
    return [success, total_count, success_count, failed_count]


async def get_case_info_batch(case_ids, env_obj) -> AsyncGenerator[TestCase, None]:
    async for case_obj in CaseDao.get_case_by_ids_iter(case_ids):
        with SessionLocal() as session:
            test_case = CaseInfoHandle(session).from_db(case_obj).toRun(env_obj).run_data()
        async for case_data in ParametersHandler.get_parameters_case([test_case]):
            yield case_data


async def _run_result_write_worker(
    result_queue: asyncio.Queue, worker_count, run_info, stats: dict, lock: asyncio.Lock
):
    buffer = []
    error_buffer = []
    batch_size = 100

    async def _flush():
        """
        批量落库一批执行明细与错误事件。

        实现过程：
        1. 开独立同步会话，批量写入 run_detail / run_error 并提交，同时推进报告进度；
        2. 写库失败时重试一次，仍失败则记入 stats["write_failed"] 并放弃该批，
           保证 writer 不因单批失败中断消费，已执行用例的结果损失可见（日志+统计）而非静默。
        """
        nonlocal buffer, error_buffer
        if not buffer:
            return
        for attempt in range(2):
            try:
                with SessionLocal() as db:
                    await RunDetailDao.create_bulk(db, buffer)
                    await RunErrorDao.create_bulk(db, error_buffer)
                    await run_in_threadpool(db.commit)
                    await ReportDao.update(
                        db, run_info.report_id, stats["success"], stats["total"], CaseRunStatus.running
                    )
                buffer = []
                error_buffer = []
                return
            except Exception as flush_exc:
                if attempt == 0:
                    logger.warning(
                        f"执行结果批量落库失败，重试一次：{flush_exc}，本批明细数={len(buffer)}"
                    )
                    continue
                logger.error(
                    f"执行结果批量落库重试后仍失败，本批{len(buffer)}条明细结果丢失：{flush_exc}",
                    exc_info=True,
                )
                async with lock:
                    stats["write_failed"] = stats.get("write_failed", 0) + len(buffer)
                buffer = []
                error_buffer = []

    finished_workers = 0

    try:
        while True:
            item = await result_queue.get()

            if item is None:
                finished_workers += 1
                if finished_workers == worker_count:
                    break
                continue

            data: TestCase = item
            success = 0
            failed = 0
            if data.config.result.status in [
                CaseRunStatus.passed.value,
                CaseRunStatus.skipped.value,
                CaseRunStatus.xpassed.value,
            ]:
                success += 1
            elif data.config.result.status == CaseRunStatus.failed.value:
                failed += 1
            async with lock:
                stats["success"] += success
                stats["failed"] += failed
                stats["total"] += 1

            run_detail_obj, run_error_objs = build_run_detail_info(data, run_info)
            if run_detail_obj:
                buffer.append(run_detail_obj)
                error_buffer.extend(run_error_objs)

            if len(buffer) >= batch_size:
                await _flush()
    except asyncio.CancelledError:
        # 被取消（服务重启等意外取消场景）时兜底 flush 缓冲中已执行的结果，
        # 不让最后不满一批的结果因协程取消而静默丢失；flush 后继续传播取消
        await _flush()
        raise

    await _flush()


async def _run_worker(
    queue: asyncio.Queue,
    semaphore: asyncio.Semaphore,
    debugtalk_info: ProjectDebugtalkInfoModel,
    result_queue: asyncio.Queue,
    run_info,
):
    def _worker_stop_hit() -> bool:
        """
        worker 侧停止检查：定时任务按 task_id、手动执行按 report_id，任一命中即视为已请求终止。
        """
        task_id = int((getattr(run_info, "global_vars", {}) or {}).get("_task_id") or 0)
        if task_id and is_task_stop_requested(task_id):
            return True
        report_id = int(getattr(run_info, "report_id", 0) or 0)
        return bool(report_id > 0 and is_run_stop_requested(report_id))

    while True:
        case_data = await queue.get()
        if case_data is None:
            await result_queue.put(None)
            queue.task_done()
            break
        if _worker_stop_hit():
            # 检测到手动终止标记：不抛异常也不直接退出，改为丢弃当前用例并继续排水。
            # 直接 break 的隐患：队列满时生产者阻塞在 run_queue.put 上到不了检查点，
            # 若全部 worker 同时退出，剩余用例无人消费 → 生产者 put 永久阻塞（第二种死锁形态）。
            # 排水模式：持续取空队列直到哨兵 None，保证生产者必然恢复并到达停止检查点。
            queue.task_done()
            continue
        try:
            res_list = await run_by_single(case_data, run_info, semaphore, debugtalk_info=debugtalk_info)
        except Exception as e:
            logger.warning(f"用例执行异常：{case_data}, 异常信息：{e}")
            mark_case_run_failed(case_data, e)
            res_list = [case_data]

        if not res_list:
            queue.task_done()
            continue
        for res_data in res_list:
            await result_queue.put(res_data)
        queue.task_done()


async def run_by_concurrent(
    case_ids: list[int], env_obj, run_info: CaseRunModel = None, debugtalk_info: ProjectDebugtalkInfoModel = None
) -> list[int]:
    """
    并发执行多个用例
    """
    result_status_lock = asyncio.Lock()
    stats = {"total": 0, "success": 0, "failed": 0}
    run_queue = asyncio.Queue(maxsize=500)
    result_queue = asyncio.Queue(maxsize=600)
    if run_info.run_by_sort:
        run_info.concurrent = 1
    semaphore = asyncio.Semaphore(run_info.concurrent)
    run_info._semaphore = semaphore

    concurrent = min(int(run_info.concurrent * 1.5), 20)
    tasks = [
        asyncio.create_task(
            _run_worker(
                run_queue,
                semaphore,
                debugtalk_info=debugtalk_info,
                result_queue=result_queue,
                run_info=run_info,
            )
        )
        for i in range(concurrent)
    ]

    writer_task = asyncio.create_task(
        _run_result_write_worker(
            result_queue,
            concurrent,
            run_info,
            stats=stats,
            lock=result_status_lock,
        )
    )

    async def _stop_all_workers():
        """
        手动终止时整组停止 worker 与 writer（优雅停机，不 cancel）。

        实现过程：
        1. 非阻塞清空执行队列中尚未开始执行的用例；
        2. 向执行队列投 worker_count 个 None 哨兵：等待取数的 worker 取到哨兵后退出，
           正在执行用例的 worker 跑完当前用例（步骤超时 5s 兜底单步阻塞）后由排水循环退出；
        3. gather 等待全部 worker 退出：worker 退出时各自向结果队列投 None，
           writer 凑齐 worker_count 个 None 后 flush 缓冲并自然退出；
        4. 最后等待 writer 退出，保证在途结果完整落库。

        不 cancel 的原因（2026-11-13 事故复盘）：硬 cancel worker 会把 CancelledError 打进
        用例执行链， worker 收尾时仍向结果队列投递结果，而 writer 已被同时取消无人消费，
        result_queue 满(600)后 worker 卡死在 put 上 → gather 永不返回 → 终止异常永远抛不出，
        报告永久卡执行中（后续点停止因心跳仍存活全部走"存活"分支，标记无人消费）。
        优雅停机下 writer 全程存活消费队列，任何一方的 put 都有消费者，死锁不可能发生。
        """
        logger.warning("检测到任务手动终止，停止执行队列中的剩余用例（优雅停机，在途用例结果将正常落库）")
        while True:
            try:
                run_queue.get_nowait()
                run_queue.task_done()
            except asyncio.QueueEmpty:
                break
        for _ in range(len(tasks)):
            await run_queue.put(None)
        stop_results = await asyncio.gather(*tasks, return_exceptions=True)
        for stop_result in stop_results:
            if isinstance(stop_result, BaseException) and not isinstance(
                stop_result, (asyncio.CancelledError, TaskStopRequestedError)
            ):
                logger.warning(f"终止执行时 worker 退出异常：{stop_result}")
        # worker 已全部退出（各自投过 None），writer 消费完剩余结果后自然收尾
        await writer_task

    try:
        async for case_data in get_case_info_batch(case_ids, env_obj):
            task_id = int((run_info.global_vars or {}).get("_task_id") or 0)
            report_id = int(run_info.report_id or 0)
            if task_id and is_task_stop_requested(task_id):
                await _stop_all_workers()
                raise TaskStopRequestedError("任务已手动终止")
            if report_id > 0 and is_run_stop_requested(report_id):
                await _stop_all_workers()
                raise TaskStopRequestedError("执行已手动停止")
            await run_queue.put(case_data)
    except TaskStopRequestedError:
        # 生产者加载阶段已按检测点终止；此处仅保证终止异常继续向上传播，
        # 由 run_by_async 的中止分支收尾报告状态
        raise
    except asyncio.CancelledError:
        await _stop_all_workers()
        raise

    # await queue.join()

    for _ in range(len(tasks)):
        await run_queue.put(None)

    # gather 收集 worker 退出：return_exceptions=True 保证单个 worker 的
    # 非停止类异常不会跳过后续 writer 等待与结果收尾；停止异常在此统一识别上抛。
    worker_results = await asyncio.gather(*tasks, return_exceptions=True)
    for worker_result in worker_results:
        if isinstance(worker_result, TaskStopRequestedError):
            raise worker_result
        if isinstance(worker_result, BaseException):
            logger.error(f"执行 worker 异常退出：{worker_result}", exc_info=worker_result)

    # writer 必须等待退出，保证最后一批结果 flush 落库
    await writer_task

    return [stats["total"], stats["success"], stats["failed"], stats.get("write_failed", 0)]


async def run_test_in_background(run_info: CaseRunModel, current_user: CurrentUserModel):
    await run_by_async(run_info, current_user)
    logger.info(f"用例:{run_info.report_name}[{run_info.report_id}]执行完成")
    return "执行完成，请前往报告查看"


async def run_by_async(
    run_info: CaseRunModel,
    current_user: CurrentUserModel,
):
    """
    异步执行用例
    """
    test_start_time = time.time()
    start_time = datetime.fromtimestamp(test_start_time, timezone.utc).astimezone(timezone(timedelta(hours=8)))
    report_id = None
    report_name = run_info.report_name or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    task_memory_observer = get_task_memory_observer()
    task_memory_context = {
        "task_id": int((run_info.global_vars or {}).get("_task_id") or 0),
        "task_key": "case_execution",
        "task_family": "case_execution",
        "queue_name": "case-execution",
        "owner_type": "hrm",
        "trigger_type": "background",
    }
    task_memory_observation = task_memory_observer.start(task_memory_context)
    task_memory_status = "success"
    # 运行态心跳线程（孤儿报告判定依据）：执行期间每 30s 刷新 hrm:run:state:{report_id}（TTL 90s），
    # 实例死亡（服务重启/崩溃）后心跳停更、键自然过期，停止接口据此识别"执行实例已不在"并直接修正报告状态。
    run_state_stop_event = threading.Event()

    def _refresh_run_state_loop() -> None:
        # 心跳循环：立即刷一次保证键先于首次检查存在，之后按固定间隔续期；收到停止事件即退出。
        refresh_run_state(report_id)
        while not run_state_stop_event.wait(RUN_STATE_HEARTBEAT_SECONDS):
            refresh_run_state(report_id)

    try:
        report_data = ReportCreatModel(
            **{
                "reportName": report_name,
                "status": CaseRunStatus.running.value,
            }
        )
        logger.info(f"当前用户信息:{current_user.user.model_dump()}")
        report_data.update_by = current_user.user.user_name
        report_data.create_by = current_user.user.user_name
        report_data.manager = current_user.user.user_id
        report_data.dept_id = current_user.user.dept_id
        report_data.start_at = start_time
        with SessionLocal() as query_db:
            report_info = await ReportDao.create(query_db, report_data)
            run_info.report_id = report_info.report_id
            run_info.run_id = report_info.report_id
            report_id = report_info.report_id
        # 报告ID落库后启动心跳线程（daemon=True：进程退出不阻塞，主流程 finally 中显式停止）
        threading.Thread(target=_refresh_run_state_loop, args=(), daemon=True).start()

        success, total_count, success_count, failed_count = await run_by_batch(run_info, user=current_user.user.user_id)
        test_end_time = time.time()
        with SessionLocal() as query_db:
            report_info = await ReportDao.get_by_id(query_db, report_info.report_id)
            report_info.test_duration = test_end_time - test_start_time

            report_info.status = (
                CaseRunStatus.failed.value
                if (not success or failed_count > 0 or total_count != success_count)
                else CaseRunStatus.passed.value
            )
            report_info.total = total_count
            report_info.success = success_count
            await run_in_threadpool(query_db.commit)

            logger.debug("开始推送结果")

            await TestResultPushHandler(run_info, report_info).push_async()
        if failed_count:
            logger.info(
                f"用例:{run_info.report_name}[{run_info.report_id}]执行完成，"
                f"结果落库失败条数={failed_count}（明细已丢失，见上方落库失败日志）"
            )
        return f"执行成功，执行了{run_info.repeat_num}次，请前往报告查看"
    except TaskStopRequestedError as e:
        task_memory_status = "revoked"
        logger.warning(f"用例:{run_info.report_name}[{run_info.report_id}]执行已中止：{e}")
        if report_id:
            with SessionLocal() as query_db:
                report_info = await ReportDao.get_by_id(query_db, report_id)
                report_info.test_duration = time.time() - test_start_time
                # 独立"已终止"状态（warnings=7）：与执行失败（2）区分，前端按字典展示；
                # 保留已执行部分的统计（停止前 writer 已 flush 的 total/success 真实值），
                # 未取到统计时按 0 处理
                report_info.status = CaseRunStatus.warnings.value
                report_info.total = int(report_info.total or 0)
                report_info.success = int(report_info.success or 0)
                await run_in_threadpool(query_db.commit)
        raise
    except Exception as e:
        task_memory_status = "failed"
        logger.error(f"用例:{run_info.report_name}[{run_info.report_id}]执行失败，异常信息：{e}", exc_info=True)
        if report_id:  # 如果报告创建成功则更新报告状态
            with SessionLocal() as query_db:
                report_info = await ReportDao.get_by_id(query_db, report_id)
                report_info.test_duration = time.time() - test_start_time
                report_info.status = CaseRunStatus.failed.value
                await run_in_threadpool(query_db.commit)
        else:
            report_info = ReportListModel()
            report_info.status = CaseRunStatus.failed.value
            report_info.report_name = report_name
            report_info.start_at = start_time
            report_info.create_by = current_user.user.user_name
        await TestResultPushHandler(run_info, report_info).push_async()

    finally:
        # 停止心跳线程并清理运行态键：正常完成/中止/异常都走这里，
        # 键删除后停止接口对已收尾报告走"非执行中"拦截，不会误判孤儿。
        if report_id:
            run_state_stop_event.set()
            clear_run_state(report_id)
        task_memory_observer.finish(task_memory_context, task_memory_observation, task_memory_status)
        # 全量 GC 可能停顿数百毫秒，放线程池执行避免阻塞事件循环
        await run_in_threadpool(gc.collect)


async def fix_orphan_running_report(query_db, report_id: int, operator: str = "") -> bool:
    """
    修正孤儿报告（执行实例已死亡的 running 报告）为已终止状态。

    场景：服务重启/执行进程崩溃导致报告卡在"执行中"，心跳键
    hrm:run:state:{report_id} 已过期（TTL 90s 自然消失），执行实例不可能再
    收尾。调用前置条件（由调用方保证）：报告 status=running 且 is_run_alive
    已判定不存活——本方法不再重复判定，直接执行修正。

    实现过程：
    1. 写入停止标记作安全兜底（防止修正瞬间实例恰好复活消费旧标记歧义，
       与停止接口孤儿分支行为一致）；
    2. 报告状态置为已终止（warnings=7），保留已执行部分的真实统计
       （total/success 为空按 0 兜底，test_duration 按 0 兜底）。

    供三处复用：停止接口孤儿分支、报告列表惰性收敛、worker 启动钩子扫描。

    :param query_db: SQLAlchemy 同步会话（调用方决定事务提交时机）。
    :param report_id: 测试报告ID。
    :param operator: 触发来源描述（日志用），如"手动停止"、"报告列表检查"、"服务重启恢复"。
    :return: 是否执行了修正（写入异常返回 False）。
    """
    try:
        # 停止标记兜底：孤儿场景无人消费，仅防"判定后瞬间复活"的极端时序
        request_run_stop(report_id, operator=operator)
        with SessionLocal() as fix_db:
            report_info = await ReportDao.get_by_id(fix_db, report_id)
            if not report_info or report_info.status != CaseRunStatus.running.value:
                # 已被并发修正或状态已变，无需处理
                return False
            report_info.status = CaseRunStatus.warnings.value
            report_info.test_duration = report_info.test_duration or 0
            report_info.total = int(report_info.total or 0)
            report_info.success = int(report_info.success or 0)
            fix_db.commit()
        logger.warning(
            f"孤儿报告已修正为已终止：report_id={report_id}，source={operator or '-'}"
        )
        return True
    except Exception as exc:
        logger.exception(f"孤儿报告修正失败：report_id={report_id}，source={operator or '-'}，reason={exc}")
        return False


async def fix_orphan_running_reports(report_rows: list, operator: str = "") -> int:
    """
    批量收敛孤儿报告（报告列表惰性收敛 / worker 启动扫描入口）。

    实现过程：
    1. 从行集合中筛出 status=running 的报告；
    2. 一次 MGET 批量判定心跳存活（filter_alive_run_states，亚毫秒级）；
    3. 存活 → 跳过（真实执行中）；不存活且创建时间超过心跳 TTL 保护窗
       （RUN_STATE_TTL_SECONDS，防刚创建未及首刷心跳的误判）→ 孤儿，
       逐条调用 fix_orphan_running_report 修正。

    :param report_rows: 报告 ORM 行列表（须含 status/start_at/report_id 属性）。
    :param operator: 触发来源描述（日志用）。
    :return: 修正的报告数量。
    """
    running_rows = [row for row in (report_rows or []) if row.status == CaseRunStatus.running.value]
    if not running_rows:
        return 0

    report_ids = [row.report_id for row in running_rows]
    alive_ids = filter_alive_run_states(report_ids)

    fixed_count = 0
    now = datetime.now(timezone(timedelta(hours=8)))
    for row in running_rows:
        if row.report_id in alive_ids:
            continue
        # 保护窗：心跳键从创建到首刷间隔极短，创建未满 TTL 的报告不判定孤儿
        start_at = row.start_at
        if start_at and start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone(timedelta(hours=8)))
        if start_at and (now - start_at).total_seconds() < RUN_STATE_TTL_SECONDS:
            continue
        if await fix_orphan_running_report(query_db=None, report_id=row.report_id, operator=operator):
            fixed_count += 1
    return fixed_count


def get_report_content(report_path):
    if not report_path:
        return "请指定报告文件！"

    if not os.path.exists(report_path):
        return f"没有找到对应的测试报告：{report_path}"

    report_content = "未生成测试报告"
    with open(report_path, encoding="utf8") as rf:
        report_content = rf.read()

    return report_content
