from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.dao.ai_provider_model_dao import AiProviderModelDao
from module_admin.entity.vo.ai_provider_vo import (
    AiProviderModelCatalogItemModel,
    ProviderModelOptionModel,
)
from module_admin.service.ai_provider_protocol_service import AiProviderProtocolService
from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService
from utils.log_util import logger


class AiProviderModelCatalogService:
    """AI Provider模型目录查询与刷新服务。"""

    @classmethod
    def list_models(cls, db: Session, provider_id: int) -> list[AiProviderModelCatalogItemModel]:
        """
        查询已保存Provider的模型目录缓存。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :return: 模型目录列表
        """
        if not AiProviderDao.get_ai_provider_by_id(db, provider_id):
            raise ValueError("Provider不存在")
        models = AiProviderModelDao.list_provider_models(db, provider_id)
        return [AiProviderModelCatalogItemModel.model_validate(item) for item in models]

    @classmethod
    def list_all_models(cls, db: Session, provider_id: int) -> list[AiProviderModelCatalogItemModel]:
        """
        查询Provider所有模型目录（含已禁用），供管理页面使用。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :return: 模型目录全部列表
        """
        if not AiProviderDao.get_ai_provider_by_id(db, provider_id):
            raise ValueError("Provider不存在")
        models = AiProviderModelDao.list_provider_models_all(db, provider_id)
        return [AiProviderModelCatalogItemModel.model_validate(item) for item in models]

    @classmethod
    def list_model_options_by_provider_code(
        cls, db: Session, provider_code: str
    ) -> list[ProviderModelOptionModel]:
        """
        按Provider编码查询已启用模型下拉选项，供使用方页面选择模型。
        :param db: 数据库会话
        :param provider_code: Provider编码
        :return: 模型下拉选项列表
        """
        if not str(provider_code or "").strip():
            return []
        models = AiProviderModelDao.list_enabled_models_by_provider_code(db, provider_code)
        return [ProviderModelOptionModel(model_id=item.model_id, display_name=item.display_name) for item in models]

    @classmethod
    def refresh_and_persist_models(cls, db: Session, provider_id: int) -> list[AiProviderModelCatalogItemModel]:
        """
        从远端API拉取模型列表并持久化到数据库。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :return: 刷新后的模型目录全部列表
        """
        provider = AiProviderDao.get_ai_provider_by_id(db, provider_id)
        if not provider:
            raise ValueError("Provider不存在")
        if not bool(getattr(provider, "enabled", True)):
            raise ValueError("Provider已停用，无法刷新模型目录")
        try:
            remote_models = AiProviderProtocolService.discover_models(provider)
        except Exception as exc:
            logger.warning(f"Provider[{provider_id}]远端模型目录拉取失败: {exc}")
            raise ValueError(f"远端模型目录拉取失败: {exc}") from exc
        if not remote_models:
            raise ValueError("远端未返回任何模型")
        AiProviderModelDao.replace_remote_models(db, provider_id, remote_models)
        db.commit()
        logger.info(f"Provider[{provider_id}]模型目录已刷新，共{len(remote_models)}个远端模型")
        return cls.list_all_models(db, provider_id)

    @classmethod
    def add_manual_model(
        cls, db: Session, provider_id: int, model_id: str, display_name: str = ""
    ) -> AiProviderModelCatalogItemModel:
        """
        手动添加模型目录项。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        :param display_name: 展示名称
        :return: 新增的模型目录项
        """
        if not AiProviderDao.get_ai_provider_by_id(db, provider_id):
            raise ValueError("Provider不存在")
        model_id = str(model_id or "").strip()
        if not model_id:
            raise ValueError("模型标识不能为空")
        existing = AiProviderModelDao.get_provider_model_by_id(db, provider_id, model_id)
        if existing:
            raise ValueError(f"模型[{model_id}]已存在")
        model = AiProviderModelDao.add_provider_model(db, provider_id, model_id, str(display_name or "").strip())
        db.commit()
        return AiProviderModelCatalogItemModel.model_validate(model)

    @classmethod
    def toggle_model(
        cls, db: Session, provider_id: int, model_id: str, enabled: bool
    ) -> AiProviderModelCatalogItemModel:
        """
        启用/禁用模型目录项。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        :param enabled: 是否启用
        :return: 更新后的模型目录项
        """
        if not AiProviderDao.get_ai_provider_by_id(db, provider_id):
            raise ValueError("Provider不存在")
        found = AiProviderModelDao.toggle_provider_model(db, provider_id, model_id, enabled)
        if not found:
            raise ValueError(f"模型[{model_id}]不存在")
        db.commit()
        model = AiProviderModelDao.get_provider_model_by_id(db, provider_id, model_id)
        return AiProviderModelCatalogItemModel.model_validate(model)

    @classmethod
    def delete_manual_model(cls, db: Session, provider_id: int, model_id: str) -> None:
        """
        删除人工添加的模型目录项。
        :param db: 数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        """
        if not AiProviderDao.get_ai_provider_by_id(db, provider_id):
            raise ValueError("Provider不存在")
        deleted = AiProviderModelDao.delete_provider_model(db, provider_id, model_id)
        if not deleted:
            raise ValueError(f"模型[{model_id}]不存在或不允许删除（仅支持删除人工添加的模型）")
        db.commit()


    # ------------------------------------------------------------------
    # 批10 异步化：异步主方法（语义与同步版一致）
    # ------------------------------------------------------------------

    @classmethod
    async def list_models_async(cls, db: AsyncSession, provider_id: int) -> list[AiProviderModelCatalogItemModel]:
        """
        查询已保存Provider的模型目录缓存（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :return: 模型目录列表
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        models = await AiProviderModelDao.list_provider_models_async(db, provider_id)
        return [AiProviderModelCatalogItemModel.model_validate(item) for item in models]

    @classmethod
    async def list_all_models_async(cls, db: AsyncSession, provider_id: int) -> list[AiProviderModelCatalogItemModel]:
        """
        查询Provider所有模型目录（含已禁用）（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :return: 模型目录全部列表
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        models = await AiProviderModelDao.list_provider_models_all_async(db, provider_id)
        return [AiProviderModelCatalogItemModel.model_validate(item) for item in models]

    @classmethod
    async def list_model_options_by_provider_code_async(
        cls, db: AsyncSession, provider_code: str
    ) -> list[ProviderModelOptionModel]:
        """
        按Provider编码查询已启用模型下拉选项（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_code: Provider编码
        :return: 模型下拉选项列表
        """
        if not str(provider_code or "").strip():
            return []
        models = await AiProviderModelDao.list_enabled_models_by_provider_code_async(db, provider_code)
        return [ProviderModelOptionModel(model_id=item.model_id, display_name=item.display_name) for item in models]

    @classmethod
    async def refresh_and_persist_models_async(
        cls, db: AsyncSession, provider_id: int
    ) -> list[AiProviderModelCatalogItemModel]:
        """
        从远端API拉取模型列表并持久化到数据库（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :return: 刷新后的模型目录全部列表
        """
        provider = await AiProviderDao.get_ai_provider_by_id_async(db, provider_id)
        if not provider:
            raise ValueError("Provider不存在")
        if not bool(getattr(provider, "enabled", True)):
            raise ValueError("Provider已停用，无法刷新模型目录")
        try:
            remote_models = await AiProviderProtocolService.discover_models_async(provider)
        except Exception as exc:
            logger.warning(f"Provider[{provider_id}]远端模型目录拉取失败: {exc}")
            raise ValueError(f"远端模型目录拉取失败: {exc}") from exc
        if not remote_models:
            raise ValueError("远端未返回任何模型")
        await AiProviderModelDao.replace_remote_models_async(db, provider_id, remote_models)
        await db.commit()
        return await cls.list_all_models_async(db, provider_id)

    @classmethod
    async def add_manual_model_async(
        cls, db: AsyncSession, provider_id: int, model_id: str, display_name: str = ""
    ) -> AiProviderModelCatalogItemModel:
        """
        手动添加模型目录项（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        :param display_name: 展示名称
        :return: 新增的模型目录项
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        model_id = str(model_id or "").strip()
        if not model_id:
            raise ValueError("模型标识不能为空")
        existing = await AiProviderModelDao.get_provider_model_by_id_async(db, provider_id, model_id)
        if existing:
            raise ValueError(f"模型[{model_id}]已存在")
        model = await AiProviderModelDao.add_provider_model_async(
            db, provider_id, model_id, str(display_name or "").strip()
        )
        await db.commit()
        return AiProviderModelCatalogItemModel.model_validate(model)

    @classmethod
    async def toggle_model_async(
        cls, db: AsyncSession, provider_id: int, model_id: str, enabled: bool
    ) -> AiProviderModelCatalogItemModel:
        """
        启用/禁用模型目录项（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        :param enabled: 是否启用
        :return: 更新后的模型目录项
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        found = await AiProviderModelDao.toggle_provider_model_async(db, provider_id, model_id, enabled)
        if not found:
            raise ValueError(f"模型[{model_id}]不存在")
        await db.commit()
        model = await AiProviderModelDao.get_provider_model_by_id_async(db, provider_id, model_id)
        return AiProviderModelCatalogItemModel.model_validate(model)

    @classmethod
    async def update_model_capability_async(
        cls,
        db: AsyncSession,
        provider_id: int,
        model_id: str,
        capability_overrides: dict | None,
    ) -> AiProviderModelCatalogItemModel:
        """
        更新模型目录项的能力覆盖配置（异步主方法）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        :param capability_overrides: 能力覆盖字典，None/空表示清空覆盖
        :return: 更新后的模型目录项
        :raises ValueError: Provider/模型不存在或配置非法时抛出
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        AiProviderCapabilityService.validate_runtime_config(capability_overrides=capability_overrides)
        row = await AiProviderModelDao.update_provider_model_capability_async(
            db, provider_id, model_id, capability_overrides or None
        )
        if row is None:
            raise ValueError(f"模型[{model_id}]不存在")
        await db.commit()
        logger.info(
            f"AI模型目录能力覆盖已更新: provider_id={provider_id}, model={model_id}, "
            f"capability_overrides={capability_overrides or None}"
        )
        return AiProviderModelCatalogItemModel.model_validate(row)

    @classmethod
    async def delete_manual_model_async(cls, db: AsyncSession, provider_id: int, model_id: str) -> None:
        """
        删除人工添加的模型目录项（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_id: Provider主键
        :param model_id: 模型标识
        """
        if not await AiProviderDao.get_ai_provider_by_id_async(db, provider_id):
            raise ValueError("Provider不存在")
        deleted = await AiProviderModelDao.delete_provider_model_async(db, provider_id, model_id)
        if not deleted:
            raise ValueError(f"模型[{model_id}]不存在或不允许删除（仅支持删除人工添加的模型）")
        await db.commit()
