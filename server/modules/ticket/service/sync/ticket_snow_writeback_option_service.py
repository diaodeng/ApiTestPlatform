"""
ServiceNow 拉取回写配置的选项支撑子服务。

职责：为「SN 回写多维表格」配置区的回写字段映射提供两列下拉选项——
1. 目标表字段预览：按回写段配置（独立 appToken/tableId 优先，bitableCommon/feishuAuth 兜底）
   调飞书字段元数据接口，返回目标表的列名与飞书字段类型，供「表格列名」下拉与写入类型建议；
2. 内部字段选项：反射 Ticket ORM 全部列（列自带中文 comment），按语义分组，
   外加 SN 拉取链路写入 extra_data 的常用扩展键白名单，供「内部字段」下拉分组展示。

设计要点：
- 只读无副作用：本服务不写任何配置/工单数据，预览只发飞书只读请求；
- 与回写执行链路同口径：目标表解析直接复用共享纯工具
  resolve_ticket_bitable_writeback_runtime_config（独立配置优先、公共段兜底），
  字段元数据复用 TicketSyncNotifyService.query_bitable_fields_async；
- 存量兼容：下拉均支持手输（allow-create），接口选项只做辅助提示，归一化口径不变。
"""
from typing import Any

from sqlalchemy import Date, DateTime, Time

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_bitable_writeback_util import resolve_ticket_bitable_writeback_runtime_config
from utils.log_util import logger


