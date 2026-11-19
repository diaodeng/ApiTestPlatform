import re

from modules.jenkins.service.jenkins_binding_service import JenkinsBindingService
from modules.jenkins.service.jenkins_client_service import JenkinsClientError, JenkinsClientService
from utils.log_util import logger

# Active Choices（unochoice）插件参数在 api/json 中不暴露 choices 字段（选项由 Groovy
# 脚本动态计算）。兜底方案：解析参数化构建表单页 HTML 中的 <option> 文本。
# 新版 Jenkins（≥2.5x，实测 2.555.2）会由服务端把动态参数选项直接渲染进 <select>，
# 所以表单 HTML 兜底对新版动态参数依然有效；仅纯前端 AJAX 填充的场景降级为文本输入。
OPTION_PATTERN = re.compile(r"<option[^>]*>([^<]*)</option>")
# 新版表单定位标记：参数名在隐藏 input 中（<input name="name" type="hidden" value="参数名">），
# 其后的 select 的 name 只是 "value"，不再带参数名后缀。
NEW_FORM_PARAM_PATTERN = re.compile(
    r"""<input\s+name="name"\s+type="hidden"\s+value="([^"]+)">""", re.IGNORECASE
)
# 老 select 定位窗口上限：超过视为误匹配（option 数量异常）。
FORM_WINDOW_CHAR_LIMIT = 20000


class JenkinsJobService:
    """Jenkins Job 查询服务：Job 列表、详情与构建参数定义归一。

    参数归一为 App 可直接渲染的四类：text/choice/boolean/password；
    Choice 类参数选项缺失时标记 choices_missing=True（App 降级为文本输入）。
    """

    @staticmethod
    async def list_jobs(db, binding_id: int, user_name: str, keyword: str | None) -> list[dict]:
        """查询实例（绑定）下顶层 Job 列表（支持名称过滤）。仅返回顶层，不展开文件夹/多分支子任务。"""
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        data = await JenkinsClientService.request_json(
            db,
            row.target_url,
            row.binding_id,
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
    async def get_job_detail(db, binding_id: int, user_name: str, job_name: str) -> dict:
        """查询 Job 详情与参数定义（用于 App 动态渲染构建表单）。"""
        row = await JenkinsBindingService.get_visible_binding(db, binding_id, user_name)
        data = await JenkinsClientService.request_json(
            db,
            row.target_url,
            row.binding_id,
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
                db, row.target_url, row.binding_id, job_name, param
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
        """解析参数化构建表单页 HTML，提取指定参数名对应 select 中的 <option> 值。

        兼容两代表单结构，按顺序尝试：
        - 新版（Jenkins 2.5x+）：参数名在隐藏 input 中，即
          `<input name="name" type="hidden" value="{param}">`，其后第一个 <select> 为其选项容器；
        - 老版：select 直接带参数名后缀，即 `name="value.{param}"`。
        任一标记定位成功后，选项截取到对应 </select> 为止（新表单同一页面多参数共用
        name="value"，必须靠 </select> 收口避免误吞下一个参数的选项）。
        """
        try:
            # 新版 Jenkins（实测 2.555.2）对 GET /job/{job}/build?delay=0sec 返回 405，
            # 但响应体就是完整的参数化构建表单 HTML（动态参数选项已服务端渲染），
            # 放行 405 读体；401/403/404 等仍按错误处理。
            text, _ = await JenkinsClientService.request_text(
                db,
                base_url,
                binding_id,
                f"/job/{job_name}/build",
                params={"delay": "0sec"},
                allow_status={405},
            )
        except JenkinsClientError as exc:
            logger.info(f"构建表单页获取失败（跳过选项兜底）: job={job_name}，原因={exc}")
            return []
        # 策略一：新版结构——按参数名找隐藏 input，再取其后的第一个 select 块
        window = JenkinsJobService._extract_select_window_by_hidden_input(text, param_name)
        if window is None:
            # 策略二：老版结构——name="value.{参数名}" 直达 select 块
            marker = f'name="value.{param_name}"'
            idx = text.find(marker)
            if idx < 0:
                return []
            window = text[idx : idx + FORM_WINDOW_CHAR_LIMIT]
        values: list[str] = []
        for match in OPTION_PATTERN.finditer(window):
            value = match.group(1).strip()
            if value and value not in values:
                values.append(value)
            # 截断：select 内 option 数量通常有限，超过 200 项视为误匹配
            if len(values) > 200:
                break
        return values[:200]

    @staticmethod
    def _extract_select_window_by_hidden_input(text: str, param_name: str) -> str | None:
        """按新版表单结构定位参数 select 块：隐藏 input（value=参数名）之后的第一个 select。

        返回从 select 开始到其 </select> 结束的 HTML 片段；定位失败返回 None。
        实现过程：
        1. 正则逐个扫隐藏 input 标记，找到 value 与参数名一致的块起点；
        2. 从块起点向后找第一个 <select ...> 与其配对的 </select>；
        3. 若窗口内找不到配对结束标记（结构异常），退化为固定长度窗口截断。
        """
        for match in NEW_FORM_PARAM_PATTERN.finditer(text):
            if match.group(1) != param_name:
                continue
            start = match.end()
            window = text[start : start + FORM_WINDOW_CHAR_LIMIT]
            select_open = re.search(r"<select\b[^>]*>", window, re.IGNORECASE)
            if not select_open:
                return None
            select_start = select_open.start()
            select_end = window.find("</select>", select_open.end())
            if select_end < 0:
                # 结构异常（未见收口标记）：退化为固定窗口，避免整页误吞
                return window[select_start:]
            return window[select_start : select_end + len("</select>")]
        return None
