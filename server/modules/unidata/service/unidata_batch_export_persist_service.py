"""批量导出产物向执行节点留档服务（二期）。

需求口径（2026-12-02 用户拍板）：批量导出产物除服务端 {server}/data/unidata_export
留存外，还应在**实际承接数据执行的 client_new 节点**留一份最终 ZIP，便于用户在本机
直接取用；留档保留时长与产物清理 TTL 同源（unidata.batchExport.fileRetainHours）。

实现方式（agent 零改动）：
- 复用 Agent 侧现成的受控资源库协议（requestType=7：file_publish_begin /
  file_chunk / file_publish_commit 三段式发布 + manifest 过期惰性清理）；
- 服务端把任务 COMPLETED 后的最终 ZIP 按 512KB 分片（Base64 + 分片 sha256）
  经 AgentFileTransferService 下发；agent 校验通过后原子落
  storage/resources/<resource_id> 并写 manifest；
- manifest 的 expires 由服务端按下发 TTL 计算，agent 端 cleanup_expired 到期
  自动删除，与服务端保留期一致。

灰度与失败语义：
- 老客户端（无 requestType=7 分支）返回「请求类型错误」前缀 → 留档标记 SKIPPED，
  不影响主链路；agent 离线/传输失败 → 留档标记 FAILED；仅执行节点代理类型
  （unidata_grid / unidata+use_agent_proxy）需要留档，网关直连类型本来就只落服务端；
- 留档是 best-effort：任何失败只写任务表 agent_persist 状态，不改任务终态、
  不发失败通知（用户可从服务端下载兜底）。

resource_id 命名：unidata-export-task-<task_id>（agent 侧正则 ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$
合法；同任务重复上传 commit 时按「已存在且 sha256 一致」幂等通过）。
"""
import base64
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from config.database import loop_bound_session_factory
from module_qtr.service.agent_file_transfer_service import AgentFileTransferService
from modules.unidata.dao.unidata_export_task_dao import UnidataExportTaskDao
from modules.unidata.service.unidata_batch_export_config_service import UnidataBatchExportConfigService
from modules.unidata.util.unidata_dialect_util import uses_agent_proxy
from modules.unidata.util.unidata_export_util import build_batch_export_download_filename
from utils.log_util import logger

# 文件分片大小（字节）：与 agent 侧 DEFAULT_CHUNK_LIMIT(512KB) 对齐——Base64 后 682KB
# 经 WebSocket 压缩分片通道下发（传输层自带 5KB request_chunk 切分），单命令不超时
PERSIST_CHUNK_SIZE = 512 * 1024
# 留档状态：PENDING(待留档) / DONE(已留档) / SKIPPED(客户端不支持) / FAILED(留档失败)
PERSIST_STATUS_DONE = "DONE"
PERSIST_STATUS_SKIPPED = "SKIPPED"
PERSIST_STATUS_FAILED = "FAILED"
# 老客户端无 requestType=7 分支时的固定拒绝前缀（agent_server 兜底分支文案）
_UNSUPPORTED_PREFIX = "请求类型错误"
# 单条命令超时：分片是纯落盘小命令，60s 足够；commit 含整文件 sha256 计算
_COMMAND_TIMEOUT_SECONDS = 60.0


