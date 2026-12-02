"""飞书卡片按钮回调处理服务（card.action.trigger）。

AI 结果回帖卡片上的快捷操作按钮（如「标记已解决」「关闭工单」）被点击后，
飞书把回调事件推到本服务（ws 长连接或 HTTP 回调两条通道，处理器收敛于此），
本服务校验后调用工单现成的状态流转服务完成操作，并通过回调响应的
toast（轻提示）反馈结果。

通道说明：
- ws 长连接：lark-oapi EventDispatcherHandler.register_p2_card_action_trigger，
  由 ticket_feishu_event_listener_service 注册，处理器返回 dict 由 SDK 序列化回飞书；
- HTTP 回调：POST /ticket/webhook/feishu/card（ticket_webhook_controller），
  处理 challenge / 加解密后同样调用本服务；
- 飞书平台侧同一应用的卡片回调只能在"长连接 / 回调地址"二选一（控制台配置决定），
  两条通道处理器收敛到同一入口，切通道不需要改代码。

安全与防护：
- 配置开关：messageSync.cardActionEnabled（默认 False，上线零行为变化）；
- 群白名单：回调所在群必须在群推送配置的 chatIds/appChatIds/条件路由中，
  防止卡片被转发到未授权群后仍可操作；
- 事件幂等：按 header.event_id 做 TTL 去重（飞书会重发回调），重复事件静默忽略；
- 误触保护：两段式确认——首次点击只登记意图并 toast 提示"再次点击确认"，
  短时间内重复点击同一按钮才真正执行（意图缓存为进程内存，重启即失效，可接受）；
- 审计：所有回调与执行结果落日志，状态历史的 operator_name 记录
  feishu:{open_id}（open_id → sys_user 映射为后续迭代项）。

边界说明：
- 本服务不导入 lark SDK 类型（listener 与 HTTP 两侧各自转换），输入输出均为 dict；
- 卡片回调响应支持 {"toast": ...} 与 {"card": {"type": "raw", "data": 卡片JSON}}，
  一期只用 toast 反馈，不整体替换卡片内容（回调载荷不含原卡片 JSON，无法无损重建）；
- 状态流转走 TicketService.change_ticket_status 现成状态机（含必须说明/解决方案校验），
  被状态机拒绝时把原因通过 toast 原样透出，不绕过校验。
"""

import threading
import time
from datetime import datetime
from typing import Any

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel

# 统计待确认记录有效期（分钟）：与 DAO 常量一致，用于过期提示文案
from modules.ticket.dao.ticket_feishu_stats_pending_dao import PENDING_EXPIRE_MINUTES
from modules.ticket.entity.vo.ticket_vo import TicketStatusChangeModel
from modules.ticket.enums.ticket_enums import TicketStatus
from modules.ticket.service.collaboration.ticket_feishu_stats_execute_service import (
    TicketFeishuStatsExecuteService,
)
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from utils.log_util import logger

# 按钮动作值契约：action.value 中必须携带的键名
CARD_ACTION_TYPE = "cardAction"
SUPPORTED_CARD_ACTIONS = ("ticket_status", "stats_execute")

# 状态流转可快捷操作的合法目标状态（超出枚举的值直接拒绝）
SUPPORTED_TARGET_STATUSES = {status.value for status in TicketStatus}

# 事件幂等缓存 TTL（秒）：飞书重发窗口一般在几分钟内
EVENT_DEDUP_TTL_SEC = 600
# 两段确认意图缓存 TTL（秒）：首次点击后需在该窗口内再次点击才执行
INTENT_TTL_SEC = 90


