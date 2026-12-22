"""
工单 SG 提取开放工单列表抓取服务（sgPull 列表，增量窗口口径）。

该服务只负责从 OTRS/Znuny 前端抓取待同步工单清单：
- 主查询：AgentTicketSearch CSV + 更新时间窗增量（ChangeTimeSearchType=TimePoint，
  TicketChangeTimePoint = windowMinutes × windowOverlapMultiplier，等价 SN
  sys_updated_on 增量口径）——所有状态进窗（含 Closed/Resolved，关闭事件不丢失）；
- 全量补数：disableTimeWindow=true 时去掉时间条件（一次 CSV 返回全量，注意单轮限量）；
- 状态过滤：searchStates 非空时按状态过滤（如只拉 Closed）。

逻辑与原 sg 工单提取脚本的 CSV 搜索段同源；每轮只拉窗口内变更单，
重复拉到的由编排层快照哈希去重。
"""

from typing import Any
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from utils.log_util import logger


class SgOtrsOpenTicketEntry:
    """
    开放工单列表条目（CSV 搜索口径）。

    ticket_no 为 OTRS 显示工单号（零填充，如 00007955）；CSV 结果不含内部
    TicketID，详情提取按显示号-1 推算兜底（OTRS 显示号与内部 ID 差 1，
    原脚本同款且长期验证可用）。
    """

    def __init__(self, ticket_no: str, state: str = ""):
        self.ticket_no = ticket_no
        self.state = state


class SgOtrsOpenPullResult:
    """
    工单清单抓取结果。

    entries 为工单条目列表；search_count 为 CSV 返回的原始条数
    （供观察窗口命中量与限量截断）。
    """

    def __init__(self, entries: list[SgOtrsOpenTicketEntry], search_count: int):
        self.entries = entries
        self.search_count = search_count


