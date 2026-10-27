"""上传文件单元格占位符插值渲染。

upload_file 步骤可配置 `interpolateContent: true`，执行时把受控文件复制为
临时副本并对其中的 `${var}` / `{{var}}` 占位符按运行时变量插值，注入页面的是
渲染后的副本，受控原件与资源 manifest 的 SHA-256 完全不受影响。

支持两种文件类型：
- .xlsx：openpyxl 全工作簿逐单元格插值（仅字符串单元格，公式与数字不动）；
- .csv：按 UTF-8 文本整文件替换后写回（保留原始换行风格由 csv 模块处理）。

其他扩展名配置了插值时直接报错，避免用户误以为替换生效。
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from loguru import logger


class UploadContentRenderError(RuntimeError):
    """上传文件内容插值失败，消息只含文件名等标识，不含本地绝对路径。"""

# 占位符语法与步骤参数插值保持一致：${var} 与 {{var}}
_INTERP_PATTERN = re.compile(r"\$\{([a-zA-Z0-9_.-]+)\}|\{\{([a-zA-Z0-9_.-]+)\}\}")

# 支持插值的文件扩展名（小写含点）
SUPPORTED_UPLOAD_INTERP_SUFFIXES = {".xlsx", ".csv"}


def _interpolate_text(text: str, variables: dict[str, Any]) -> str:
    """对单个字符串做占位符替换，未登记变量保留原文（与步骤参数插值口径一致）。"""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1) or match.group(2) or ""
        if key in variables:
            value = variables.get(key)
            return "" if value is None else str(value)
        return match.group(0)

    return _INTERP_PATTERN.sub(_replace, text)


def render_upload_file_content(
    source: Path,
    target: Path,
    variables: dict[str, Any],
    *,
    type_name: str | None = None,
) -> Path:
    """把受控文件按占位符插值渲染到 target 路径，返回渲染后的路径。

    :param source: 受控原件路径（只读，绝不修改）。
    :param target: 临时副本输出路径（应已位于 qtr-upload- 临时目录内）。
    :param variables: 运行时变量字典（任务/版本/运行级合并结果）。
    :param type_name: 插值类型判断用的文件名。manifest 落盘文件名是资源 ID
        （无扩展名），真实扩展名在 original_file_name 上；调用方传注入文件名
        时按它判断类型，未传则回退 source.name。
    :raises UploadContentRenderError: 扩展名不支持或渲染失败时抛出，
        消息只含文件名不含本地绝对路径。
    """
    # 类型判断基准：优先注入文件名（含真实扩展名），回退受控路径名
    type_source_name = str(type_name or "").strip() or source.name
    suffix = Path(type_source_name).suffix.lower()
    if suffix not in SUPPORTED_UPLOAD_INTERP_SUFFIXES:
        raise UploadContentRenderError(
            f"文件 {type_source_name} 不支持内容插值，仅支持 {'、'.join(sorted(SUPPORTED_UPLOAD_INTERP_SUFFIXES))}"
        )
    try:
        if suffix == ".xlsx":
            _render_xlsx(source, target, variables)
        else:
            _render_csv(source, target, variables)
    except UploadContentRenderError:
        raise
    except Exception as error:
        # 渲染失败统一收敛为上传解析错误，避免把内部异常细节暴露到运行记录
        logger.error(f"上传文件内容插值失败: file={type_source_name}, error={error}")
        raise UploadContentRenderError(f"文件 {type_source_name} 内容插值失败，请检查文件格式与占位符") from None
    return target


def _render_xlsx(source: Path, target: Path, variables: dict[str, Any]) -> None:
    """xlsx 全工作簿逐单元格插值：只处理字符串单元格，数字/公式/样式保持原样。

    openpyxl 按文件扩展名做入口校验（不看内容），而 manifest 落盘资源名是
    资源 ID（无扩展名），直接 load_workbook 会被拒；先把字节复制到带 .xlsx
    扩展名的临时输入文件再打开，内容零改动。
    """
    from shutil import copyfile
    from tempfile import TemporaryDirectory

    from openpyxl import load_workbook

    with TemporaryDirectory(prefix="qtr-xlsx-in-") as input_dir:
        input_path = Path(input_dir) / f"input{source.suffix.lower() or '.xlsx'}"
        if source.suffix.lower() != input_path.suffix:
            # 受控路径无 .xlsx 扩展名时经带扩展名的副本打开；已带扩展名则直读
            copyfile(source, input_path)
            workbook = load_workbook(input_path)
        else:
            workbook = load_workbook(source)
        replaced = 0
        for worksheet in workbook.worksheets:
            for row in worksheet.iter_rows():
                for cell in row:
                    # 只处理纯字符串单元格；公式以 "=" 开头同样按字符串插值会破坏公式，
                    # 因此跳过公式与其它类型（int/float/datetime/None）
                    if isinstance(cell.value, str) and not cell.value.startswith("="):
                        new_value = _interpolate_text(cell.value, variables)
                        if new_value != cell.value:
                            cell.value = new_value
                            replaced += 1
        workbook.save(target)
    logger.info(f"xlsx 内容插值完成: file={source.name}, replaced_cells={replaced}")


def _render_csv(source: Path, target: Path, variables: dict[str, Any]) -> None:
    """csv 整文件按文本替换后写回，编码尝试 UTF-8 与 GBK（Windows 常见导出编码）。"""
    raw = source.read_bytes()
    text: str | None = None
    used_encoding = ""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
            used_encoding = encoding
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise UploadContentRenderError(f"文件 {source.name} 不是有效的文本内容，无法插值")
    rendered = _interpolate_text(text, variables)
    # 统一用 utf-8-sig 写出：Excel 打开带 BOM 的 UTF-8 不乱码，读取方也兼容无 BOM
    target.write_text(rendered, encoding="utf-8-sig", newline="")
    logger.info(f"csv 内容插值完成: file={source.name}, encoding={used_encoding}")


def collect_placeholders(source: Path) -> list[str]:
    """收集文件中出现的全部占位符变量名（去重保序），诊断与提示用。

    xlsx 分支与 _render_xlsx 同理：openpyxl 按扩展名做入口校验，manifest
    落盘资源名（资源 ID，无扩展名）需先复制为带扩展名的临时文件再打开。
    """
    suffix = source.suffix.lower()
    names: list[str] = []
    try:
        if suffix == ".xlsx":
            from shutil import copyfile
            from tempfile import TemporaryDirectory

            from openpyxl import load_workbook

            with TemporaryDirectory(prefix="qtr-xlsx-in-") as input_dir:
                input_path = Path(input_dir) / "input.xlsx"
                copyfile(source, input_path)
                workbook = load_workbook(input_path, read_only=True)
                for worksheet in workbook.worksheets:
                    for row in worksheet.iter_rows():
                        for cell in row:
                            if isinstance(cell.value, str) and not cell.value.startswith("="):
                                for match in _INTERP_PATTERN.finditer(cell.value):
                                    name = match.group(1) or match.group(2) or ""
                                    if name and name not in names:
                                        names.append(name)
        elif suffix == ".csv":
            text = source.read_text(encoding="utf-8-sig", errors="ignore")
            for match in _INTERP_PATTERN.finditer(text):
                name = match.group(1) or match.group(2) or ""
                if name and name not in names:
                    names.append(name)
    except Exception as error:
        logger.warning(f"收集上传文件占位符失败（忽略）: file={source.name}, error={error}")
    return names
