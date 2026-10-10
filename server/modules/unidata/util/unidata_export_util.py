"""Unidata 查询结果导出纯工具：Excel/CSV 文件字节构建。

只做无副作用的文件字节生成（不访问数据库、不发外部请求），供导出服务按格式路由调用。
"""
import csv
import io
import json
from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter

# 支持的导出格式 -> 文件扩展名
EXPORT_FORMAT_EXTENSIONS = {"xlsx": "xlsx", "csv": "csv"}
# CSV 使用带 BOM 的 UTF-8 编码，Excel 双击打开中文不乱码
_CSV_ENCODING = "utf-8-sig"
# 列宽估算采样行数与宽度上下限（中文等全角字符按 2 计）
_WIDTH_SAMPLE_ROWS = 200
_MIN_COLUMN_WIDTH = 8
_MAX_COLUMN_WIDTH = 60


def build_export_filename(export_format: str, now: datetime | None = None) -> str:
    """按导出格式生成带时间戳的下载文件名。

    :param export_format: 导出格式 xlsx / csv
    :param now: 时间戳来源，缺省取当前时间（测试可注入固定时间）
    :return: 形如「大数据查询结果_20260930_171500.xlsx」的文件名
    :raises ValueError: 格式不支持时抛出，由服务层转成业务提示
    """
    extension = EXPORT_FORMAT_EXTENSIONS.get(export_format)
    if not extension:
        raise ValueError(f"不支持的导出格式：'{export_format}'，仅支持 xlsx / csv")
    timestamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"大数据查询结果_{timestamp}.{extension}"


def _normalize_cell(value):
    """归一单元格值：None 转空串，对象/数组序列化为 JSON 字符串，口径与页面展示一致。"""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def _sanitize_excel_text(value: str) -> str:
    """剥离 Excel 不允许的控制字符（如 \\x00），避免 openpyxl 抛 IllegalCharacterError。"""
    return ILLEGAL_CHARACTERS_RE.sub("", value)


def build_csv_bytes(columns: list[str], rows: list[dict]) -> bytes:
    """构建带 BOM 的 CSV 文件字节，None/缺失键输出空串，逗号引号等由 csv 模块按需转义。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_normalize_cell(row.get(name)) for name in columns])
    return buffer.getvalue().encode(_CSV_ENCODING)


def _estimate_column_widths(columns: list[str], rows: list[dict]) -> list[int]:
    """按表头与前 N 行采样估算每列显示宽度，全角字符按 2 计，限制在上下限之间。"""
    widths: list[int] = []
    for name in columns:
        samples = [name] + [_normalize_cell(row.get(name)) for row in rows[:_WIDTH_SAMPLE_ROWS]]
        display_width = 0
        for sample in samples:
            text = _sanitize_excel_text(str(sample))
            display_width = max(display_width, sum(2 if ord(char) > 127 else 1 for char in text))
        widths.append(max(_MIN_COLUMN_WIDTH, min(_MAX_COLUMN_WIDTH, display_width + 2)))
    return widths


def build_xlsx_bytes(columns: list[str], rows: list[dict]) -> bytes:
    """构建 xlsx 文件字节：首行表头为字段名，数据按列名取值，None 输出空单元格。

    数值类型保留为数字单元格便于 Excel 内计算；字符串剥离非法控制字符防止写入失败。
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "查询结果"
    sheet.append([_sanitize_excel_text(str(name)) for name in columns])
    for row in rows:
        cells = []
        for name in columns:
            value = _normalize_cell(row.get(name))
            if isinstance(value, str):
                value = _sanitize_excel_text(value)
            cells.append(value)
        sheet.append(cells)
    for index, width in enumerate(_estimate_column_widths(columns, rows), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
