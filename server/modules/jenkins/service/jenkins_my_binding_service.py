from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.do.credential_do import AuthCredential, AuthCredentialBinding
from modules.credential.util.credential_secret_util import encrypt_secret
from modules.jenkins.dao.jenkins_dao import JenkinsUserConfigDao
from modules.jenkins.entity.vo.jenkins_vo import OWNER_SCOPE_PERSONAL, JenkinsMyBindingSaveModel
from modules.jenkins.service.jenkins_binding_service import JenkinsBindingService
from modules.jenkins.service.jenkins_client_service import JenkinsClientService
from utils.log_util import logger


class JenkinsMyBindingService:
    """我的 Jenkins 自助服务：用户在 Web「Jenkins 账号」页维护个人连接。

    一条个人连接 = 本人专属凭证（basic_auth）+ personal 绑定（地址用户自填）。
    - 凭证与绑定均 create_by=本人，服务端强制所有权校验；
    - 保存/更新时实时验证（用新凭证调一次 /api/json），失败拒绝并回显原因；
    - 地址必须通过系统参数 jenkins.personal.allowed_hosts 白名单（保存时+调用时双校验）；
    - 删除即停用本人凭证与绑定，并清理该用户指向它的默认项。
    """

    @staticmethod
    async def save_binding(db: AsyncSession, model: JenkinsMyBindingSaveModel, user_id: int, user_name: str) -> str:
        """新增/更新个人 Jenkins 连接；返回结果文案。

        更新规则：bindingId 必须是本人 personal 绑定；token 留空沿用原 Token，
        username/address 变更则同步更新凭证密文与绑定地址，并重新实时验证。
        """
        base_url = model.base_url
        await JenkinsBindingService.assert_personal_host_allowed(db, base_url)

        if model.binding_id:
            binding, credential = await JenkinsMyBindingService._get_own_binding(db, model.binding_id, user_name)
            # 组装新密文：token 留空时解密旧密文沿用原密码/Token，仅更新用户名
            from modules.credential.util.credential_secret_util import decrypt_secret

            old_secret = decrypt_secret(credential.secret_cipher_text)
            password = model.token or str(old_secret.get("password") or old_secret.get("token") or "")
            cipher = encrypt_secret({"username": model.username, "password": password})
            changed = (
                binding.target_url != base_url
                or binding.binding_name != model.binding_name
                or model.username != str(old_secret.get("username") or "")
                or bool(model.token)
            )
            if not changed:
                return "未做任何修改"
            await CredentialDao.update_credential(
                db,
                credential.credential_id,
                {
                    "secret_cipher_text": cipher,
                    "secret_mask": "已配置字段：password, username",
                    "revision": credential.revision + 1,
                    "update_by": user_name,
                    "update_time": datetime.now(),
                },
                expected_revision=credential.revision,
            )
            await CredentialDao.update_binding(
                db,
                binding.binding_id,
                {
                    "binding_name": model.binding_name,
                    "target_url": base_url,
                    "update_by": user_name,
                    "update_time": datetime.now(),
                },
            )
            await db.flush()
            await JenkinsMyBindingService._verify_or_raise(db, binding.binding_id, base_url)
            await db.commit()
            logger.info(f"Jenkins 个人连接已更新: binding_id={binding.binding_id}，user={user_name}")
            return "更新成功并已通过验证"

        # 新增：本人凭证 + personal 绑定 + 实时验证（任一步失败整体回滚由调用方处理）
        # 注意：CredentialDao.add_credential/add_binding 接收的是字段字典（内部按 kwargs 建 ORM），
        # 不能传 ORM 对象；创建后用返回行（含自增主键）继续后续步骤。
        cipher = encrypt_secret({"username": model.username, "password": model.token})
        credential = await CredentialDao.add_credential(
            db,
            {
                "credential_name": f"Jenkins个人账号-{user_name}-{JenkinsMyBindingService._host(base_url)}",
                "credential_type": "basic_auth",
                "auth_mode": "manual",
                "secret_cipher_text": cipher,
                "secret_mask": "已配置字段：password, username",
                "create_by": user_name,
                "remark": "Jenkins 个人连接凭证（自助创建）",
            },
        )
        binding = await CredentialDao.add_binding(
            db,
            {
                "binding_name": model.binding_name,
                "credential_id": credential.credential_id,
                "business_type": "jenkins",
                "projection_type": "basic_auth",
                "target_url": base_url,
                "target_host_patterns": [JenkinsMyBindingService._host(base_url)],
                "owner_scope": OWNER_SCOPE_PERSONAL,
                "enabled": True,
                "create_by": user_name,
                "remark": "Jenkins 个人连接（自助创建）",
            },
        )
        await db.flush()
        await JenkinsMyBindingService._verify_or_raise(db, binding.binding_id, base_url)
        await db.commit()
        logger.info(f"Jenkins 个人连接已创建: binding_id={binding.binding_id}，user={user_name}")
        return "添加成功并已通过验证"

    @staticmethod
    async def delete_binding(db: AsyncSession, binding_id: int, user_name: str) -> str:
        """删除个人连接：停用本人凭证与绑定 + 清理默认项引用。"""
        binding, credential = await JenkinsMyBindingService._get_own_binding(db, binding_id, user_name)
        await CredentialDao.update_binding(
            db,
            binding.binding_id,
            {"del_flag": "2", "enabled": False, "update_by": user_name, "update_time": datetime.now()},
        )
        await CredentialDao.update_credential(
            db,
            credential.credential_id,
            {"del_flag": "2", "enabled": False, "update_by": user_name, "update_time": datetime.now()},
        )
        await JenkinsUserConfigDao.clear_default_binding(db, binding.binding_id)
        await db.commit()
        logger.info(f"Jenkins 个人连接已删除: binding_id={binding.binding_id}，user={user_name}")
        return "删除成功"

    @staticmethod
    async def _get_own_binding(
        db: AsyncSession, binding_id: int, user_name: str
    ) -> tuple[AuthCredentialBinding, AuthCredential]:
        """取本人 personal 绑定与其凭证；非本人/不存在/非个人统一报错。"""
        binding = await CredentialDao.get_binding(db, binding_id)
        if not binding or binding.del_flag != "0":
            raise ValueError("连接不存在或已删除")
        if (binding.owner_scope or "shared") != OWNER_SCOPE_PERSONAL or binding.create_by != user_name:
            raise ValueError("只能操作本人创建的个人连接")
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if not credential or credential.del_flag != "0":
            raise ValueError("连接的凭证不存在或已删除")
        if credential.credential_type != "basic_auth":
            raise ValueError("连接凭证类型异常，请删除后重新添加")
        return binding, credential

    @staticmethod
    async def _verify_or_raise(db: AsyncSession, binding_id: int, base_url: str) -> None:
        """实时验证新配置（用绑定凭证调一次 /api/json），失败抛出可读错误。"""
        try:
            await JenkinsClientService.request_json(db, base_url, binding_id, "/api/json", params={"tree": "mode"})
        except Exception as exc:  # noqa: BLE001 —— 验证失败必须中断保存并回滚
            await db.rollback()
            reason = str(exc)
            logger.warning(f"Jenkins 个人连接验证失败: binding_id={binding_id}，原因={reason}")
            raise ValueError(f"保存失败，连接验证未通过：{reason}") from exc

    @staticmethod
    def _host(base_url: str) -> str:
        """提取地址主机名（用于凭证命名与默认 host 白名单）。"""
        return urlparse(base_url).hostname or "unknown"
