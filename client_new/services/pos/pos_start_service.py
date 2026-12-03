from loguru import logger

from common.excptions import PosHandleException, PosStartException
from model.config import PosParamsModel, ResolutionModel
from server.config import PosConfig, StartConfig
from server.pos_config_server import PosConfigServer
from utils import file_handle

from .context import PosStartContext
from .pos_start_engine import PosStartEngine


class PosStartService:
    def __init__(self):
        pass

    @classmethod
    def prepare_start(cls, dialog_service, path, start_config=None):
        ctx = cls._build_context(path, start_config)
        engine = PosStartEngine(cls._rules())
        ok = engine.run(ctx, dialog_service)
        return ok, ctx

    @classmethod
    def _build_context(cls, path, start_config) -> PosStartContext:
        ctx = PosStartContext(path, start_config)
        ctx.start_config = StartConfig.read()

        ctx.local_env_info = PosConfig.get_local_pos_env(path)
        if not ctx.local_env_info:
            return ctx

        ctx.local_pos_params = PosConfig.read_pos_params(path, 1)
        ctx.remote_pos_params = PosConfig.read_pos_params(path, 2)

        ctx.has_local = isinstance(ctx.local_pos_params, PosParamsModel)
        ctx.has_remote = isinstance(ctx.remote_pos_params, PosParamsModel)

        ctx.remote_info = PosConfig.remote_pos_info(ctx.remote_pos_params, ctx.local_env_info)
        # 本地侧完整面板行 + 环境分组摘要：弹窗与日志统一口径
        ctx.local_info = PosConfig.local_pos_info(ctx.local_pos_params, ctx.local_env_info)
        ctx.group_note = PosConfig.group_note(ctx.local_pos_params, ctx.local_env_info)

        # 启动检查上下文快照：本地/服务端参数与分组判定留痕，便于事后排查串店/串组
        logger.info(
            f"启动检查上下文: posPath={path}, env={ctx.local_env_info}, "
            f"hasLocal={ctx.has_local}, hasRemote={ctx.has_remote}, "
            f"{ctx.local_info}, {ctx.remote_info}, {ctx.group_note or '分组: -'}"
        )

        return ctx

    @classmethod
    def execute_start(cls, ctx):
        """
        执行启动：按启动配置依次执行前置动作后拉起 POS 进程。

        异常分层约定：
        - PosHandleException / 带 message 的业务异常：文案已可读，原样上抛给前端展示；
        - 其他未知异常：包装为 PosStartException，避免前端只看到笼统的"启动异常"。
        """
        try:
            # DPI 缩放：勾选后为 POS exe 写系统放大兼容标志；失败只告警不阻断启动
            if ctx.start_config.dpi_scale:
                from utils.dpi_scale_util import apply_dpi_scale

                ok, msg = apply_dpi_scale(ctx.path)
                if not ok:
                    logger.warning(f"DPI缩放写入未成功（不阻断启动）: {msg}")

            # 切换云端POS：勾选了启动配置，或用户在"配置不一致"弹窗选择了"切换后启动"
            if (ctx.start_config.change_pos or ctx.need_switch) and not ctx.skip_dependent_actions:
                PosConfigServer.change_pos_on_network(ctx.path)

            if ctx.start_config.account_logout and not ctx.skip_dependent_actions:
                PosConfigServer.logout_pos_account(ctx.path)

            if ctx.start_config.replace_mitm_cert:
                success, msg = PosConfig.replace_mitm_cert(ctx.path)
                if not success:
                    raise PosStartException(msg)

            if ctx.start_config.backup:
                PosConfig.backup_payment_driver(ctx.path)

            if ctx.start_config.cover_payment_driver:
                success, msg = PosConfig.cover_payment_driver(ctx.path)
                if not success:
                    raise PosStartException(msg)

            if ctx.start_config.remove_cache:
                PosConfig.clean_cache(ctx.path)

            env, env_source = cls._build_env(ctx)
            # 分辨率决策留痕：来源链（服务端->本地->默认）与实际注入值
            logger.info(
                f"分辨率决策: 来源={env_source}, posPath={ctx.path}, "
                f"注入环境变量={env}"
            )

            process = file_handle.start_file_independent(ctx.path, env)

            return process.pid if process else None
        except (PosHandleException, PosStartException) as e:
            # 业务异常：文案已明确（如"获取pos_params参数失败"、"支付mock驱动不存在"），原样上抛
            logger.exception(f"启动前自动处理失败: {e}")
            raise
        except Exception as e:
            # 未知异常：包装后上抛，保留原始异常链
            logger.exception(e)
            raise PosStartException(f"启动前自动处理失败: {e}") from e

    @classmethod
    def _build_env(cls, ctx: PosStartContext) -> tuple[dict, str]:
        """
        组装分辨率环境变量，取值链：服务端参数 -> 本地参数 -> 默认值。

        分辨率数值本身来自本地 config_pos.json 的 vendor_config（按商家配置），
        "选哪套（pos/sco）与用哪个商家查"的判断依据按可用参数源决定：
        服务端参数优先（商家+机台类型都用服务端），服务端没有降级用本地参数，
        两边都没有用默认分辨率。返回 (环境变量字典, 决策说明) 供日志留痕。
        """
        # 1) 服务端参数优先：商家与机台类型均取服务端
        if ctx.remote_pos_params and isinstance(ctx.remote_pos_params, PosParamsModel):
            env_dict = cls._resolution_from_params(ctx.remote_pos_params)
            return env_dict, "服务端参数(商家+机台类型)"

        # 2) 服务端没有 -> 降级用本地参数
        if ctx.local_pos_params and isinstance(ctx.local_pos_params, PosParamsModel):
            env_dict = cls._resolution_from_params(ctx.local_pos_params)
            return env_dict, "本地参数(服务端未获取到)"

        # 3) 都没有 -> 默认分辨率
        return ResolutionModel().model_dump(), "默认值(本地服务端均无参数)"

    @classmethod
    def _resolution_from_params(cls, pos_params: PosParamsModel) -> dict:
        """
        按参数的商家查 vendor_config，按机台类型选 pos/sco 分辨率套。
        """
        config = PosConfig.get_vendor_config(vendor_id=pos_params.venderNo)
        if str(pos_params.posType) == "2":
            return config.resolution.sco.model_dump()
        return config.resolution.pos.model_dump()

    @classmethod
    def _rules(cls):
        # 规则链已清空：全部确认逻辑收敛到引擎各阶段，避免同一条件重复弹窗——
        # - UatNoLocalRule：与 _env_decision UAT分支重复（已删文件）；
        # - NoRemoteRule：与 _env_decision 的"没获取到服务端配置"分支逐象限重复（已删文件）；
        # - MismatchRule：与 _consistency_check 重复，且其 3 字段比对弱于 is_mismatch 的 6 字段；
        #   勾选"切换云端POS"时不一致本就是要切的内容，补弹确认反而语义矛盾；
        # - LocalEnvRule：在 _pre_check 就地硬校验（缺 pos.ini 阻断），不进规则链。
        return []
