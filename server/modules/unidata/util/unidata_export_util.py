"""Unidata 查询结果/批量导出纯工具：文件字节构建、批次 SQL 与安全文件名。

只放无数据库、无网络和无副作用的转换能力，供导出服务按职责调用。
"""
import csv
import io
import json
import re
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


_INVALID_BATCH_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')


def build_batch_export_download_filename(task_name: str, task_id: int, create_time: datetime | None = None) -> str:
    """生成包含自定义名称的安全批量导出 ZIP 文件名。

    路径分隔符、控制字符及 Windows 文件名禁用字符统一替换，避免用户自定义名称影响下载路径。
    """
    safe_name = _INVALID_BATCH_FILENAME_CHARS.sub("_", str(task_name or "").strip()).strip(" .")
    if not safe_name:
        safe_name = "大数据导出"
    timestamp = create_time.strftime("%Y%m%d_%H%M%S") if create_time else "NA"
    return f"{safe_name}_{task_id}_{timestamp}.zip"


def normalize_export_cell(value):
    """归一单元格值：None 转空串，对象/数组序列化为 JSON 字符串，口径与页面展示一致。

    公开命名：批量导出执行协程（分批写 CSV 分片）与本文件的字节构建共用。
    """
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
        writer.writerow([normalize_export_cell(row.get(name)) for name in columns])
    return buffer.getvalue().encode(_CSV_ENCODING)


def strip_trailing_semicolon(sql: str) -> str:
    """去掉 SQL 收尾分号（包装子查询时不允许分号结尾）。"""
    stripped = sql.strip()
    while stripped.endswith(";"):
        stripped = stripped[:-1].rstrip()
    return stripped


def build_count_sql(sql: str) -> str:
    """构建总行数统计 SQL：包装原 SQL 做 COUNT（本身也是一次 Spark 作业）。"""
    return f"SELECT COUNT(*) AS cnt FROM ({strip_trailing_semicolon(sql)}) t_count"


def build_first_batch_sql(sql: str, limit: int = 1) -> str:
    """构建首批取列的探针 SQL（LIMIT 1 只为拿列清单，不做真实数据批）。"""
    return f"SELECT * FROM ({strip_trailing_semicolon(sql)}) t_batch LIMIT {limit}"


def build_paged_batch_sql(sql: str, columns: list[str], offset: int, limit: int) -> str:
    """构建第 k 批分页 SQL（UAT 引擎不支持 OFFSET，探针已验证的 ROW_NUMBER 形态）。

    排序列优先用 `_unidata_id`（Unidata 同步表全局唯一列，单列排序代价小）；
    不存在时退化为全列 ORDER BY（跨批确定性：完全相同的重复行可互换，不影响数据完整性）。
    外层投影显式列出列清单（反引号包裹），避免行号列 __rn 混入导出结果。
    """
    if not columns:
        raise ValueError("分页构建缺少列清单（应先执行首批取列）")
    quoted_projection = ", ".join(f"`{name}`" for name in columns)
    order_by = "`_unidata_id`" if "_unidata_id" in columns else quoted_projection
    start = offset + 1
    end = offset + limit
    return (
        f"SELECT {quoted_projection} FROM ("
        f"SELECT t.*, ROW_NUMBER() OVER (ORDER BY {order_by}) AS __rn "
        f"FROM ({strip_trailing_semicolon(sql)}) t"
        f") numbered WHERE __rn BETWEEN {start} AND {end}"
    )


def _estimate_column_widths(columns: list[str], rows: list[dict]) -> list[int]:
    """按表头与前 N 行采样估算每列显示宽度，全角字符按 2 计，限制在上下限之间。"""
    widths: list[int] = []
    for name in columns:
        samples = [name] + [normalize_export_cell(row.get(name)) for row in rows[:_WIDTH_SAMPLE_ROWS]]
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
            value = normalize_export_cell(row.get(name))
            if isinstance(value, str):
                value = _sanitize_excel_text(value)
            cells.append(value)
        sheet.append(cells)
    for index, width in enumerate(_estimate_column_widths(columns, rows), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
