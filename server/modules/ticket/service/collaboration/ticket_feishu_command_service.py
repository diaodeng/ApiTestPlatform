"""飞书话题 @机器人 指令解析服务（AI 续析/统计/帮助/自由问答）。

工单话题内用户 @机器人 发送以关键词开头（如「分析 xxx」「继续分析 xxx」）的
消息时，解析指令并触发工单 AI 分析：@ 消息文本（剔除 @ 占位符）作为
extraInstruction，「继续分析」前缀映射 resume=True 复用上次 AI 会话，
并立即向话题回帖确认；终态结果复用现有 AI 结果卡回帖链路。

- 帮助指令：@机器人 发送「help/?/？/帮助」（全等匹配，关键词可配置）时回帖
  指令帮助（从当前配置渲染，含各指令关键词与用法）；
- 自由问答：messageSync.aiFreeCommandEnabled 开启时，@机器人 发送非指令
  关键词文本 → 组装工单上下文调用轻量 AI 回答并回帖话题（Provider/模型/超时
  复用 AI 分类任务配置 resolve_task_settings("aiClassification")）；
- 指令关键词可配置：messageSync.aiCommandKeywords 槽位（留空禁用对应指令），
  默认值即原内置关键词；前缀匹配按关键词长度优先（避免"分析"吃掉"继续分析"）。

接入点：TicketMessageSyncService.handle_feishu_message_event_async 在工单
匹配成功后、落评论前调用本服务；命中指令时消息不再落评论（避免指令文本
同时以 extraInstruction + 评论双份进入分析输入）。

安全与防护：
- 配置开关：messageSync.aiCommandEnabled / aiFreeCommandEnabled（默认 False，上线零行为变化）；
- 群白名单：消息事件主链路已做 allowedChatIds 门禁，本服务不再重复校验；
- 机器人识别：优先解析机器人 open_id（GET /bot/v3/info，响应体 bot.open_id 嵌套层，
  按 appId 缓存），要求 @ 提及中包含机器人；open_id 解析失败时不触发
  （2026-12-03 修复：不再降级为"任意 @ 触发"，避免 @ 同事误触发指令）；
- 幂等/频控：按 message_id 去重（事件重发不重复触发）+ 同话题最小间隔限频。

边界说明：
- 本服务只做"消息 → 指令 → 触发 + 回帖确认"，不承载分析执行逻辑（分析由
  TicketAiAnalysisService 现成链路完成）；
- 全程使用异步方法（AsyncSession / 异步回帖 / 异步 httpx），不阻塞事件循环。
"""

import asyncio
import threading
import time
from datetime import datetime
from typing import Any

import httpx

from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService
from module_admin.service.ai_provider_protocol_service import AiProviderProtocolService
from modules.ticket.entity.vo.ticket_vo import TicketAiAnalysisRequestModel
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger

