from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_form, as_query


class OperLogModel(BaseModel):
    """
    操作日志表对应pydantic模型
    """
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)

    oper_id: Optional[int] = None
    title: Optional[str] = None
    business_type: Optional[int] = None
    method: Optional[str] = None
    request_method: Optional[str] = None
    operator_type: Optional[int] = None
    oper_name: Optional[str] = None
    dept_name: Optional[str] = None
    oper_url: Optional[str] = None
    oper_ip: Optional[str] = None
    oper_location: Optional[str] = None
    oper_param: Optional[str] = None
    json_result: Optional[str] = None
    status: Optional[int] = None
    error_msg: Optional[str] = None
    oper_time: Optional[datetime] = None
    cost_time: Optional[int] = None

    @field_validator("oper_param", "json_result", "error_msg", mode="before")
    @classmethod
    def _truncate_oversize_text(cls, value):
        """超长文本按列宽截断，避免大响应接口的审计日志整条 insert 失败。

        sys_oper_log 的 oper_param/json_result/error_msg 均为 varchar(2000)；
        回放、运行详情等接口的响应 JSON 远超列宽，未截断时 insert 报错且
        被 service 层 except 吞掉，这些接口会永远没有审计日志。中文按
        UTF-8 3 字节估算，600 字符可安全落在 2000 字节内。
        """
        if isinstance(value, str) and len(value) > 600:
            return value[:600] + "…(截断)"
        return value


class LogininforModel(BaseModel):
    """
    登录日志表对应pydantic模型
    """
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True)

    info_id: Optional[int] = None
    user_name: Optional[str] = None
    ipaddr: Optional[str] = None
    login_location: Optional[str] = None
    browser: Optional[str] = None
    os: Optional[str] = None
    status: Optional[str] = None
    msg: Optional[str] = None
    login_time: Optional[datetime] = None


class OperLogQueryModel(OperLogModel):
    """
    操作日志管理不分页查询模型
    """
    order_by_column: Optional[str] = None
    is_asc: Optional[str] = None
    begin_time: Optional[str] = None
    end_time: Optional[str] = None


@as_query
@as_form
class OperLogPageQueryModel(OperLogQueryModel):
    """
    操作日志管理分页查询模型
    """
    page_num: int = 1
    page_size: int = 10


class DeleteOperLogModel(BaseModel):
    """
    删除操作日志模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    oper_ids: str


class LoginLogQueryModel(LogininforModel):
    """
    登录日志管理不分页查询模型
    """
    order_by_column: Optional[str] = None
    is_asc: Optional[str] = None
    begin_time: Optional[str] = None
    end_time: Optional[str] = None



@as_query
@as_form
class LoginLogPageQueryModel(LoginLogQueryModel):
    """
    登录日志管理分页查询模型
    """
    page_num: int = 1
    page_size: int = 10


class DeleteLoginLogModel(BaseModel):
    """
    删除登录日志模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    info_ids: str


class UnlockUser(BaseModel):
    """
    解锁用户模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    user_name: str

@as_query
@as_form
class QueryLoggerModel(BaseModel):
    """
    查询日志模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    logger_name: Optional[str] = None
    level: Optional[str] = None


class SetLoggerLevelModel(BaseModel):
    """
    设置日志级别模型
    """
    model_config = ConfigDict(alias_generator=to_camel)

    logger_name: list[str]
    level: str
