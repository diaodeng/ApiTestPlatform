"""配置任务定时触发运行服务与录制转模板服务。

定时任务约定（module_task/scheduler_configuration.py 注册）：
- 任务参数：task_id（必填）、agent_code/version_no 可选覆盖；
- 触发时按配置的 cron 由调度器驱动，本服务只负责"创建一次运行并同步执行"；
- 运行复用 ConfigurationTaskRunService.create_run_and_execute 的同步编排，
  由定时任务线程直接调用（无事件循环，DB 操作天然在任务线程）。

录制转模板：复用 WebCaseService.recording_detail_services 的既有步骤重建，
按 mark_variables / upload_file_keys 标记后生成版本草稿（DRAFT）。
"""

import json
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from fastapi.concurrency import run_in_threadpool
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.service.web_case_service import WebCaseService
from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao
from modules.configuration_task.dao.task_dao import (
    ConfigurationTaskDao,
    ConfigurationTaskVersionDao,
    load_json_list,
)
from modules.configuration_task.entity.vo.task_vo import (
    TASK_STEPS_MAX_BYTES,
    EvidencePolicyModel,
    RecordingSegmentModel,
    RecordingToTemplateModel,
    StageSplitRuleModel,
    TaskRunCreateModel,
    TaskScheduleModel,
    TaskVersionCreateModel,
)
from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService
from modules.configuration_task.service.task_service import (
    ConfigurationTaskService,
    ConfigurationTaskServiceResult,
)
from modules.configuration_task.util.step_identity_util import ensure_step_ids, step_id_map


