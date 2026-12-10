"""数据存储配置业务服务：CRUD、下拉选项、SFTP 连接解析与测试连接。

职责边界：本服务只做存储配置这一条业务；SFTP 网络 IO（paramiko 同步阻塞）
统一经 run_in_threadpool 执行。敏感字段（密码）落库前用 ApiKeyUtil 加密，
任何对外响应不回传明文。业务侧（如大数据导数）通过 resolve_sftp_config_by_id
按 config_id 取运行时 SftpConfig，不接触密文与解密细节。
"""
import json
from typing import Any

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.storage.dao.data_storage_dao import DataStorageDao
from modules.storage.entity.do.data_storage_do import DataStorageConfig
from modules.storage.entity.vo.data_storage_vo import (
    DataStorageModel,
    DataStorageOptionModel,
    DataStorageQueryModel,
    DataStorageSaveModel,
    DataStorageTestModel,
)
from modules.storage.util.sftp_provider import SftpConfig, SftpProvider, SftpProviderError
from utils.api_key_util import ApiKeyUtil
from utils.log_util import logger

# 支持的存储类型集合（新增类型时在此登记，并在 _build_public_row/resolve 补分支）
SUPPORTED_STORAGE_TYPES = ("sftp",)


class DataStorageService:
    """数据存储配置的编排入口。"""

    # ---------- CRUD ----------

    @classmethod
    async def list_page(cls, db: AsyncSession, query: DataStorageQueryModel) -> dict:
        """分页查询存储配置列表（响应不含密码，仅 has_password 标记）。"""
        total, rows = await DataStorageDao.list_page(
            db, (query.keyword or "").strip(), query.storage_type, query.page_no, query.page_size
        )
        return {
            "total": total,
            "rows": [cls.build_public_row(row).model_dump(by_alias=True) for row in rows],
        }

    @classmethod
    async def list_enabled_options(cls, db: AsyncSession, storage_type: str = "") -> list[DataStorageOptionModel]:
        """启用配置下拉选项（导数页等业务选择用）。"""
        rows = await DataStorageDao.list_enabled(db, storage_type)
        return [
            DataStorageOptionModel(
                configId=str(row.config_id),
                storageName=row.storage_name,
                storageType=row.storage_type,
                host=cls._load_public(row).get("host", ""),
            )
            for row in rows
        ]

    @classmethod
    async def create_storage(cls, db: AsyncSession, model: DataStorageSaveModel, operator: str) -> str:
        """新增存储配置：名称判重 -> 拆分非敏感/敏感字段 -> 密码加密落库。"""
        await cls._ensure_name_available(db, model)
        if model.storage_type not in SUPPORTED_STORAGE_TYPES:
            raise ValueError(f"不支持的存储类型：{model.storage_type}")
        if not model.sftp.password:
            raise ValueError("SFTP 存储必须设置密码")
        row = await DataStorageDao.add(
            db,
            {
                "storage_name": model.storage_name.strip(),
                "storage_type": model.storage_type,
                "config_json": json.dumps(cls._dump_public(model), ensure_ascii=False),
                "secret_cipher": cls._encrypt_secret(model),
                "enabled": "1" if model.enabled else "0",
                "remark": (model.remark or "").strip(),
                "create_by": operator,
            },
        )
        await db.commit()
        logger.info(
            f"存储配置已创建: id={row.config_id} name={model.storage_name} "
            f"type={model.storage_type} operator={operator}"
        )
        return str(row.config_id)

    @classmethod
    async def update_storage(cls, db: AsyncSession, config_id: int, model: DataStorageSaveModel, operator: str) -> None:
        """编辑存储配置：密码留空沿用旧密文，其余覆盖式更新。"""
        row = await cls._get_owned_or_raise(db, config_id)
        await cls._ensure_name_available(db, model, exclude_id=config_id)
        values = {
            "storage_name": model.storage_name.strip(),
            "storage_type": model.storage_type,
            "config_json": json.dumps(cls._dump_public(model), ensure_ascii=False),
            "enabled": "1" if model.enabled else "0",
            "remark": (model.remark or "").strip(),
        }
        if model.sftp.password:
            values["secret_cipher"] = cls._encrypt_secret(model)
        elif not row.secret_cipher:
            raise ValueError("该配置尚未设置密码，请补填密码后保存")
        await DataStorageDao.update_by_id(db, config_id, values)
        await db.commit()
        logger.info(
            f"存储配置已更新: id={config_id} name={model.storage_name} operator={operator} "
            f"passwordChanged={bool(model.sftp.password)}"
        )

    @classmethod
    async def remove_storage(cls, db: AsyncSession, config_id: int, operator: str) -> None:
        """删除存储配置（软删）。"""
        row = await cls._get_owned_or_raise(db, config_id)
        await DataStorageDao.soft_delete(db, config_id)
        await db.commit()
        logger.info(f"存储配置已删除: id={config_id} name={row.storage_name} operator={operator}")

    # ---------- 业务侧消费入口 ----------

    @classmethod
    async def resolve_sftp_config_by_id(cls, db: AsyncSession, config_id: int) -> SftpConfig:
        """按 config_id 解析运行时 SftpConfig（校验类型与启用），供导数等后台任务使用。"""
        row = await DataStorageDao.get_by_id(db, config_id)
        if row is None:
            raise ValueError(f"数据存储配置不存在：{config_id}")
        if row.storage_type != "sftp":
            raise ValueError(f"存储配置 {row.storage_name} 类型为 {row.storage_type}，不是 SFTP")
        if row.enabled != "1":
            raise ValueError(f"存储配置 {row.storage_name} 已停用，请先启用或更换")
        if not row.secret_cipher:
            raise ValueError(f"存储配置 {row.storage_name} 缺少密码，请编辑补齐")
        public = cls._load_public(row)
        secret = cls._decrypt_secret(row.secret_cipher)
        return SftpConfig(
            host=str(public.get("host") or ""),
            port=int(public.get("port") or 22),
            username=str(public.get("username") or ""),
            password=str(secret.get("password") or ""),
            base_directory=str(public.get("baseDir") or ""),
        )

    # ---------- 测试连接 ----------

    @classmethod
    async def test_connection(
        cls, db: AsyncSession, model: DataStorageTestModel, _current_user: CurrentUserModel
    ) -> dict:
        """测试 SFTP 连通性：表单密码优先，留空时沿用已存配置的密文。"""
        if model.storage_type != "sftp":
            return {"success": False, "message": "当前仅支持测试 SFTP 类型"}
        password = model.sftp.password
        config_id = (model.config_id or "").strip()
        if not password and config_id:
            row = await DataStorageDao.get_by_id(db, int(config_id))
            if row is None or not row.secret_cipher:
                return {"success": False, "message": "库存配置不存在或尚未设置密码，请填写密码后测试"}
            password = cls._decrypt_secret(row.secret_cipher).get("password", "")
        if not password:
            return {"success": False, "message": "请填写密码后测试"}
        config = SftpConfig(
            host=model.sftp.host.strip(),
            port=model.sftp.port,
            username=model.sftp.username.strip(),
            password=password,
            base_directory=model.sftp.base_dir.strip(),
        )
        try:
            # paramiko 是同步网络 IO，必须丢线程池，避免阻塞事件循环
            await run_in_threadpool(cls._probe_sftp, config)
        except SftpProviderError as exc:
            logger.warning(f"存储配置测试连接失败: host={config.host} code={exc.code}")
            return {"success": False, "message": str(exc)}
        logger.info(f"存储配置测试连接成功: host={config.host} port={config.port}")
        return {"success": True, "message": "连接成功"}

    @staticmethod
    def _probe_sftp(config: SftpConfig) -> None:
        """线程池内执行：建立 SFTP 连接即视为连通。"""
        with SftpProvider(config) as provider:
            provider.test_connection()

    # ---------- 内部工具 ----------

    @classmethod
    async def _get_owned_or_raise(cls, db: AsyncSession, config_id: int) -> DataStorageConfig:
        """取未删除配置，不存在直接报错。"""
        row = await DataStorageDao.get_by_id(db, config_id)
        if row is None:
            raise ValueError(f"数据存储配置不存在：{config_id}")
        return row

    @classmethod
    async def _ensure_name_available(cls, db: AsyncSession, model: DataStorageSaveModel, exclude_id: int = 0) -> None:
        """同类型下名称判重（业务下拉以名称辨认配置，重名易误选）。"""
        rows = await DataStorageDao.list_all_by_type(db, model.storage_type)
        for row in rows:
            if row.config_id != exclude_id and row.storage_name.strip() == model.storage_name.strip():
                raise ValueError(f"已存在同名 {model.storage_type} 存储配置：{model.storage_name}")

    @staticmethod
    def _dump_public(model: DataStorageSaveModel) -> dict[str, Any]:
        """非敏感字段序列化为 config_json 结构（password 不在此列）。"""
        return {
            "host": model.sftp.host.strip(),
            "port": model.sftp.port,
            "username": model.sftp.username.strip(),
            "baseDir": model.sftp.base_dir.strip(),
        }

    @staticmethod
    def _encrypt_secret(model: DataStorageSaveModel) -> str:
        """敏感字段整体加密落库（当前仅 password）。"""
        return ApiKeyUtil.encrypt_api_key(json.dumps({"password": model.sftp.password}, ensure_ascii=False))

    @staticmethod
    def _decrypt_secret(cipher: str) -> dict[str, Any]:
        """解密敏感字段 JSON；密文异常时报明确错误。"""
        try:
            return json.loads(ApiKeyUtil.decrypt_api_key(cipher))
        except Exception as exc:
            logger.warning(f"存储配置密文解密失败: error_type={exc.__class__.__name__}")
            raise ValueError("存储配置密文无法解密，请重新编辑保存密码") from exc

    @staticmethod
    def _load_public(row: DataStorageConfig) -> dict[str, Any]:
        """读取 config_json；历史脏数据兜底为空字典。"""
        try:
            return json.loads(row.config_json or "{}")
        except (TypeError, ValueError):
            return {}

    @classmethod
    def build_public_row(cls, row: DataStorageConfig) -> DataStorageModel:
        """ORM 实体 -> 对外响应模型（密码脱敏为 has_password）。"""
        public = cls._load_public(row)
        return DataStorageModel(
            configId=str(row.config_id),
            storageName=row.storage_name,
            storageType=row.storage_type,
            host=str(public.get("host") or ""),
            port=int(public.get("port") or 22),
            username=str(public.get("username") or ""),
            baseDir=str(public.get("baseDir") or ""),
            hasPassword=bool(row.secret_cipher),
            enabled=row.enabled == "1",
            remark=row.remark or "",
            createBy=row.create_by or "",
            createTime=row.create_time.strftime("%Y-%m-%d %H:%M:%S") if row.create_time else "",
            updateTime=row.update_time.strftime("%Y-%m-%d %H:%M:%S") if row.update_time else "",
        )
