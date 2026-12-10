"""工单 ServiceNow 接单回写子服务（snowPull.ackWrite）。

拉取链路发现"本轮新建且同步成功"的 SN 工单后，按配置把 assigned_to 回写到 SN，
表示平台已知晓该工单（接单确权）。设计要点（详见 wiki/features/ticket-snow-pull-design.md 第 15 节）：
1. 触发口径：仅本轮新建且同步成功的工单回写一次，存量单与快照未变的单不触发；
2. 只写空单：SN 记录 assigned_to 显示值非空时跳过（SN 侧已被人工指派）；
3. 值形态双支持：sys_id 直写 / 显示名写（sysparm_input_display_value=true）；
4. 写凭据选配：留空复用读凭证 credentialBindingId（SN 账号有写 ACL 时够用）；
5. 结果三态（沿用旧 Java 链路 AssigneeOutcome 语义）：
   SUCCESS（2xx）/ RETRYABLE（网络异常/超时/5xx/429，当轮立即重试）/ PERMANENT（4xx 等）；
   401 与"403 且 GET 探测也失败"归 AUTH_FAILED（写凭据失效，区别于工单级拒绝）；
6. 防重复：PATCH 成功后在工单 extra_data.service_now_pull 写 ackState 标记，
   与快照哈希机制共同防环（PATCH 推高 sys_updated_on 后下一窗口靠快照跳过）。
"""

