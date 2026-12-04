"""飞书话题 @机器人 统计指令服务（意图识别 → 统计方案 / SQL 片段 → 结果文件发话题）。

接入点：TicketFeishuCommandService.detect_and_dispatch_async 在关键词「统计」
命中、机器人识别与限频校验通过后委托本服务。

统计目标白名单（意图识别只在白名单内做"选择题+填空题"，绝不生成 SQL 本体）：
1. 工单统计方案（customStatisticsProfiles，enabled）：执行现成统计方案聚合，
   结果转 xlsx 发话题（只读聚合，无需确认卡片）；
2. 常用 SQL 片段（unidata_sql_snippet，全部用户的启用片段）：LLM 填 `${变量}` →
   服务端替换 → 落待确认记录 → 回确认卡片（SQL 摘要 + 变量值 + 确认/取消按钮），
   点击确认后经卡片回调执行并发文件（执行链路见 ticket_feishu_stats_execute_service）。

意图识别：轻量 AI 一次调用（Provider 解析 aiStatsIntent → 回退
aiClassification → translateConfig），输出严格 JSON；低置信/无匹配时回帖
候选清单让用户改说法。

安全与防护：
- 总闸门：messageSync.aiCommandEnabled（command service 已判）；
- 群白名单/幂等/限频：command service 已判，本服务不重复；
- SQL 片段执行必须经确认卡片二次确认；执行数据源禁走执行节点代理
  （避免桥接线程第二事件循环与全局 Agent WS 连接冲突）。
"""

import json
import re
from typing import Any

from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from modules.ticket.dao.ticket_feishu_stats_pending_dao import (
    PENDING_EXPIRE_MINUTES,
    TicketFeishuStatsPendingDao,
)
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.stats.ticket_custom_statistics_service import (
    TicketCustomStatisticsService,
)
from modules.ticket.service.sync.ticket_sync_ai_config_service import TicketSyncAiConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_stats_command_config_service import UnidataStatsCommandConfigService
from modules.unidata.util.unidata_dialect_util import is_gateway_request_type
from modules.unidata.util.unidata_sql_variables import (
    apply_sql_variables,
    extract_sql_variables,
    normalize_list_value,
    sanitize_scalar_value,
)
from utils.log_util import logger

# 意图识别候选/结果上限：片段过多时截断防提示词过长
MAX_INTENT_CANDIDATES = 50
# 意图置信度阈值：低于该值视为未命中
INTENT_CONFIDENCE_THRESHOLD = 0.5
# SQL 意图缺失变量提示前缀
_JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)
# 数据源显式指定解析：消息尾部「数据源:编码 / 数据源=编码 / 数据源 编码」
_SOURCE_CODE_PATTERN = re.compile(r"数据源[:：=\s]+([A-Za-z0-9_\-]+)\s*$")


