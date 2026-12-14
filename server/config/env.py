import argparse
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings

from version import __version__ as _default_app_version

BASE_DIR = Path(__file__).resolve().parent.parent


class AppSettings(BaseSettings):
    """
    应用配置
    """
    app_env: str = 'dev'
    app_name: str = 'QTestRunner'
    app_root_path: str = '/dev-api'
    app_host: str = '0.0.0.0'
    app_port: int = 9099
    app_version: str = _default_app_version
    app_reload: bool = True
    app_ip_location_query: bool = True
    app_same_time_login: bool = True
    worker_num: int = 1
    app_origins: str = '[]'
    # CORS 来源正则（可选）：匹配 allow_origins 枚举不便覆盖的动态端口来源，
    # 如本地 H5 开发调试（npm dev 5173 / HBuilderX 运行到浏览器 8080 或随机端口）。
    # 空串表示不启用；生产环境保持为空，仅枚举白名单。
    app_origin_regex: str = ''
    # 平台前端访问根地址（如 https://ticket.tinkerlab.top，不带末尾斜杠）：
    # 用于生成平台自身的工单详情页链接（/#/ticket/detail/{id}），供飞书卡片"查看工单"
    # 按钮和群推送消息模板使用；留空表示不启用，相关链路回退 ticket_url 外部链接。
    web_base_url: str = ''


class JwtSettings(BaseSettings):
    """
    Jwt配置
    """
    jwt_secret_key: str = '***REMOVED***'
    jwt_algorithm: str = 'HS256'
    jwt_expire_minutes: int = 7 * 24 * 60
    jwt_redis_expire_minutes: int = 7 * 24 * 60


class DataBaseSettings(BaseSettings):
    """
    数据库配置
    """
    db_type: str = 'mysql'
    db_url: str = ''
    db_sqlite_path: str = 'caches/qtr-dev.sqlite3'
    # 启动时自动导入初始化种子数据（sql/apitest.sql 中的 INSERT 部分）：
    # sqlite 与 mysql 统一生效；仅在目标表全部为空（新库）时导入，已有数据整批跳过，幂等安全
    auto_seed: bool = True
    seed_sql_file: str = 'sql/apitest.sql'
    seed_table_prefix: str = 'sys_'
    db_host: str = '127.0.0.1'
    db_port: int = 3306
    db_username: str = 'root'
    db_password: str = 'mysqlroot'
    db_database: str = 'ruoyi-fastapi'
    db_echo: bool = True
    db_max_overflow: int = 10
    db_pool_size: int = 50
    db_pool_recycle: int = 3600
    db_pool_timeout: int = 30
    db_connect_timeout: int = 10
    db_read_timeout: int = 30
    db_write_timeout: int = 30


class RedisSettings(BaseSettings):
    """
    Redis配置
    """
    cache_backend: str = 'redis'
    redis_host: str = '127.0.0.1'
    redis_port: int = 6379
    redis_username: str = ''
    redis_password: str = ''
    redis_database: int = 2
    redis_celery_database: int = 3


class MessageFeishuBotSettings(BaseSettings):
    """
    飞书消息通知相关配置
    """
    feishu_bot_token: str = ''
    feishu_bot_key: str = ''
    feishu_bot_push: bool = False


class UploadSettings:
    """
    上传配置
    """
    UPLOAD_PREFIX = '/profile'
    UPLOAD_PATH = 'vf_admin/upload_path'
    UPLOAD_MACHINE = 'A'
    DEFAULT_ALLOWED_EXTENSION = [
        # 图片
        "bmp", "gif", "jpg", "jpeg", "png", "ico",
        # word excel powerpoint
        "doc", "docx", "xls", "xlsx", "ppt", "pptx", "html", "htm", "txt",
        # 压缩文件
        "rar", "zip", "gz", "bz2",
        # 视频格式
        "mp4", "avi", "rmvb",
        # pdf
        "pdf"
    ]
    DOWNLOAD_PATH = 'vf_admin/download_path'

    def __init__(self):
        if not os.path.exists(self.UPLOAD_PATH):
            os.makedirs(self.UPLOAD_PATH)
        if not os.path.exists(self.DOWNLOAD_PATH):
            os.makedirs(self.DOWNLOAD_PATH)


