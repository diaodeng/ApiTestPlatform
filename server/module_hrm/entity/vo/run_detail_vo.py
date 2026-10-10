import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query
from module_hrm.entity.vo.case_vo_detail_for_run import TestCase
from module_hrm.entity.vo.common_vo import CommonDataModel, QueryModel
from module_hrm.enums.enums import CaseRunStatus
from utils.common_util import CamelCaseUtil


class RunDetailDelModel(BaseModel):
    """
    报告删除模型
    """
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)
    detail_ids: Optional[List[str | int]] = Field(default_factory=lambda: [])


class HrmRunListModel(CommonDataModel):
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)
    detail_id: Optional[int] = None
    run_id: Optional[int] = None
    report_id: Optional[int] = None
    run_name: Optional[str] = None
    run_type: Optional[int] = None
    run_start_time: Any = None
    run_end_time: Any = None
    run_duration: float = 0
    status: Optional[int] = CaseRunStatus.passed.value
    # id: int
    # create_by: Text | None = None
    # update_by: Text | None = None
    # create_time: Any = None
    # update_time: Any = None


@as_query
class RunDetailQueryModel(QueryModel, HrmRunListModel):
    """
    报告查询模型
    """
    run_id: Any = None
    run_type: Any = None
    report_id: Any = None
    run_name: str | None = None
    # 执行开始时间范围（YYYY-MM-DD，与通用 begin_time/end_time 同口径，DAO 按日闭区间过滤 run_start_time）
    detail_begin_time: Optional[str] = None
    detail_end_time: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def normalize_detail_time_range(cls, data):
        """
        归一化明细时间范围查询参数：兼容空字符串；detailId 兼容空字符串转 None。

        :param data: 原始查询参数
        :return: 归一化后的查询参数
        """
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        # detailId 为空字符串时置 None，避免被当成 0 参与查询
        detail_id = normalized.get('detailId')
        if isinstance(detail_id, str) and not detail_id.strip():
            normalized['detailId'] = None
        # 时间参数空字符串统一转 None，避免 strptime 报错
        for key in ('detailBeginTime', 'detailEndTime'):
            value = normalized.get(key)
            if isinstance(value, str) and not value.strip():
                normalized[key] = None
        return normalized


class HrmRunDetailModel(HrmRunListModel):
    """
    报告模型
    """
    run_detail: TestCase | str | None = None

    @model_validator(mode="before")
    def convert_address(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        values = CamelCaseUtil.transform_result(values)
        request_data = values.get('runDetail')
        if isinstance(request_data, str):
            values["runDetail"] = TestCase(**json.loads(request_data))
        elif isinstance(request_data, dict):
            values["runDetail"] = TestCase(**request_data)
        return values
