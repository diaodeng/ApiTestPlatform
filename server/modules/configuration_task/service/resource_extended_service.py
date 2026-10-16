"""资源扩展服务：SFTP 上传、下载回传、删除与引用保护。

方法为异步实现；SFTP 属 paramiko 同步网络 IO，内部统一经 run_in_threadpool
执行，禁止直接运行在事件循环上。SFTP 文件正文不进入资源记录或日志；
下载回传响应只含 Base64 与元数据。
"""

import base64
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi.concurrency import run_in_threadpool
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_qtr.service.agent_file_transfer_service import AgentFileTransferService
from modules.configuration_task.dao.resource_dao import ResourceDao
from modules.configuration_task.dao.stage_artifact_dao import TaskArtifactDao
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.vo.resource_vo import (
    ResourceDeleteModel,
    ResourceDetailModel,
    ResourceDownloadModel,
    ResourceSftpCreateModel,
    ResourceSftpUploadModel,
)
from modules.configuration_task.util.sftp_provider import (
    SftpProvider,
    SftpProviderError,
    resolve_sftp_config,
)
from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.util.credential_secret_util import decrypt_secret

# 引用保护检查上限：超过该数量的引用拒绝删除并提示先清理产物。
MAX_REFERENCE_CHECK = 200
RUN_REPORTS_DIR = Path("storage") / "configuration-task-reports"
_SERVER_REPORT_KEY = re.compile(r"^reports/(\d+)/(\w{16})$")
# Base64 内联产物（失败步骤截图）在服务端的落盘定位键：artifacts/{run}/{type}/{idx}_{sha16}
_SERVER_INLINE_ARTIFACT_KEY = re.compile(r"^artifacts/(\d+)/([a-z_]+)/(\d+_[0-9a-f]{16})$")


