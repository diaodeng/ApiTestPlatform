"""门店配置行构建与去重键公共工具。

Excel 导入（ticket_log_pull_service.import_store_config_services）与大数据定时同步
（ticket_store_sync_service）共用的字段解析、实体构建和四元组去重键逻辑。
只做无副作用的纯转换，不触碰数据库和网络。
"""
from datetime import date, datetime
from datetime import time as dt_time
from typing import Any

from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig

# 门店配置导入模板表头（与 store_config 字段一一对应，顺序即模板列顺序）
STORE_IMPORT_HEADERS = [
    "集团编号",
    "商户编号",
    "区域编号",
    "机构编号",
    "机构名称",
    "SAP机构编号",
    "会员渠道编号",
    "上级机构编号",
    "权限树节点ID",
    "机构类型",
    "所属公司代码",
    "城市编号",
    "业态编号",
    "状态",
    "创建时间",
    "修改时间",
    "开业日期",
    "默认语言",
]

# 导入表头别名映射：字段名 -> 可识别的列名（含中文表头与驼峰/下划线英文）
STORE_IMPORT_HEADER_ALIASES: dict[str, list[str]] = {
    "group_no": ["集团编号", "group_no", "groupNo"],
    "vender_no": ["商户编号", "vender_no", "venderNo", "vendor_no", "vendorNo"],
    "region_no": ["区域编号", "region_no", "regionNo"],
    "org_no": ["机构编号", "org_no", "orgNo"],
    "org_name": ["机构名称", "org_name", "orgName"],
    "sap_org_no": ["SAP机构编号", "sap_org_no", "sapOrgNo"],
    "platform_no": ["会员渠道编号", "platform_no", "platformNo"],
    "parent_org_no": ["上级机构编号", "parent_org_no", "parentOrgNo"],
    "perm_node_id": ["权限树节点ID", "perm_node_id", "permNodeId"],
    "org_type": ["机构类型", "org_type", "orgType"],
    "company_no": ["所属公司代码", "company_no", "companyNo"],
    "city_no": ["城市编号", "city_no", "cityNo"],
    "biz_type_no": ["业态编号", "biz_type_no", "bizTypeNo"],
    "status": ["状态", "status"],
    "created": ["创建时间", "created"],
    "modifid": ["修改时间", "modifid"],
    "open_date": ["开业日期", "open_date", "openDate"],
    "language_desc": ["默认语言", "language_desc", "languageDesc"],
}

# upsert 时允许覆盖的字段（唯一键四元组之外的全部业务列）
STORE_SYNC_FIELDS = (
    "environment",
    "group_no",
    "vender_no",
    "region_no",
    "org_no",
    "org_name",
    "sap_org_no",
    "platform_no",
    "parent_org_no",
    "perm_node_id",
    "org_type",
    "company_no",
    "city_no",
    "biz_type_no",
    "status",
    "created",
    "modifid",
    "open_date",
    "language_desc",
)


def cell_text(value: Any) -> str:
    """
    将单元格值转为文本（None 转空串，日期转 ISO 格式，其余 strip）。
    :param value: 原始单元格值
    :return: 文本值
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    # lstrip('\ufeff')：清洗 Excel/CSV 导出时可能带入的 UTF-8 BOM。
    # BOM 不是空白字符，strip 去不掉；不清洗会导致表头匹配不上别名（如 '\ufeffvender_no'），
    # 整列静默丢弃且无任何失败提示（2026-10-20 生产事故根因）。
    return str(value).lstrip("\ufeff").strip()


def parse_datetime_value(value: Any) -> datetime | None:
    """
    解析日期时间值（支持 datetime 原生类型与常见文本格式）。
    :param value: 原始值
    :return: 解析结果，无法解析返回 None
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, dt_time.min)
    text = str(value).strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, pattern)
            if pattern == "%Y-%m-%d":
                return datetime.combine(parsed.date(), dt_time.min)
            return parsed
        except ValueError:
            continue
    return None


def parse_date_value(value: Any) -> date | None:
    """
    解析日期值（支持 date/datetime 原生类型与常见文本格式）。
    :param value: 原始值
    :return: 解析结果，无法解析返回 None
    """
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def parse_int_value(value: Any, default: int = 0) -> int:
    """
    解析整数值（容忍浮点文本，如 Excel 数值单元格读出的 4.0）。
    :param value: 原始值
    :param default: 失败时默认值
    :return: 整数
    """
    if value in (None, ""):
        return default
    try:
        return int(float(str(value).strip()))
    except Exception:
        return default


