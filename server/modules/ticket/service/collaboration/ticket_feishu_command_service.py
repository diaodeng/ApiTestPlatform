"""飞书话题 @机器人 指令解析服务（AI 续析触发）。

工单话题内用户 @机器人 发送以关键词开头（如「分析 xxx」「继续分析 xxx」）的
消息时，解析指令并触发工单 AI 分析：@ 消息文本（剔除 @ 占位符）作为
extraInstruction，「继续分析」前缀映射 resume=True 复用上次 AI 会话，
并立即向话题回帖确认；终态结果复用现有 AI 结果卡回帖链路。

接入点：TicketMessageSyncService.handle_feishu_message_event_async 在工单
匹配成功后、落评论前调用本服务；命中指令时消息不再落评论（避免指令文本
同时以 extraInstruction + 评论双份进入分析输入）。

安全与防护：
- 配置开关：messageSync.aiCommandEnabled（默认 False，上线零行为变化）；
- 群白名单：消息事件主链路已做 allowedChatIds 门禁，本服务不再重复校验；
- 机器人识别：优先解析机器人 open_id（GET /bot/v3/info，按 appId 缓存），
  要求 @ 提及中包含机器人；机器人 open_id 解析失败时降级为"任意 @ + 关键词"
  即触发（与"暂不限制用户"的口径一致），降级会记 warning 日志；
- 幂等/频控：按 message_id 去重（事件重发不重复触发）+ 同话题最小间隔限频。

边界说明：
- 本服务只做"消息 → 指令 → 触发 + 回帖确认"，不承载分析执行逻辑（分析由
  TicketAiAnalysisService 现成链路完成）；
- 全程使用异步方法（AsyncSession / 异步回帖 / 异步 httpx），不阻塞事件循环。
"""

import threading
import time
from typing import Any

import httpx

from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from modules.ticket.entity.vo.ticket_vo import TicketAiAnalysisRequestModel
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger

# 触发关键词（前缀匹配，顺序即匹配优先级）：
# (关键词, 指令类型, 附加标志)——analysis 类附加标志=是否复用上次AI会话（resume），
# stats 类（统计）附加标志未使用。
COMMAND_KEYWORDS: tuple[tuple[str, str, bool], ...] = (
    ("继续分析", "analysis", True),   # 复用上次AI会话继续追问
    ("重新分析", "analysis", False),  # 重新分析=全新分析（不复用会话，不强制刷新已有成功结果）
    ("分析", "analysis", False),
    ("统计", "stats", False),         # 统计指令：意图识别 → 统计方案/SQL片段 → 文件发话题
)
# 同话题指令最小间隔（秒）：防止连环@刷分析任务
COMMAND_THREAD_MIN_INTERVAL_SEC = 30
# message_id 幂等缓存 TTL（秒）
COMMAND_DEDUP_TTL_SEC = 600


