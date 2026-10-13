import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.entity.do.ticket_do import TicketComment
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketFeishuMessageReconcileService:
    """
    飞书群消息对账兜底服务：定时拉取群历史消息，比对本地评论幂等键，自动补录长连接漏收的消息。

    背景：长连接通道存在固有的静默丢失风险（SDK 重连耗尽后线程退出、处理中进程重启、
    队列满丢弃等），飞书对已消费事件不保证重推。本服务是唯一能回答"有没有漏消息"
    并自动修复的机制，不依赖入站通道选型。

    对账口径：
    - 时间窗：默认回看 messageSync.reconcileLookbackMinutes 分钟（倍数压到上限内）；
    - 范围：messageSync.reconcileChatIds 配置的群；留空时回退 allowedChatIds，
      两者都为空则跳过（无界拉取全租户群消息风险过高）；
    - 幂等：复用 feishu_thread 幂等键（sha256("feishu_thread|{message_id}")），已入库的消息
      走 upsert 的 skipped 分支零成本跳过，不会重复产生评论；
    - 通道标记：入库走 inbound_channel="reconcile"，只受 messageSync.enabled 总开关约束。
    """

    SOURCE_TYPE_FEISHU_THREAD = "feishu_thread"

    # 单次对账时间窗上限（分钟）。历史默认 1440（24h）；2026-10-13 放宽：
    # 飞书 im/v1/messages 实测支持 365 天窗口（该群实测拉到 2971 条、最老至
    # 应用入群起点），窗口按 MAX_TOTAL_MESSAGES_PER_CHAT 折算分段循环拉取，
    # 上限仅用于防止误配超大值拖垮任务时长
    MAX_LOOKBACK_MINUTES = 43200
    # 单群单次拉取消息数上限（单段时间窗内的条数护栏）
    MAX_MESSAGES_PER_CHAT = 2000
    # 单群单次任务拉取消息总量护栏：分段循环的总条数上限，
    # 用于折算每段时长（lookback 分钟 × MAX_MESSAGES_PER_CHAT / MAX_TOTAL）
    MAX_TOTAL_MESSAGES_PER_CHAT = 20000

    @classmethod
    def _convert_api_message_to_event(cls, message: dict[str, Any], chat_id: str) -> dict[str, Any]:
        """
        将飞书 im/v1/messages 列表接口返回的消息转换为 webhook 事件等价的 message 结构。

        实现过程：
        - list 接口字段 msg_type/body.content/root_id 等与事件订阅的
          message_type/content 命名不同，逐字段映射后即可复用既有解析与幂等入库链路；
        - create_time 统一为毫秒字符串（list 接口本身返回毫秒字符串，事件体亦同）。

        :param message: 飞书 list 接口原始消息
        :param chat_id: 消息所属群 chat_id
        :return: 事件体 message 字典
        """
        body = message.get("body") if isinstance(message.get("body"), dict) else {}
        return {
            "message_id": str(message.get("message_id") or "").strip(),
            "root_id": str(message.get("root_id") or "").strip(),
            "parent_id": str(message.get("parent_id") or "").strip(),
            "thread_id": str(message.get("thread_id") or "").strip(),
            "chat_id": str(chat_id or message.get("chat_id") or "").strip(),
            "message_type": str(message.get("msg_type") or message.get("message_type") or "").strip(),
            "content": body.get("content") or message.get("content") or "",
            "create_time": str(message.get("create_time") or "").strip(),
            "update_time": str(message.get("update_time") or "").strip(),
            "mentions": message.get("mentions") if isinstance(message.get("mentions"), list) else [],
            "chat_type": str(message.get("chat_type") or "group").strip(),
        }

    @classmethod
    async def list_existing_message_ids_async(
        cls,
        db: AsyncSession,
        *,
        message_ids: list[str],
    ) -> set[str]:
        """
        批量查询已入库的 feishu_thread 来源 message_id 集合。

        实现过程：直接按索引列 source_type+source_record_id 查询评论表，
        命中即视为已入库（幂等入库保证同一 message_id 只会生成一条评论）。

        :param db: 异步数据库会话
        :param message_ids: 待核对的消息 ID 列表
        :return: 已入库的 message_id 集合
        """
        normalized = [str(item or "").strip() for item in message_ids if str(item or "").strip()]
        if not normalized:
            return set()
        rows = (
            await db.execute(
                select(TicketComment.source_record_id).where(
                    TicketComment.source_type == cls.SOURCE_TYPE_FEISHU_THREAD,
                    TicketComment.source_record_id.in_(normalized),
                )
            )
        ).all()
        return {str(row[0] or "").strip() for row in rows if str(row[0] or "").strip()}

    @classmethod
    async def _reconcile_chat_messages(
        cls,
        db: AsyncSession,
        *,
        app_id: str,
        chat_id: str,
        messages: list[dict[str, Any]],
        chat_result: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        """
        对单段拉取的消息做幂等比对与补录（2026-10-13 自单循环拆出，供分段循环复用）。

        实现过程：
        1. 批量查已入库 message_id 集合，命中即跳过；
        2. 缺失消息构造事件体走主链路补录（inbound_channel="reconcile"）；
        3. 单条失败 rollback 隔离，不毒化会话（否则后续全部连锁失败，生产实锤）。

        :param db: 异步数据库会话
        :param app_id: 飞书应用 app_id（构造事件体 header 用）
        :param chat_id: 消息所属群 chat_id
        :param messages: 该段拉取到的飞书原始消息列表
        :param chat_result: 单群结果累计器（原地更新 fetched/missing/processed）
        :param summary: 全局结果累计器（原地更新 missing/created/updated/skipped/failed）
        """
        if not messages:
            return
        message_ids = [str(item.get("message_id") or "") for item in messages]
        existing_ids = await cls.list_existing_message_ids_async(db, message_ids=message_ids)
        for message in messages:
            message_id = str(message.get("message_id") or "").strip()
            if not message_id or message_id in existing_ids:
                continue
            chat_result["missing"] += 1
            summary["missing"] += 1
            event_payload = {
                "schema": "2.0",
                "header": {
                    "event_id": f"reconcile_{chat_id}_{message_id}",
                    "token": "",
                    "create_time": str(message.get("create_time") or ""),
                    "event_type": "im.message.receive_v1",
                    "tenant_key": "",
                    "app_id": app_id,
                },
                "event": {
                    # 对账补录按事件体 sender 语义构造：sender_id.open_id 供显示名
                    # 解析与 @ 还原使用；list 接口 sender 为 dict，须经
                    # _extract_reconcile_sender_open_id 提取，禁止 str() 直接
                    # 字符串化（会把整字典塞进 user_name 触发 1406 列超长，
                    # 2026-10-13 生产实锤导致对账 99 条全部补录失败）
                    "sender": {
                        "sender_id": {
                            "open_id": cls._extract_reconcile_sender_open_id(message)
                        }
                    },
                    "message": cls._convert_api_message_to_event(message, chat_id),
                },
            }
            try:
                result = await TicketMessageSyncService.handle_feishu_message_event_async(
                    db, event_payload, inbound_channel="reconcile"
                )
                if result.get("skipped"):
                    summary["skippedCount"] += 1
                else:
                    chat_result["processed"] += 1
                    action = str(result.get("commentAction") or "")
                    if action == "created":
                        summary["created"] += 1
                    elif action == "updated":
                        summary["updated"] += 1
            except Exception as exc:
                summary["failed"] += 1
                logger.exception(
                    f"飞书群消息对账补录失败: chat_id={chat_id}, message_id={message_id}, error={exc}"
                )
                # 单条失败必须回滚，否则会话进入 PendingRollbackError 状态，
                # 本轮后续所有消息连锁失败（2026-10-13 生产实锤）
                await db.rollback()

    @classmethod
    def _extract_reconcile_sender_open_id(cls, message: dict[str, Any]) -> str:
        """
        从 list 接口消息的 sender 字段提取发送人 open_id。

        实现过程：
        - list 接口 sender 为 dict 形态：{"id": "ou_xxx", "id_type": "open_id", "sender_type": "user"}；
        - 仅 id_type=open_id 且 sender_type=user 时返回 id（机器人 app 消息 id_type=app_id，
          不作为 open_id，主链路显示名回退"飞书用户"）；
        - 历史兼容：sender 直接是 open_id 字符串时原样返回。

        :param message: 飞书 list 接口原始消息
        :return: 发送人 open_id；无法提取时返回空字符串
        """
        sender_value = message.get("sender")
        if isinstance(sender_value, dict):
            sender_id = str(sender_value.get("id") or "").strip()
            id_type = str(sender_value.get("id_type") or "").strip()
            sender_type = str(sender_value.get("sender_type") or "").strip()
            if sender_id and id_type == "open_id" and sender_type == "user":
                return sender_id
            return ""
        return str(sender_value or "").strip()

    @classmethod
    async def run_reconcile_async(
        cls,
        db: AsyncSession,
        *,
        trigger_source: str = "scheduler",
        lookback_minutes: int | None = None,
        chat_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """
        执行一次群消息对账：拉时间窗内群消息，缺失的消息走主链路补录。

        实现过程：
        1. 读 messageSync 配置，总开关未启用直接跳过；
        2. 解析对账群列表（参数 > reconcileChatIds > allowedChatIds，全空则跳过）；
        3. 逐群拉时间窗消息（start_time = now - lookback）；
        4. 批量查本地已入库 message_id，缺失的转换事件体后调用
           handle_feishu_message_event_async(inbound_channel="reconcile") 补录；
        5. 汇总各群拉取数/缺失数/补录结果落日志并返回。

        :param db: 异步数据库会话
        :param trigger_source: 触发来源（scheduler/manual）
        :param lookback_minutes: 回看时间窗（分钟），缺省用配置值
        :param chat_ids: 对账群列表覆盖，缺省用配置值
        :return: 对账结果摘要
        """
        sync_config = await TicketSyncConfigService.load_sync_config(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_config.get("enabled")):
            logger.info(f"飞书群消息对账已跳过: messageSync.enabled=false, trigger={trigger_source}")
            return {"skipped": True, "skipReason": "messageSync 未启用", "triggerSource": trigger_source}

        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        app_id, app_secret = await TicketSyncNotifyService.resolve_feishu_auth_async(
            {**feishu_auth, **group_config}
        )
        if not app_id or not app_secret:
            return {"skipped": True, "skipReason": "缺少飞书应用凭证", "triggerSource": trigger_source}

        lookback = int(
            lookback_minutes
            if lookback_minutes is not None
            else message_config.get("reconcileLookbackMinutes", 120)
        )
        lookback = max(5, min(lookback, cls.MAX_LOOKBACK_MINUTES))
        raw_chat_ids = (
            chat_ids
            if chat_ids is not None
            else (
                message_config.get("reconcileChatIds")
                if isinstance(message_config.get("reconcileChatIds"), list) and message_config.get("reconcileChatIds")
                else message_config.get("allowedChatIds")
            )
        )
        target_chat_ids = [str(item or "").strip() for item in (raw_chat_ids or []) if str(item or "").strip()]
        # 白名单同样约束对账范围，防止配置漂移后对账把白名单外的群消息也拉进来
        allowed_chat_ids = message_config.get("allowedChatIds")
        if isinstance(allowed_chat_ids, list) and allowed_chat_ids:
            allowed_set = {str(item or "").strip() for item in allowed_chat_ids if str(item or "").strip()}
            target_chat_ids = [item for item in target_chat_ids if item in allowed_set]
        if not target_chat_ids:
            logger.info(
                f"飞书群消息对账已跳过: 未配置对账群(reconcileChatIds/allowedChatIds 均为空), trigger={trigger_source}"
            )
            return {"skipped": True, "skipReason": "未配置对账群", "triggerSource": trigger_source}

        end_time_ms = int(time.time() * 1000)
        start_time_ms = end_time_ms - lookback * 60 * 1000
        summary: dict[str, Any] = {
            "triggerSource": trigger_source,
            "skipped": False,
            "lookbackMinutes": lookback,
            "chatCount": len(target_chat_ids),
            "fetched": 0,
            "missing": 0,
            "created": 0,
            "updated": 0,
            "skippedCount": 0,
            "failed": 0,
            "chatResults": [],
        }
        logger.info(
            f"飞书群消息对账开始: trigger={trigger_source}, chats={len(target_chat_ids)}, lookback={lookback}min"
        )
        for chat_id in target_chat_ids:
            chat_result: dict[str, Any] = {"chatId": chat_id, "fetched": 0, "missing": 0, "processed": 0}
            try:
                # 按时间分段循环拉取：单次拉取有 MAX_MESSAGES_PER_CHAT 条数上限，
                # 长窗口（如补历史）会被截断，按 max_messages 折算段数循环覆盖全窗口
                segment_minutes = max(
                    5, int(cls.MAX_MESSAGES_PER_CHAT * lookback / max(cls.MAX_TOTAL_MESSAGES_PER_CHAT, 1))
                )
                segment_end_ms = end_time_ms
                while segment_end_ms > start_time_ms:
                    segment_start_ms = max(segment_end_ms - segment_minutes * 60 * 1000, start_time_ms)
                    messages = await TicketSyncNotifyService.list_chat_messages_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        chat_id=chat_id,
                        start_time_ms=segment_start_ms,
                        end_time_ms=segment_end_ms,
                        max_messages=cls.MAX_MESSAGES_PER_CHAT,
                    )
                    chat_result["fetched"] += len(messages)
                    summary["fetched"] += len(messages)
                    await cls._reconcile_chat_messages(
                        db,
                        app_id=app_id,
                        chat_id=chat_id,
                        messages=messages,
                        chat_result=chat_result,
                        summary=summary,
                    )
                    segment_end_ms = segment_start_ms
                    # 提前停止：已覆盖到窗口起点则结束；段内消息数远低于上限说明该段
                    # 数据稀疏，再往前的段大概率也稀疏，但补历史场景宁可多跑也不漏
                    if segment_start_ms <= start_time_ms:
                        break
            except Exception as exc:
                logger.exception(f"飞书群消息对账拉取失败: chat_id={chat_id}, error={exc}")
                summary["failed"] += 1
            summary["chatResults"].append(chat_result)
        logger.info(
            f"飞书群消息对账完成: trigger={trigger_source}, fetched={summary['fetched']}, "
            f"missing={summary['missing']}, created={summary['created']}, updated={summary['updated']}, "
            f"skipped={summary['skippedCount']}, failed={summary['failed']}"
        )
        return summary
