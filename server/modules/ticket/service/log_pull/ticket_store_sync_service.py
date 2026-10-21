"""门店大数据同步子服务：从 Unidata 大数据平台拉取门店维表并 upsert 进本地门店配置表。

执行链路（每条启用的同步链路隔离失败，互不影响）：
1. 读取 ticket.logPull.storeSync 配置中的启用链路（sourceCode + environment + SQL + 列映射）；
2. 本地预校验 SQL 只读性，复用 Unidata 网关执行查询（凭证投影、超时与行数上限）；
3. 按列映射把结果行转换为 store_config 字段字典，构建四元组去重键；
4. 与本地存量对比后 upsert（新增/更新），removeMissing 开启时按环境清理大数据中已消失的行；
5. 返回摘要（总行数、新增、更新、失败、移除、耗时），供定时任务日志与手动触发接口使用。

不做业务兜底掩盖数据问题：单行转换失败记入 failedRows 继续处理其余行；
SQL 执行失败该链路整体失败并抛出带链路名的 ValueError。
"""
import time
from datetime import datetime
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig
from modules.ticket.service.log_pull import store_config_row_util
from modules.ticket.service.log_pull.ticket_store_sync_config_service import (
    StoreSyncTargetModel,
    TicketStoreSyncConfigService,
)
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.util.unidata_sql_guard import ensure_single_readonly_statement
from utils.log_util import logger

# 批量提交大小：与门店 Excel 导入保持一致，避免单次事务过大
STORE_SYNC_BATCH_SIZE = 100

# 分页拉取批数护栏：10000 行/批 × 20 批 = 20 万行保护上限，防止异常配置死循环
STORE_SYNC_MAX_BATCHES = 20