class TicketFeishuCommandService:
    """飞书话题 @机器人 指令解析服务（全异步，运行在事件派发消费协程内）。"""

    # 机器人 open_id 缓存：app_id -> (open_id, 解析时间)，失败不缓存（下次重试）
    _bot_open_id_cache: dict[str, tuple[str, float]] = {}
    # message_id 幂等缓存
    _handled_message_at: dict[str, float] = {}
    # 话题限频缓存：thread_id -> 最近触发时间
    _thread_last_trigger_at: dict[str, float] = {}
    _lock = threading.Lock()

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------

    @classmethod
    async def detect_and_dispatch_async(
        cls,
        db,
        *,
        sync_config: dict[str, Any],
        message_config: dict[str, Any],
        ticket: Any,
        text: str,
        mentions: list[Any],
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any] | None:
        """
        解析话题消息是否为 @机器人 AI 指令；命中则触发分析并回帖确认。

        实现过程：
        1. 开关关闭 → 返回 None（走正常落评论链路）；
        2. message_id 幂等 + 话题限频；
        3. 关键词前缀匹配（剔除 @ 占位符后的正文）；
        4. @ 机器人识别（bot open_id 解析失败降级为任意 @）；
        5. 调 AI 分析创建（extraInstruction=指令文本，resume=关键词映射）；
        6. 异步回帖确认（成功/失败都回帖，让群内可见结果）。

        :param db: 异步数据库会话（消息同步主链路的会话）
        :param sync_config: 完整同步配置
        :param message_config: messageSync 配置块
        :param ticket: 已匹配的工单 ORM 实体
        :param text: 消息正文（含 @ 占位符）
        :param mentions: 归一化后的 mentions 列表（dict 形态）
        :param sender_open_id: 发送人 open_id
        :param message_id: 消息 ID
        :param thread_id: 话题 ID
        :return: 指令处理摘要 dict；None=非指令消息（继续正常链路）
        """
        if not bool(message_config.get("aiCommandEnabled")):
            return None
        if not message_id or cls._mark_message_seen(message_id):
            # 同消息重复处理（事件重发）：直接当指令已处理消费掉，避免落重复评论
            if message_id:
                logger.info(f"飞书AI指令重复消息忽略: message_id={message_id}")
                return {"action": "ai_command", "skipped": "duplicate_message"}
            return None

        keyword, command_kind, command_extra = cls._match_command_keyword(text)
        if keyword is None:
            return None

        if not cls._is_bot_mentioned(sync_config, mentions):
            logger.info(
                f"飞书AI指令跳过: 未@机器人, ticket_id={ticket.ticket_id}, messageId={message_id}"
            )
            return None

        if not cls._check_thread_rate_limit(thread_id):
            logger.warning(
                f"飞书AI指令被限频跳过: ticket_id={ticket.ticket_id}, thread_id={thread_id}, "
                f"minInterval={COMMAND_THREAD_MIN_INTERVAL_SEC}s"
            )
            return {"action": "ai_command", "skipped": "rate_limited"}

        instruction = cls.strip_mention_placeholders(text)
        logger.info(
            f"飞书AI指令命中: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"keyword={keyword!r}, kind={command_kind!r}, sender={sender_open_id}, "
            f"instruction={instruction[:100]!r}"
        )

        # 统计指令：委托统计指令服务（意图识别 → 统计方案/SQL片段 → 文件发话题）
        if command_kind == "stats":
            from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
                TicketFeishuStatsCommandService,
            )

            stats_result = await TicketFeishuStatsCommandService.handle_stats_command_async(
                db,
                sync_config=sync_config,
                ticket=ticket,
                instruction=instruction,
                sender_open_id=sender_open_id,
                message_id=message_id,
                thread_id=thread_id,
            )
            return {
                "action": "stats_command",
                "ticketId": ticket.ticket_id,
                "ticketNo": ticket.ticket_no,
                **stats_result,
            }

        # 触发 AI 分析（复用现成创建链路；skip_question_message=True 避免指令文本
        # 以 question 消息重复进入消息流）
        current_user = CurrentUserModel(
            permissions=[],
            roles=[],
            user=UserInfoModel(
                userName=f"feishu:{sender_open_id}" if sender_open_id else "feishu:unknown",
                nickName=f"feishu:{sender_open_id}" if sender_open_id else "feishu:unknown",
            ),
        )
        request = TicketAiAnalysisRequestModel(
            extra_instruction=instruction,
            resume=bool(command_extra),
            skip_question_message=True,
        )
        try:
            result = await TicketAiAnalysisService.create_analysis_task_services_async(
                db, ticket.ticket_id, request, current_user
            )
        except Exception as exc:
            logger.exception(
                f"飞书AI指令触发分析异常: ticket_id={ticket.ticket_id}, error={exc}"
            )
            result = None
            await cls._reply_command_ack_async(
                sync_config,
                message_id=message_id,
                text=f"⚠️ 接续分析失败：{exc}",
            )
        if result is not None:
            if result.is_success:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text=(
                        f"🤖 已接续分析（{'复用上次会话' if command_extra else '全新分析'}），"
                        f"完成后将在本话题回帖结果。\n补充说明：{instruction or '（无）'}"
                    ),
                )
            else:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text=f"⚠️ 未接续分析：{result.message}",
                )
            return {
                "action": "ai_command",
                "ticketId": ticket.ticket_id,
                "ticketNo": ticket.ticket_no,
                "keyword": keyword,
                "resume": bool(command_extra),
                "triggered": bool(result.is_success),
                "message": result.message,
            }
        return {"action": "ai_command", "ticketId": ticket.ticket_id, "triggered": False}

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    @classmethod
    def _match_command_keyword(cls, text: str) -> tuple[str | None, str, Any]:
        """
        关键词前缀匹配。

        实现过程：剔除 @ 占位符（@_user_N）与首尾空白后按 COMMAND_KEYWORDS 顺序
        前缀匹配；命中返回 (关键词, 指令类型, 附加标志)，未命中返回 (None, "", False)。
        """
        stripped = cls.strip_mention_placeholders(text)
        for keyword, command_kind, command_extra in COMMAND_KEYWORDS:
            if stripped.startswith(keyword):
                return keyword, command_kind, command_extra
        return None, "", False

    @classmethod
    def strip_mention_placeholders(cls, text: str) -> str:
        """
        剔除消息文本中的 @ 占位符（@_user_N 形态）并修剪首尾空白。

        实现过程：飞书文本消息中 @ 人的位置以 @_user_N 占位，正文解析时
        逐 token 剔除以 @_ 开头的 token 后重新拼接。
        """
        tokens = [t for t in str(text or "").split() if not t.startswith("@_")]
        return " ".join(tokens).strip()

    @classmethod
    def _is_bot_mentioned(cls, sync_config: dict[str, Any], mentions: list[Any]) -> bool:
        """
        判断消息是否 @ 了机器人。

        实现过程：
        - mentions 为空 → False（不 @ 人直接说"分析"不触发）；
        - 解析机器人 open_id（缓存）：命中比较提及列表；解析失败降级为
          "存在任意提及即视为 @ 机器人"，并记 warning 便于补配置。
        """
        normalized_mentions = [m for m in (mentions or []) if isinstance(m, dict)]
        if not normalized_mentions:
            return False
        mentioned_open_ids = {
            str(m.get("openId") or "").strip()
            for m in normalized_mentions
        }
        mentioned_open_ids.discard("")
        bot_open_id = cls._resolve_bot_open_id_cached(sync_config)
        if bot_open_id:
            return bot_open_id in mentioned_open_ids
        logger.warning(
            "飞书AI指令: 机器人 open_id 解析失败，降级为任意@触发（建议检查飞书应用凭证）"
        )
        return bool(mentioned_open_ids)

    @classmethod
    def _resolve_bot_open_id_cached(cls, sync_config: dict[str, Any]) -> str:
        """
        解析当前飞书应用的机器人 open_id（带缓存，同步 httpx）。

        实现过程：凭证从 feishuAuth + groupPush 解析（与群推送同源）；缓存 1 小时，
        过期重取；失败返回空串（调用方降级），异常不向上抛。
        注意：本方法在协程内被调用但使用同步 httpx —— 仅用于 ≤1 次/小时的
        缓存未命中路径，请求超时 5 秒，阻塞时长可控；常态走缓存零请求。
        """

        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})
        if not app_id or not app_secret:
            return ""
        now = time.time()
        with cls._lock:
            cached = cls._bot_open_id_cache.get(app_id)
            if cached and now - cached[1] < 3600 and cached[0]:
                return cached[0]
        try:
            token = TicketSyncNotifyService.get_tenant_access_token(app_id, app_secret)
            response = httpx.post(
                "https://open.feishu.cn/open-apis/bot/v3/info",
                headers={"Authorization": f"Bearer {token}"},
                timeout=5.0,
            )
            bot_open_id = str((response.json() or {}).get("open_id") or "").strip()
        except Exception as exc:
            logger.warning(f"飞书机器人 open_id 解析失败: app_id={app_id}, error={exc}")
            return ""
        if bot_open_id:
            with cls._lock:
                cls._bot_open_id_cache[app_id] = (bot_open_id, now)
        return bot_open_id

    @classmethod
    async def _reply_command_ack_async(
        cls,
        sync_config: dict[str, Any],
        *,
        message_id: str,
        text: str,
    ) -> None:
        """
        指令处理结果回帖到话题（异步，失败只记日志不影响主链路）。

        实现过程：直接回复触发指令的那条消息（reply 语义天然落在其话题内）；
        回帖失败（如无权限/消息被删）仅记 warning。
        """
        try:

            feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
            group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})
            if not app_id or not app_secret:
                logger.warning("飞书AI指令回帖跳过: 飞书应用凭证未配置")
                return
            await TicketSyncNotifyService.send_feishu_thread_reply_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=message_id,
                content=text,
                reply_in_thread=True,
            )
        except Exception as exc:
            logger.warning(f"飞书AI指令回帖失败(忽略): message_id={message_id}, error={exc}")

    @classmethod
    def _mark_message_seen(cls, message_id: str) -> bool:
        """
        message_id 幂等登记，返回 True 表示此前已处理过。

        实现过程：TTL 内存去重，登记时顺带清理过期项。
        注意：与卡片回调的"首次返回 False"相反，这里返回值直接表示"重复"。
        """
        now = time.time()
        with cls._lock:
            stale = [k for k, t in cls._handled_message_at.items() if now - t > COMMAND_DEDUP_TTL_SEC]
            for key in stale:
                cls._handled_message_at.pop(key, None)
            if message_id in cls._handled_message_at:
                return True
            cls._handled_message_at[message_id] = now
            return False

    @classmethod
    def _check_thread_rate_limit(cls, thread_id: str) -> bool:
        """
        话题级限频：同一话题 COMMAND_THREAD_MIN_INTERVAL_SEC 秒内只允许触发一次。

        :return: True=允许触发（并登记本次时间）；False=窗口内已有触发
        """
        if not thread_id:
            return True
        now = time.time()
        with cls._lock:
            last = cls._thread_last_trigger_at.get(thread_id, 0.0)
            if now - last < COMMAND_THREAD_MIN_INTERVAL_SEC:
                return False
            cls._thread_last_trigger_at[thread_id] = now
            # 防膨胀：缓存超过 500 个话题时清理过期项
            if len(cls._thread_last_trigger_at) > 500:
                for key in [
                    k for k, t in cls._thread_last_trigger_at.items()
                    if now - t > COMMAND_THREAD_MIN_INTERVAL_SEC
                ]:
                    cls._thread_last_trigger_at.pop(key, None)
            return True
