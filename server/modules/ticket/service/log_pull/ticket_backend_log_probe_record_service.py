"""后端日志探查拉取记录子服务：fetch 响应落记录 + 记录查询/响应装配。

职责边界：
- 主探查服务（ticket_backend_log_probe_service）负责下发与结果归一；
- 本子服务只负责"拉取记录"这一件事：fetch 成功/部分成功后从响应中提取
  pods 行的产物引用（resourceId/sha256/expires）落库，以及历史记录查询装配。

记录只存引用不存内容；产物本体在 Agent 受控目录（TTL 可配置），
过期后记录保留、查看置灰、可按原参数重拉。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.dao.ticket_backend_log_probe_record_dao import TicketBackendLogProbeRecordDao
from modules.ticket.entity.do.ticket_backend_log_probe_record_do import TicketBackendLogProbeRecord
from utils.log_util import logger


class TicketBackendLogProbeRecordService:
    """探查拉取记录服务（写入 + 查询装配）。"""

    @classmethod
    async def save_fetch_record(
        cls,
        db: AsyncSession,
        result: dict[str, Any],
        agent_code: str,
        ticket_id: int | None = None,
        query_text: str | None = None,
        query_mode: str = "tid",
        apps: list[str] | None = None,
        use_all: bool = False,
        files: list[str] | None = None,
        context_lines: int = 0,
        deep_scan: bool = False,
        pod_ips: list[str] | None = None,
        date_filter: str | None = None,
        max_lines: int | None = None,
        caps_override: dict | None = None,
        commands: list[dict[str, Any]] | None = None,
        create_by: str | None = None,
    ) -> None:
        """fetch 响应后落一条拉取记录（记录失败不影响主流程，异常吞掉只记日志）。

        :param result: probe 归一化后的统一结果（success/pods/totalLines/totalBytes/truncated）
        :param agent_code: 执行 Agent 编码（查看时必须是同一 Agent）
        :param caps_override: 请求级 caps 覆盖快照（执行参数弹窗参数）
        :param commands: 命令执行轨迹（2026-11-17 命令可见性）：Agent 实际下发的
            终端命令全文，落 pods_result.commands 供页面历史详情展示"到底是怎么查的"
        """
        # 只记录页面查看链路的结果（带产物登记的 fetch）；失败响应也记录（failed 状态供排查）
        try:
            pods = result.get("pods") or []
            total_lines = int(result.get("totalLines") or 0)
            total_bytes = int(result.get("totalBytes") or 0)
            success = bool(result.get("success"))
            # 部分成功：有任一 Pod 产物但整体 success=False 或存在 skippedApps
            skipped = result.get("skippedApps") or []
            has_resource = any(p.get("resourceId") for p in pods)
            if not success and not has_resource and not pods:
                # 完全失败：仅记录状态供排查，不落产物引用
                status = "failed"
            elif skipped and success:
                status = "partial"
            else:
                status = "success" if success else "partial"

            # 产物最早过期时间：取 pods 里最小 expires（Agent 回传 ISO 时间；解析失败置空）
            expires_at = cls._min_expires(pods)
            # pods_result 组装：产物引用 + 命令轨迹（历史详情展示"到底是怎么查的"；
            # commands 为空也落空列表，保持结构同构）
            pods_result = {
                "pods": pods,
                "commands": [
                    {"pod": str(c.get("pod") or ""), "command": str(c.get("command") or ""),
                     "endReason": str(c.get("endReason") or "")}
                    for c in (commands or [])
                ],
            }
            record = TicketBackendLogProbeRecord(
                ticket_id=ticket_id,
                agent_code=agent_code,
                environment=None,
                query_text=(query_text or "")[:512] or None,
                query_mode=query_mode,
                apps=",".join(apps) if apps else None,
                use_all_apps=bool(use_all),
                files=",".join(files) if files else None,
                context_lines=int(context_lines or 0),
                deep_scan=bool(deep_scan),
                pod_ips=",".join(pod_ips) if pod_ips else None,
                date_filter=date_filter or None,
                max_lines=max_lines,
                caps_override=caps_override,
                pods_result=pods_result,
                total_lines=total_lines,
                total_bytes=total_bytes,
                truncated=bool(result.get("truncated")),
                resource_expires_at=expires_at,
                status=status,
                message=(str(result.get("message") or "")[:512] or None),
                create_by=create_by,
                create_time=datetime.now(),
            )
            await TicketBackendLogProbeRecordDao.insert_record(db, record)
            await db.commit()
            logger.info(
                f"后端日志探查拉取记录已落库 | id={record.id}, agent={agent_code}, "
                f"status={status}, lines={total_lines}, bytes={total_bytes}, expires={expires_at}"
            )
        except Exception as exc:
            # 记录失败绝不阻断探查主流程（主流程响应已返回给用户）
            await db.rollback()
            logger.warning(f"后端日志探查拉取记录落库失败（不影响探查结果）: {exc}")

    @staticmethod
    def _min_expires(pods: list[dict]) -> datetime | None:
        """取 pods 产物 expires 的最小值（ISO 字符串 → datetime；全部解析失败返回 None）。"""
        times: list[datetime] = []
        for pod in pods:
            raw = str(pod.get("expires") or "").strip()
            if not raw:
                continue
            try:
                times.append(datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None))
            except ValueError:
                continue
        return min(times) if times else None

    @classmethod
    async def list_records_paged(
        cls,
        db: AsyncSession,
        page_current: int = 1,
        page_size: int = 20,
        ticket_id: int | None = None,
        agent_code: str | None = None,
        query_mode: str | None = None,
        status: str | None = None,
        only_valid: bool = False,
    ) -> dict[str, Any]:
        """分页查询拉取记录并装配为前端行结构（顶层 rows/total 契约，同凭证列表分页模式）。"""
        rows, total = await TicketBackendLogProbeRecordDao.list_records(
            db,
            page_current=page_current,
            page_size=page_size,
            ticket_id=ticket_id,
            agent_code=agent_code,
            query_mode=query_mode,
            status=status,
            only_valid=only_valid,
        )
        now = datetime.now()
        items = []
        for r in rows:
            expires = r.resource_expires_at
            items.append({
                # BIGINT 主键序列化为字符串（JS 安全整数边界约束）
                "id": str(r.id),
                "ticketId": str(r.ticket_id) if r.ticket_id else None,
                "agentCode": r.agent_code,
                "queryText": r.query_text,
                "queryMode": r.query_mode,
                "apps": (r.apps or "").split(",") if r.apps else [],
                "useAllApps": bool(r.use_all_apps),
                "files": (r.files or "").split(",") if r.files else [],
                "contextLines": r.context_lines,
                # include_large 已废止（2026-11-16）：历史记录保留旧列值展示，新记录恒 False
                "includeLarge": bool(getattr(r, "include_large", False)),
                "deepScan": bool(getattr(r, "deep_scan", False)),
                "podIps": (r.pod_ips or "").split(",") if getattr(r, "pod_ips", None) else [],
                "dateFilter": getattr(r, "date_filter", None),
                "maxLines": r.max_lines,
                "capsOverride": r.caps_override,
                "totalLines": r.total_lines,
                "totalBytes": r.total_bytes,
                "truncated": bool(r.truncated),
                "resourceExpiresAt": expires.isoformat(timespec="seconds") if expires else None,
                "expired": bool(expires and expires <= now),
                "status": r.status,
                "message": r.message,
                "createBy": r.create_by,
                "createTime": r.create_time.isoformat(timespec="seconds") if r.create_time else None,
            })
        return {"rows": items, "total": total}

    @classmethod
    async def get_record_detail(cls, db: AsyncSession, record_id: int) -> dict[str, Any] | None:
        """查单条记录详情（重拉回填参数用）。"""
        record = await TicketBackendLogProbeRecordDao.get_record_by_id(db, record_id)
        if record is None:
            return None
        return {
            "id": str(record.id),
            "agentCode": record.agent_code,
            "queryText": record.query_text,
            "queryMode": record.query_mode,
            "apps": (record.apps or "").split(",") if record.apps else [],
            "useAllApps": bool(record.use_all_apps),
            "files": (record.files or "").split(",") if record.files else [],
            "contextLines": record.context_lines,
            "includeLarge": bool(getattr(record, "include_large", False)),
            "deepScan": bool(getattr(record, "deep_scan", False)),
            "podIps": (record.pod_ips or "").split(",") if getattr(record, "pod_ips", None) else [],
            "dateFilter": getattr(record, "date_filter", None),
            "maxLines": record.max_lines,
            "capsOverride": record.caps_override,
            "pods": (record.pods_result or {}).get("pods") or [],
            "commands": (record.pods_result or {}).get("commands") or [],
            "resourceExpiresAt": (
                record.resource_expires_at.isoformat(timespec="seconds") if record.resource_expires_at else None
            ),
            "expired": bool(record.resource_expires_at and record.resource_expires_at <= datetime.now()),
            "status": record.status,
        }