def _dumps(value) -> str:
    """序列化为紧凑 JSON。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@dataclass
class ScheduledRunResult:
    """定时触发运行结果摘要。"""

    is_success: bool
    message: str
    task_run_id: str = ""


class SimpleUser:
    """定时任务链路的极简当前用户替身。"""

    def __init__(self, user_name: str):
        self.user = SimpleNamespace(user_name=user_name, admin=False)


class ConfigurationTaskScheduleService:
    """配置任务定时触发运行。"""

    @classmethod
    async def get_schedule(cls, db: AsyncSession, task_id: int) -> TaskScheduleModel:
        """读取任务定时配置（保存在任务 remark 之前的专用 JSON 字段：variables_json 外的 schedule_json 不存在，
        首期把调度配置存放在任务扩展 JSON：remark 前缀 `@schedule:` 内）。"""
        task = await ConfigurationTaskDao.get_task(db, task_id)
        if not task:
            return TaskScheduleModel()
        schedule_data = cls._extract_schedule_json(task.remark or "")
        if not schedule_data:
            return TaskScheduleModel()
        try:
            return TaskScheduleModel(**schedule_data)
        except Exception:
            logger.warning(f"任务定时配置解析失败，返回默认值: task_id={task_id}")
            return TaskScheduleModel()

    @classmethod
    async def save_schedule(
        cls,
        db: AsyncSession,
        task_id: int,
        model: TaskScheduleModel,
        current_user: CurrentUserModel,
    ) -> ScheduledRunResult:
        """保存任务定时配置；启用时校验版本/Agent 可用。"""
        operator = current_user.user.user_name if current_user.user else "system"
        task = await ConfigurationTaskDao.get_task(db, task_id)
        if not task:
            return ScheduledRunResult(False, "任务不存在")
        if model.enabled:
            if not model.cron:
                return ScheduledRunResult(False, "启用定时必须填写 cron 表达式")
            version_no = model.version_no
            if version_no:
                version = await ConfigurationTaskVersionDao.get_by_task_and_no(db, task_id, version_no)
                if not version or version.status != "PUBLISHED":
                    return ScheduledRunResult(False, f"版本 {version_no} 不存在或未发布")
            elif not task.current_version_id:
                return ScheduledRunResult(False, "任务没有已发布版本，不能启用定时")
            agent_code = model.agent_code or task.agent_code
            if not agent_code:
                return ScheduledRunResult(False, "未指定执行 Agent")
        # 调度配置序列化进 remark 的 @schedule: 前缀段，保留 remark 其余内容。
        base_remark = cls._strip_schedule_json(task.remark or "")
        schedule_json = json.dumps(model.model_dump(by_alias=False), ensure_ascii=False, separators=(",", ":"))
        new_remark = f"@schedule:{schedule_json}" + (f"\n{base_remark}" if base_remark else "")
        await ConfigurationTaskDao.update_task(
            db,
            task_id,
            {"remark": new_remark, "update_by": operator},
        )
        await db.commit()
        logger.info(
            f"保存任务定时配置: task_id={task_id}, enabled={model.enabled}, cron={model.cron}, operator={operator}"
        )
        return ScheduledRunResult(True, "定时配置已保存")

    @classmethod
    async def trigger_scheduled_run(cls, db: AsyncSession, task_id: int, **kwargs) -> dict[str, Any]:
        """定时任务入口：创建一次运行并执行；返回摘要 dict 供任务日志。

        本方法为 async；定时任务线程通过 asyncio.run 驱动（见 scheduler_configuration），
        agent_code/version_no 可由任务参数覆盖调度配置。
        """
        task = await ConfigurationTaskDao.get_task(db, task_id)
        if not task:
            return {"is_success": False, "message": "任务不存在"}
        schedule = await cls.get_schedule(db, task_id)
        if not schedule.enabled:
            return {"is_success": False, "message": "任务定时触发未启用，跳过"}

        agent_code = str(kwargs.get("agent_code") or schedule.agent_code or task.agent_code or "").strip()
        version_no = kwargs.get("version_no") or schedule.version_no
        operator = "scheduler"
        fake_user = SimpleUser(operator)
        model = TaskRunCreateModel(
            agentCode=agent_code or None,
            versionNo=int(version_no) if version_no else None,
            triggerType="scheduled",
        )
        # inline_dispatch=True：Celery worker 的 asyncio.run 临时循环在任务函数
        # 返回后立即关闭，后台协程会被取消——必须内联等待下发与终态落库。
        result = await ConfigurationTaskRunService.create_run_and_execute(
            db, task_id, model, fake_user, inline_dispatch=True
        )
        result_payload = result.result.model_dump(by_alias=True) if result.result else {}
        summary = {
            "is_success": result.is_success,
            "message": result.message,
            "taskRunId": result_payload.get("taskRunId", ""),
        }
        logger.info(
            f"定时触发配置任务运行完成: task_id={task_id}, is_success={result.is_success}, "
            f"task_run_id={summary['taskRunId']}, message={result.message}"
        )
        return summary

    # ---------- 内部工具 ----------

    @staticmethod
    def _extract_schedule_json(remark: str) -> dict[str, Any]:
        """从 remark 中提取 @schedule: 前缀的 JSON 配置。"""
        if not remark.startswith("@schedule:"):
            return {}
        try:
            parsed = json.loads(remark.split("\n", 1)[0][len("@schedule:") :])
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _strip_schedule_json(remark: str) -> str:
        """去掉 remark 中的调度 JSON 段，保留其余内容。"""
        if not remark.startswith("@schedule:"):
            return remark
        lines = remark.split("\n", 1)
        return lines[1] if len(lines) > 1 else ""




class ConfigurationTaskTemplateService:
    """录制会话到任务版本草稿的转换。"""

    @staticmethod
    def _load_recording_detail_sync(recording_id: int):
        """在独立同步会话中读取录制详情（重建步骤）。

        WebCaseService.recording_detail_services 是同步实现（内部 db.query），
        不能传 AsyncSession；异步链路统一经 run_in_threadpool 调本方法，
        避免事件循环阻塞与 AttributeError。
        """
        with SessionLocal() as sync_db:
            return WebCaseService.recording_detail_services(sync_db, recording_id)

    @classmethod
    async def _load_recording_detail(cls, recording_id: int):
        """异步读取录制详情：线程池执行同步读取，不阻塞事件循环。"""
        return await run_in_threadpool(cls._load_recording_detail_sync, recording_id)

    @staticmethod
    def _mark_segment_step(index: int, step_dict: dict[str, Any], mark_variables: dict, upload_file_keys: dict) -> None:
        """按段内标记改写单个步骤：fill/select 的值替换为变量占位符，upload_file 标注 fileKey。

        index 是步骤在本段的列表位置（0 开始），与文档契约一致；
        mark_variables / upload_file_keys 的键兼容字符串与数字索引。
        注意不能用步骤自身的 stepIndex 字段：录制重建的 stepIndex 从 1 计数。
        """
        variable = mark_variables.get(str(index)) or mark_variables.get(index)
        if variable and step_dict.get("actionType") in {"fill", "select_option"}:
            params = step_dict.get("params") or {}
            placeholder = "${" + variable + "}"
            if step_dict.get("actionType") == "select_option":
                # 下拉动作的执行器读取 values 数组，不能写入 fill 专用的 value 字段。
                params["values"] = [placeholder]
            else:
                params["value"] = placeholder
            step_dict["params"] = params
        file_key = upload_file_keys.get(str(index)) or upload_file_keys.get(index)
        if file_key and step_dict.get("actionType") == "upload_file":
            params = step_dict.get("params") or {}
            params["fileKey"] = file_key
            step_dict["params"] = params

    @classmethod
    async def _load_marked_segment_steps(
        cls, recording_id: str, mark_variables: dict, upload_file_keys: dict
    ) -> tuple[list[dict[str, Any]], Any]:
        """读取一条录制会话并按段内标记返回（步骤字典列表, 录制详情）；不可转换时抛 ValueError。"""
        try:
            rid = int(recording_id)
        except (TypeError, ValueError):
            raise ValueError("录制 ID 不合法") from None
        detail = await cls._load_recording_detail(rid)
        if detail is None:
            raise ValueError(f"录制会话不存在: {recording_id}")
        if not detail.steps:
            raise ValueError(f"录制会话没有可转换的步骤: {recording_id}")
        marked: list[dict[str, Any]] = []
        for index, step in enumerate(detail.steps):
            step_dict = step.model_dump(mode="json", by_alias=True)
            cls._mark_segment_step(index, step_dict, mark_variables, upload_file_keys)
            marked.append(step_dict)
        return marked, detail

    @classmethod
    async def convert_recording_to_version(
        cls,
        db: AsyncSession,
        model: RecordingToTemplateModel,
        current_user: CurrentUserModel,
    ) -> Any:
        """把录制会话的重建步骤转成任务版本草稿。

        转换规则：
        - 版本 startUrl/browserName 取自第一段录制会话；
        - fill/select 步骤按 mark_variables 把 value 替换为 ${var} 占位符；
        - upload_file 步骤按 upload_file_keys 标注 fileKey；
        - 其余步骤原样保留。
        分段形态（model.recordings 非空）：各段步骤按顺序拼接进同一版本，
        并按段边界自动生成阶段（每段一个阶段），段内标记索引互不干扰。
        """
        operator = current_user.user.user_name if current_user.user else "system"
        try:
            task_id = int(model.task_id)
        except (TypeError, ValueError):
            return cls._fail("任务 ID 不合法")

        task = await ConfigurationTaskDao.get_task(db, task_id)
        if not task:
            return cls._fail("任务不存在")

        if model.recordings:
            return await cls._convert_segmented_recordings(db, model, task_id, operator, current_user)

        try:
            recording_id = int(model.recording_id)
        except (TypeError, ValueError):
            return cls._fail("录制 ID 不合法")
        try:
            marked_steps, detail = await cls._load_marked_segment_steps(
                model.recording_id, model.mark_variables, model.upload_file_keys
            )
        except ValueError as exc:
            return cls._fail(str(exc))

        steps: list[dict[str, Any]] = marked_steps

        version_model = TaskVersionCreateModel(
            startUrl=detail.start_url or "https://example.invalid/",
            browserName=detail.browser_name or "chromium",
            headless=False,
            steps=steps,
            inputBindings={},
        )
        result = await ConfigurationTaskService.create_version(db, task_id, version_model, current_user)
        if not result.is_success:
            return result
        logger.info(
            f"录制转模板完成: recording_id={recording_id}, task_id={task_id}, "
            f"version_no={result.result.version_no if result.result else '?'}, operator={operator}"
        )
        return result

    @classmethod
    async def _convert_segmented_recordings(
        cls,
        db: AsyncSession,
        model: RecordingToTemplateModel,
        task_id: int,
        operator: str,
        current_user: CurrentUserModel,
    ) -> Any:
        """分段录制转模板：按顺序拼接各段步骤并按段边界自动生成阶段。

        实现过程：
        1. 逐段读取录制会话并重建步骤，任一段不可转换即整体失败（不产生半成品版本）；
        2. 每段步骤按段内 mark_variables / upload_file_keys 标记后拼接进同一版本步骤列表；
        3. 版本 startUrl/browserName 取第一段；段间允许断点录制（回放时一个浏览器顺序执行）；
        4. 版本创建成功后按段边界调用阶段切分服务生成阶段定义（每段一个阶段），
           阶段步骤用 stepIds 关联（create_version 内部已为步骤生成稳定 ID）。
        """
        # 阶段服务反向依赖任务服务，模块级导入会循环，保持方法内延迟导入。
        from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

        # 输入层预校验：阶段标识重复在创建版本前拦截，避免半成品草稿。
        stage_keys = [segment.stage_key for segment in model.recordings]
        if len(set(stage_keys)) != len(stage_keys):
            duplicated = sorted({key for key in stage_keys if stage_keys.count(key) > 1})
            return cls._fail(f"阶段标识重复: {', '.join(duplicated)}")

        segment_steps: list[list[dict[str, Any]]] = []
        first_detail = None
        for segment in model.recordings:
            try:
                marked, detail = await cls._load_marked_segment_steps(
                    segment.recording_id, segment.mark_variables, segment.upload_file_keys
                )
            except ValueError as exc:
                return cls._fail(str(exc))
            if first_detail is None:
                first_detail = detail
            segment_steps.append(marked)

        steps = [step for segment in segment_steps for step in segment]
        version_model = TaskVersionCreateModel(
            startUrl=first_detail.start_url or "https://example.invalid/",
            browserName=first_detail.browser_name or "chromium",
            headless=False,
            steps=steps,
            inputBindings={},
        )
        result = await ConfigurationTaskService.create_version(db, task_id, version_model, current_user)
        if not result.is_success:
            return result
        version = result.result
        version_no = version.version_no if version else "?"
        try:
            version_id_int = int(version.version_id) if version else 0
        except (TypeError, ValueError):
            return cls._fail("版本 ID 不合法")

        # 按段边界生成阶段：create_version 已为步骤写入稳定 stepId，这里按全局索引切分。
        version_row = await ConfigurationTaskVersionDao.get_version(db, version_id_int)
        if version_row is None:
            return cls._fail(f"版本草稿已创建但读取失败: version_id={version_id_int}")
        saved_steps = load_json_list(version_row.steps_json) if isinstance(version_row.steps_json, str) else []
        id_to_index = step_id_map(saved_steps if isinstance(saved_steps, list) else [])
        rules: list[StageSplitRuleModel] = []
        cursor = 0
        for segment in model.recordings:
            count = len(segment_steps[len(rules)])
            indexes = list(range(cursor, cursor + count))
            cursor += count
            rules.append(
                StageSplitRuleModel(
                    stageKey=segment.stage_key,
                    stageName=segment.stage_name or segment.stage_key,
                    mode=segment.mode,
                    stepIds=[step_id for step_id in (
                        str(saved_steps[index].get("stepId") or "")
                        for index in indexes
                        if isinstance(saved_steps[index], dict)
                    ) if step_id] if id_to_index else [],
                    stepIndexes=indexes if not id_to_index else [],
                )
            )
        stage_result = await ConfigurationTaskStageService.save_version_stages(
            db, version_row, rules, operator
        )
        if not stage_result.is_success:
            logger.warning(
                f"分段录制转模板阶段生成失败（版本草稿保留，可手工切分）: "
                f"task_id={task_id}, version_no={version_no}, error={stage_result.message}"
            )
            return cls._fail(f"版本草稿已生成（v{version_no}），但自动阶段切分失败: {stage_result.message}")
        logger.info(
            f"分段录制转模板完成: segments={len(model.recordings)}, steps={len(steps)}, "
            f"task_id={task_id}, version_no={version_no}, operator={operator}"
        )
        return result

    @staticmethod
    def _fail(message: str):
        """构造失败结果，复用任务服务结果类型。"""
        return ConfigurationTaskServiceResult(False, message)

    @classmethod
    async def append_recording_stage(
        cls,
        db: AsyncSession,
        version_id: str,
        segment: RecordingSegmentModel,
        current_user: CurrentUserModel,
    ) -> Any:
        """把一条录制会话追加为既有草稿版本的新阶段。

        实现过程：
        1. 校验版本存在且为 DRAFT（已发布版本快照不可变，引导用户先复制为新草稿）；
        2. 读取录制会话并按段内 mark_variables / upload_file_keys 标记步骤；
        3. 步骤经 ensure_step_ids 生成稳定 stepId 后追加到版本 steps_json 末尾
           （已有步骤的 stepId 原样保留，阶段按 stepId 关联不受追加影响）；
        4. 新阶段定义（stage_order=现有最大+1，stepIds 用新步骤稳定 ID）与步骤
           在同一事务写入，任一步失败整体回滚，不产生半成品。
        """
        from modules.configuration_task.service.stage_service import MAX_STAGES_PER_VERSION

        operator = current_user.user.user_name if current_user.user else "system"
        try:
            version_id_int = int(version_id)
        except (TypeError, ValueError):
            return cls._fail("版本 ID 不合法")

        version = await ConfigurationTaskVersionDao.get_version(db, version_id_int)
        if not version:
            return cls._fail("版本不存在")
        if version.status != "DRAFT":
            return cls._fail(
                f"版本当前状态不允许追加阶段：{version.status}；已发布版本请先复制为新草稿"
            )

        existing_stages = await ConfigurationTaskStageDao.list_version_stages(db, version_id_int)
        if len(existing_stages) >= MAX_STAGES_PER_VERSION:
            return cls._fail(f"阶段数量不能超过 {MAX_STAGES_PER_VERSION}")
        duplicate_key = next(
            (row.stage_key for row in existing_stages if row.stage_key == segment.stage_key), None
        )
        if duplicate_key is not None:
            return cls._fail(f"阶段标识重复：{segment.stage_key}")

        try:
            marked_steps, _detail = await cls._load_marked_segment_steps(
                segment.recording_id, segment.mark_variables, segment.upload_file_keys
            )
        except ValueError as exc:
            return cls._fail(str(exc))

        # 已有步骤与追加步骤合并后一次性归一化：ensure_step_ids 现在会在全量
        # 输入内查重，追加录制自带的 stepId（录制事件序号，跨录制易撞号，如
        # "窗口最大化"）与已有步骤冲突时会自动重新生成，保证版本内 ID 唯一。
        existing_steps = ensure_step_ids(load_json_list(version.steps_json))
        merged_steps = ensure_step_ids(existing_steps + marked_steps)
        appended_steps = merged_steps[len(existing_steps):]
        steps_json = _dumps(merged_steps)
        if len(steps_json.encode("utf-8")) > TASK_STEPS_MAX_BYTES:
            return cls._fail("追加后 steps 超过大小限制")

        new_step_ids = [str(step.get("stepId") or "") for step in appended_steps]
        new_step_ids = [step_id for step_id in new_step_ids if step_id]
        if not new_step_ids:
            return cls._fail("追加的录制没有产生有效步骤")

        try:
            version.steps_json = steps_json
            version.update_by = operator
            version.update_time = datetime.now()
            await db.flush()
            stage_row = {
                "version_id": version_id_int,
                "stage_key": segment.stage_key,
                "system_key": "",
                "stage_name": segment.stage_name or segment.stage_key,
                "mode": segment.mode,
                "stage_order": max((row.stage_order for row in existing_stages), default=0) + 1,
                "step_range_json": _dumps(list(range(len(existing_steps), len(merged_steps)))),
                "step_ids_json": _dumps(new_step_ids),
                "evidence_policy_json": _dumps(EvidencePolicyModel().model_dump(mode="json", by_alias=False)),
                "create_time": datetime.now(),
            }
            # 已有阶段转纯字典（剥离 ORM 内部状态），与新阶段一起全量重建。
            existing_stage_dicts = [
                {
                    key: value
                    for key, value in row.__dict__.items()
                    if not key.startswith("_") and key != "stage_id"
                }
                for row in existing_stages
            ]
            await ConfigurationTaskStageDao.replace_version_stages(
                db, version_id_int, existing_stage_dicts + [stage_row]
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        logger.info(
            f"录制追加为版本新阶段: version_id={version_id_int}, recording_id={segment.recording_id}, "
            f"stage_key={segment.stage_key}, steps+={len(new_step_ids)}, operator={operator}"
        )
        return ConfigurationTaskServiceResult(True, "录制已追加为新阶段")

    @classmethod
    async def reorder_version_stages(
        cls,
        db: AsyncSession,
        version_id: str,
        ordered_stage_keys: list[str],
        current_user: CurrentUserModel,
        *,
        reorder_steps: bool = False,
    ) -> Any:
        """按给定 stage_key 顺序重排版本阶段（仅草稿）。

        reorder_steps=True 时同步重排版本 steps_json：各阶段步骤块整体移动，
        未归属阶段的步骤保持在原相对位置不动，保证"阶段顺序 = 执行顺序"；
        阶段的 step_ids 关联（稳定 stepId）不受影响，step_range 按新序列重算。
        reorder_steps=False 时仅写 stage_order，步骤序列不变（历史行为）。

        实现：校验 key 列表与现有阶段一一对应（不多不少）后，
        replace_version_stages 全量重建，stage_order 按新顺序 1..n 写入；
        各阶段的步骤范围、模式、证据策略语义原样保留。
        """
        from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

        operator = current_user.user.user_name if current_user.user else "system"
        try:
            version_id_int = int(version_id)
        except (TypeError, ValueError):
            return cls._fail("版本 ID 不合法")

        version = await ConfigurationTaskVersionDao.get_version(db, version_id_int)
        if not version:
            return cls._fail("版本不存在")
        if version.status != "DRAFT":
            return cls._fail(f"版本当前状态不允许调整阶段顺序：{version.status}")

        existing_stages = await ConfigurationTaskStageDao.list_version_stages(db, version_id_int)
        existing_by_key = {row.stage_key: row for row in existing_stages}
        if len(ordered_stage_keys) != len(existing_stages) or set(ordered_stage_keys) != set(existing_by_key):
            return cls._fail("阶段顺序列表与当前阶段不一致，请刷新后重试")

        rows = []
        for order, stage_key in enumerate(ordered_stage_keys, start=1):
            row = existing_by_key[stage_key]
            stage_dict = {
                key: value
                for key, value in row.__dict__.items()
                if not key.startswith("_") and key != "stage_id"
            }
            stage_dict["stage_order"] = order
            rows.append(stage_dict)

        if reorder_steps:
            # 同步重排步骤序列：阶段块整体移动、未分组步骤原位保留，
            # 并把各阶段 step_range 重算到新序列位置（stepId 关联不变）。
            steps = ensure_step_ids(load_json_list(version.steps_json))
            reordered_steps, stage_new_indexes = (
                ConfigurationTaskStageService._reorder_steps_by_stages(steps, rows)
            )
            for row in rows:
                row["step_range_json"] = _dumps(stage_new_indexes.get(row["stage_key"], []))
            version.steps_json = _dumps(reordered_steps)

        await ConfigurationTaskStageDao.replace_version_stages(db, version_id_int, rows)
        await db.commit()
        logger.info(
            f"版本阶段顺序已调整: version_id={version_id_int}, keys={ordered_stage_keys}, "
            f"reorder_steps={reorder_steps}, operator={operator}"
        )
        refreshed = await ConfigurationTaskStageDao.list_version_stages(db, version_id_int)
        return ConfigurationTaskServiceResult(
            True,
            "阶段顺序已保存",
            [ConfigurationTaskStageService.to_stage_def_model(row) for row in refreshed],
        )
