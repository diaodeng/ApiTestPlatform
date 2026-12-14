"""ServiceNow 评论聚合文本解析工具单测：头部行拆条、类型归一化、降级与边界形态。"""
import unittest

from modules.ticket.util.ticket_snow_comment_text_util import (
    SnowParsedComment,
    normalize_journal_element,
    parse_comment_aggregate_text,
)


class NormalizeJournalElementTests(unittest.TestCase):
    """journal 类型归一化：别名映射、未知类型保守归 comments。"""

    def test_additional_comments_mapped(self):
        self.assertEqual(normalize_journal_element("Additional comments"), "comments")

    def test_work_notes_mapped(self):
        self.assertEqual(normalize_journal_element("Work notes"), "work_notes")

    def test_case_and_whitespace_insensitive(self):
        self.assertEqual(normalize_journal_element("  WORK NOTES  "), "work_notes")

    def test_unknown_falls_back_to_comments(self):
        """自定义 journal 类型保守归外部可见，防误标内部。"""
        self.assertEqual(normalize_journal_element("Some custom type"), "comments")
        self.assertEqual(normalize_journal_element(""), "comments")


class ParseCommentAggregateTextTests(unittest.TestCase):
    """聚合文本拆条：实测形态、多类型混合、降级与空文本边界。"""

    def test_parses_real_world_sample(self):
        """2026-12-14 SCTASK000000672796 实测聚合文本完整拆条。"""
        text = (
            "2026-12-09 12:39:23 - Romel Pagsibigan (Additional comments)\n"
            "Updated Region\n"
            "\n"
            "2026-12-08 17:49:57 - Ze Chen Quah (Additional comments)\n"
            "Attaching flat key images"
        )
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(len(entries), 2)
        first, second = entries
        self.assertEqual(first.created_on, "2026-12-09 12:39:23")
        self.assertEqual(first.author, "Romel Pagsibigan")
        self.assertEqual(first.element, "comments")
        self.assertEqual(first.content, "Updated Region")
        self.assertEqual(second.created_on, "2026-12-08 17:49:57")
        self.assertEqual(second.author, "Ze Chen Quah")
        self.assertEqual(second.content, "Attaching flat key images")
        # 每条都有独立内容哈希
        self.assertNotEqual(first.content_hash, second.content_hash)
        self.assertTrue(all(len(e.content_hash) == 64 for e in entries))

    def test_multiline_body_and_trailing_blank_lines(self):
        """多行正文完整保留；尾部空行不计入正文。"""
        text = (
            "2026-12-09 10:00:00 - Alice (Additional comments)\n"
            "Line one\n"
            "Line two\n"
            "\n"
            "\n"
        )
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].content, "Line one\nLine two")

    def test_work_notes_element_normalized(self):
        """Work notes 类型归一化为 work_notes。"""
        text = "2026-12-09 14:06:15 - RTA SUPPORT (Work notes)\nChecked the configuration."
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(entries[0].element, "work_notes")
        self.assertEqual(entries[0].raw_element, "Work notes")

    def test_body_line_looking_like_header_not_split(self):
        """正文首行恰好含时间戳但不符合头部行完整形态（缺类型括号）时不误拆。"""
        text = (
            "2026-12-09 10:00:00 - Alice (Additional comments)\n"
            "2026-12-08 09:00:00 - not a header line without brackets"
        )
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(len(entries), 1)
        self.assertIn("not a header line", entries[0].content)

    def test_author_with_brackets_greedy_match(self):
        """人名本身含括号时取行尾最后一对括号为类型。"""
        text = "2026-12-09 10:00:00 - Bob (Contractor) (Additional comments)\nhello"
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(entries[0].author, "Bob (Contractor)")
        self.assertEqual(entries[0].element, "comments")

    def test_no_header_falls_back_to_single_entry(self):
        """整块无头部行：降级单条保留全部原文（防解析缺陷丢数据）。"""
        text = "some plain content\nwithout any header"
        entries = parse_comment_aggregate_text(text)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertIsInstance(entry, SnowParsedComment)
        self.assertEqual(entry.created_on, "")
        self.assertEqual(entry.author, "")
        self.assertEqual(entry.element, "comments")
        self.assertEqual(entry.content, "some plain content\nwithout any header")

    def test_empty_and_blank_text_return_empty(self):
        """空串/纯空白/None 均返回空列表（本体字段空=无评论）。"""
        self.assertEqual(parse_comment_aggregate_text(""), [])
        self.assertEqual(parse_comment_aggregate_text("   \n  \n"), [])
        self.assertEqual(parse_comment_aggregate_text(None), [])


if __name__ == "__main__":
    unittest.main()
