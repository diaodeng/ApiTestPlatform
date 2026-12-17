"""SN 工单附件同步子服务：采集 SN 附件 → 上传飞书位表附件列（"(IT)工单附件"）。

背景与定案（2026-12-14 实测）：
- sys_attachment 列表查询（table_sys_idIN）现有凭证可读；
- /api/now/attachment/{sys_id}/file 二进制下载现有凭证可读（实测 4 张 png 全通）；
- journal 底表/本体 work_notes ACL 口径见 ticket_snow_comment_text_util 模块注释。

链路定位：挂在每轮拉取窗口内 processed_records（与评论同步段同级），不依赖
快照哈希变化——纯附件追加不改变工单字段哈希。上传目标表/凭证/记录定位全部
复用 bitableWriteback 段配置（不新增独立目标表配置），目标附件列名可配置
（attachmentSync.bitableField，默认 "(IT)工单附件"）。

幂等口径：按附件 sys_id 幂等（uploadedSysIds 留痕），不做文件名去重——
实测 SCTASK000000672796 有 4 个同名 png（同一图重复上传 4 次），按文件名
去重会丢 3 个。飞书侧现值 token 合并实现"只增不改"追加语义（附件列 PUT
是整列覆盖，必须带全现值 token）。
"""
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget
from modules.ticket.service.sync.ticket_bitable_record_locator_service import TicketBitableRecordLocatorService
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_bitable_writeback_util import (
    read_ticket_field_text,
    resolve_ticket_bitable_writeback_runtime_config,
)
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil

try:  # run_in_threadpool 在 fastapi 里；纯后台线程兜底直调（回写门面同款手法）
    from fastapi.concurrency import run_in_threadpool
except Exception:  # pragma: no cover
    run_in_threadpool = None


