"""工单建议回复子服务。

基于已验证案例（TicketSimilarityCase verified）由轻量 AI 生成回复草稿，
前端弹窗展示可编辑文本与引用来源，人工审核后手动插入回复编辑器发送，
全程无自动发送、无结果缓存（同一工单重复生成不同措辞属预期行为）。

配置与提示词：
- 配置段 suggestedReplyConfig（工单同步自动化轻量 AI 配置）；
- 提示词模板 ticket_suggested_reply_default（模板种子幂等导入）；
- Provider 留空时回退 aiClassification → translateConfig（与 aiStatsIntent 段同口径）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.ai.ticket_similarity_case_service import TicketSimilarityCaseService
from modules.ticket.service.ai.ticket_similarity_query_service import TicketSimilarityQueryService
from modules.ticket.service.sync.ticket_sync_ai_config_service import TicketSyncAiConfigService
from utils.log_util import logger

# 建议回复任务在轻量 AI 配置中的配置段名称与提示词模板编码（两者须成对维护）
SUGGESTED_REPLY_SECTION = "suggestedReplyConfig"
SUGGESTED_REPLY_PROMPT_CODE = "ticket_suggested_reply_default"
# 任务类型编码：写入 ai_task_execution 审计表，供调用链审计筛选
TASK_TYPE = "ticket_suggested_reply"
TASK_NAME = "工单建议回复"
# 参考案例召回数量上限：相似案例列表中只取已验证案例作为补充参考
MAX_REFERENCE_CASES = 3

# 结构化业务错误码：控制器原样透传给前端展示
ERROR_CASE_NOT_VERIFIED = "CASE_NOT_VERIFIED"
ERROR_DISABLED = "SUGGESTED_REPLY_DISABLED"
ERROR_CONFIG_MISSING = "SUGGESTED_REPLY_CONFIG_MISSING"
ERROR_PROMPT_MISSING = "SUGGESTED_REPLY_PROMPT_MISSING"


class TicketSuggestedReplyService:
    """工单建议回复服务：已验证案例 → 轻量 AI 生成回复草稿 → 人工审核后插入编辑器。"""

    # ---------------- 对外主方法 ----------------

    @classmethod
    async def generate_reply_async(
        cls,
        db: AsyncSession,
        ticket_id: int,
        current_user_name: str | None = None,
    ) -> dict[str, Any]:
        """
        为指定工单生成建议回复草稿（异步主方法）。

        实现过程：
        1. 校验工单存在且案例为已验证（verified），否则返回 CASE_NOT_VERIFIED 业务错误；
        2. 校验配置段总开关与 Provider/提示词配置，缺失时返回对应业务错误并写 skipped 审计；
        3. 召回相似参考案例（只取已验证案例前 N 条），拼接为提示词参考文本；
        4. 渲染提示词模板并调用轻量 AI 文本生成，审计记录贯穿成功/失败全程；
        5. 返回回复文本 + 引用来源列表 + 生成元信息。

        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param current_user_name: 当前操作人名称（审计留痕）
        :return: {"success", "errorCode", "errorMessage", "replyText", "references",
                 "providerCode", "modelName", "tokenUsage"}
        """
        ticket = await TicketDao.get_ticket_by_id(db, ticket_id)
        if not ticket:
            return cls._build_error_response(ERROR_CASE_NOT_VERIFIED, f"工单[{ticket_id}]不存在")

        # 案例前置校验：只有已验证案例才允许生成建议回复（草稿案例内容未获人工确认，不作为回复依据）
        case = await TicketDao.get_ticket_similarity_case(db, ticket_id)
        if not case or str(case.case_status or "") != "verified":
            return cls._build_error_response(
                ERROR_CASE_NOT_VERIFIED, "当前工单没有已验证的处理案例，请先在相似面板确认案例后再生成建议回复"
            )

        # 总开关校验：用户显式点击触发，关闭时必须给出可见提示而非静默跳过
        if not await TicketSyncAiConfigService.is_enabled_async(db, SUGGESTED_REPLY_SECTION):
            return cls._build_error_response(ERROR_DISABLED, "建议回复功能未启用，请在工单同步自动化配置中开启")

        provider_code, model_name, prompt_code, timeout_sec = await cls._resolve_task_settings_async(db)
        if not provider_code:
            await cls._write_skipped_audit_async(
                ticket=ticket,
                error_message="未配置建议回复Provider",
                error_code=ERROR_CONFIG_MISSING,
                created_by_name=current_user_name,
            )
            return cls._build_error_response(
                ERROR_CONFIG_MISSING, "未配置建议回复Provider，请在轻量 AI 配置中选择 Provider 与模型"
            )
        prompt_code = str(prompt_code or "").strip() or SUGGESTED_REPLY_PROMPT_CODE

        provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            await cls._write_skipped_audit_async(
                ticket=ticket,
                error_message=f"Provider[{provider_code}]不存在或已停用",
                error_code=ERROR_CONFIG_MISSING,
                created_by_name=current_user_name,
            )
            return cls._build_error_response(
                ERROR_CONFIG_MISSING, f"Provider[{provider_code}]不存在或已停用，请检查轻量 AI 配置"
            )

        prompt_templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(db, [prompt_code])
        if not prompt_templates:
            await cls._write_skipped_audit_async(
                ticket=ticket,
                error_message=f"未找到提示词模板[{prompt_code}]",
                error_code=ERROR_PROMPT_MISSING,
                created_by_name=current_user_name,
            )
            return cls._build_error_response(
                ERROR_PROMPT_MISSING, f"未找到提示词模板[{prompt_code}]，请检查模板配置"
            )

        # 组装上下文：本单已验证案例 + 相似参考案例
        case_payload = TicketSimilarityCaseService.build_case_payload(ticket)
        references = await cls._collect_reference_cases_async(db, ticket)
        variables = {
            "ticketTitle": str(ticket.title or "").strip(),
            "ticketDescription": str(ticket.description or "").strip() or "（无描述）",
            "caseSymptom": case_payload.get("symptom") or "（未记录）",
            "caseRootCause": case_payload.get("rootCause") or "（未记录）",
            "caseSolution": case_payload.get("solution") or "（未记录）",
            "caseVerify": case_payload.get("verify") or "（未记录）",
            "similarCases": cls._build_similar_cases_text(references) or "（无其他相似案例）",
        }
        system_prompt = AiPromptTemplateService.render_prompt_text(prompt_templates[0]["promptContent"], variables)
        user_prompt = "请根据以上案例信息生成回复草稿。"

        # 审计开始（running），成功/失败在统一出口闭环
        execution_id = await TicketLightAiService._write_execution_record_async(
            execution_data=TicketLightAiService._build_execution_payload(
                task_type=TASK_TYPE,
                task_name=TASK_NAME,
                source_type="ticket",
                source_id=ticket_id,
                source_ref=str(ticket.ticket_no or ""),
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(model_name or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={"variables": TicketLightAiService._json_safe_value(variables)},
                status="running",
                created_by_name=current_user_name,
            ),
        )

        try:
            reply_text, token_usage = await TicketLightAiService._call_model_api_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.3,
                timeout_sec=timeout_sec,
                model_name=str(model_name or "").strip() or None,
            )
        except Exception as exc:
            error_code = TicketLightAiService._resolve_error_code(exc)
            logger.warning(f"工单建议回复生成失败 | ticket_id={ticket_id} | error_code={error_code} | error={exc}")
            await TicketLightAiService._finish_execution_record_async(
                execution_id,
                status="failed",
                error_message=str(exc)[:2000],
                error_code=error_code,
            )
            return cls._build_error_response(error_code or "AI_UNKNOWN_ERROR", f"AI 生成失败：{exc}")
        await TicketLightAiService._finish_execution_record_async(
            execution_id,
            status="success",
            response_text=reply_text,
            token_usage=token_usage,
        )
        return {
            "success": True,
            "errorCode": "",
            "errorMessage": "",
            "replyText": reply_text,
            "references": references,
            "providerCode": provider_code,
            "modelName": str(model_name or getattr(provider, "default_model", "") or "").strip(),
            "tokenUsage": token_usage or {},
        }

    # ---------------- 配置解析 ----------------

    @classmethod
    async def _resolve_task_settings_async(cls, db: AsyncSession) -> tuple[str, str, str, int]:
        """
        解析建议回复任务的 Provider/模型/提示词/超时配置。

        Provider 留空时依次回退 aiClassification → translateConfig（与 aiStatsIntent 段同口径），
        每级回退同时带回该段的模型、提示词与超时配置。

        :param db: 异步数据库会话
        :return: (provider_code, model_name, prompt_code, timeout_sec)
        """
        provider_code, model_name, prompt_code, timeout_sec = (
            await TicketSyncAiConfigService.resolve_task_settings_async(db, SUGGESTED_REPLY_SECTION)
        )
        if provider_code:
            return provider_code, model_name, prompt_code, timeout_sec
        for fallback_section in ("aiClassification", "translateConfig"):
            (
                fallback_provider,
                fallback_model,
                fallback_prompt,
                fallback_timeout,
            ) = await TicketSyncAiConfigService.resolve_task_settings_async(db, fallback_section)
            if fallback_provider:
                return fallback_provider, fallback_model, fallback_prompt, fallback_timeout
        return "", "", "", timeout_sec

    # ---------------- 参考案例召回与文本组装 ----------------

    @classmethod
    async def _collect_reference_cases_async(
        cls, db: AsyncSession, ticket: Ticket, limit: int = MAX_REFERENCE_CASES
    ) -> list[dict[str, Any]]:
        """
        召回相似参考案例：复用相似查询链，只保留已验证案例前 N 条。

        实现过程：
        1. 走 TicketSimilarityQueryService 相似查询（向量缺失时链内自动补偿刷新，失败不抛出）；
        2. 从 caseTickets 召回结果中筛选 case_status=verified 的条目（排除本单自身兜底）；
        3. 投影为引用来源结构（主键字符串化防 JS 精度丢失），score 保留两位小数。

        :param db: 异步数据库会话
        :param ticket: 当前工单实体
        :param limit: 返回上限
        :return: 引用来源列表（召回失败返回空列表，不阻塞生成主链路）
        """
        try:
            result = await TicketSimilarityQueryService.search_similar_tickets_by_ticket_async(
                db, ticket.ticket_id, limit=5
            )
        except Exception as exc:
            # 相似召回失败不阻塞生成主链路：本单案例已是回复的主要依据
            logger.warning(f"建议回复参考案例召回失败，跳过参考 | ticket_id={ticket.ticket_id} | error={exc}")
            return []
        return cls._project_references(result, ticket.ticket_id, limit)

    @classmethod
    def _project_references(
        cls, result: dict[str, Any], ticket_id: int, limit: int = MAX_REFERENCE_CASES
    ) -> list[dict[str, Any]]:
        """
        从相似查询结果投影引用来源列表（筛选 verified + 主键字符串化 + 摘要截断）。
        """
        selected: list[dict[str, Any]] = []
        for item in result.get("caseTickets") or []:
            if str(item.get("caseStatus") or "") != "verified":
                continue
            # 排除本单自身（召回链已排除，这里再兜底一次防引用列表出现自己）
            if str(item.get("ticketId") or "") == str(ticket_id):
                continue
            selected.append(item)
            if len(selected) >= limit:
                break
        references: list[dict[str, Any]] = []
        for item in selected:
            score = item.get("score")
            references.append(
                {
                    "ticketId": str(item.get("ticketId") or ""),
                    "ticketNo": str(item.get("ticketNo") or ""),
                    "title": str(item.get("title") or ""),
                    "score": round(float(score), 2) if isinstance(score, (int, float)) else None,
                    "caseStatus": "verified",
                    "rootCauseSummary": str(item.get("rootCause") or "")[:200],
                    "solutionSummary": str(item.get("solution") or "")[:200],
                }
            )
        return references

    @staticmethod
    def _build_similar_cases_text(references: list[dict[str, Any]]) -> str:
        """
        将引用来源列表拼接为提示词参考文本。
        :param references: 引用来源列表
        :return: 拼接后的多案例文本（空列表返回空串）
        """
        blocks: list[str] = []
        for idx, ref in enumerate(references, start=1):
            score_text = f"相似度{ref['score']}" if ref.get("score") is not None else "相似度-"
            blocks.append(
                f"案例{idx}（{ref.get('ticketNo') or '-'}，{score_text}）：\n"
                f"根因：{ref.get('rootCauseSummary') or '（未记录）'}\n"
                f"解决方案：{ref.get('solutionSummary') or '（未记录）'}"
            )
        return "\n\n".join(blocks)

    # ---------------- 审计与响应辅助 ----------------

    @classmethod
    async def _write_skipped_audit_async(
        cls,
        *,
        ticket: Ticket,
        error_message: str,
        error_code: str,
        created_by_name: str | None,
    ) -> None:
        """
        写一条 skipped 审计记录并即时闭环（用户显式触发但前置校验未过的留痕），失败仅告警不阻塞业务返回。
        """
        try:
            execution_id = await TicketLightAiService._write_execution_record_async(
                execution_data=TicketLightAiService._build_execution_payload(
                    task_type=TASK_TYPE,
                    task_name=TASK_NAME,
                    source_type="ticket",
                    source_id=ticket.ticket_id,
                    source_ref=str(ticket.ticket_no or ""),
                    status="skipped",
                    error_message=error_message,
                    error_code=error_code,
                    created_by_name=created_by_name,
                ),
            )
            await TicketLightAiService._finish_execution_record_async(
                execution_id, status="skipped", error_message=error_message, error_code=error_code
            )
        except Exception as exc:
            logger.warning(f"建议回复 skipped 审计写入失败: {exc}")

    @staticmethod
    def _build_error_response(error_code: str, error_message: str) -> dict[str, Any]:
        """
        构建业务失败响应（success=False，控制器按业务错误返回给前端提示）。
        """
        return {
            "success": False,
            "errorCode": error_code,
            "errorMessage": error_message,
            "replyText": "",
            "references": [],
            "providerCode": "",
            "modelName": "",
            "tokenUsage": {},
        }
