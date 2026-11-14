from sqlalchemy.ext.asyncio import AsyncSession

from modules.jenkins.dao.jenkins_dao import JenkinsInstanceDao
from modules.jenkins.entity.do.jenkins_do import JenkinsInstance
from modules.jenkins.entity.vo.jenkins_vo import JenkinsInstanceSaveModel
from modules.jenkins.service.jenkins_client_service import JenkinsClientError, JenkinsClientService
from utils.log_util import logger


class JenkinsInstanceService:
    """Jenkins 实例管理服务：实例 CRUD、连通性验证。

    凭证不落本域：实例仅保存 credential_binding_id，认证信息由统一凭证管理加密托管；
    管理端（Web）当前可直接调用本服务的接口维护实例，App 不开放实例写操作。
    """

    @staticmethod
    async def list_instances(db: AsyncSession, instance_name: str | None, enabled: bool | None) -> list[dict]:
        """查询实例列表（管理端数据量小，不分页）。"""
        rows = await JenkinsInstanceDao.list_instances(db, instance_name, enabled)
        return [
            {
                "instanceId": row.instance_id,
                "instanceName": row.instance_name,
                "baseUrl": row.base_url,
                "credentialBindingId": row.credential_binding_id,
                "enabled": row.enabled,
                "remark": row.remark or "",
                "createTime": row.create_time,
                "updateTime": row.update_time,
            }
            for row in rows
        ]

    @staticmethod
    async def save_instance(db: AsyncSession, model: JenkinsInstanceSaveModel, operator: str) -> str:
        """新增或更新实例；同名实例会被拦截。返回操作结果文案。"""
        name = model.instance_name.strip()
        existing = await JenkinsInstanceDao.get_by_name(db, name)
        if model.instance_id:
            row = await JenkinsInstanceDao.get_instance(db, model.instance_id)
            if not row:
                raise ValueError("实例不存在或已删除")
            if existing and existing.instance_id != model.instance_id:
                raise ValueError(f"实例名称「{name}」已存在")
            row.instance_name = name
            row.base_url = model.base_url
            row.credential_binding_id = model.credential_binding_id
            row.enabled = model.enabled
            row.remark = model.remark
            row.update_by = operator
            row.update_time = __import__("datetime").datetime.now()
            await db.flush()
            logger.info(f"Jenkins 实例已更新: instance_id={row.instance_id}，operator={operator}")
            return "更新成功"
        if existing:
            raise ValueError(f"实例名称「{name}」已存在")
        row = JenkinsInstance(
            instance_name=name,
            base_url=model.base_url,
            credential_binding_id=model.credential_binding_id,
            enabled=model.enabled,
            remark=model.remark,
            create_by=operator,
            update_by=operator,
        )
        await JenkinsInstanceDao.add_instance(db, row)
        logger.info(f"Jenkins 实例已新增: instance_id={row.instance_id}，operator={operator}")
        return "新增成功"

    @staticmethod
    async def delete_instance(db: AsyncSession, instance_id: int) -> str:
        """逻辑删除实例并清理其审计记录。"""
        row = await JenkinsInstanceDao.get_instance(db, instance_id)
        if not row:
            raise ValueError("实例不存在或已删除")
        await JenkinsInstanceDao.delete_instance(db, row)
        await JenkinsInstanceDao.delete_audits(db, instance_id)
        logger.info(f"Jenkins 实例已删除: instance_id={instance_id}")
        return "删除成功"

    @staticmethod
    async def test_connection(db: AsyncSession, instance_id: int) -> dict:
        """验证实例连通性与凭证：GET /api/json 校验可读性。"""
        row = await JenkinsInstanceDao.get_instance(db, instance_id)
        if not row:
            raise ValueError("实例不存在或已删除")
        try:
            data = await JenkinsClientService.request_json(
                db, row.base_url, row.credential_binding_id, "/api/json", params={"tree": "mode,useSecurity"}
            )
        except JenkinsClientError as exc:
            return {"success": False, "message": exc.message if hasattr(exc, "message") else str(exc)}
        return {
            "success": True,
            "message": f"连接成功（mode={data.get('mode', '-')}，useSecurity={data.get('useSecurity', '-')}）",
        }
