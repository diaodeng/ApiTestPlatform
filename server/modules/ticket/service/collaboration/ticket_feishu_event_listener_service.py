import threading
import time
from typing import Any

from config.database import SessionLocal
from modules.ticket.service.collaboration.ticket_feishu_card_action_service import (
    TicketFeishuCardActionService,
)
from modules.ticket.service.collaboration.ticket_feishu_event_dispatch_service import (
    TicketFeishuEventDispatchService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketFeishuEventListenerService:
    """
    飞书官方 SDK 长连接事件监听服务，用于在无公网回调地址时接收工单群消息。

    2026-10-12 加固改造：
    - SDK 回调只做"转事件体 + 入队"两步纯内存操作（详见派发服务），业务处理全部
      移到派发事件循环异步执行，不再阻塞 SDK 事件循环导致心跳超时断链；
    - 注册 on_reconnecting / on_reconnected 观察钩子，重连生命周期落日志；
    - 新增看门狗守护线程：检测监听线程死亡（SDK 重连耗尽或凭证失效会直接退出）
      与派发消费协程死亡，任一失活则自动拉起，解决旧实现"线程静默死亡后消息
      全部丢失直到进程重启"的问题。
    """

    _thread: threading.Thread | None = None
    _client: Any = None
    _running = False
    _stop_requested = False
    _lock = threading.Lock()
    _watchdog: threading.Thread | None = None
    _watchdog_started = False
    _last_alive_log_at: float = 0.0

    # 看门狗巡检间隔（秒）；最后收消息时间超过该间隔的 6 倍时输出告警日志
    WATCHDOG_INTERVAL_SEC = 60

    @classmethod
    def _handle_message_event(cls, event: Any) -> None:
        """
        处理长连接收到的飞书消息事件：只入队，不做任何 DB/网络操作。
        :param event: lark_oapi 长连接回调事件对象
        :return: 无返回值
        """
        TicketFeishuEventDispatchService.enqueue_sdk_event(event)

    @classmethod
    def _handle_reaction_event(cls, event: Any) -> None:
        """
        处理长连接收到的表情回复（reaction）事件：仅记日志，不参与业务。

        实现过程：
        - 飞书开放平台侧订阅了 im.message.reaction.created_v1 事件后，SDK 收到该事件
          时若未注册处理器会刷 "processor not found" 错误日志（2026-10-13 生产实锤）；
        - 当前业务不消费表情回复，注册空处理器只为消除报错噪音并保留观测线索；
        - 若未来需要基于表情回复做业务（如表情确认），在此处接入派发队列即可。
        :param event: lark_oapi 长连接回调事件对象（P2ImMessageReactionCreatedV1）
        :return: 无返回值
        """
        try:
            event_data = getattr(event, "event", None)
            message_id = str(getattr(event_data, "message_id", "") or "")
            # 事件 Data 层为平铺结构：reaction_type 是 Emoji(emoji_type)，
            # user_id 是 UserId(open_id/union_id/user_id)，operator_type 标识操作者类型
            emoji = str(getattr(getattr(event_data, "reaction_type", None), "emoji_type", "") or "")
            user = getattr(event_data, "user_id", None)
            operator_id = str(getattr(user, "open_id", "") or "")
            operator_type = str(getattr(event_data, "operator_type", "") or "")
            logger.debug(
                f"飞书表情回复事件(仅记录不处理): messageId={message_id}, "
                f"emoji={emoji}, operator={operator_id}({operator_type})"
            )
        except Exception as exc:
            # 观测性日志失败不影响 SDK 事件循环，不能向回调抛异常
            logger.debug(f"飞书表情回复事件解析失败(忽略): error={exc}")

    @classmethod
    def _handle_message_read_event(cls, event: Any) -> None:
        """
        处理长连接收到的消息已读回执（message read）事件：仅记日志，不参与业务。

        实现过程：
        - 飞书侧订阅了 im.message.message_read_v1 事件后，SDK 收到该事件时若未注册
          处理器会刷 "processor not found" 错误日志（2026-10-16 生产实锤，与表情回复
          事件同类问题）；
        - 已读回执与消息评论同步无关（只表示群里有人读过了某条消息），当前业务不消费，
          注册空处理器只为消除报错噪音并保留观测线索；
        :param event: lark_oapi 长连接回调事件对象（P2ImMessageMessageReadV1，
                      event.reader 为阅读人信息，event.message_id_list 为已读消息 ID 列表）
        :return: 无返回值
        """
        try:
            event_data = getattr(event, "event", None)
            message_id_list = list(getattr(event_data, "message_id_list", None) or [])
            reader = getattr(event_data, "reader", None)
            reader_user = getattr(reader, "reader_id", None)
            reader_id = str(getattr(reader_user, "open_id", "") or "")
            read_time = str(getattr(reader, "read_time", "") or "")
            logger.debug(
                f"飞书消息已读回执事件(仅记录不处理): reader={reader_id}, "
                f"readTime={read_time}, messageCount={len(message_id_list)}"
            )
        except Exception as exc:
            # 观测性日志失败不影响 SDK 事件循环，不能向回调抛异常
            logger.debug(f"飞书消息已读回执事件解析失败(忽略): error={exc}")

    @classmethod
    def _run_ws_client(
        cls,
        *,
        app_id: str,
        app_secret: str,
        encrypt_key: str,
        verification_token: str,
    ) -> None:
        """
        在线程内启动飞书 SDK 长连接客户端。
        :param app_id: 飞书应用 app_id
        :param app_secret: 飞书应用 app_secret
        :param encrypt_key: 事件加密密钥，未配置时为空
        :param verification_token: 事件校验 token，未配置时为空
        :return: 无返回值
        """
        try:
            import lark_oapi as lark

            event_handler = (
                lark.EventDispatcherHandler.builder(encrypt_key, verification_token)
                .register_p2_im_message_receive_v1(cls._handle_message_event)
                .register_p2_im_message_reaction_created_v1(cls._handle_reaction_event)
                .register_p2_im_message_message_read_v1(cls._handle_message_read_event)
                # 卡片按钮回调（card.action.trigger）：与消息事件共用长连接通道，
                # 处理器内部自行做开关/白名单/幂等校验，异常已收敛不向 SDK 循环抛出。
                .register_p2_card_action_trigger(TicketFeishuCardActionService.handle_card_action_trigger)
                .build()
            )
            client = lark.ws.Client(
                app_id,
                app_secret,
                event_handler=event_handler,
                log_level=lark.LogLevel.INFO,
            )
            # 重连生命周期钩子：断链可发现、恢复可确认，替代旧实现的静默重连
            client.on_reconnecting = cls._on_reconnecting
            client.on_reconnected = cls._on_reconnected
            with cls._lock:
                cls._client = client
            logger.info(
                "飞书长连接监听启动中: event=im.message.receive_v1, "
                "im.message.reaction.created_v1(仅记录), im.message.message_read_v1(仅记录), "
                "card.action.trigger(卡片快捷操作)"
            )
            client.start()
        except Exception as exc:
            logger.exception(f"飞书长连接监听异常退出（看门狗将自动拉起）: error={exc}")
        finally:
            with cls._lock:
                cls._running = False
                cls._client = None

    @classmethod
    def _on_reconnecting(cls) -> None:
        """SDK 断线开始重连时输出告警日志，便于对账时间窗定位。"""
        logger.warning(
            f"飞书长连接断线开始重连: dispatch_health={TicketFeishuEventDispatchService.health_snapshot()}"
        )

    @classmethod
    def _on_reconnected(cls) -> None:
        """SDK 重连成功后输出恢复日志。"""
        logger.info("飞书长连接重连成功，恢复事件接收")

    @classmethod
    def _is_listener_alive(cls) -> bool:
        """
        判断监听线程是否存活。
        :return: 线程存在、未退出且运行标记为 True 时返回 True
        """
        thread = cls._thread
        return bool(
            thread is not None
            and thread.is_alive()
            and cls._running
        )

    @classmethod
    def _watchdog_loop(cls) -> None:
        """
        看门狗循环：定期检查监听线程与派发消费协程健康度，失活自动拉起。

        实现过程：
        1. 监听线程死亡（SDK start() 抛出退出）→ 重新调用 start_from_config 拉起；
        2. 派发消费协程死亡 → 重新 start_consumer 拉起；
        3. 长时间没收到任何事件时输出告警（可能是静默断链，供人工对账时间窗参考），
           不主动重置连接（SDK 未提供显式断开接口，粗暴重建易造成事件分流）。
        """
        while True:
            time.sleep(cls.WATCHDOG_INTERVAL_SEC)
            try:
                if not cls._is_listener_alive():
                    # 按停止标记区分"主动停止"与"异常死亡"：主动停止不拉起
                    if cls._stop_requested:
                        continue
                    logger.warning(
                        "看门狗检测到飞书长连接监听线程失活，尝试自动拉起: "
                        f"health={TicketFeishuEventDispatchService.health_snapshot()}"
                    )
                    cls.start_from_config()
                elif not TicketFeishuEventDispatchService.is_alive():
                    logger.warning("看门狗检测到飞书事件派发协程失活，尝试自动拉起")
                    TicketFeishuEventDispatchService.start_consumer()
                else:
                    cls._log_health_if_quiet()
            except Exception as exc:
                logger.exception(f"飞书长连接看门狗巡检异常: error={exc}")

    @classmethod
    def _log_health_if_quiet(cls) -> None:
        """
        长时间未收到事件时输出健康快照告警。

        实现过程：以最后入队时间（即最后收到 SDK 事件的时间）为基准，超过
        6 倍巡检间隔未收到任何事件则打告警；每小时最多重复一次，避免刷屏。
        """
        now = time.time()
        last_event_at = TicketFeishuEventDispatchService._last_event_at
        if last_event_at and now - last_event_at > cls.WATCHDOG_INTERVAL_SEC * 6:
            if now - cls._last_alive_log_at >= 3600:
                cls._last_alive_log_at = now
                logger.warning(
                    "飞书长连接长时间未收到任何消息事件（连接可能静默断链或群内确实无消息，"
                    f"请结合对账任务确认）: health={TicketFeishuEventDispatchService.health_snapshot()}"
                )

    @classmethod
    def start_from_config(cls) -> dict[str, Any]:
        """
        从工单同步配置读取长连接开关并启动监听。
        :return: 启动结果摘要
        """
        with cls._lock:
            if cls._running:
                return {"skipped": True, "reason": "already_running"}

        with SessionLocal() as db:
            sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_config.get("enabled")) or not bool(message_config.get("feishuWsEnabled")):
            logger.info("飞书长连接监听未启动: 评论同步或长连接开关未启用")
            return {"skipped": True, "reason": "disabled"}

        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})
        if not app_id or not app_secret:
            logger.warning("飞书长连接监听未启动: 缺少 appId 或 appSecret")
            return {"skipped": True, "reason": "missing_feishu_app_config"}

        encrypt_key = str(message_config.get("feishuWsEncryptKey") or "").strip()
        verification_token = str(message_config.get("feishuWsVerificationToken") or "").strip()
        with cls._lock:
            if cls._running:
                return {"skipped": True, "reason": "already_running"}
            cls._running = True
            cls._stop_requested = False
            cls._thread = threading.Thread(
                target=cls._run_ws_client,
                kwargs={
                    "app_id": app_id,
                    "app_secret": app_secret,
                    "encrypt_key": encrypt_key,
                    "verification_token": verification_token,
                },
                name="ticket-feishu-event-listener",
                daemon=True,
            )
            cls._thread.start()
        # 派发服务必须先于监听启动，避免 early 事件被丢弃
        TicketFeishuEventDispatchService.start_consumer()
        cls._ensure_watchdog()
        return {"skipped": False, "event": "im.message.receive_v1"}

    @classmethod
    def _ensure_watchdog(cls) -> None:
        """
        启动看门狗守护线程（幂等，只在首次调用时创建）。
        """
        with cls._lock:
            if cls._watchdog_started:
                return
            cls._watchdog_started = True
            cls._stop_requested = False
        cls._watchdog = threading.Thread(
            target=cls._watchdog_loop,
            name="ticket-feishu-event-watchdog",
            daemon=True,
        )
        cls._watchdog.start()
        logger.info(f"飞书长连接看门狗已启动: interval={cls.WATCHDOG_INTERVAL_SEC}s")

    @classmethod
    def stop(cls) -> dict[str, Any]:
        """
        标记停止飞书长连接监听。
        :return: 停止结果摘要
        """
        with cls._lock:
            was_running = cls._running
            cls._running = False
            cls._stop_requested = True
        if was_running:
            logger.info("飞书长连接监听已标记停止: 当前 SDK 未提供显式 stop 接口，连接将在进程退出时释放")
        return {"skipped": not was_running}
