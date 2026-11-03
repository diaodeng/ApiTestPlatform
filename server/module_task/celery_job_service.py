import ast
import json
import os
from datetime import datetime, time
from urllib.parse import quote

from redis import Redis
from sqlalchemy.orm import Session

from config.celery_app import celery_app
from config.env import RedisConfig
from context.request_context import get_current_trace_id
from module_admin.entity.vo.common_vo import CrudResponseModel
from module_task.celery_contract import (
    CELERY_EXECUTE_JOB_TASK,
    build_task_payload,
    normalize_args_json,
    normalize_kwargs_json,
)
from module_task.celery_job_models import CeleryPeriodicTask, CeleryTaskExecutionLog
from module_task.celery_job_vo import (
    ControlRunningTaskModel,
    DeleteJobLogModel,
    DeleteJobModel,
    EditJobModel,
    JobLogPageQueryModel,
    JobModel,
    JobPageQueryModel,
    RunJobModel,
    TaskDocModel,
)
from module_task.celery_schedule_parser import normalize_cron_expression, parse_cron_to_schedule
from utils.common_util import CamelCaseUtil, export_list2excel
from utils.log_util import logger
from utils.page_util import PageResponseModel

TASK_STATE_PREFIX = "celery:task:state"
TASK_STOP_PREFIX = "celery:task:stop"
TASK_LOCK_PREFIX = "celery:task:lock"


def _build_redis_url(database: int) -> str:
    """
    构建 Redis 连接地址。

    :param database: Redis 数据库编号。
    :return: Redis URL。
    """
    username = (RedisConfig.redis_username or "").strip()
    password = (RedisConfig.redis_password or "").strip()
    auth = ""
    if username and password:
        auth = f"{quote(username)}:{quote(password)}@"
    elif password:
        auth = f":{quote(password)}@"
    elif username:
        auth = f"{quote(username)}@"
    return f"redis://{auth}{RedisConfig.redis_host}:{RedisConfig.redis_port}/{database}"


def _build_runtime_client() -> Redis:
    """
    创建任务运行态 Redis 客户端。

    :return: Redis 客户端实例。
    """
    return Redis.from_url(_build_redis_url(RedisConfig.redis_celery_database), decode_responses=True)


def _task_state_key(task_id: int) -> str:
    """
    构建任务运行态键。

    :param task_id: 任务ID。
    :return: Redis 键。
    """
    return f"{TASK_STATE_PREFIX}:{task_id}"


def _task_lock_key(task_id: int) -> str:
    """
    构建任务锁键。

    :param task_id: 任务ID。
    :return: Redis 锁键。
    """
    return f"{TASK_LOCK_PREFIX}:{task_id}"


def _task_stop_key(task_id: int) -> str:
    """
    构建任务停止请求键。

    :param task_id: 任务ID。
    :return: Redis 停止键。
    """
    return f"{TASK_STOP_PREFIX}:{task_id}"