class UnidataBatchExportPersistService:
    """批量导出产物向执行节点留档（best-effort，不影响任务终态）。"""

    @classmethod
    async def persist_completed_task_async(cls, task_id: int) -> None:
        """任务 COMPLETED 后留档入口：独立短会话读任务 → 判定是否需要留档 → 分片上传。

        实现过程：
        1. 读任务行：非 COMPLETED / 无产物文件 / 非执行节点代理类型 → 跳过；
        2. 确定承接节点：任务指定 agent_code 优先，否则用元信息里记录的节点；
        3. 按 TTL 计算 expires，三段式发布 ZIP；分片失败自动放弃（不留半成品，
           agent 侧 transfer TTL 30 分钟后自行清理 .part 临时文件）；
        4. 终态写任务表 agent_persist JSON（resourceId/size/sha256/agentCode 等）。
        :param task_id: 导出任务主键
        """
        async with loop_bound_session_factory()() as db:
            task = await UnidataExportTaskDao.get_task(db, task_id)
            if task is None or task.status != "COMPLETED" or not task.file_path:
                return
            source = await cls._resolve_source(db, task.source_code)
            if source is None or not uses_agent_proxy(source):
                # 网关直连类型：产物本来只落服务端，无需留档
                return
            agent_code = (getattr(task, "agent_code", "") or "").strip()
            if not agent_code:
                logger.info(f"批量导出留档跳过: task={task_id}, 未记录执行节点编码")
                return
            file_path = Path(task.file_path)
            if not file_path.exists():
                logger.warning(f"批量导出留档跳过: task={task_id}, 产物文件不存在 path={task.file_path}")
                return
            retain_hours = await UnidataBatchExportConfigService.get_file_retain_hours_async(db)
            await cls._persist_file_async(
                db,
                task_id=task_id,
                agent_code=agent_code,
                file_path=file_path,
                retain_hours=retain_hours,
                task_name=str(getattr(task, "task_name", "") or ""),
                create_time=getattr(task, "create_time", None),
            )

    # ------------------------------------------------------------------ 留档主体

    @classmethod
    async def _persist_file_async(
        cls,
        db: AsyncSession,
        *,
        task_id: int,
        agent_code: str,
        file_path: Path,
        retain_hours: int,
        task_name: str,
        create_time: datetime | None,
    ) -> None:
        """执行三段式发布：begin → 逐分片 chunk → commit，终态写任务表。"""
        content = file_path.read_bytes()
        file_size = len(content)
        file_sha256 = hashlib.sha256(content).hexdigest()
        resource_id = f"unidata-export-task-{task_id}"
        original_file_name = build_batch_export_download_filename(task_name, task_id, create_time)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=max(1, int(retain_hours)))
        transfer_id = f"persist-{task_id}-{uuid.uuid4().hex[:8]}"

        # 阶段一：begin（老客户端「请求类型错误」→ SKIPPED；其他失败 → FAILED）
        begin = await AgentFileTransferService.send_command_async(
            agent_code,
            "file_publish_begin",
            {
                "resource_id": resource_id,
                "transfer_id": transfer_id,
                "original_file_name": original_file_name,
                "mime_type": "application/zip",
                "size": file_size,
                "sha256": file_sha256,
                "version": 1,
                "expires": expires_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
            },
            timeout_seconds=_COMMAND_TIMEOUT_SECONDS,
        )
        if not begin.success:
            status = PERSIST_STATUS_SKIPPED if cls._is_unsupported(begin) else PERSIST_STATUS_FAILED
            await cls._write_persist_state_async(
                db,
                task_id,
                status=status,
                agent_code=agent_code,
                error=f"{begin.error_code or 'AGENT_BEGIN_FAILED'}: {begin.error_message}"[:500],
            )
            return

        # 阶段二：逐分片上传（512KB 分片 + 分片 sha256；失败直接终止，由 agent 侧
        # transfer TTL 兜底清理临时 .part，不留半成品资源）
        for index, offset in enumerate(range(0, file_size, PERSIST_CHUNK_SIZE)):
            chunk = content[offset : offset + PERSIST_CHUNK_SIZE]
            chunk_result = await AgentFileTransferService.send_command_async(
                agent_code,
                "file_chunk",
                {
                    "resource_id": resource_id,
                    "transfer_id": transfer_id,
                    "index": index,
                    "offset": offset,
                    "data": base64.b64encode(chunk).decode("ascii"),
                    "chunkSha256": hashlib.sha256(chunk).hexdigest(),
                },
                timeout_seconds=_COMMAND_TIMEOUT_SECONDS,
            )
            if not chunk_result.success:
                await cls._write_persist_state_async(
                    db,
                    task_id,
                    status=PERSIST_STATUS_FAILED,
                    agent_code=agent_code,
                    resource_id=resource_id,
                    error=(
                        f"AGENT_CHUNK_FAILED: 分片 {index} 上传失败"
                        f"（{chunk_result.error_code or ''} {chunk_result.error_message}）"
                    )[:500],
                )
                return

        # 阶段三：commit（agent 端整文件 sha256 校验通过后原子落盘并写 manifest）
        commit = await AgentFileTransferService.send_command_async(
            agent_code,
            "file_publish_commit",
            {"resource_id": resource_id, "transfer_id": transfer_id},
            timeout_seconds=_COMMAND_TIMEOUT_SECONDS,
        )
        if not commit.success:
            await cls._write_persist_state_async(
                db,
                task_id,
                status=PERSIST_STATUS_FAILED,
                agent_code=agent_code,
                resource_id=resource_id,
                error=f"AGENT_COMMIT_FAILED: {commit.error_message}"[:500],
            )
            return
        commit_data = commit.data if isinstance(commit.data, dict) else {}
        actual_size = int(commit_data.get("size") or commit_data.get("file_size") or file_size)
        await cls._write_persist_state_async(
            db,
            task_id,
            status=PERSIST_STATUS_DONE,
            agent_code=agent_code,
            resource_id=resource_id,
            resource_size=file_size,
            sha256=file_sha256,
            file_name=original_file_name,
            expires_at=expires_at,
            summary=f"{actual_size}字节已留档到执行节点 {agent_code}",
        )
        logger.info(
            f"批量导出产物已留档到执行节点: task={task_id}, agent={agent_code}, "
            f"resource={resource_id}, size={file_size}, ttlHours={retain_hours}"
        )

    # ------------------------------------------------------------------ 辅助

    @staticmethod
    def _is_unsupported(result: Any) -> bool:
        """判定是否老客户端不识别 requestType=7（灰度口径：SKIPPED 而非 FAILED）。"""
        return str(getattr(result, "error_message", "") or "").startswith(_UNSUPPORTED_PREFIX)

    @classmethod
    async def _resolve_source(cls, db: AsyncSession, source_code: str):
        """读数据源（留档判定用；数据源已被删除时返回 None 跳过留档）。"""
        try:
            from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService

            return await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        except ValueError:
            return None

    @classmethod
    async def _write_persist_state_async(
        cls,
        db: AsyncSession,
        task_id: int,
        *,
        status: str,
        agent_code: str,
        resource_id: str = "",
        resource_size: int = 0,
        sha256: str = "",
        file_name: str = "",
        expires_at: datetime | None = None,
        summary: str = "",
        error: str = "",
    ) -> None:
        """把留档终态写进任务表 agent_persist JSON 列（独立会话推进，失败只留日志）。"""
        payload: dict[str, Any] = {
            "status": status,
            "agentCode": agent_code,
            "resourceId": resource_id,
            "resourceSize": resource_size,
            "sha256": sha256,
            "fileName": file_name,
            "expiresAt": expires_at.strftime("%Y-%m-%d %H:%M:%S") if expires_at else "",
            "summary": summary,
            "error": error,
            "updateTime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            await UnidataExportTaskDao.update_task(db, task_id, {"agent_persist": payload})
            await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"批量导出留档状态写入失败: task={task_id}, error={exc}")
