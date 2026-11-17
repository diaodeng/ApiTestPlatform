"""数据查询数据源配置服务：CRUD、密码加密落库、sys_config 存量配置迁移与测试连接编排。

数据源配置从 sys_config 键 unidata.query.sources 独立为 unidata_datasource 业务表，
由「大数据 → 数据查询配置」可视化页面维护；服务首次访问时把存量 JSON 配置幂等迁移进表。
密码使用统一凭证的 ApiKeyUtil 加密落库，任何响应均不回传明文。
"""
import json
from datetime import datetime

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.dao.config_dao import ConfigDao
from module_admin.entity.do.config_do import SysConfig
from modules.unidata.dao.unidata_datasource_dao import UnidataDatasourceDao
from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.entity.vo.unidata_datasource_vo import (
    UnidataDatasourceModel,
    UnidataDatasourceOptionModel,
    UnidataDatasourcePageModel,
    UnidataDatasourceQueryModel,
    UnidataDatasourceSaveModel,
    UnidataDatasourceTestModel,
)
from modules.unidata.service.unidata_db_adapter import UnidataDbAdapter
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_UNIDATA,
    DATASOURCE_TYPE_UNIDATA_GRID,
    is_db_source_type,
    uses_agent_proxy,
)
from utils.api_key_util import ApiKeyUtil
from utils.log_util import logger

# 存量配置所在的 sys_config 键（迁移来源，迁移后仅读取不再依赖维护）
LEGACY_SOURCES_CONFIG_KEY = "unidata.query.sources"