class TicketSgOtrsOpenPullService:
    """
    工单 SG 提取列表抓取服务（增量窗口口径）。

    fetch_tickets_by_search 为主入口；响应掉登录时由编排层统一重登后重试整轮。
    """

    @classmethod
    def _is_valid_search_response(cls, response: httpx.Response) -> bool:
        """
        判断搜索响应是否有效（未掉登录）。

        实现过程：HTTP 200 + 响应不含 session invalid + 页面标题不是登录页
        （CSV 与 HTML 两种形态都覆盖，原脚本 is_valid_ticket_response 同款口径）。

        :param response: 抓取响应。
        :return: 响应是否有效。
        """
        if response.status_code != 200:
            return False
        text_lower = response.text.lower()
        if "session invalid" in text_lower:
            return False
        soup = BeautifulSoup(response.text[:5000], "html.parser")
        if soup.title and "login" in soup.title.get_text(strip=True).lower():
            return False
        return True

    @classmethod
    def _build_search_payload(cls, pull_config: dict[str, Any]) -> list[tuple[str, str]]:
        """
        构建工单搜索 CSV 请求表单参数。

        实现过程：
        1. 基础参数：AgentTicketSearch/Subaction=Search/ResultForm=CSV/按 Age 倒序；
        2. 时间窗：disableTimeWindow=false 时加 ChangeTimeSearchType=TimePoint 及相对分钟窗口，按工单变更时间筛选；
        3. 状态过滤：searchStates 非空时按 States 多值键逐个追加（空=全部状态进窗）；
        4. 队列白名单：searchQueues 非空时按 Queues 多值键逐个追加（空=全部队列进窗，
           正向白名单语义；OTRS 的 !队列名 负向语法实测返回 0 行不可用）。

        :param pull_config: 归一化后的 sgPull 配置。
        :return: 表单键值对列表（States/Queues 多值用重复键表达）。
        """
        payload: list[tuple[str, str]] = [
            ("Action", "AgentTicketSearch"),
            ("Subaction", "Search"),
            ("ResultForm", "CSV"),
            ("SortBy", "Age"),
            ("OrderBy", "Down"),
        ]
        if not bool(pull_config.get("disableTimeWindow")):
            window_minutes = int(pull_config.get("windowMinutes") or 30)
            multiplier = int(pull_config.get("windowOverlapMultiplier") or 3)
            # AgentTicketSearch 使用变更时间相对窗口；旧 TicketTimeNewerDate 参数会被忽略。
            payload.extend([
                ("ChangeTimeSearchType", "TimePoint"),
                ("TicketChangeTimePoint", str(window_minutes * multiplier)),
                ("TicketChangeTimePointFormat", "minute"),
                ("TicketChangeTimePointStart", "Last"),
            ])
        payload.extend(("States", str(state)) for state in pull_config.get("searchStates") or [])
        # 队列白名单多值键：与 States 同编码（重复键），urlencoded 后 OTRS 逐值 AND 过滤
        payload.extend(("Queues", str(queue)) for queue in pull_config.get("searchQueues") or [])
        return payload

    @classmethod
    def state_by_number(
        cls,
        client: httpx.Client,
        cookie: str,
        host: str,
        ticket_no: str,
        search_queues: list[str] | None = None,
    ) -> str | None:
        """
        按号精确查当前账号可见性，无时间或状态限制；队列白名单同主链路前提。

        实现过程：无窗全量搜索 + TicketNumber 精确匹配；searchQueues 非空时
        同步追加 Queues 键，被过滤队列的工单按号也查不到（与 CSV 清单同一
        数据来源前提，防止 tracking 旧单按号反查绕过队列过滤）。

        :param client: HTTP 客户端。
        :param cookie: OTRS 会话 cookie。
        :param host: OTRS 域名。
        :param ticket_no: 显示工单号（零填充）。
        :param search_queues: 队列白名单（空/None=不过滤，保持旧行为）。
        :return: 状态文本；工单不可见返回 None。
        """
        body = cls._build_search_payload({"disableTimeWindow": True, "searchQueues": search_queues or []})
        body.append(("TicketNumber", ticket_no))
        response = client.post(
            f"https://{host}/otrs/index.pl", content=urlencode(body),
            headers={"Content-Type": "application/x-www-form-urlencoded", "X-Requested-With": "XMLHttpRequest"},
            cookies=TicketSgOtrsSessionService.build_request_cookies(cookie),
        )
        if not cls._is_valid_search_response(response):
            raise RuntimeError("SG 按号查询认证或请求异常")
        rows = cls._parse_ticket_csv(response.text)
        if rows is None or (not rows and len(response.text.strip().splitlines()) != 1):
            raise RuntimeError("SG 按号查询返回非法 CSV")
        if not rows:
            return None
        if len(rows) != 1 or rows[0]["ticket_no"].lstrip("0") != ticket_no.lstrip("0"):
            raise RuntimeError("SG 按号查询返回重复或非目标工单")
        # 空字符串表示可见但 CSV 缺状态，仍需读取并校验详情。
        return str(rows[0].get("state") or "").strip()

    @classmethod
    def fetch_tickets_by_search(
        cls,
        cookie: str,
        *,
        pull_config: dict[str, Any],
    ) -> SgOtrsOpenPullResult:
        """
        按增量窗口抓取待同步工单清单（CSV 一次返回全部结果）。

        实现过程：构建搜索参数（时间窗/状态过滤）→ 一次请求拿全量 CSV → 解析
        工单号 → 按显示号去重（保序）。响应掉登录时由编排层统一重登后重试。

        :param cookie: OTRS 会话 cookie。
        :param pull_config: 归一化后的 sgPull 配置。
        :return: 工单清单抓取结果。
        :raises RuntimeError: 搜索响应失效（掉登录/结构变化）。
        """
        host = str(pull_config.get("host") or "").strip()
        timeout_sec = int(pull_config.get("timeoutSec") or 30)
        # httpx 0.27 的 data=[tuple] 多值键编码有缺陷（body 混入 tuple 触发 h11 TypeError），
        # 手动 urlencode 后以 raw content 发送（ States 多值重复键原样保留）
        search_body = urlencode(cls._build_search_payload(pull_config))
        response = httpx.post(
            f"https://{host}/otrs/index.pl",
            content=search_body,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            cookies=TicketSgOtrsSessionService.build_request_cookies(cookie),
            # 全量补数（关时间窗）时 CSV 一次返回上万行，读超时放大到 120s（连接超时仍走配置）
            timeout=httpx.Timeout(timeout_sec, read=max(120, timeout_sec * 4)),
        )
        if not cls._is_valid_search_response(response):
            raise RuntimeError("SG 工单搜索响应失效（掉登录或页面结构变化）")
        rows = cls._parse_ticket_csv(response.text)
        if rows is None:
            raise RuntimeError("SG 工单搜索未返回 CSV（命中登录页或服务端异常）")
        entries: list[SgOtrsOpenTicketEntry] = []
        seen: set[str] = set()
        for row in rows:
            ticket_no = (row.get("ticket_no") or "").strip()
            if not ticket_no or ticket_no in seen:
                continue
            seen.add(ticket_no)
            entries.append(SgOtrsOpenTicketEntry(ticket_no, row.get("state") or ""))
        window_desc = (
            f"时间窗={int(pull_config.get('windowMinutes') or 30)}min"
            f"×{int(pull_config.get('windowOverlapMultiplier') or 3)}"
            if not bool(pull_config.get("disableTimeWindow"))
            else "全量（无时间窗）"
        )
        states_desc = ",".join(pull_config.get("searchStates") or []) or "全部状态"
        queues_desc = ",".join(pull_config.get("searchQueues") or []) or "全部队列"
        logger.info(
            f"SG 拉取搜索完成: {window_desc}, 状态={states_desc}, 队列={queues_desc}, "
            f"csv_rows={len(rows)}, 去重后={len(entries)}"
        )
        return SgOtrsOpenPullResult(entries=entries, search_count=len(rows))

    @classmethod
    def _parse_ticket_csv(cls, body: str | None) -> list[dict[str, str]] | None:
        """
        解析 Znuny 工单搜索 CSV 结果。

        实现过程：先嗅探是否为 HTML（登录页/错误页返回 None），再按表头定位
        工单号列（兼容分号/逗号分隔），逐行提取 ticket_no。

        :param body: 响应文本。
        :return: 工单条目列表；非 CSV 响应返回 None。
        """
        import csv
        import io
        import re

        if body is None:
            return None
        text = str(body).lstrip("\ufeff")
        sample = text.lstrip()[:500].lower()
        if not sample:
            return None
        if (
            sample.startswith("<!doctype")
            or sample.startswith("<html")
            or "<title" in sample
            or "<table" in sample
        ):
            return None

        header_line = text.splitlines()[0]
        delimiter = ";" if ";" in header_line else ","
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        except csv.Error:
            return None
        if not rows:
            return None

        ticket_index = None
        state_index = None
        for index, name in enumerate(rows[0]):
            key = re.sub(r"[^a-z0-9]", "", name.strip().lower())
            if key in {"ticketnumber", "ticketno"}:
                ticket_index = index
            if key in {"state", "ticketstate", "status", "ticketstatus"}:
                state_index = index
        if ticket_index is None:
            return None

        entries = []
        for row in rows[1:]:
            if ticket_index >= len(row):
                continue
            ticket_no = row[ticket_index].strip().strip('"')
            if ticket_no:
                entry = {"ticket_no": ticket_no}
                if state_index is not None and state_index < len(row):
                    entry["state"] = row[state_index].strip()
                entries.append(entry)
        return entries
