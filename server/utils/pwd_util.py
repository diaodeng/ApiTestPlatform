import bcrypt


class PwdUtil:
    """
    密码工具类

    实现说明：
    - 直接使用 bcrypt 库进行密码哈希与校验。此前经 passlib 包装，但 passlib 1.7.4 已停止维护，
      且在 bcrypt>=4.1 下每次首次校验密码都会打印 "(trapped) error reading bcrypt version" 告警堆栈，故移除该依赖。
    - bcrypt 库可正常校验存量数据中 $2a$ 前缀的历史哈希，新生成哈希为 $2b$ 前缀，两者互认，存量用户密码无需迁移。
    """

    @classmethod
    def verify_password(cls, plain_password, hashed_password):
        """
        工具方法：校验当前输入的密码与数据库存储的密码是否一致
        :param plain_password: 当前输入的密码
        :param hashed_password: 数据库存储的 bcrypt 哈希（兼容 $2a$/$2b$ 前缀）
        :return: 校验结果
        """
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

    @classmethod
    def get_password_hash(cls, input_password):
        """
        工具方法：对当前输入的密码进行加密
        :param input_password: 输入的密码
        :return: 加密成功的密码（$2b$ 前缀的 bcrypt 哈希字符串）
        """
        return bcrypt.hashpw(input_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
