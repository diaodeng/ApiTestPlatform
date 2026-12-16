"""ServiceNow 接单回写：仅管理 assigned_to，并在独立短事务中保存意图和核验结果。"""

import re

import httpx
from sqlalchemy.orm import Session

from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    AckWriteCandidate,
    TicketServiceNowAckRecoveryService,
)
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketServiceNowAckWriteService:
    """ServiceNow 接单回写、目标唯一性预检和结果汇总。"""

    ALLOWED_FIELDS = ("assigned_to",)
    ACK_STATE_WRITTEN = "written"
    ACK_STATE_PENDING = "pending"
    ACK_STATE_FAILED = "failed"
    ACK_STATE_AUTH_FAILED = "auth_failed"
    ACK_STATE_SKIPPED = "skipped"

    @classmethod
    def resolve_write_headers(
        cls, db: Session, *, pull_config: dict, read_auth_headers: dict[str, str]
    ) -> tuple[dict[str, str] | None, str]:
        """解析写凭据；未配置时沿用已解析的读凭据。"""
        ack_config = pull_config.get("ackWrite") if isinstance(pull_config.get("ackWrite"), dict) else {}
        binding = str(ack_config.get("writeCredentialBindingId") or "").strip()
        if not binding:
            return dict(read_auth_headers), f"read-fallback:{pull_config.get('credentialBindingId')}"
        try:
            headers = CredentialResolveService.resolve_http_headers_sync(
                db, binding, target_url=str(pull_config.get("instanceUrl") or "").strip().rstrip("/")
            )
            return dict(headers), binding
        except Exception as exc:
            logger.error(f"ServiceNow 接单回写凭据解析失败: binding_id={binding}, error={exc}")
            return None, binding

    @classmethod
    def preflight_target(
        cls, *, instance_url: str, headers: dict[str, str], assign_to: str, is_display_value: bool
    ) -> tuple[bool, str, str]:
        """只读验证目标用户存在、启用且唯一；显示名按 name 精确匹配，必须恰好一条。"""
        target = str(assign_to or "").strip()
        if not target:
            return False, "target_empty", ""
        if "^" in target or (not is_display_value and not re.fullmatch(r"[0-9a-fA-F]{32}", target)):
            return False, "target_invalid", ""
        base = f"{instance_url.rstrip('/')}/api/now/table/sys_user"
        try:
            if is_display_value:
                response = httpx.get(
                    base,
                    params={
                        "sysparm_query": f"name={target}^active=true",
                        "sysparm_fields": "sys_id,name,active",
                        "sysparm_limit": "2",
                        "sysparm_display_value": "false",
                    },
                    headers={"Accept": "application/json", **headers},
                    timeout=10.0,
                )
                if response.status_code != 200:
                    return False, f"target_lookup_http_{response.status_code}", ""
                rows = (response.json() or {}).get("result") or []
                if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
                    return False, "target_not_unique_or_inactive", ""
                row = rows[0]
                sys_id = str(row.get("sys_id") or "").strip()
                if (
                    row.get("name") != target
                    or str(row.get("active")).lower() != "true"
                    or not re.fullmatch(r"[0-9a-fA-F]{32}", sys_id)
                ):
                    return False, "target_missing_or_inactive", ""
                return True, "", sys_id
            response = httpx.get(
                f"{base}/{target}",
                params={"sysparm_fields": "sys_id,name,active"},
                headers={"Accept": "application/json", **headers},
                timeout=10.0,
            )
            if response.status_code != 200:
                return False, f"target_lookup_http_{response.status_code}", ""
            row = (response.json() or {}).get("result") or {}
            if str(row.get("sys_id") or "").strip() != target or str(row.get("active")).lower() != "true":
                return False, "target_missing_or_inactive", ""
            return True, "", target
        except Exception as exc:
            return False, f"target_lookup_error: {exc}", ""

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
        """按批执行新单和恢复候选，返回可并入表级拉取摘要的分桶结果。"""
        ack = pull_config.get("ackWrite") if isinstance(pull_config.get("ackWrite"), dict) else {}
        result = cls.empty_summary(len(candidates))
        if not candidates or not SyncUtil.to_bool(ack.get("enabled"), False):
            summary["ackWrite"] = result
            return result
        assign_to = str(ack.get("assignTo") or "").strip()
        if not assign_to:
            result["skippedEmptyConfig"] = len(candidates)
            summary["ackWrite"] = result
            return result
        dry_run = SyncUtil.to_bool(ack.get("dryRun"), True)
        if dry_run:
            result["dryRun"] = len(candidates)
            summary["ackWrite"] = result
            return result
        write_headers, binding = cls.resolve_write_headers(
            db, pull_config=pull_config, read_auth_headers=read_auth_headers
        )
        if write_headers is None:
            return cls._record_batch_failure(
                db,
                candidates=candidates,
                ack=ack,
                instance_url=instance_url,
                table=table,
                state="auth_failed",
                reason="write_credential_resolve_failed",
                result=result,
                summary=summary,
            )
        parsed_retries = SyncUtil.safe_int(ack.get("retryAttempts"))
        retries = min(max(2 if parsed_retries is None else parsed_retries, 0), 5)
        target_sys_id = ""
        if not dry_run:
            ok, reason, target_sys_id = cls.preflight_target(
                instance_url=instance_url,
                headers=write_headers,
                assign_to=assign_to,
                is_display_value=SyncUtil.to_bool(ack.get("assignToIsDisplayValue"), False),
            )
            if not ok:
                state = (
                    "pending"
                    if "lookup_error" in reason or any(f"http_{code}" in reason for code in (429, *range(500, 600)))
                    else "failed"
                )
                if "http_401" in reason or "http_403" in reason:
                    state = "auth_failed"
                return cls._record_batch_failure(
                    db,
                    candidates=candidates,
                    ack=ack,
                    instance_url=instance_url,
                    table=table,
                    state=state,
                    reason=reason,
                    result=result,
                    summary=summary,
                )
        logger.info(
            f"ServiceNow 接单回写开始: table={table}, candidates={len(candidates)}, dryRun={dry_run}, binding={binding}"
        )
        normalized = [cls._candidate(item) for item in candidates]
        for candidate in normalized:
            if dry_run:
                result["dryRun"] += 1
                continue
            try:
                outcome, reason = cls._write_one(
                    db,
                    candidate=candidate,
                    instance_url=instance_url,
                    table=table,
                    headers=write_headers,
                    read_headers=read_auth_headers,
                    assign_to=assign_to,
                    target_sys_id=target_sys_id,
                    display=SyncUtil.to_bool(ack.get("assignToIsDisplayValue"), False),
                    retries=retries,
                    ack_config=ack,
                )
            except Exception as exc:
                # 数据库留痕失败也不能计入 written；保留领取时的 pending，下一轮只读核实。
                outcome, reason = "pending", "ack_persistence_failed"
                logger.error(f"ServiceNow 接单留痕失败: ticket_id={candidate.ticket_id}, error={exc}")
            if outcome == "written":
                result["written"] += 1
            elif outcome == "pending":
                result["pending"] += 1
                result["failures"].append(cls._failure(candidate, outcome, reason))
            elif outcome == "auth_failed":
                result["authFailed"] += 1
                result["failures"].append(cls._failure(candidate, outcome, reason))
            elif outcome == "failed":
                result["permanent"] += 1
                result["failures"].append(cls._failure(candidate, outcome, reason))
            else:
                result["skipped"] += 1
                result["skippedAlreadyAcked"] += reason == "already_acked"
                result["skippedAssignToNotEmpty"] += reason == "assigned_to_not_empty"
        summary["ackWrite"] = result
        return result

    @classmethod
    def _record_batch_failure(
        cls,
        db: Session,
        *,
        candidates: list,
        ack: dict,
        instance_url: str,
        table: str,
        state: str,
        reason: str,
        result: dict,
        summary: dict,
    ) -> dict:
        """配置预检失败时也按候选记录失败次数，避免恢复队列无界重试。"""
        for item in candidates:
            candidate = cls._candidate(item)
            claimed, _ = TicketServiceNowAckRecoveryService.claim_attempt(
                db, candidate=candidate, instance_url=instance_url, table=table, ack_config=ack
            )
            if claimed:
                TicketServiceNowAckRecoveryService.save_outcome(db, candidate=candidate, state=state, reason=reason)
            if state == "pending":
                result["pending"] += 1
            elif state == "auth_failed":
                result["authFailed"] += 1
            else:
                result["permanent"] += 1
            result["failures"].append(cls._failure(candidate, state, reason))
        summary["ackWrite"] = result
        return result

    @classmethod
    def _write_one(
        cls,
        db: Session,
        *,
        candidate: AckWriteCandidate,
        instance_url: str,
        table: str,
        headers: dict[str, str],
        read_headers: dict[str, str],
        assign_to: str,
        target_sys_id: str,
        display: bool,
        retries: int,
        ack_config: dict,
    ) -> tuple[str, str]:
        """逐条领取有限尝试次数，PATCH 前后 GET 核验，失败结果不冒充成功。"""
        claimed, reason = TicketServiceNowAckRecoveryService.claim_attempt(
            db, candidate=candidate, instance_url=instance_url, table=table, ack_config=ack_config
        )
        if not claimed:
            return "skipped", reason
        attempts = retries + 1
        outcome, reason = "pending", "retryable_unknown"
        for attempt in range(attempts):
            current, status = cls._get_record(instance_url, table, candidate.sys_id, read_headers)
            if status != 200:
                outcome, reason = cls._classify_status(status, "preflight_get")
            elif "assigned_to" not in current:
                outcome, reason = "failed", "assigned_to_field_missing"
            elif isinstance(current["assigned_to"], dict) and "value" not in current["assigned_to"]:
                outcome, reason = "failed", "assigned_to_raw_value_missing"
            elif cls._field_value(current.get("assigned_to")):
                # PATCH 已落地但响应/后查丢失时，恢复只读核验目标，绝不重复抢单。
                if (candidate.recovery or attempt > 0) and cls._field_value(current["assigned_to"]) == target_sys_id:
                    outcome, reason = "written", ""
                else:
                    outcome, reason = "skipped", "assigned_to_not_empty"
            else:
                outcome, reason = cls._patch(
                    instance_url, table, candidate.sys_id, assign_to, display, headers, read_headers, target_sys_id
                )
            if outcome != "pending":
                break
        if outcome == "written":
            TicketServiceNowAckRecoveryService.save_outcome(
                db, candidate=candidate, state="written", reason="", target_sys_id=target_sys_id
            )
        elif outcome == "skipped" and reason == "assigned_to_not_empty":
            TicketServiceNowAckRecoveryService.save_outcome(db, candidate=candidate, state="skipped", reason=reason)
        elif outcome != "skipped":
            TicketServiceNowAckRecoveryService.save_outcome(db, candidate=candidate, state=outcome, reason=reason)
        return outcome, reason

    @classmethod
    def _patch(
        cls,
        instance_url: str,
        table: str,
        sys_id: str,
        assign_to: str,
        display: bool,
        headers: dict[str, str],
        read_headers: dict[str, str],
        target_sys_id: str,
    ) -> tuple[str, str]:
        """仅发送 assigned_to PATCH，并用 GET 核验引用字段最终 sys_id。"""
        url = f"{instance_url.rstrip('/')}/api/now/table/{table}/{sys_id}"
        params = {"sysparm_input_display_value": "true"} if display else None
        try:
            response = httpx.patch(
                url,
                params=params,
                headers={"Accept": "application/json", "Content-Type": "application/json", **headers},
                json={"assigned_to": assign_to},
                timeout=60.0,
            )
        except Exception as exc:
            return "pending", f"network_error: {exc}"
        outcome, reason = cls._classify_status(response.status_code, "patch")
        if outcome != "written":
            if response.status_code == 403:
                _, read_status = cls._get_record(instance_url, table, sys_id, read_headers)
                return (
                    ("failed", "forbidden_ticket_level") if read_status == 200 else ("auth_failed", "auth_failed_403")
                )
            return outcome, reason
        updated, get_status = cls._get_record(instance_url, table, sys_id, read_headers)
        if get_status != 200:
            return cls._classify_status(get_status, "verify_get")
        actual = cls._field_value(updated.get("assigned_to"))
        expected = target_sys_id if display else assign_to
        if actual != expected:
            return "pending", "post_patch_verification_mismatch"
        return "written", ""

    @staticmethod
    def _get_record(instance_url: str, table: str, sys_id: str, headers: dict[str, str]) -> tuple[dict, int]:
        """只读读取 SN 工单记录，供 PATCH 前后核验。"""
        try:
            response = httpx.get(
                f"{instance_url.rstrip('/')}/api/now/table/{table}/{sys_id}",
                params={"sysparm_fields": "sys_id,assigned_to", "sysparm_display_value": "false"},
                headers={"Accept": "application/json", **headers},
                timeout=30.0,
            )
            payload = response.json() if response.status_code == 200 else {}
            row = payload.get("result") if isinstance(payload, dict) else {}
            return (row if isinstance(row, dict) else {}), response.status_code
        except Exception:
            return {}, 0

    @staticmethod
    def _field_value(value) -> str:
        """统一 ServiceNow 引用字段原始值形态。"""
        return str(value.get("value") or "").strip() if isinstance(value, dict) else str(value or "").strip()

    @staticmethod
    def _classify_status(status: int, phase: str) -> tuple[str, str]:
        """按读/写响应分类结果，网络与 429/5xx 可重试。"""
        if 200 <= status < 300:
            return "written", ""
        if status == 401:
            return "auth_failed", f"auth_failed_401_{phase}"
        if status == 0 or status == 429 or 500 <= status < 600:
            return "pending", f"retryable_status_{status}_{phase}"
        return "failed", f"http_status_{status}_{phase}"

    @staticmethod
    def _candidate(item: dict) -> AckWriteCandidate:
        """兼容新建候选字典与恢复候选 dataclass。"""
        if isinstance(item, AckWriteCandidate):
            return item
        return AckWriteCandidate(
            int(item.get("ticketId") or 0),
            str(item.get("sysId") or ""),
            str(item.get("ticketNo") or ""),
            bool(item.get("recovery")),
        )

    @staticmethod
    def _failure(candidate: AckWriteCandidate, outcome: str, reason: str) -> dict:
        """构造摘要失败明细。"""
        return {
            "ticketId": str(candidate.ticket_id),
            "ticketNo": candidate.ticket_no,
            "sysId": candidate.sys_id,
            "outcome": outcome,
            "reason": reason,
        }

    @staticmethod
    def empty_summary(count: int) -> dict:
        """创建稳定的 ack 摘要结构。"""
        return {
            "candidateCount": count,
            "written": 0,
            "dryRun": 0,
            "pending": 0,
            "permanent": 0,
            "authFailed": 0,
            "skipped": 0,
            "skippedEmptyConfig": 0,
            "skippedAssignToNotEmpty": 0,
            "skippedAlreadyAcked": 0,
            "failures": [],
        }
