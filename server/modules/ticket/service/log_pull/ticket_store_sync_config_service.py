"""门店大数据同步配置服务：sys_config 键 ticket.logPull.storeSync 的读取、校验与懒初始化。

配置格式（参数设置页面维护，值本身不含任何密钥；凭证明文由统一凭证绑定承载）：
{
    "targets": [
        {
            "name": "生产门店同步",
            "sourceCode": "prod",
            "environment": "prod",
            "sql": "SELECT org_no, org_name, ... FROM dw.dim_store",
            "columnMapping": {"org_no": "org_no", "orgName": "org_name", ...},
            "maxRows": 10000,
            "timeoutSeconds": 300,
            "engine": "kyuubi",
            "removeMissing": false,
            "enabled": true,
            "remark": "生产门店维表全量同步"
        }
    ]
}

每个 target 描述一条"数据源 -> 环境"的同步链路：
- sourceCode 引用 unidata.query.sources 中已配置的数据源编码；
- environment 是本系统 ticket_log_pull_store_config.environment 的写入值；
- columnMapping 把 SQL 结果列名映射为 store_config 字段名（org_no/org_name/sap_org_no/...），
  未映射的列丢弃；org_no 与 sap_org_no 至少映射其一，否则该行无法落入唯一键。
"""
import json
import time
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.dao.config_dao import ConfigDao
from module_admin.entity.do.config_do import SysConfig
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.util.unidata_sql_guard import ensure_single_readonly_statement
from utils.log_util import logger

# 系统参数键：门店大数据同步配置
STORE_SYNC_CONFIG_KEY = "ticket.logPull.storeSync"

