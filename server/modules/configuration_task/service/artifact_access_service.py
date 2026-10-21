"""配置任务运行产物受控访问服务。"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_qtr.service.agent_file_transfer_service import AgentFileTransferService
from modules.configuration_task.dao.artifact_access_audit_dao import (
    ConfigurationTaskArtifactAccessAuditDao,
)
from modules.configuration_task.dao.resource_dao import ResourceDao
from modules.configuration_task.dao.stage_artifact_dao import TaskArtifactDao
from modules.configuration_task.dao.task_dao import ConfigurationTaskDao, ConfigurationTaskRunDao
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.vo.task_vo import ArtifactModel
from modules.configuration_task.service.artifact_service import (
    ConfigurationTaskArtifactService,
    _parse_agent_expires,
)
from modules.configuration_task.service.resource_extended_service import (
    ResourceDownloadError,
    ResourceExtendedService,
)

SAFE_PREVIEW_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "text/plain",
    "application/json",
}
_SAFE_FILE_NAME = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff ]+")


@dataclass
class ArtifactContent:
    """已完成权限和摘要校验的产物正文。"""

    artifact_id: int
    file_name: str
    mime_type: str
    file_size: int
    sha256: str
    content: bytes
    disposition: str


@dataclass
class ArtifactAccessResult:
    """产物访问结果；失败时不携带文件正文。"""

    is_success: bool
    message: str
    result: ArtifactContent | None = None
    error_code: str = ""


class ConfigurationTaskArtifactAccessService:
    """按 artifact_id 提供预览和下载，禁止以 resource_id 或 object_key 授权。"""

    @classmethod
    async def access_artifact(
        cls,
        db: AsyncSession,
        artifact_id: int,
        current_user: CurrentUserModel,
        action: str,
    ) -> ArtifactAccessResult:
        """读取产物正文并记录访问审计；action 只允许 preview/download。"""
        operator, is_admin = cls._operator_scope(current_user)
        if action not in {"preview", "download"}:
            return ArtifactAccessResult(False, "产物访问动作不支持", error_code="ACTION_INVALID")

        artifact = await TaskArtifactDao.get_artifact(db, artifact_id)
        if not artifact:
            result = ArtifactAccessResult(False, "产物不存在", error_code="ARTIFACT_NOT_FOUND")
            await cls._audit(db, artifact_id, None, None, action, operator, result)
            return result
        run = await ConfigurationTaskRunDao.get_run(db, artifact.task_run_id)
        task = await ConfigurationTaskDao.get_task(db, run.task_id) if run else None
        resource = await ResourceDao.get_resource(db, artifact.resource_id)
        if not run or not task:
            result = ArtifactAccessResult(False, "产物所属运行不存在", error_code="RUN_NOT_FOUND")
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        if not cls._can_access(operator, is_admin, task, run, artifact, resource):
            result = ArtifactAccessResult(False, "无权访问该运行产物", error_code="ACCESS_DENIED")
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        if not resource or resource.resource_id != artifact.resource_id:
            result = ArtifactAccessResult(False, "产物资源不存在", error_code="RESOURCE_NOT_FOUND")
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        consistency_error = cls._validate_consistency(artifact, resource)
        if consistency_error:
            result = ArtifactAccessResult(False, consistency_error[1], error_code=consistency_error[0])
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        if action == "preview" and artifact.mime_type not in SAFE_PREVIEW_MIME_TYPES:
            result = ArtifactAccessResult(
                False,
                "该 MIME 类型不支持在线预览，请使用下载",
                error_code="PREVIEW_UNSUPPORTED",
            )
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        if artifact.availability_status != "ONLINE" or resource.status != "READY":
            # 登记时 Agent 离线/探测超时的产物，Agent 回线后文件其实还在，
            # 这里重新探测一次实现自愈；非离线类不可用（NOT_FOUND/摘要不符等）不重试。
            reprobe = await cls.reprobe_offline_artifact(db, artifact, resource)
            if reprobe:
                artifact.availability_status = "ONLINE"
                resource.status = "READY"
                resource.error_code = ""
                resource.error_message = ""
            else:
                result = ArtifactAccessResult(False, "产物当前不可取回", error_code="ARTIFACT_UNAVAILABLE")
                await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
                return result
        if resource.expires_at and resource.expires_at <= datetime.now():
            # Agent 侧保留时长（TTL）可配置延长：服务端已判过期不代表 Agent 已清理，
            # 访问时重探测一次，Agent 返回有效即按响应中的最新 expires 恢复后继续读取。
            reprobe = await cls._reprobe_expired_agent_resource(db, artifact, resource)
            if not reprobe:
                result = ArtifactAccessResult(False, "产物资源已过期", error_code="RESOURCE_EXPIRED")
                await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
                return result

        try:
            content = await cls._read_content(db, resource, operator)
        except ResourceDownloadError as exc:
            await cls._converge_not_found_resource(db, artifact, resource, exc, operator)
            result = ArtifactAccessResult(False, str(exc), error_code=exc.code)
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        actual_sha256 = hashlib.sha256(content).hexdigest()
        if len(content) != artifact.file_size or actual_sha256 != artifact.sha256:
            result = ArtifactAccessResult(
                False,
                "文件校验失败，正文与产物登记摘要不一致",
                error_code="CHECKSUM_MISMATCH",
            )
            await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
            return result
        file_name = cls._safe_file_name(artifact.original_file_name, artifact.artifact_id)
        result = ArtifactAccessResult(
            True,
            "产物读取成功",
            ArtifactContent(
                artifact_id=artifact.artifact_id,
                file_name=file_name,
                mime_type=artifact.mime_type or resource.mime_type or "application/octet-stream",
                file_size=len(content),
                sha256=actual_sha256,
                content=content,
                disposition="inline" if action == "preview" else "attachment",
            ),
        )
        await cls._audit(db, artifact_id, artifact.task_run_id, artifact.resource_id, action, operator, result)
        logger.info(f"配置任务产物访问成功: artifact_id={artifact_id}, action={action}, operator={operator}")
        return result

    @classmethod
    async def list_artifacts(
        cls,
        db: AsyncSession,
        task_run_id: int,
        current_user: CurrentUserModel,
    ) -> tuple[bool, str, list[ArtifactModel]]:
        """按任务/运行归属查询产物，避免仅凭 taskRunId 泄露元数据。"""
        operator, is_admin = cls._operator_scope(current_user)
        run = await ConfigurationTaskRunDao.get_run(db, task_run_id)
        task = await ConfigurationTaskDao.get_task(db, run.task_id) if run else None
        if not run or not task:
            return False, "运行记录不存在", []
        if not cls._can_access(operator, is_admin, task, run, None, None):
            return False, "无权查询该运行产物", []
        rows = await TaskArtifactDao.list_artifacts(db, task_run_id)
        return True, "产物查询成功", [ConfigurationTaskArtifactService.to_artifact_model(row) for row in rows]

    @staticmethod
    def _operator_scope(current_user: CurrentUserModel) -> tuple[str, bool]:
        """提取操作者和管理员范围。"""
        user = current_user.user
        return user.user_name if user else "system", bool(user and getattr(user, "admin", False))

    @staticmethod
    def _can_access(operator: str, is_admin: bool, task, run, artifact, resource) -> bool:
        """按任务/运行/产物/资源归属判断访问范围，管理员可跨范围访问。"""
        if is_admin:
            return True
        owners = {
            str(getattr(task, "create_by", "") or ""),
            str(getattr(run, "create_by", "") or ""),
            str(getattr(artifact, "create_by", "") or ""),
            str(getattr(resource, "create_by", "") or "") if resource else "",
        }
        owners.discard("")
        return bool(operator and operator in owners)

    @staticmethod
    def _validate_consistency(artifact, resource) -> tuple[str, str] | None:
        """确认产物引用和资源索引的关键元数据一致。"""
        checks = (
            (artifact.file_size, resource.file_size, "SIZE_MISMATCH", "产物与资源大小不一致"),
            (artifact.sha256.lower(), resource.sha256.lower(), "CHECKSUM_MISMATCH", "产物与资源摘要不一致"),
            (artifact.mime_type, resource.mime_type, "METADATA_MISMATCH", "产物与资源 MIME 不一致"),
            (artifact.agent_code, resource.agent_code, "METADATA_MISMATCH", "产物与资源 Agent 归属不一致"),
            (artifact.object_key, resource.object_key, "METADATA_MISMATCH", "产物与资源定位键不一致"),
        )
        for actual, expected, code, message in checks:
            if actual != expected:
                return code, message
        return None

    @staticmethod
    async def _read_content(db: AsyncSession, resource: ResourceObject, operator: str) -> bytes:
        """按资源执行侧分流读取正文，不向调用方暴露本地路径。"""
        return await ResourceExtendedService.read_resource_content(db, resource, operator)

    @classmethod
    async def reprobe_offline_artifact(cls, db: AsyncSession, artifact, resource) -> bool:
        """对登记时因 Agent 离线/探测超时标记不可用的产物重新探测。

        探测成功则把产物与资源状态恢复为可用并落库；失败保持原状态。
        针对 availability 为 AGENT_OFFLINE 的 agent_local 产物：文件本体
        仍在 Agent 受控目录，Agent 回线后 file_stat 校验通过即可取回；
        服务端已被过期清理任务收敛为 EXPIRED 的 agent_local 资源同样允许
        重探测（Agent 侧保留时长延长后文件其实还在，见 _reprobe_expired_agent_resource）。
        NOT_FOUND/FAILED 不自愈——Agent 已明确报告文件不存在。
        供预览/下载访问链路和报告嵌图链路共用，公开方法便于跨服务复用。
        """
        if artifact.availability_status != "AGENT_OFFLINE":
            return False
        if (resource.provider_type or "agent_local") != "agent_local":
            return False
        if resource.status not in {"READY", "FAILED", "EXPIRED"}:
            return False
        command_result = await cls._probe_agent_file(artifact, resource)
        if not command_result:
            return False
        now = datetime.now()
        await ResourceDao.update_resource(
            db,
            resource.resource_id,
            {
                "status": "READY",
                "error_code": "",
                "error_message": "",
                "last_audit_at": now,
                "audit_message": "产物访问时重探测恢复可用",
                "update_by": "system",
            },
        )
        await TaskArtifactDao.update_artifact(
            db,
            artifact.artifact_id,
            {"availability_status": "ONLINE"},
        )
        await db.commit()
        logger.info(
            f"产物重探测成功，已恢复可用: artifact_id={artifact.artifact_id}, "
            f"resource_id={resource.resource_id}"
        )
        return True

    @staticmethod
    async def _probe_agent_file(artifact, resource):
        """按产物/资源元数据对 Agent 执行 file_stat 校验，通过返回响应，失败返回 None。"""
        object_key = str(artifact.object_key or resource.object_key or "")
        parts = object_key.split("/")
        agent_resource_id = parts[1] if len(parts) == 2 else ""
        if not agent_resource_id:
            return None
        command_result = await AgentFileTransferService.send_command_async(
            artifact.agent_code or resource.agent_code,
            "file_stat",
            {
                "resource_id": agent_resource_id,
                "expected_size": artifact.file_size,
                "expected_sha256": artifact.sha256,
            },
            timeout_seconds=30,
        )
        if not command_result.success:
            logger.info(
                f"产物重探测失败，保持不可用状态: artifact_id={artifact.artifact_id}, "
                f"error_code={command_result.error_code}"
            )
            return None
        actual_size = int(command_result.data.get("size") or 0)
        actual_sha256 = str(command_result.data.get("sha256") or "").lower()
        if actual_size != artifact.file_size or actual_sha256 != artifact.sha256.lower():
            logger.warning(
                f"产物重探测元数据不一致，保持不可用状态: artifact_id={artifact.artifact_id}"
            )
            return None
        return command_result

    @classmethod
    async def _reprobe_expired_agent_resource(cls, db: AsyncSession, artifact, resource) -> bool:
        """服务端已判过期的 agent_local 资源访问时重探测，Agent 仍有效则同步过期时间。

        适配"Agent 端保留时长延长后，服务端存量 expires_at 仍为旧值"的场景：
        file_stat 校验通过时把响应中的最新 expires 写回服务端 expires_at 并恢复
        READY，本次访问继续放行；失败（Agent 也已清理/元数据不符）保持过期判定。
        """
        if (resource.provider_type or "agent_local") != "agent_local":
            return False
        if (resource.provider_execution_side or "agent") != "agent":
            return False
        command_result = await cls._probe_agent_file(artifact, resource)
        if not command_result:
            return False
        now = datetime.now()
        update_values = {
            "status": "READY",
            "error_code": "",
            "error_message": "",
            "last_audit_at": now,
            "audit_message": "过期资源访问时重探测仍有效，按 Agent 最新过期时间恢复",
            "update_by": "system",
        }
        agent_expires = str(command_result.data.get("expires") or "").strip()
        if agent_expires:
            parsed = _parse_agent_expires(agent_expires)
            if parsed:
                update_values["expires_at"] = parsed
                resource.expires_at = parsed
        await ResourceDao.update_resource(db, resource.resource_id, update_values)
        await db.commit()
        logger.info(
            f"过期资源重探测仍有效，已恢复: resource_id={resource.resource_id}, "
            f"agent_expires={agent_expires or '未知'}"
        )
        return True

    @classmethod
    async def _converge_not_found_resource(
        cls, db: AsyncSession, artifact, resource, exc: ResourceDownloadError, operator: str
    ) -> None:
        """Agent 报告资源不存在时把资源与产物状态收敛为不可用。

        此前资源恒 READY/ONLINE，Agent 端 TTL 清理删除文件后每次访问都会
        反复打 Agent；这里按错误语义一次性收敛（仅针对 Agent 确认文件不存在
        的 RESOURCE_NOT_FOUND，传输类/其他错误不收敛），落库失败不覆盖访问结果。
        """
        if exc.code != "RESOURCE_NOT_FOUND":
            return
        if (resource.provider_execution_side or "agent") != "agent":
            return
        try:
            now = datetime.now()
            await ResourceDao.update_resource(
                db,
                resource.resource_id,
                {
                    "status": "FAILED",
                    "error_code": "RESOURCE_NOT_FOUND",
                    "error_message": str(exc)[:500],
                    "last_audit_at": now,
                    "audit_message": "Agent 报告资源不存在，访问时收敛标记",
                    "update_by": operator,
                },
            )
            await TaskArtifactDao.update_artifact(
                db,
                artifact.artifact_id,
                {"availability_status": "NOT_FOUND"},
            )
            await db.commit()
            logger.info(
                f"产物资源已被 Agent 清理，状态已收敛: artifact_id={artifact.artifact_id}, "
                f"resource_id={resource.resource_id}"
            )
        except Exception as converge_exc:
            await db.rollback()
            logger.warning(f"产物资源状态收敛失败: artifact_id={artifact.artifact_id}, error={converge_exc}")

    @staticmethod
    def _safe_file_name(file_name: str, artifact_id: int) -> str:
        """生成不含路径分隔符和控制字符的下载文件名。"""
        name = Path(file_name or "").name
        name = _SAFE_FILE_NAME.sub("_", name).strip(" .")
        return name[:180] or f"artifact-{artifact_id}"

    @staticmethod
    async def _audit(
        db: AsyncSession,
        artifact_id: int,
        task_run_id: int | None,
        resource_id: int | None,
        action: str,
        operator: str,
        result: ArtifactAccessResult,
    ) -> None:
        """写入脱敏访问审计，失败不覆盖原始访问结果。"""
        try:
            await ConfigurationTaskArtifactAccessAuditDao.add_audit(
                db,
                {
                    "artifact_id": artifact_id,
                    "task_run_id": task_run_id,
                    "resource_id": resource_id,
                    "action": action,
                    "operator": operator,
                    "success": result.is_success,
                    "error_code": result.error_code,
                    "audit_message": result.message[:500],
                },
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.warning(f"产物访问审计写入失败: artifact_id={artifact_id}, action={action}, error={exc}")

