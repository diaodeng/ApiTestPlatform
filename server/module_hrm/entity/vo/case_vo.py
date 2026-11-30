import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_serializer, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_form, as_query
from module_hrm.entity.vo.case_vo_detail_for_handle import TestCase
from module_hrm.entity.vo.common_vo import CommonDataModel, QueryModel
from module_hrm.entity.vo.push_vo import FeishuRobotModel
from module_hrm.enums.enums import AllowPushEnum, DataType, PushReminderEnum, RunTypeEnum, UrlContentEnum
from utils.common_util import CamelCaseUtil


class CaseModel(CommonDataModel):
    """
    主要用于输入入库前的序列化，其他的建议用CaseModelForApi
    用例信息表对应pydantic模型, 用于存数据库前转化数据
    """
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)

    case_id: int | str | None = None
    type: Optional[int] = None
    case_name: Optional[str] = None
    project_id: Optional[int] = None
    module_id: Optional[int] = None
    include: Optional[Any] = None
    request: Optional[Any] = None
    notes: Optional[str] = None
    desc2mind: Optional[str] = None
    sort: Optional[int] = None
    status: Optional[int] = None
    # create_by: Optional[str] = None
    # create_time: Optional[datetime] = None
    # update_by: Optional[str] = None
    # update_time: Optional[datetime] = None
    remark: Optional[str] = None

    @model_validator(mode="before")
    def convert_address(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        values = CamelCaseUtil.transform_result(values)
        request_data = values.get('request')
        if isinstance(request_data, str):
            values["request"] = TestCase(**json.loads(request_data))
        elif isinstance(request_data, dict):
            values["request"] = TestCase(**request_data)
        return values

    @field_serializer('request')
    def request_data(self, request: Any):
        if isinstance(request, str):
            return request
        elif isinstance(request, (dict, list)):
            return json.dumps(request, ensure_ascii=False)
        elif isinstance(request, TestCase):
            return request.model_dump_json(by_alias=True, exclude_unset=True)
        else:
            return request

    @field_serializer('include')
    def include_data(self, include: Any):
        if isinstance(include, str):
            return include
        elif isinstance(include, (dict, list)):
            return json.dumps(include, ensure_ascii=False)
        else:
            return include


class ForwardRulesForRunModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)
    match_type: Optional[int] = None  # module_hrm.enums.enums.ForwardRuleMatchTypeEnum
    origin_url: str | None = None
    replace_content: Optional[int] = UrlContentEnum.URL.value
    target_url: Optional[str] = None


class ForwardConfigModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)
    forward_rule_ids: Optional[list] = Field(default_factory=lambda: [])
    agent_code: Optional[str] = None
    forward_rules: list[ForwardRulesForRunModel] = Field(default_factory=lambda: [])
    agent_id: Optional[int] = None
    forward: bool = False


class ProjectDebugtalkInfoModel(BaseModel):
    module_names: list[str] = Field(default_factory=lambda: [])
    func_map: dict[str, Any] = Field(default_factory=lambda: {})
    module_instance: list[Any] = Field(default_factory=lambda: [])


class PushReminderModel(BaseModel):
    push: bool = Field(default_factory=lambda: False)
    reminder: int = Field(default_factory=lambda: PushReminderEnum.no_reminder.value)


class RunCasePushInfoModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel,
                              from_attributes=True,
                              arbitrary_types_allowed=True,
                              populate_by_name=True
                              )
    at_reminder_config: int = Field(default_factory=lambda: PushReminderEnum.no_reminder.value)
    push_ids: list[int|str] = Field(default_factory=lambda: [])
    allow_push: int = AllowPushEnum.not_push.value
    success: PushReminderModel = PushReminderModel()
    failed: PushReminderModel = PushReminderModel()


class CaseRunModel(BaseModel):
    """
    用于用例运行前的序列化
    """
    model_config = ConfigDict(alias_generator=to_camel,
                              from_attributes=True,
                              arbitrary_types_allowed=True,
                              populate_by_name=True
                              )
    user_name: Optional[str] = None
    ids: Optional[int | List | None] = None  # 执行的数据源的ID
    run_type: Optional[int] = RunTypeEnum.case.value  # 用例执行数据源，项目、模块、套件、用例
    run_model: Optional[int | None] = None  # 执行方式，1手动，2定时任务
    report_name: Optional[str] = None  # 测试报告名称
    report_id: Optional[int] = -1  # 测试报告名称
    run_id: Optional[str|int] = None  # 标识每次运行的唯一id
    is_async: Optional[bool] = False  # 本次执行同步或异步
    log_level: Optional[int] = logging.INFO  # 日志级别
    repeat_num: int = 1  # 用例重复执行次数
    env: int|None = None  # 环境id
    concurrent: int = 1  # 并发数(同时执行的用例数)
    run_by_sort: Optional[bool] = False
    step_timeout: float = 5.0  # 步骤默认兜底超时秒数：未启用步骤级超时的请求使用该值，防止无限等待
    case_data: Optional[CaseModel | dict | None] = None  # 用例数据
    runner: Any = None  # 用户ID
    dept_id: Optional[int|str] = None

    forward_config: Optional[ForwardConfigModel] = ForwardConfigModel()

    push: bool = False
    push_config: Optional[RunCasePushInfoModel] = RunCasePushInfoModel()
    feishu_robot: Optional[FeishuRobotModel] = FeishuRobotModel()

    global_vars: dict = Field(default_factory=lambda: {})
    project_debugtalk_set: dict[str | int, ProjectDebugtalkInfoModel] = Field(default_factory=lambda: {})  # 当前加载的所有debugtalk
    # http_client 为运行时注入的 httpx 客户端槽位（执行时赋值、请求结束后销毁），
    # 不属于请求/响应契约：用 PrivateAttr 声明避免进入字段与 OpenAPI Schema
    # （pydantic>=2.14 对任意类型字段生成 JSON Schema 会直接抛错，曾致 /openapi.json 500）
    _http_client: Optional[httpx.AsyncClient] = PrivateAttr(default=None)

    # semaphore 为运行时并发限制槽位（执行时赋值），不属于请求/响应契约：用 PrivateAttr 声明
    # （pydantic>=2.14 对任意类型字段生成 JSON Schema 会直接抛错，曾致 /openapi.json 500）
    _semaphore: Optional[asyncio.Semaphore] = PrivateAttr(default=None)


class CaseModuleProjectModel(BaseModel):
    """
    用例和用例和项目关联表对应pydantic模型
    """
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)

    case_id: Optional[int] = None
    module_id: Optional[int] = None
    project_id: Optional[int] = None


class CaseQueryModel(CaseModel):
    """
    用例管理不分页查询模型
    """
    begin_time: Optional[str] = None
    end_time: Optional[str] = None


class CaseQuery(CaseModel):
    """
    用例查询
    """
    module_id: Optional[int] = None
    project_id: Optional[int] = None


@as_query
@as_form
class CasePageQueryModel(QueryModel, CaseQueryModel):
    """
    用例管理分页查询模型
    """

    suite_id: Optional[int] = None
    data_type: Optional[int] = None


class AddCaseModel(CaseModel):
    """
    新增用例模型
    """
    type: Optional[str | int] = DataType.case.value


class DeleteCaseModel(BaseModel):
    """
    删除用例模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    case_ids: str
    update_by: Optional[str] = None
    update_time: Optional[datetime] = None