# 列映射允许写入 store_config 的目标字段白名单（唯一键四元组之外的业务列+键列）
STORE_SYNC_MAPPABLE_FIELDS = (
    "vender_no",
    "org_no",
    "org_name",
    "sap_org_no",
    "group_no",
    "region_no",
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

# 单条链路单次查询允许的最大行数（与 unidata 查询上限一致）
STORE_SYNC_MAX_ROWS_LIMIT = 10000

# 单条链路允许的查询超时上限（与 unidata 查询上限一致）
STORE_SYNC_TIMEOUT_LIMIT = 600

# 配置页"测试查询"的超时秒数（预览应快速失败）
_PREVIEW_TIMEOUT_SECONDS = 120


class StoreSyncTargetModel:
    """单条同步链路的运行时模型（从配置 JSON 解析并完成默认值归一）。"""

    def __init__(self, raw: dict):
        self.name: str = str(raw.get("name") or "").strip()
        self.source_code: str = str(raw.get("sourceCode") or raw.get("source_code") or "").strip()
        self.environment: str = str(raw.get("environment") or "").strip()
        self.sql: str = str(raw.get("sql") or "").strip()
        self.column_mapping: dict[str, str] = self._normalize_column_mapping(raw.get("columnMapping"))
        self.max_rows: int = self._normalize_int(raw.get("maxRows"), 10000, STORE_SYNC_MAX_ROWS_LIMIT)
        self.timeout_seconds: int = self._normalize_int(raw.get("timeoutSeconds"), 300, STORE_SYNC_TIMEOUT_LIMIT)
        self.engine: str = str(raw.get("engine") or "").strip()
        self.remove_missing: bool = bool(raw.get("removeMissing"))
        self.enabled: bool = raw.get("enabled", True)
        self.remark: str = str(raw.get("remark") or "").strip()

    @staticmethod
    def _normalize_column_mapping(raw: object) -> dict[str, str]:
        """
        归一列映射：仅保留白名单目标字段，过滤空键空值与非法映射。
        :param raw: 原始映射（dict，键为 SQL 结果列名，值为 store_config 字段名）
        :return: 归一后的映射
        """
        if not isinstance(raw, dict):
            return {}
        result: dict[str, str] = {}
        for column, field in raw.items():
            column_name = str(column or "").strip()
            field_name = str(field or "").strip()
            if not column_name or field_name not in STORE_SYNC_MAPPABLE_FIELDS:
                continue
            result[column_name] = field_name
        return result

    @staticmethod
    def _normalize_int(raw: object, default: int, limit: int) -> int:
        """
        归一整型配置：非数字或非正数回退默认值，超出上限收敛到上限。
        :param raw: 原始值
        :param default: 缺省值
        :param limit: 上限
        :return: 归一后的整数
        """
        try:
            value = int(raw) if raw not in (None, "") else default
        except (TypeError, ValueError):
            value = default
        if value <= 0:
            value = default
        return min(value, limit)

    @property
    def valid(self) -> bool:
        """链路配置是否满足最小可执行条件（四要素齐全）。"""
        return bool(self.name and self.source_code and self.environment and self.sql)


class TicketStoreSyncConfigService:
    """门店大数据同步配置的业务服务。"""

    @classmethod
    def _seed_config_row(cls, db: AsyncSession) -> SysConfig:
        """构造一条空的默认配置行（未提交），由调用方决定是否落库。"""
        now = datetime.now()
        payload = {"targets": []}
        return SysConfig(
            config_name="门店大数据同步配置",
            config_key=STORE_SYNC_CONFIG_KEY,
            config_value=json.dumps(payload, ensure_ascii=False),
            config_type="Y",
            create_by="system",
            update_by="system",
            create_time=now,
            update_time=now,
            remark="日志拉取门店配置的大数据定时同步：targets[].name/sourceCode/environment/sql/columnMapping/maxRows/timeoutSeconds/engine/removeMissing/enabled",
        )

    @classmethod
    async def load_targets(cls, db: AsyncSession) -> list[StoreSyncTargetModel]:
        """
        读取全部同步链路配置；配置行不存在时懒初始化一条空配置。
        :param db: 异步数据库会话
        :return: 同步链路模型列表（非法条目跳过并记录告警，不做静默兜底掩盖配置错误）
        """
        row = await ConfigDao.get_config_detail_by_key(db, STORE_SYNC_CONFIG_KEY)
        if row is None:
            row = cls._seed_config_row(db)
            db.add(row)
            await db.commit()
            await db.refresh(row)
            logger.info(f"已初始化门店大数据同步默认配置: key={STORE_SYNC_CONFIG_KEY}")
        try:
            parsed = json.loads(row.config_value or "")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"门店同步配置 JSON 解析失败，请检查系统参数 {STORE_SYNC_CONFIG_KEY}") from exc
        targets = parsed.get("targets") if isinstance(parsed, dict) else None
        if not isinstance(targets, list):
            targets = []
        result: list[StoreSyncTargetModel] = []
        for item in targets:
            if not isinstance(item, dict):
                continue
            target = StoreSyncTargetModel(item)
            if not target.valid:
                logger.warning(
                    f"门店同步链路配置不完整已跳过: name={target.name!r} "
                    f"sourceCode={target.source_code!r} environment={target.environment!r} sql非空={bool(target.sql)}"
                )
                continue
            if not target.column_mapping:
                logger.warning(f"门店同步链路列映射为空已跳过: name={target.name!r}")
                continue
            result.append(target)
        return result

    @classmethod
    async def load_enabled_targets(cls, db: AsyncSession) -> list[StoreSyncTargetModel]:
        """
        读取全部启用的同步链路。
        :param db: 异步数据库会话
        :return: 启用的同步链路列表
        """
        return [target for target in await cls.load_targets(db) if target.enabled]

    @classmethod
    async def get_config_payload(cls, db: AsyncSession) -> dict:
        """
        读取原始配置 payload（供可视化配置接口回显）。
        :param db: 异步数据库会话
        :return: {"targets": [原始配置条目]}；配置不存在时返回空结构
        """
        row = await ConfigDao.get_config_detail_by_key(db, STORE_SYNC_CONFIG_KEY)
        if row is None:
            return {"targets": []}
        try:
            parsed = json.loads(row.config_value or "")
        except (TypeError, ValueError):
            return {"targets": []}
        targets = parsed.get("targets") if isinstance(parsed, dict) else None
        return {"targets": targets if isinstance(targets, list) else []}

    @staticmethod
    def _target_raw_items(payload: dict) -> list:
        """
        从保存载荷中取出链路原始条目，兼容驼峰与下划线两种键名形态。

        controller 传入的是 Pydantic `model_dump(by_alias=False)` 的下划线键
        （column_mapping/removeMissing→remove_missing 等），而可视化配置直接传
        驼峰键（columnMapping 等）；StoreSyncTargetModel 只读驼峰，这里统一
        预归一，避免两边键名约定漂移导致映射静默丢失。
        """
        targets = payload.get("targets") if isinstance(payload, dict) else None
        if not isinstance(targets, list):
            return []
        normalized: list = []
        for item in targets:
            if not isinstance(item, dict):
                normalized.append(item)
                continue
            merged = dict(item)
            # 下划线键（model_dump 形态）补写为驼峰键，驼峰优先
            alias_pairs = {
                "source_code": "sourceCode",
                "column_mapping": "columnMapping",
                "max_rows": "maxRows",
                "timeout_seconds": "timeoutSeconds",
                "remove_missing": "removeMissing",
            }
            for snake, camel in alias_pairs.items():
                if camel not in merged and snake in merged:
                    merged[camel] = merged[snake]
            normalized.append(merged)
        return normalized

    @classmethod
    async def save_config_payload(
        cls, db: AsyncSession, payload: dict, user_name: str
    ) -> dict:
        """
        保存可视化配置提交的链路集合（覆盖式保存，先归一校验再落库）。
        :param db: 异步数据库会话
        :param payload: {"targets": [条目]}，条目支持驼峰（columnMapping）与
                        下划线（column_mapping）两种键名
        :param user_name: 当前操作用户名
        :return: {"total": 条数, "enabledCount": 启用数, "warnings": [告警文案]}
        :raises ValueError: 任一条目必填项缺失或字段非法时抛出（携带条目名）
        """
        targets = cls._target_raw_items(payload)
        if not isinstance(payload, dict):
            raise ValueError("同步链路配置格式错误：targets 必须是数组")
        normalized_targets: list[dict] = []
        warnings: list[str] = []
        seen_names: set[str] = set()
        for index, item in enumerate(targets, 1):
            if not isinstance(item, dict):
                raise ValueError(f"第 {index} 条同步链路格式错误：必须是对象")
            target = StoreSyncTargetModel(item)
            display_name = target.name or f"第 {index} 条"
            if not target.name:
                raise ValueError(f"第 {index} 条同步链路缺少名称")
            if target.name in seen_names:
                raise ValueError(f"同步链路名称重复：{target.name}")
            seen_names.add(target.name)
            if not target.source_code:
                raise ValueError(f"同步链路 '{display_name}' 缺少数据源编码")
            if not target.environment:
                raise ValueError(f"同步链路 '{display_name}' 缺少环境分组")
            if not target.sql:
                raise ValueError(f"同步链路 '{display_name}' 缺少查询 SQL")
            # 只读预校验：保存时即拦截非 SELECT 语句，不等同步执行才失败
            ensure_single_readonly_statement(target.sql)
            if not target.column_mapping:
                raise ValueError(f"同步链路 '{display_name}' 缺少列映射")
            if not any(field in target.column_mapping.values() for field in ("org_no", "sap_org_no")):
                raise ValueError(
                    f"同步链路 '{display_name}' 列映射至少需要包含 org_no 或 sap_org_no 之一，否则无法落入唯一键"
                )
            if not target.enabled:
                warnings.append(f"同步链路 '{target.name}' 已保存但未启用")
            normalized_targets.append(
                {
                    "name": target.name,
                    "sourceCode": target.source_code,
                    "environment": target.environment,
                    "sql": target.sql,
                    "columnMapping": target.column_mapping,
                    "maxRows": target.max_rows,
                    "timeoutSeconds": target.timeout_seconds,
                    "engine": target.engine,
                    "removeMissing": target.remove_missing,
                    "enabled": target.enabled,
                    "remark": target.remark,
                }
            )
        config_value = json.dumps({"targets": normalized_targets}, ensure_ascii=False)
        await TicketLogPullDao.save_config_row_async(
            db,
            config_key=STORE_SYNC_CONFIG_KEY,
            config_name="门店大数据同步配置",
            config_value=config_value,
            user_name=user_name,
            remark="日志拉取门店配置的大数据定时同步链路（可视化配置页维护）",
        )
        await db.commit()
        logger.info(
            f"门店大数据同步配置已保存: targets={len(normalized_targets)} "
            f"enabled={len([t for t in normalized_targets if t['enabled']])} user={user_name}"
        )
        return {
            "total": len(normalized_targets),
            "enabledCount": len([t for t in normalized_targets if t["enabled"]]),
            "warnings": warnings,
        }

    @classmethod
    async def preview_query(cls, db: AsyncSession, source_code: str, sql: str, engine: str) -> dict:
        """
        配置页"测试查询"：执行 SQL LIMIT 5 返回样本行与列名清单，供用户填写列映射。
        :param db: 异步数据库会话
        :param source_code: 数据源编码
        :param sql: 用户 SQL
        :param engine: 引擎（kyuubi/starrocks，空用默认）
        :return: {"columns": [列名], "rows": [样本行], "elapsedMs": 耗时}
        """
        ensure_single_readonly_statement(sql)
        client, source = await UnidataGatewayService.build_source_client(db, source_code)
        started_at = time.monotonic()
        try:
            data = await UnidataGatewayService.execute_query(
                client,
                source.workbench_code,
                f"SELECT * FROM ({sql}) store_sync_preview LIMIT 5",
                5,
                _PREVIEW_TIMEOUT_SECONDS,
                engine or None,
            )
        finally:
            await client.aclose()
        rows = [row for row in (data.get("rows") or []) if isinstance(row, dict)]
        columns = [
            str(item.get("name") or "")
            for item in (data.get("columns") or [])
            if isinstance(item, dict) and item.get("name")
        ]
        if not columns and rows:
            columns = list(rows[0].keys())
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.info(
            f"门店同步配置预览查询完成: source={source_code} columns={columns} rows={len(rows)} elapsedMs={elapsed_ms}"
        )
        return {"columns": columns, "rows": rows[:5], "elapsedMs": elapsed_ms}
