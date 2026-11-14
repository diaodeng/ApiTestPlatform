from sqlalchemy.ext.asyncio import AsyncSession

from modules.jenkins.dao.jenkins_dao import JenkinsInstanceDao
from modules.jenkins.service.jenkins_client_service import (
    CONSOLE_CHUNK_CHAR_LIMIT,
    JenkinsClientService,
)


class JenkinsConsoleService:
    """Jenkins 控制台日志代理服务：基于 progressiveText 增量协议。

    协议要点（已实测验证）：
    - GET /job/{job}/{build}/logText/progressiveText?start=<offset>；
    - 响应头 X-Text-Size 为当前完整日志尺寸，X-More-Data=true 表示还有后续内容；
    - 下一次请求以上次 X-Text-Size 作为新的 start，实现增量拉取，避免整日志重复下载。

    资源保护：
    - 每次返回前清洗 ANSI 转义（ansicolor 插件会在日志里混入大量压缩转义帧）；
    - 单次返回字符数封顶（CONSOLE_CHUNK_CHAR_LIMIT），超限截断并标记 truncated；
      offset 仍以 Jenkins 原始 X-Text-Size 为准，截断只影响本次展示内容，不丢日志。
    """

    @staticmethod
    async def get_console(db: AsyncSession, instance_id: int, job_name: str, build_number: int, start: int) -> dict:
        """拉取一次增量日志。返回 {text, offset, moreData, building, result, truncated}。"""
        row = await JenkinsInstanceDao.get_instance(db, instance_id)
        if not row:
            raise ValueError("实例不存在或已删除")
        text, headers = await JenkinsClientService.request_text(
            db,
            row.base_url,
            row.credential_binding_id,
            f"/job/{job_name}/{build_number}/logText/progressiveText",
            params={"start": str(start)},
        )
        # X-Text-Size 是 Jenkins 端完整日志的字节尺寸（含未清洗 ANSI 的原始内容），
        # 必须原样回传给调用方做下一次 start，不能用清洗后的长度替代；头键已统一小写
        offset = int(float(headers.get("x-text-size") or start or 0))
        more_data = str(headers.get("x-more-data") or "").lower() == "true"
        truncated = False
        if len(text) > CONSOLE_CHUNK_CHAR_LIMIT:
            text = text[:CONSOLE_CHUNK_CHAR_LIMIT]
            truncated = True
        building, result = await JenkinsConsoleService._get_build_state(
            db, row.base_url, row.credential_binding_id, job_name, build_number
        )
        return {
            "text": text,
            "offset": offset,
            "moreData": more_data,
            "building": building,
            "result": result,
            "truncated": truncated,
        }

    @staticmethod
    async def _get_build_state(
        db, base_url: str, binding_id: int | None, job_name: str, build_number: int
    ) -> tuple[bool, str | None]:
        """顺带返回构建状态，避免 App 为判断"是否结束"再发一次请求。"""
        try:
            data = await JenkinsClientService.request_json(
                db,
                base_url,
                binding_id,
                f"/job/{job_name}/{build_number}/api/json",
                params={"tree": "building,result"},
            )
        except Exception:  # noqa: BLE001 —— 状态获取失败不影响日志返回
            return False, None
        return bool(data.get("building")), data.get("result")