# 门店配置字符列长度上限（与 TicketLogPullStoreConfig 的 String(n) 定义一一对应）。
# 大数据同步/Excel 导入在构建实体前按此表预校验，超长行直接计为失败行：
# 否则超长数据会潜伏到批量提交 flush 阶段才抛 pymysql 1406 DataError，
# 导致整批回滚、会话进入 pending-rollback，后续所有操作都报堆栈级的 PendingRollbackError。
STORE_CONFIG_COLUMN_LENGTHS: dict[str, int] = {
    "environment": 50,
    "group_no": 30,
    "vender_no": 30,
    "region_no": 30,
    "org_no": 30,
    "org_name": 100,
    "sap_org_no": 30,
    "platform_no": 10,
    "parent_org_no": 30,
    "company_no": 20,
    "city_no": 10,
    "biz_type_no": 10,
    "language_desc": 50,
}

# 需要进入长度校验的字段中文名，用于失败原因可读化
_STORE_FIELD_LABELS: dict[str, str] = {
    "environment": "环境分组",
    "group_no": "集团编号",
    "vender_no": "商户编号",
    "region_no": "区域编号",
    "org_no": "机构编号",
    "org_name": "机构名称",
    "sap_org_no": "SAP机构编号",
    "platform_no": "会员渠道编号",
    "parent_org_no": "上级机构编号",
    "company_no": "所属公司代码",
    "city_no": "城市编号",
    "biz_type_no": "业态编号",
    "language_desc": "默认语言",
}


def validate_store_config_lengths(row: dict[str, Any]) -> None:
    """
    校验字段字典中字符列的长度是否超出本地表列上限，超长直接抛出带字段名和实际长度的错误。
    在构建实体前调用（Excel 导入与大数据同步共用），把数据库 1406 DataError 提前转为可读失败原因。
    :param row: 字段字典（键为 store_config 字段名）
    :raises ValueError: 任一字段超长时抛出，消息形如 "SAP机构编号(sap_org_no) 长度 49 超出上限 30"
    """
    for field, max_length in STORE_CONFIG_COLUMN_LENGTHS.items():
        value = row.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if len(text) > max_length:
            label = _STORE_FIELD_LABELS.get(field, field)
            raise ValueError(
                f"{label}({field}) 长度 {len(text)} 超出本地上限 {max_length}，"
                f"值示例：{text[:20]}"
            )


def build_store_config_entity(
    row: dict[str, Any], now: datetime, *, environment: str = ""
) -> TicketLogPullStoreConfig:
    """
    根据字段字典构建门店配置实体（导入行与大数据同步行共用）。
    构建前先做字符列长度预校验，超长行在进入会话前就报可读错误。
    :param row: 字段字典（键为 store_config 字段名）
    :param now: 当前时间，created/modifid 缺失时的兜底值
    :param environment: 环境分组 key，本次构建归属的环境
    :return: 门店配置实体
    """
    validate_store_config_lengths(row)
    return TicketLogPullStoreConfig(
        environment=str(environment or "").strip(),
        group_no=cell_text(row.get("group_no")),
        vender_no=cell_text(row.get("vender_no")),
        region_no=cell_text(row.get("region_no")),
        org_no=cell_text(row.get("org_no")) or None,
        org_name=cell_text(row.get("org_name")) or None,
        sap_org_no=cell_text(row.get("sap_org_no")) or None,
        platform_no=cell_text(row.get("platform_no")),
        parent_org_no=cell_text(row.get("parent_org_no")) or None,
        perm_node_id=parse_int_value(row.get("perm_node_id"), 0),
        org_type=parse_int_value(row.get("org_type"), 1),
        company_no=cell_text(row.get("company_no")),
        city_no=cell_text(row.get("city_no")),
        biz_type_no=cell_text(row.get("biz_type_no")) or "1",
        status=parse_int_value(row.get("status"), 1),
        created=parse_datetime_value(row.get("created")) or now,
        modifid=parse_datetime_value(row.get("modifid")) or now,
        open_date=parse_date_value(row.get("open_date")) or date(1900, 1, 1),
        language_desc=cell_text(row.get("language_desc")) or "zh_HK",
    )


def build_store_config_match_key(store: TicketLogPullStoreConfig) -> tuple[str, str, str, str]:
    """
    构建门店配置去重键。
    :param store: 门店配置实体
    :return: 去重键值元组（environment + vender_no + org_no + sap_org_no）
    """
    # 唯一键由 environment + vender_no + org_no + sap_org_no 共同组成，必须四者同时一致才认为重复。
    return (
        cell_text(getattr(store, "environment", "")),
        cell_text(getattr(store, "vender_no", "")),
        cell_text(getattr(store, "org_no", "")),
        cell_text(getattr(store, "sap_org_no", "")),
    )
