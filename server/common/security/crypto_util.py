import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config.env import JwtConfig


class CryptoUtil:
    """
    通用对称加解密工具类（无副作用纯工具）
    用于 2FA 密钥、SMTP 密码等敏感配置的落库加密，密钥由服务端 JWT 密钥派生，
    与 ApiKeyUtil 采用同一种派生方式，保证同一部署环境内可互解的密钥一致性。
    """

    @classmethod
    def encrypt_text(cls, plain_text: str) -> str:
        """
        对明文进行Fernet加密，用于敏感信息落库
        :param plain_text: 明文文本
        :return: 加密后的密文字符串
        """
        return cls.__get_cipher().encrypt((plain_text or "").encode("utf-8")).decode("utf-8")

    @classmethod
    def decrypt_text(cls, encrypted_text: str) -> str:
        """
        解密数据库中保存的密文
        :param encrypted_text: 密文字符串
        :return: 解密后的明文文本
        :raise ValueError: 当密文无法解密时抛出
        """
        try:
            return cls.__get_cipher().decrypt((encrypted_text or "").encode("utf-8")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise ValueError("密文解密失败，请检查服务端密钥是否变更") from exc

    @classmethod
    def mask_secret(cls, plain_text: str) -> str:
        """
        生成敏感文本掩码，供配置回显展示
        :param plain_text: 明文文本
        :return: 掩码文本（保留首尾各2字符，中间以****代替，过短时全掩码）
        """
        normalized = (plain_text or "").strip()
        if not normalized:
            return ""
        if len(normalized) <= 6:
            return "******"
        return f"{normalized[:2]}****{normalized[-2:]}"

    @classmethod
    def __get_cipher(cls) -> Fernet:
        """
        构造加解密使用的Fernet对象
        :return: 基于服务端密钥派生后的Fernet对象
        """
        secret_key = (JwtConfig.jwt_secret_key or "").encode("utf-8")
        fernet_key = base64.urlsafe_b64encode(hashlib.sha256(secret_key).digest())
        return Fernet(fernet_key)
