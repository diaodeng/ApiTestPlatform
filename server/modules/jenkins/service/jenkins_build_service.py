import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from modules.jenkins.dao.jenkins_dao import JenkinsAuditDao
from modules.jenkins.service.jenkins_binding_service import JenkinsBindingService
from modules.jenkins.service.jenkins_client_service import JenkinsClientError, JenkinsClientService
from utils.log_util import logger

# 触发构建后等待队列关联构建号的最长时间与轮询间隔：Jenkins 排队可能因执行器占用而较长，
# 超过等待期后返回 queueItemId，由调用方通过 builds 接口继续观察。
QUEUE_RESOLVE_MAX_SECONDS = 8.0
QUEUE_RESOLVE_INTERVAL_SECONDS = 1.0


class JenkinsBuildService:
    """Jenkins 构建服务：触发（含队列关联）、状态查询、最近构建、停止与操作审计。"""

    @staticmethod
    async def trigger_build(
        db: AsyncSession, binding_id: int, user_name: str, job_name: str, parameters: dict[str, str], operator: str
    ) -> dict:
        """触发（参数化）构建并尝试关联构建号。

        流程：
        1. POST buildWithParameters（无参任务走 build），捕获 Location 头中的队列项地址；
        2. 短轮询 /queue/item/{id} 等待 executable.number 出现（最多 8 秒）；
        3. 超时则返回 queueItemId（resolved=False），App 通过构建列表/Job 详情继续观察。
        每次触发落一条审计（真实操作人 + 队列项/构建号）。
        """
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        params = {key: str(value) for key, value in (parameters or {}).items()}
        path = f"/job/{job_name}/buildWithParameters"
        status_code, headers = await JenkinsClientService.request_post(
            db, row.target_url, row.binding_id, path, params or None
        )
        queue_item_id = JenkinsBuildService._parse_queue_item_id(headers.get("location") or "")
        build_number, resolved = await JenkinsBuildService._poll_queue_for_build(
            db, row.target_url, row.binding_id, queue_item_id
        )
        await JenkinsAuditDao.add_audit(
            db,
            binding_id,
            row.owner_scope or "shared",
            job_name,
            "trigger",
            "success",
            operator,
            build_number=build_number,
            message=f"queueItemId={queue_item_id}，resolved={resolved}，params={params}",
        )
        logger.info(
            f"Jenkins 构建已触发: binding_id={binding_id}，job={job_name}，operator={operator}，"
            f"queueItemId={queue_item_id}，buildNumber={build_number}，resolved={resolved}"
        )
        return {
            "queueItemId": queue_item_id,
            "buildNumber": build_number,
            "resolved": resolved,
            "message": ""
            if resolved
            else "已进入 Jenkins 队列，尚未分配构建号；请稍后在构建列表中查看",
        }

    @staticmethod
    def _parse_queue_item_id(location: str) -> int | None:
        """从触发响应的 Location 头解析队列项 ID（形如 .../queue/item/718/）。"""
        if "/queue/item/" not in location:
            return None
        tail = location.rsplit("/queue/item/", 1)[-1].strip("/").split("/")[0]
        try:
            return int(tail)
        except ValueError:
            return None

    @staticmethod
    async def _poll_queue_for_build(
        db, base_url: str, binding_id: int | None, queue_item_id: int | None
    ) -> tuple[int | None, bool]:
        """短轮询队列项直到关联到构建号或超时。

        注意：队列项离开队列后 _class 变为 Queue$LeftItem，executable 仍可能带 number；
        被取消的任务 executable 为空且带 cancelled=true，此时返回未关联（不再等待）。
        """
        if not queue_item_id:
            return None, False
        deadline = QUEUE_RESOLVE_MAX_SECONDS
        elapsed = 0.0
        while elapsed < deadline:
            data = await JenkinsClientService.request_json(
                db,
                base_url,
                binding_id,
                f"/queue/item/{queue_item_id}/api/json",
                params={"tree": "id,executable[number],cancelled"},
            )
            executable = data.get("executable") or {}
            number = executable.get("number")
            if number:
                return int(number), True
            if data.get("cancelled"):
                return None, False
            await asyncio.sleep(QUEUE_RESOLVE_INTERVAL_SECONDS)
            elapsed += QUEUE_RESOLVE_INTERVAL_SECONDS
        return None, False

    @staticmethod
    async def list_builds(db, binding_id: int, user_name: str, job_name: str, limit: int) -> dict:
        """查询 Job 最近构建列表（默认 20 条，上限 50）。"""
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        limit = max(1, min(int(limit or 20), 50))
        data = await JenkinsClientService.request_json(
            db,
            row.target_url,
            row.binding_id,
            f"/job/{job_name}/api/json",
            params={
                "tree": f"inQueue,lastBuild[number],builds[number,building,result,timestamp,duration,url]{{0,{limit}}}"
            },
        )
        builds = [
            {
                "number": item.get("number"),
                "building": bool(item.get("building")),
                "result": item.get("result"),
                "timestamp": item.get("timestamp"),
                "duration": item.get("duration"),
                "url": str(item.get("url") or ""),
            }
            for item in data.get("builds") or []
        ]
        return {"inQueue": bool(data.get("inQueue")), "builds": builds}

    @staticmethod
    async def get_build_status(db, binding_id: int, user_name: str, job_name: str, build_number: int) -> dict:
        """查询单次构建状态（含触发参数，供日志页查看历史构建参数）。"""
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        data = await JenkinsClientService.request_json(
            db,
            row.target_url,
            row.binding_id,
            f"/job/{job_name}/{build_number}/api/json",
            params={
                "tree": "number,building,result,timestamp,duration,estimatedDuration,url,"
                "actions[_class,parameters[name,value,_class]]"
            },
        )
        return {
            "number": data.get("number"),
            "building": bool(data.get("building")),
            "result": data.get("result"),
            "timestamp": data.get("timestamp"),
            "duration": data.get("duration"),
            "estimatedDuration": data.get("estimatedDuration"),
            "url": str(data.get("url") or ""),
            "parameters": JenkinsBuildService._extract_parameters(data),
        }

    @staticmethod
    def _extract_parameters(data: dict) -> list[dict]:
        """从构建 actions 中提取 ParametersAction 的触发参数。

        密码参数（PasswordParameterValue）值不为空时掩码显示；
        其余参数字符串化返回（App 直接展示键值对）。
        """
        parameters = []
        for action in data.get("actions") or []:
            if "ParametersAction" not in str(action.get("_class") or ""):
                continue
            for param in action.get("parameters") or []:
                name = str(param.get("name") or "")
                param_class = str(param.get("_class") or "")
                if param_class.endswith("PasswordParameterValue"):
                    value = "******"
                else:
                    value = param.get("value")
                    value = "" if value is None else str(value)
                if name:
                    parameters.append({"name": name, "value": value})
            break
        return parameters

    @staticmethod
    async def stop_build(
        db: AsyncSession, binding_id: int, user_name: str, job_name: str, build_number: int, operator: str
    ) -> str:
        """停止构建：POST stop；无论 Jenkins 返回如何都落审计（含失败原因）。"""
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        try:
            await JenkinsClientService.request_post(
                db, row.target_url, row.binding_id, f"/job/{job_name}/{build_number}/stop"
            )
        except JenkinsClientError as exc:
            await JenkinsAuditDao.add_audit(
                db,
                binding_id,
                row.owner_scope or "shared",
                job_name,
                "stop",
                "fail",
                operator,
                build_number=build_number,
                message=str(exc),
            )
            raise
        await JenkinsAuditDao.add_audit(
            db,
            binding_id,
            row.owner_scope or "shared",
            job_name,
            "stop",
            "success",
            operator,
            build_number=build_number,
            message="",
        )
        logger.info(
            f"Jenkins 构建已请求停止: binding_id={binding_id}，job={job_name}，"
            f"build={build_number}，operator={operator}"
        )
        return "已提交停止请求"

    @staticmethod
    async def list_audits(
        db: AsyncSession, binding_id: int | None, job_name: str | None, page_num: int, page_size: int
    ) -> dict:
        """分页查询操作审计。"""
        rows, total = await JenkinsAuditDao.list_audits(db, binding_id, job_name, page_num, page_size)
        return {
            "rows": [
                {
                    "auditId": row.audit_id,
                    "bindingId": row.binding_id,
                    "ownerScope": row.owner_scope or "shared",
                    "jobName": row.job_name,
                    "buildNumber": row.build_number,
                    "action": row.action,
                    "status": row.status,
                    "operator": row.operator,
                    "message": row.message or "",
                    "createTime": row.create_time,
                }
                for row in rows
            ],
            "total": total,
        }