import httpx
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketServiceNowAckWriteService:
    """
    ServiceNow 接单回写服务。

    由 TicketServiceNowPullService 在单表拉取结束后调用 run_ack_write_for_records，
    输入为该表本轮"新建且同步成功"的工单候选（sys_id + ticket_no + SN 记录）。
    """

    # 回写允许的字段白名单：本期只允许 assigned_to，防止配置注入任意字段写 SN
    ALLOWED_FIELDS = ("assigned_to",)
    # PATCH 推高的 sys_updated_on 会让记录重新进窗口，但快照哈希不变会被跳过；
    # 这里额外在 extra_data 打 ackState 标记，作为二次防重复依据
    ACK_STATE_KEY = "ackState"
    ACK_STATE_WRITTEN = "written"
    ACK_STATE_PENDING = "pending"
    ACK_STATE_FAILED = "failed"
    ACK_STATE_AUTH_FAILED = "auth_failed"
    ACK_STATE_SKIPPED = "skipped"

    @classmethod
    def resolve_write_headers(
        cls,
        db: Session,
        *,
        pull_config: dict,
        read_auth_headers: dict[str, str],
    ) -> tuple[dict[str, str] | None, str]:
        """
        解析接单回写使用的认证头：写凭据绑定优先，未配置时回退复用读凭据头。

        :param db: 数据库会话。
        :param pull_config: 归一化后的 snowPull 配置。
        :param read_auth_headers: 拉取链路已解析好的读凭据 Basic 认证头。
        :return: (认证头字典或 None 表示解析失败, 实际使用的绑定 ID 描述文本)。
        """
        write_binding_id = str(pull_config.get("ackWrite", {}).get("writeCredentialBindingId") or "").strip()
        if not write_binding_id:
            # 未配置独立写凭据：复用读凭据已解析的认证头（选配口径）
            return dict(read_auth_headers), f"read-fallback:{pull_config.get('credentialBindingId')}"
        try:
            from modules.credential.service.credential_resolve_service import CredentialResolveService

            instance_url = str(pull_config.get("instanceUrl") or "").strip().rstrip("/")
            auth_headers = CredentialResolveService.resolve_http_headers_sync(
                db,
                write_binding_id,
                target_url=instance_url,
            )
            return dict(auth_headers), str(write_binding_id)
        except Exception as exc:
            logger.error(f"ServiceNow 接单回写凭据解析失败: binding_id={write_binding_id}, error={exc}")
            return None, str(write_binding_id)

    @classmethod
    def run_ack_write_for_records(
        cls,
        db: Session,
        *,
        pull_config: dict,
        table: str,
        instance_url: str,
        read_auth_headers: dict[str, str],
        candidates: list[dict],
        summary: dict,
    ) -> dict:
        """
        对单表本轮新建工单执行接单回写段。

        :param db: 数据库会话。
        :param pull_config: 归一化后的 snowPull 配置（含 ackWrite 段）。
        :param table: SN 业务表名（incident/sc_task）。
        :param instance_url: SN 实例地址。
        :param read_auth_headers: 读凭据认证头（写凭据未配置时的回退来源）。
        :param candidates: 接单候选列表，元素为
            {"sysId": SN sys_id, "ticketNo": 工单号, "record": SN 原始记录, "ticketId": 内部工单 ID}。
        :param summary: 表级摘要（结果就地并入 summary["ackWrite"]）。
        :return: 接单回写摘要（candidateCount/written/pending/permanent/authFailed/skipped/skippedEmptyAssignTo 等）。
        """
        ack_config = pull_config.get("ackWrite") if isinstance(pull_config.get("ackWrite"), dict) else {}
        ack_summary = {
            "candidateCount": len(candidates),
            "written": 0,
            "pending": 0,
            "permanent": 0,
            "authFailed": 0,
            "skipped": 0,
            "skippedEmptyConfig": 0,
            "skippedAssignToNotEmpty": 0,
            "skippedAlreadyAcked": 0,
            "failures": [],
        }
        if not candidates:
            summary["ackWrite"] = ack_summary
            return ack_summary
        if not SyncUtil.to_bool(ack_config.get("enabled"), False):
            summary["ackWrite"] = ack_summary
            return ack_summary

        assign_to = str(ack_config.get("assignTo") or "").strip()
        if not assign_to:
            # 配置不完整（assignTo 未填）：候选全部跳过并记原因，不算失败
            ack_summary["skippedEmptyConfig"] = len(candidates)
            logger.warning(f"ServiceNow 接单回写缺 assignTo 配置，全部跳过: table={table}, count={len(candidates)}")
            summary["ackWrite"] = ack_summary
            return ack_summary

        write_headers, binding_desc = cls.resolve_write_headers(
            db,
            pull_config=pull_config,
            read_auth_headers=read_auth_headers,
        )
        if write_headers is None:
            ack_summary["authFailed"] = len(candidates)
            ack_summary["failures"].append({"reason": "write_credential_resolve_failed", "table": table})
            summary["ackWrite"] = ack_summary
            return ack_summary
        dry_run = SyncUtil.to_bool(ack_config.get("dryRun"), True)
        assign_to_is_display_value = SyncUtil.to_bool(ack_config.get("assignToIsDisplayValue"), False)
        retry_attempts = min(max(SyncUtil.safe_int(ack_config.get("retryAttempts")) or 2, 0), 5)

        logger.info(
            f"ServiceNow 接单回写开始: table={table}, candidates={len(candidates)}, "
            f"dryRun={dry_run}, binding={binding_desc}, displayValue={assign_to_is_display_value}"
        )
        for candidate in candidates:
            outcome, reason = cls._write_single_record(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                write_headers=write_headers,
                read_auth_headers=read_auth_headers,
                candidate=candidate,
                assign_to=assign_to,
                assign_to_is_display_value=assign_to_is_display_value,
                retry_attempts=retry_attempts,
                dry_run=dry_run,
            )
            if outcome == cls.ACK_STATE_WRITTEN:
                ack_summary["written"] += 1
            elif outcome in (cls.ACK_STATE_PENDING, cls.ACK_STATE_AUTH_FAILED, cls.ACK_STATE_FAILED):
                # 可重试耗尽/鉴权失败/永久失败：计入对应桶并把明细放进 failures
                if outcome == cls.ACK_STATE_PENDING:
                    ack_summary["pending"] += 1
                elif outcome == cls.ACK_STATE_AUTH_FAILED:
                    ack_summary["authFailed"] += 1
                else:
                    ack_summary["permanent"] += 1
                ack_summary["failures"].append(
                    {
                        "ticketNo": candidate.get("ticketNo"),
                        "sysId": candidate.get("sysId"),
                        "outcome": outcome,
                        "reason": reason,
                    }
                )
            else:
                ack_summary["skipped"] += 1
                if reason == "assigned_to_not_empty":
                    ack_summary["skippedAssignToNotEmpty"] += 1
                elif reason == "already_acked":
                    ack_summary["skippedAlreadyAcked"] += 1
        logger.info(
            f"ServiceNow 接单回写完成: table={table}, candidates={ack_summary['candidateCount']}, "
            f"written={ack_summary['written']} pending={ack_summary['pending']} "
            f"permanent={ack_summary['permanent']} authFailed={ack_summary['authFailed']} "
            f"skipped={ack_summary['skipped']}"
        )
        summary["ackWrite"] = ack_summary
        return ack_summary

    @classmethod
    def _write_single_record(
        cls,
        db: Session,
        *,
        pull_config: dict,
        table: str,
        instance_url: str,
        write_headers: dict[str, str],
        read_auth_headers: dict[str, str],
        candidate: dict,
        assign_to: str,
        assign_to_is_display_value: bool,
        retry_attempts: int,
        dry_run: bool,
    ) -> tuple[str, str]:
        """
        对单条工单执行接单回写。

        :return: (结果状态 ACK_STATE_* 常量, 原因说明)。
        """
        sys_id = str(candidate.get("sysId") or "").strip()
        ticket_no = str(candidate.get("ticketNo") or "").strip()
        ticket_id = candidate.get("ticketId")
        record = candidate.get("record") if isinstance(candidate.get("record"), dict) else {}

        # 防重复 1：SN 侧 assigned_to 已有值（SN 侧已被指派）——display_value 模式下直接读显示值
        existing_assign_to = str(record.get("assigned_to") or "").strip()
        if isinstance(record.get("assigned_to"), dict):
            existing_assign_to = str(record["assigned_to"].get("display_value") or "").strip()
        if existing_assign_to:
            return cls.ACK_STATE_SKIPPED, "assigned_to_not_empty"

        # 防重复 2：本平台已回写过（extra_data 标记），防同轮多查询/下轮重复 PATCH
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id) if ticket_id else None
        if ticket is not None and cls._read_ack_state(ticket) == cls.ACK_STATE_WRITTEN:
            return cls.ACK_STATE_SKIPPED, "already_acked"

        if dry_run:
            # 演练模式：只记录将执行的动作不真写、不打标记
            logger.info(
                f"ServiceNow 接单回写演练: table={table}, ticket_no={ticket_no}, sys_id={sys_id}, "
                f"assignTo={assign_to}, displayValue={assign_to_is_display_value}"
            )
            return cls.ACK_STATE_WRITTEN, "dry_run"

        # 执行 PATCH：网络异常/5xx/429 可重试，其他按结果分类
        attempts = retry_attempts + 1
        last_outcome = cls.ACK_STATE_PENDING
        last_reason = ""
        for attempt in range(1, attempts + 1):
            outcome, reason = cls._patch_assigned_to(
                instance_url=instance_url,
                table=table,
                sys_id=sys_id,
                assign_to=assign_to,
                assign_to_is_display_value=assign_to_is_display_value,
                write_headers=write_headers,
                read_auth_headers=read_auth_headers,
            )
            if outcome == cls.ACK_STATE_WRITTEN:
                cls._write_ack_marker(db, ticket=ticket, assign_to=assign_to, state=cls.ACK_STATE_WRITTEN, note="")
                return cls.ACK_STATE_WRITTEN, ""
            if outcome != cls.ACK_STATE_PENDING:
                # 不可重试结果（PERMANENT/AUTH_FAILED）：标记并立即返回
                cls._write_ack_marker(db, ticket=ticket, assign_to="", state=outcome, note=reason)
                return outcome, reason
            last_outcome, last_reason = outcome, reason
            logger.warning(
                f"ServiceNow 接单回写可重试失败: ticket_no={ticket_no}, sys_id={sys_id}, "
                f"attempt={attempt}/{attempts}, reason={reason}"
            )
        # 重试耗尽仍可重试：标记 pending（下轮扫描恢复，本期靠日志+摘要透出）
        cls._write_ack_marker(db, ticket=ticket, assign_to="", state=cls.ACK_STATE_PENDING, note=last_reason)
        return last_outcome, last_reason

    @classmethod
    def _patch_assigned_to(
        cls,
        *,
        instance_url: str,
        table: str,
        sys_id: str,
        assign_to: str,
        assign_to_is_display_value: bool,
        write_headers: dict[str, str],
        read_auth_headers: dict[str, str],
    ) -> tuple[str, str]:
        """
        调用 SN Table API PATCH 单条记录的 assigned_to，并按 HTTP 结果分类。

        :return: (结果状态 ACK_STATE_* 常量, 原因说明)。
        """
        url = f"{instance_url}/api/now/table/{table}/{sys_id}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "api-test-platform-snow-ack-write/1.0",
        }
        headers.update(write_headers)
        params = {}
        if assign_to_is_display_value:
            # 显示名形态：SN 按 sysparm_input_display_value=true 解析引用字段文本
            params["sysparm_input_display_value"] = "true"
        body = {"assigned_to": assign_to}
        try:
            response = httpx.patch(
                url,
                params=params,
                headers=headers,
                json=body,
                timeout=httpx.Timeout(10.0, read=60.0),
            )
        except Exception as exc:
            # 网络异常/超时：可重试（与旧 Java 链路 ResourceAccessException 同口径）
            return cls.ACK_STATE_PENDING, f"network_error: {exc}"
        status_code = response.status_code
        if 200 <= status_code < 300:
            return cls.ACK_STATE_WRITTEN, ""
        if status_code == 401:
            logger.error(
                f"ServiceNow 接单回写鉴权失败(401)，写凭据可能已失效，请检查写凭据绑定: sys_id={sys_id}"
            )
            return cls.ACK_STATE_AUTH_FAILED, "auth_failed_401"
        if status_code == 403:
            # 403 两种可能：凭据无写权限 / 工单级 ACL 拒绝（如已解决只读）。
            # 用读凭据发只读 GET 探测：GET 成功说明凭据有效，是工单级拒绝，按永久失败处理
            probe_ok = cls._probe_read_access(
                instance_url=instance_url,
                table=table,
                sys_id=sys_id,
                read_auth_headers=read_auth_headers,
            )
            if probe_ok:
                logger.warning(
                    f"ServiceNow 接单回写被拒(403)但读探测通过，工单级拒绝（可能已解决/关闭）: sys_id={sys_id}"
                )
                return cls.ACK_STATE_FAILED, "forbidden_ticket_level"
            logger.error(
                f"ServiceNow 接单回写与读探测均失败(403)，写凭据疑似无权限，请检查写凭据绑定: sys_id={sys_id}"
            )
            return cls.ACK_STATE_AUTH_FAILED, "auth_failed_403"
        if status_code == 429 or 500 <= status_code < 600:
            return cls.ACK_STATE_PENDING, f"retryable_status_{status_code}"
        body_text = ""
        try:
            body_text = response.text[:300]
        except Exception:
            pass
        logger.warning(
            f"ServiceNow 接单回写永久失败: sys_id={sys_id}, status={status_code}, body={body_text}"
        )
        return cls.ACK_STATE_FAILED, f"http_status_{status_code}"

    @classmethod
    def _probe_read_access(
        cls,
        *,
        instance_url: str,
        table: str,
        sys_id: str,
        read_auth_headers: dict[str, str],
    ) -> bool:
        """
        用读凭据对同一记录发只读 GET 探测，区分 403 的工单级拒绝与凭据失效。

        :return: GET 200 返回 True（凭据有效、工单级拒绝）；其余 False。
        """
        url = f"{instance_url}/api/now/table/{table}/{sys_id}"
        headers = {"Accept": "application/json", "User-Agent": "api-test-platform-snow-ack-write-probe/1.0"}
        headers.update(read_auth_headers)
        try:
            response = httpx.get(url, headers=headers, timeout=httpx.Timeout(10.0, read=30.0))
        except Exception:
            return False
        return response.status_code == 200

    @classmethod
    def _read_ack_state(cls, ticket: Ticket | None) -> str:
        """
        读取工单 extra_data.service_now_pull 中已写入的接单标记状态。

        :param ticket: 工单 ORM 实体。
        :return: 标记状态文本（未标记返回空串）。
        """
        if ticket is None or not isinstance(ticket.extra_data, dict):
            return ""
        snow_meta = ticket.extra_data.get("service_now_pull")
        if not isinstance(snow_meta, dict):
            return ""
        return str(snow_meta.get(cls.ACK_STATE_KEY) or "").strip()

    @classmethod
    def _write_ack_marker(
        cls,
        db: Session,
        *,
        ticket: Ticket | None,
        assign_to: str,
        state: str,
        note: str,
    ) -> None:
        """
        把接单回写结果写进工单 extra_data.service_now_pull 标记（防重复 + 执行历史可查）。

        :param db: 数据库会话。
        :param ticket: 工单 ORM 实体（无内部工单时跳过标记）。
        :param assign_to: 本次写入的 assigned_to 值（成功时记录，失败留空）。
        :param state: 标记状态（written/pending/failed/auth_failed）。
        :param note: 失败原因说明。
        """
        if ticket is None:
            return
        try:
            extra_data = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
            snow_meta = dict(extra_data.get("service_now_pull") or {})
            snow_meta[cls.ACK_STATE_KEY] = state
            snow_meta["ackAssignedTo"] = assign_to
            snow_meta["ackAt"] = SyncUtil.now_iso()
            if note:
                snow_meta["ackNote"] = str(note)[:200]
            else:
                snow_meta.pop("ackNote", None)
            extra_data["service_now_pull"] = snow_meta
            TicketDao.update_ticket_sync(db, ticket.ticket_id, {"extra_data": extra_data})
        except Exception as exc:
            # 标记写失败不影响回写结果本身，只告警（极端场景可能重复 PATCH，SN 幂等无副作用）
            ticket_id = getattr(ticket, "ticket_id", None)
            logger.warning(f"ServiceNow 接单回写标记写入失败: ticket_id={ticket_id}, error={exc}")
