"""
ServiceNow sc_task 表单变量拉取子服务。

背景（2026-12-10 实测定案，详见 wiki/log.md 与 server/scripts/sn_pull_probe_report_20261210.md）：
- sc_task 的 description 表字段在很多目录类单据（如目录表单生成的任务）上本身就是空串，
  用户填写的真身在父单 RITM（sc_req_item）的表单变量里；
- Table API 的 variables 字段恒为空（display_value=all 也不返回），sc_item_option 表的
  parent/parent_scenario 过滤无效（返回全表混合数据），唯一可用链路是 mtom 中间表：
  sc_item_option_mtom(request_item=<RITM sys_id>) -> sc_item_option(sys_id IN ...) -> value；
- 题目文本表 item_option_new 受 ACL 限制（403/404），拿不到题目，只按 order 拼接变量值。

职责边界：只做 SN HTTP 查询与变量值文本拼装（无数据库、无业务状态机）；
调用方（TicketServiceNowPullService）负责把文本并入描述兜底链与 stepReason。
"""

from typing import Any

import httpx

from utils.log_util import logger


class TicketServiceNowVariableService:
    """
    ServiceNow sc_task 表单变量拉取服务（mtom 二段查询）。

    与主拉取服务共用同一个 GET 护栏语义：全部请求均为只读 GET。
    """

    # sc_task -> 父单 RITM 关联字段名（sc_task 表上的 dot-walk 引用）
    REQUEST_ITEM_FIELD = "request_item"
    # mtom 中间表：RITM 与变量值记录（sc_item_option）的关联表
    MTOM_TABLE = "sc_item_option_mtom"
    # 变量值记录表：value 为用户填写内容，order 为表单顺序
    OPTION_TABLE = "sc_item_option"
    # 单次拉取的最大变量条数防护（正常目录表单变量数为个位数到几十）
    MAX_VARIABLES = 100

    @classmethod
    def fetch_variables_text(
        cls,
        *,
        instance_url: str,
        request_headers: dict[str, str],
        task_sys_id: str,
        request_item_ref: Any = None,
        timeout_seconds: float = 10.0,
    ) -> str:
        """
        拉取 sc_task 父单 RITM 的表单变量并拼装为描述文本。

        二段查询：先取 mtom 关联（request_item=<RITM sys_id>），再按 sys_id IN 批量取
        sc_item_option.value；按 order 升序拼接非空值，每条一行。

        :param instance_url: SN 实例地址（如 https://xxx.service-now.com）。
        :param request_headers: 请求头（含凭证投影的 Authorization）。
        :param task_sys_id: sc_task 记录 sys_id。
        :param request_item_ref: 主拉取记录里的 request_item 字段原始值（dict/link/文本均可）；
            提供时省一次 SCTASK 详情回查，为空时用 task_sys_id 反查父单。
        :param timeout_seconds: 请求超时（秒）。
        :return: 拼装后的变量文本（空串表示无可用的变量内容）。
        """
        ritm_sys_id = cls._resolve_request_item_sys_id(
            instance_url=instance_url,
            request_headers=request_headers,
            task_sys_id=task_sys_id,
            request_item_ref=request_item_ref,
            timeout_seconds=timeout_seconds,
        )
        if not ritm_sys_id:
            return ""
        try:
            option_values = cls._fetch_option_values(
                instance_url=instance_url,
                request_headers=request_headers,
                ritm_sys_id=ritm_sys_id,
                timeout_seconds=timeout_seconds,
            )
        except Exception as exc:
            # 变量拉取失败不阻断工单入库，只记告警
            logger.warning(
                f"ServiceNow 表单变量拉取失败(不阻断入库): task_sys_id={task_sys_id}, "
                f"ritm_sys_id={ritm_sys_id}, error={exc}"
            )
            return ""
        # 按 order 升序拼接：order 可能同值（题目分组），用 (order, sys_id) 稳定排序
        option_values.sort(key=lambda item: (str(item.get("order") or ""), str(item.get("sys_id") or "")))
        lines = [
            str(item.get("value") or "").strip()
            for item in option_values
            if str(item.get("value") or "").strip()
        ]
        return "\n".join(lines).strip()

    @classmethod
    def _resolve_request_item_sys_id(
        cls,
        *,
        instance_url: str,
        request_headers: dict[str, str],
        task_sys_id: str,
        request_item_ref: Any,
        timeout_seconds: float,
    ) -> str:
        """
        从主拉取记录的 request_item 引用解析父单 RITM sys_id；解析不了时按 SCTASK 反查一次。

        :return: RITM sys_id，解析失败返回空串。
        """
        # 1. 主拉取记录已带引用（display_value 模式下是 {display_value, link} dict），
        #    link 形如 https://<instance>/api/now/table/sc_req_item/<sys_id>
        link = ""
        if isinstance(request_item_ref, dict):
            link = str(request_item_ref.get("link") or "").strip()
        elif isinstance(request_item_ref, str):
            link = request_item_ref.strip()
        if "/api/now/table/" in link and link.rstrip("/").split("/")[-1]:
            return link.rstrip("/").split("/")[-1]
        if not task_sys_id:
            return ""
        # 2. 反查 SCTASK 详情拿 request_item link（display_value=false 模式 link 更稳定）
        try:
            response = httpx.get(
                f"{instance_url}/api/now/table/sc_task/{task_sys_id}",
                params={"sysparm_display_value": "false", "sysparm_fields": "request_item"},
                headers=request_headers,
                timeout=httpx.Timeout(timeout_seconds, read=30.0),
            )
            if response.status_code != 200:
                logger.warning(
                    f"ServiceNow SCTASK 父单引用查询失败(不阻断入库): "
                    f"task_sys_id={task_sys_id}, status={response.status_code}"
                )
                return ""
            record = (response.json() or {}).get("result") or {}
            ref = record.get("request_item")
            if isinstance(ref, dict):
                link = str(ref.get("link") or ref.get("value") or "").strip()
            else:
                link = str(ref or "").strip()
            if "/api/now/table/" in link and link.rstrip("/").split("/")[-1]:
                return link.rstrip("/").split("/")[-1]
            return link if cls._looks_like_sys_id(link) else ""
        except Exception as exc:
            logger.warning(
                f"ServiceNow SCTASK 父单引用查询异常(不阻断入库): task_sys_id={task_sys_id}, error={exc}"
            )
            return ""

    @classmethod
    def _fetch_option_values(
        cls,
        *,
        instance_url: str,
        request_headers: dict[str, str],
        ritm_sys_id: str,
        timeout_seconds: float,
    ) -> list[dict[str, Any]]:
        """
        按 RITM sys_id 二段拉取变量值记录列表。

        :return: [{sys_id, order, value}]（可能为空列表）。
        """
        # 一段：mtom 关联表按 request_item=<RITM sys_id> 过滤
        mtom_response = httpx.get(
            f"{instance_url}/api/now/table/{cls.MTOM_TABLE}",
            params={
                "sysparm_query": f"request_item={ritm_sys_id}",
                "sysparm_limit": cls.MAX_VARIABLES,
                "sysparm_offset": 0,
                "sysparm_fields": "sc_item_option",
                "sysparm_display_value": "false",
            },
            headers=request_headers,
            timeout=httpx.Timeout(timeout_seconds, read=30.0),
        )
        if mtom_response.status_code != 200:
            raise RuntimeError(
                f"mtom 查询失败: status={mtom_response.status_code}, body={mtom_response.text[:200]}"
            )
        mtom_records = (mtom_response.json() or {}).get("result") or []
        option_ids: list[str] = []
        for row in mtom_records:
            ref = row.get("sc_item_option")
            if isinstance(ref, dict):
                ref_value = str(ref.get("link") or ref.get("value") or "").strip()
            else:
                ref_value = str(ref or "").strip()
            option_id = ref_value.rstrip("/").split("/")[-1] if ref_value else ""
            if option_id and option_id not in option_ids:
                option_ids.append(option_id)
        if not option_ids:
            return []
        # 二段：变量值记录表按 sys_id IN 批量取 value/order（题目表 item_option_new 受 ACL 限制不查）
        ids_query = ",".join(option_ids[: cls.MAX_VARIABLES])
        option_response = httpx.get(
            f"{instance_url}/api/now/table/{cls.OPTION_TABLE}",
            params={
                "sysparm_query": f"sys_idIN{ids_query}",
                "sysparm_limit": cls.MAX_VARIABLES,
                "sysparm_offset": 0,
                "sysparm_fields": "sys_id,value,order",
                "sysparm_display_value": "false",
            },
            headers=request_headers,
            timeout=httpx.Timeout(timeout_seconds, read=30.0),
        )
        if option_response.status_code != 200:
            raise RuntimeError(
                f"变量值查询失败: status={option_response.status_code}, body={option_response.text[:200]}"
            )
        records = (option_response.json() or {}).get("result") or []
        return [
            {
                "sys_id": str(item.get("sys_id") or "").strip(),
                "order": str(item.get("order") or "").strip(),
                "value": str(item.get("value") or "").strip(),
            }
            for item in records
            if isinstance(item, dict)
        ]

    @classmethod
    def _looks_like_sys_id(cls, value: str) -> bool:
        """判断文本是否像 SN 32 位 sys_id（防把显示名误当 sys_id）。"""
        text = str(value or "").strip()
        return len(text) == 32 and all(char in "0123456789abcdefABCDEF" for char in text)
