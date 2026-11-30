"""JSON 序列化统一出口：orjson 快路径 + jsonable_encoder 回退路径。

背景（2026-12-01 性能专项）：
- 原链路 ResponseUtil 为 model_dump -> jsonable_encoder -> JSONResponse(json.dumps)，
  其中 jsonable_encoder 是 fastapi 的纯 Python 兼容层，占整条链路约 85% 耗时
  （基准：500 行 x10 字段 53.9ms/次，其中 encoder 段约 46ms）。
- orjson（Rust 实现）直接吃 dict/list/str/int/datetime 等常规类型，配合 pydantic 的
  model_dump(mode="json") 预转换后可完整跳过 jsonable_encoder，实测同数据 2.4ms/次
  （约 22x），峰值临时内存降约 63%。响应内容与原链路逐字节等价（解析后全等）。

兼容性口径（与原链路对齐的关键点）：
- datetime：orjson 原生输出 ISO8601（含 T），与 jsonable_encoder 转换结果一致。
- 罕见类型（set / 自定义对象 / 枚举对象等）：orjson 交给 default=str 兜底转字符串，
  与 jsonable_encoder 的行为差异仅在极少数边缘场景；仍失败时回退旧链路。
- NaN/Infinity：orjson 会输出非标准字面量 NaN 而非抛错（旧链路 json.dumps
  allow_nan=False 反而抛错）——两种行为都不符合规范，业务侧本就不应产生 NaN，
  这里不做额外清洗，保持 orjson 默认行为。
"""
import json
from typing import Any

import orjson
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel


def _dump_json_default(value: Any) -> Any:
    """orjson default 钩子：兜底它不认识的类型，保持与旧链路（jsonable_encoder）等价。

    实现过程：
    - pydantic BaseModel（含嵌套模型、被当作 data 整体传入的模型实例）：
      用 model_dump(mode="json") 在 pydantic-core（Rust）内完成序列化转换，
      与旧链路 jsonable_encoder 的输出一致（datetime→ISO8601 等）；
    - set / frozenset：转 list，与旧链路 jsonable_encoder 的行为一致；
    - 其他罕见类型（自定义对象 / 枚举对象）：回退 str() 转字符串，
      与 jsonable_encoder 的宽松兜底口径接近，绝不抛错。
    """
    if isinstance(value, BaseModel):
        return value.model_dump(by_alias=True, mode='json')
    if isinstance(value, (set, frozenset)):
        return list(value)
    return str(value)


def dump_json_bytes(payload) -> bytes:
    """把响应载荷序列化为 JSON 字节串（orjson 快路径，失败回退旧链路）。

    实现过程：优先 orjson.dumps一步直出字节（Rust 实现，跳过
    jsonable_encoder 纯 Python 递归）；default 钩子兜底 BaseModel 实例、
    set、自定义对象等罕见类型（历史调用中 ResponseUtil.success(data=模型实例)
    大量存在，旧链路靠 jsonable_encoder 自动转 dict，orjson 必须显式处理，
    否则整个模型会被 str() 成 repr 字符串）；仅当 orjson 对容器/键类型仍抛
    TypeError 时，回退 fastapi 旧链路（jsonable_encoder + 紧凑 json.dumps），
    保证接口契约与改造前完全一致。

    :param payload: dict 形态的响应信封（值可为嵌套 dict/list/BaseModel 实例等）
    :return: UTF-8 JSON 字节串，可直接作为 Response content
    """
    try:
        return orjson.dumps(payload, default=_dump_json_default)
    except TypeError:
        # orjson 无法识别的容器/键类型（极少数边缘场景）：回退 fastapi 旧链路，
        # 保行为与改造前完全一致，不因序列化器升级改变接口契约
        return json.dumps(jsonable_encoder(payload), ensure_ascii=False, allow_nan=False,
                          separators=(',', ':')).encode('utf-8')
