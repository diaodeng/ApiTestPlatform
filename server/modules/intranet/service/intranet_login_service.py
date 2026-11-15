"""内网站点代登录编排：加载站点与凭证 → 调适配器 → 返回注入契约。

职责边界：
- 本文件负责凭证解密、站点校验与代登录流程编排；
- 纯 HTTP 登录逻辑在 intranet_login_adapter；
- 安全约束：密码解密后仅在内存中传给适配器；响应中的票据值不写日志；
- 前置校验失败以结构化响应（ok=false + error_code=precondition）返回而非抛 4xx——
  统一封装会为业务失败弹 toast，抛出会导致"toast+弹窗"双重提示。
"""

from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.util.credential_secret_util import decrypt_secret
from modules.intranet.dao.intranet_site_dao import IntranetSiteDao
from modules.intranet.entity.do.intranet_do import SITE_ADAPTER_AUTO, SITE_ADAPTER_NONE
from modules.intranet.entity.vo.intranet_vo import IntranetLoginResponseModel
from modules.intranet.service.intranet_adapter_detect import detect_adapter
from modules.intranet.service.intranet_login_adapter import run_adapter_login
from utils.log_util import logger


def _clean_site_url(site_url: str) -> str:
    """读时规范化站点地址：剥离历史数据里可能残留的 #fragment/?query（防代登录路径错位）。"""
    parts = urlsplit(site_url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


class IntranetLoginService:
    """代登录编排服务。"""

    @staticmethod
    async def proxy_login(db: AsyncSession, site_id: int, user_id: int) -> IntranetLoginResponseModel:
        """对指定站点执行代登录，返回注入契约（cookie/localStorage）。

        前置校验：
        - 站点必须存在且当前用户可访问（personal 归属人 / shared 全员）；
        - adapter != none 且 auto_login 且已配置凭证；
        - 凭证经绑定（business_type=intranet_site）关联，解密失败按凭证错误处理。
        """
        site = await IntranetSiteDao.get_site(db, site_id)
        if not site or site.del_flag != "0":
            return IntranetLoginResponseModel(
                ok=False, error_code="precondition", message="站点不存在或已删除，请刷新站点列表"
            )
        # 共享站点：有站点查看权限即可代登录（走共享绑定，控制器已过 intranet:site:list 门槛）；
        # 个人站点：仅归属人可代登录
        if site.owner_scope != "shared" and site.owner_user_id != user_id:
            return IntranetLoginResponseModel(ok=False, error_code="precondition", message="无权访问该站点")
        if site.adapter == SITE_ADAPTER_NONE or not site.auto_login or not site.binding_id:
            return IntranetLoginResponseModel(
                ok=False,
                error_code="precondition",
                message="该站点未启用自动登录或未配置凭证，请到站点编辑页检查适配器与账号密码",
            )

        binding = await CredentialDao.get_binding(db, site.binding_id)
        if not binding or binding.del_flag != "0" or not binding.enabled:
            logger.warning(f"内网站点凭证绑定不可用: site_id={site_id}，binding_id={site.binding_id}")
            return IntranetLoginResponseModel(
                ok=False, error_code="credential_invalid", message="站点凭证绑定已失效，请重新配置凭证"
            )
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if not credential or credential.del_flag != "0" or not credential.enabled:
            logger.warning(f"内网站点凭证不可用: site_id={site_id}，credential_id={binding.credential_id}")
            return IntranetLoginResponseModel(
                ok=False, error_code="credential_invalid", message="站点凭证已失效，请重新配置凭证"
            )

        try:
            secret = decrypt_secret(credential.secret_cipher_text)
        except Exception as exc:  # noqa: BLE001 —— 密文损坏按凭证错误返回，不中断服务
            logger.error(f"内网站点凭证解密失败: site_id={site_id}，错误类型={type(exc).__name__}")
            return IntranetLoginResponseModel(
                ok=False, error_code="credential_invalid", message="凭证密文无法解析，请重新保存凭证"
            )

        username = str(secret.get("username") or "")
        password = str(secret.get("password") or secret.get("token") or "")
        if not username or not password:
            return IntranetLoginResponseModel(
                ok=False, error_code="credential_invalid", message="凭证缺少账号或密码，请重新保存"
            )

        # 防御：历史数据或异常路径落库为 auto 时，代登录前现场识别一次
        adapter = site.adapter
        if adapter == SITE_ADAPTER_AUTO:
            adapter, _ = await detect_adapter(site.site_url, ssl_ignore=site.ssl_ignore)

        # 读时规范化地址（剥离历史数据残留的 #fragment）：fragment 不发往服务器，
        # 混入会导致代登录 POST 到站点根路径返回 HTML（"登录成功但解析不到票据"）
        site_url = _clean_site_url(site.site_url)
        result = await run_adapter_login(adapter, site_url, username, password, site.ssl_ignore)
        # 只记 key 名与成败，票据值绝不落日志
        if result.ok:
            keys = [item.key for item in (result.inject.items if result.inject else [])]
            logger.info(f"内网站点代登录成功: site_id={site_id}，adapter={adapter}，注入key={keys}")
        else:
            logger.info(
                f"内网站点代登录失败: site_id={site_id}，adapter={adapter}，error_code={result.error_code}"
            )
        return result