class CachePathConfig:
    """
    缓存目录配置
    """
    PATH = os.path.join(os.path.abspath(os.getcwd()), 'caches')
    PATHSTR = 'caches'


class RedisInitKeyConfig:
    """
    系统内置Redis键名
    """
    ACCESS_TOKEN = {'key': 'access_token', 'remark': '登录令牌信息'}
    SYS_DICT = {'key': 'sys_dict', 'remark': '数据字典'}
    SYS_CONFIG = {'key': 'sys_config', 'remark': '配置信息'}
    CAPTCHA_CODES = {'key': 'captcha_codes', 'remark': '图片验证码'}
    ACCOUNT_LOCK = {'key': 'account_lock', 'remark': '用户锁定'}
    PASSWORD_ERROR_COUNT = {'key': 'password_error_count', 'remark': '密码错误次数'}
    SMS_CODE = {'key': 'sms_code', 'remark': '短信验证码'}


class GetConfig:
    """
    获取配置
    """

    def __init__(self):
        self.parse_cli_args()

    @lru_cache
    def get_app_config(self):
        """
        获取应用配置
        """
        # 实例化应用配置模型
        return AppSettings()

    @lru_cache
    def get_jwt_config(self):
        """
        获取Jwt配置
        """
        # 实例化Jwt配置模型
        return JwtSettings()

    @lru_cache
    def get_database_config(self):
        """
        获取数据库配置
        """
        # 实例化数据库配置模型
        return DataBaseSettings()

    @lru_cache
    def get_redis_config(self):
        """
        获取Redis配置
        """
        # 实例化Redis配置模型
        return RedisSettings()

    @lru_cache
    def get_upload_config(self):
        """
        获取数据库配置
        """
        # 实例上传配置
        return UploadSettings()

    @lru_cache
    def get_feishu_config(self):
        """
        获取数据库配置
        """
        # 实例上传配置
        return MessageFeishuBotSettings()

    @staticmethod
    def parse_cli_args():
        """
        解析命令行参数
        """
        # 只解析本项目支持的 --env 参数，其余参数交由外部命令（如 celery/uvicorn）自行处理。
        parser = argparse.ArgumentParser(description='命令行参数', add_help=False)
        parser.add_argument('--env', type=str, default='', help='运行环境')
        args, _ = parser.parse_known_args()
        if args.env:
            os.environ['APP_ENV'] = args.env
        elif not os.environ.get('APP_ENV'):
            os.environ['APP_ENV'] = 'dev'
        # 读取运行环境
        run_env = (os.environ.get('APP_ENV', '') or 'dev').strip()
        env_file = BASE_DIR / f'.env.{run_env}'
        base_env_file = BASE_DIR / '.env.base'
        # 按项目根目录绝对路径加载配置，避免 Celery 从其他工作目录启动时回退到默认值。
        if env_file.exists():
            load_dotenv(env_file)
        if base_env_file.exists():
            load_dotenv(base_env_file)
        # 附加 PATH 目录（EXTRA_PATH_DIRS，按 os.pathsep 分隔，可配多个）：
        # 将目录前置注入进程 PATH，供 shutil.which 发现非系统目录下的外部工具
        # （如日志搜索依赖的 rg 安装在用户目录、而服务进程以 root 运行看不到该目录的场景）。
        extra_path_dirs = str(os.environ.get('EXTRA_PATH_DIRS', '') or '').strip()
        if extra_path_dirs:
            extra_dirs = [item.strip() for item in extra_path_dirs.split(os.pathsep) if item.strip()]
            current_paths = [item for item in os.environ.get('PATH', '').split(os.pathsep) if item]
            merged_dirs: list[str] = []
            # 附加目录优先、原 PATH 兜底，按出现顺序去重。
            for item in extra_dirs + current_paths:
                if item not in merged_dirs:
                    merged_dirs.append(item)
            os.environ['PATH'] = os.pathsep.join(merged_dirs)


# 实例化获取配置类
get_config = GetConfig()
# 应用配置
AppConfig = get_config.get_app_config()

# Jwt配置
JwtConfig = get_config.get_jwt_config()
# 数据库配置
DataBaseConfig = get_config.get_database_config()
# Redis配置
RedisConfig = get_config.get_redis_config()
# 上传配置
UploadConfig = get_config.get_upload_config()

FeishuBotConfig = get_config.get_feishu_config()