class TicketServiceNowAttachmentSyncService:
    """SN 工单附件同步：sys_attachment 采集 + 飞书位表附件列追加上传。"""

    # 附件元数据查询字段（display_value=false，sys_id 原文作幂等键）
    ATTACHMENT_FIELDS = (
        "sys_id,file_name,content_type,size_bytes,sys_created_by,sys_created_on,"
        "table_name,table_sys_id"
    )
    # extra_data 留痕键（快照 + 已上传清单）
    EXTRA_ATTACHMENT_KEY = "service_now_attachments"
    # 单附件大小上限（字节，20 MiB），与公共多维表格上传上限一致。
    MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
    # 附件元数据 table_sys_idIN 批查分块大小：与评论段同口径，
    # 超长编码查询会触发 SN "Pagination not supported" 400（全量拉取实测）
    METADATA_QUERY_CHUNK_SIZE = 100

    @classmethod
    def sync_table_attachments(
        cls,
        db: Session,
        *,
        pull_config: dict[str, Any],
        table: str,
        instance_url: str,
        request_headers: dict[str, str],
        processed_records: list[tuple[str, str]],
        page_size: int,
    ) -> dict[str, Any]:
        """
        附件同步段入口（同步方法，由拉取主流程在评论同步段之后调用）。

        实现过程：
        1. attachmentSync.enabled=false 直接返回空；解析窗口内 snow_pull 来源工单；
        2. sys_attachment 按 table_sys_idIN 批量查元数据（一次覆盖本批工单）；
        3. 按工单分组，与 extra_data.uploadedSysIds 差集比对得待上传清单；
        4. 有差集的工单逐张执行"下载 SN 附件 → 上传飞书 → 现值 token 合并 PUT"；
        5. 成功的附件 sys_id 追加留痕并立即 commit（分步落库防中途失败丢进度）。

        :param db: 数据库会话。
        :param pull_config: 归一化后的 snowPull 配置。
        :param table: SN 业务表名（incident/sc_task）。
        :param instance_url: 实例地址。
        :param request_headers: 请求头（含 Authorization，元数据查询复用）。
        :param processed_records: 本轮处理的 (工单sys_id, 工单号) 列表。
        :param page_size: 分页大小。
        :return: 附件同步摘要；未启用返回空 dict。
        """
        attachment_config = pull_config.get("attachmentSync")
        attachment_config = attachment_config if isinstance(attachment_config, dict) else {}
        if not SyncUtil.to_bool(attachment_config.get("enabled"), False):
            return {}
        if not processed_records:
            return {}
        bitable_field = str(attachment_config.get("bitableField") or "(IT)工单附件").strip() or "(IT)工单附件"

        # 解析内部工单：工单号 → ORM 实体（snow_pull 来源门控与评论段同口径）
        sys_id_to_ticket: dict[str, Any] = {}
        for ticket_sys_id, ticket_no in processed_records:
            ticket = TicketDao.get_ticket_by_no_sync(db, ticket_no)
            if not TicketServiceNowAttachmentSyncService._is_snow_owned_ticket(ticket):
                continue
            sys_id_to_ticket[str(ticket_sys_id)] = ticket
        summary: dict[str, Any] = {
            "queriedTickets": len(sys_id_to_ticket),
            "attachmentCount": 0,
            "uploaded": 0,
            "reused": 0,
            "skipped": 0,
            "skippedOversize": 0,
            "failed": 0,
        }
        if not sys_id_to_ticket:
            return summary

        # 批量查附件元数据：table_sys_idIN 分块覆盖（每块默认 100 个 sys_id）；
        # 全量拉取场景 sys_id 拼接过长会触发 SN "Pagination not supported" 400，
        # 故按块多次查询合并（display_value=false 保 sys_id 原文）
        attachments_by_ticket: dict[str, list[dict[str, Any]]] = {}
        sys_ids = list(sys_id_to_ticket.keys())
        for chunk_start in range(0, len(sys_ids), cls.METADATA_QUERY_CHUNK_SIZE):
            chunk = sys_ids[chunk_start : chunk_start + cls.METADATA_QUERY_CHUNK_SIZE]
            offset = 0
            seen_offsets: set[int] = set()
            sys_id_list = ",".join(chunk)
            while True:
                if offset in seen_offsets:
                    logger.error(f"SN 附件元数据分页循环熔断: table={table}, offset={offset}")
                    break
                seen_offsets.add(offset)
                records_page, has_more = ServiceNowTableApiUtil.request_list(
                    instance_url=instance_url,
                    table="sys_attachment",
                    query=f"table_sys_idIN{sys_id_list}^ORDERBYsys_created_on",
                    page_size=page_size,
                    offset=offset,
                    headers=request_headers,
                    fields=cls.ATTACHMENT_FIELDS,
                    display_value=False,
                )
                for item in records_page:
                    owner_sys_id = str(item.get("table_sys_id") or "").strip()
                    if owner_sys_id in sys_id_to_ticket:
                        attachments_by_ticket.setdefault(owner_sys_id, []).append(item)
                if not has_more:
                    break
                offset += page_size
                if len(seen_offsets) >= 50:
                    logger.error(f"SN 附件元数据超出单轮最大页数: pages={len(seen_offsets)}")
                    break
        summary["attachmentCount"] = sum(len(items) for items in attachments_by_ticket.values())

        # 目标表运行时配置（复用 bitableWriteback 段：目标表/凭证合并链）
        config = TicketSyncConfigService.load_sync_config_sync(db)
        snow_pull = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
        writeback = (
            snow_pull.get("bitableWriteback")
            if isinstance(snow_pull.get("bitableWriteback"), dict)
            else TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
        )
        runtime_config = resolve_ticket_bitable_writeback_runtime_config(config, writeback)
        if not all(str(runtime_config.get(key) or "").strip() for key in ("appToken", "tableId")):
            logger.warning("SN 附件同步跳过: bitableWriteback 目标表配置不完整(appToken/tableId)")
            summary["skipped"] = summary["attachmentCount"]
            return summary

        # 逐工单执行差集上传（单工单失败只记 failed，不阻断其余工单）
        for ticket_sys_id, ticket in sys_id_to_ticket.items():
            items = attachments_by_ticket.get(ticket_sys_id) or []
            if not items:
                continue
            try:
                cls._sync_single_ticket(
                    db,
                    ticket=ticket,
                    items=items,
                    bitable_field=bitable_field,
                    writeback=writeback,
                    runtime_config=runtime_config,
                    instance_url=instance_url,
                    pull_config=pull_config,
                    summary=summary,
                )
            except Exception as exc:
                summary["failed"] += 1
                # 单工单失败可能已污染会话事务状态（如 1020 后 PendingRollback），
                # 必须回滚清场，否则同轮后续评论段/附件段全部连锁失败
                try:
                    db.rollback()
                except Exception:
                    pass
                logger.exception(f"SN 附件同步单工单失败: ticket_no={ticket.ticket_no}, error={exc}")
        logger.info(
            f"SN 附件同步完成: table={table}, queried_tickets={summary['queriedTickets']}, "
            f"attachments={summary['attachmentCount']} uploaded={summary['uploaded']} "
            f"reused={summary['reused']} skipped={summary['skipped']} "
            f"oversize={summary['skippedOversize']} failed={summary['failed']}"
        )
        return summary

    @classmethod
    def _sync_single_ticket(
        cls,
        db: Session,
        *,
        ticket: Any,
        items: list[dict[str, Any]],
        bitable_field: str,
        writeback: dict[str, Any],
        runtime_config: dict[str, Any],
        instance_url: str,
        pull_config: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        """
        单工单附件上传：差集比对 → 定位记录 → 现取现传 → 现值合并 PUT → 留痕 commit。

        实现过程：
        1. 读 extra_data.uploadedSysIds 得已上传集合，差集为空直接返回（幂等）；
        2. 定位飞书记录（record_id 缓存优先 / field_match 反查，复用回写服务）；
        3. 目标列类型守卫（type=17 Attachment，误配告警跳过防写坏列）；
        4. 读目标列现值 token：同名文件 token 复用（"只增不改"），新文件现取现传；
        5. PUT 现值+新 token 合并列表；成功后 sys_id 追加留痕并立即 commit。

        :param summary: 共享摘要（就地累加 uploaded/reused/skipped/skippedOversize/failed）。
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        state = extra_data.get(cls.EXTRA_ATTACHMENT_KEY)
        state = state if isinstance(state, dict) else {}
        uploaded_sys_ids = {
            str(item or "").strip()
            for item in state.get("uploadedSysIds") or []
            if str(item or "").strip()
        }
        pending = [
            item for item in items
            if str(item.get("sys_id") or "").strip() not in uploaded_sys_ids
        ]
        if not pending:
            summary["reused"] += len(items)
            return

        # 步骤1：定位飞书记录（复用回写服务定位语义；查不到记录留痕跳过，不新增行）
        record_id, locate_note = cls._locate_record_id(
            writeback=writeback, runtime_config=runtime_config, ticket=ticket
        )
        if not record_id:
            logger.warning(
                f"SN 附件同步跳过(记录定位失败): ticket_no={ticket.ticket_no}, "
                f"reason={locate_note or 'record_not_found'}"
            )
            summary["skipped"] += len(pending)
            return

        # 步骤2：目标列类型守卫 + 现值 token 读取
        field_meta = cls._run_coroutine_sync(
            TicketSnowBitableWritebackService._load_field_meta_async(runtime_config)
        )
        meta = field_meta.get(bitable_field)
        if meta:
            type_tokens = {str(meta.get("type")), str(meta.get("type_name") or ""), str(meta.get("ui_type") or "")}
            if not (type_tokens & {"17", "Attachment", "ATTACHMENT"}):
                logger.warning(
                    f"SN 附件同步目标列不是附件列: field={bitable_field}, "
                    f"type={meta.get('type')}, ui_type={meta.get('ui_type')}"
                )
                summary["skipped"] += len(pending)
                return
        # 读目标列现值：失败向上抛出（单工单 try 捕获计 failed），禁止当空列覆盖
        current_fields = cls._run_coroutine_sync(
            TicketSyncNotifyService.get_bitable_record_fields_async(config=runtime_config, record_id=record_id)
        )
        current_value = current_fields.get(bitable_field)
        # 现值 token 按"文件名→token"索引：同名复用实现追加语义不重复上传
        existing_by_name: dict[str, str] = {}
        reused_tokens: list[str] = []
        for token_item in FeishuBitableUtil.extract_attachment_tokens(current_value):
            token = str(token_item.get("fileToken") or "").strip()
            name = str(token_item.get("name") or "").strip()
            if token:
                reused_tokens.append(token)
                if name:
                    existing_by_name.setdefault(name, token)

        # 步骤3：差集附件逐个下载上传
        app_id = str(runtime_config.get("appId") or "").strip()
        app_secret = str(runtime_config.get("appSecret") or "").strip()
        app_token = str(runtime_config.get("appToken") or "").strip()
        upload_tokens: list[str] = []
        newly_uploaded_ids: list[str] = []
        for item in pending:
            att_sys_id = str(item.get("sys_id") or "").strip()
            name = str(item.get("file_name") or "").strip()
            size_bytes = int(item.get("size_bytes") or 0)
            if size_bytes > cls.MAX_ATTACHMENT_BYTES:
                logger.warning(
                    f"SN 附件超限跳过: ticket_no={ticket.ticket_no}, name={name}, size={size_bytes}"
                )
                summary["skippedOversize"] += 1
                continue
            try:
                content, content_type = cls._download_attachment_bytes(
                    db=db,
                    instance_url=instance_url,
                    attachment_sys_id=att_sys_id,
                    pull_config=pull_config,
                )
                if not content:
                    summary["failed"] += 1
                    continue
                if name and name in existing_by_name:
                    # 飞书现值已有同名文件：复用 token（追加语义），sys_id 记留痕
                    upload_tokens.append(existing_by_name[name])
                    summary["reused"] += 1
                else:
                    file_token = cls._run_coroutine_sync(
                        cls._upload_attachment_async(
                            app_id=app_id,
                            app_secret=app_secret,
                            app_token=app_token,
                            content=content,
                            name=name,
                            content_type=content_type,
                        )
                    )
                    upload_tokens.append(file_token)
                    if name:
                        existing_by_name[name] = file_token
                    summary["uploaded"] += 1
                newly_uploaded_ids.append(att_sys_id)
            except Exception as exc:
                summary["failed"] += 1
                logger.warning(
                    f"SN 附件下载/上传失败(跳过): ticket_no={ticket.ticket_no}, name={name}, error={exc}"
                )

        # 步骤4：有新 token 才 PUT（现值 token + 新 token 合并，附件列整列覆盖必须带全现值）
        if upload_tokens:
            merged = [{"file_token": token} for token in reused_tokens + upload_tokens]
            cls._run_coroutine_sync(
                TicketSyncNotifyService.update_bitable_record_fields_async(
                    config=runtime_config,
                    record_id=record_id,
                    fields={bitable_field: merged},
                )
            )
            logger.info(
                f"SN 附件同步写入成功: ticket_no={ticket.ticket_no}, record_id={record_id}, "
                f"field={bitable_field}, total={len(merged)}"
            )

        # 步骤5：留痕（快照元数据 + uploadedSysIds 追加）并立即 commit（防中途失败丢进度）
        if newly_uploaded_ids:
            cls._persist_attachment_state(db, ticket, items, uploaded_sys_ids | set(newly_uploaded_ids))

    @classmethod
    async def _upload_attachment_async(
        cls, *, app_id: str, app_secret: str, app_token: str, content: bytes, name: str, content_type: str
    ) -> str:
        """上传飞书附件列（drive/v1/medias/upload_all 同步接口包线程池，防阻塞事件循环）。"""
        if run_in_threadpool is not None:
            return await run_in_threadpool(
                TicketSyncNotifyService.upload_bitable_attachment,
                app_id=app_id,
                app_secret=app_secret,
                app_token=app_token,
                file_bytes=content,
                filename=name or "attachment.bin",
                content_type=content_type or "application/octet-stream",
            )
        return TicketSyncNotifyService.upload_bitable_attachment(
            app_id=app_id,
            app_secret=app_secret,
            app_token=app_token,
            file_bytes=content,
            filename=name or "attachment.bin",
            content_type=content_type or "application/octet-stream",
        )

    @classmethod
    def _download_attachment_bytes(
        cls,
        *,
        db: Session,
        instance_url: str,
        attachment_sys_id: str,
        pull_config: dict[str, Any],
    ) -> tuple[bytes, str]:
        """
        下载 SN 附件二进制（GET /api/now/attachment/{sys_id}/file）。

        与元数据查询差异：响应是二进制非 JSON，走独立 httpx 请求；凭证按读凭证绑定
        （credentialBindingId）经 CredentialResolveService 解析（与主拉取同源）。
        附件下载必须用附件自身 sys_id（文件名当 sys_id 会 404，2026-12-14 实测坑）。

        :param db: 数据库会话（凭证绑定解析用）。
        :param instance_url: 实例地址。
        :param attachment_sys_id: 附件自身 sys_id。
        :param pull_config: snowPull 配置（读 credentialBindingId）。
        :return: (字节, content_type)；失败抛异常由调用方计 failed。
        """
        import httpx

        auth_headers = CredentialResolveService.resolve_http_headers_sync(
            db,
            pull_config.get("credentialBindingId"),
            target_url=instance_url,
        )
        response = httpx.get(
            f"{instance_url}/api/now/attachment/{attachment_sys_id}/file",
            headers=auth_headers,
            timeout=httpx.Timeout(10.0, read=120.0),
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"SN 附件下载失败: sys_id={attachment_sys_id}, "
                f"status={response.status_code}, body={response.text[:200]}"
            )
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip()
        return response.content, content_type

    @classmethod
    def _locate_record_id(
        cls, *, writeback: dict[str, Any], runtime_config: dict[str, Any], ticket: Any
    ) -> tuple[str, str]:
        """
        定位飞书记录（共享定位器：缓存校验优先、缺失按字段反查）。

        实现过程：
        1. 从工单 extra_data 快照缓存（recordId/appToken/tableId）构造单条定位请求；
        2. 直接经 BitableRecordService 批量服务执行 locate_records（与普通回写同语义）：
           缓存可信直接复用；缓存缺失/失效才按 lookup 字段反查；重复命中判冲突；
        3. 查失败/冲突/未命中都返回原因留痕，上层跳过不新增行。

        :return: (record_id, 失败原因)；record_id 为空表示本轮跳过上传。
        """
        lookup = writeback.get("lookup") if isinstance(writeback.get("lookup"), dict) else {}
        lookup_field = str(lookup.get("bitableField") or "工单编号").strip()
        ticket_field = str(lookup.get("ticketField") or "ticket_no").strip()
        lookup_value = read_ticket_field_text(ticket, ticket_field)
        if not lookup_field or not lookup_value:
            return "", "lookup_field_or_value_missing"
        target = BitableTarget.from_config(runtime_config)
        if not target.app_id or not target.app_secret:
            return "", "missing_app_id_or_secret"
        request = TicketBitableRecordLocatorService.build_request(ticket, str(ticket.ticket_id), lookup_value)

        async def _locate() -> tuple[str, str]:
            async with BitableRecordService(target) as service:
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service,
                    lookup={**lookup, "bitableField": lookup_field},
                    requests=[request],
                )
            if request.key in located.failures:
                return "", located.failures[request.key] or "lookup_failed_no_create"
            if request.key in located.conflicts:
                return "", "lookup_conflict_no_create"
            match = located.matches.get(request.key)
            if match is not None:
                return match.record_id, ""
            if request.key in located.missing:
                return "", ""
            return "", "lookup_failed_no_create"

        return cls._run_coroutine_sync(_locate())

    @classmethod
    def _run_coroutine_sync(cls, coroutine: Any) -> Any:
        """
        在同步上下文执行协程（回写门面 writeback_for_ticket 同款双形态手法）：
        无事件循环直接 asyncio.run；已有循环（极端场景）借独立线程驱动。
        """
        import asyncio
        import concurrent.futures

        async def _run() -> Any:
            return await coroutine

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_run())
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(lambda: asyncio.run(_run())).result(timeout=120)

    @classmethod
    def _persist_attachment_state(
        cls, db: Session, ticket: Any, items: list[dict[str, Any]], uploaded_sys_ids: set[str]
    ) -> None:
        """
        附件留痕落库：extra_data.service_now_attachments 写入快照元数据 + uploadedSysIds，
        立即 commit（SN 回写重复行治理的留痕先例：分步落库防中途失败丢进度）。

        实现过程：
        1. 先 rollback 再按主键 with_for_update 重读工单行：上传/下载耗时分钟级，会话
           若持有开始于工单查询的旧快照，并发方（拉取工单段、AI 回写等）提交同一行后，
           MariaDB RR 下直接 UPDATE 会报 1020 Record has changed（行版本冲突）；
        2. 基于锁内最新行合并留痕 JSON（不覆盖 external_sync 等并发写入块），短事务立即
           commit 切断长事务；
        3. 锁外偶发 1020/1213 冲突时 rollback 后幂等重试一次，仍失败只告警——留痕属
           审计增强，不阻断同轮其余工单（uploadSysIds 缺失的下轮会重新差集补传，幂等由
           飞书现值同名复用兜底）。
        """
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                # 清掉旧读快照事务；锁定并刷新为本域合并用的最新行
                db.rollback()
                latest_ticket = TicketDao.get_ticket_for_update_sync(db, ticket.ticket_id)
                if latest_ticket is None:
                    logger.warning(f"SN 附件留痕跳过已不存在工单: ticket_id={ticket.ticket_id}")
                    return
                extra_data = latest_ticket.extra_data if isinstance(latest_ticket.extra_data, dict) else {}
                snapshot = [
                    {
                        "sysId": str(item.get("sys_id") or ""),
                        "name": str(item.get("file_name") or ""),
                        "contentType": str(item.get("content_type") or ""),
                        "sizeBytes": int(item.get("size_bytes") or 0),
                        "createdBy": str(item.get("sys_created_by") or ""),
                        "createdOn": str(item.get("sys_created_on") or ""),
                    }
                    for item in items
                ]
                extra_data[cls.EXTRA_ATTACHMENT_KEY] = {
                    "attachments": snapshot,
                    "uploadedSysIds": sorted(uploaded_sys_ids),
                    "lastSyncedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                latest_ticket.extra_data = extra_data
                # ORM 实体需要 flag_modified 标记 JSON 列变更（否则同对象重赋值可能不被判脏）；
                # 非 ORM 对象（测试替身等）无 _sa_instance_state，直接赋值已生效，跳过标记
                if hasattr(latest_ticket, "_sa_instance_state"):
                    from sqlalchemy.orm.attributes import flag_modified

                    flag_modified(latest_ticket, "extra_data")
                db.add(latest_ticket)
                db.commit()
                return
            except Exception as exc:
                last_error = exc
                # 事务已坏必须回滚清场，否则后续环节全部 PendingRollbackError
                try:
                    db.rollback()
                except Exception:
                    pass
                if attempt == 0 and cls._is_row_version_conflict(exc):
                    logger.warning(
                        f"SN 附件留痕撞行版本冲突重试: ticket_id={ticket.ticket_id}, attempt=1, error={exc}"
                    )
                    continue
        logger.warning(f"SN 附件留痕失败(不影响上传结果): ticket_id={ticket.ticket_id}, error={last_error}")

    @staticmethod
    def _is_row_version_conflict(exc: Exception) -> bool:
        """识别 MariaDB 1020 行版本冲突与 1213 死锁（重试一次即可，多次失败属持续并发）。"""
        text = str(exc)
        return "(1020," in text or "(1213," in text

    @staticmethod
    def _is_snow_owned_ticket(ticket: Any) -> bool:
        """snow_pull 来源门控（与评论段同口径：防把 SN 附件挂到其他来源同号工单）。"""
        if not ticket or not isinstance(getattr(ticket, "extra_data", None), dict):
            return False
        external_sync = ticket.extra_data.get("external_sync")
        if not isinstance(external_sync, dict):
            return False
        return str(external_sync.get("sourceSystem") or "").strip() == "snow_pull"
