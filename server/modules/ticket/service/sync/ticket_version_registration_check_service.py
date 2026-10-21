"""
工单版本登记对账服务：对比工单「预计修复版本」与飞书多维表格版本登记表，未登记则飞书通知指定人员。

业务背景：
- 工单在本地系统中维护了「预计修复版本」（planned_fix_version_id → 版本中心的 version_key）；
- 版本发布登记表在飞书多维表格上维护，其中「CR# or IN# or Jira No.」字段登记了该版本关联的工单号；
- 若某工单预计修复到某版本，但版本登记表中查不到该工单号，说明研发侧未登记该工单，需要提醒指定人员跟进。

实现过程：
1. 解析配置中的飞书表格地址（支持 wiki 链接自动解析 obj_token）与 CR/IN/Jira 字段名；
2. 拉取多维表格全量记录，采集所有已登记的工单号集合（大小写归一）；
3. 查询本地工单：有预计修复版本、未关闭、版本启用且版本键匹配配置列表（留空=全部版本）；
4. 对比出未登记工单，按消息模板渲染正文，发送给固定收件人（飞书应用私聊/推送配置）。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.entity.do.ticket_do import Ticket, TicketVersion
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from utils.log_util import logger


class TicketVersionRegistrationCheckService:
    """
    工单版本登记对账与通知服务。

    独立于通用催办/群推送链路：数据流是「本地工单 planned_fix_version_id → 版本中心 version_key →
    多维表格 CR/IN/Jira 字段登记对比 → 固定收件人飞书通知」，只做对账与提醒，不回写任何数据。
    """

    # 本地工单号在消息中默认排除的规则不需要：本地工单号集合本身就来自 ticket 表。
    # 默认消息模板：变量与人员催办模板保持同一套 ${var} 语法。
    DEFAULT_MESSAGE_TEMPLATE = (
        "【版本登记对账提醒】\n"
        "统计时间：${now_time}\n"
        "对比版本：${version_keys}\n"
        "未登记工单数：${missing_count}\n"
        "版本不一致工单数：${mismatch_count}\n\n"
        "—— 未登记清单 ——\n"
        "${rows_text}\n\n"
        "—— 版本不一致清单（工单号已登记，但发布版本与预计修复版本不一致）——\n"
        "${mismatch_rows_text}"
    )
    # 默认单行模板：工单号 + 标题 + 预计修复版本。
    DEFAULT_ROW_TEMPLATE = "${index}. ${ticket_no}｜预计修复版本：${version_name}｜${title}"
    # 默认版本不一致单行模板：工单号 + 两侧版本对照。
    DEFAULT_MISMATCH_ROW_TEMPLATE = (
        "${index}. ${ticket_no}｜预计修复版本：${version_name}｜表格发布版本：${registered_version}｜${title}"
    )

    # wiki 链接形如 https://xxx.feishu.cn/wiki/wikcndXXXX?table=tblXXXX&view=vewXXXX
    _WIKI_URL_PATTERN = re.compile(r"/wiki/([A-Za-z0-9]+)")
    # 多维表格直链形如 https://xxx.feishu.cn/base/XXXX?table=tblXXXX&view=vewXXXX
    _BASE_URL_PATTERN = re.compile(r"/base/([A-Za-z0-9]+)")

    @classmethod
    def resolve_wiki_app_token(
        cls,
        *,
        app_id: str,
        app_secret: str,
        space_url: str,
    ) -> str:
        """
        将飞书 wiki 链接解析为多维表格 app_token（obj_token）。

        实现过程：
        1. 从链接中截取 wiki 节点 token；
        2. 调用飞书「获取知识空间节点信息」接口拿 obj_token（多维表格场景即 app_token）；
        3. 解析失败抛出异常由上层记录并终止本次执行。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param space_url: wiki 链接或 base 直链。
        :return: 多维表格 app_token。
        """
        url_text = str(space_url or "").strip()
        if not url_text:
            raise ValueError("多维表格链接未配置")
        wiki_match = cls._WIKI_URL_PATTERN.search(url_text)
        if not wiki_match:
            base_match = cls._BASE_URL_PATTERN.search(url_text)
            if base_match:
                # base 直链本身就是 app_token，无需换链。
                return base_match.group(1)
            raise ValueError(f"无法从链接中识别 wiki 节点: {url_text}")
        wiki_token = wiki_match.group(1)
        token = TicketSyncNotifyService.get_tenant_access_token(app_id, app_secret)
        # 注意：wiki 节点 token 查询时不能传 obj_type（该参数仅用于云文档实际 token），
        # 传了会被当作 bitable 文档 token 查找而报 131005 document not found。
        response_data = TicketSyncNotifyService.request_feishu_json(
            method="GET",
            url=(
                f"{TicketSyncNotifyService.FEISHU_BASE_URL}/wiki/v2/spaces/get_node"
                f"?token={wiki_token}"
            ),
            tenant_access_token=token,
        )
        node_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        node = node_data.get("node") if isinstance(node_data.get("node"), dict) else node_data
        obj_token = str(node.get("obj_token") or node.get("objToken") or "").strip()
        if not obj_token:
            raise RuntimeError(f"wiki 节点未返回 obj_token: {wiki_token}")
        return obj_token

    @classmethod
    async def resolve_wiki_app_token_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        space_url: str,
    ) -> str:
        """将飞书 wiki 链接解析为多维表格 app_token（异步主方法，语义与同步版一致）。"""
        url_text = str(space_url or "").strip()
        if not url_text:
            raise ValueError("多维表格链接未配置")
        wiki_match = cls._WIKI_URL_PATTERN.search(url_text)
        if not wiki_match:
            base_match = cls._BASE_URL_PATTERN.search(url_text)
            if base_match:
                return base_match.group(1)
            raise ValueError(f"无法从链接中识别 wiki 节点: {url_text}")
        wiki_token = wiki_match.group(1)
        token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
        # 注意：wiki 节点 token 查询时不能传 obj_type（该参数仅用于云文档实际 token），
        # 传了会被当作 bitable 文档 token 查找而报 131005 document not found。
        response_data = await TicketSyncNotifyService._request_feishu_json_async(
            method="GET",
            url=(
                f"{TicketSyncNotifyService.FEISHU_BASE_URL}/wiki/v2/spaces/get_node"
                f"?token={wiki_token}"
            ),
            tenant_access_token=token,
        )
        node_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        node = node_data.get("node") if isinstance(node_data.get("node"), dict) else node_data
        obj_token = str(node.get("obj_token") or node.get("objToken") or "").strip()
        if not obj_token:
            raise RuntimeError(f"wiki 节点未返回 obj_token: {wiki_token}")
        return obj_token

    @classmethod
    def build_registered_index(
        cls,
        records: list[dict[str, Any]],
        *,
        cr_field: str,
        version_field: str,
    ) -> tuple[set[str], dict[str, str]]:
        """
        从多维表格记录中构建「已登记工单号集合」与「工单号 → 表格发布版本」索引。

        实现过程：
        1. 只读登记工单号字段所在列，字段值兼容文本、富文本片段、数组等结构；
        2. 用正则从字段文本中提取工单号形片段（字母前缀+数字，如 INC00002105432），
           纯数字编号也保留，不含数字的纯备注文本丢弃；
        3. 发布版本字段值按同一记录归一为文本（版本字段未配置时索引为空，仅做登记对比）；
        4. 全部工单号转大写归一。

        :param records: 飞书记录列表。
        :param cr_field: 登记工单号字段名（如「CR# or IN# or Jira No.」）。
        :param version_field: 表格发布版本字段名，留空则不采集版本索引。
        :return: (归一化大写的已登记工单号集合, 工单号→发布版本文本索引)。
        """
        field_name = str(cr_field or "").strip()
        if not field_name:
            raise ValueError("多维表格登记工单号字段名未配置")
        normalized_version_field = str(version_field or "").strip()
        registered: set[str] = set()
        version_index: dict[str, str] = {}
        for record in records:
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            raw_value = fields.get(field_name)
            if raw_value in (None, "", []):
                continue
            text = str(FeishuBitableUtil.normalize_record_scalar(raw_value) or "").strip()
            if not text:
                continue
            fragments = cls._split_number_fragments(text)
            # 发布版本按记录维度取值：一行通常对应一个发布版本，一行多工单号共享该版本。
            record_version = ""
            if normalized_version_field:
                record_version = str(
                    FeishuBitableUtil.normalize_record_scalar(fields.get(normalized_version_field)) or ""
                ).strip()
            for fragment in fragments:
                normalized_no = fragment.upper()
                registered.add(normalized_no)
                if record_version:
                    version_index[normalized_no] = record_version
        return registered, version_index

    @staticmethod
    def _split_number_fragments(text: str) -> list[str]:
        """
        将字段文本拆为工单号形片段。

        实现过程：优先按常见分隔符（逗号、分号、空格、换行、斜杠、#）切分；
        对每段再提取「字母前缀+数字」主体，过滤纯备注文本。

        :param text: 字段原始文本。
        :return: 片段列表。
        """
        fragments: list[str] = []
        for part in re.split(r"[,;，；\s/|#]+", str(text or "")):
            candidate = part.strip().strip("。，,;；()（）[]【】")
            if not candidate:
                continue
            # 提取字母前缀+数字主体（如 INC00002105432 / CR123 / REQ202603001）；
            # 无字母前缀的纯数字编号也保留；不含数字的纯备注文本丢弃。
            matched = re.search(r"[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*", candidate)
            if matched:
                fragments.append(matched.group(0))
            elif re.search(r"\d", candidate):
                fragments.append(candidate)
        return fragments

    @classmethod
    async def collect_missing_tickets_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        registered_ticket_nos: set[str],
    ) -> list[dict[str, Any]]:
        """
        查询本地工单并对比登记集合，返回未登记工单明细列表。

        实现过程：
        1. 查询条件：未删除、有 planned_fix_version_id、版本启用；
           状态过滤默认关闭（excludedStatuses 留空=不过滤任何状态，含已关闭工单）；
        2. 关联版本中心取 version_key/version_name；
        3. 版本键列表留空=全部版本；非空时只对比配置指定的版本；
        4. 版本号范围（minVersion/maxVersion，按点分段数值比较）非空时只保留范围内版本；
        5. 工单号按大写归一后不在登记集合中的，收集为缺失明细。

        :param db: 异步数据库会话。
        :param config: 版本登记对账配置。
        :param registered_ticket_nos: 多维表格已登记工单号集合（大写）。
        :return: 未登记工单明细列表 [{ticketNo, title, versionKey, versionName, status}]。
        """
        excluded_statuses = cls._normalize_excluded_statuses(config.get("excludedStatuses"))
        version_keys_filter = cls._normalize_version_keys(config.get("versionKeys"))
        min_version = cls._normalize_version_boundary(config.get("minVersion"))
        max_version = cls._normalize_version_boundary(config.get("maxVersion"))
        stmt = (
            select(Ticket, TicketVersion)
            .join(TicketVersion, TicketVersion.version_id == Ticket.planned_fix_version_id)
            .where(
                Ticket.del_flag == "0",
                Ticket.planned_fix_version_id.is_not(None),
                TicketVersion.enabled.is_(True),
            )
        )
        if excluded_statuses:
            # 状态过滤默认关闭：仅当配置显式填写排除状态时才生效。
            stmt = stmt.where(Ticket.status.notin_(excluded_statuses))
        rows = (await db.execute(stmt)).all()
        missing_rows: list[dict[str, Any]] = []
        for ticket, version in rows:
            version_key = str(getattr(version, "version_key", "") or "").strip()
            if version_keys_filter and version_key.upper() not in version_keys_filter:
                continue
            if not cls._version_key_in_range(version_key, min_version=min_version, max_version=max_version):
                continue
            ticket_no = str(getattr(ticket, "ticket_no", "") or "").strip()
            if not ticket_no:
                continue
            if ticket_no.upper() in registered_ticket_nos:
                continue
            missing_rows.append(
                {
                    "ticketNo": ticket_no,
                    "title": str(getattr(ticket, "title", "") or "").strip(),
                    "ticketUrl": str(getattr(ticket, "ticket_url", "") or "").strip(),
                    "versionKey": version_key,
                    "versionName": str(getattr(version, "version_name", "") or version_key),
                    "status": str(getattr(ticket, "status", "") or "").strip(),
                    "currentAssigneeName": str(getattr(ticket, "current_assignee_name", "") or "").strip(),
                }
            )
        # 稳定排序：版本键、工单号，保证同一批数据多次执行输出顺序一致。
        missing_rows.sort(key=lambda row: (row["versionKey"], row["ticketNo"]))
        return missing_rows

    @classmethod
    async def run_version_registration_check_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        trigger_source: str,
        registered_ticket_nos_override: set[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """
        执行版本登记对账与通知（异步主方法）。

        实现过程：
        1. 校验 enabled/收件人配置，未启用或无收件人时直接跳过并说明原因；
        2. wiki 链接解析 app_token → 拉取多维表格记录 → 采集已登记工单号；
        3. 对比本地工单得出缺失清单；
        4. dry_run=True 时只返回缺失明细不发送；否则渲染消息正文，
           按发送模式发给固定收件人（飞书应用私聊邮箱 / 推送配置）。

        :param db: 异步数据库会话。
        :param config: 版本登记对账运行时配置（已合并公共配置）。
        :param trigger_source: 触发来源 scheduler/manual。
        :param registered_ticket_nos_override: 预览/测试用已登记集合覆盖，传空集合视为无登记。
        :param dry_run: 试运行开关，只对比不发送。
        :return: 执行结果摘要（ skipped 时带 skipReason）。
        """
        enabled = bool(config.get("enabled"))
        receivers = [str(item or "").strip() for item in (config.get("receivers") or []) if str(item or "").strip()]
        if not enabled:
            logger.info(f"版本登记对账跳过: enabled=False, trigger={trigger_source}")
            return {"skipped": True, "skipReason": "未启用版本登记对账", "triggerSource": trigger_source}
        if not receivers:
            logger.info(f"版本登记对账跳过: receivers 为空, trigger={trigger_source}")
            return {"skipped": True, "skipReason": "未配置通知接收人", "triggerSource": trigger_source}

        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(config)
        if not app_id or not app_secret:
            return {
                "skipped": True,
                "skipReason": "飞书应用凭证未配置",
                "triggerSource": trigger_source,
            }
        space_url = str(config.get("spaceUrl") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        view_id = str(config.get("viewId") or "").strip()
        cr_field = str(config.get("crField") or "").strip()
        version_field = str(config.get("versionField") or "").strip()
        # 字段名可配置：登记工单号字段必填（未配置时跳过并记日志），
        # 发布版本字段选填（未配置时只做登记对比，不做版本一致性检查并记日志说明）。
        if not cr_field:
            logger.warning(f"版本登记对账未配置登记工单号字段名(crField)，无法对比登记: trigger={trigger_source}")
        if not version_field:
            logger.info(
                f"版本登记对账未配置表格发布版本字段名(versionField)，本次只做登记对比，"
                f"不做版本一致性检查: trigger={trigger_source}"
            )
        if not space_url or not table_id or not cr_field:
            return {
                "skipped": True,
                "skipReason": "表格链接/tableId/登记工单号字段名未配置完整",
                "triggerSource": trigger_source,
            }

        if registered_ticket_nos_override is not None:
            registered_ticket_nos = {str(item or "").strip().upper() for item in registered_ticket_nos_override}
            version_index: dict[str, str] = {}
            bitable_count = len(registered_ticket_nos)
        else:
            try:
                app_token = await cls.resolve_wiki_app_token_async(
                    app_id=app_id,
                    app_secret=app_secret,
                    space_url=space_url,
                )
            except Exception as exc:
                # 131006=应用无该 wiki 节点阅读权限：需要把应用加为知识库/节点可阅读成员，
                # 或开通 wiki:wiki:readonly 权限；131005=token 不存在或 obj_type 误传。
                error_text = str(exc)
                hint = ""
                if "131006" in error_text or "permission denied" in error_text:
                    hint = (
                        "（飞书应用无该知识库节点的阅读权限：请把应用添加为知识库成员"
                        "（节点所在 wiki 空间 → 成员管理 → 添加应用，可阅读），"
                        "或确认应用已开通 wiki:wiki:readonly 权限）"
                    )
                elif "131005" in error_text or "not found by token" in error_text:
                    hint = "（wiki 节点 token 未找到：确认链接是 /wiki/ 分享链接且未被删除）"
                logger.error(f"版本登记对账解析表格链接失败: trigger={trigger_source}, error={exc}")
                return {
                    "skipped": True,
                    "skipReason": f"表格链接解析失败: {exc}{hint}",
                    "triggerSource": trigger_source,
                }
            # 强制忽略视图（view_id）：视图自带筛选条件会把部分登记记录过滤掉，
            # 导致"表里有却报未登记"的误报；不传 view_id 飞书按全表原始数据返回。
            # 全表数据量由分页拉取消化（500/页），不进消息，通知只含缺失/不一致清单。
            pull_config = {
                "appId": app_id,
                "appSecret": app_secret,
                "appToken": app_token,
                "tableId": table_id,
                "pageSize": config.get("pageSize") or 500,
            }
            try:
                records = [record async for record in TicketSyncNotifyService.iter_bitable_records_async(pull_config)]
            except Exception as exc:
                logger.error(f"版本登记对账拉取多维表格失败: trigger={trigger_source}, error={exc}")
                return {
                    "skipped": True,
                    "skipReason": f"多维表格拉取失败: {exc}",
                    "triggerSource": trigger_source,
                }
            registered_ticket_nos, version_index = cls.build_registered_index(
                records,
                cr_field=cr_field,
                version_field=version_field,
            )
            bitable_count = len(records)
            if view_id:
                logger.info(
                    f"版本登记对账忽略配置的视图按全表对账: trigger={trigger_source}, "
                    f"ignored_view_id={view_id}"
                )
            logger.info(
                f"版本登记对账已采集登记工单号: trigger={trigger_source}, "
                f"records={bitable_count}, registered={len(registered_ticket_nos)}, "
                f"versionIndex={len(version_index)}"
            )

        checked_rows = await cls.collect_missing_tickets_async(
            db,
            config=config,
            registered_ticket_nos=registered_ticket_nos,
        )
        # 登记对比：未登记=缺失；已登记且配置了版本字段时再检查发布版本一致性。
        missing_rows = [row for row in checked_rows if row["ticketNo"].upper() not in registered_ticket_nos]
        mismatch_rows: list[dict[str, Any]] = []
        if version_field:
            for row in checked_rows:
                normalized_no = row["ticketNo"].upper()
                if normalized_no not in registered_ticket_nos:
                    continue
                registered_version = str(version_index.get(normalized_no) or "").strip()
                if not registered_version:
                    continue
                if not cls._is_version_text_consistent(row["versionKey"], registered_version):
                    mismatch_rows.append({**row, "registeredVersion": registered_version})
            mismatch_rows.sort(key=lambda row: (row["versionKey"], row["ticketNo"]))
        version_keys = sorted({row["versionKey"] for row in checked_rows})
        summary_text = "、".join(version_keys) if version_keys else "-"
        max_rows_in_message = int(config.get("maxRowsInMessage") or 100)
        rows_text = cls._build_rows_text(
            missing_rows,
            row_template=str(config.get("rowTemplate") or "").strip(),
            max_rows=max_rows_in_message,
        )
        mismatch_rows_text = cls._build_rows_text(
            mismatch_rows,
            row_template=str(config.get("mismatchRowTemplate") or "").strip() or cls.DEFAULT_MISMATCH_ROW_TEMPLATE,
            max_rows=max_rows_in_message,
            empty_text="无",
        )
        variables = {
            "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version_keys": summary_text,
            "missing_count": len(missing_rows),
            "rows_text": rows_text,
            "mismatch_count": len(mismatch_rows),
            "mismatch_rows_text": mismatch_rows_text,
        }
        content = TicketSyncNotifyService._render_template(
            str(config.get("messageTemplate") or "").strip(),
            variables,
            cls.DEFAULT_MESSAGE_TEMPLATE,
        )

        send_mode = TicketSyncNotifyService._normalize_send_mode(config.get("sendMode"))
        push_ids = TicketSyncNotifyService._normalize_push_ids(config.get("pushIds"))
        enable_push = (
            send_mode
            in {TicketSyncNotifyService.SEND_MODE_PUSH_CONFIG, TicketSyncNotifyService.SEND_MODE_HYBRID}
            and bool(push_ids)
        )
        enable_feishu = send_mode in {
            TicketSyncNotifyService.SEND_MODE_FEISHU_APP,
            TicketSyncNotifyService.SEND_MODE_HYBRID,
        }
        sent_push_count = 0
        sent_private_count = 0
        receiver_results: list[dict[str, Any]] = []
        if dry_run:
            # 试运行：只解析收件人身份供页面确认，不发送任何消息。
            for receiver in receivers:
                email = TicketSyncNotifyService._extract_email_from_value(receiver)
                display_name = receiver
                if not email:
                    user = await TicketSyncNotifyService._resolve_sys_user_by_name_async(db, receiver)
                    email = TicketSyncNotifyService._normalize_email(getattr(user, "email", "")) if user else ""
                    display_name = (
                        str(getattr(user, "nick_name", "") or getattr(user, "user_name", "") or receiver)
                        if user
                        else receiver
                    )
                receiver_results.append(
                    {
                        "receiver": receiver,
                        "displayName": display_name,
                        "email": email or None,
                        "pushSuccessCount": 0,
                        "privateSuccessCount": 0,
                    }
                )
            logger.info(
                f"版本登记对账试运行完成（不发送）: trigger={trigger_source}, registered={len(registered_ticket_nos)}, "
                f"missing={len(missing_rows)}, mismatch={len(mismatch_rows)}"
            )
            return {
                "skipped": False,
                "dryRun": True,
                "triggerSource": trigger_source,
                "bitableRecordCount": bitable_count,
                "registeredTicketNoCount": len(registered_ticket_nos),
                "missingCount": len(missing_rows),
                "missingTickets": missing_rows,
                "mismatchCount": len(mismatch_rows),
                "mismatchTickets": mismatch_rows,
                "messagePreview": content,
                "receiverResults": receiver_results,
                "sentPushCount": 0,
                "sentPrivateCount": 0,
            }
        for receiver in receivers:
            # 收件人解析口径与人员催办一致：邮箱直发；姓名经系统用户表解析邮箱。
            email = TicketSyncNotifyService._extract_email_from_value(receiver)
            display_name = receiver
            if not email:
                user = await TicketSyncNotifyService._resolve_sys_user_by_name_async(db, receiver)
                email = TicketSyncNotifyService._normalize_email(getattr(user, "email", "")) if user else ""
                display_name = (
                    str(getattr(user, "nick_name", "") or getattr(user, "user_name", "") or receiver)
                    if user
                    else receiver
                )
            push_success = 0
            private_success = 0
            if missing_rows:
                if enable_push:
                    push_success = await TicketSyncNotifyService._send_push_messages_async(
                        db, push_ids=push_ids, content=content
                    )
                if enable_feishu:
                    if email:
                        private_success = len(
                            await TicketSyncNotifyService._send_feishu_text_messages_with_details_async(
                                app_id=app_id,
                                app_secret=app_secret,
                                receive_id_type="email",
                                receive_ids=[email],
                                content=content,
                            )
                        )
                    else:
                        logger.warning(
                            f"版本登记对账私聊跳过（收件人未解析到邮箱）: receiver={receiver}, "
                            f"trigger={trigger_source}"
                        )
            receiver_results.append(
                {
                    "receiver": receiver,
                    "displayName": display_name,
                    "email": email or None,
                    "pushSuccessCount": push_success,
                    "privateSuccessCount": private_success,
                }
            )
        result = {
            "skipped": False,
            "dryRun": False,
            "triggerSource": trigger_source,
            "bitableRecordCount": bitable_count,
            "registeredTicketNoCount": len(registered_ticket_nos),
            "missingCount": len(missing_rows),
            "missingTickets": missing_rows,
            "mismatchCount": len(mismatch_rows),
            "mismatchTickets": mismatch_rows,
            "receiverResults": receiver_results,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
        }
        logger.info(
            f"版本登记对账执行完成: trigger={trigger_source}, registered={len(registered_ticket_nos)}, "
            f"missing={len(missing_rows)}, mismatch={len(mismatch_rows)}, receivers={len(receiver_results)}"
        )
        return result

    @classmethod
    def _build_rows_text(
        cls,
        missing_rows: list[dict[str, Any]],
        *,
        row_template: str,
        max_rows: int,
        empty_text: str = "无未登记工单",
    ) -> str:
        """
        按行模板渲染缺失工单清单文本。

        :param missing_rows: 缺失工单明细列表。
        :param row_template: 自定义行模板，留空使用默认。
        :param max_rows: 消息中最多展示行数，超出截断并提示总数。
        :param empty_text: 清单为空时的占位文本。
        :return: 多行文本。
        """
        if not missing_rows:
            return empty_text
        template = row_template or cls.DEFAULT_ROW_TEMPLATE
        lines: list[str] = []
        shown_rows = missing_rows[: max(1, max_rows)]
        for index, row in enumerate(shown_rows, start=1):
            variables = {
                "index": str(index),
                "ticket_no": row.get("ticketNo") or "-",
                "title": row.get("title") or "-",
                "version_key": row.get("versionKey") or "-",
                "version_name": row.get("versionName") or "-",
                "registered_version": row.get("registeredVersion") or "-",
                "status": row.get("status") or "-",
                "assignee": row.get("currentAssigneeName") or "-",
                "ticket_url": row.get("ticketUrl") or "",
            }
            try:
                lines.append(str(TicketSyncNotifyService._render_template(template, variables, template)))
            except Exception as exc:
                logger.warning(f"版本登记对账行模板渲染失败，使用默认拼接: error={exc}")
                lines.append(f"{index}. {row.get('ticketNo')}｜{row.get('title')}")
        if len(missing_rows) > len(shown_rows):
            lines.append(f"……其余 {len(missing_rows) - len(shown_rows)} 条未展示，共 {len(missing_rows)} 条")
        return "\n".join(lines)

    @classmethod
    def _normalize_excluded_statuses(cls, value: Any) -> list[str]:
        """
        归一化排除状态列表。

        :param value: 配置原始值，支持列表或逗号分隔字符串。
        :return: 去重后的状态编码列表。
        """
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            items = [str(item or "").strip() for item in value]
        else:
            items = []
        result: list[str] = []
        for item in items:
            if item and item not in result:
                result.append(item)
        return result

    @classmethod
    def _normalize_version_keys(cls, value: Any) -> set[str]:
        """
        归一化版本键过滤列表（大写集合，空=不过滤）。

        :param value: 配置原始值，支持列表或逗号分隔字符串。
        :return: 大写版本键集合。
        """
        normalized_list = cls._normalize_excluded_statuses(value)
        return {item.upper() for item in normalized_list}

    @staticmethod
    def _normalize_version_boundary(value: Any) -> tuple[int, ...] | None:
        """
        归一化版本号边界为可比较的点分段元组。

        实现过程：提取数字段（如 "1.1.1.1" → (1,1,1,1)、"v2.10" → (2,10)）；
        无法提取任何数字段时返回 None（该边界不生效）。

        :param value: 配置原始值。
        :return: 数字段元组或 None。
        """
        text = str(value or "").strip()
        if not text:
            return None
        segments = re.findall(r"\d+", text)
        if not segments:
            return None
        return tuple(int(segment) for segment in segments)

    @classmethod
    def _parse_version_key_segments(cls, version_key: str) -> tuple[int, ...] | None:
        """
        将版本键解析为点分段数字元组。

        实现过程：从版本键中提取全部数字段（如 "1.1.1.1" → (1,1,1,1)、
        "商家A-2.0" → (2,0)）；无数字段返回 None（无法比较，视为不在范围内）。

        :param version_key: 版本键文本。
        :return: 数字段元组或 None。
        """
        segments = re.findall(r"\d+", str(version_key or ""))
        if not segments:
            return None
        return tuple(int(segment) for segment in segments)

    @staticmethod
    def _compare_version_segments(
        left: tuple[int, ...],
        right: tuple[int, ...],
    ) -> int:
        """
        按点分段逐段比较版本号，缺失段按 0 补齐（(1,1) 与 (1,1,0,0) 相等）。

        :param left: 左侧版本段。
        :param right: 右侧版本段。
        :return: 左小于右返回负数，相等返回 0，左大于右返回正数。
        """
        length = max(len(left), len(right))
        pad_left = left + (0,) * (length - len(left))
        pad_right = right + (0,) * (length - len(right))
        if pad_left < pad_right:
            return -1
        if pad_left > pad_right:
            return 1
        return 0

    @classmethod
    def _version_key_in_range(
        cls,
        version_key: str,
        *,
        min_version: tuple[int, ...] | None,
        max_version: tuple[int, ...] | None,
    ) -> bool:
        """
        判断版本键是否落在 [minVersion, maxVersion] 闭区间内。

        实现过程：两侧边界都未配置时恒为 True；版本键无数字段无法比较时，
        记日志并视为不在范围内（避免误检查），边界只配置一侧时按单边判断。

        :param version_key: 版本键文本。
        :param min_version: 最小版本段（含），None=无下界。
        :param max_version: 最大版本段（含），None=无上界。
        :return: 在范围内返回 True。
        """
        if min_version is None and max_version is None:
            return True
        segments = cls._parse_version_key_segments(version_key)
        if segments is None:
            logger.warning(f"版本键无法解析数字段，跳过范围判断视为不在范围内: version_key={version_key}")
            return False
        if min_version is not None and cls._compare_version_segments(segments, min_version) < 0:
            return False
        if max_version is not None and cls._compare_version_segments(segments, max_version) > 0:
            return False
        return True

    @staticmethod
    def _is_version_text_consistent(
        expected_key: str,
        registered_version: str,
    ) -> bool:
        """
        判断本地预计修复版本与表格发布版本文本是否一致。

        实现过程：两侧各提取点分段数字元组后按逐段比较（缺失段补 0），
        如 "1.1.1.1" 与 "v1.1.1.1"、"1.1.1.1.0" 视为一致；
        任一侧无数字段时退化为去除空白后的原文忽略大小写比较。

        :param expected_key: 本地版本键。
        :param registered_version: 表格发布版本文本。
        :return: 一致返回 True。
        """
        expected_text = str(expected_key or "").strip()
        registered_text = str(registered_version or "").strip()
        if not expected_text or not registered_text:
            return False
        expected_segments = TicketVersionRegistrationCheckService._parse_version_key_segments(expected_text)
        registered_segments = TicketVersionRegistrationCheckService._parse_version_key_segments(registered_text)
        if expected_segments and registered_segments:
            return (
                TicketVersionRegistrationCheckService._compare_version_segments(
                    expected_segments, registered_segments
                )
                == 0
            )
        return expected_text.lower() == registered_text.lower()
