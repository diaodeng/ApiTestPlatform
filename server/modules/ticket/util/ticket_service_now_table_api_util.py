"""ServiceNow Table API 通用只读 GET 查询工具（无状态，无数据库/配置副作用）。

背景：SN 拉取服务、评论同步段、附件同步段都要调 Table API；方法原本挂在
TicketServiceNowPullService 上，附件同步子服务复用时与拉取服务形成循环导入
（拉取服务挂载附件段 → 附件段引用拉取服务的查询方法），按依赖方向原则下沉
到 util 层供两边共用。只读护栏：仅允许 GET，任何改动此处都保持该语义。
"""
from typing import Any

import httpx


class ServiceNowTableApiUtil:
    """ServiceNow Table API 只读 GET 查询（工单/评论字段/附件元数据共用）。"""

    @classmethod
    def request_list(
        cls,
        *,
        instance_url: str,
        table: str,
        query: str,
        page_size: int,
        offset: int,
        headers: dict[str, str],
        fields: str,
        display_value: bool | str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """
        Table API 通用只读 GET 查询。

        实现过程：
        1. GET /api/now/table/{table}，标准 sysparm_* 参数；
           固定带 sysparm_suppress_pagination_header=true：本方法自行按 offset
           翻页（has_more 由返回条数近似判断），不消费 SN 的分页 Link 头；
           关闭分页头可避免超长查询触发 SN "Pagination not supported" 400
           （SN 构建分页头时要求完整 URL+offset 不超长度上限）；
        2. 401/403/非 200 抛专用异常（认证/权限/网络语义分离，调用方分别处理）；
        3. 响应 result 非列表抛结构异常；has_more = 返回条数 >= page_size（近似判页）。

        :param instance_url: 实例地址（如 https://dfiretailgroup.service-now.com）。
        :param table: 表名（incident/sc_task/sys_attachment 等）。
        :param query: 编码查询。
        :param page_size: 单页条数。
        :param offset: 分页偏移。
        :param headers: 请求头（含 Authorization）。
        :param fields: sysparm_fields 字段白名单。
        :param display_value: 是否返回显示文本。
        :return: (记录列表, 是否还有下一页)。
        :raises PermissionError: 401 认证失败 / 403 无表读权限。
        :raises RuntimeError: 其他非 200 或响应结构异常。
        """
        url = f"{instance_url}/api/now/table/{table}"
        params = {
            "sysparm_query": query,
            "sysparm_limit": page_size,
            "sysparm_offset": offset,
            "sysparm_fields": fields,
            # 关闭 SN 分页 Link 头：分页由调用方 offset 自管，超长查询不再触发
            # "Pagination not supported" 400（官方对该错误的指定解法）
            "sysparm_suppress_pagination_header": "true",
            "sysparm_display_value": (
                str(display_value).lower()
                if isinstance(display_value, str)
                else ("true" if display_value else "false")
            ),
        }
        response = httpx.get(
            url,
            params=params,
            headers=headers,
            timeout=httpx.Timeout(10.0, read=60.0),
        )
        if response.status_code == 401:
            raise PermissionError(f"ServiceNow 认证失败(401)，请检查凭证绑定账密: url={url}")
        if response.status_code == 403:
            raise PermissionError(f"ServiceNow 无表读权限(403): table={table}")
        if response.status_code != 200:
            raise RuntimeError(
                f"ServiceNow 拉取失败: table={table}, status={response.status_code}, body={response.text[:300]}"
            )
        data = response.json()
        records = data.get("result") if isinstance(data, dict) else None
        if not isinstance(records, list):
            raise RuntimeError(f"ServiceNow 响应结构异常: table={table}, body={response.text[:300]}")
        has_more = len(records) >= page_size
        return records, has_more