# 统一意图识别的意图清单（轻量 AI 在其中做选择，替代关键词匹配——新增指令只改这里）：
# (意图码, 说明)。analysis 类由 resume 参数区分全新/继续分析。
INTENT_CATALOG: tuple[tuple[str, str], ...] = (
    ("analysis", "要求对工单发起或继续 AI 分析（如：分析一下、继续分析重点看超时、重新分析）"),
    ("stats", "统计/汇总类诉求（如：统计各个优先级的工单数量、统计本周故障情况），目标从统计方案与 SQL 片段候选中选择"),
    ("logpull", "要求拉取/重新拉取日志（如：拉取11号的日志、重新拉日志），可附带日期"),
    ("help", "询问机器人能做什么/怎么用（如：help、你能干什么、怎么用）"),
    ("chat", "普通问答/其他诉求，结合工单上下文回答（如：这个单子的根因是什么）"),
)
# 意图置信度阈值：低于该值视为未命中，回帖候选让用户改说法
INTENT_CONFIDENCE_THRESHOLD = 0.6
# 意图识别候选上限（统计目标过多时截断防提示词过长，与统计指令口径一致）
INTENT_CANDIDATE_LIMIT = 80
# 同话题指令最小间隔（秒）：防止连环@刷分析任务
COMMAND_THREAD_MIN_INTERVAL_SEC = 30
# message_id 幂等缓存 TTL（秒）
COMMAND_DEDUP_TTL_SEC = 600
# 自由问答工单上下文截断长度（字符）：控制 prompt 体积与轻量 AI 成本
FREE_COMMAND_CONTEXT_LIMIT = 2000
# 自由问答回复截断长度（字符）：超长截断提示
FREE_COMMAND_REPLY_LIMIT = 4000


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
        话题 @机器人 消息统一入口：轻量 AI 识别意图后分发执行。

        实现过程：
        1. 总开关关闭 → 返回 None（走正常落评论链路）；
        2. message_id 幂等 + @ 机器人识别 + 话题限频；
        3. 统一轻量 AI 意图识别（候选=意图清单+统计方案/SQL片段，输出 intent+confidence+params）；
        4. 置信度低于阈值 → 回帖候选让用户改说法，不执行不落评论；
        5. 按意图分发：analysis（触发 AI 分析）/ stats（统计执行）/ logpull（拉日志+可选自动续析）
           / help（帮助卡片）/ chat（自由问答开关关闭时落普通评论）。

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

        instruction = cls.strip_mention_placeholders(text)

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

        # 统一轻量 AI 意图识别（候选含统计目标，识别失败/低置信度均有友好回帖）
        intent = await cls._resolve_unified_intent_async(db, sync_config, ticket, instruction, message_id)
        if intent is None:
            # 识别失败已回帖提示；消息按普通评论落库保证不丢
            return None
        intent_type = str(intent.get("intent") or "").strip().lower()
        try:
            confidence = float(intent.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        resume = bool(intent.get("resume"))
        logger.info(
            f"飞书AI意图识别完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"intent={intent_type!r}, confidence={confidence}, resume={resume}, "
            f"sender={sender_open_id}, instruction={instruction[:100]!r}"
        )

        # 低置信度：回帖候选让用户改说法，不执行不落评论
        if intent_type not in {kind for kind, _desc in INTENT_CATALOG} or confidence < INTENT_CONFIDENCE_THRESHOLD:
            await cls._reply_command_ack_async(
                sync_config,
                message_id=message_id,
                text=(
                    "🤔 不太确定你的意图，请换个说法，例如：\n"
                    "• 分析下支付失败的原因（发起 AI 分析）\n"
                    "• 继续分析，重点看超时（复用上次会话追问）\n"
                    "• 统计各个优先级的工单数量（统计）\n"
                    "• 拉取11号的日志（拉日志，可加\"继续分析\"）\n"
                    "• help（查看全部能力）"
                ),
            )
            return {
                "action": "intent_ambiguous",
                "ticketId": ticket.ticket_id,
                "intentType": intent_type,
                "confidence": confidence,
            }

        # 帮助：回帖能力清单卡片
        if intent_type == "help":
            await cls._reply_help_card_async(sync_config, message_id=message_id, message_config=message_config)
            return {"action": "help_command", "ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no}

        # 拉日志：找最近一条拉取记录重建参数覆盖日期，resume 时拉取完成后自动续析
        if intent_type == "logpull":
            return await cls._handle_logpull_intent_async(
                sync_config=sync_config,
                ticket=ticket,
                intent=intent,
                instruction=instruction,
                sender_open_id=sender_open_id,
                message_id=message_id,
                thread_id=thread_id,
            )

        # 统计：统一意图已识别出统计目标（类型/编号/变量），委托统计执行层
        if intent_type == "stats":
            from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
                TicketFeishuStatsCommandService,
            )

            stats_result = await TicketFeishuStatsCommandService.execute_resolved_stats_async(
                db,
                sync_config=sync_config,
                ticket=ticket,
                intent=intent,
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

        # 自由问答：chat 意图，独立开关关闭时落普通评论（历史行为）
        if intent_type == "chat":
            if not bool(message_config.get("aiFreeCommandEnabled")):
                return None
            return await cls._handle_free_command_async(
                db,
                sync_config=sync_config,
                message_config=message_config,
                ticket=ticket,
                instruction=instruction,
                sender_open_id=sender_open_id,
                message_id=message_id,
                thread_id=thread_id,
            )

        # analysis：触发 AI 分析（resume=复用上次会话；skip_question_message=True 避免
        # 指令文本以 question 消息重复进入消息流）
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
            resume=resume,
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
                text=f"⚠️ 分析发起失败：{cls.friendly_error_message(exc)}",
            )
        if result is not None:
            if result.is_success:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text=(
                        f"🤖 已发起分析（{'复用上次会话' if resume else '全新分析'}），"
                        f"完成后将在本话题回帖结果。\n补充说明：{instruction or '（无）'}"
                    ),
                )
            else:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text=f"⚠️ 未发起分析：{result.message}",
                )
            return {
                "action": "ai_command",
                "ticketId": ticket.ticket_id,
                "ticketNo": ticket.ticket_no,
                "resume": resume,
                "triggered": bool(result.is_success),
                "message": result.message,
            }
        return {"action": "ai_command", "ticketId": ticket.ticket_id, "triggered": False}

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    @classmethod
    def _build_intent_system_prompt(cls) -> str:
        """统一意图识别系统提示词：意图清单内做选择 + 提取参数，绝不编造。"""
        intent_lines = "\n".join(f"- {code}: {desc}" for code, desc in INTENT_CATALOG)
        return (
            "你是工单群机器人的意图识别器。根据用户的话（已剔除@占位符），从意图清单中选择最匹配的一个意图，"
            "并提取参数；统计意图需同时从统计目标候选中选择目标并填变量。\n"
            f"意图清单：\n{intent_lines}\n\n"
            "输出严格 JSON（不要多余文本）：\n"
            '{"intent": "analysis|stats|logpull|help|chat",\n'
            ' "confidence": 0到1之间的小数,\n'
            ' "resume": true表示复用上次分析会话(继续分析/接着分析等), false表示全新, 仅analysis有,\n'
            ' "date": "logpull 时的日志日期 YYYY-MM-DD（如"11号"按当前月份推断），其他意图为空,\n'
            ' "instruction": "用户原话全文",\n'
            ' "statsTarget": {  仅 intent=stats 时输出，其他意图为 null,\n'
            '   "type": "profile|snippet",\n'
            '   "code": "profile 的编号",\n'
            '   "snippetId": "snippet 的编号",\n'
            '   "variables": {"变量名": "从用户原话提取的值"},\n'
            '   "source": "用户原话里提到的数据源/环境语义（如生产/线上/prod/测试/test），'
            '需与候选数据源编码匹配；未提到输出 null" }\n'
            "}\n"
            "规则：\n"
            "- 只能在意图清单内选择；拿不准时 intent=chat 且 confidence 给低值；\n"
            "- confidence 低于 0.6 会被要求改说法，请诚实评估；\n"
            "- 统计目标必须在候选清单内选择，变量值优先从用户原话提取；\n"
            "- 用户说\"按工单统计/统计工单中的xxx\"且工单上下文可用时，从工单描述的"
            "表格/文本中提取字段值作为变量值（如 voucherNumber 列提取为逗号分隔列表、"
            "日期提取为 YYYYMMDD）；上下文里找不到时输出空字符串，绝不猜测编造；\n"
            "- statsTarget.source 只做语义到编码的映射（生产/线上→prod、测试→test 等，以候选数据源编码为准），"
            "用户没提环境/数据源时输出 null，绝不猜测；\n"
            '- "重新拉取日志继续分析"= intent=logpull 且 resume=true；只说拉日志未提分析 = resume=false。'
        )

    @classmethod
    def _build_intent_user_prompt(
        cls, candidates: list[dict[str, Any]], instruction: str, ticket: Any = None
    ) -> str:
        """
        统一意图识别用户提示词：工单上下文 + 统计目标候选清单 + 用户原话。

        工单上下文由统计指令服务构造（标题/快照/描述截断），供统计意图从
        工单内容提取变量值（如 GV 差异日报里的 voucherNumber 列表）；工单
        缺失或无内容时该块为空串，不影响原有候选+原话结构。
        """
        from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
            TicketFeishuStatsCommandService,
        )

        candidate_lines = []
        for item in candidates[:INTENT_CANDIDATE_LIMIT]:
            if item.get("type") == "profile":
                candidate_lines.append(f"- [统计方案] code={item.get('code')} 名称={item.get('label')}")
            else:
                variable_text = ", ".join(f"${{{v}}}" for v in (item.get("variables") or [])) or "无变量"
                candidate_lines.append(
                    f"- [SQL片段] snippetId={item.get('snippetId')} 名称={item.get('name')} "
                    f"备注={str(item.get('remark') or '')[:80]} 变量={variable_text}"
                )
        candidate_text = "\n".join(candidate_lines) if candidate_lines else "（无候选）"
        ticket_context = TicketFeishuStatsCommandService._build_ticket_context_block(ticket)
        context_part = f"{ticket_context}\n\n" if ticket_context else ""
        return f"{context_part}【统计目标候选】\n{candidate_text}\n\n【用户的话】\n{instruction}"

    @classmethod
    async def _resolve_unified_intent_async(
        cls,
        db,
        sync_config: dict[str, Any],
        ticket: Any,
        instruction: str,
        message_id: str,
    ) -> dict[str, Any] | None:
        """
        统一轻量 AI 意图识别：候选=意图清单+统计目标（方案/SQL片段），一次调用输出意图与参数。

        实现过程：
        1. 统计目标候选复用统计指令服务（方案+全部已启用 SQL 片段，含 ${变量} 清单）；
        2. Provider 走统计意图回退链（aiStatsIntent → aiClassification → translateConfig）；
        3. 调用失败/输出不可解析 → 回帖友好提示并返回 None（消息按普通评论落库不丢失）。
        :return: 意图 dict（intent/confidence/resume/date/instruction/statsTarget）；失败返回 None。
        """
        from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
            TicketFeishuStatsCommandService,
        )

        try:
            profiles, snippets = await TicketFeishuStatsCommandService.load_stats_targets_async(db, sync_config)
            candidates, _candidate_index = TicketFeishuStatsCommandService.build_intent_candidates(profiles, snippets)
            provider, model_name, timeout_sec = await (
                TicketFeishuStatsCommandService.resolve_provider_settings_async(db)
            )
        except Exception as exc:
            logger.exception(f"飞书AI意图识别候选构建失败: error={exc}")
            return None
        if provider is None:
            logger.info("飞书AI意图识别跳过: 未配置可用轻量AI Provider")
            await cls._reply_command_ack_async(
                sync_config,
                message_id=message_id,
                text="⚙️ 指令识别未启用：请先在 AI 分类统计配置中选择 Provider（意图识别复用该配置）",
            )
            return None
        try:
            raw_text, _token_usage = await TicketLightAiService._call_model_api_async(
                provider=provider,
                system_prompt=cls._build_intent_system_prompt(),
                user_prompt=cls._build_intent_user_prompt(candidates, instruction, ticket),
                temperature=0.0,
                timeout_sec=timeout_sec,
                model_name=model_name or None,
            )
        except Exception as exc:
            logger.warning(f"飞书AI意图识别调用失败: error={exc}")
            await cls._reply_command_ack_async(
                sync_config,
                message_id=message_id,
                text=f"⚠️ 指令识别失败：{cls.friendly_error_message(exc)}\n消息已按普通评论保留。",
            )
            return None
        intent = TicketLightAiService.extract_json_object(raw_text)
        if not isinstance(intent, dict) or not str(intent.get("intent") or "").strip():
            logger.warning(f"飞书AI意图识别输出不可解析: raw={raw_text[:200]!r}")
            await cls._reply_command_ack_async(
                sync_config,
                message_id=message_id,
                text="⚠️ 指令识别结果异常，请换个说法重试；消息已按普通评论保留。",
            )
            return None
        return intent

    @classmethod
    def _build_help_card(cls, message_config: dict[str, Any]) -> dict[str, Any]:
        """
        构建帮助 2.0 卡片：能力逐条列出（一句话说明+示例说法），自由问答开关状态实时反映。
        """
        free_enabled = bool(message_config.get("aiFreeCommandEnabled"))
        md_lines = [
            "**@机器人 + 自然语言即可触发，常用说法：**",
            "",
            "**1. AI 分析**",
            "- 分析下支付失败的原因 —— 发起全新 AI 分析，后面的话作为补充说明",
            "- 继续分析，重点看超时 —— 复用上次会话继续追问（可补充业务规则）",
            "- 重新分析，按新口径判断 —— 不复用会话重新分析",
            "",
            "**2. 统计**",
            "- 统计各个优先级的工单数量 —— 自动匹配统计方案，结果回卡片",
            "- 统计门店日活 dt=2026-12-01 —— 匹配常用 SQL 片段，确认后走导数任务发 ZIP",
            "",
            "**3. 日志拉取**",
            "- 拉取11号的日志 —— 重新拉取当天全天日志（沿用原记录的日志类型与环境）",
            "- 拉取11号的日志继续分析 —— 拉完日志后自动复用上次会话继续分析",
            "",
            "**4. 其他**",
            "- 这个单子的根因是什么 —— 自由问答（"
            + ("已开启，AI 结合工单上下文回答" if free_enabled else "未开启，此类消息会落普通评论")
            + "）",
            "- help —— 显示本帮助",
            "",
            "同话题 30 秒内限频一次；指令消息不落工单评论。",
        ]
        elements = [{"tag": "markdown", "content": "\n".join(md_lines)}]
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "title": {"tag": "plain_text", "content": "🤖 工单群机器人使用帮助"},
                "template": "blue",
            },
            "body": {"direction": "vertical", "padding": "12px 12px 12px 12px", "elements": elements},
        }

    @classmethod
    async def _reply_help_card_async(
        cls,
        sync_config: dict[str, Any],
        *,
        message_id: str,
        message_config: dict[str, Any],
    ) -> None:
        """帮助卡片回帖（失败只记日志不影响主链路）。"""
        card = cls._build_help_card(message_config)
        await cls._reply_command_card_async(sync_config, message_id=message_id, card=card)

    @classmethod
    async def _reply_command_card_async(
        cls,
        sync_config: dict[str, Any],
        *,
        message_id: str,
        card: dict[str, Any],
    ) -> None:
        """
        指令结果卡片回帖（与 _reply_command_ack_async 同源，支持 interactive 卡片）。
        """
        try:
            feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
            group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})
            if not app_id or not app_secret:
                logger.warning("飞书AI指令卡片回帖跳过: 飞书应用凭证未配置")
                return
            await TicketSyncNotifyService.send_feishu_thread_reply_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=message_id,
                content="",
                reply_in_thread=True,
                card=card,
            )
        except Exception as exc:
            logger.warning(f"飞书AI指令卡片回帖失败(忽略): message_id={message_id}, error={exc}")

    @classmethod
    def friendly_error_message(cls, exc: Exception) -> str:
        """
        把异常映射为用户友好的回帖文案（细节只进日志不透出异常栈）。
        """
        error_text = str(exc or "")
        lowered = error_text.lower()
        if "timeout" in lowered or "timed out" in lowered or "超时" in error_text:
            return "AI 调用超时，请稍后重试；或改用 @机器人 分析/继续分析 走完整分析"
        if "provider" in lowered and ("未配置" in error_text or "不存在" in error_text or "停用" in error_text):
            return "AI Provider 未配置或未启用，请先在 AI 分类统计配置中选择 Provider"
        if "429" in error_text or "rate" in lowered or "配额" in error_text:
            return "AI 调用达到配额限制，请稍后重试"
        if "不兼容当前场景" in error_text or "eligib" in lowered:
            return "当前 AI Provider 不支持该能力，请检查 Provider 配置"
        return f"执行失败（{error_text[:120]}），请稍后重试或联系管理员查看服务端日志"

    @classmethod
    def _build_free_command_context(cls, ticket: Any) -> str:
        """
        组装自由问答的工单上下文（截断控制，避免 prompt 过大）。
        """
        def _clip(value: Any, limit: int) -> str:
            text = str(value or "").strip()
            return text[:limit] + ("…(已截断)" if len(text) > limit else "")

        parts = [
            f"工单号：{_clip(getattr(ticket, 'ticket_no', ''), 60)}",
            f"标题：{_clip(getattr(ticket, 'title', ''), 200)}",
            f"模块：{_clip(getattr(ticket, 'module_name', ''), 100)}",
            f"状态：{_clip(getattr(ticket, 'status', ''), 40)}",
            f"优先级：{_clip(getattr(ticket, 'internal_priority', ''), 20)}",
            f"描述：{_clip(getattr(ticket, 'description', ''), FREE_COMMAND_CONTEXT_LIMIT)}",
        ]
        return "\n".join(parts)
    @classmethod
    def _build_free_command_context(cls, ticket: Any) -> str:
        """
        组装自由问答的工单上下文（截断控制，避免 prompt 过大）。
        """
        def _clip(value: Any, limit: int) -> str:
            text = str(value or "").strip()
            return text[:limit] + ("…(已截断)" if len(text) > limit else "")

        parts = [
            f"工单号：{_clip(getattr(ticket, 'ticket_no', ''), 60)}",
            f"标题：{_clip(getattr(ticket, 'title', ''), 200)}",
            f"模块：{_clip(getattr(ticket, 'module_name', ''), 100)}",
            f"状态：{_clip(getattr(ticket, 'status', ''), 40)}",
            f"优先级：{_clip(getattr(ticket, 'internal_priority', ''), 20)}",
            f"描述：{_clip(getattr(ticket, 'description', ''), FREE_COMMAND_CONTEXT_LIMIT)}",
        ]
        return "\n".join(parts)

    @classmethod
    async def _handle_free_command_async(
        cls,
        db,
        *,
        sync_config: dict[str, Any],
        message_config: dict[str, Any],
        ticket: Any,
        instruction: str,
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any]:
        """
        自由问答：@机器人 发任意问题 → 轻量 AI 结合工单上下文回答并回帖话题。

        实现过程：
        1. Provider/模型/超时优先用 messageSync.aiFreeCommandConfig 独立配置，
           全部留空回退 AI 分类任务配置（resolve_task_settings("aiClassification")）；
        2. 校验 Provider 具备工单轻量文本能力（ticket_light_text + direct_http）；
        3. 调协议层文本生成（系统提示词=工单群助手口径，用户提示词=工单上下文+问题）；
        4. 异常经 friendly_error_message 映射为友好文案回帖（细节只进日志），
           不向上抛（不影响消息主链路）；回复超长自动截断。
        """
        try:
            free_config = (
                message_config.get("aiFreeCommandConfig")
                if isinstance(message_config.get("aiFreeCommandConfig"), dict)
                else {}
            )
            provider_code = str(free_config.get("providerCode") or "").strip()
            model_name = str(free_config.get("modelName") or "").strip()
            timeout_sec = int(free_config.get("timeoutSec") or 0) or None
            if not provider_code:
                # 独立配置留空：走统计意图回退链（aiStatsIntent → aiClassification → translateConfig，
                # 全异步查询，避免在事件循环里调同步 DAO）
                from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
                    TicketFeishuStatsCommandService,
                )

                provider, model_name, timeout_sec = (
                    await TicketFeishuStatsCommandService.resolve_provider_settings_async(db)
                )
                if provider is None:
                    await cls._reply_command_ack_async(
                        sync_config,
                        message_id=message_id,
                        text="⚙️ 自由问答不可用：未配置可用 AI Provider（AI 分类统计配置）",
                    )
                    return {
                        "action": "free_command",
                        "ticketId": ticket.ticket_id,
                        "triggered": False,
                        "reason": "provider_missing",
                    }
            else:
                provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
            if provider is None or not bool(getattr(provider, "enabled", True)):
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text="⚙️ 自由问答不可用：AI Provider 未配置或未启用（请在 AI 分类统计配置中选择）",
                )
                return {
                    "action": "free_command",
                    "ticketId": ticket.ticket_id,
                    "triggered": False,
                    "reason": "provider_missing",
                }
            AiProviderCapabilityService.require_provider_eligibility(
                provider,
                usage="ticket_light_text",
                executor="direct_http",
            )
            system_prompt = (
                "你是工单群里的 AI 助手。基于给定的工单上下文回答用户问题："
                "回答使用简体中文、简洁直接；工单上下文之外的问题简短说明无法从工单得知；"
                "不要编造工单里不存在的信息。"
            )
            user_prompt = (
                f"【工单上下文】\n{cls._build_free_command_context(ticket)}\n\n"
                f"【用户问题】\n{instruction or '（无文字内容）'}"
            )
            generation_result = await AiProviderProtocolService.generate_text_with_usage_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
                timeout_sec=timeout_sec or TicketLightAiService.DEFAULT_TIMEOUT_SEC,
                model_name=model_name or None,
            )
            reply_text = str(generation_result.text or "").strip()
            if not reply_text:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text="🤔 AI 没有给出回答，请换个问法；或改用 @机器人 分析/继续分析 走完整分析",
                )
                return {
                    "action": "free_command",
                    "ticketId": ticket.ticket_id,
                    "triggered": False,
                    "reason": "empty_reply",
                }
            if len(reply_text) > FREE_COMMAND_REPLY_LIMIT:
                reply_text = (
                    reply_text[:FREE_COMMAND_REPLY_LIMIT] + "\n…(回复过长已截断)"
                )
            await cls._reply_command_ack_async(sync_config, message_id=message_id, text=reply_text)
            return {
                "action": "free_command",
                "ticketId": ticket.ticket_id,
                "ticketNo": ticket.ticket_no,
                "triggered": True,
            }
        except Exception as exc:
            logger.exception(f"飞书自由问答执行异常: ticket_id={getattr(ticket, 'ticket_id', '-')}, error={exc}")
            try:
                await cls._reply_command_ack_async(
                    sync_config,
                    message_id=message_id,
                    text=f"⚠️ 自由问答失败：{cls.friendly_error_message(exc)}",
                )
            except Exception:
                pass
            return {
                "action": "free_command",
                "ticketId": getattr(ticket, "ticket_id", None),
                "triggered": False,
                "reason": "error",
            }

    @classmethod
    async def _handle_logpull_intent_async(
        cls,
        *,
        sync_config: dict[str, Any],
        ticket: Any,
        intent: dict[str, Any],
        instruction: str,
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any]:
        """
        拉日志意图：找工单最近一条日志拉取记录，重建参数并覆盖日期为指定当天全天，
        重新提交拉取任务；意图含"继续分析"（resume=true）时，拉取完成后自动复用上次
        会话续析（经日志拉取 automation 快照的待续析标记与 _trigger_auto_ai_analysis 串联）。

        实现过程：
        1. 日志拉取服务为同步 Session 链路：在 asyncio.to_thread 中用独立同步会话执行
           （异步铁律：同步 IO 不上事件循环，不与 AsyncSession 混用）；
        2. 无历史拉取记录 → 回帖提示先在工单详情页发起；
        3. 原记录仍在执行中 → 回帖提示稍后再试；
        4. 日期缺失/非法 → 回帖示例说法。
        :return: 处理摘要 dict（外层 action=logpull_command）。
        """
        resume = bool(intent.get("resume"))
        date_text = str(intent.get("date") or "").strip()
        params = await asyncio.to_thread(
            cls._prepare_logpull_rebuild_sync,
            ticket_id=ticket.ticket_id,
            date_text=date_text,
            instruction=instruction,
            resume=resume,
            sender_open_id=sender_open_id,
            message_id=message_id,
            thread_id=thread_id,
        )
        if not params.get("ok"):
            await cls._reply_command_ack_async(
                sync_config, message_id=message_id, text=str(params.get("message") or "⚠️ 无法创建日志拉取任务")
            )
            return {
                "action": "logpull_command",
                "ticketId": ticket.ticket_id,
                "triggered": False,
                "reason": str(params.get("reason") or "prepare_failed"),
            }
        begin_text = str(params.get("beginTime") or "")
        end_text = str(params.get("endTime") or "")
        follow_text = "，完成后将自动复用上次会话继续分析" if resume else ""
        await cls._reply_command_ack_async(
            sync_config,
            message_id=message_id,
            text=(
                f"🤖 日志拉取任务已创建（时间范围 {begin_text} ~ {end_text}，沿用原记录的日志类型与环境）"
                f"{follow_text}。\n原话：{instruction or '（无）'}"
            ),
        )
        return {
            "action": "logpull_command",
            "ticketId": ticket.ticket_id,
            "ticketNo": ticket.ticket_no,
            "resume": resume,
            "recordId": params.get("recordId"),
            "triggered": True,
        }

    @classmethod
    def _prepare_logpull_rebuild_sync(
        cls,
        *,
        ticket_id: Any,
        date_text: str,
        instruction: str,
        resume: bool,
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any]:
        """
        同步执行拉日志任务的参数准备与提交（在线程内运行，独立同步会话）。

        实现过程：
        1. 取该工单最近一条日志拉取记录（含执行中的）；执行中 → 拒绝重提；
        2. _build_retry_payload 重建提交参数，覆盖时间范围为指定当天全天
           （logBeginTime=00:00:00 / logEndTime=23:59:59，同时清除事件中心模式字段）；
        3. resume 时向 automation 快照注入 _pendingResumeCommand（拉取完成后由
           _trigger_auto_ai_analysis 消费，复用上次会话续析）；
        4. 调 create_log_pull_services 提交任务。
        :return: {"ok", "beginTime", "endTime", "recordId", "message", "reason"}。
        """
        from config.database import SessionLocal
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
        from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel
        from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService

        if not date_text:
            return {
                "ok": False,
                "reason": "date_missing",
                "message": "⚠️ 未识别到日志日期，请说清楚要拉哪一天的日志，例如：拉取11号的日志",
            }
        try:
            target_date = datetime.strptime(date_text, "%Y-%m-%d").date()
        except ValueError:
            return {
                "ok": False,
                "reason": "date_invalid",
                "message": f"⚠️ 日志日期无法解析：{date_text}，请用类似\"拉取11号的日志\"的说法",
            }
        day_begin = f"{target_date.strftime('%Y-%m-%d')} 00:00:00"
        day_end = f"{target_date.strftime('%Y-%m-%d')} 23:59:59"
        with SessionLocal() as sync_db:
            # 最近一条成功记录：重建参数以成功记录为基准才可靠（失败记录参数可能不完整）
            record = TicketLogPullDao.get_latest_success_record_by_ticket_id(sync_db, ticket_id)
            if record is None:
                return {
                    "ok": False,
                    "reason": "no_history_record",
                    "message": (
                        "⚠️ 该工单还没有日志拉取记录，请先在工单详情页发起一次日志拉取，"
                        "之后才能用本指令换日期重拉"
                    ),
                }
            if str(record.status or "") in TicketLogPullService.ACTIVE_STATUSES:
                return {
                    "ok": False,
                    "reason": "record_running",
                    "message": "⚠️ 该工单最近的日志拉取任务仍在执行中，请等它结束后再重拉",
                }
            payload, payload_error = TicketLogPullService._build_retry_payload(record)
            if payload is None:
                reason = payload_error or "缺少可重建的原始参数"
                return {
                    "ok": False,
                    "reason": "payload_invalid",
                    "message": f"⚠️ 无法重建拉取参数：{reason}",
                }
            # 覆盖时间范围为指定当天全天（普通范围模式；清除事件中心模式字段防残留）
            payload_dict = payload.model_dump(exclude_unset=True)
            payload_dict["logBeginTime"] = day_begin
            payload_dict["logEndTime"] = day_end
            payload_dict.pop("logPointTime", None)
            payload_dict.pop("rangeBeforeMinutes", None)
            payload_dict.pop("rangeAfterMinutes", None)
            if resume:
                automation = (
                    payload_dict.get("_automation")
                    if isinstance(payload_dict.get("_automation"), dict)
                    else {}
                )
                automation["_pendingResumeCommand"] = {
                    "instruction": str(instruction or "").strip(),
                    "senderOpenId": str(sender_open_id or ""),
                    "messageId": str(message_id or ""),
                    "threadId": str(thread_id or ""),
                    "createdAt": SyncUtil.now_iso(),
                }
                payload_dict["_automation"] = automation
            create_model = TicketLogPullCreateModel.model_validate(payload_dict)
            current_user = CurrentUserModel(
                permissions=[],
                roles=[],
                user=UserInfoModel(
                    userName=f"feishu:{sender_open_id}" if sender_open_id else "feishu:unknown",
                    nickName=f"feishu:{sender_open_id}" if sender_open_id else "feishu:unknown",
                ),
            )
            result = TicketLogPullService.create_log_pull_services(
                sync_db,
                ticket_id,
                create_model,
                current_user,
                pull_source="manual",
                pull_source_scene="feishu_command",
            )
            if not result.is_success:
                return {
                    "ok": False,
                    "reason": "create_failed",
                    "message": f"⚠️ 日志拉取任务提交失败：{result.message}",
                }
            return {
                "ok": True,
                "beginTime": day_begin,
                "endTime": day_end,
                "recordId": str(getattr(record, "id", "") or ""),
            }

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
            # 严格口径：只有 @ 到机器人本体才触发（@ 任意人不再误触发）
            return bot_open_id in mentioned_open_ids
        # open_id 解析失败：不再降级为任意 @ 触发（会误伤 @ 同事的消息），
        # 直接不触发并记 warning，修复凭证/网络后自然恢复严格识别
        logger.warning(
            "飞书AI指令: 机器人 open_id 解析失败，本次 @ 消息不触发指令"
            "（已修复为不再降级任意@触发；请检查飞书应用凭证与网络出口）"
        )
        return False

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
            # 响应结构为 {"bot": {"open_id": "ou_xxx", ...}, "code": 0}——open_id 在
            # bot 嵌套层；历史 bug 读顶层导致永远取空、长期降级为任意 @ 触发
            payload = response.json() or {}
            bot_info = payload.get("bot") if isinstance(payload.get("bot"), dict) else {}
            bot_open_id = str(bot_info.get("open_id") or payload.get("open_id") or "").strip()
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
