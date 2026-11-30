from datetime import datetime
from typing import Any

from fastapi import status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from utils.json_serialize_util import dump_json_bytes


class ResponseUtil:
    """
    响应工具类：统一组装 code/msg/data 信封并以 orjson 快路径序列化（见 json_serialize_util）。
    """

    @classmethod
    def _build_response(cls, result: dict) -> Response:
        """组装段公共出口：补 success/time 时间戳并序列化为 JSON 响应。

        实现过程：datetime.now() 由 orjson 原生序列化为 ISO8601（与旧链路
        jsonable_encoder 转换结果一致）；序列化统一走 dump_json_bytes
        （orjson 快路径 + 旧链路回退），不再逐处调用 jsonable_encoder。

        :param result: 已组装好 code/msg/业务字段的信封 dict
        :return: FastAPI Response（HTTP 200，平台契约统一 200 + 业务 code）
        """
        result.update({'success': True if result['code'] == 200 else False, 'time': datetime.now()})
        return Response(
            status_code=status.HTTP_200_OK,
            content=dump_json_bytes(result),
            media_type='application/json',
        )

    @classmethod
    def _merge_payload(cls, result: dict, data: Any | None, rows: Any | None,
                       dict_content: dict | None, model_content: BaseModel | None) -> dict:
        """合并可选载荷段：data/rows/自定义 dict/Pydantic 模型（camelCase 别名导出）。

        :param result: 信封 dict（就地更新）
        :param data: 可选，响应 data 字段
        :param rows: 可选，响应 rows 字段
        :param dict_content: 可选，并入信封的自定义键值
        :param model_content: 可选，Pydantic 模型，按别名导出后并入信封
        :return: 更新后的信封 dict
        """
        if data is not None:
            result['data'] = data
        if rows is not None:
            result['rows'] = rows
        if dict_content is not None:
            result.update(dict_content)
        if model_content is not None:
            # mode="json" 让 pydantic-core 在 Rust 层完成 datetime 等类型转换，
            # 供 orjson 直接消费（跳过 jsonable_encoder 的纯 Python 递归）
            result.update(model_content.model_dump(by_alias=True, mode='json'))
        return result

    @classmethod
    def success(cls, msg: str = '操作成功', data: Any | None = None, rows: Any | None = None,
                dict_content: dict | None = None, model_content: BaseModel | None = None) -> Response:
        """
        成功响应方法
        :param msg: 可选，自定义成功响应信息
        :param data: 可选，成功响应结果中属性为data的值
        :param rows: 可选，成功响应结果中属性为rows的值
        :param dict_content: 可选，dict类型，成功响应结果中自定义属性的值
        :param model_content: 可选，BaseModel类型，成功响应结果中自定义属性的值
        :return: 成功响应结果
        """
        result = cls._merge_payload({'code': 200, 'msg': msg}, data, rows, dict_content, model_content)
        return cls._build_response(result)

    @classmethod
    def failure(cls, msg: str = '操作失败', data: Any | None = None, rows: Any | None = None,
                dict_content: dict | None = None, model_content: BaseModel | None = None) -> Response:
        """
        失败响应方法
        :param msg: 可选，自定义失败响应信息
        :param data: 可选，失败响应结果中属性为data的值
        :param rows: 可选，失败响应结果中属性为rows的值
        :param dict_content: 可选，dict类型，失败响应结果中自定义属性的值
        :param model_content: 可选，BaseModel类型，失败响应结果中自定义属性的值
        :return: 失败响应结果
        """
        result = cls._merge_payload({'code': 601, 'msg': msg}, data, rows, dict_content, model_content)
        return cls._build_response(result)

    @classmethod
    def unauthorized(cls,
                     msg: str = '登录信息已过期，访问系统资源失败',
                     data: Any | None = None,
                     rows: Any | None = None,
                     dict_content: dict | None = None,
                     model_content: BaseModel | None = None) -> Response:
        """
        未认证响应方法
        :param msg: 可选，自定义未认证响应信息
        :param data: 可选，未认证响应结果中属性为data的值
        :param rows: 可选，未认证响应结果中属性为rows的值
        :param dict_content: 可选，dict类型，未认证响应结果中自定义属性的值
        :param model_content: 可选，BaseModel类型，未认证响应结果中自定义属性的值
        :return: 未认证响应结果
        """
        result = cls._merge_payload({'code': 401, 'msg': msg}, data, rows, dict_content, model_content)
        return cls._build_response(result)

    @classmethod
    def forbidden(cls, msg: str = '该用户无此接口权限', data: Any | None = None, rows: Any | None = None,
                  dict_content: dict | None = None, model_content: BaseModel | None = None) -> Response:
        """
        未认证响应方法
        :param msg: 可选，自定义未认证响应信息
        :param data: 可选，未认证响应结果中属性为data的值
        :param rows: 可选，未认证响应结果中属性为rows的值
        :param dict_content: 可选，dict类型，未认证响应结果中自定义属性的值
        :param model_content: 可选，BaseModel类型，未认证响应结果中自定义属性的值
        :return: 未认证响应结果
        """
        result = cls._merge_payload({'code': 403, 'msg': msg}, data, rows, dict_content, model_content)
        return cls._build_response(result)

    @classmethod
    def error(cls, msg: str = '接口异常', data: Any | None = None, rows: Any | None = None,
              dict_content: dict | None = None, model_content: BaseModel | None = None) -> Response:
        """
        错误响应方法
        :param msg: 可选，自定义错误响应信息
        :param data: 可选，错误响应结果中属性为data的值
        :param rows: 可选，错误响应结果中属性为rows的值
        :param dict_content: 可选，dict类型，错误响应结果中自定义属性的值
        :param model_content: 可选，BaseModel类型，错误响应结果中自定义属性的值
        :return: 错误响应结果
        """
        result = cls._merge_payload({'code': 500, 'msg': msg}, data, rows, dict_content, model_content)
        return cls._build_response(result)

    @classmethod
    def streaming(cls, *, data: Any = None):
        """
        流式响应方法
        :param data: 流式传输的内容
        :return: 流式响应结果
        """
        return StreamingResponse(
            status_code=status.HTTP_200_OK,
            content=data
        )