class TicketFeishuCardActionService:
    """飞书卡片按钮回调处理服务（纯同步实现，运行在 ws 监听线程或 HTTP 工作线程）。"""

    # 事件幂等缓存：event_id -> 最后出现时间戳（进程内存，重启即清空，可接受）
    _event_seen_at: dict[str, float] = {}
    # 两段确认意图缓存：intent_key -> 首次点击时间戳
    _intent_first_at: dict[str, float] = {}
    _cache_lock = threading.Lock()

    # ------------------------------------------------------------------
    # 入口适配层
    # ------------------------------------------------------------------

    @classmethod
    def handle_card_action_trigger(cls, trigger: Any) -> dict[str, Any]:
        """
        处理 SDK 长连接送入的卡片回调对象（card.action.trigger）。

        实现过程：SDK 对象按属性取值转成统一字段后进入核心处理；
        任何异常都吞掉并返回空响应，绝不能向 SDK 事件循环抛异常导致断链。
        :param trigger: lark_oapi P2CardActionTrigger 事件对象
        :return: 回调响应 dict（{"toast": ...} 或空 dict）
        """
        try:
            event = getattr(trigger, "event", None)
            header = getattr(trigger, "header", None)
            operator = getattr(event, "operator", None)
            context = getattr(event, "context", None)
            action = getattr(event, "action", None)
            return cls.handle_card_action(
                operator_open_id=str(getattr(operator, "open_id", "") or ""),
                message_id=str(getattr(context, "open_message_id", "") or ""),
                chat_id=str(getattr(context, "open_chat_id", "") or ""),
                action_value=getattr(action, "value", None)
                if isinstance(getattr(action, "value", None), dict)
                else {},
                event_id=str(getattr(header, "event_id", "") or ""),
            )
        except Exception as exc:
            logger.exception(f"飞书卡片回调处理异常(忽略): error={exc}")
            return {}

    @classmethod
    def handle_card_action_payload(cls, payload: dict[str, Any]) -> dict[str, Any]:
        """
        处理 HTTP 卡片回调请求体（v2 回调 JSON 结构，已解密为明文）。

        实现过程：请求体 {"header": {"event_id": ...}, "event": {"operator": ...,
        "context": ..., "action": ...}} 转统一字段后进入核心处理。
        :param payload: 明文回调请求体 dict
        :return: 回调响应 dict（HTTP 控制器直接 JSON 返回给飞书）
        """
        try:
            header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
            event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
            operator = event.get("operator") if isinstance(event.get("operator"), dict) else {}
            context = event.get("context") if isinstance(event.get("context"), dict) else {}
            action = event.get("action") if isinstance(event.get("action"), dict) else {}
            return cls.handle_card_action(
                operator_open_id=str(operator.get("open_id") or ""),
                message_id=str(context.get("open_message_id") or ""),
                chat_id=str(context.get("open_chat_id") or ""),
                action_value=action.get("value") if isinstance(action.get("value"), dict) else {},
                event_id=str(header.get("event_id") or ""),
            )
        except Exception as exc:
            logger.exception(f"飞书卡片HTTP回调处理异常(忽略): error={exc}")
            return {}

    # ------------------------------------------------------------------
    # 核心处理
    # ------------------------------------------------------------------

    @classmethod
    def handle_card_action(
        cls,
        *,
        operator_open_id: str,
        message_id: str,
        chat_id: str,
        action_value: dict[str, Any],
        event_id: str,
    ) -> dict[str, Any]:
        """
        卡片回调核心处理：幂等 → 配置开关 → 群白名单 → 参数校验 → 两段确认 → 执行状态流转。

        :param operator_open_id: 点击人飞书 open_id
        :param message_id: 卡片消息 ID
        :param chat_id: 卡片所在群 chat_id
        :param action_value: 按钮 behaviors.callback.value 载荷
        :param event_id: 飞书事件 ID（幂等键；ws 通道由 SDK header 提供，HTTP 通道来自请求体 header）
        :return: 回调响应 dict；空 dict 表示无需反馈（幂等去重命中时）
        """
        # 1) 事件幂等：重复推送静默忽略（无 toast，避免刷屏）
        if event_id and not cls._mark_event_seen(event_id):
            logger.info(f"飞书卡片回调重复事件忽略: event_id={event_id}, messageId={message_id}")
            return {}

        action_type = str(action_value.get(CARD_ACTION_TYPE) or "").strip()
        if action_type not in SUPPORTED_CARD_ACTIONS:
            logger.info(
                f"飞书卡片回调收到未支持动作(忽略): action={action_type!r}, "
                f"messageId={message_id}, operator={operator_open_id}"
            )
            return {}

        # 2) 配置开关 + 群白名单（每次回调实时读库，配置变更即时生效）
        with SessionLocal() as db:
            sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_sync = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_sync.get("cardActionEnabled")):
            logger.info(
                f"飞书卡片回调被拒: 卡片快捷操作未启用, messageId={message_id}, operator={operator_open_id}"
            )
            return cls._toast("info", "卡片快捷操作未启用，请到平台操作")
        if not cls._is_chat_allowed(sync_config, chat_id):
            logger.warning(
                f"飞书卡片回调被拒: 群不在推送路由白名单, chat_id={chat_id}, "
                f"messageId={message_id}, operator={operator_open_id}"
            )
            return cls._toast("error", "当前群不在工单推送路由内，请到平台操作")

        # 3) 按动作类型分派：工单状态快捷操作 / 统计确认执行
        if action_type == "stats_execute":
            return cls._handle_stats_execute(action_value=action_value, chat_id=chat_id)

        # 工单状态快捷操作：按钮参数校验（ticketId 按规范是字符串化的 BIGINT，这里解析回整数）
        ticket_raw = str(action_value.get("ticketId") or "").strip()
        target_status = str(action_value.get("targetStatus") or "").strip()
        target_label = str(action_value.get("targetLabel") or "").strip() or target_status
        ticket_no = str(action_value.get("ticketNo") or "").strip()
        try:
            ticket_id = int(ticket_raw)
        except (TypeError, ValueError):
            logger.warning(
                f"飞书卡片回调被拒: ticketId 非法, ticketId={ticket_raw!r}, messageId={message_id}"
            )
            return cls._toast("error", "按钮参数异常（ticketId 非法），请到平台操作")
        if target_status not in SUPPORTED_TARGET_STATUSES:
            logger.warning(
                f"飞书卡片回调被拒: 目标状态非法, targetStatus={target_status!r}, messageId={message_id}"
            )
            return cls._toast("error", "不支持的目标状态，请到平台操作")
        if not operator_open_id:
            logger.warning(f"飞书卡片回调被拒: 缺少操作人 open_id, messageId={message_id}")
            return cls._toast("error", "无法识别操作人，请到平台操作")

        # 4) 两段式确认：首次点击只登记意图；窗口内重复点击同一目标才执行。
        # _consume_intent 返回 True 表示窗口内存在此前登记的意图（本次是确认点击，
        # 消费掉该意图）；False 表示本次是首次点击，登记后仅提示不执行。
        intent_key = f"{message_id}:{operator_open_id}:{ticket_id}:{target_status}"
        if not cls._consume_intent(intent_key):
            logger.info(
                f"飞书卡片快捷操作等待二次确认: ticket_id={ticket_id}, target={target_status}, "
                f"operator={operator_open_id}, messageId={message_id}"
            )
            return cls._toast("info", f"再次点击「{target_label}」以确认执行（{INTENT_TTL_SEC}秒内有效）")

        # 5) 执行状态流转（现成状态机校验 + 状态历史/事件记录）
        return cls._execute_status_change(
            ticket_id=ticket_id,
            ticket_no=ticket_no,
            target_status=target_status,
            target_label=target_label,
            operator_open_id=operator_open_id,
        )

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    @classmethod
    def _handle_stats_execute(cls, *, action_value: dict[str, Any], chat_id: str) -> dict[str, Any]:
        """
        处理统计确认卡片按钮（stats_execute）：确认 → 占坑并后台执行；取消 → 置终态。

        实现过程：
        - pendingId 校验 + 记录所在群与回调群一致性校验（防卡片被转发到其他群执行）；
        - 确认：DAO 乐观占坑 pending→confirmed（失败说明已过期/取消/并发已处理），
          占坑成功后启动后台守护线程执行（临时事件循环 + 桥接 NullPool 引擎），
          回调立即返回 toast，不阻塞 ws 线程；
        - 取消：pending→cancelled，无需后台执行。
        :return: 回调响应 dict（toast）
        """
        # 统计确认无需两段式：确认卡片本身就是确认步骤；事件幂等沿用全局判定
        pending_raw = str(action_value.get("pendingId") or "").strip()
        op = str(action_value.get("op") or "confirm").strip().lower()
        try:
            pending_id = int(pending_raw)
        except (TypeError, ValueError):
            logger.warning(f"飞书统计确认回调被拒: pendingId 非法, pendingId={pending_raw!r}")
            return cls._toast("error", "按钮参数异常（pendingId 非法）")
        from modules.ticket.dao.ticket_feishu_stats_pending_dao import TicketFeishuStatsPendingDao

        record = TicketFeishuStatsPendingDao.get_pending_sync(pending_id)
        if record is None:
            return cls._toast("error", "待确认统计记录不存在或已清理")
        if chat_id and record.chat_id and record.chat_id != chat_id:
            logger.warning(
                f"飞书统计确认回调被拒: 群不一致, record_chat={record.chat_id}, callback_chat={chat_id}"
            )
            return cls._toast("error", "该统计确认卡不在原话题群内，已拒绝执行")
        if op == "cancel":
            cancelled = TicketFeishuStatsPendingDao.cancel_pending_sync(pending_id)
            if cancelled is None or cancelled.status != "cancelled":
                return cls._toast("info", "该统计请求已不在待确认状态，无需取消")
            logger.info(f"飞书统计确认卡已取消: pending_id={pending_id}")
            return cls._toast("success", "已取消该统计请求")
        # 过期校验（DAO 占坑只判状态，过期时间在这里判）
        if record.expire_time and record.expire_time < datetime.now():
            TicketFeishuStatsPendingDao._mark_status_sync(SessionLocal, pending_id, "pending", "expired")
            return cls._toast("error", f"该统计请求已过期（有效期 {PENDING_EXPIRE_MINUTES} 分钟），请重新发起")
        confirmed = TicketFeishuStatsPendingDao.confirm_pending_sync(pending_id)
        if confirmed is None or confirmed.status != "confirmed":
            logger.info(f"飞书统计确认占坑失败(已被处理): pending_id={pending_id}")
            return cls._toast("info", "该统计请求已被处理，请勿重复确认")
        # 占坑成功 → 提交批量导数任务（同步线程经 run_coroutine_threadsafe 提交主循环，回调立即返回）
        try:
            task_result = TicketFeishuStatsExecuteService.submit_batch_export_sync(pending_id)
        except ValueError as exc:
            # 提交失败（校验不过/主循环未就绪）：状态回退 pending 允许重新点击确认
            TicketFeishuStatsPendingDao._mark_status_sync(SessionLocal, pending_id, "confirmed", "pending")
            logger.warning(f"飞书统计确认提交失败: pending_id={pending_id}, reason={exc}")
            return cls._toast("error", f"创建导数任务失败：{exc}")
        logger.info(
            f"飞书统计确认已受理: pending_id={pending_id}, task_id={task_result.get('taskId')}, "
            f"snippet={record.snippet_name}, source={record.source_code}, "
            f"operator={getattr(record, 'operator_open_id', '')}"
        )
        return cls._toast(
            "success",
            f"已确认，导数任务 #{task_result.get('taskId')} 已创建，"
            f"完成后自动发结果文件到本话题（超上限/失败也会回帖提示）",
        )

    @classmethod
    def _execute_status_change(
        cls,
        *,
        ticket_id: int,
        ticket_no: str,
        target_status: str,
        target_label: str,
        operator_open_id: str,
    ) -> dict[str, Any]:
        """
        执行工单状态流转并返回结果 toast。

        实现过程：
        - 构造合成操作人（user_id 置 None，operator_name 记 feishu:{open_id}，
          为后续 open_id → sys_user 映射回填保留原始标识）；
        - 复用 TicketService.change_ticket_status 现成状态机（含流转合法性、
          必须说明/解决方案校验），被拒绝时原因原样透出，不绕过校验；
        - 会话由本方法独立创建并提交（ws/HTTP 线程无请求级会话可用）。
        :return: 回调响应 dict（toast）
        """
        operator_name = f"feishu:{operator_open_id}"
        current_user = CurrentUserModel(
            permissions=[],
            roles=[],
            # UserInfoModel 开启了 camelCase 别名且未开 populate_by_name，
            # snake_case 入参会被静默忽略（user_name 变 None），必须用别名键。
            user=UserInfoModel(
                userName=operator_name,
                nickName=operator_name,
            ),
        )
        comment = f"飞书卡片快捷操作（操作人 {operator_name}）"
        try:
            with SessionLocal() as db:
                result = TicketService.change_ticket_status(
                    db,
                    ticket_id,
                    TicketStatusChangeModel(
                        to_status=target_status,
                        comment=comment,
                    ),
                    current_user,
                )
                db.commit()
        except Exception as exc:
            logger.exception(
                f"飞书卡片快捷操作执行异常: ticket_id={ticket_id}, target={target_status}, "
                f"operator={operator_name}, error={exc}"
            )
            return cls._toast("error", f"执行失败：{exc}")
        if not result.is_success:
            logger.info(
                f"飞书卡片快捷操作被状态机拒绝: ticket_id={ticket_id}, target={target_status}, "
                f"operator={operator_name}, reason={result.message}"
            )
            return cls._toast("error", f"未执行：{result.message}")
        logger.info(
            f"飞书卡片快捷操作成功: ticket_id={ticket_id}, ticket_no={ticket_no or '-'}, "
            f"target={target_status}, operator={operator_name}"
        )
        return cls._toast("success", f"工单 {ticket_no or ticket_id} 已{target_label}（来自飞书卡片操作）")

    @classmethod
    def _is_chat_allowed(cls, sync_config: dict[str, Any], chat_id: str) -> bool:
        """
        校验回调所在群是否在群推送配置的白名单内。

        实现过程：白名单 = groupPush.appChatIds + 所有优先级路由的 chatIds/appChatIds
        的并集；chat_id 为空或不在白名单均视为不允许。
        :param sync_config: 完整同步配置
        :param chat_id: 回调所在群
        :return: 是否允许
        """
        if not chat_id:
            return False
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        allowed: set[str] = set()
        for key in ("appChatIds", "chatIds"):
            value = group_config.get(key)
            if isinstance(value, list):
                allowed.update(str(item or "").strip() for item in value if str(item or "").strip())
        routes = group_config.get("priorityRoutes") if isinstance(group_config.get("priorityRoutes"), list) else []
        for route in routes:
            if not isinstance(route, dict):
                continue
            for key in ("chatIds", "appChatIds"):
                value = route.get(key)
                if isinstance(value, list):
                    allowed.update(str(item or "").strip() for item in value if str(item or "").strip())
        return chat_id in allowed

    @classmethod
    def _mark_event_seen(cls, event_id: str) -> bool:
        """
        登记事件 ID 并判断是否首次出现（幂等）。

        实现过程：带 TTL 的内存去重，登记时顺带清理过期项防膨胀；
        返回 False 表示该事件此前已处理过。
        :return: True=首次出现；False=重复事件
        """
        now = time.time()
        with cls._cache_lock:
            stale = [key for key, seen_at in cls._event_seen_at.items() if now - seen_at > EVENT_DEDUP_TTL_SEC]
            for key in stale:
                cls._event_seen_at.pop(key, None)
            if event_id in cls._event_seen_at:
                return False
            cls._event_seen_at[event_id] = now
            return True

    @classmethod
    def _consume_intent(cls, intent_key: str) -> bool:
        """
        消费两段确认意图，返回窗口内是否存在既有意图。

        实现过程：加锁段内先清理过期意图；命中未过期既有意图时移除该键并返回 True
        （本次视为确认点击，执行后意图失效）；未命中则登记当前时间并返回 False
        （本次为首次点击）。
        :return: True=存在未过期意图（确认点击）；False=首次点击
        """
        now = time.time()
        with cls._cache_lock:
            stale = [key for key, first_at in cls._intent_first_at.items() if now - first_at > INTENT_TTL_SEC]
            for key in stale:
                cls._intent_first_at.pop(key, None)
            if intent_key in cls._intent_first_at:
                cls._intent_first_at.pop(intent_key, None)
                return True
            cls._intent_first_at[intent_key] = now
            return False

    @classmethod
    def _toast(cls, toast_type: str, content: str) -> dict[str, Any]:
        """
        构造回调响应 toast（轻提示，不改动卡片内容）。
        :param toast_type: 提示类型（success/info/error）
        :param content: 提示文案
        :return: 回调响应 dict
        """
        return {"toast": {"type": toast_type, "content": content}}