class TicketSnowWritebackOptionService:
    """SN 回写字段映射下拉选项：目标表字段预览 + 内部工单字段分组清单。"""

    # 内部字段分组标题（按用户查找习惯组织，顺序即展示顺序）
    GROUP_LABELS = {
        "base": "基础信息",
        "status": "状态与优先级",
        "person": "人员",
        "module": "模块与项目",
        "version": "版本与问题实例",
        "result": "处理结论与根因",
        "time": "时间字段",
        "extra": "SN 扩展字段（extra_data）",
        "sla_source": "工单类型/SLA/来源（外部映射层）",
        "other": "其他",
    }

    # ORM 列名 → 分组键的映射（未命中的列归入 other）
    COLUMN_GROUP_MAP = {
        "ticket_id": "base",
        "ticket_no": "base",
        "ticket_url": "base",
        "title": "base",
        "description": "base",
        "source": "base",
        "tags": "base",
        "status": "status",
        "customer_priority": "status",
        "internal_priority": "status",
        "severity": "status",
        "issue_type_id": "status",
        "issue_type_name": "status",
        "classification_source": "status",
        "classification_rule_id": "status",
        "reporter_id": "person",
        "reporter_name": "person",
        "current_assignee_id": "person",
        "current_assignee_name": "person",
        "first_line_assignee_id": "person",
        "first_line_assignee_name": "person",
        "internal_owner_id": "person",
        "internal_owner_name": "person",
        "project_id": "module",
        "merchant_name": "module",
        "module_id": "module",
        "module_code": "module",
        "module_name": "module",
        "category_id": "module",
        "category_name": "module",
        "issue_id": "version",
        "issue_relation_type": "version",
        "affected_version_id": "version",
        "planned_fix_version_id": "version",
        "fixed_version_id": "version",
        "released_version_id": "version",
        "is_problem": "result",
        "root_cause_type": "result",
        "solution_type": "result",
        "resolution_code": "result",
        "resolution_name": "result",
        "problem_pattern_code": "result",
        "problem_pattern_name": "result",
        "problem_pattern_confidence": "result",
        "problem_pattern_source": "result",
        "problem_pattern_verified": "result",
        "problem_pattern_verified_by": "result",
        "problem_pattern_verified_at": "result",
        "root_cause": "result",
        "solution": "result",
        "submit_time": "time",
        "started_at": "time",
        "resolved_at": "time",
        "closed_at": "time",
        "first_response_at": "time",
        "processed_at": "time",
        "released_at": "time",
        "verified_at": "time",
    }

    # SN 拉取/回写链路写入 extra_data 顶层的常用扩展键（回写读取口径：extra_data 顶层键直取）
    EXTRA_DATA_OPTIONS = [
        {"value": "taskEffectiveNumber", "label": "SN 生效工单号（taskEffectiveNumber）"},
        {"value": "snowRecordId", "label": "SN 记录 sys_id（snowRecordId）"},
        {"value": "snowTable", "label": "SN 表名（snowTable）"},
        {"value": "sysUpdatedOn", "label": "SN 最后更新时间（sysUpdatedOn）"},
        {"value": "ticketStatus", "label": "SN 原始状态值（ticketStatus）"},
        {"value": "customerExternalStatus", "label": "客户工单状态（customerExternalStatus）"},
        {"value": "resolutionBusinessTimeLeft", "label": "Resolution Business Time Left（resolutionBusinessTimeLeft）"},
    ]

    # 工单类型/SLA/来源类扩展键（external_field_mapping / external_sync 嵌套层；
    # 回写读取口径 read_ticket_field_value 第三/四层回退可取到，这里只做下拉提示）
    # - SN：resolutionSlaDueAt/resolutionSlaRemainingSeconds 由 SN SLA 刷新任务写入 external_field_mapping；
    # - SG：ticketType/slaName/slaDueTime/slaCountdown/slaRemainingSeconds 由 SG 拉取映射写入 external_field_mapping；
    # - sourceSystem：external_sync.sourceSystem（snow_pull/sg_pull），工单来源（ServiceNow/OTRS）。
    SLA_SOURCE_EXTRA_OPTIONS = [
        {"value": "ticketType", "label": "工单类型（ticketType，SG：Incident/Service Request 等）"},
        {"value": "slaName", "label": "SLA 名称（slaName）"},
        {"value": "slaDueTime", "label": "SLA 解决到期时间（slaDueTime，SG）"},
        {"value": "slaCountdown", "label": "统一 SLA 倒计时文本（slaCountdown）"},
        {"value": "externalTicketType", "label": "外部工单类型码（externalTicketType）"},
        {"value": "externalTicketTypeName", "label": "外部工单类型（externalTicketTypeName）"},
        {"value": "externalTicketTypeRaw", "label": "外部工单类型原文（externalTicketTypeRaw）"},
        {"value": "handlingRequired", "label": "是否需要处理（handlingRequired）"},
        {"value": "slaDueAt", "label": "统一 SLA 截止时间（slaDueAt）"},
        {"value": "slaRemainingSeconds", "label": "统一 SLA 剩余秒（slaRemainingSeconds）"},
        {"value": "slaTimeBasis", "label": "SLA 计时口径（slaTimeBasis）"},
        {"value": "slaDueAtEstimated", "label": "是否估算期限（slaDueAtEstimated）"},
        {"value": "slaRawText", "label": "SLA 原文（slaRawText）"},
        {"value": "slaFetchedAt", "label": "SLA 刷新时间（slaFetchedAt）"},
        {"value": "slaOverdue", "label": "是否超时（slaOverdue）"},
        {"value": "resolutionSlaDueAt", "label": "SLA 截止时刻（resolutionSlaDueAt，SN，估算）"},
        {"value": "resolutionSlaRemainingSeconds", "label": "SLA 剩余秒（resolutionSlaRemainingSeconds，SN）"},
        {"value": "sourceSystem", "label": "工单来源（sourceSystem，snow_pull=ServiceNow / sg_pull=OTRS）"},
    ]

    # 飞书字段类型 → 写入类型建议（与回写子服务支持的 valueType 枚举对齐；
    # Attachment=飞书附件列 type=17，SG 拉取附件经现取现传写入；
    # Url=超链接列 type=15，写入须对象形态（link+text），配合回写 _convert_url）
    FEISHU_TYPE_TO_VALUE_TYPE = {
        "Number": "number",
        "SingleSelect": "single_select",
        "MultiSelect": "single_select",
        "User": "user",
        "Date": "date",
        "DateTime": "date",
        "CreatedTime": "date",
        "ModifiedTime": "date",
        "Attachment": "attachment",
        "Url": "url",
    }

    @classmethod
    def build_ticket_field_options(cls) -> dict[str, Any]:
        """
        构建内部工单字段下拉选项（全量 ORM 列 + SN 扩展键，按语义分组）。

        实现过程：
        1. 反射 Ticket 实体全部列，取列名/中文注释/类型；
        2. 按 COLUMN_GROUP_MAP 分组，未命中列归 other；
        3. 时间类型列带 isDatetime 标记，供前端建议写入类型=date；
        4. 追加 SN 扩展字段分组（extra_data 常用键白名单）；
        5. 追加工单类型/SLA/来源分组（external_field_mapping / external_sync 嵌套键）。

        :return: 分组选项结构 {groups: [{key, label, options: [{value, label, isDatetime}]}], totalCount}。
        """
        groups: dict[str, list[dict[str, Any]]] = {}
        total_count = 0
        # 反射 ORM 全列：列名即回写可用的内部字段名（_read_ticket_field_value 优先按属性读取）
        for column in Ticket.__table__.columns:
            field_name = column.name
            comment = str(column.comment or "").strip()
            # 时间类型列（DateTime/Date/Time）标记 isDatetime，前端据此建议写入类型=日期
            is_datetime = isinstance(column.type, (DateTime, Date, Time))
            label = f"{comment}（{field_name}）" if comment else field_name
            group_key = cls.COLUMN_GROUP_MAP.get(field_name, "other")
            groups.setdefault(group_key, []).append({
                "value": field_name,
                "label": label,
                "isDatetime": is_datetime,
            })
            total_count += 1
        # 组装为有序分组列表（GROUP_LABELS 顺序即展示顺序，空组跳过）
        result_groups: list[dict[str, Any]] = []
        for group_key, group_label in cls.GROUP_LABELS.items():
            options = groups.get(group_key)
            if not options:
                continue
            result_groups.append({"key": group_key, "label": group_label, "options": options})
        # SN 扩展字段分组：extra_data 顶层常用键（回写读取口径支持任意顶层键，此处只列常用项）
        result_groups.append({
            "key": "extra",
            "label": cls.GROUP_LABELS["extra"],
            "options": [dict(item, isDatetime=False) for item in cls.EXTRA_DATA_OPTIONS],
        })
        # 工单类型/SLA/来源分组：external_field_mapping / external_sync 嵌套键（2026-12-20 补登记）
        result_groups.append({
            "key": "sla_source",
            "label": cls.GROUP_LABELS["sla_source"],
            "options": [dict(item, isDatetime=False) for item in cls.SLA_SOURCE_EXTRA_OPTIONS],
        })
        return {
            "groups": result_groups,
            "totalCount": total_count + len(cls.EXTRA_DATA_OPTIONS) + len(cls.SLA_SOURCE_EXTRA_OPTIONS),
        }

    @classmethod
    async def preview_target_table_fields_services_async(
        cls,
        db,
        *,
        config_override: dict[str, Any] | None = None,
        section_key: str = "bitableWriteback",
        pull_section: str = "snowPull",
    ) -> dict[str, Any]:
        """
        按 SN/SG 业务段配置预览目标多维表格字段列表（含飞书字段类型，供写入类型建议）。

        支持两个业务段：
        - bitableWriteback：回写段（默认），「表格列名」「反查字段」下拉数据源；
        - bitableModuleBackfill：模块回填段，「工单号反查列」「系统模块列」下拉数据源。

        支持两个拉取主段（pull_section）：snowPull=SN 拉取（默认）；sgPull=SG 工单提取
        （回写/模块回填复用 SN 模式，配置结构同构，取 sgPull.<section_key> 段）。

        两段运行时配置合并语义一致（独立配置优先，bitableCommon/feishuAuth 兜底）。

        实现过程：
        1. 读全局同步配置取 <pull_section>.<section_key> 段；
        2. 用页面临时配置覆盖（appToken/tableId/feishuAuth/bitableCommon 空值不覆盖）；
        3. 复用回写子服务公开的目标表合并语义解析运行时配置；
        4. 调飞书字段元数据接口返回列名与类型；类型可映射为写入类型建议。

        :param db: 异步数据库会话。
        :param config_override: 页面当前临时配置覆盖（<pull_section>.<section_key> / feishuAuth / bitableCommon 三段）。
        :param section_key: 业务段键名（bitableWriteback 或 bitableModuleBackfill）。
        :param pull_section: 拉取主段键名（snowPull 或 sgPull）。
        :return: 字段预览结果 {fieldNames, fields:[{name,type,valueTypeSuggestion}], source}。
        """
        if section_key not in {"bitableWriteback", "bitableModuleBackfill"}:
            raise ValueError(f"不支持的业务段: {section_key}")
        if pull_section not in {"snowPull", "sgPull"}:
            raise ValueError(f"不支持的拉取主段: {pull_section}")
        # 1. 读库内当前配置（与回写执行链路同源）
        config = await TicketSyncConfigService.load_sync_config(db)
        # 2. 页面临时配置覆盖：空值不覆盖已保存配置（与多维拉取预览同口径）
        if isinstance(config_override, dict):
            override_feishu = config_override.get("feishuAuth")
            if isinstance(override_feishu, dict):
                saved_feishu = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
                for key in ("appId", "appSecret"):
                    value = str(override_feishu.get(key) or "").strip()
                    if value:
                        saved_feishu[key] = value
                config["feishuAuth"] = saved_feishu
            override_common = config_override.get("bitableCommon")
            if isinstance(override_common, dict):
                saved_common = config.get("bitableCommon") if isinstance(config.get("bitableCommon"), dict) else {}
                for key in ("appId", "appSecret", "appToken", "tableId"):
                    value = str(override_common.get(key) or "").strip()
                    if value:
                        saved_common[key] = value
                config["bitableCommon"] = saved_common
        pull_main = config.get(pull_section) if isinstance(config.get(pull_section), dict) else {}
        section_override = (
            config_override.get(pull_section, {}).get(section_key) if isinstance(config_override, dict) else None
        )
        if isinstance(section_override, dict) and section_key == "bitableWriteback":
            # 回写段走归一化（可带 valueType 等完整结构）；SG 段归一化走 sgPull 口径，其余按 SN 口径
            if pull_section == "sgPull":
                pull_main["bitableWriteback"] = TicketSyncConfigService.normalize_sg_otrs_pull_config(
                    pull_main
                ).get("bitableWriteback")
                if isinstance(section_override, dict):
                    saved_writeback = (
                        pull_main.get("bitableWriteback")
                        if isinstance(pull_main.get("bitableWriteback"), dict)
                        else {}
                    )
                    for key in ("appToken", "tableId"):
                        value = str(section_override.get(key) or "").strip()
                        if value:
                            saved_writeback[key] = value
                    pull_main["bitableWriteback"] = saved_writeback
            else:
                pull_main["bitableWriteback"] = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(
                    section_override
                )
        elif isinstance(section_override, dict):
            saved_section = (
                pull_main.get(section_key) if isinstance(pull_main.get(section_key), dict) else {}
            )
            for key in ("appToken", "tableId"):
                value = str(section_override.get(key) or "").strip()
                if value:
                    saved_section[key] = value
            pull_main[section_key] = saved_section
        section_config = (
            pull_main.get(section_key)
            if isinstance(pull_main.get(section_key), dict)
            else TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
        )
        # 3. 目标表运行时配置：与回写执行链路完全同口径（独立配置优先，公共段/飞书凭证兜底）
        runtime_config = resolve_ticket_bitable_writeback_runtime_config(config, section_config)
        app_token = str(runtime_config.get("appToken") or "").strip()
        table_id = str(runtime_config.get("tableId") or "").strip()
        if not (app_token and table_id):
            raise ValueError("回写目标表未配置：请先填写目标 appToken/tableId，或配置多维表格公共配置")
        # 4. 拉字段元数据（带类型）；失败透出实际 app/table 组合，便于用户自查配置错位
        try:
            fields_metadata = await TicketSyncNotifyService.query_bitable_fields_async(runtime_config)
        except Exception as exc:
            logger.warning(
                f"SN选项字段预览失败(段={section_key}): appToken={app_token}, tableId={table_id}, error={exc}"
            )
            raise ValueError(
                f"读取表格字段失败（appToken={app_token or '空'} / tableId={table_id or '空'}）：{exc}。"
                "请核对目标表配置是否填错位（appToken 与 tableId 须来自同一张表），"
                "以及所用飞书应用是否有该表访问权限。"
            ) from exc
        field_items: list[dict[str, Any]] = []
        for item in fields_metadata:
            if not isinstance(item, dict):
                continue
            field_name = str(item.get("field_name") or "").strip()
            if not field_name:
                continue
            feishu_type = str(item.get("type") or "").strip()
            # ui_type 优先（附件列 type=17 会被数字形态覆盖建议，Attachment 名更直观）；
            # 无 ui_type 时回退数字 type 的字符串形态查映射
            ui_type = str(item.get("ui_type") or "").strip()
            field_items.append({
                "name": field_name,
                "type": feishu_type,
                # 类型可识别时给出写入类型建议（仅建议不强制，用户可改）
                "valueTypeSuggestion": cls.FEISHU_TYPE_TO_VALUE_TYPE.get(
                    ui_type or feishu_type, "text"
                ),
            })
        field_names = [item["name"] for item in field_items]
        return {
            "fieldNames": sorted(field_names),
            "fields": field_items,
            "source": "fields",
        }
