# -*- coding: utf-8 -*-
"""工单人员筛选哨兵值（"none" = 人员为空）的 DAO 过滤条件单元测试。"""

import unittest

from sqlalchemy import True_

from modules.ticket.dao.ticket_dao import (
    PERSON_EMPTY_SENTINEL,
    Ticket,
    _person_id_filter,
    _split_person_filter_values,
)


class PersonFilterSentinelTests(unittest.TestCase):
    """验证人员筛选参数解析与过滤条件构造。"""

    def test_split_plain_ids(self):
        """普通 ID 列表解析：返回整数列表且无哨兵标记。"""
        ids, has_empty = _split_person_filter_values("4,7,4")
        self.assertEqual(ids, [4, 7])
        self.assertFalse(has_empty)

    def test_split_sentinel_only(self):
        """仅哨兵值：ID 列表为空且哨兵标记为真。"""
        ids, has_empty = _split_person_filter_values("none")
        self.assertEqual(ids, [])
        self.assertTrue(has_empty)

    def test_split_mixed(self):
        """哨兵值与 ID 混用（如 none,4）：两者都解析出来。"""
        ids, has_empty = _split_person_filter_values("none,4")
        self.assertEqual(ids, [4])
        self.assertTrue(has_empty)

    def test_split_case_insensitive(self):
        """哨兵值大小写不敏感。"""
        _ids, has_empty = _split_person_filter_values("NONE")
        self.assertTrue(has_empty)

    def test_split_empty_input(self):
        """空入参：无筛选。"""
        self.assertEqual(_split_person_filter_values(""), ([], False))
        self.assertEqual(_split_person_filter_values(None), ([], False))

    def test_filter_no_value_returns_true(self):
        """无筛选值时返回恒真条件。"""
        cond = _person_id_filter(Ticket.current_assignee_id, "")
        self.assertIn("true", str(cond).lower())

    def test_filter_ids_only_uses_in(self):
        """纯 ID 筛选生成 IN 条件，不含 IS NULL。"""
        cond = _person_id_filter(Ticket.current_assignee_id, "4")
        text = str(cond).lower()
        self.assertIn("in", text)
        self.assertNotIn("is null", text)

    def test_filter_sentinel_only_uses_is_null(self):
        """仅哨兵值生成 IS NULL 条件。"""
        cond = _person_id_filter(Ticket.internal_owner_id, PERSON_EMPTY_SENTINEL)
        text = str(cond).lower()
        self.assertIn("is null", text)
        self.assertNotIn(" in (", text)

    def test_filter_mixed_uses_or(self):
        """哨兵值+ID 混用生成 (IS NULL OR IN) 条件。"""
        cond = _person_id_filter(Ticket.first_line_assignee_id, "none,4")
        text = str(cond).lower()
        self.assertIn("is null", text)
        self.assertIn("in", text)

    def test_sentinel_constant(self):
        """哨兵值常量契约：前端传参与后端解析保持一致。"""
        self.assertEqual(PERSON_EMPTY_SENTINEL, "none")


if __name__ == "__main__":
    unittest.main()
