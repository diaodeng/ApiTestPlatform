"""配置任务运行报告归档服务。

报告只读取：
    configuration_task_run -> configuration_task_run_stage -> configuration_task_artifact -> resource_object

Word 文件采用零依赖方式生成：输出 Word 兼容的 HTML（.doc 扩展名），
Word/WPS 可直接打开并另存为 .docx。不引入 python-docx/PIL 等新依赖。
截图类产物（step_screenshot / failure_screenshot）以 Base64 data URI 嵌入
报告正文；单个产物读取失败（Agent 离线/超时）只记日志并降级为清单行，
不阻塞报告生成。

飞书通知复用 utils.message_util.FeiShuHandler 的文本卡片能力，推送失败
只记日志，不影响报告归档结果。
"""

import base64
import hashlib
import html
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from config.database import AsyncSessionLocal
from modules.configuration_task.dao.resource_dao import ResourceDao
from modules.configuration_task.dao.stage_artifact_dao import (
    ConfigurationTaskStageDao,
    TaskArtifactDao,
)
from modules.configuration_task.dao.task_dao import (
    ConfigurationTaskDao,
    ConfigurationTaskRunDao,
    load_json_object,
)
from modules.configuration_task.service.artifact_service import ConfigurationTaskArtifactService

RUN_REPORTS_DIR = Path("storage") / "configuration-task-reports"
# 嵌入报告的截图类产物类型与单图大小上限（1 MiB），防止离线 Agent 拖垮生成。
_EMBED_ARTIFACT_TYPES = {"step_screenshot", "failure_screenshot"}
_EMBED_MAX_FILE_SIZE = 1024 * 1024


@dataclass
class ReportServiceResult:
    """报告操作结果。"""

    is_success: bool
    message: str
    result: Any = None