class TicketFeishuStatsCommandService:
    """飞书话题 @机器人 统计指令服务（全异步，运行在事件派发消费协程内）。"""

    @classmethod
    @classmethod
    async def load_stats_targets_async(cls, db, sync_config: dict[str, Any]) -> tuple[list[dict], list[Any]]:
        """
        加载统计目标白名单（统计方案 + 全部已启用常用 SQL 片段）。

        独立成方法供统一意图层（command service）复用同一候选来源。
        :return: (已启用统计方案 dict 列表, SQL 片段 ORM 列表)。
        """
        profiles = [
            profile
            for profile in (sync_config.get("customStatisticsProfiles") or [])
            if isinstance(profile, dict) and bool(profile.get("enabled"))
        ]
        snippets = await UnidataSnippetDao.list_snippets(db)
        return profiles, snippets

    @classmethod
    async def execute_resolved_stats_async(
        cls,
        db,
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
        执行统一意图层已识别的统计意图（跳过统计服务自身的意图识别步骤）。

        实现过程：按统一意图的 statsTarget（类型/编号/变量）索引候选并校验置信度，
        转换为统计分支所需 intent 结构后直接进入 profile/snippet 执行分支；
        目标缺失/编号不匹配时回帖候选清单让用户改说法。
        :param intent: 统一意图 dict（intent=stats，含 statsTarget/confidence）
        :return: 处理摘要 dict（外层包 action=stats_command）。
        """
        profiles, snippets = await cls.load_stats_targets_async(db, sync_config)
        candidates, candidate_index = cls.build_intent_candidates(profiles, snippets)
        if not candidates:
            await cls._reply_text_async(
                sync_config,
                message_id,
                "⚠️ 当前没有可用的统计目标：请先在平台上配置统计方案或保存常用 SQL 片段",
            )
            return {"skipped": "no_candidates"}

        target = intent.get("statsTarget") if isinstance(intent.get("statsTarget"), dict) else {}
        target_type = str(target.get("type") or "").strip().lower()
        try:
            confidence_value = float(intent.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence_value = 0.0
        if target_type not in {"profile", "snippet"}:
            await cls._reply_candidates_async(sync_config, message_id, candidates)
            return {"skipped": "intent_target_missing"}
        if target_type == "profile":
            matched_key = f"profile:{target.get('code')}"
        else:
            matched_key = f"snippet:{target.get('snippetId')}"
        if matched_key not in candidate_index:
            # 意图识别给出的编号在候选里不存在（配置已变更等），回帖候选让用户重选
            await cls._reply_candidates_async(sync_config, message_id, candidates)
            return {"skipped": "intent_target_unknown", "targetKey": matched_key}
        if confidence_value < INTENT_CONFIDENCE_THRESHOLD:
            await cls._reply_candidates_async(sync_config, message_id, candidates)
            return {"skipped": "intent_unmatched", "confidence": confidence_value}

        # 转换为统计分支所需 intent 结构（分支按 type/code/snippetId/variables/source 取值）
        branch_intent = {
            "type": target_type,
            "code": str(target.get("code") or ""),
            "snippetId": str(target.get("snippetId") or ""),
            "variables": target.get("variables") or {},
            # 统一意图层语义提取的数据源（生产/线上→prod 等），None=未提及
            "source": str(target.get("source") or "").strip(),
            "confidence": confidence_value,
        }
        if target_type == "profile":
            return await cls.run_profile_branch_async(
                db,
                sync_config=sync_config,
                profiles=profiles,
                intent=branch_intent,
                message_id=message_id,
            )
        return await cls.run_snippet_branch_async(
            db,
            sync_config=sync_config,
            snippets=snippets,
            intent=branch_intent,
            instruction=instruction,
            ticket=ticket,
            sender_open_id=sender_open_id,
            message_id=message_id,
            thread_id=thread_id,
        )

    @classmethod
    async def handle_stats_command_async(
        cls,
        db,
        *,
        sync_config: dict[str, Any],
        ticket: Any,
        instruction: str,
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any]:
        """
        统计指令主入口：意图识别 → 分支执行（统计方案直跑 / SQL 片段确认卡）。

        :param db: 异步数据库会话（事件派发主链路会话）
        :param sync_config: 完整同步配置
        :param ticket: 已匹配的工单 ORM 实体
        :param instruction: 剔除 @ 占位符后的指令正文（command service 已剥离）
        :param sender_open_id: 发送人 open_id
        :param message_id: 指令消息 ID（回帖锚点）
        :param thread_id: 话题 ID
        :return: 处理摘要 dict（外层包 action=stats_command）
        """
        # 1) 收集统计目标白名单：统计方案 + 常用 SQL 片段（统一意图层复用同一加载方法）
        profiles, snippets = await cls.load_stats_targets_async(db, sync_config)
        candidates, candidate_index = cls.build_intent_candidates(profiles, snippets)
        if not candidates:
            await cls._reply_text_async(
                sync_config,
                message_id,
                "⚠️ 当前没有可用的统计目标：请先在平台上配置统计方案或保存常用 SQL 片段",
            )
            return {"skipped": "no_candidates"}

        # 2) LLM 意图识别（白名单内选择 + 填变量）
        intent = await cls.resolve_intent_async(db, candidates, instruction)
        if intent is None:
            await cls._reply_candidates_async(sync_config, message_id, candidates)
            return {"skipped": "intent_unresolved"}

        intent_type = str(intent.get("type") or "").strip().lower()
        confidence = intent.get("confidence")
        try:
            confidence_value = float(confidence) if confidence is not None else 1.0
        except (TypeError, ValueError):
            confidence_value = 1.0
        if intent_type not in {"profile", "snippet"} or confidence_value < INTENT_CONFIDENCE_THRESHOLD:
            logger.info(
                f"飞书统计指令意图未命中: type={intent_type!r}, confidence={confidence_value}, "
                f"messageId={message_id}"
            )
            await cls._reply_candidates_async(sync_config, message_id, candidates)
            return {"skipped": "intent_unmatched", "intentType": intent_type, "confidence": confidence_value}

        # 3) 分支执行
        if intent_type == "profile":
            return await cls.run_profile_branch_async(
                db,
                sync_config=sync_config,
                profiles=profiles,
                intent=intent,
                message_id=message_id,
            )
        return await cls.run_snippet_branch_async(
            db,
            sync_config=sync_config,
            snippets=snippets,
            intent=intent,
            instruction=instruction,
            ticket=ticket,
            sender_open_id=sender_open_id,
            message_id=message_id,
            thread_id=thread_id,
        )

    # ------------------------------------------------------------------
    # 意图识别
    # ------------------------------------------------------------------

    @classmethod
    def build_intent_candidates(cls, profiles: list[dict], snippets: list[Any]) -> tuple[list[dict], dict[str, Any]]:
        """构建意图识别候选清单与索引。

        :return: (候选列表(供提示词), 索引{候选键 -> 候选dict})；候选键格式 profile:code / snippet:id
        """
        candidates: list[dict[str, Any]] = []
        candidate_index: dict[str, Any] = {}
        for profile in profiles[:MAX_INTENT_CANDIDATES]:
            code = str(profile.get("profileCode") or "").strip()
            if not code:
                continue
            key = f"profile:{code}"
            entry = {"type": "profile", "code": code, "label": str(profile.get("profileLabel") or code)}
            candidates.append(entry)
            candidate_index[key] = entry
        for snippet in snippets[:MAX_INTENT_CANDIDATES]:
            snippet_id = str(getattr(snippet, "snippet_id", "") or "")
            if not snippet_id:
                continue
            key = f"snippet:{snippet_id}"
            entry = {
                "type": "snippet",
                "snippetId": snippet_id,
                "name": str(getattr(snippet, "snippet_name", "") or ""),
                "remark": str(getattr(snippet, "remark", "") or ""),
                "variables": extract_sql_variables(getattr(snippet, "sql_text", "") or ""),
            }
            candidates.append(entry)
            candidate_index[key] = entry
        return candidates, candidate_index

    @classmethod
    async def resolve_intent_async(cls, db, candidates: list[dict], instruction: str) -> dict[str, Any] | None:
        """调用轻量 AI 做意图识别，返回解析后的意图 dict；调用失败返回 None。"""
        provider, model_name, timeout_sec = await cls.resolve_provider_settings_async(db)
        if provider is None:
            logger.info("飞书统计指令意图识别跳过: 未配置可用轻量AI Provider")
            return None
        system_prompt = cls._build_intent_system_prompt()
        user_prompt = cls._build_intent_user_prompt(candidates, instruction)
        try:
            # 跨服务复用轻量AI模型调用（与 notify 服务统计卡片文案同模式）
            raw_text, _ = await TicketLightAiService._call_model_api_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.0,
                timeout_sec=timeout_sec,
                model_name=model_name or None,
            )
        except Exception as exc:
            logger.warning(f"飞书统计指令意图识别调用失败: error={exc}")
            return None
        intent = cls._parse_intent_json(raw_text)
        if intent is None:
            logger.warning(f"飞书统计指令意图识别输出不可解析: raw={raw_text[:200]!r}")
        return intent

    @classmethod
    async def resolve_provider_settings_async(cls, db) -> tuple[Any, str, int]:
        """解析意图识别用的 Provider（aiStatsIntent → aiClassification → translateConfig 回退链）。

        :return: (Provider 对象, 模型名, 超时秒数)；未配置返回 (None, "", 0)
        """
        from module_admin.dao.ai_provider_dao import AiProviderDao

        section = await TicketSyncAiConfigService.load_section_async(db, "aiStatsIntent")
        provider_code = str(section.get("providerCode") or "").strip()
        model_name = str(section.get("modelName") or "").strip()
        timeout_sec = TicketSyncAiConfigService.normalize_timeout_sec(section.get("timeoutSec")) or 60
        if not provider_code:
            # 回退链：复用已配置的轻量AI任务 Provider，避免统计指令额外配置
            for fallback_section in ("aiClassification", "translateConfig"):
                fallback = await TicketSyncAiConfigService.load_section_async(db, fallback_section)
                fallback_code = str(fallback.get("providerCode") or "").strip()
                if fallback_code:
                    logger.info(
                        f"飞书统计指令Provider回退: aiStatsIntent未配置, 使用{fallback_section}的Provider"
                    )
                    provider_code, model_name = fallback_code, str(fallback.get("modelName") or "").strip()
                    break
        if not provider_code:
            return None, "", 0
        provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
        if provider is None or not bool(getattr(provider, "enabled", True)):
            logger.warning(f"飞书统计指令Provider不可用: provider={provider_code}")
            return None, "", 0
        return provider, model_name, timeout_sec

    @classmethod
    def _build_intent_system_prompt(cls) -> str:
        """意图识别系统提示词（aiStatsIntent.promptCode 暂未接提示词表，内置固定提示词）。"""
        return (
            "你是工单群统计指令解析助手。用户在话题内发起统计请求，你需要从"
            "候选统计目标（统计方案 / 常用SQL片段）中选择最匹配的一个并为SQL片段填变量。"
            "输出一个严格 JSON 对象，不要输出 Markdown，不要编造候选之外的目标。\n\n"
            "输出 JSON 字段：\n"
            "{\n"
            '  "type": "profile 或 snippet",\n'
            '  "code": "统计方案编码（type=profile 时）",\n'
            '  "snippetId": "SQL片段ID（type=snippet 时）",\n'
            '  "variables": {"变量名": "从用户的话里提取的值"},\n'
            '  "confidence": 0.0,\n'
            '  "reason": "一句话解释"\n'
            "}\n\n"
            "判定规则：\n"
            "- 只能从候选列表中选；没有明确匹配时 type 输出 null；\n"
            "- SQL 片段变量必须从用户原话中提取（如日期、门店、机台号），找不到时输出空字符串，绝不猜测；\n"
            "- confidence 使用 0 到 1 的小数；不确定时低于 0.5。"
        )

    @classmethod
    def _build_intent_user_prompt(cls, candidates: list[dict], instruction: str) -> str:
        """意图识别用户提示词：候选清单 + 用户原话。"""
        return f"候选统计目标：\n{json.dumps(candidates, ensure_ascii=False)}\n\n用户请求：{instruction}"

    # 工单上下文注入提示词的描述截断长度（GV 差异日报等邮件工单可达数万字符，
    # 截断保底防止轻量 AI 提示词超长；表格头部列名在前部，截断通常不伤提取）
    TICKET_CONTEXT_DESC_LIMIT = 6000

    @classmethod
    def _build_ticket_context_block(cls, ticket: Any) -> str:
        """
        构造工单上下文块（注入统一意图层提示词，供变量从工单内容提取）。

        实现过程：标题 + 描述截断 + 商家/模块/门店快照；工单实体缺失或描述
        为空时返回空串（意图提示词退化为仅用户原话口径，不影响原链路）。
        :param ticket: 工单 ORM 实体（可空）
        :return: 上下文 Markdown 文本；无可用内容返回空串
        """
        if ticket is None:
            return ""
        title = str(getattr(ticket, "title", "") or "").strip()
        description = str(getattr(ticket, "description", "") or "").strip()
        merchant = str(getattr(ticket, "merchant_name", "") or "").strip()
        module_name = str(getattr(ticket, "module_name", "") or "").strip()
        if not title and not description:
            return ""
        lines = ["【工单上下文】（用户说\"按工单统计/工单中的xxx\"时，从以下内容提取变量值）"]
        if title:
            lines.append(f"工单标题：{title}")
        meta_parts = []
        if merchant:
            meta_parts.append(f"商家={merchant}")
        if module_name:
            meta_parts.append(f"模块={module_name}")
        if meta_parts:
            lines.append("工单快照：" + "、".join(meta_parts))
        if description:
            if len(description) > cls.TICKET_CONTEXT_DESC_LIMIT:
                description = description[: cls.TICKET_CONTEXT_DESC_LIMIT] + "…（已截断）"
            lines.append(f"工单描述：\n{description}")
        return "\n".join(lines)

    # IN 列表变量的命名特征：变量名含这些关键词时按列表值归一化（拆分隔符+逐项校验+引号包裹）
    LIST_VARIABLE_NAME_KEYWORDS = ("numbers", "number_list", "ids", "codes", "list", "numberslist")

    @classmethod
    def normalize_intent_variables(cls, variables: dict[str, Any]) -> dict[str, str]:
        """
        归一化意图层提取的变量值（值级安全防线，模板结构不改动）。

        实现过程：
        1. 标量值：剥引号/去空白，含 SQL 结构字符（引号/括号/分号等）时置空串
           （apply_sql_variables 将其视为缺失并回帖提示，不嵌入脏值）；
        2. 列表值（变量名命中 LIST_VARIABLE_NAME_KEYWORDS 或值本身含分隔符）：
           拆项→逐项安全校验→`"a","b"` 双引号拼接，供 `IN (${变量})` 直接嵌入；
           任一项不安全整体置空串回帖提示；
        3. 空串值保留（apply_sql_variables 口径：None/缺失算 missing，空串原样
           嵌入——这里空串仅在原值就为空时出现，语义为"LLM 没提取到"）。
        :param variables: 意图层 variables dict（值可能来自工单描述，含分隔符/引号/噪音）
        :return: 归一化后的变量 dict（值均为字符串）
        """
        normalized: dict[str, str] = {}
        for name, value in (variables or {}).items():
            key = str(name or "").strip()
            if not key:
                continue
            is_list_var = any(keyword in key.lower() for keyword in cls.LIST_VARIABLE_NAME_KEYWORDS)
            if is_list_var:
                normalized[key] = normalize_list_value(value)
            else:
                normalized[key] = sanitize_scalar_value(value)
        return normalized

    @classmethod
    def _parse_intent_json(cls, raw_text: str) -> dict[str, Any] | None:
        """解析意图 JSON（兼容 ```json 包裹），非法返回 None。"""
        text = str(raw_text or "").strip()
        match = _JSON_BLOCK_PATTERN.search(text)
        if match:
            text = match.group(1).strip()
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    # ------------------------------------------------------------------
    # 分支 A：统计方案（工单域，只读聚合，直接执行）
    # ------------------------------------------------------------------

    @classmethod
    async def run_profile_branch_async(
        cls,
        db,
        *,
        sync_config: dict[str, Any],
        profiles: list[dict],
        intent: dict[str, Any],
        message_id: str,
    ) -> dict[str, Any]:
        """执行匹配的统计方案并把分组结果转 xlsx 发话题。"""
        code = str(intent.get("code") or "").strip()
        profile = next((p for p in profiles if str(p.get("profileCode") or "") == code), None)
        if profile is None:
            await cls._reply_text_async(sync_config, message_id, f"⚠️ 统计方案不存在或未启用：{code}")
            return {"skipped": "profile_missing"}
        try:
            result = await TicketCustomStatisticsService.run_profile_async(db, profile=profile)
        except Exception as exc:
            logger.warning(f"飞书统计指令方案执行失败: profile={code}, error={exc}")
            await cls._reply_text_async(sync_config, message_id, f"⚠️ 统计方案执行失败：{exc}")
            return {"skipped": "profile_failed", "message": str(exc)}
        # 直接回 2.0 卡片（工单统计不产出文件，2026-12-02 拍板口径）
        card = cls._build_profile_result_card(result)
        await cls._reply_card_async(sync_config, message_id=message_id, card=card)
        return {
            "intentType": "profile",
            "profileCode": code,
            "totalCount": result.total_count,
            "groupCount": len(result.groups),
            "triggered": True,
        }

    # ------------------------------------------------------------------
    # 分支 B：SQL 片段（变量替换 → 待确认记录 → 确认卡片）
    # ------------------------------------------------------------------

    @classmethod
    async def run_snippet_branch_async(
        cls,
        db,
        *,
        sync_config: dict[str, Any],
        snippets: list[Any],
        intent: dict[str, Any],
        instruction: str,
        ticket: Any,
        sender_open_id: str,
        message_id: str,
        thread_id: str,
    ) -> dict[str, Any]:
        """SQL 片段分支：填变量 → 解析数据源 → 落待确认 → 回确认卡片。"""
        snippet_id = str(intent.get("snippetId") or "").strip()
        snippet = next(
            (s for s in snippets if str(getattr(s, "snippet_id", "")) == snippet_id),
            None,
        )
        if snippet is None:
            await cls._reply_text_async(sync_config, message_id, f"⚠️ SQL 片段不存在：{snippet_id}")
            return {"skipped": "snippet_missing"}

        raw_variables = intent.get("variables") if isinstance(intent.get("variables"), dict) else {}
        variables = cls.normalize_intent_variables(raw_variables)
        sql_text, missing = apply_sql_variables(getattr(snippet, "sql_text", "") or "", variables)
        if missing:
            await cls._reply_text_async(
                sync_config,
                message_id,
                f"⚠️ SQL 片段「{getattr(snippet, 'snippet_name', '')}」缺少变量值：{', '.join(missing)}，"
                f"请补充后重发（例：统计 {getattr(snippet, 'snippet_name', '')}，{missing[0]}=xxxx）",
            )
            return {"skipped": "variables_missing", "missing": missing}

        # 数据源解析优先级（2026-12-03 方案A拍板）：
        # ① 消息尾部显式语法「数据源:编码」
        # ② 统一意图层语义提取（生产/线上→prod 等，LLM 从用户原话映射）
        # ③ sys_config 默认数据源键（unidata.statsCommand 默认数据源）
        # ④ 唯一启用数据源兜底；多数据源且以上全部未命中时提示指定
        source_code = cls._extract_source_code(instruction)
        if not source_code:
            source_code = str(intent.get("source") or "").strip()
            if source_code:
                logger.info(f"飞书统计指令数据源语义命中: source={source_code}, snippet={snippet_id}")
        if not source_code:
            source_code = await cls._resolve_default_source_async(db)
        if not source_code:
            options = await UnidataDatasourceService.list_enabled_options(db)
            if len(options) == 1:
                source_code = str(options[0].code)
            elif len(options) > 1:
                names = "、".join(str(option.code) for option in options)
                await cls._reply_text_async(
                    sync_config,
                    message_id,
                    f"⚠️ 存在多个数据源（{names}），请在指令中指定，"
                    f"例：@机器人 统计 {getattr(snippet, 'snippet_name', '')} 数据源:{options[0].code}"
                    f"（也可直接说\"统计生产xxx\"由机器人识别环境）",
                )
                return {"skipped": "source_ambiguous"}
            else:
                await cls._reply_text_async(sync_config, message_id, "⚠️ 未配置可用的大数据查询数据源")
                return {"skipped": "source_missing"}

        # 网关类型校验：批量导数任务只支持网关协议类数据源，直连 DB 在意图阶段即提示
        datasource = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if not is_gateway_request_type(datasource.source_type):
            await cls._reply_text_async(
                sync_config,
                message_id,
                f"⚠️ 数据源「{source_code}」是 {datasource.source_type} 直连类型，"
                f"统计导数任务暂不支持，请使用 Unidata 网关/执行节点类数据源",
            )
            return {"skipped": "source_not_gateway"}

        record = await TicketFeishuStatsPendingDao.create_pending_async(
            db,
            ticket_id=ticket.ticket_id,
            chat_id="",
            thread_id=thread_id,
            message_id=message_id,
            source_code=source_code,
            sql_text=sql_text,
            variables_json=json.dumps(variables, ensure_ascii=False),
            snippet_id=snippet_id,
            snippet_name=str(getattr(snippet, "snippet_name", "") or ""),
            operator_open_id=sender_open_id,
            expire_minutes=PENDING_EXPIRE_MINUTES,
        )
        card = cls._build_stats_confirm_card(
            pending_id=str(record.id),
            snippet_name=str(getattr(snippet, "snippet_name", "") or ""),
            source_code=source_code,
            variables=variables,
            sql_text=sql_text,
            expire_minutes=PENDING_EXPIRE_MINUTES,
        )
        await cls._reply_card_async(sync_config, message_id=message_id, card=card)
        logger.info(
            f"飞书统计指令待确认卡片已发送: pending_id={record.id}, snippet={snippet_id}, "
            f"source={source_code}, ticket_id={ticket.ticket_id}"
        )
        return {
            "intentType": "snippet",
            "pendingId": str(record.id),
            "snippetId": snippet_id,
            "sourceCode": source_code,
            "triggered": True,
        }

    @classmethod
    def _extract_source_code(cls, instruction: str) -> str:
        """从指令文本尾部解析显式指定的数据源编码（数据源:xxx）。"""
        match = _SOURCE_CODE_PATTERN.search(str(instruction or "").strip())
        return str(match.group(1)).strip() if match else ""

    @classmethod
    async def _resolve_default_source_async(cls, db) -> str:
        """读取飞书统计指令默认数据源编码（sys_config 键 unidata.statsCommand）。

        实现过程：读配置键内的 defaultSource 字段；编码必须对应一个已启用的
        数据源（防配置指向已停用/已删除数据源），不满足时回空串走后续兜底。
        :return: 默认数据源编码；未配置或校验失败返回空串。
        """
        default_code = await UnidataStatsCommandConfigService.get_default_source_async(db)
        if not default_code:
            return ""
        try:
            await UnidataDatasourceService.get_enabled_datasource(db, default_code)
        except ValueError as exc:
            logger.warning(f"飞书统计指令默认数据源不可用，跳过兜底: code={default_code}, reason={exc}")
            return ""
        return default_code

    # 工单统计卡片分组展示上限：超出截断并提示到平台查看
    PROFILE_CARD_MAX_GROUPS = 30

    @classmethod
    def _build_profile_result_card(cls, result: Any) -> dict[str, Any]:
        """构造统计方案结果卡片（2.0 结构，markdown 表格展示分组计数）。

        实现过程：概览行（方案/时间窗/总数/未归类）+ 分组计数表格；分组数超过
        PROFILE_CARD_MAX_GROUPS 时只展示前 N 组并追加"其余见平台"提示行。
        """
        groups = list(result.groups)
        table_lines = ["| 分组 | 数量 |", "| --- | --- |"]
        table_lines.extend(
            f"| {group.label or group.code} | {group.count} |"
            for group in groups[: cls.PROFILE_CARD_MAX_GROUPS]
        )
        if len(groups) > cls.PROFILE_CARD_MAX_GROUPS:
            table_lines.append(f"（其余 {len(groups) - cls.PROFILE_CARD_MAX_GROUPS} 组请在平台查看）")
        summary_lines = (
            f"📊 统计方案「{result.profile_label}」",
            f"- 时间范围：{result.start_time} ~ {result.end_time}",
            f"- 工单总数：{result.total_count}（未归类 {result.unmatched_count}）",
        )
        elements = [
            cls._card_markdown(*summary_lines),
            {"tag": "hr"},
            cls._card_markdown(chr(10).join(table_lines)),
        ]
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "title": {"tag": "plain_text", "content": "📊 工单统计结果"},
                "template": "green",
            },
            "body": {"direction": "vertical", "padding": "12px 12px 12px 12px", "elements": elements},
        }

    @classmethod
    def _build_stats_confirm_card(
        cls,
        *,
        pending_id: str,
        snippet_name: str,
        source_code: str,
        variables: dict[str, Any],
        sql_text: str,
        expire_minutes: int,
    ) -> dict[str, Any]:
        """构造 SQL 统计确认卡片（schema 2.0；按钮回调 value 携带 pendingId + 操作）。"""
        variable_lines = "、".join(f"{k}={v}" for k, v in (variables or {}).items()) or "（无）"
        # 2026-12-02 拍板：确认后创建大数据导数任务（ZIP 发话题），不再是小结果直查
        sql_display = str(sql_text or "")
        if len(sql_display) > 1200:
            sql_display = sql_display[:1200] + "\n…（已截断）"
        elements: list[dict[str, Any]] = [
            cls._card_markdown(
                "**确认执行统计查询**",
                f"- 片段：{snippet_name}\n"
                f"- 数据源：{source_code}\n"
                f"- 变量：{variable_lines}\n"
                f"- 有效期：{expire_minutes} 分钟内点击确认有效",
            ),
            cls._card_markdown("将执行的 SQL", f"```\n{sql_display}\n```"),
        ]
        for op, text, btn_type in (("confirm", "✅ 确认执行", "primary"), ("cancel", "❌ 取消", "default")):
            elements.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": text},
                    "type": btn_type,
                    "size": "medium",
                    "behaviors": [
                        {
                            "type": "callback",
                            "value": {
                                "cardAction": "stats_execute",
                                "pendingId": pending_id,
                                "op": op,
                            },
                        }
                    ],
                }
            )
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "title": {"tag": "plain_text", "content": "📊 统计指令待确认"},
                "template": "blue",
            },
            "body": {"direction": "vertical", "padding": "12px 12px 12px 12px", "elements": elements},
        }

    # ------------------------------------------------------------------
    # 回帖与公共辅助
    # ------------------------------------------------------------------

    @classmethod
    async def _reply_candidates_async(
        cls, sync_config: dict[str, Any], message_id: str, candidates: list[dict]
    ) -> None:
        """意图未命中时回帖候选清单，引导用户改说法。"""
        lines = ["未找到匹配的统计目标，当前可用："]
        for item in candidates[:20]:
            if item["type"] == "profile":
                lines.append(f"- 统计方案：{item['label']}")
            else:
                extra = f"（变量：{', '.join(item['variables'])}）" if item["variables"] else ""
                lines.append(f"- SQL片段：{item['name']}{extra}")
        lines.append("请换个说法重发，例：@机器人 统计 <目标名称>")
        await cls._reply_text_async(sync_config, message_id, "\n".join(lines))

    @classmethod
    async def _reply_text_async(cls, sync_config: dict[str, Any], message_id: str, text: str) -> None:
        """按指令消息回帖文本（失败仅记日志）。"""
        try:
            app_id, app_secret = cls._resolve_feishu_auth(sync_config)
            if not app_id or not app_secret:
                logger.warning("飞书统计指令回帖跳过: 飞书应用凭证未配置")
                return
            await TicketSyncNotifyService.send_feishu_thread_reply_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=message_id,
                content=text,
                reply_in_thread=True,
            )
        except Exception as exc:
            logger.warning(f"飞书统计指令回帖失败(忽略): message_id={message_id}, error={exc}")

    @classmethod
    async def _reply_card_async(cls, sync_config: dict[str, Any], *, message_id: str, card: dict[str, Any]) -> None:
        """按指令消息回帖卡片（失败仅记日志）。"""
        try:
            app_id, app_secret = cls._resolve_feishu_auth(sync_config)
            if not app_id or not app_secret:
                logger.warning("飞书统计指令确认卡回帖跳过: 飞书应用凭证未配置")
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
            logger.warning(f"飞书统计指令确认卡回帖失败(忽略): message_id={message_id}, error={exc}")

    @classmethod
    async def _send_file_async(
        cls,
        sync_config: dict[str, Any],
        *,
        message_id: str,
        file_bytes: bytes,
        filename: str,
        summary: str,
        operator: str,
    ) -> None:
        """上传统计结果文件并回帖（文本摘要 + 文件消息）。"""
        app_id, app_secret = cls._resolve_feishu_auth(sync_config)
        if not app_id or not app_secret:
            logger.warning("飞书统计指令文件回发跳过: 飞书应用凭证未配置")
            return
        file_key = await TicketSyncNotifyService.upload_feishu_file_async(
            app_id=app_id,
            app_secret=app_secret,
            file_bytes=file_bytes,
            filename=filename,
            file_type="xls",
        )
        await cls._reply_text_async(sync_config, message_id, summary)
        await TicketSyncNotifyService.send_feishu_file_reply_async(
            app_id=app_id,
            app_secret=app_secret,
            message_id=message_id,
            file_key=file_key,
            reply_in_thread=True,
        )
        logger.info(f"飞书统计指令结果文件已回帖: filename={filename}, messageId={message_id}, operator={operator}")

    @staticmethod
    def _resolve_feishu_auth(sync_config: dict[str, Any]) -> tuple[str, str]:
        """解析飞书应用凭证（与群推送同源）。"""
        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        return TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})

    @staticmethod
    def _synthetic_current_user() -> CurrentUserModel:
        """构造统计执行操作人（user_name 记录 feishu: 身份口径）。"""
        return CurrentUserModel(
            permissions=[],
            roles=[],
            user=UserInfoModel(userName="feishu:stats_command", nickName="飞书统计指令"),
        )

    @staticmethod
    def _card_markdown(*lines: str) -> dict[str, Any]:
        """构造 2.0 卡片 markdown 元素。"""
        content = "\n".join(line for line in lines if line)
        return {"tag": "markdown", "content": content}