class UnidataDatasourceService:
    """数据源配置业务编排（校验、加密、迁移、测试连接）。"""

    # 直连连通性测试的建连超时秒数（测试应快速失败，长于网络握手又短于业务查询）
    TEST_CONNECT_TIMEOUT_SECONDS = 8

    # ---------------------------------------------------------------- 对外查询

    @classmethod
    async def list_page(cls, db: AsyncSession, query: UnidataDatasourceQueryModel) -> UnidataDatasourcePageModel:
        """分页查询数据源列表（含存量配置迁移检查）。"""
        await cls.ensure_migrated_from_sys_config(db)
        total, rows = await UnidataDatasourceDao.list_page(db, query.keyword.strip(), query.page_no, query.page_size)
        return UnidataDatasourcePageModel(
            total=total,
            rows=[cls.to_response_model(row) for row in rows],
        )

    @classmethod
    async def list_enabled_options(cls, db: AsyncSession) -> list[UnidataDatasourceOptionModel]:
        """查询页数据源下拉选项（仅启用，含类型与代理开关，供前端收敛 UI 与执行节点选择器）。"""
        await cls.ensure_migrated_from_sys_config(db)
        rows = await UnidataDatasourceDao.list_enabled(db)
        return [
            UnidataDatasourceOptionModel(
                code=row.code,
                name=row.name,
                source_type=row.source_type,
                default_engine=row.default_engine or "",
                use_agent_proxy=uses_agent_proxy(row),
                ai_query_enabled=str(getattr(row, "ai_query_enabled", "0") or "0") == "1",
            )
            for row in rows
        ]

    @classmethod
    async def get_enabled_datasource(cls, db: AsyncSession, source_code: str) -> UnidataDatasource:
        """按编码取启用数据源（ORM 实体，含密码密文供适配器解密）；未配置/停用/软删均报明确错误。"""
        await cls.ensure_migrated_from_sys_config(db)
        row = await UnidataDatasourceDao.get_by_code(db, source_code)
        if row is None:
            raise ValueError(f"数据查询数据源 '{source_code}' 未配置，请在「大数据 → 数据查询配置」中维护")
        if row.enabled != "1":
            raise ValueError(f"数据查询数据源 '{source_code}' 已停用，请在数据查询配置中启用后再试")
        return row

    @classmethod
    async def get_enabled_unidata_source(cls, db: AsyncSession, source_code: str) -> UnidataDatasource:
        """服务端网关链路专用：取启用且类型为 unidata 的数据源，其他类型给明确指引。

        unidata_grid（执行节点）类型的网关请求由在线客户端代执行，服务端不持有
        网关客户端；引擎探测等服务端网关操作对其给出专属指引（大批量导出已支持
        该类型：分批查询经执行节点代执行，不走本方法）。
        """
        row = await cls.get_enabled_datasource(db, source_code)
        if row.source_type == DATASOURCE_TYPE_UNIDATA_GRID:
            raise ValueError(
                f"数据源 '{source_code}' 是执行节点类型，服务端不支持网关操作（引擎探测/大批量导出）；"
                "查询请走大数据查询页执行节点链路"
            )
        if row.source_type != DATASOURCE_TYPE_UNIDATA:
            raise ValueError(
                f"数据源 '{source_code}' 是 {row.source_type} 直连类型，不支持 Unidata 网关操作（引擎探测/大批量导出）"
            )
        return row

    # ---------------------------------------------------------------- 写操作

    @classmethod
    async def create_datasource(cls, db: AsyncSession, model: UnidataDatasourceSaveModel, operator: str) -> str:
        """新增数据源：类型化校验、编码唯一校验、密码加密落库；返回字符串化主键。

        编码占用检查必须覆盖**已软删行**：source_code 有数据库唯一约束，软删记录仍占位，
        若只查未软删记录会漏判，插入时直接抛 IntegrityError（对外表现为 500）。
        软删记录对业务已无引用价值，这里物理清理后让位给新建。
        """
        # 先做一次存量迁移：避免「首次操作就是新增」时迁移被 has_any 跳过，导致历史配置丢失
        await cls.ensure_migrated_from_sys_config(db)
        cls.validate_typed_fields(model)
        if is_db_source_type(model.source_type) and not model.password:
            raise ValueError("直连数据源必须设置数据库密码")
        existing = await UnidataDatasourceDao.get_by_code_including_deleted(db, model.source_code)
        if existing is not None:
            if existing.del_flag == "0":
                raise ValueError(f"数据源编码 '{model.source_code}' 已存在，请更换编码")
            # 软删行清理：编码可复用，删除痕迹记日志而非静默覆盖
            logger.info(
                f"新增数据源前清理同编码软删记录: code={model.source_code} "
                f"deletedId={existing.datasource_id} operator={operator}"
            )
            await UnidataDatasourceDao.hard_delete(db, existing)
        row = UnidataDatasource(
            code=model.source_code,
            name=model.source_name,
            source_type=model.source_type,
            base_url=model.base_url.strip(),
            workbench_code=model.workbench_code.strip(),
            credential_binding_id=model.credential_binding_id.strip(),
            default_engine=model.default_engine or "",
            use_agent_proxy="1" if model.use_agent_proxy else "0",
            ai_query_enabled="1" if model.ai_query_enabled else "0",
            host=model.host.strip(),
            port=model.port,
            db_name=model.db_name.strip(),
            username=model.username.strip(),
            password_cipher=ApiKeyUtil.encrypt_api_key(model.password) if model.password else "",
            connect_params_json=json.dumps(model.connect_params, ensure_ascii=False),
            enabled="1" if model.enabled else "0",
            remark=model.remark.strip(),
            create_by=operator,
        )
        await UnidataDatasourceDao.add(db, row)
        await db.commit()
        logger.info(
            f"已新增数据查询数据源: id={row.datasource_id} code={row.code} type={row.source_type} "
            f"operator={operator} hasPassword={bool(row.password_cipher)}"
        )
        return str(row.datasource_id)

    @classmethod
    async def update_datasource(
        cls, db: AsyncSession, datasource_id: int, model: UnidataDatasourceSaveModel, operator: str
    ) -> None:
        """编辑数据源：密码留空表示沿用旧密文；类型/编码变更同样走完整校验。"""
        await cls.ensure_migrated_from_sys_config(db)
        cls.validate_typed_fields(model)
        row = await UnidataDatasourceDao.get_by_id(db, datasource_id)
        if row is None:
            raise ValueError("数据源不存在或已删除")
        # 从网关类型切换到直连类型时，若未填新密码且库存也没有密码，落库会出现「直连但无密码」的不可用配置
        if is_db_source_type(model.source_type) and not model.password and not row.password_cipher:
            raise ValueError("切换为直连数据源必须设置数据库密码")
        existed = await UnidataDatasourceDao.get_by_code_including_deleted(db, model.source_code)
        if existed is not None and existed.datasource_id != row.datasource_id:
            raise ValueError(f"数据源编码 '{model.source_code}' 已被其他数据源占用（含已删除记录），请更换编码")
        values = {
            "code": model.source_code,
            "name": model.source_name,
            "source_type": model.source_type,
            "base_url": model.base_url.strip(),
            "workbench_code": model.workbench_code.strip(),
            "credential_binding_id": model.credential_binding_id.strip(),
            "default_engine": model.default_engine or "",
            "use_agent_proxy": "1" if model.use_agent_proxy else "0",
            "ai_query_enabled": "1" if model.ai_query_enabled else "0",
            "host": model.host.strip(),
            "port": model.port,
            "db_name": model.db_name.strip(),
            "username": model.username.strip(),
            "connect_params_json": json.dumps(model.connect_params, ensure_ascii=False),
            "enabled": "1" if model.enabled else "0",
            "remark": model.remark.strip(),
            "create_by": row.create_by or operator,
        }
        # 密码留空沿用旧密文（前端编辑时不回显密码，空值不代表清除）
        if model.password:
            values["password_cipher"] = ApiKeyUtil.encrypt_api_key(model.password)
        await UnidataDatasourceDao.update_values(db, row, values)
        await db.commit()
        logger.info(
            f"已更新数据查询数据源: id={row.datasource_id} code={row.code} type={row.source_type} "
            f"operator={operator} passwordChanged={bool(model.password)}"
        )

    @classmethod
    async def remove_datasource(cls, db: AsyncSession, datasource_id: int) -> None:
        """软删数据源（物理数据保留）；仅标记删除，不级联清理查询历史。"""
        row = await UnidataDatasourceDao.get_by_id(db, datasource_id)
        if row is None:
            raise ValueError("数据源不存在或已删除")
        await UnidataDatasourceDao.soft_delete(db, row)
        await db.commit()
        logger.info(f"已删除数据查询数据源: id={row.datasource_id} code={row.code}")

    # ---------------------------------------------------------------- 测试连接

    @classmethod
    async def test_connection(cls, db: AsyncSession, model: UnidataDatasourceTestModel) -> dict:
        """测试数据源连通性：已保存数据源（有 datasourceId）缺密码时沿用库存密文。

        直连类型做真实建连探活（SELECT 1 / SELECT 1 FROM DUAL）；
        unidata 网关类型不在本接口测试（其连通性由查询页引擎探测覆盖）。
        """
        cls.validate_typed_fields(model)
        if is_db_source_type(model.source_type):
            row: UnidataDatasource | None = None
            if model.datasource_id:
                try:
                    parsed_id = int(model.datasource_id)
                except (TypeError, ValueError) as exc:
                    raise ValueError("datasourceId 必须是整数") from exc
                row = await UnidataDatasourceDao.get_by_id(db, parsed_id)
                if row is None:
                    raise ValueError("数据源不存在或已删除")
            ds = cls.build_runtime_entity(model, fallback_password_cipher=row.password_cipher if row else "")
            started = datetime.now()
            # DBAPI 建连与探活是同步阻塞 IO，统一放工作线程执行避免阻塞事件循环
            success, message = await run_in_threadpool(
                UnidataDbAdapter.test_connection_sync, ds, cls.TEST_CONNECT_TIMEOUT_SECONDS
            )
            elapsed_ms = int((datetime.now() - started).total_seconds() * 1000)
            logger.info(
                f"数据源连通性测试完成: code={model.source_code} type={model.source_type} "
                f"success={success} elapsedMs={elapsed_ms}"
            )
            return {"success": success, "message": message, "elapsedMs": elapsed_ms}
        raise ValueError("Unidata 网关/执行节点类型数据源无需测试连接，连通性以查询页引擎探测结果为准")

    # ---------------------------------------------------------------- 内部辅助

    @classmethod
    def build_runtime_entity(
        cls, model: UnidataDatasourceSaveModel, fallback_password_cipher: str = ""
    ) -> UnidataDatasource:
        """把保存模型构造为临时 ORM 实体（不入库），供适配器做真实连接测试。

        :param fallback_password_cipher: 表单密码为空时沿用的库存密文（编辑态测试）
        """
        cipher = ApiKeyUtil.encrypt_api_key(model.password) if model.password else fallback_password_cipher
        return UnidataDatasource(
            code=model.source_code,
            name=model.source_name,
            source_type=model.source_type,
            base_url=model.base_url,
            workbench_code=model.workbench_code,
            credential_binding_id=model.credential_binding_id,
            default_engine=model.default_engine or "",
            host=model.host,
            port=model.port,
            db_name=model.db_name,
            username=model.username,
            password_cipher=cipher,
            connect_params_json=json.dumps(model.connect_params, ensure_ascii=False),
            enabled="1",
        )

    @classmethod
    def validate_typed_fields(cls, model: UnidataDatasourceSaveModel) -> None:
        """按数据源类型联动校验必填连接信息（配置页只展示当前类型字段，这里兜底校验）。"""
        if model.source_type in (DATASOURCE_TYPE_UNIDATA, DATASOURCE_TYPE_UNIDATA_GRID):
            if not model.base_url.strip().startswith(("http://", "https://")):
                raise ValueError("Unidata 网关地址必须以 http:// 或 https:// 开头")
            if not model.workbench_code.strip():
                raise ValueError("工作台编码不能为空")
            if not model.credential_binding_id.strip():
                raise ValueError("请选择统一凭证绑定（网关鉴权头来源）")
            return
        # DB 直连类型不支持执行节点代理：开关只对网关家族类型生效，这里不做报错（前端已按类型隐藏）
        if not model.host.strip():
            raise ValueError("数据库主机不能为空")
        if model.port is None:
            raise ValueError("数据库端口不能为空")
        if not model.username.strip():
            raise ValueError("数据库用户名不能为空")
        if model.source_type == "oracle" and not model.db_name.strip():
            raise ValueError("Oracle 服务名不能为空")

    @classmethod
    def to_response_model(cls, row: UnidataDatasource) -> UnidataDatasourceModel:
        """ORM 实体转响应模型（密码只回传 has_password 标记，永不回传明文/密文）。"""
        try:
            connect_params = json.loads(row.connect_params_json or "{}")
        except (TypeError, ValueError):
            connect_params = {}
        return UnidataDatasourceModel(
            datasourceId=str(row.datasource_id),
            sourceCode=row.code,
            sourceName=row.name,
            sourceType=row.source_type,
            baseUrl=row.base_url or "",
            workbenchCode=row.workbench_code or "",
            credentialBindingId=row.credential_binding_id or "",
            defaultEngine=row.default_engine or "",
            useAgentProxy=uses_agent_proxy(row),
            aiQueryEnabled=str(getattr(row, "ai_query_enabled", "0") or "0") == "1",
            host=row.host or "",
            port=row.port,
            dbName=row.db_name or "",
            username=row.username or "",
            hasPassword=bool(row.password_cipher),
            connectParams=connect_params if isinstance(connect_params, dict) else {},
            enabled=row.enabled == "1",
            remark=row.remark or "",
            createBy=row.create_by or "",
            createTime=row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
            updateTime=row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
        )

    @classmethod
    async def ensure_migrated_from_sys_config(cls, db: AsyncSession) -> None:
        """把 sys_config 存量 unidata.query.sources JSON 幂等迁移进 unidata_datasource 表。

        触发条件：表内无任何数据（LIMIT 1 轻查询，避免每次请求都读 sys_config JSON）；
        迁移条目 create_by=system，编码冲突（同 code 已存在）跳过并记日志。
        """
        if await UnidataDatasourceDao.has_any(db):
            return
        row: SysConfig | None = await ConfigDao.get_config_detail_by_key(db, LEGACY_SOURCES_CONFIG_KEY)
        if row is None:
            return
        try:
            payload = json.loads(row.config_value or "")
        except (TypeError, ValueError) as exc:
            logger.warning(f"存量数据源配置 JSON 解析失败，跳过迁移: key={LEGACY_SOURCES_CONFIG_KEY}，error={exc}")
            return
        sources = payload.get("sources") if isinstance(payload, dict) else None
        if not isinstance(sources, list) or not sources:
            return
        migrated = 0
        for item in sources:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            if not code or await UnidataDatasourceDao.get_by_code(db, code):
                logger.warning(f"存量数据源条目跳过（编码为空或已存在）: code={code}")
                continue
            engine = str(item.get("defaultEngine") or "")
            db.add(
                UnidataDatasource(
                    code=code,
                    name=str(item.get("name") or code),
                    source_type=DATASOURCE_TYPE_UNIDATA,
                    base_url=str(item.get("baseUrl") or ""),
                    workbench_code=str(item.get("workbenchCode") or ""),
                    credential_binding_id=str(item.get("credentialBindingId") or ""),
                    default_engine=engine if engine in ("kyuubi", "starrocks") else "",
                    enabled="1" if item.get("enabled", True) else "0",
                    remark=str(item.get("remark") or "（从系统参数迁移）"),
                    create_by="system",
                )
            )
            migrated += 1
        if migrated:
            await db.commit()
            logger.info(f"已从系统参数迁移数据源配置: key={LEGACY_SOURCES_CONFIG_KEY} migrated={migrated}")
