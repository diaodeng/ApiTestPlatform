"""飞书交互卡片共享的群授权判断。"""

from typing import Any


def is_chat_allowed(sync_config: dict[str, Any], chat_id: str) -> bool:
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
