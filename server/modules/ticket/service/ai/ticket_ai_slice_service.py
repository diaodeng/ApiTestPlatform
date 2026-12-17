"""工单 AI 分析拆分子任务服务（阶段三）。

职责边界：只做"拆分规划 → 子任务编排 → 状态聚合 → 结果汇总"的调度壳逻辑，
不承载任何 codex 执行、prompt 组装细节或仓库解析（这些仍归主分析服务）。
子任务与汇总任务复用 TicketAiAnalysisService 的现有执行链路（_process_task），
本服务只负责创建任务行、下发与终态聚合。

层级模型（ticket_ai_analysis_task 复用，无新表）：
- 主任务（调度壳）：parent_task_id IS NULL 且 analysis_context.slicePlan 存在；
  status 由子任务状态聚合得出，analysis_result 存汇总任务产物（前端展示这个）。
  主任务第一轮是"规划轮"：正常派发给 Agent 但不跑 codex 取证，只完成日志
  下载/解压/manifest 生成后回传清单（服务端创建时拿不到压缩包内容，拆分
  规划必须等 manifest）；内容不足不拆时主任务自动回落普通分析（日志已缓存）。
- 子任务：parent_task_id=主任务ID，slice_no=1..N，真实跑 codex 取证。
- 汇总任务：parent_task_id=主任务ID，slice_no=0，跑 codex 结论合并。
- 传统单任务：parent_task_id IS NULL 且无 slicePlan，走原链路零改动。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from module_admin.dao.config_dao import ConfigDao
from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask
from modules.ticket.enums.ticket_enums import TicketAiAnalysisStatus
from utils.log_util import logger
from utils.snowflake import snowIdWorker

# 拆分配置键（sys_config，保存配置后对新任务立即生效）。
CONFIG_SLICE_ENABLED = "ticket.ai.slice.enabled"
CONFIG_SLICE_MAX_SLICES = "ticket.ai.slice.maxSlices"
CONFIG_SLICE_MIN_BYTES_TO_SLICE = "ticket.ai.slice.minBytesToSlice"
CONFIG_SLICE_SINGLE_FILE_MAX_BYTES = "ticket.ai.slice.singleFileMaxBytes"

DEFAULT_SLICE_ENABLED = False
DEFAULT_SLICE_MAX_SLICES = 4
DEFAULT_SLICE_MIN_BYTES_TO_SLICE = 61440  # 60KB：内容总量低于此值不拆
DEFAULT_SLICE_SINGLE_FILE_MAX_BYTES = 153600  # 150KB：单文件超此值按时间窗二分

# 汇总任务 slice_no 固定为 0（排序时天然在最前，聚合判断用 != 0 区分）。
MERGE_SLICE_NO = 0

# 数据库字段长度护栏：status_desc/error_message 为 varchar(200)，prompt_text 为 Text 不限长。
# 合并片 slice_target 可能拼接十几个文件名（实测 16 文件 388 字符），落库前统一截断。
DB_SHORT_FIELD_LIMIT = 190

# 主任务状态描述（聚合态，前端任务列表直接可读）。
AGG_STATUS_DESC = {
    TicketAiAnalysisStatus.CREATED.value: "拆分调度中",
    TicketAiAnalysisStatus.RUNNING.value: "子任务执行中",
    TicketAiAnalysisStatus.SUCCESS.value: "分析成功",
    TicketAiAnalysisStatus.FAILED.value: "分析失败",
    TicketAiAnalysisStatus.CANCELED.value: "已取消",
}

# sliceRole 枚举：planning=主任务规划轮（Agent 只出 manifest，不跑取证）；
# forensic=子任务取证；merge=汇总合并。
SLICE_ROLE_PLANNING = "planning"
SLICE_ROLE_FORENSIC = "forensic"
SLICE_ROLE_MERGE = "merge"

# 子任务取证结果文件名（Agent 工作区内，回传时读取后入库 analysis_result）。
SLICE_FINDINGS_FILENAME = "findings.json"
# 主任务规划轮结果文件名（Agent 生成 manifest 概要后写入并回传）。
SLICE_PLAN_RESULT_FILENAME = "slice_plan_result.json"


@dataclass
class SlicePlanItem:
    """单个子任务的拆分计划项。"""

    slice_no: int
    slice_target: str  # 日志文件名或主题名
    slice_scope: str  # file=按文件 | topic=按主题
    content_bytes: int  # 该片内容规模（规划与审计用）
    summary: str  # 该片内容摘要说明（写入子任务 prompt）


class TicketAiSliceService:
    """工单 AI 分析拆分编排服务（阶段三调度壳）。"""

    # ------------------------------------------------------------------
    # 配置读取
    # ------------------------------------------------------------------

    @classmethod
    def _get_config_text(cls, db: Session, config_key: str, default: str) -> str:
        """读 sys_config 文本值（同步链路；异步链路任务创建前已分流，聚合走同步执行链）。"""
        row = ConfigDao.get_config_detail_by_key_sync(db, config_key)
        return str(row.config_value).strip() if row and row.config_value not in (None, "") else default

    @classmethod
    def is_slice_enabled(cls, db: Session) -> bool:
        """拆分总开关是否开启（同步链路）。"""
        return cls._get_config_text(db, CONFIG_SLICE_ENABLED, "").strip().lower() in ("true", "1", "yes", "on")

    @classmethod
    async def is_slice_enabled_async(cls, db: Any) -> bool:
        """拆分总开关是否开启（异步链路；任务创建入口为 async session）。"""
        row = await ConfigDao.get_config_detail_by_key(db, CONFIG_SLICE_ENABLED)
        raw = str(row.config_value or "") if row else ""
        return str(raw).strip().lower() in ("true", "1", "yes", "on")

    # ------------------------------------------------------------------
    # 配置聚合读写（配置卡 UI 用；四个独立 sys_config 键）
    # ------------------------------------------------------------------

    # 配置默认值（读取缺失时回显，不主动落库）
    SLICE_CONFIG_DEFAULTS = {
        "enabled": False,
        "maxSlices": DEFAULT_SLICE_MAX_SLICES,
        "minBytesToSlice": DEFAULT_SLICE_MIN_BYTES_TO_SLICE,
        "singleFileMaxBytes": DEFAULT_SLICE_SINGLE_FILE_MAX_BYTES,
    }

    @classmethod
    async def get_slice_config_async(cls, db: Any) -> dict[str, Any]:
        """
        读取拆分配置聚合视图（配置卡 UI 用）。
        :param db: 异步数据库会话
        :return: {"enabled": bool, "maxSlices": int, "minBytesToSlice": int, "singleFileMaxBytes": int}
        """
        from module_admin.dao.config_dao import ConfigDao
        result = dict(cls.SLICE_CONFIG_DEFAULTS)
        cast_map = (
            ("enabled", CONFIG_SLICE_ENABLED, "bool"),
            ("maxSlices", CONFIG_SLICE_MAX_SLICES, "int"),
            ("minBytesToSlice", CONFIG_SLICE_MIN_BYTES_TO_SLICE, "int"),
            ("singleFileMaxBytes", CONFIG_SLICE_SINGLE_FILE_MAX_BYTES, "int"),
        )
        for key, config_key, cast in cast_map:
            row = await ConfigDao.get_config_detail_by_key(db, config_key)
            raw = str(getattr(row, "config_value", "") or "").strip() if row else ""
            if not raw:
                continue
            if cast == "bool":
                result[key] = raw.lower() in ("true", "1", "yes", "on")
            else:
                try:
                    result[key] = int(float(raw))
                except (TypeError, ValueError):
                    pass
        # maxSlices 与执行链同口径收敛 2~6
        result["maxSlices"] = max(2, min(int(result["maxSlices"]), 6))
        return result

    @classmethod
    async def save_slice_config_async(cls, db: Any, config: dict[str, Any], operator_name: str = "") -> dict[str, Any]:
        """
        保存拆分配置（四个独立 sys_config 键 upsert）。
        :param db: 异步数据库会话
        :param config: 前端提交配置（enabled/maxSlices/minBytesToSlice/singleFileMaxBytes）
        :param operator_name: 操作人
        :return: 保存后的规范化配置
        """
        from module_admin.dao.config_dao import ConfigDao
        from module_admin.entity.do.config_do import SysConfig

        max_slices = int(config.get("maxSlices") or cls.SLICE_CONFIG_DEFAULTS["maxSlices"])
        max_slices = max(2, min(max_slices, 6))
        min_bytes = int(config.get("minBytesToSlice") or cls.SLICE_CONFIG_DEFAULTS["minBytesToSlice"])
        single_max = int(config.get("singleFileMaxBytes") or cls.SLICE_CONFIG_DEFAULTS["singleFileMaxBytes"])
        enabled = bool(config.get("enabled"))
        if min_bytes <= 0 or single_max <= 0:
            raise ValueError("拆分阈值必须为正整数")
        values = {
            CONFIG_SLICE_ENABLED: ("工单AI分析拆分开关", "true" if enabled else "false"),
            CONFIG_SLICE_MAX_SLICES: ("工单AI分析拆分最大子任务数", str(max_slices)),
            CONFIG_SLICE_MIN_BYTES_TO_SLICE: ("工单AI分析拆分最小内容量", str(min_bytes)),
            CONFIG_SLICE_SINGLE_FILE_MAX_BYTES: ("工单AI分析拆分单文件切分阈值", str(single_max)),
        }
        now = datetime.now()
        operator = operator_name or "system"
        for config_key, (config_name, config_value) in values.items():
            row = await ConfigDao.get_config_detail_by_key(db, config_key)
            if row:
                row.config_value = config_value
                row.config_type = "Y"
                row.update_by = operator
                row.update_time = now
            else:
                db.add(
                    SysConfig(
                        config_name=config_name,
                        config_key=config_key,
                        config_value=config_value,
                        config_type="Y",
                        create_by=operator,
                        create_time=now,
                        update_by=operator,
                        update_time=now,
                        remark=f"{config_name}（拆分链路阶段三）",
                    )
                )
        await db.commit()
        logger.info(
            f"工单AI分析拆分配置已保存: operator={operator}, enabled={enabled}, maxSlices={max_slices}, "
            f"minBytesToSlice={min_bytes}, singleFileMaxBytes={single_max}"
        )
        return {
            "enabled": enabled,
            "maxSlices": max_slices,
            "minBytesToSlice": min_bytes,
            "singleFileMaxBytes": single_max,
        }

    @classmethod
    def _get_max_slices(cls, db: Session) -> int:
        """最大子任务数（2~6 之间收敛，非法值回退默认 4）。"""
        raw = cls._get_config_text(db, CONFIG_SLICE_MAX_SLICES, str(DEFAULT_SLICE_MAX_SLICES))
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_SLICE_MAX_SLICES
        return max(2, min(value, 6))

    @classmethod
    def _get_min_bytes_to_slice(cls, db: Session) -> int:
        """不拆分阈值（内容总量低于此值直接走单任务）。"""
        raw = cls._get_config_text(db, CONFIG_SLICE_MIN_BYTES_TO_SLICE, str(DEFAULT_SLICE_MIN_BYTES_TO_SLICE))
        try:
            return int(raw)
        except (TypeError, ValueError):
            return DEFAULT_SLICE_MIN_BYTES_TO_SLICE

    @classmethod
    def _get_single_file_max_bytes(cls, db: Session) -> int:
        """单文件二次切分阈值。"""
        raw = cls._get_config_text(db, CONFIG_SLICE_SINGLE_FILE_MAX_BYTES, str(DEFAULT_SLICE_SINGLE_FILE_MAX_BYTES))
        try:
            return int(raw)
        except (TypeError, ValueError):
            return DEFAULT_SLICE_SINGLE_FILE_MAX_BYTES

    # ------------------------------------------------------------------
    # 拆分规划
    # ------------------------------------------------------------------

    @classmethod
    def build_slice_plan(cls, db: Session, source_manifest: dict[str, Any] | None) -> list[SlicePlanItem] | None:
        """
        依据日志清单生成拆分计划。

        规划规则（与方案对齐）：
        - manifest 缺失或内容总量 < minBytesToSlice：返回 None（走单任务）；
        - 按文件切：manifest 中每个文件一片；小文件（相邻合计 < 30KB）合并一片；
        - 文件数超过 maxSlices：剩余文件合并为"其余文件"片；
        - 单文件超过 singleFileMaxBytes：该文件独立成片并标记待二分（时间窗二分
          由 Agent 侧按片内行数执行，服务端只下发标记）。
        :param db: 数据库会话
        :param source_manifest: source_logs_manifest.json 解析结果（可为 None）
        :return: 拆分计划项列表；不拆返回 None
        """
        if not isinstance(source_manifest, dict):
            return None
        files = source_manifest.get("files") or []
        if not isinstance(files, list) or not files:
            return None
        # 归一化文件条目：name + bytes
        entries: list[tuple[str, int]] = []
        for item in files:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("fileName") or "").strip()
                size = item.get("bytes") or item.get("size") or item.get("length") or 0
            elif isinstance(item, str):
                name, size = item.strip(), 0
            else:
                continue
            if name:
                entries.append((name, int(size) if isinstance(size, (int, float)) else 0))
        if not entries:
            return None
        total_bytes = sum(size for _, size in entries)
        if total_bytes < cls._get_min_bytes_to_slice(db):
            return None
        max_slices = cls._get_max_slices(db)
        single_file_max = cls._get_single_file_max_bytes(db)
        merge_group_bytes = 30 * 1024  # 相邻小文件合并阈值

        slices: list[SlicePlanItem] = []
        # 优先切大文件：超过 singleFileMaxBytes 的文件独立成片（slice_scope=file）
        big_files = [(n, s) for n, s in entries if s >= single_file_max]
        small_files = [(n, s) for n, s in entries if s < single_file_max]
        for name, size in big_files:
            slices.append(
                SlicePlanItem(
                    slice_no=0,  # 占位，最后统一编号
                    slice_target=name,
                    slice_scope="file",
                    content_bytes=size,
                    summary=f"大文件独立取证（{size} 字节，需按时间窗分段检索）",
                )
            )
        # 小文件按相邻合并，组内合计尽量不超 merge_group_bytes
        group: list[str] = []
        group_bytes = 0

        def flush_group() -> None:
            nonlocal group, group_bytes
            if group:
                joined = " + ".join(group)
                slices.append(
                    SlicePlanItem(
                        slice_no=0,
                        slice_target=joined,
                        slice_scope="file",
                        content_bytes=group_bytes,
                        summary=f"小文件合并取证（{joined}）",
                    )
                )
                group, group_bytes = [], 0

        for name, size in small_files:
            if group and group_bytes + size > merge_group_bytes:
                flush_group()
            group.append(name)
            group_bytes += size
        flush_group()

        # 片数收敛到 maxSlices：超出部分合并为"其余文件"片
        if len(slices) > max_slices:
            head = slices[: max_slices - 1]
            tail = slices[max_slices - 1 :]
            tail_names = " + ".join(s.slice_target for s in tail)
            tail_bytes = sum(s.content_bytes for s in tail)
            slices = head + [
                SlicePlanItem(
                    slice_no=0,
                    slice_target=tail_names,
                    slice_scope="file",
                    content_bytes=tail_bytes,
                    summary=f"其余文件合并取证（{tail_names}）",
                )
            ]
        # 统一编号 1..N
        for idx, item in enumerate(slices, start=1):
            item.slice_no = idx
        return slices

    # ------------------------------------------------------------------
    # 主任务 + 子任务创建
    # ------------------------------------------------------------------

    @staticmethod
    def is_valid_forensic_result(result: Any) -> bool:
        """校验取证产物的层级结构，正常执行与迟到恢复共用此契约。"""
        if not isinstance(result, dict):
            return False
        slices = result.get("slices")
        if not isinstance(slices, list) or not slices:
            return False
        for segment in slices:
            if not isinstance(segment, dict) or not isinstance(segment.get("findings"), list):
                return False
            for finding in segment["findings"]:
                if (
                    not isinstance(finding, dict)
                    or not isinstance(finding.get("summary"), str)
                    or not finding["summary"].strip()
                ):
                    return False
        return True

    @classmethod
    def _inherit_parent_context(cls, parent_task: TicketAiAnalysisTask, extra: dict[str, Any]) -> dict[str, Any]:
        """
        构建层级任务上下文：继承主任务配置快照（Provider/模型/MCP/提示词层等
        派发必需键），追加层级元数据；剥离主任务规划轮专属键。

        ⚠️必须整份继承：_load_workspace_context_payload 重建链路只从
        analysis_context 快照恢复 selectedAiProviderCode/workerRuntimeConfig
        等用户配置键，缺失会导致 worker 无 Provider 凭证可用。
        :param parent_task: 主任务行
        :param extra: 层级元数据（sliceItem 等）
        :return: 层级任务 analysis_context
        """
        inherited = dict(parent_task.analysis_context) if isinstance(parent_task.analysis_context, dict) else {}
        # 主任务规划轮专属键不下传（sliceRole 由 parent_task_id+slice_no 推导，sliceManifest 只归主任务）
        inherited.pop("sliceRole", None)
        inherited.pop("sliceManifest", None)
        inherited.update(extra)
        return inherited

    @classmethod
    def create_slice_family(
        cls,
        db: Session,
        parent_task: TicketAiAnalysisTask,
        slice_plan: list[SlicePlanItem],
    ) -> list[TicketAiAnalysisTask]:
        """
        依据拆分计划在主任务下创建 N 个子任务行（状态 created，不立即下发）。

        子任务行复制主任务的仓库/版本/工作区字段；片元数据写入
        analysis_context.sliceItem（派发时按片组装取证 prompt 的唯一来源）；
        prompt_text 记录该片计划摘要（可读性用途，真实 prompt 派发前重算）。
        :param db: 数据库会话
        :param parent_task: 主任务行（调度壳）
        :param slice_plan: 拆分计划
        :return: 创建的子任务列表
        """
        now = datetime.now()
        created: list[TicketAiAnalysisTask] = []
        for item in slice_plan:
            child = TicketAiAnalysisTask(
                task_id=snowIdWorker.get_id(),
                ticket_id=parent_task.ticket_id,
                project_id=parent_task.project_id,
                mapping_id=parent_task.mapping_id,
                project_name=parent_task.project_name,
                version_id=parent_task.version_id,
                repo_url=parent_task.repo_url,
                branch_name=parent_task.branch_name,
                local_repo_path=parent_task.local_repo_path,
                workspace_root=parent_task.workspace_root,
                workspace_path=parent_task.workspace_path,
                prompt_path=parent_task.prompt_path,
                result_path=parent_task.result_path,
                status=TicketAiAnalysisStatus.CREATED.value,
                status_desc=cls._clip_db_text(f"子任务{item.slice_no}待执行：{item.slice_target}"),
                prompt_text=item.summary,
                # 片元数据快照 + 主任务配置继承：派发链按 sliceItem 组装取证
                # prompt 与 slicePlan 契约；配置快照整份继承保证 worker 凭证可用
                analysis_context=cls._inherit_parent_context(
                    parent_task,
                    {
                        "sliceItem": {
                            "sliceNo": item.slice_no,
                            "sliceTarget": item.slice_target,
                            "sliceScope": item.slice_scope,
                            "contentBytes": item.content_bytes,
                            "summary": item.summary,
                        }
                    },
                ),
                source_log_pull_record_id=parent_task.source_log_pull_record_id,
                source_log_view_mode=parent_task.source_log_view_mode,
                parent_task_id=parent_task.task_id,
                slice_no=item.slice_no,
                submitted_by_id=None,
                submitted_by_name="system(slice)",
                create_by=parent_task.create_by,
                create_time=now,
                update_time=now,
            )
            TicketAiDao.add_task(db, child)
            created.append(child)
            logger.info(
                f"AI拆分任务[{parent_task.task_id}] 子任务{item.slice_no}已创建: "
                f"task_id={child.task_id}, target={item.slice_target}"
            )
        return created

    # ------------------------------------------------------------------
    # 规划轮结果处理（主任务第一轮：Agent 回传 manifest 概要后调用）
    # ------------------------------------------------------------------

    @classmethod
    def handle_planning_result(
        cls, db: Session, parent_task: TicketAiAnalysisTask, *, queue_task: Callable[[int], None]
    ) -> str:
        """
        主任务规划轮结果处理：读回传 manifest 概要 → 拆分规划 → 创建并派发子任务。

        分流规则：
        - 回传 slice_plan_result.json（含 files 概要）且拆分量达标 → 创建 N 个
          子任务并逐个 queue_task 派发，主任务转 running；
        - manifest 缺失/内容不足/规划结果为空 → 主任务回落普通单任务分析
          （日志已由规划轮下载缓存，回落轮直接复用工作区）。
        :param db: 数据库会话
        :param parent_task: 主任务行（规划轮已成功）
        :return: 处理动作 "sliced"（已拆分派发）| "fallback"（回落单任务）
        """
        parent_task_id = parent_task.task_id
        # 规划轮把 manifest 概要写进任务 analysis_context.sliceManifest 段
        # （回传写回点在主分析服务成功分支按 slicePlan 角色分流处理）。
        context = parent_task.analysis_context if isinstance(parent_task.analysis_context, dict) else {}
        manifest_summary = context.get("sliceManifest")
        slice_plan = cls.build_slice_plan(db, manifest_summary if isinstance(manifest_summary, dict) else None)
        if not slice_plan:
            logger.info(
                f"AI拆分任务[{parent_task_id}] 规划轮结论不满足拆分条件，回落普通单任务分析"
            )
            cls._mark_parent(
                db,
                parent_task,
                TicketAiAnalysisStatus.CREATED.value,
                "内容量不足不拆分，回落单任务分析",
            )
            db.commit()
            return "fallback"
        children = cls.create_slice_family(db, parent_task, slice_plan)
        cls._mark_parent(
            db,
            parent_task,
            TicketAiAnalysisStatus.RUNNING.value,
            f"拆分完成（{len(children)} 个子任务），子任务执行中",
        )
        db.commit()
        # 子任务逐个入队（真实并发度由服务端总并发闸门与 Agent 本机信号量共同收敛）
        for child in children:
            queue_task(child.task_id)
        logger.info(
            f"AI拆分任务[{parent_task_id}] 已创建并派发 {len(children)} 个子任务: "
            f"task_ids={[c.task_id for c in children]}"
        )
        return "sliced"

    # ------------------------------------------------------------------
    # 状态聚合（子任务终态回调入口）
    # ------------------------------------------------------------------

    @classmethod
    def reopen_parent_for_retry(cls, db: Session, parent_task_id: int) -> bool:
        """显式重试层级任务时重开失败父任务；与子任务重置同事务提交，不改成功或取消态。"""
        parent = TicketAiDao.get_task_by_id_for_update(db, parent_task_id)
        if parent is None or parent.status != TicketAiAnalysisStatus.FAILED.value:
            logger.info(f"AI层级重试不重开父任务: parent_task_id={parent_task_id}, reason=父任务非失败态")
            return False
        context = parent.analysis_context if isinstance(parent.analysis_context, dict) else {}
        if context.get("sliceRole") != SLICE_ROLE_PLANNING:
            logger.info(f"AI层级重试不重开父任务: parent_task_id={parent_task_id}, reason=父任务已回落普通分析")
            return False
        cls._mark_parent(db, parent, TicketAiAnalysisStatus.RUNNING.value, "层级任务重试中")
        logger.info(f"AI层级任务显式重试，失败父任务已重开: parent_task_id={parent_task_id}")
        return True

    @classmethod
    def finalize_task_terminal(
        cls, db: Session, task: TicketAiAnalysisTask, *, queue_task: Callable[[int], None]
    ) -> None:
        """统一推进层级终态；失败时回滚聚合事务并保留原任务真实终态，交给扫描补偿。"""
        if task.status not in ("success", "failed", "canceled"):
            return
        parent_task_id = getattr(task, "parent_task_id", None)
        try:
            if parent_task_id:
                cls.aggregate_parent_status(db, int(parent_task_id), queue_task=queue_task)
            elif task.status == "canceled":
                cls.cancel_slice_family(db, task.task_id)
            else:
                return
            logger.info(
                f"AI层级任务终态收尾完成: task_id={task.task_id}, "
                f"parent_task_id={parent_task_id}, status={task.status}"
            )
        except Exception as exc:
            db.rollback()
            logger.exception(f"AI层级任务终态收尾失败，等待恢复扫描: task_id={task.task_id}, error={exc}")

    @classmethod
    def aggregate_parent_status(
        cls, db: Session, parent_task_id: int, *, queue_task: Callable[[int], None]
    ) -> dict[str, Any]:
        """
        子任务终态后聚合主任务状态；全部子任务终态且存在成功片时创建汇总任务。

        聚合规则（与方案对齐）：
        - 任一子任务 canceled → 主任务 canceled，并级联取消其余非终态子任务；
        - 子任务仍在跑 → 主任务 running；
        - 全部终态且 ≥1 成功 → 创建汇总任务（slice_no=0），主任务保持 running；
        - 全部失败 → 主任务 failed（聚合各片错误摘要）。
        行锁防护：先 get_task_by_id_for_update 锁主任务行，防止双回调竞态。
        :param db: 数据库会话
        :param parent_task_id: 主任务ID
        :return: 聚合结果 {"action": "running|canceled|failed|merge_created|noop"}
        """
        parent = TicketAiDao.get_task_by_id_for_update(db, parent_task_id)
        if not parent:
            return {"action": "noop", "reason": "parent_not_found"}
        if parent.status == TicketAiAnalysisStatus.CANCELED.value:
            cls._cascade_cancel_children(db, parent_task_id, exclude_final=True)
            db.commit()
            return {"action": "canceled"}
        if parent.status in (
            TicketAiAnalysisStatus.SUCCESS.value,
            TicketAiAnalysisStatus.FAILED.value,
        ):
            # 主任务已终态（并发回调的另一个赢家已聚合过），直接放行
            db.commit()
            return {"action": "noop", "reason": "parent_final"}
        children = TicketAiDao.list_child_tasks(db, parent_task_id, for_update=True)
        slices = [t for t in children if (t.slice_no or 0) != MERGE_SLICE_NO]
        merge_rows = [t for t in children if (t.slice_no or 0) == MERGE_SLICE_NO]
        now = datetime.now()

        context = parent.analysis_context if isinstance(parent.analysis_context, dict) else {}
        if context.get("sliceRole") != SLICE_ROLE_PLANNING:
            # 零线索回落后仍保留历史子任务，迟到回调不能把普通分析重新变成拆分父任务。
            db.commit()
            return {"action": "noop", "reason": "parent_not_sliced"}
        if not slices:
            db.commit()
            return {"action": "noop", "reason": "no_slices"}

        # 2) 任一子任务被取消（取消语义只来自主任务级联或用户对子任务的手动取消）
        canceled_rows = [
            t for t in children if t.status == TicketAiAnalysisStatus.CANCELED.value
        ]
        if canceled_rows:
            cls._cascade_cancel_children(db, parent_task_id, exclude_final=True)
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.CANCELED.value,
                AGG_STATUS_DESC[TicketAiAnalysisStatus.CANCELED.value],
                error_message=f"子任务被取消: {[t.task_id for t in canceled_rows]}",
                finished_at=now,
            )
            db.commit()
            return {"action": "canceled"}

        # 5) 汇总任务已存在 → 不重复创建（汇总失败重试走现有 retry 链路）
        if merge_rows:
            merge_task = merge_rows[0]
            if merge_task.status in (
                TicketAiAnalysisStatus.SUCCESS.value,
                TicketAiAnalysisStatus.FAILED.value,
                TicketAiAnalysisStatus.CANCELED.value,
            ):
                cls.finalize_parent_on_merge_done(db, merge_task)
                return {"action": "merge_finalized"}
            db.commit()
            return {"action": "merge_exists"}

        # 3) 存在未终态子任务 → 主任务 running
        active = [
            t
            for t in slices
            if t.status
            not in (TicketAiAnalysisStatus.SUCCESS.value, TicketAiAnalysisStatus.FAILED.value)
        ]
        if active:
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.RUNNING.value,
                f"子任务执行中（{len(slices) - len(active)}/{len(slices)} 完成）",
            )
            db.commit()
            return {"action": "running"}

        # 4) 全部子任务终态：按成败分流
        success_rows = [t for t in slices if t.status == TicketAiAnalysisStatus.SUCCESS.value]
        if not success_rows:
            failed_detail = "; ".join(
                f"slice{t.slice_no}({t.error_message or '未知'})" for t in slices if t.error_message
            )
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.FAILED.value,
                AGG_STATUS_DESC[TicketAiAnalysisStatus.FAILED.value],
                error_message=f"全部子任务失败: {failed_detail}",
                finished_at=now,
            )
            db.commit()
            return {"action": "failed"}

        # 5.5) 全部成功片的线索数为 0 → 拆分取证已无意义（汇总注入 0 条线索 +
        # 禁止重扫，只会输出一句话臆测规避终态，INC00002380675 定案）。
        # 回落单任务分析：清掉主任务层级契约标记重新排队，复用规划轮 fallback
        # 口径（工作区/日志缓存保留，单任务带完整上下文可自救重扫）。
        total_findings = 0
        for row in success_rows:
            result = row.analysis_result if isinstance(row.analysis_result, dict) else {}
            for seg in result.get("slices") or []:
                if isinstance(seg, dict) and isinstance(seg.get("findings"), list):
                    total_findings += len(seg.get("findings") or [])
        if total_findings <= 0:
            logger.info(
                f"AI拆分任务[{parent.task_id}] 各成功片线索数均为 0，"
                f"不创建汇总任务，回落单任务分析"
            )
            fb_ctx = (
                parent.analysis_context
                if isinstance(parent.analysis_context, dict)
                else {}
            )
            fb_ctx.pop("sliceRole", None)
            fb_ctx.pop("sliceManifest", None)
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.CREATED.value,
                "取证线索数为 0，回落单任务分析",
            )
            TicketAiDao.update_task(db, parent.task_id, {"analysis_context": fb_ctx})
            db.commit()
            queue_task(parent.task_id)
            return {"action": "fallback"}

        # 6) 创建汇总任务（真实 codex 执行，复用主执行链）
        merge_task = TicketAiAnalysisTask(
            task_id=snowIdWorker.get_id(),
            ticket_id=parent.ticket_id,
            project_id=parent.project_id,
            mapping_id=parent.mapping_id,
            project_name=parent.project_name,
            version_id=parent.version_id,
            repo_url=parent.repo_url,
            branch_name=parent.branch_name,
            local_repo_path=parent.local_repo_path,
            workspace_root=parent.workspace_root,
            workspace_path=parent.workspace_path,
            prompt_path=parent.prompt_path,
            result_path=parent.result_path,
            status=TicketAiAnalysisStatus.CREATED.value,
            status_desc="汇总任务待执行",
            prompt_text="合并各片发现做归因综合",
            # 配置快照整份继承（同子任务口径），保证汇总 worker 凭证可用
            analysis_context=cls._inherit_parent_context(parent, {}),
            source_log_pull_record_id=parent.source_log_pull_record_id,
            source_log_view_mode=parent.source_log_view_mode,
            parent_task_id=parent.task_id,
            slice_no=MERGE_SLICE_NO,
            submitted_by_id=None,
            submitted_by_name="system(merge)",
            create_by=parent.create_by,
            create_time=now,
            update_time=now,
        )
        TicketAiDao.add_task(db, merge_task)
        cls._mark_parent(
            db,
            parent,
            TicketAiAnalysisStatus.RUNNING.value,
            f"子任务完成（{len(success_rows)}/{len(slices)}），汇总任务执行中",
        )
        db.commit()
        logger.info(
            f"AI拆分任务[{parent_task_id}] 子任务全部终态，汇总任务已创建: merge_task_id={merge_task.task_id}"
        )
        # 汇总任务复用主执行链调度（queue_task 带 _active_task_ids 去重，比裸 submit 安全）
        queue_task(merge_task.task_id)
        return {"action": "merge_created", "merge_task_id": merge_task.task_id}

    # ------------------------------------------------------------------
    # 汇总完成回填主任务（汇总任务终态回调入口）
    # ------------------------------------------------------------------

    @classmethod
    def finalize_parent_on_merge_done(cls, db: Session, merge_task: TicketAiAnalysisTask) -> None:
        """
        汇总任务终态后把产物与终态回填主任务（前端展示主任务的 analysis_result）。
        :param db: 数据库会话
        :param merge_task: 汇总任务行（已终态）
        :return: 无
        """
        parent = TicketAiDao.get_task_by_id_for_update(db, merge_task.parent_task_id)
        if not parent:
            return
        if parent.status in (
            TicketAiAnalysisStatus.SUCCESS.value,
            TicketAiAnalysisStatus.FAILED.value,
            TicketAiAnalysisStatus.CANCELED.value,
        ):
            db.commit()
            return
        if merge_task.status not in (TicketAiAnalysisStatus.SUCCESS.value, TicketAiAnalysisStatus.FAILED.value,
                                     TicketAiAnalysisStatus.CANCELED.value):
            db.commit()
            return
        now = datetime.now()
        if merge_task.status == TicketAiAnalysisStatus.CANCELED.value:
            cls._cascade_cancel_children(db, parent.task_id, exclude_final=True)
            cls._mark_parent(db, parent, TicketAiAnalysisStatus.CANCELED.value, "已取消", finished_at=now)
        elif merge_task.status == TicketAiAnalysisStatus.SUCCESS.value:
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.SUCCESS.value,
                AGG_STATUS_DESC[TicketAiAnalysisStatus.SUCCESS.value],
                analysis_result=merge_task.analysis_result,
                error_message=None,
                finished_at=now,
                token_usage={
                    "input": (parent.input_token_count or 0) + (merge_task.input_token_count or 0),
                    "output": (parent.output_token_count or 0) + (merge_task.output_token_count or 0),
                    "total": (parent.total_token_count or 0) + (merge_task.total_token_count or 0),
                },
            )
        else:
            # 汇总失败但子任务有成功发现：主任务失败但保留聚合错误详情（可查子任务重试）
            cls._mark_parent(
                db,
                parent,
                TicketAiAnalysisStatus.FAILED.value,
                "汇总任务失败",
                error_message=f"汇总失败: {merge_task.error_message or '未知'}（子任务发现已保留，可重试汇总）",
                finished_at=now,
            )
        db.commit()

    # ------------------------------------------------------------------
    # 取消级联
    # ------------------------------------------------------------------

    @classmethod
    def cancel_slice_family(cls, db: Session, parent_task_id: int, operator_name: str = "") -> int:
        """
        用户取消主任务：主任务置 canceled 并级联取消全部非终态层级任务。
        :param db: 数据库会话
        :param parent_task_id: 主任务ID
        :param operator_name: 操作人（审计）
        :return: 级联取消的任务数
        """
        now = datetime.now()
        parent = TicketAiDao.get_task_by_id_for_update(db, parent_task_id)
        if not parent:
            return 0
        if parent.status in (TicketAiAnalysisStatus.SUCCESS.value, TicketAiAnalysisStatus.FAILED.value):
            db.commit()
            return 0
        canceled = cls._cascade_cancel_children(db, parent_task_id, exclude_final=True)
        if parent.status == TicketAiAnalysisStatus.CANCELED.value:
            db.commit()
            return canceled
        cls._mark_parent(
            db,
            parent,
            TicketAiAnalysisStatus.CANCELED.value,
            AGG_STATUS_DESC[TicketAiAnalysisStatus.CANCELED.value],
            error_message=f"用户取消（{operator_name or 'unknown'}）级联取消 {canceled} 个层级任务",
            finished_at=now,
        )
        db.commit()
        logger.info(f"AI拆分任务[{parent_task_id}] 用户取消完成，级联取消 {canceled} 个层级任务")
        return canceled

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    @classmethod
    def _cascade_cancel_children(cls, db: Session, parent_task_id: int, *, exclude_final: bool) -> int:
        """级联取消主任务下全部非终态层级任务，返回取消数。"""
        children = TicketAiDao.list_child_tasks(db, parent_task_id)
        final_states = (
            TicketAiAnalysisStatus.SUCCESS.value,
            TicketAiAnalysisStatus.FAILED.value,
            TicketAiAnalysisStatus.CANCELED.value,
        )
        count = 0
        for row in children:
            if exclude_final and row.status in final_states:
                continue
            if row.status in final_states:
                continue
            cls._mark_row(db, row.task_id, TicketAiAnalysisStatus.CANCELED.value, "主任务取消级联")
            count += 1
        return count

    @staticmethod
    def _clip_db_text(text: str | None) -> str | None:
        """
        截断到数据库短字段安全长度（status_desc/error_message varchar(200)）。
        None 原样返回；超长截断并追加省略标记，保证 INSERT/UPDATE 不撞 1406。
        :param text: 原始文本
        :return: 截断后的文本
        """
        if text is None:
            return None
        text = str(text)
        if len(text) <= DB_SHORT_FIELD_LIMIT:
            return text
        return text[: DB_SHORT_FIELD_LIMIT - 3] + "..."

    @classmethod
    def _mark_row(cls, db: Session, task_id: int, status: str, status_desc: str) -> None:
        """更新层级任务状态行（status_desc 超长自动截断）。"""
        TicketAiDao.update_task(
            db,
            task_id,
            {
                "status": status,
                "status_desc": cls._clip_db_text(status_desc),
                "update_time": datetime.now(),
                "finished_at": datetime.now(),
                "active_lock": None,
                "success_fingerprint": None,
            },
        )

    @classmethod
    def _mark_parent(
        cls,
        db: Session,
        parent: TicketAiAnalysisTask,
        status: str,
        status_desc: str,
        *,
        error_message: str | None = None,
        analysis_result: dict[str, Any] | None = None,
        finished_at: datetime | None = None,
        token_usage: dict[str, int] | None = None,
    ) -> None:
        """更新主任务聚合状态行（仅聚合链路调用，注意行锁已持有；短字段超长自动截断）。"""
        data: dict[str, Any] = {
            "status": status,
            "status_desc": cls._clip_db_text(status_desc),
            "update_time": datetime.now(),
        }
        final_states = (TicketAiAnalysisStatus.SUCCESS.value, TicketAiAnalysisStatus.FAILED.value,
                        TicketAiAnalysisStatus.CANCELED.value)
        if status in final_states:
            data["active_lock"] = None
            data["finished_at"] = finished_at or datetime.now()
        else:
            # 规划轮的临时 success 不代表整个拆分族完成，保留主任务去重锁直至真正终态。
            data["active_lock"] = getattr(parent, "request_fingerprint", None)
            data["finished_at"] = None
        if status != TicketAiAnalysisStatus.SUCCESS.value:
            data["success_fingerprint"] = None
        data["error_message"] = cls._clip_db_text(error_message)
        data["error_code"] = None
        if analysis_result is not None:
            data["analysis_result"] = analysis_result
        if finished_at is not None:
            data["finished_at"] = finished_at
        if token_usage:
            data["input_token_count"] = token_usage.get("input")
            data["output_token_count"] = token_usage.get("output")
            data["total_token_count"] = token_usage.get("total")
        TicketAiDao.update_task(db, parent.task_id, data)

    @classmethod
    def build_slice_payload_extension(
        cls,
        slice_role: str,
        parent_task_id: int,
        slice_no: int,
        total: int,
        target: str,
    ) -> dict[str, Any]:
        """
        构建下发 payload 的 slicePlan 扩展段（Agent 侧按 sliceRole 区分规划/取证/汇总）。
        :param slice_role: planning=主任务规划轮 | forensic=子任务取证 | merge=汇总
        :param parent_task_id: 主任务ID
        :param slice_no: 片序号（规划轮为 0，汇总为 0）
        :param total: 子任务总数（规划轮尚未知时为 0）
        :param target: 片目标（文件名或汇总说明）
        :return: slicePlan 字典
        """
        return {
            "parentTaskId": parent_task_id,
            "sliceNo": slice_no,
            "totalSlices": total,
            "sliceRole": slice_role,
            "sliceTarget": target,
        }

    @classmethod
    def build_planning_prompt(cls) -> str:
        """
        构建主任务规划轮 prompt：不跑取证不跑结论，只完成日志下载/解压与
        manifest 生成后回传文件清单概要。

        规划轮执行路径与普通任务一致（同一 workspace 生命周期），区别只在
        Worker 阶段：Agent 检测到 slicePlan.sliceRole=planning 时跳过 codex
        取证，直接读 source_logs_manifest.json 概要写 slice_plan_result.json 回传。
        :return: 规划轮 prompt 文本
        """
        return (
            "你是日志清单规划助手。本任务是拆分链路的主任务规划轮，"
            "不需要执行任何日志取证或归因分析。\n\n"
            "只需要完成：\n"
            "1. 确认工作区 {workspace_path} 下 source_logs_manifest.json 已生成"
            "（日志下载与解压由 Agent 前置阶段自动完成）。\n"
            "2. 读取 manifest，把每个日志文件的文件名与字节数汇总为 JSON 写入 "
            "{workspace_path}/slice_plan_result.json，结构：\n"
            '{"files": [{"name": "文件名", "bytes": 字节数}], "extractDir": "解压目录"}\n'
            "3. 回复一行 JSON："
            '{"status":"ok","planFile":"slice_plan_result.json","fileCount":N}。\n\n'
            "严禁启动 codex 取证，严禁读取日志正文内容。"
        )

    @classmethod
    def build_forensic_prompt(cls, slice_item: SlicePlanItem, total_slices: int) -> str:
        """
        构建子任务取证 prompt（真实入库 task.prompt_text，随派发下发）。

        取证目标：只做"定位与摘录"，产出结构化 findings.json；不做归因结论，
        不写最终 result schema（结论归汇总任务）。吸收阶段1实测教训：
        严禁整文件读入（Get-Content -Raw / cat 整吞），必须用 grep/行窗定位。
        :param slice_item: 拆分计划项
        :param total_slices: 子任务总数
        :return: 取证 prompt 文本
        """
        target_desc = slice_item.slice_target
        return (
            "你是日志取证专家。本任务是拆分取证链路的子任务"
            f"（第 {slice_item.slice_no}/{total_slices} 片），只负责对下列目标做事实定位与摘录。\n\n"
            f"取证目标：{target_desc}\n"
            f"内容规模：约 {slice_item.content_bytes} 字节\n\n"
            "工作方式（必须严格遵守）：\n"
            "1. 工作区 {workspace_path} 下 source_logs/ 目录已就绪，"
            "清单见 source_logs_manifest.json；本片只允许分析取证目标内列出的文件。\n"
            "2. 严禁一次性读入整个文件（禁止 Get-Content -Raw、cat 整文件、"
            "Read 全文）：先用 grep/Select-String 按关键词定位行号，再用行窗"
            "（如 sed -n 'X,Yp' 或 Get-Content -TotalCount/-Tail）摘录片段。\n"
            "3. 每发现一条线索立即追加写入 findings.json，不要攒到最后一次性输出。\n"
            "4. 单次回复只承载小推理短输出：发现即落盘、上下文即抛弃，不做长链推理。\n\n"
            "findings.json 结构（写到 {workspace_path}/findings.json）：\n"
            '{"slices": [{"sliceNo": ' + str(slice_item.slice_no)
            + ', "target": "' + target_desc.replace('"', "'")
            + '", "findings": [{"summary": "线索一句话", "file": "文件名", '
            '"lineStart": 行号, "lineEnd": 行号, "excerpt": "≤200字关键摘录", '
            '"severity": "error|warn|info", "relatedModule": "推测模块或空"}]}]}\n\n'
            "要求：\n"
            "- 摘录必须原文截取，禁止改写、禁止翻译；\n"
            "- 错误/异常/超时/重试/失败关键词优先；\n"
            "- 同一问题重复出现的，合并为一条并标注出现次数；\n"
            "- 取证完成后只需回复一行 JSON："
            '{"status":"ok","findingsFile":"findings.json","findingCount":N}，不要输出结论。'
        )

    @classmethod
    def build_merge_prompt(cls, parent_task_id: int, child_summaries: list[dict[str, Any]]) -> str:
        """
        构建汇总任务 prompt：注入各子任务 findings 摘要，做归因综合，
        按平台标准 result schema 输出最终结论。
        :param parent_task_id: 主任务ID（审计关联用）
        :param child_summaries: 各子任务取证摘要列表（sliceNo/target/findingCount/topFindings）
        :return: 汇总 prompt 文本
        """
        lines: list[str] = [
            (
                f"- 第 {item.get('sliceNo')} 片（{item.get('target')}）："
                f"共 {item.get('findingCount', 0)} 条线索；重点："
                f"{json.dumps(item.get('topFindings') or [], ensure_ascii=False)[:2000]}"
            )
            for item in child_summaries
        ]
        findings_block = "\n".join(lines) if lines else "（各片无有效发现）"
        return (
            "你是根因归因专家。以下是同一工单多个日志取证子任务的发现汇总，"
            "请综合这些线索完成归因分析。\n\n"
            f"主任务ID: {parent_task_id}\n\n"
            "各片发现：\n"
            f"{findings_block}\n\n"
            "工作方式：\n"
            "1. 只依据上面列出的线索做归因，不要重新扫描日志目录"
            "（取证已完成，线索已收敛）；如需核对个别线索可按摘录中的文件名与行号"
            "用行窗方式核对（严禁整文件读入）。\n"
            "2. 输出按平台标准 result schema（{workspace_path}/result.json），"
            "字段语义与单任务分析完全一致。\n"
            "3. 结论要标注证据来源（第几片、哪个文件哪几行），无法定论的写入"
            "开放问题而非臆测。\n"
            "4. 若各片线索数均为 0（无任何可用日志证据）：如实将 root_cause 置为"
            "\"现有取证线索不足，无法归因\"，needs_human_review 置 true，并在"
            "diagnostic_plan 中列出建议的补充取证方向；禁止编造结论、禁止只输出"
            "一句话摘要式的敷衍终态，result schema 其余字段（symptom、"
            "investigation_steps、next_steps 等）也须基于工单上下文认真填写。"
        )
