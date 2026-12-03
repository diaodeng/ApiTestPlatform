from shutil import rmtree
from typing import Optional

from loguru import logger

from common.excptions import PosHandleException
from do import config as do_config
from model.config import (
    AgentConfigModel,
    FtpConfigModel,
    MitmProxyConfigModel,
    PosConfigModel,
    PosParamsModel,
    SearchConfigModel,
    SqliteQueryConfigModel,
    SetupConfigModel,
    StartConfigModel,
    ThemeConfigModel,
    VendorConfigModel,
)
from model.pos_network_model import PosInitRespModel
from utils import pos_network


class SearchConfig:
    def __init__(self):
        pass

    @classmethod
    def read_work_dir(cls) -> list[str]:
        """
        读取工作目录
        """
        return do_config.SearchConfig.read_work_dir()

    @classmethod
    def save_work_dir(cls, dirs: list[str]):
        """
        保存工作目录
        """
        return do_config.SearchConfig.save_work_dir(dirs)

    @classmethod
    def add_work_dir(cls, dir: str):
        """
        新增工作目录
        """
        do_config.SearchConfig.add_work_dir(dir)

    @classmethod
    def remove_work_dir(cls, dir: str):
        """
        删除工作目录
        """
        do_config.SearchConfig.remove_work_dir(dir)

    @classmethod
    def save_search_result(cls, result: list[str]):
        """
        保存搜索结果
        """
        do_config.SearchConfig.save_search_result(result)

    @classmethod
    def read_search_result(cls) -> list[str]:
        return do_config.SearchConfig.read_search_result()

    @classmethod
    def read(cls) -> SearchConfigModel:
        return do_config.SearchConfig.read()

    @classmethod
    def write(cls, data: dict | SearchConfigModel):
        do_config.SearchConfig.write(data)


class MitmproxyConfig:
    def __init__(self):
        pass

    @classmethod
    def read(cls) -> MitmProxyConfigModel:
        return do_config.MitmproxyConfig.read()

    @classmethod
    def write(cls, data: dict | MitmProxyConfigModel):
        do_config.MitmproxyConfig.write(data)


class StartConfig:
    def __init__(self):
        pass

    @classmethod
    def read(cls) -> StartConfigModel:
        return do_config.StartConfig.read()

    @classmethod
    def write(cls, data: dict | StartConfigModel):
        do_config.StartConfig.write(data)


class SetupConfig:
    def __init__(self):
        pass

    @classmethod
    def read(cls) -> SetupConfigModel:
        return do_config.SetupConfig.read()

    @classmethod
    def write(cls, data: dict | SetupConfigModel):
        do_config.SetupConfig.write(data)


class Config:
    search_config: SearchConfig = SearchConfig()
    start_config: StartConfig = StartConfig()
    setup_config: SetupConfig = SetupConfig()


