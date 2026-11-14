import re

from modules.jenkins.dao.jenkins_dao import JenkinsInstanceDao
from modules.jenkins.service.jenkins_client_service import JenkinsClientError, JenkinsClientService
from utils.log_util import logger

# Active Choices（unochoice）插件参数在 api/json 中不暴露 choices 字段（选项由 Groovy
# 脚本动态计算）。兜底方案：解析参数化构建表单页 HTML 中的 <option> 文本。
# 仅支持静态渲染的 <option>；若插件改为纯前端 AJAX 填充，则降级为文本输入（choices_missing）。
OPTION_PATTERN = re.compile(r"<option[^>]*>([^<]*)</option>")


class JenkinsJobService:
    """Jenkins Job 查询服务：Job 列表、详情与构建参数定义归一。

    参数归一为 App 可直接渲染的四类：text/choice/boolean/password；
    Choice 类参数选项缺失时标记 choices_missing=True（App 降级为文本输入）。
    """

    @staticmethod
    async def list_jobs(db, instance_id: int, keyword: str | None) -> list[dict]:
        """查询实例下顶层 Job 列表（支持名称过滤）。仅返回顶层，不展开文件夹/多分支子任务。"""
        row = await JenkinsInstanceDao.get_instance(db, instance_id)
        if not row:
            raise ValueError("实例不存在或已删除")
        data = await JenkinsClientService.request_json(
            db,
            row.base_url,
            row.credential_binding_id,
            "/api/json",
            params={"tree": "jobs[name,color,url,lastBuild[number,result,timestamp]]"},
        )
        jobs = []
        for job in data.get("jobs") or []:
            name = str(job.get("name") or "")
            if keyword and keyword.lower() not in name.lower():
                continue
            last_build = job.get("lastBuild") or {}
            jobs.append(
                {
                    "name": name,
                    "url": str(job.get("url") or ""),
                    "color": str(job.get("color") or ""),
                    "lastBuildNumber": last_build.get("number"),
                    "lastBuildResult": last_build.get("result"),
                    "lastBuildTimestamp": last_build.get("timestamp"),
                }
            )
        return jobs

    @staticmethod
    async def get_job_detail(db, instance_id: int, job_name: str) -> dict:
        """查询 Job 详情与参数定义（用于 App 动态渲染构建表单）。"""
        row = await JenkinsInstanceDao.get_instance(db, instance_id)
        if not row:
            raise ValueError("实例不存在或已删除")
        data = await JenkinsClientService.request_json(
            db,
            row.base_url,
            row.credential_binding_id,
            f"/job/{job_name}/api/json",
            params={
                "tree": "name,displayName,description,color,url,inQueue,nextBuildNumber,"
                "lastBuild[number,result,timestamp],"
                "property[parameterDefinitions[name,type,defaultParameterValue[value],choices,description]]"
            },
        )
        raw_params = [
            param
            for prop in data.get("property") or []
            for param in (prop.get("parameterDefinitions") or [])
        ]
        parameters = [
            await JenkinsJobService._normalize_parameter(
                db, row.base_url, row.credential_binding_id, job_name, param
            )
            for param in raw_params
        ]
        last_build = data.get("lastBuild") or {}
        return {
            "name": str(data.get("name") or job_name),
            "displayName": str(data.get("displayName") or job_name),
            "description": str(data.get("description") or ""),
            "color": str(data.get("color") or ""),
            "url": str(data.get("url") or ""),
            "inQueue": bool(data.get("inQueue")),
            "nextBuildNumber": data.get("nextBuildNumber"),
            "lastBuildNumber": last_build.get("number"),
            "lastBuildResult": last_build.get("result"),
            "lastBuildTimestamp": last_build.get("timestamp"),
            "parameters": parameters,
        }

    @staticmethod
    async def _normalize_parameter(
        db, base_url: str, binding_id: int | None, job_name: str, param: dict
    ) -> dict:
        """把 Jenkins 参数定义归一为 {name, paramType, defaultValue, choices, choicesMissing}。

        类型映射：
        - ChoiceParameterDefinition / unochoice ChoiceParameter → choice；
        - BooleanParameterDefinition → boolean；PasswordParameterDefinition → password；
        - 其余（String/Text/File 等）→ text。
        choice 参数的 choices 字段缺失时（Active Choices 动态脚本），尝试解析构建表单
        HTML 兜底；仍取不到则标记 choices_missing，App 降级为文本输入并预填默认值。
        """
        name = str(param.get("name") or "")
        param_type = str(param.get("type") or param.get("_class") or "")
        default = str((param.get("defaultParameterValue") or {}).get("value") or "")
        description = str(param.get("description") or "")
        result = {
            "name": name,
            "paramType": "text",
            "defaultValue": default,
            "choices": [],
            "description": description,
            "choicesMissing": False,
        }
        if "Choice" in param_type:
            result["paramType"] = "choice"
            choices = param.get("choices")
            if isinstance(choices, list) and choices:
                result["choices"] = [str(item) for item in choices]
            else:
                # Active Choices 等动态参数：api/json 无 choices，尝试表单 HTML 兜底
                fallback = await JenkinsJobService._fetch_choices_from_form(
                    db, base_url, binding_id, job_name, name
                )
                if fallback:
                    result["choices"] = fallback
                else:
                    result["choicesMissing"] = True
                    logger.info(
                        f"Jenkins 动态参数选项不可用，App 将降级为文本输入: job={job_name}，param={name}"
                    )
        elif "BooleanParameterDefinition" in param_type:
            result["paramType"] = "boolean"
        elif "PasswordParameterDefinition" in param_type:
            result["paramType"] = "password"
        return result

    @staticmethod
    async def _fetch_choices_from_form(
        db, base_url: str, binding_id: int | None, job_name: str, param_name: str
    ) -> list[str]:
        """解析参数化构建表单页 HTML，提取指定参数名对应的 <option> 值。

        表单按参数名（name 属性）分块，页面里同名 select 唯一；为避免误取，
        先定位 name="value.{param_name}" 的 select 块再抓其中的 option。
        """
        try:
            text, _ = await JenkinsClientService.request_text(
                db, base_url, binding_id, f"/job/{job_name}/build", params={"delay": "0sec"}
            )
        except JenkinsClientError as exc:
            logger.info(f"构建表单页获取失败（跳过选项兜底）: job={job_name}，原因={exc}")
            return []
        # select 块定位：name="value.<参数名>" 出现位置起，截取到下一个 select 结束标记附近
        marker = f'name="value.{param_name}"'
        idx = text.find(marker)
        if idx < 0:
            return []
        window = text[idx : idx + 20000]
        values: list[str] = []
        for match in OPTION_PATTERN.finditer(window):
            value = match.group(1).strip()
            if value and value not in values:
                values.append(value)
            # 截断：select 内 option 数量通常有限，超过 200 项视为误匹配
            if len(values) > 200:
                break
        return values[:200]