def _dumps(value) -> str:
    """序列化为紧凑 JSON。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class ConfigurationTaskReportService:
    """运行报告生成与归档。"""

    # ---------- 报告生成 ----------

    @classmethod
    async def generate_run_report(
        cls,
        task_run_id: int,
        current_user,
        notify_feishu: bool = False,
    ) -> ReportServiceResult:
        """生成运行报告并登记为产物；DB 段在事件循环内 await 完成。

        报告是后台归档动作：使用独立 AsyncSessionLocal 会话，与请求事务解耦；
        文件写入保留在本地磁盘（快操作），飞书通知已异步化。
        """
        user = getattr(current_user, "user", None)
        operator = user.user_name if user else "system"
        report_payload = await cls._generate_report(task_run_id, operator)
        if isinstance(report_payload, str):
            return ReportServiceResult(False, report_payload)
        if notify_feishu:
            await cls._notify_feishu(task_run_id, report_payload)
        return ReportServiceResult(True, "报告归档成功", report_payload)

    @classmethod
    async def _generate_report(cls, task_run_id: int, operator: str):
        """异步生成报告：读取运行/阶段/产物数据，写 Word 兼容文件并登记资源+产物。"""
        async with AsyncSessionLocal() as db:
            run = await ConfigurationTaskRunDao.get_run(db, task_run_id)
            if not run:
                return "运行记录不存在"
            task = await ConfigurationTaskDao.get_task(db, run.task_id)
            stages = await ConfigurationTaskStageDao.list_run_stages(db, task_run_id)
            artifacts = await TaskArtifactDao.list_artifacts(db, task_run_id)
            # 截图类产物正文按需取回（Agent file_read），供报告正文嵌图。
            embedded_images = await cls._load_embedded_images(db, artifacts)

            report_html = cls._build_report_html(
                task_name=task.task_name if task else str(run.task_id),
                run=run,
                stages=stages,
                artifacts=artifacts,
                embedded_images=embedded_images,
            )
            file_name = f"配置任务报告-{task_run_id}.doc"
            content = report_html.encode("utf-8")
            sha256 = hashlib.sha256(content).hexdigest()
            size = len(content)

            # 报告文件保存在服务端本地目录，资源以 server 侧执行侧登记。
            RUN_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            object_key = f"reports/{task_run_id}/{sha256[:16]}"
            report_path = RUN_REPORTS_DIR / f"{task_run_id}_{sha256[:16]}.doc"
            if not report_path.exists():
                report_path.write_bytes(content)

            existing = await ResourceDao.get_by_identity(db, "server", object_key, 1)
            if existing:
                resource = existing
            else:
                now = datetime.now()
                try:
                    resource = await ResourceDao.add_resource(
                        db,
                        {
                            "provider_type": "report",
                            "provider_execution_side": "server",
                            "agent_code": "server",
                            "object_key": object_key,
                            "original_file_name": file_name,
                            "mime_type": "application/msword",
                            "file_size": size,
                            "checksum_algorithm": "sha256",
                            "sha256": sha256,
                            "version": 1,
                            "status": "READY",
                            "create_by": operator,
                            "create_time": now,
                            "update_by": operator,
                            "update_time": now,
                            "last_audit_at": now,
                            "audit_message": "运行报告归档登记",
                            "remark": f"report_path={report_path.name}",
                        },
                    )
                    await db.commit()
                except Exception as exc:
                    await db.rollback()
                    logger.warning(f"报告资源登记冲突，回查已有记录: task_run_id={task_run_id}, error={exc}")
                    resource = await ResourceDao.get_by_identity(db, "server", object_key, 1)
                    if not resource:
                        return "报告资源登记失败"

            artifact = await ConfigurationTaskArtifactService.register_report_artifact(
                db, task_run_id, resource, operator
            )
            logger.info(
                f"运行报告归档完成: task_run_id={task_run_id}, artifact_id={artifact.artifact_id}, size={size}"
            )
            return {
                "taskRunId": str(task_run_id),
                "artifactId": str(artifact.artifact_id),
                "resourceId": str(resource.resource_id),
                "fileName": file_name,
                "fileSize": size,
                "sha256": sha256,
            }

    @classmethod
    async def _load_embedded_images(cls, db, artifacts: list) -> dict[int, str]:
        """取回截图类产物正文并转为 Base64 data URI，供报告嵌图。

        逐图读取：单图失败（Agent 离线/超时/超过大小上限）跳过并记日志，
        报告中该图降级为清单行，不影响其他图与报告生成。
        """
        from modules.configuration_task.service.resource_extended_service import (
            ResourceDownloadError,
            ResourceExtendedService,
        )

        embedded: dict[int, str] = {}
        for item in artifacts:
            if (item.artifact_type or "") not in _EMBED_ARTIFACT_TYPES:
                continue
            if int(item.file_size or 0) > _EMBED_MAX_FILE_SIZE:
                logger.info(
                    f"报告嵌图跳过超大产物: artifact_id={item.artifact_id}, size={item.file_size}"
                )
                continue
            resource = await ResourceDao.get_resource(db, item.resource_id)
            if not resource:
                continue
            if item.availability_status and item.availability_status != "ONLINE":
                # 登记时探测超时标记为 AGENT_OFFLINE 的产物，Agent 回线后文件其实还在；
                # 嵌图前先重探测自愈（与预览/下载访问链路同一实现），恢复失败才降级为清单行。
                from modules.configuration_task.service.artifact_access_service import (
                    ConfigurationTaskArtifactAccessService,
                )

                reprobe = await ConfigurationTaskArtifactAccessService.reprobe_offline_artifact(
                    db, item, resource
                )
                if reprobe:
                    item.availability_status = "ONLINE"
                else:
                    logger.info(
                        f"报告嵌图跳过不可取回产物（重探测未恢复）: artifact_id={item.artifact_id}, "
                        f"status={item.availability_status}"
                    )
                    continue
            try:
                content = await ResourceExtendedService.read_resource_content(
                    db, resource, "report-generator"
                )
            except ResourceDownloadError as exc:
                logger.warning(
                    f"报告嵌图读取失败，产物降级为清单行: artifact_id={item.artifact_id}, error_code={exc.code}"
                )
                continue
            except Exception as exc:  # noqa: BLE001 单图失败不影响报告
                logger.warning(f"报告嵌图读取异常，产物降级为清单行: artifact_id={item.artifact_id}, error={exc}")
                continue
            mime = item.mime_type or resource.mime_type or "image/png"
            embedded[item.artifact_id] = f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"
        return embedded

    @classmethod
    def _build_report_html(
        cls,
        task_name: str,
        run,
        stages: list,
        artifacts: list,
        embedded_images: dict[int, str] | None = None,
    ) -> str:
        """组装 Word 兼容 HTML 报告正文；截图产物以 Base64 嵌入正文。"""
        escape = html.escape
        embedded_images = embedded_images or {}

        def _stage_rows() -> str:
            if not stages:
                return "<tr><td colspan='5'>未声明阶段（单阶段全量执行）</td></tr>"
            return "".join(
                f"<tr><td>{stage.stage_order}</td><td>{escape(stage.stage_key)}</td>"
                f"<td>{escape(stage.stage_name)}</td><td>{escape(stage.mode)}</td>"
                f"<td>{escape(stage.status)}</td></tr>"
                for stage in stages
            )

        def _artifact_rows() -> str:
            if not artifacts:
                return "<tr><td colspan='4'>无产物</td></tr>"
            return "".join(
                f"<tr><td>{escape(item.artifact_type)}</td><td>{escape(item.original_file_name)}</td>"
                f"<td>{item.resource_id}</td><td>{item.file_size}</td></tr>"
                for item in artifacts
            )

        result_payload = load_json_object(run.result_json) or {}
        steps_summary = result_payload.get("steps")
        step_count = len(steps_summary) if isinstance(steps_summary, list) else 0

        # 截图证据段落：按产物登记顺序嵌入 base64 图片；未取回的图列占位说明。
        evidence_blocks: list[str] = []
        for item in artifacts:
            if (item.artifact_type or "") not in _EMBED_ARTIFACT_TYPES:
                continue
            title = escape(f"{item.original_file_name or item.artifact_type}（资源ID {item.resource_id}）")
            data_uri = embedded_images.get(item.artifact_id)
            if data_uri:
                evidence_blocks.append(
                    f"<div style='margin:8px 0;'><p style='font-size:12px;color:#555;'>{title}</p>"
                    f"<img src=\"{data_uri}\" style='max-width:900px;' /></div>"
                )
            else:
                evidence_blocks.append(
                    f"<div style='margin:8px 0;'><p style='font-size:12px;color:#999;'>{title}"
                    f" —— 截图未能取回（Agent 离线或文件不可用），可稍后在产物列表中下载</p></div>"
                )
        evidence_section = (
            "".join(f"<div>{block}</div>" for block in evidence_blocks)
            if evidence_blocks
            else "<p>本次运行没有截图类产物。</p>"
        )

        return f"""<html xmlns:o="urn:schemas-microsoft-com:office:office"
