"""CaseRunModel.ids 单值归一化测试：裸 int/数字串归一为单元素列表，数组/null 形态零变化。"""

import pytest
from pydantic import ValidationError

from module_hrm.entity.vo.case_vo import CaseRunModel


def test_ids_bare_int_normalized_to_list():
    """程序化调用方传裸数字（本次线上炸点）应归一为单元素列表。"""
    model = CaseRunModel(**{"ids": 1845586631248896, "runType": 1})
    assert model.ids == [1845586631248896]


def test_ids_numeric_string_normalized_to_list():
    """纯数字字符串按单值归一（含负数形态）。"""
    model = CaseRunModel(**{"ids": "2078862420134912"})
    assert model.ids == [2078862420134912]
    model_negative = CaseRunModel(**{"ids": "-1"})
    assert model_negative.ids == [-1]


def test_ids_list_unchanged_and_camel_alias_kept():
    """Web 前端数组形态与驼峰别名链路零变化。"""
    model = CaseRunModel(**{"ids": [1, 2, 3], "runType": 1})
    assert model.ids == [1, 2, 3]
    model_task = CaseRunModel(**{"ids": [1791140478180352], "runType": 1})
    assert model_task.ids == [1791140478180352]


def test_ids_none_and_missing_unchanged():
    """null 与缺省保持 None，不误造空列表（下游以真值判断兜底）。"""
    assert CaseRunModel(**{"ids": None}).ids is None
    assert CaseRunModel().ids is None


def test_ids_empty_list_unchanged():
    """空列表保持原样，交给既有"请选择要执行的数据"校验链路提示。"""
    assert CaseRunModel(**{"ids": []}).ids == []


def test_ids_non_numeric_string_rejected():
    """非数字字符串不静默拆分/转换，维持参数校验报错语义。"""
    with pytest.raises(ValidationError):
        CaseRunModel(**{"ids": "abc"})


def test_ids_bool_rejected():
    """布尔值是 int 子类，不得误包成 [True]（防类型误判）。"""
    with pytest.raises(ValidationError):
        CaseRunModel(**{"ids": True})
