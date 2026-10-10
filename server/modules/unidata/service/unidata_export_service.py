"""大数据查询结果导出服务：格式路由与文件生成编排。

只负责把页面当前已加载的查询结果转成下载文件（xlsx/csv），不重复执行 SQL；
文件字节生成是无副作用的纯工具逻辑，下沉到 util/unidata_export_util.py。
"""
from modules.unidata.entity.vo.unidata_vo import UnidataExportRequestModel
from modules.unidata.util.unidata_export_util import build_csv_bytes, build_export_filename, build_xlsx_bytes
from utils.log_util import logger


class UnidataExportService:
    """大数据查询结果导出入口。"""

    @classmethod
    def export_result(cls, model: UnidataExportRequestModel) -> tuple[str, bytes]:
        """按格式生成导出文件，返回 (文件名, 文件字节)。

        :param model: 导出请求（格式 + 结果列 + 数据行）
        :return: (下载文件名, 文件字节)
        :raises ValueError: 格式不支持或当前结果没有可导出的列
        """
        if not model.columns:
            raise ValueError("当前查询结果没有可导出的列")
        # 格式校验在 util 的文件名构建中统一完成，非法格式抛 ValueError 由控制器转业务提示
        filename = build_export_filename(model.format)
        column_names = [column.name for column in model.columns]
        if model.format == "xlsx":
            payload = build_xlsx_bytes(column_names, model.rows)
        else:
            payload = build_csv_bytes(column_names, model.rows)
        logger.info(
            f"大数据查询结果导出完成: format={model.format} columns={len(column_names)} "
            f"rows={len(model.rows)} filename={filename}"
        )
        return filename, payload