xmlns:w="urn:schemas-microsoft-com:office:word"
xmlns="http://www.w3.org/TR/REC-html40">
<head><meta charset="utf-8"><title>配置任务运行报告</title></head>
<body>
<h1>配置任务运行报告</h1>
<h2>运行信息</h2>
<table border="1" cellspacing="0" cellpadding="4">
<tr><td>任务名称</td><td>{escape(task_name)}</td></tr>
<tr><td>运行ID</td><td>{run.task_run_id}</td></tr>
<tr><td>版本号</td><td>v{run.version_no}</td></tr>
<tr><td>执行Agent</td><td>{escape(run.agent_code)}</td></tr>
<tr><td>状态</td><td>{escape(run.status)}</td></tr>
<tr><td>开始时间</td><td>{run.started_at or "-"}</td></tr>
<tr><td>结束时间</td><td>{run.ended_at or "-"}</td></tr>
<tr><td>时长(毫秒)</td><td>{run.duration_ms}</td></tr>
<tr><td>步骤数</td><td>{step_count}</td></tr>
<tr><td>错误信息</td><td>{escape(run.error_message or "-")}</td></tr>
</table>
<h2>阶段执行</h2>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>顺序</th><th>阶段标识</th><th>名称</th><th>模式</th><th>状态</th></tr>
{_stage_rows()}
</table>
<h2>截图证据</h2>
{evidence_section}
<h2>产物清单</h2>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>类型</th><th>文件名</th><th>资源ID</th><th>大小(字节)</th></tr>
{_artifact_rows()}
</table>
<p>报告生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
</body></html>"""

    # ---------- 飞书通知 ----------

    @classmethod
    async def _notify_feishu(cls, task_run_id: int, report_payload: dict[str, Any]) -> None:
        """推送报告完成通知到飞书机器人；失败只记日志。"""
        try:
            from config.env import FeishuBotConfig
            from module_hrm.entity.vo.push_vo import FeishuRobotModel
            from utils.message_util import FeiShuHandler

            robot = FeiShuHandler(
                FeishuRobotModel(
                    url=FeishuBotConfig.feishu_bot_token,
                    secret=FeishuBotConfig.feishu_bot_key,
                    push=FeishuBotConfig.feishu_bot_push,
                )
            )
            content = (
                f"配置任务运行报告已归档\n"
                f"运行ID：{report_payload.get('taskRunId')}\n"
                f"报告文件：{report_payload.get('fileName')}\n"
                f"大小：{report_payload.get('fileSize')} 字节"
            )
            # push_async 内部会调用 content_text 组装卡片，这里传纯文本。
            await robot.push_async(content)
            logger.info(f"配置任务报告飞书通知已推送: task_run_id={task_run_id}")
        except Exception as exc:
            logger.warning(f"配置任务报告飞书通知推送失败（不影响归档）: task_run_id={task_run_id}, error={exc}")
