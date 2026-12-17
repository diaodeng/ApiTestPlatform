"""将兼容的多维表格 app 标识解析为素材上传所需的规范 token。"""
from urllib.parse import quote

import httpx


class TicketBitableParentService:
    """多维表格素材父节点解析服务，不承担记录查询或写入。"""

    @classmethod
    def resolve_parent_node(cls, app_token: str, tenant_access_token: str, base_url: str) -> str:
        """通过多维表格信息接口解析规范 app_token，禁止失败时回退兼容别名。

        实现过程：GET /bitable/v1/apps/{app_token}；旧兼容标识可能可访问
        v1 records，但上传素材时 parent_node 必须使用 data.app.app_token 返回值。

        :param app_token: 当前回写配置的多维表格 appToken（可能是兼容别名）。
        :param tenant_access_token: 租户访问令牌。
        :param base_url: 飞书开放平台 API 基址。
        :return: 素材接口所需的规范 app_token。
        :raises RuntimeError: 查询失败、接口报错或响应缺少规范 token。
        """
        normalized_app_token = str(app_token or "").strip()
        token = str(tenant_access_token or "").strip()
        if not normalized_app_token or not token:
            raise RuntimeError("多维表格 appToken 或租户令牌缺失，无法解析素材上传父节点")
        url = f"{str(base_url or '').rstrip('/')}/bitable/v1/apps/{quote(normalized_app_token, safe='')}"
        try:
            response = httpx.get(
                url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=httpx.Timeout(30.0, connect=10.0),
            )
        except Exception as exc:
            raise RuntimeError(f"多维表格素材父节点查询请求异常: {exc}") from exc
        if response.status_code != 200:
            raise RuntimeError(
                f"多维表格素材父节点查询失败: http={response.status_code}, body={response.text[:300]}"
            )
        try:
            data = response.json()
        except Exception as exc:
            raise RuntimeError(f"多维表格素材父节点响应解析失败: {response.text[:300]}") from exc
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(
                f"多维表格素材父节点查询失败: code={data.get('code')}, msg={data.get('msg')}"
            )
        app = (data.get("data") or {}).get("app") or {}
        canonical_token = str(app.get("app_token") or "").strip()
        if not canonical_token:
            raise RuntimeError("多维表格素材父节点响应缺少 data.app.app_token")
        return canonical_token