class TicketStoreSyncService:
    """门店配置大数据同步的业务编排服务。"""

    @classmethod
    async def run_store_sync_services(
        cls,
        db: AsyncSession,
        *,
        trigger_source: str,
        target_name: str | None = None,
    ) -> dict[str, Any]:
        """
        执行门店大数据同步（异步主方法，供定时任务与手动触发接口共用）。
        :param db: 异步数据库会话
        :param trigger_source: 触发来源，scheduler / manual
        :param target_name: 可选链路名过滤，传入后只执行指定名称的链路
        :return: 执行摘要 {"targets": [...], "totalCount": N, "triggerSource": ...}
        """
        targets = await TicketStoreSyncConfigService.load_enabled_targets(db)
        if target_name:
            targets = [target for target in targets if target.name == target_name]
            if not targets:
                raise ValueError(
                    f"门店同步链路 '{target_name}' 不存在或未启用，请检查系统参数 ticket.logPull.storeSync"
                )
        if not targets:
            logger.warning(f"门店大数据同步无启用链路，跳过执行: trigger={trigger_source}")
            return {"targets": [], "totalCount": 0, "triggerSource": trigger_source}

        results: list[dict[str, Any]] = []
        for target in targets:
            started_at = time.monotonic()
            try:
                summary = await cls._run_single_target(db, target)
            except Exception as exc:
                # 单链路失败不中断其他链路：记录失败摘要并继续。
                # 会话可能已被该链路的数据库错误污染（pending-rollback 状态），
                # 必须先回滚释放，否则后续链路的所有操作都会抛 PendingRollbackError 堆栈。
                await cls._safe_rollback(db)
                logger.error(f"门店大数据同步链路执行失败: target={target.name} error={type(exc).__name__}: {exc}")
                results.append(
                    {
                        "name": target.name,
                        "sourceCode": target.source_code,
                        "environment": target.environment,
                        "success": False,
                        "message": cls._readable_error(exc),
                        "elapsedMs": int((time.monotonic() - started_at) * 1000),
                    }
                )
                continue
            summary["elapsedMs"] = int((time.monotonic() - started_at) * 1000)
            results.append(summary)
            logger.info(
                f"门店大数据同步链路完成: target={target.name} env={target.environment} "
                f"total={summary['totalRows']} inserted={summary['insertedCount']} "
                f"updated={summary['updatedCount']} removed={summary['removedCount']} "
                f"failed={len(summary['failedRows'])} elapsedMs={summary['elapsedMs']}"
            )
        total = sum(
            item.get("totalRows", 0)
            for item in results
            if isinstance(item, dict) and item.get("success")
        )
        return {"targets": results, "totalCount": total, "triggerSource": trigger_source}

    @classmethod
    async def _run_single_target(cls, db: AsyncSession, target: StoreSyncTargetModel) -> dict[str, Any]:
        """
        执行单条同步链路：拉取 -> 转换 -> upsert。
        :param db: 异步数据库会话
        :param target: 同步链路配置
        :return: 单链路摘要
        """
        rows = await cls._fetch_rows(db, target)
        summary: dict[str, Any] = {
            "name": target.name,
            "sourceCode": target.source_code,
            "environment": target.environment,
            "success": True,
            "message": "",
            "totalRows": len(rows),
            "insertedCount": 0,
            "updatedCount": 0,
            "removedCount": 0,
            "failedRows": [],
        }
        now = datetime.now()

        # 本地存量一次性载入内存，限定在该环境下对比，避免逐行查库
        existing_store_map: dict[tuple[str, str, str, str], TicketLogPullStoreConfig] = {}
        for store in await TicketLogPullDao.list_all_store_configs_async(db):
            if store.environment != target.environment:
                continue
            match_key = store_config_row_util.build_store_config_match_key(store)
            if any(match_key):
                existing_store_map[match_key] = store

        seen_keys: set[tuple[str, str, str, str]] = set()
        for row_index, row in enumerate(rows, 2):
            try:
                fields = cls._map_row_fields(row, target.column_mapping)
                store = store_config_row_util.build_store_config_entity(fields, now, environment=target.environment)
                match_key = store_config_row_util.build_store_config_match_key(store)
                # 四元组每一项都必须非空（与 Excel 导入一致）；any 会因 environment 恒非空而恒真，校验形同虚设。
                if not all(match_key):
                    raise ValueError("环境/vender_no/org_no/sap_org_no 均为必填，去重键不允许存在空值")
                seen_keys.add(match_key)
                existing = existing_store_map.get(match_key)
                if existing:
                    for field in store_config_row_util.STORE_SYNC_FIELDS:
                        setattr(existing, field, getattr(store, field))
                    summary["updatedCount"] += 1
                else:
                    db.add(store)
                    existing_store_map[match_key] = store
                    summary["insertedCount"] += 1
            except Exception as exc:
                summary["failedRows"].append({"row": row_index, "reason": str(exc)})
                logger.warning(f"门店大数据同步-第 {row_index} 行失败: target={target.name} reason={exc}")
            # 每 BATCH_SIZE 行提交一次，避免会话膨胀；
            # 提交失败（如超长 1406、唯一键冲突）时回滚隔离：坏批次不入库但不污染会话，
            # 后续批次与新链路可以继续，错误已在行级 failedRows 中体现
            if row_index % STORE_SYNC_BATCH_SIZE == 0:
                await cls._commit_with_rollback_guard(db, target, summary)

        # 缺失行处理：默认只报告不删除，removeMissing=true 才物理清理
        missing_keys = [key for key in existing_store_map if key not in seen_keys]
        if missing_keys and target.remove_missing:
            for key in missing_keys:
                store = existing_store_map.pop(key)
                await db.delete(store)
                summary["removedCount"] += 1
            logger.warning(
                f"门店大数据同步-removeMissing已清理 {summary['removedCount']} 条本地失效门店: "
                f"target={target.name} env={target.environment}"
            )
        elif missing_keys:
            logger.info(
                f"门店大数据同步-发现 {len(missing_keys)} 条本地存在而大数据无的门店"
                f"（removeMissing=false 仅报告不清理）: target={target.name} env={target.environment}"
            )
        await cls._commit_with_rollback_guard(db, target, summary)
        return summary

    @classmethod
    async def _commit_with_rollback_guard(
        cls, db: AsyncSession, target: StoreSyncTargetModel, summary: dict[str, Any]
    ) -> None:
        """
        提交当前批次，失败时回滚并抛出可读错误。
        提交阶段的 flush 会把行级校验漏掉的数据库错误（如超长 1406）暴露出来，
        此时必须显式 rollback：否则会话停留在 pending-rollback 状态，
        同会话上的任何后续操作（包括其他链路的读取）都会抛 PendingRollbackError 堆栈。
        :param db: 异步数据库会话
        :param target: 同步链路配置（仅用于日志定位）
        :param summary: 当前链路摘要（仅在日志中体现，不改写计数）
        :raises ValueError: 提交失败时抛出带数据库原始原因的可读错误
        """
        try:
            await db.commit()
        except SQLAlchemyError as exc:
            await cls._safe_rollback(db)
            readable = cls._readable_error(exc)
            logger.error(
                f"门店大数据同步-批次提交失败已回滚: target={target.name} error={type(exc).__name__}: {exc}"
            )
            raise ValueError(f"批次提交失败，本批数据未入库并已回滚：{readable}") from exc

    @staticmethod
    async def _safe_rollback(db: AsyncSession) -> None:
        """尽力回滚会话：回滚本身失败（如连接已断）时只记日志，不掩盖原始异常。"""
        try:
            await db.rollback()
        except Exception as rollback_exc:
            logger.warning(f"门店大数据同步-会话回滚失败（连接可能已异常）: {rollback_exc}")

    @staticmethod
    def _readable_error(exc: Exception) -> str:
        """
        把底层异常转成用户可读的单行错误。
        剥掉 sqlalchemy/pymysql 的包装层与 SQL 堆栈，只保留驱动给出的原始原因；
        无法识别的类型退回 str(exc) 并截断，避免把整段 SQL/参数泼给前端。
        :param exc: 原始异常
        :return: 单行可读错误文本
        """
        # DBAPI 原始异常（pymysql）优先：其 message 是最干净的驱动原因（如 1406 文本）
        orig = getattr(exc, "orig", None)
        if orig is not None and str(orig).strip():
            message = str(orig).strip()
        else:
            message = str(exc).strip()
        # PendingRollbackError 的真实原因藏在 "Original exception was:" 之后
        marker = "Original exception was:"
        if marker in message:
            message = message.split(marker, 1)[1].strip()
        # 驱动/ORM 错误的公共尾部：SQL 语句与参数回显、sqlalchemy 文档链接，一律剥掉
        for cut_marker in ("[SQL:", "(Background on"):
            if cut_marker in message:
                message = message.split(cut_marker, 1)[0].strip()
        # 收敛为单行，控制长度：前端提示只保留关键原因
        message = message.replace("\r", " ").replace("\n", " ")
        if len(message) > 300:
            message = message[:300] + "…"
        return message

    @classmethod
    async def _fetch_rows(cls, db: AsyncSession, target: StoreSyncTargetModel) -> list[dict[str, Any]]:
        """
        通过 Unidata 网关执行链路 SQL 并自动分页返回全部结果行。

        用户 SQL 不写分页；本方法按"累计行数递增"方式分批拉取——每批执行
        `SELECT * FROM (用户SQL) t LIMIT 累计上限`，在客户端跳过已拉过的前缀。
        不使用 OFFSET：生产 kyuubi 的 Spark 引擎不支持 `LIMIT n OFFSET m` 语法
        （ParseException），而累计 LIMIT 任何 Spark/Hive 版本都支持；门店维表
        万级数据量下重复返回前缀的成本可忽略。
        终止条件：累计行数不再增长（数据拉完）或达到批数护栏。
        :param db: 异步数据库会话（用于读取数据源配置与凭证绑定）
        :param target: 同步链路配置
        :return: 结果行列表（dict，键为 SQL 列名）
        """
        # 本地预校验：非单条只读语句直接报错，不发起上游请求
        ensure_single_readonly_statement(target.sql)
        client, source = await UnidataGatewayService.build_source_client(db, target.source_code)
        try:
            all_rows: list[dict[str, Any]] = []
            batch_size = target.max_rows
            for batch_index in range(1, STORE_SYNC_MAX_BATCHES + 1):
                # 累计上限 = 批次序号 × 批大小；只增长 LIMIT，不用 OFFSET
                cumulative_limit = batch_index * batch_size
                paged_sql = cls._wrap_paged_sql(target.sql, cumulative_limit)
                data = await UnidataGatewayService.execute_query(
                    client,
                    source.workbench_code,
                    paged_sql,
                    cumulative_limit,
                    target.timeout_seconds,
                    target.engine or None,
                )
                rows = [row for row in (data.get("rows") or []) if isinstance(row, dict)]
                # 客户端跳过已拉过的前缀，只保留本批新增部分
                new_rows = rows[len(all_rows):] if len(rows) > len(all_rows) else []
                all_rows.extend(new_rows)
                logger.info(
                    f"门店大数据同步-分页拉取: target={target.name} batch={batch_index} "
                    f"limit={cumulative_limit} returned={len(rows)} new={len(new_rows)} accumulated={len(all_rows)}"
                )
                if not new_rows:
                    # 本批无新增行 = 数据已拉完
                    break
                if len(rows) < cumulative_limit:
                    # 返回数小于累计上限 = 最后一页
                    break
                if batch_index == STORE_SYNC_MAX_BATCHES:
                    # 达到护栏仍未拉完：显式暴露而不是静默用半份数据 upsert
                    logger.warning(
                        f"门店大数据同步-达到分批护栏上限: target={target.name} "
                        f"batches={STORE_SYNC_MAX_BATCHES} accumulated={len(all_rows)}，"
                        f"结果可能不完整，请检查 SQL 过滤条件或联系管理员放宽护栏"
                    )
        finally:
            await client.aclose()
        return all_rows

    @staticmethod
    def _wrap_paged_sql(sql: str, limit: int) -> str:
        """
        把用户 SQL 包装为累计递增 LIMIT 的子查询（无 OFFSET，兼容旧版 Spark）。
        :param sql: 用户原始只读 SQL
        :param limit: 累计行数上限
        :return: 包装后的 SQL（单条只读语义不变）
        """
        return f"SELECT * FROM ({sql}) store_sync_page LIMIT {int(limit)}"

    @staticmethod
    def _map_row_fields(row: dict[str, Any], column_mapping: dict[str, str]) -> dict[str, Any]:
        """
        按列映射把 SQL 结果行转换为 store_config 字段字典。
        :param row: SQL 结果行（键为列名）
        :param column_mapping: 列名 -> 字段名映射
        :return: 字段字典（未映射的列丢弃）
        """
        fields: dict[str, Any] = {}
        for column, field_name in column_mapping.items():
            if column in row:
                fields[field_name] = row.get(column)
        return fields