class ResourceDownloadError(RuntimeError):
    """Agent 资源读取失败，code 为稳定错误码，message 面向用户脱敏。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class ResourceExtendedResult:
    """资源扩展操作结果。"""

    is_success: bool
    message: str
    result: Any = None


class ResourceExtendedService:
    """SFTP Provider 资源上传、下载回传与删除保护。"""

    # ---------- SFTP 上传 ----------

    @classmethod
    async def upload_sftp_resource(
        cls,
        db: AsyncSession,
        model: ResourceSftpCreateModel,
        upload: ResourceSftpUploadModel,
        current_user: CurrentUserModel,
    ) -> ResourceExtendedResult:
        """上传文件到 SFTP 并登记资源；先写远端成功再写数据库。"""
        user = current_user.user
        operator = user.user_name if user else "system"
        try:
            import base64 as _base64

            content = _base64.b64decode(upload.data.encode("ascii"), validate=True)
        except Exception:
            return ResourceExtendedResult(False, "文件正文必须是合法 Base64")
        sha256 = hashlib.sha256(content).hexdigest()

        binding, credential, secret = await cls._resolve_sftp_credential(db, model.credential_binding_id)
        if isinstance(binding, str):
            return ResourceExtendedResult(False, binding)

        object_key = model.object_key
        try:
            # paramiko 是同步网络 IO，必须丢进线程池执行，否则会冻结整个事件循环。
            await run_in_threadpool(cls._sftp_transfer, secret, "upload", object_key, content)
        except SftpProviderError as exc:
            logger.warning(
                f"SFTP 资源上传失败: objectKey={object_key}, code={exc.code}, operator={operator}"
            )
            return ResourceExtendedResult(False, exc.args[0] if exc.args else "SFTP 上传失败")

        # 远端已写入，登记资源；唯一身份冲突回查返回已有资源。
        existing = await ResourceDao.get_by_identity(db, model.agent_code, object_key, model.version)
        if existing:
            return ResourceExtendedResult(True, "资源已存在", cls._detail(db, existing))
        now = datetime.now()
        try:
            row = await ResourceDao.add_resource(
                db,
                {
                    "provider_type": "sftp",
                    "provider_execution_side": "server",
                    "agent_code": model.agent_code,
                    "object_key": object_key,
                    "original_file_name": model.original_file_name,
                    "mime_type": model.mime_type,
                    "file_size": len(content),
                    "checksum_algorithm": "sha256",
                    "sha256": sha256,
                    "version": model.version,
                    "status": "READY",
                    "expires_at": model.expires_at,
                    "create_by": operator,
                    "create_time": now,
                    "update_by": operator,
                    "update_time": now,
                    "last_audit_at": now,
                    "audit_message": f"SFTP 资源上传登记（凭证绑定 {binding.binding_id}）",
                    "remark": model.remark or "",
                },
            )
            await db.commit()
            # 审计绑定 ID 写入独立可解析字段：重用 audit_message 拼接会被自然语言破坏，
            # 这里在提交后把绑定 ID 追加到 remark 之外的 audit 摘要里（格式受控）。
            await ResourceDao.update_resource(
                db,
                row.resource_id,
                {"audit_message": f"SFTP_UPLOAD|bindingId={binding.binding_id}|operator={operator}"},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            existing = await ResourceDao.get_by_identity(db, model.agent_code, object_key, model.version)
            if existing:
                return ResourceExtendedResult(True, "资源已存在", cls._detail(db, existing))
            raise
        logger.info(
            f"SFTP 资源上传登记成功: resource_id={row.resource_id}, objectKey={object_key}, "
            f"size={len(content)}, operator={operator}"
        )
        return ResourceExtendedResult(True, "SFTP 资源上传成功", cls._detail(db, row))

    # ---------- 下载回传 ----------

    @classmethod
    async def download_resource(
        cls,
        db: AsyncSession,
        resource_id: int,
        current_user: CurrentUserModel,
    ) -> ResourceExtendedResult:
        """按资源 Provider 下载文件内容：SFTP 走服务端，agent_local 走 Agent file_read 命令。

        本方法只处理 SFTP 与通用校验；agent_local 资源由异步调用方先取 Agent
        内容（同样走本服务 `_load_agent_resource_content` 的同步实现）。
        """
        operator, is_admin = cls._operator_scope(current_user)
        row = await ResourceDao.get_visible_resource(db, resource_id, operator, is_admin)
        if not row:
            return ResourceExtendedResult(False, "资源不存在")
        if row.status not in {"READY"}:
            return ResourceExtendedResult(False, f"资源当前状态不允许下载：{row.status}")
        if row.expires_at and row.expires_at <= datetime.now():
            return ResourceExtendedResult(False, "资源已过期")
        try:
            content = await cls.read_resource_content(db, row, operator)
        except ResourceDownloadError as exc:
            return ResourceExtendedResult(False, exc.args[0] if exc.args else "资源读取失败")

        actual_sha256 = hashlib.sha256(content).hexdigest()
        if actual_sha256 != row.sha256:
            logger.warning(f"SFTP 资源下载校验不一致: resource_id={resource_id}")
            return ResourceExtendedResult(False, "文件校验失败，远端内容与登记摘要不一致")
        response = ResourceDownloadModel(
            resourceId=str(row.resource_id),
            originalFileName=row.original_file_name,
            mimeType=row.mime_type,
            fileSize=len(content),
            sha256=actual_sha256,
            data=base64.b64encode(content).decode("ascii"),
        )
        logger.info(f"资源下载回传成功: resource_id={resource_id}, size={len(content)}, operator={operator}")
        return ResourceExtendedResult(True, "下载成功", response)

    # ---------- 删除与引用保护 ----------

    @classmethod
    async def delete_resource(
        cls,
        db: AsyncSession,
        resource_id: int,
        model: ResourceDeleteModel,
        current_user: CurrentUserModel,
    ) -> ResourceExtendedResult:
        """删除资源：带引用保护，DELETING → DELETED 状态机，按 Provider 清理文件。"""
        operator, is_admin = cls._operator_scope(current_user)
        row = await ResourceDao.get_visible_resource(db, resource_id, operator, is_admin)
        if not row:
            return ResourceExtendedResult(False, "资源不存在")
        if row.status in {"DELETING", "DELETED"}:
            return ResourceExtendedResult(False, f"资源正在删除或已删除：{row.status}")

        references = await TaskArtifactDao.list_artifacts_by_resource(db, resource_id, limit=MAX_REFERENCE_CHECK + 1)
        if references and not model.force:
            return ResourceExtendedResult(
                False,
                f"资源被 {len(references)} 条运行产物引用，不能直接删除；请先清理相关运行记录或使用管理员强制删除",
            )
        if references and model.force and not is_admin:
            return ResourceExtendedResult(False, "强制删除被引用资源需要管理员权限")

        # 先置 DELETING 再清理文件，最后 DELETED；文件清理失败保留 DELETING 供重试。
        await ResourceDao.update_resource(
            db,
            resource_id,
            {
                "status": "DELETING",
                "last_audit_at": datetime.now(),
                "audit_message": f"资源删除受理（operator={operator}, force={model.force}）",
                "update_by": operator,
            },
        )
        await db.commit()

        file_error = await cls._delete_provider_file(db, row)
        now = datetime.now()
        if file_error:
            await ResourceDao.update_resource(
                db,
                resource_id,
                {
                    "last_audit_at": now,
                    "audit_message": f"远端文件清理失败，保留 DELETING 等待重试: {file_error}",
                    "update_by": operator,
                },
            )
            await db.commit()
            logger.warning(f"资源删除时远端文件清理失败: resource_id={resource_id}, error={file_error}")
            return ResourceExtendedResult(False, f"资源已标记删除但远端文件清理失败：{file_error}")

        await ResourceDao.update_resource(
            db,
            resource_id,
            {
                "status": "DELETED",
                "deleted_at": now,
                "error_code": "",
                "error_message": "",
                "last_audit_at": now,
                "audit_message": f"资源删除完成（reason={model.reason or '未填写'}）",
                "update_by": operator,
            },
        )
        await db.commit()
        logger.warning(
            f"资源已删除: resource_id={resource_id}, operator={operator}, force={model.force}, "
            f"references={len(references)}"
        )
        refreshed = await ResourceDao.get_resource(db, resource_id)
        return ResourceExtendedResult(True, "资源删除完成", cls._detail(db, refreshed))

    # ---------- 内部工具 ----------

    @staticmethod
    def _operator_scope(current_user: CurrentUserModel) -> tuple[str, bool]:
        """提取操作者与管理员标识。"""
        user = current_user.user
        return (user.user_name if user else "system", bool(user and getattr(user, "admin", False)))

    @staticmethod
    async def _resolve_sftp_credential(db: AsyncSession, binding_id_text: str):
        """解析 SFTP 凭证绑定；返回 (binding, credential, secret) 或错误文本。"""
        try:
            binding_id = int(binding_id_text)
        except (TypeError, ValueError):
            return "credentialBindingId 不合法", None, None
        binding = await CredentialDao.get_binding(db, binding_id)
        if not binding or not binding.enabled:
            return "SFTP 凭证绑定不存在或未启用", None, None
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if not credential or not credential.enabled:
            return "绑定的凭证不存在或未启用", None, None
        if credential.expire_time and credential.expire_time <= datetime.now():
            return "SFTP 凭证已到期，请先刷新或更新", None, None
        try:
            secret = decrypt_secret(credential.secret_cipher_text)
        except Exception as exc:
            logger.warning(f"SFTP 凭证解密失败: binding_id={binding_id}, error_type={exc.__class__.__name__}")
            return "SFTP 凭证密文无法解密，请重新配置", None, None
        return binding, credential, secret

    @staticmethod
    def _extract_binding_id(row: ResourceObject) -> str:
        """从资源审计摘要中提取凭证绑定 ID（格式：SFTP_UPLOAD|bindingId=123|operator=xx）。"""
        message = row.audit_message or ""
        marker = "bindingId="
        if marker in message:
            tail = message.split(marker, 1)[1]
            digits = ""
            for char in tail:
                if char.isdigit():
                    digits += char
                else:
                    break
            return digits
        return ""

    @classmethod
    async def read_resource_content(cls, db: AsyncSession, row: ResourceObject, operator: str) -> bytes:
        """按资源执行侧读取正文，供资源下载和产物受控访问共同使用。"""
        if row.provider_type == "sftp":
            binding_id = cls._extract_binding_id(row)
            if not binding_id:
                raise ResourceDownloadError("SFTP_BINDING_MISSING", "资源缺少 SFTP 凭证绑定信息")
            binding, _credential, secret = await cls._resolve_sftp_credential(db, binding_id)
            if isinstance(binding, str):
                raise ResourceDownloadError("SFTP_CREDENTIAL_INVALID", binding)
            try:
                # paramiko 是同步网络 IO，必须丢进线程池执行，否则会冻结整个事件循环。
                return await run_in_threadpool(cls._sftp_transfer, secret, "download", row.object_key)
            except SftpProviderError as exc:
                raise ResourceDownloadError(
                    exc.code or "SFTP_READ_FAILED",
                    exc.args[0] if exc.args else "SFTP 资源读取失败",
                ) from exc
            except Exception as exc:
                raise ResourceDownloadError("SFTP_READ_FAILED", "SFTP 资源读取失败") from exc
        if row.provider_execution_side == "server":
            return cls._read_server_report(row)
        return await cls._read_agent_resource(row, operator)

    @classmethod
    def _read_server_report(cls, row: ResourceObject) -> bytes:
        """从固定目录读取服务端侧资源：Word 报告或落盘的 Base64 内联产物。

        报告键形如 reports/{run}/{sha16}.doc；内联产物键形如
        artifacts/{run}/{type}/{idx}_{sha16}.png。禁止信任任意 remark 路径。
        """
        match = _SERVER_REPORT_KEY.fullmatch(row.object_key or "")
        if match:
            report_path = RUN_REPORTS_DIR / f"{match.group(1)}_{match.group(2)}.doc"
        else:
            inline_match = _SERVER_INLINE_ARTIFACT_KEY.fullmatch(row.object_key or "")
            if not inline_match:
                raise ResourceDownloadError("REPORT_KEY_INVALID", "服务端报告定位键不合法")
            report_path = (
                RUN_REPORTS_DIR
                / "inline-artifacts"
                / inline_match.group(1)
                / inline_match.group(2)
                / f"{inline_match.group(3)}.png"
            )
        try:
            resolved_root = RUN_REPORTS_DIR.resolve()
            resolved_path = report_path.resolve()
        except OSError as exc:
            raise ResourceDownloadError("REPORT_PATH_INVALID", "服务端报告路径不可用") from exc
        if resolved_root not in resolved_path.parents or not resolved_path.is_file():
            raise ResourceDownloadError("REPORT_NOT_FOUND", "服务端报告不存在")
        try:
            return resolved_path.read_bytes()
        except OSError as exc:
            raise ResourceDownloadError("REPORT_READ_FAILED", "服务端报告读取失败") from exc

    @classmethod
    async def _read_agent_resource(cls, row: ResourceObject, operator: str) -> bytes:
        """通过 Agent 受控 file_read 读取正文，并携带登记摘要进行二次校验。"""
        parts = (row.object_key or "").split("/")
        if len(parts) != 2 or parts[0] != "resources" or not parts[1]:
            raise ResourceDownloadError("OBJECT_KEY_INVALID", "Agent 资源定位键不合法")
        command_result = await AgentFileTransferService.send_command_async(
            row.agent_code,
            "file_read",
            {
                "resource_id": parts[1],
                "expected_size": row.file_size,
                "expected_sha256": row.sha256,
            },
            timeout_seconds=60,
        )
        if not command_result.success:
            raise ResourceDownloadError(
                command_result.error_code or "AGENT_READ_FAILED",
                command_result.error_message or "Agent 资源读取失败",
            )
        data_text = str(command_result.data.get("data") or "")
        try:
            content = base64.b64decode(data_text.encode("ascii"), validate=True)
        except Exception as exc:
            raise ResourceDownloadError("AGENT_READ_INVALID", "Agent 返回的文件内容不合法") from exc
        logger.info(f"Agent 资源读取成功: resource_id={row.resource_id}, size={len(content)}, operator={operator}")
        return content

    @classmethod
    async def _delete_provider_file(cls, db: AsyncSession, row: ResourceObject) -> str:
        """按 Provider 清理远端文件；返回错误文本或空串。"""
        if row.provider_type == "sftp":
            binding_id = cls._extract_binding_id(row)
            if not binding_id:
                return "缺少 SFTP 凭证绑定信息"
            binding, _credential, secret = await cls._resolve_sftp_credential(db, binding_id)
            if isinstance(binding, str):
                return binding
            try:
                # paramiko 是同步网络 IO，必须丢进线程池执行，否则会冻结整个事件循环。
                await run_in_threadpool(cls._sftp_transfer, secret, "delete", row.object_key)
            except SftpProviderError as exc:
                return exc.args[0] if exc.args else "SFTP 删除失败"
            return ""
        # agent_local：通过 Agent file_delete 命令清理受控文件。
        parts = (row.object_key or "").split("/")
        if len(parts) != 2 or parts[0] != "resources" or not parts[1]:
            return "Agent 资源定位键不合法"
        command_result = await AgentFileTransferService.send_command_async(
            row.agent_code,
            "file_delete",
            {"resource_id": parts[1]},
            timeout_seconds=30,
        )
        if not command_result.success:
            return command_result.error_message or "Agent 资源删除失败"
        return ""

    @staticmethod
    def _sftp_transfer(secret: str, action: str, object_key: str, content: bytes | None = None) -> bytes | None:
        """线程池内执行的同步 SFTP 操作。

        :param secret: 已解密的 SFTP 凭证
        :param action: 操作类型，upload / download / delete
        :param object_key: 远端对象定位键
        :param content: upload 时的文件正文；download 返回正文，其余动作返回 None
        :return: download 返回文件正文，其余返回 None
        """
        with SftpProvider(resolve_sftp_config(secret)) as provider:
            if action == "upload":
                provider.upload(object_key, content or b"")
                return None
            if action == "download":
                return provider.download(object_key)
            if action == "delete":
                provider.delete(object_key)
                return None
            raise ValueError(f"不支持的 SFTP 操作类型: {action}")

    @staticmethod
    def _detail(db: AsyncSession, row: ResourceObject | None) -> ResourceDetailModel | None:
        """复用资源服务详情转换。"""
        from modules.configuration_task.service.resource_service import ResourceService

        return ResourceService.to_detail_model(row)