class PosConfig:
    def __init__(self):
        pass

    @classmethod
    def read_pos_params(cls, pos_path: str, local: int = 0, group: str = "") -> PosParamsModel | str | None:
        """
        local: 0优先取本地数据，没有就取服务端，1只取本地，2只取服务端
        """
        local_params = None
        if local in (0, 1):
            local_params = do_config.PosConfig.read_pos_params(pos_path)
            if local == 1:
                return local_params

        if local == 2 or (pos_path and not local_params):
            try:
                return pos_network.pos_init(pos_path)
            except PosHandleException as pe:
                logger.error(pe)
                return str(pe)
            except Exception as e:
                logger.error(f"网络和本地都没有对应pos的配置：{e}")
                return None
        return local_params

    @classmethod
    def remote_pos_info(cls, pos_config_data: PosParamsModel | str | None, env: str = "") -> str:
        """
        服务端侧信息面板行（弹窗/日志共用）。

        :param pos_config_data: 服务端 POS 参数模型、异常文本或 None
        :param env: 服务端环境标识（pos.ini 推导的 pos_env），可空
        """
        if not pos_config_data:
            return f"[服务端] 获取失败 环境:{env or '-'}"
        if isinstance(pos_config_data, PosParamsModel):
            from utils.pos_info_format import format_pos_params_line

            return format_pos_params_line("服务端", pos_config_data, env)
        return f"[服务端] 异常:{str(pos_config_data)}"

    @classmethod
    def local_pos_info(cls, pos_params: PosParamsModel | None, env: str = "") -> str:
        """
        本地侧信息面板行（弹窗/日志共用）。

        此前本地侧只显示 pos.ini 环境字符串，用户无法在弹窗中对照本地
        商家/门店/POS，现补齐完整面板行。
        """
        from utils.pos_info_format import format_pos_params_line

        return format_pos_params_line("本地", pos_params, env)

    @classmethod
    def group_note(cls, pos_params: PosParamsModel | None, env: str = "") -> str:
        """
        环境分组摘要行（弹窗/日志共用）。

        按 get_pos_group 的映射表口径判定分组，用于 UAT 多分组场景：
        未命中/多组命中时在提示中显式告警，避免启动后才发现发错分组。
        :return: 有分组时返回"分组:xxx"；UAT 未命中返回告警文案；
                 test 环境返回固定分组；其余情况返回空串。
        """
        if not pos_params or not env:
            return ""
        env_key = str(env)
        if not any(k in env_key.lower() for k in ("rta_uat", "kh_test", "rta_test", "kh_test_s")):
            # 生产环境无分组概念
            return ""
        try:
            group, _ = cls.get_pos_group(str(pos_params.venderNo or ""), env_key)
        except Exception as e:
            logger.warning(f"分组摘要计算失败: vendor={pos_params.venderNo}, env={env_key}, error={e}")
            return ""
        if not group:
            return f"分组: 未匹配到环境分组（商家{pos_params.venderNo}不在 env_group_vendor 映射表）"
        return f"分组:{group}"

    @classmethod
    def read_pos_config(cls) -> PosConfigModel:
        return do_config.PosConfig.read_pos_config()

    @classmethod
    def save_pos_config(cls, config: PosConfigModel):
        do_config.PosConfig.save_pos_config(config)

    @classmethod
    def get_vendor_config(cls, vendor_id) -> VendorConfigModel:
        return do_config.PosConfig.get_vendor_config(vendor_id)

    @classmethod
    def get_local_pos_env(cls, pos_file) -> str | None:
        """
        从本地pos.ini获取pos当前环境
        """
        return do_config.PosConfig.get_local_pos_env(pos_file)

    @classmethod
    def change_pos_local_env(cls, pos_file, target_env_key: str) -> tuple[bool, str]:
        """
        要切换到对应环境的key：env_vendorId_store
        """

        return do_config.PosConfig.change_pos_local_env(pos_file, target_env_key)

    @classmethod
    def get_pos_group(cls, vendor_id: str, env: str) -> tuple[Optional[str], Optional[str]]:
        """
        根据商家和环境获取，环境分组和对应账号
        """
        return do_config.PosConfig.get_pos_group(vendor_id, env)

    @classmethod
    def clean_cache(cls, path) -> tuple[bool, str]:
        """
        清理缓存
        """
        return do_config.PosConfig.clean_cache(path)

    @classmethod
    def replace_mitm_cert(cls, pos_file) -> tuple[bool, str]:
        """
        替换mitm证书
        """
        return do_config.PosConfig.replace_mitm_cert(pos_file)

    @classmethod
    def backup_payment_driver(cls, pos_file):
        """
        备份支付驱动
        """
        return do_config.PosConfig.backup_payment_driver(pos_file)

    @classmethod
    def restore_payment_driver(cls, pos_file):
        """
        恢复支付驱动
        """
        return do_config.PosConfig.restore_payment_driver(pos_file)

    @classmethod
    def cover_payment_driver(cls, pos_file):
        return do_config.PosConfig.cover_payment_driver(pos_file)

    @classmethod
    def clear_env(cls, pos_path: str):
        return do_config.PosConfig.clear_env(pos_path)


class PosToolConfig:
    @classmethod
    def read_local_pos_tool_config(cls) -> PosInitRespModel | None:
        return do_config.PosToolConfig.read_local_pos_tool_config()

    @classmethod
    def save_local_pos_tool_config(cls, data: PosInitRespModel) -> None:
        do_config.PosToolConfig.save_local_pos_tool_config(data)

    @classmethod
    def clear_local_pos_tool_config(cls) -> None:
        do_config.PosToolConfig.clear_local_pos_tool_config()


class AgentConfig:
    @classmethod
    def read_config(cls) -> AgentConfigModel:
        return do_config.AgentConfig.read_config()

    @classmethod
    def save_config(cls, config_data: AgentConfigModel):
        do_config.AgentConfig.save_config(config_data)


class SqliteQueryConfig:
    @classmethod
    def read_config(cls) -> SqliteQueryConfigModel:
        return do_config.SqliteQueryConfig.read_config()

    @classmethod
    def save_config(cls, config_data: SqliteQueryConfigModel):
        do_config.SqliteQueryConfig.save_config(config_data)


class FtpConfig:
    @classmethod
    def read_config(cls) -> FtpConfigModel:
        return do_config.FtpConfig.read_config()

    @classmethod
    def save_config(cls, config_data: FtpConfigModel):
        do_config.FtpConfig.save_config(config_data)


class ThemeConfig:
    @classmethod
    def read_config(cls) -> ThemeConfigModel:
        return do_config.ThemeConfig.read_config()

    @classmethod
    def save_config(cls, config_data: ThemeConfigModel):
        do_config.ThemeConfig.save_config(config_data)


if __name__ == "__main__":
    rmtree("C:\\myself\\tmp\\folder1\\111111.txt")