class CeleryJobService:
    """
    Celery 原生任务服务。
    """

    SCHEDULE_TYPES = {"crontab", "interval", "once"}
    INTERVAL_PERIODS = {"seconds", "minutes", "hours", "days"}
    EXECUTION_MODES = {"thread", "process"}
    EXECUTION_MODE_LABELS = {"thread": "线程", "process": "进程"}

    @classmethod
    def list_registered_task_keys(cls) -> list[str]:
        """
        获取当前进程已注册的任务键列表。

        :return: 任务注册键字符串列表。
        """
        from module_task import scheduler_maintenance, scheduler_promo, scheduler_qtr, scheduler_test  # noqa: F401
        from module_task.task_register import JOB_REGISTRY

        return sorted(JOB_REGISTRY.keys())

    @classmethod
    def list_registered_task_options(cls) -> list[dict[str, str]]:
        """
        获取任务选择下拉选项（中文名为主、注册键辅助）。

        :return: 选项列表，元素形如 {"value": 注册键, "label": 中文标题}。
        """
        from module_task.job_doc_util import list_registered_task_options

        return list_registered_task_options()

    @classmethod
    def get_task_doc(cls, task_key: str) -> TaskDocModel:
        """
        获取指定任务的使用说明。

        实现过程：
        1. 触发 scheduler 模块导入以填充注册表（与 list_registered_task_keys 一致）；
        2. 从 JOB_REGISTRY 取任务函数，读取 docstring 并做去缩进处理；
        3. 提取说明中的第一个 json 代码块，供前端"复制参数示例"；
        4. 任务键未注册或无 docstring 时返回 has_doc=False，不抛错，
           前端据此显示"该任务暂无使用说明"。

        :param task_key: 任务注册键。
        :return: TaskDocModel 使用说明模型。
        """
        from module_task import scheduler_maintenance, scheduler_promo, scheduler_qtr, scheduler_test  # noqa: F401
        from module_task.job_doc_util import extract_doc_example_json, get_task_doc
        from module_task.task_register import JOB_REGISTRY

        func = JOB_REGISTRY.get(str(task_key or "").strip())
        doc = get_task_doc(func) if func is not None else None
        if not doc:
            return TaskDocModel(task_key=str(task_key or ""), has_doc=False)
        return TaskDocModel(
            task_key=str(task_key),
            has_doc=True,
            doc=doc,
            example_json=extract_doc_example_json(doc),
        )

    @classmethod
    def _validate_owner_type(cls, owner_type: str) -> str:
        """
        校验任务归属类型。

        :param owner_type: 任务归属类型。
        :return: 归一化后的归属类型。
        """
        normalized = (owner_type or "").strip().lower()
        if normalized not in {"sys", "qtr"}:
            raise ValueError("owner_type 仅支持 sys 或 qtr")
        return normalized

    @classmethod
    def _parse_range(cls, begin_time: str | None, end_time: str | None) -> tuple[datetime, datetime] | None:
        """
        解析日期区间查询参数。

        :param begin_time: 开始日期（YYYY-MM-DD）。
        :param end_time: 结束日期（YYYY-MM-DD）。
        :return: datetime 区间元组或 None。
        """
        if not begin_time or not end_time:
            return None
        begin = datetime.combine(datetime.strptime(begin_time, "%Y-%m-%d"), time(0, 0, 0))
        end = datetime.combine(datetime.strptime(end_time, "%Y-%m-%d"), time(23, 59, 59))
        return begin, end

    @classmethod
    def _safe_load_structured_data(cls, raw_value):
        """
        尝试将 inspect 返回的字符串/对象转换为结构化对象。

        :param raw_value: inspect 原始字段值。
        :return: 解析后的对象，失败时返回原值。
        """
        if isinstance(raw_value, (dict, list, tuple)):
            return raw_value
        if not isinstance(raw_value, str):
            return raw_value

        text = raw_value.strip()
        if not text:
            return raw_value
        try:
            return json.loads(text)
        except Exception:
            pass
        try:
            return ast.literal_eval(text)
        except Exception:
            pass
        return raw_value

    @classmethod
    def _extract_runtime_payload(cls, task_meta: dict) -> dict | None:
        """
        从 Celery inspect 任务元信息中提取统一 payload。

        :param task_meta: inspect 任务元信息。
        :return: payload 字典，无法提取时返回 None。
        """
        args_obj = cls._safe_load_structured_data(task_meta.get("args"))
        payload = None

        if isinstance(args_obj, tuple):
            args_obj = list(args_obj)
        if isinstance(args_obj, list) and args_obj:
            candidate = args_obj[0]
            candidate = cls._safe_load_structured_data(candidate)
            if isinstance(candidate, dict):
                payload = candidate
        elif isinstance(args_obj, dict):
            payload = args_obj

        if payload:
            return payload

        kwargs_obj = cls._safe_load_structured_data(task_meta.get("kwargs"))
        if isinstance(kwargs_obj, dict):
            nested_payload = kwargs_obj.get("payload")
            if isinstance(nested_payload, dict):
                return nested_payload
        return None

    @classmethod
    def _iter_runtime_snapshot(cls):
        """
        读取 Celery inspect 运行时快照。

        :return: (state, worker, task_meta) 迭代器。
        """
        inspector = celery_app.control.inspect(timeout=1.0)
        snapshot_map = {
            "active": inspector.active() or {},
            "reserved": inspector.reserved() or {},
            "scheduled": inspector.scheduled() or {},
        }

        for state, worker_map in snapshot_map.items():
            for worker_name, tasks in (worker_map or {}).items():
                for task_item in tasks or []:
                    if (
                        state == "scheduled"
                        and isinstance(task_item, dict)
                        and isinstance(task_item.get("request"), dict)
                    ):
                        task_meta = dict(task_item.get("request") or {})
                        task_meta["eta"] = task_item.get("eta") or task_meta.get("eta")
                    else:
                        task_meta = dict(task_item or {})
                    task_meta["runtimeState"] = state
                    task_meta["worker"] = worker_name
                    yield state, worker_name, task_meta

    @classmethod
    def _format_runtime_start_time(cls, raw_value) -> str | None:
        """
        格式化 Celery inspect 的开始时间字段。

        :param raw_value: 原始 time_start 值。
        :return: 格式化后的时间字符串。
        """
        if raw_value is None:
            return None
        try:
            return datetime.fromtimestamp(float(raw_value)).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return str(raw_value)

    @classmethod
    def _serialize_task(cls, row: CeleryPeriodicTask | dict) -> dict:
        """
        序列化任务数据为前端使用结构。

        :param row: ORM 行对象或字典。
        :return: 前端响应字典。
        """
        item = CamelCaseUtil.transform_result(row) if not isinstance(row, dict) else dict(row)
        item["taskArgs"] = item.pop("taskArgsJson", "[]") or "[]"
        item["taskKwargs"] = item.pop("taskKwargsJson", "{}") or "{}"
        item["executionMode"] = item.get("executionMode") or "thread"
        return item

    @classmethod
    def _serialize_log(cls, row: CeleryTaskExecutionLog | dict) -> dict:
        """
        序列化执行日志数据为前端使用结构。

        :param row: ORM 行对象或字典。
        :return: 前端响应字典。
        """
        item = CamelCaseUtil.transform_result(row) if not isinstance(row, dict) else dict(row)
        item["taskArgs"] = item.pop("argsJson", "[]") or "[]"
        item["taskKwargs"] = item.pop("kwargsJson", "{}") or "{}"
        return item

    @classmethod
    def _load_runtime_state(cls, task_id: int) -> dict | None:
        """
        读取任务运行态心跳信息。

        :param task_id: 任务ID。
        :return: 运行态字典，缺失时返回 None。
        """
        client = _build_runtime_client()
        try:
            raw_value = client.get(_task_state_key(task_id))
            if not raw_value:
                return None
            parsed = json.loads(raw_value)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    @classmethod
    def _recover_stale_running_tasks(
        cls,
        query_db: Session,
        owner_type: str,
        data_scope_sql=True,
        task_id: int | None = None,
    ) -> int:
        """
        自动恢复已经失联的 running 任务状态。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param data_scope_sql: 数据权限表达式。
        :param task_id: 可选任务ID，仅恢复指定任务。
        :return: 恢复数量。
        """
        owner_type = cls._validate_owner_type(owner_type)
        query = query_db.query(CeleryPeriodicTask).filter(
            CeleryPeriodicTask.owner_type == owner_type,
            CeleryPeriodicTask.last_status == "running",
            data_scope_sql,
        )
        if task_id is not None:
            query = query.filter(CeleryPeriodicTask.task_id == task_id)

        rows = query.all()
        if not rows:
            return 0

        runtime_client = _build_runtime_client()
        recovered_count = 0
        now = datetime.now()
        for task in rows:
            runtime_state = cls._load_runtime_state(task.task_id)
            if runtime_state and str(runtime_state.get("status") or "").lower() == "running":
                continue
            if task.last_run_at and (now - task.last_run_at).total_seconds() < 90:
                continue

            try:
                runtime_client.delete(
                    _task_state_key(task.task_id),
                    _task_lock_key(task.task_id),
                    _task_stop_key(task.task_id),
                )
            except Exception:
                pass

            duration_ms = None
            if task.last_run_at:
                duration_ms = int((now - task.last_run_at).total_seconds() * 1000)
            query_db.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task.task_id).update(
                {
                    "last_status": "failed",
                    "last_message": "任务已失联并自动恢复为失败状态",
                    "last_duration_ms": duration_ms,
                    "update_time": now,
                }
            )
            cls._recover_stale_running_task_log(
                query_db=query_db,
                owner_type=owner_type,
                task_id=task.task_id,
                started_at=task.last_run_at,
                finished_at=now,
            )
            recovered_count += 1

        if recovered_count:
            query_db.commit()
        return recovered_count

    @classmethod
    def _recover_stale_running_task_log(
        cls,
        query_db: Session,
        owner_type: str,
        task_id: int,
        started_at: datetime | None,
        finished_at: datetime,
    ) -> None:
        """
        回写失联 running 任务对应的执行日志。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param task_id: 任务ID。
        :param started_at: 日志开始时间。
        :param finished_at: 恢复完成时间。
        :return: 无返回值。
        """
        log_row = (
            query_db.query(CeleryTaskExecutionLog)
            .filter(
                CeleryTaskExecutionLog.owner_type == owner_type,
                CeleryTaskExecutionLog.task_id == task_id,
                CeleryTaskExecutionLog.status == "running",
            )
            .order_by(CeleryTaskExecutionLog.log_id.desc())
            .first()
        )
        if not log_row:
            return

        log_started_at = started_at or log_row.started_at or finished_at
        log_row.status = "failed"
        log_row.message = "任务已失联并自动恢复为失败状态"
        log_row.exception_info = "运行态心跳失联"
        log_row.finished_at = finished_at
        log_row.duration_ms = int((finished_at - log_started_at).total_seconds() * 1000) if log_started_at else None

    @classmethod
    def _build_task_page(
        cls,
        query,
        page_num: int,
        page_size: int,
        is_page: bool,
    ) -> PageResponseModel | list[dict]:
        """
        构建任务分页结果。

        :param query: SQLAlchemy 查询对象。
        :param page_num: 页码。
        :param page_size: 每页大小。
        :param is_page: 是否分页。
        :return: 分页模型或列表。
        """
        if not is_page:
            rows = query.all()
            return [cls._serialize_task(row) for row in rows]
        total = query.count()
        rows = query.offset((page_num - 1) * page_size).limit(page_size).all()
        return PageResponseModel(
            rows=[cls._serialize_task(row) for row in rows],
            page_num=page_num,
            page_size=page_size,
            total=total,
            has_next=(page_num * page_size) < total,
        )

    @classmethod
    def _build_log_page(
        cls,
        query,
        page_num: int,
        page_size: int,
        is_page: bool,
    ) -> PageResponseModel | list[dict]:
        """
        构建日志分页结果。

        :param query: SQLAlchemy 查询对象。
        :param page_num: 页码。
        :param page_size: 每页大小。
        :param is_page: 是否分页。
        :return: 分页模型或列表。
        """
        if not is_page:
            rows = query.all()
            return [cls._serialize_log(row) for row in rows]
        total = query.count()
        rows = query.offset((page_num - 1) * page_size).limit(page_size).all()
        return PageResponseModel(
            rows=[cls._serialize_log(row) for row in rows],
            page_num=page_num,
            page_size=page_size,
            total=total,
            has_next=(page_num * page_size) < total,
        )

    @classmethod
    def _build_task_payload_dict(cls, model_data: dict, owner_type: str) -> dict:
        """
        构建落库任务字段字典并完成调度配置校验。

        :param model_data: 请求模型字典。
        :param owner_type: 任务归属类型。
        :return: 可直接写入数据库的字段字典。
        """
        task_name = (model_data.get("task_name") or "").strip()
        task_key = (model_data.get("task_key") or "").strip()
        if not task_name:
            raise ValueError("任务名称不能为空")
        if not task_key:
            raise ValueError("任务注册键不能为空")

        schedule_type = (model_data.get("schedule_type") or "crontab").strip().lower()
        if schedule_type not in cls.SCHEDULE_TYPES:
            raise ValueError("schedule_type 仅支持 crontab/interval/once")
        execution_mode = str(model_data.get("execution_mode") or "thread").strip().lower()
        if execution_mode not in cls.EXECUTION_MODES:
            raise ValueError("execution_mode 仅支持 thread/process")

        payload = {
            "owner_type": owner_type,
            "owner_user_id": model_data.get("owner_user_id"),
            "owner_dept_id": model_data.get("owner_dept_id"),
            "task_name": task_name,
            "task_key": task_key,
            "queue_name": (model_data.get("queue_name") or owner_type).strip() or owner_type,
            "execution_mode": execution_mode,
            "schedule_type": schedule_type,
            "task_args_json": normalize_args_json(model_data.get("task_args")),
            "task_kwargs_json": normalize_kwargs_json(model_data.get("task_kwargs")),
            "enabled": bool(model_data.get("enabled", True)),
            "allow_concurrent": bool(model_data.get("allow_concurrent", False)),
            "lock_ttl_seconds": int(model_data.get("lock_ttl_seconds") or 3600),
            "timezone": (model_data.get("timezone") or "Asia/Shanghai").strip() or "Asia/Shanghai",
            "create_by": model_data.get("create_by") or "",
            "update_by": model_data.get("update_by") or "",
            "remark": model_data.get("remark") or "",
        }
        if payload["lock_ttl_seconds"] <= 0:
            raise ValueError("lock_ttl_seconds 必须大于 0")

        if schedule_type == "crontab":
            cron_expression = (model_data.get("cron_expression") or "").strip()
            if not cron_expression:
                raise ValueError("crontab 类型任务必须填写 cron_expression")
            normalized_cron_expression = normalize_cron_expression(cron_expression)
            # 保存前做一次解析校验，避免非法表达式进入调度器。
            parse_cron_to_schedule(normalized_cron_expression)
            payload["cron_expression"] = normalized_cron_expression
            payload["interval_every"] = None
            payload["interval_period"] = None
            payload["one_off_eta"] = None
            payload["one_off_consumed"] = False
        elif schedule_type == "interval":
            every = int(model_data.get("interval_every") or 0)
            period = (model_data.get("interval_period") or "").strip().lower()
            if every <= 0:
                raise ValueError("interval_every 必须大于 0")
            if period not in cls.INTERVAL_PERIODS:
                raise ValueError("interval_period 仅支持 seconds/minutes/hours/days")
            payload["cron_expression"] = None
            payload["interval_every"] = every
            payload["interval_period"] = period
            payload["one_off_eta"] = None
            payload["one_off_consumed"] = False
        else:
            one_off_eta = model_data.get("one_off_eta")
            if not one_off_eta:
                raise ValueError("once 类型任务必须填写 one_off_eta")
            payload["cron_expression"] = None
            payload["interval_every"] = None
            payload["interval_period"] = None
            payload["one_off_eta"] = one_off_eta
            payload["one_off_consumed"] = False

        return payload

    @classmethod
    def get_job_list_services(
        cls,
        query_db: Session,
        owner_type: str,
        query_object: JobPageQueryModel,
        data_scope_sql=True,
        is_page: bool = False,
    ):
        """
        查询任务列表。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param query_object: 查询模型。
        :param data_scope_sql: 数据权限表达式。
        :param is_page: 是否分页。
        :return: 分页模型或列表。
        """
        owner_type = cls._validate_owner_type(owner_type)
        cls._recover_stale_running_tasks(query_db=query_db, owner_type=owner_type, data_scope_sql=data_scope_sql)
        query = query_db.query(CeleryPeriodicTask).filter(
            CeleryPeriodicTask.owner_type == owner_type,
            data_scope_sql,
        )
        if query_object.task_name:
            query = query.filter(CeleryPeriodicTask.task_name.like(f"%{query_object.task_name}%"))
        if query_object.task_key:
            query = query.filter(CeleryPeriodicTask.task_key.like(f"%{query_object.task_key}%"))
        if query_object.schedule_type:
            query = query.filter(CeleryPeriodicTask.schedule_type == query_object.schedule_type)
        if query_object.execution_mode:
            query = query.filter(CeleryPeriodicTask.execution_mode == query_object.execution_mode)
        if query_object.enabled is not None:
            query = query.filter(CeleryPeriodicTask.enabled == query_object.enabled)
        if query_object.last_status:
            query = query.filter(CeleryPeriodicTask.last_status == query_object.last_status)
        date_range = cls._parse_range(query_object.begin_time, query_object.end_time)
        if date_range:
            query = query.filter(CeleryPeriodicTask.create_time.between(date_range[0], date_range[1]))

        query = query.order_by(CeleryPeriodicTask.create_time.desc(), CeleryPeriodicTask.task_id.desc())
        return cls._build_task_page(query, query_object.page_num, query_object.page_size, is_page)

    @classmethod
    def add_job_services(cls, query_db: Session, owner_type: str, page_object: JobModel) -> CrudResponseModel:
        """
        新增任务。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 新增请求模型。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        model_data = page_object.model_dump(exclude_unset=True)
        payload = cls._build_task_payload_dict(model_data, owner_type=owner_type)

        existed = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_name == payload["task_name"],
            )
            .first()
        )
        if existed:
            return CrudResponseModel(is_success=False, message="同名任务已存在")

        try:
            now = datetime.now()
            payload["create_time"] = now
            payload["update_time"] = now
            query_db.add(CeleryPeriodicTask(**payload))
            query_db.commit()
            return CrudResponseModel(is_success=True, message="新增成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def edit_job_services(cls, query_db: Session, owner_type: str, page_object: EditJobModel) -> CrudResponseModel:
        """
        编辑任务。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 编辑请求模型。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        task = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_id == page_object.task_id,
            )
            .first()
        )
        if not task:
            return CrudResponseModel(is_success=False, message="任务不存在")

        model_data = page_object.model_dump(exclude_unset=True)
        payload = cls._build_task_payload_dict(
            {
                "task_name": model_data.get("task_name", task.task_name),
                "task_key": model_data.get("task_key", task.task_key),
                "queue_name": model_data.get("queue_name", task.queue_name),
                "execution_mode": model_data.get("execution_mode", task.execution_mode),
                "schedule_type": model_data.get("schedule_type", task.schedule_type),
                "cron_expression": model_data.get("cron_expression", task.cron_expression),
                "interval_every": model_data.get("interval_every", task.interval_every),
                "interval_period": model_data.get("interval_period", task.interval_period),
                "one_off_eta": model_data.get("one_off_eta", task.one_off_eta),
                "task_args": model_data.get("task_args", task.task_args_json),
                "task_kwargs": model_data.get("task_kwargs", task.task_kwargs_json),
                "enabled": model_data.get("enabled", task.enabled),
                "allow_concurrent": model_data.get("allow_concurrent", task.allow_concurrent),
                "lock_ttl_seconds": model_data.get("lock_ttl_seconds", task.lock_ttl_seconds),
                "timezone": model_data.get("timezone", task.timezone),
                "owner_user_id": model_data.get("owner_user_id", task.owner_user_id),
                "owner_dept_id": model_data.get("owner_dept_id", task.owner_dept_id),
                "create_by": task.create_by,
                "update_by": model_data.get("update_by", task.update_by),
                "remark": model_data.get("remark", task.remark),
            },
            owner_type=owner_type,
        )
        payload["update_time"] = datetime.now()
        payload.pop("create_by", None)
        payload.pop("create_time", None)

        duplicated = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_name == payload["task_name"],
                CeleryPeriodicTask.task_id != task.task_id,
            )
            .first()
        )
        if duplicated:
            return CrudResponseModel(is_success=False, message="同名任务已存在")

        try:
            query_db.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task.task_id).update(payload)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="更新成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def change_status_services(
        cls,
        query_db: Session,
        owner_type: str,
        task_id: int,
        enabled: bool,
        update_by: str = "",
    ) -> CrudResponseModel:
        """
        切换任务启停状态。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param task_id: 任务ID。
        :param enabled: 是否启用。
        :param update_by: 更新人。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        task = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_id == task_id,
            )
            .first()
        )
        if not task:
            return CrudResponseModel(is_success=False, message="任务不存在")

        update_payload = {
            "enabled": bool(enabled),
            "update_time": datetime.now(),
            "update_by": update_by or task.update_by or "",
        }
        if task.schedule_type == "once" and enabled:
            update_payload["one_off_consumed"] = False
        try:
            query_db.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task_id).update(update_payload)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="状态更新成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def execute_job_once_services(
        cls,
        query_db: Session,
        owner_type: str,
        page_object: RunJobModel,
    ) -> CrudResponseModel:
        """
        手动立即执行一次任务。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 手动执行请求模型。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        cls._recover_stale_running_tasks(query_db=query_db, owner_type=owner_type, task_id=page_object.task_id)
        task = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_id == page_object.task_id,
            )
            .first()
        )
        if not task:
            return CrudResponseModel(is_success=False, message="任务不存在")

        runtime_state = cls._load_runtime_state(task.task_id)
        if (
            task.last_status == "running"
            and runtime_state
            and str(runtime_state.get("status") or "").lower() == "running"
        ):
            return CrudResponseModel(is_success=False, message="任务正在执行中，请先终止后再手动执行")

        payload = build_task_payload(task_row=task, trigger_type="manual")
        payload["trace_id"] = get_current_trace_id(default="")
        celery_app.send_task(
            CELERY_EXECUTE_JOB_TASK,
            args=[payload],
            queue=payload["queue_name"],
        )

        try:
            query_db.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task.task_id).update(
                {
                    "last_status": "queued",
                    "last_message": "已提交手动执行",
                    "update_time": datetime.now(),
                }
            )
            query_db.commit()
        except Exception:
            query_db.rollback()
        return CrudResponseModel(is_success=True, message="任务已提交执行")

    @classmethod
    def delete_job_services(cls, query_db: Session, owner_type: str, page_object: DeleteJobModel) -> CrudResponseModel:
        """
        删除任务。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 删除模型。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        id_list = [int(item) for item in page_object.job_ids.split(",") if item.strip()]
        if not id_list:
            return CrudResponseModel(is_success=False, message="任务ID不能为空")

        try:
            query_db.query(CeleryTaskExecutionLog).filter(
                CeleryTaskExecutionLog.owner_type == owner_type,
                CeleryTaskExecutionLog.task_id.in_(id_list),
            ).delete(synchronize_session=False)
            query_db.query(CeleryPeriodicTask).filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_id.in_(id_list),
            ).delete(synchronize_session=False)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def job_detail_services(cls, query_db: Session, owner_type: str, task_id: int) -> dict | None:
        """
        查询任务详情。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param task_id: 任务ID。
        :return: 任务详情字典。
        """
        owner_type = cls._validate_owner_type(owner_type)
        row = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.task_id == task_id,
            )
            .first()
        )
        if not row:
            return None
        return cls._serialize_task(row)

    @classmethod
    def list_running_job_tasks_services(
        cls,
        query_db: Session,
        owner_type: str,
        data_scope_sql=True,
    ) -> list[dict]:
        """
        查询 Celery 运行中/排队中的任务快照。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param data_scope_sql: 数据权限表达式。
        :return: 运行态任务列表。
        """
        owner_type = cls._validate_owner_type(owner_type)
        allowed_task_ids = {
            row[0]
            for row in query_db.query(CeleryPeriodicTask.task_id)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                data_scope_sql,
            )
            .all()
        }

        state_label_map = {
            "active": "运行中",
            "reserved": "待执行",
            "scheduled": "待调度",
        }
        result = []
        seen = set()
        for state, worker_name, task_meta in cls._iter_runtime_snapshot():
            task_name = str(task_meta.get("name") or task_meta.get("task") or "")
            if task_name != CELERY_EXECUTE_JOB_TASK:
                continue
            payload = cls._extract_runtime_payload(task_meta)
            if not isinstance(payload, dict):
                continue

            payload_owner = str(payload.get("owner_type") or "").strip().lower()
            if payload_owner and payload_owner != owner_type:
                continue

            try:
                task_id = int(payload.get("task_id") or 0)
            except Exception:
                task_id = 0
            if task_id and task_id not in allowed_task_ids:
                continue
            if not task_id and payload_owner != owner_type:
                continue

            celery_task_id = str(task_meta.get("id") or "").strip()
            if not celery_task_id:
                continue
            dedupe_key = (celery_task_id, state)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            result.append(
                {
                    "celeryTaskId": celery_task_id,
                    "taskId": task_id,
                    "taskName": payload.get("task_name") or "",
                    "taskKey": payload.get("task_key") or "",
                    "queueName": payload.get("queue_name") or "",
                    "executionMode": payload.get("execution_mode") or "thread",
                    "executionModeLabel": cls.EXECUTION_MODE_LABELS.get(
                        str(payload.get("execution_mode") or "thread"),
                        str(payload.get("execution_mode") or "thread"),
                    ),
                    "triggerType": payload.get("trigger_type") or "",
                    "scheduleDesc": payload.get("schedule_desc") or "",
                    "runtimeState": state,
                    "runtimeStateLabel": state_label_map.get(state, state),
                    "worker": worker_name,
                    "startedAt": cls._format_runtime_start_time(task_meta.get("time_start")),
                    "eta": task_meta.get("eta"),
                    "acknowledged": bool(task_meta.get("acknowledged", False)),
                }
            )

        state_sort_order = {"active": 0, "reserved": 1, "scheduled": 2}
        result.sort(
            key=lambda item: (
                state_sort_order.get(item.get("runtimeState"), 99),
                item.get("startedAt") or "",
                item.get("celeryTaskId") or "",
            )
        )
        return result

    @classmethod
    def revoke_running_job_services(
        cls,
        query_db: Session,
        owner_type: str,
        page_object: ControlRunningTaskModel,
        terminate: bool = False,
        data_scope_sql=True,
    ) -> CrudResponseModel:
        """
        取消或终止运行态任务。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 控制请求模型。
        :param terminate: True 表示终止运行进程，False 表示仅取消。
        :param data_scope_sql: 数据权限表达式。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        celery_task_id = str(page_object.celery_task_id or "").strip()
        if not celery_task_id:
            return CrudResponseModel(is_success=False, message="celery_task_id 不能为空")

        running_tasks = cls.list_running_job_tasks_services(
            query_db=query_db,
            owner_type=owner_type,
            data_scope_sql=data_scope_sql,
        )
        target = next((item for item in running_tasks if item.get("celeryTaskId") == celery_task_id), None)
        if not target:
            return CrudResponseModel(is_success=False, message="任务不存在或已执行完成")

        control_kwargs = {"terminate": bool(terminate)}
        if terminate:
            control_kwargs["signal"] = "SIGTERM"
        celery_app.control.revoke(celery_task_id, **control_kwargs)

        task_id = int(target.get("taskId") or 0)
        if task_id:
            runtime_state = str(target.get("runtimeState") or "").strip().lower()
            runtime_client = _build_runtime_client()
            if terminate:
                try:
                    runtime_client.set(
                        _task_stop_key(task_id),
                        json.dumps(
                            {
                                "task_id": task_id,
                                "celery_task_id": celery_task_id,
                                "terminate": True,
                                "requested_at": datetime.now().isoformat(),
                            },
                            ensure_ascii=False,
                        ),
                        ex=600,
                    )
                except Exception as exc:
                    logger.warning(f"写入任务停止请求失败[{task_id}]：{exc}")
            should_update_status = runtime_state in {"reserved", "scheduled"} or (
                not terminate and runtime_state != "active"
            )
            if should_update_status:
                try:
                    query_db.query(CeleryPeriodicTask).filter(
                        CeleryPeriodicTask.owner_type == owner_type,
                        CeleryPeriodicTask.task_id == task_id,
                    ).update(
                        {
                            "last_status": "revoked",
                            "last_message": "任务已手动终止" if terminate else "任务已手动取消",
                            "update_time": datetime.now(),
                        }
                    )
                    query_db.commit()
                except Exception:
                    query_db.rollback()
            elif terminate:
                try:
                    query_db.query(CeleryPeriodicTask).filter(
                        CeleryPeriodicTask.owner_type == owner_type,
                        CeleryPeriodicTask.task_id == task_id,
                    ).update(
                        {
                            "last_message": "已发送任务终止请求，等待当前任务结束",
                            "update_time": datetime.now(),
                        }
                    )
                    query_db.commit()
                except Exception:
                    query_db.rollback()

        action_text = "终止" if terminate else "取消"
        if terminate and os.name == "nt":
            return CrudResponseModel(
                is_success=True,
                message=f"已发送任务{action_text}指令（Windows/solo 模式下运行中任务可能不会立即结束）",
            )
        return CrudResponseModel(is_success=True, message=f"已发送任务{action_text}指令")

    @classmethod
    def get_job_log_list_services(
        cls,
        query_db: Session,
        owner_type: str,
        query_object: JobLogPageQueryModel,
        data_scope_sql=True,
        is_page: bool = False,
    ):
        """
        查询任务执行日志列表。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param query_object: 日志查询参数。
        :param data_scope_sql: 数据权限表达式。
        :param is_page: 是否分页。
        :return: 分页模型或列表。
        """
        owner_type = cls._validate_owner_type(owner_type)
        task_id_scope_query = query_db.query(CeleryPeriodicTask.task_id).filter(
            CeleryPeriodicTask.owner_type == owner_type,
            data_scope_sql,
        )
        query = query_db.query(CeleryTaskExecutionLog).filter(
            CeleryTaskExecutionLog.owner_type == owner_type,
            CeleryTaskExecutionLog.task_id.in_(task_id_scope_query),
        )

        if query_object.task_id:
            query = query.filter(CeleryTaskExecutionLog.task_id == query_object.task_id)
        if query_object.task_name:
            query = query.filter(CeleryTaskExecutionLog.task_name.like(f"%{query_object.task_name}%"))
        if query_object.status:
            query = query.filter(CeleryTaskExecutionLog.status == query_object.status)
        if query_object.trigger_type:
            query = query.filter(CeleryTaskExecutionLog.trigger_type == query_object.trigger_type)
        if query_object.trace_id:
            query = query.filter(CeleryTaskExecutionLog.trace_id == query_object.trace_id)
        date_range = cls._parse_range(query_object.begin_time, query_object.end_time)
        if date_range:
            query = query.filter(CeleryTaskExecutionLog.create_time.between(date_range[0], date_range[1]))

        query = query.order_by(CeleryTaskExecutionLog.create_time.desc(), CeleryTaskExecutionLog.log_id.desc())
        return cls._build_log_page(query, query_object.page_num, query_object.page_size, is_page)

    @classmethod
    def delete_job_log_services(
        cls,
        query_db: Session,
        owner_type: str,
        page_object: DeleteJobLogModel,
    ) -> CrudResponseModel:
        """
        删除指定日志记录。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param page_object: 删除日志请求模型。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        id_list = [int(item) for item in page_object.job_log_ids.split(",") if item.strip()]
        if not id_list:
            return CrudResponseModel(is_success=False, message="日志ID不能为空")
        try:
            query_db.query(CeleryTaskExecutionLog).filter(
                CeleryTaskExecutionLog.owner_type == owner_type,
                CeleryTaskExecutionLog.log_id.in_(id_list),
            ).delete(synchronize_session=False)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def clear_job_log_services(cls, query_db: Session, owner_type: str, data_scope_sql=True) -> CrudResponseModel:
        """
        清空当前归属类型的日志。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :param data_scope_sql: 数据权限表达式。
        :return: CRUD 响应。
        """
        owner_type = cls._validate_owner_type(owner_type)
        task_id_scope_query = query_db.query(CeleryPeriodicTask.task_id).filter(
            CeleryPeriodicTask.owner_type == owner_type,
            data_scope_sql,
        )
        try:
            query_db.query(CeleryTaskExecutionLog).filter(
                CeleryTaskExecutionLog.owner_type == owner_type,
                CeleryTaskExecutionLog.task_id.in_(task_id_scope_query),
            ).delete(synchronize_session=False)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="清空成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    async def export_job_list_services(cls, job_list: list[dict]) -> bytes:
        """
        导出任务列表。

        :param job_list: 任务数据列表。
        :return: Excel 二进制内容。
        """
        mapping_dict = {
            "taskId": "任务ID",
            "taskName": "任务名称",
            "taskKey": "任务注册键",
            "queueName": "队列",
            "executionMode": "执行方式",
            "scheduleType": "调度类型",
            "cronExpression": "Cron表达式",
            "intervalEvery": "间隔步长",
            "intervalPeriod": "间隔单位",
            "oneOffEta": "单次触发时间",
            "enabled": "是否启用",
            "allowConcurrent": "允许并发",
            "lastStatus": "最近状态",
            "lastRunAt": "最近执行时间",
            "runCount": "累计次数",
            "createBy": "创建人",
            "createTime": "创建时间",
            "updateBy": "更新人",
            "updateTime": "更新时间",
            "remark": "备注",
        }
        normalized = []
        for item in job_list:
            row = dict(item)
            row["enabled"] = "启用" if row.get("enabled") else "停用"
            row["allowConcurrent"] = "是" if row.get("allowConcurrent") else "否"
            row["executionMode"] = cls.EXECUTION_MODE_LABELS.get(
                str(row.get("executionMode") or "thread"),
                str(row.get("executionMode") or "thread"),
            )
            normalized.append({mapping_dict.get(k): v for k, v in row.items() if mapping_dict.get(k)})
        return export_list2excel(normalized)

    @classmethod
    async def export_job_log_list_services(cls, job_log_list: list[dict]) -> bytes:
        """
        导出任务日志列表。

        :param job_log_list: 日志数据列表。
        :return: Excel 二进制内容。
        """
        mapping_dict = {
            "logId": "日志ID",
            "taskId": "任务ID",
            "taskName": "任务名称",
            "taskKey": "任务注册键",
            "queueName": "队列",
            "triggerType": "触发方式",
            "traceId": "TID",
            "status": "执行状态",
            "message": "执行消息",
            "exceptionInfo": "异常信息",
            "startedAt": "开始时间",
            "finishedAt": "结束时间",
            "durationMs": "耗时(ms)",
            "createTime": "记录时间",
        }
        normalized = []
        for item in job_log_list:
            row = dict(item)
            normalized.append({mapping_dict.get(k): v for k, v in row.items() if mapping_dict.get(k)})
        return export_list2excel(normalized)

    @classmethod
    def copy_task_for_scheduler(cls, query_db: Session, owner_type: str):
        """
        获取用于调度器展示的启用任务快照。

        :param query_db: 数据库会话。
        :param owner_type: 任务归属类型。
        :return: 启用任务列表。
        """
        owner_type = cls._validate_owner_type(owner_type)
        rows = (
            query_db.query(CeleryPeriodicTask)
            .filter(
                CeleryPeriodicTask.owner_type == owner_type,
                CeleryPeriodicTask.enabled.is_(True),
            )
            .order_by(CeleryPeriodicTask.task_id.desc())
            .all()
        )
        return [cls._serialize_task(row) for row in rows]

    @classmethod
    def check_process_worker_available(cls, owner_type: str) -> dict:
        """
        检查指定类型的进程模式 Worker 是否在线。

        通过 Celery inspect 查询当前活跃 Worker 及其监听的队列，
        判断 sys_process / qtr_process 队列是否有 Worker 消费。

        :param owner_type: 任务归属类型，sys 或 qtr。
        :return: 包含 available 和 detail 的字典。
        """
        process_queue_map = {
            "sys": "sys_process",
            "qtr": "qtr_process",
        }
        process_queue = process_queue_map.get(owner_type)
        if not process_queue:
            return {"available": False, "detail": f"不支持的 owner_type: {owner_type}"}

        try:
            inspect = celery_app.control.inspect(timeout=3.0)
            active_queues = inspect.active_queues()
            if not active_queues:
                return {
                    "available": False,
                    "detail": f"未检测到任何 Celery Worker 在线，请确认进程模式 Worker（队列: {process_queue}）已启动",
                }

            # 遍历所有 Worker，检查是否有任意 Worker 监听了目标进程队列
            for worker_name, queues in active_queues.items():
                for q in queues:
                    if (isinstance(q, dict) and q.get("name") == process_queue) or (
                        isinstance(q, str) and q == process_queue
                    ):
                        return {
                            "available": True,
                            "detail": f"进程模式 Worker 已就绪（worker: {worker_name}，队列: {process_queue}）",
                        }

            return {
                "available": False,
                "detail": f"未检测到监听 {process_queue} 队列的 Worker，请启动进程模式 Celery Worker",
            }
        except Exception as exc:
            return {
                "available": False,
                "detail": f"无法连接 Celery Worker 检查: {exc}",
            }
