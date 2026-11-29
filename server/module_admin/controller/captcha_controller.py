import uuid
from datetime import timedelta

from fastapi import APIRouter, Request

from config.env import RedisInitKeyConfig
from module_admin.entity.vo.login_vo import CaptchaCode
from module_admin.service.captcha_service import CaptchaService
from module_admin.service.global_config_service import GlobalConfigService
from utils.log_util import logger
from utils.response_util import ResponseUtil

captchaController = APIRouter()


@captchaController.get("/captchaImage")
async def get_captcha_image(request: Request):
    try:
        captcha_enabled = True if await request.app.state.redis.get(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:sys.account.captchaEnabled") == 'true' else False
        register_enabled = True if await request.app.state.redis.get(
            f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:sys.account.registerUser") == 'true' else False
        session_id = str(uuid.uuid4())
        captcha_result = CaptchaService.create_captcha_image_service()
        image = captcha_result[0]
        computed_result = captcha_result[1]
        await request.app.state.redis.set(f"{RedisInitKeyConfig.CAPTCHA_CODES.get('key')}:{session_id}",
                                          computed_result,
                                          ex=timedelta(minutes=2))
        # 顺带下发站点展示信息（公开展示字段）：备案信息 + 品牌信息，登录页据此渲染页脚与品牌元素
        site_footer = await GlobalConfigService.get_site_footer_services(request.app.state.redis)
        logger.info(f'编号为{session_id}的会话获取图片验证码成功')
        return ResponseUtil.success(
            model_content=CaptchaCode(captchaEnabled=captcha_enabled,
                                      registerEnabled=register_enabled,
                                      img=image,
                                      uuid=session_id,
                                      icpNumber=site_footer.icp_number,
                                      copyrightText=site_footer.copyright_text,
                                      brandLoginLogo=site_footer.brand_login_logo,
                                      brandLoginTitle=site_footer.brand_login_title,
                                      brandLoginBackground=site_footer.brand_login_background,
                                      brandPageTitle=site_footer.brand_page_title,
                                      brandFavicon=site_footer.brand_favicon,
                                      brandLoadingText=site_footer.brand_loading_text)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
