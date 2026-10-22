"""步骤片段服务：跨任务复用的阶段级步骤模板。

引用语义（与用户确认的边界一致）：
- 编辑态实时引用：插入引用时片段步骤展开成真实步骤写入版本 steps_json
  （携带 fragmentRef 元数据），并生成一个记录来源片段的阶段；
- 显式同步：片段更新不自动影响已插入的版本，版本编辑器通过 revision 比对
  提示"片段已更新"，由使用者显式刷新；
- 发布即物化：版本发布固化当前展开结果，已发布版本不受片段后续更新影响
  （发布后版本不可变，无需任何处理）；
- 解除引用：把引用阶段降级为普通阶段，断开与片段的同步关系。

本服务只编排片段域业务；版本写入复用 DAO 层，不做 controller 协议工作。
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao
from modules.configuration_task.dao.step_fragment_dao import StageFragmentRefDao, StepFragmentDao
from modules.configuration_task.dao.task_dao import (
    ConfigurationTaskVersionDao,
    load_json_list,
    load_json_object,
)
from modules.configuration_task.entity.do.step_fragment_do import ConfigurationTaskStepFragment
from modules.configuration_task.entity.vo.task_vo import TASK_STEPS_MAX_BYTES, EvidencePolicyModel
from modules.configuration_task.util.step_identity_util import ensure_step_ids, step_id_map

# 片段步骤大小限制与版本 steps 一致，防止单片段膨胀拖垮引用它的版本。
FRAGMENT_STEPS_MAX_BYTES = TASK_STEPS_MAX_BYTES

STAGE_MODES = ("READ", "PREPARE_WRITE", "WRITE", "VERIFY")


@dataclass
class FragmentServiceResult:
    """片段操作结果，供 Controller 转换为统一 HTTP 响应。"""

    is_success: bool
    message: str
    result: Any = None


def _dumps(value) -> str:
    """序列化为紧凑 JSON，供 ORM 文本列保存。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class ConfigurationTaskStepFragmentService:
    """步骤片段：CRUD、从版本沉淀、插入引用、刷新、解除引用。"""

    @staticmethod
    def _operator(current_user: CurrentUserModel) -> str:
        """提取当前用户名，用于审计字段。"""
        return current_user.user.user_name if current_user and current_user.user else "system"

    # ---------- 查询与响应转换 ----------

    @classmethod
    async def list_fragments(
        cls, db: AsyncSession, keyword: str = "", category: str = "", status: str = "", limit: int = 100
    ) -> list[dict[str, Any]]:
        """查询片段列表（含引用计数），更新时间倒序。"""
        rows = await StepFragmentDao.list_fragments(db, keyword, category, status, limit)
        result = []
        for row in rows:
            item = cls.to_fragment_model(row)
            refs = await StageFragmentRefDao.list_stage_refs(db, row.fragment_id)
            item["referenceCount"] = len(refs)
            result.append(item)
        return result

    @classmethod
    async def list_categories(cls, db: AsyncSession) -> list[str]:
        """查询全部已使用的分类标签。"""
        return await StepFragmentDao.list_categories(db)

    @classmethod
    async def get_fragment(cls, db: AsyncSession, fragment_id: int) -> FragmentServiceResult:
        """查询片段详情，附引用位置列表（任务/版本/阶段）。"""
        row = await StepFragmentDao.get_fragment(db, fragment_id)
        if not row:
            return FragmentServiceResult(False, "片段不存在")
        model = cls.to_fragment_model(row)
        refs = await StageFragmentRefDao.list_stage_refs(db, fragment_id)
        model["referenceCount"] = len(refs)
        model["references"] = [
            {
                "versionId": str(ref.version_id),
                "stageKey": ref.stage_key,
                "stageName": ref.stage_name,
                "mode": ref.mode,
                "storedRevision": ref.fragment_revision,
                # 与片段当前 revision 不一致表示该引用未刷新到最新片段内容。
                "outdated": ref.fragment_revision != row.revision,
            }
            for ref in refs
        ]
        return FragmentServiceResult(True, "查询成功", model)

    @staticmethod
    def to_fragment_model(row: ConfigurationTaskStepFragment) -> dict[str, Any]:
        """片段 ORM 转响应字典，BIGINT ID 字符串化。"""
        return {
            "fragmentId": str(row.fragment_id),
            "fragmentName": row.fragment_name,
            "category": row.category or "",
            "description": row.description or "",
            "mode": row.mode,
            "steps": load_json_list(row.steps_json),
            "variables": load_json_object(row.variables_json),
            "revision": row.revision,
            "status": row.status,
            "createBy": row.create_by or "",
            "createTime": row.create_time,
            "updateBy": row.update_by or "",
            "updateTime": row.update_time,
            "remark": row.remark or "",
        }

    # ---------- 片段 CRUD ----------

    @classmethod
    async def create_fragment(
        cls,
        db: AsyncSession,
        *,
        fragment_name: str,
        steps: list[dict[str, Any]],
        category: str = "",
        description: str = "",
        mode: str = "READ",
        variables: dict[str, Any] | None = None,
        remark: str = "",
        operator: str,
    ) -> FragmentServiceResult:
        """手工创建片段：步骤列表必须非空且经 stepId 归一化。"""
        fragment_name = str(fragment_name or "").strip()
        if not fragment_name:
            return FragmentServiceResult(False, "片段名称不能为空")
        if await StepFragmentDao.get_by_name(db, fragment_name):
            return FragmentServiceResult(False, f"片段名称已存在：{fragment_name}")
        if mode not in STAGE_MODES:
            return FragmentServiceResult(False, f"不支持的阶段模式：{mode}")
        # 片段自身的步骤同样需要稳定 stepId：插入引用后与版本内步骤一起参与查重。
        normalized_steps = ensure_step_ids(steps)
        if not normalized_steps:
            return FragmentServiceResult(False, "片段至少需要一个步骤")
        steps_json = _dumps(normalized_steps)
        if len(steps_json.encode("utf-8")) > FRAGMENT_STEPS_MAX_BYTES:
            return FragmentServiceResult(False, "片段 steps 超过大小限制")
        variables_json = _dumps(cls._normalize_variables(variables))
        now = datetime.now()
        row = await StepFragmentDao.add_fragment(
            db,
            {
                "fragment_name": fragment_name,
                "category": str(category or "").strip(),
                "description": str(description or "").strip(),
                "mode": mode,
                "steps_json": steps_json,
                "variables_json": variables_json,
                "revision": 1,
                "status": "ACTIVE",
                "create_by": operator,
                "create_time": now,
                "update_by": operator,
                "update_time": now,
                "remark": str(remark or "").strip(),
            },
        )
        await db.commit()
        logger.info(
            f"创建步骤片段: fragment_id={row.fragment_id}, name={fragment_name}, "
            f"steps={len(normalized_steps)}, operator={operator}"
        )
        return FragmentServiceResult(True, "片段创建成功", cls.to_fragment_model(row))

    @classmethod
    async def update_fragment(
        cls,
        db: AsyncSession,
        fragment_id: int,
        *,
        fragment_name: str | None = None,
        category: str | None = None,
        description: str | None = None,
        mode: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        variables: dict[str, Any] | None = None,
        status: str | None = None,
        remark: str | None = None,
        operator: str,
    ) -> FragmentServiceResult:
        """更新片段；步骤或变量声明变化时 revision 递增，供引用方检测"已更新"。

        停用（DISABLED）只影响新引用，已有引用仍可刷新（避免历史任务被锁死）。
        """
        row = await StepFragmentDao.get_fragment(db, fragment_id)
        if not row:
            return FragmentServiceResult(False, "片段不存在")
        values: dict[str, Any] = {"update_by": operator}
        revision_bump = False
        if fragment_name is not None:
            new_name = str(fragment_name or "").strip()
            if not new_name:
                return FragmentServiceResult(False, "片段名称不能为空")
            if new_name != row.fragment_name:
                existed = await StepFragmentDao.get_by_name(db, new_name)
                if existed and existed.fragment_id != fragment_id:
                    return FragmentServiceResult(False, f"片段名称已存在：{new_name}")
                values["fragment_name"] = new_name
        if category is not None:
            values["category"] = str(category or "").strip()
        if description is not None:
            values["description"] = str(description or "").strip()
        if mode is not None:
            if mode not in STAGE_MODES:
                return FragmentServiceResult(False, f"不支持的阶段模式：{mode}")
            values["mode"] = mode
        if status is not None:
            if status not in {"ACTIVE", "DISABLED"}:
                return FragmentServiceResult(False, f"不支持的片段状态：{status}")
            values["status"] = status
        if remark is not None:
            values["remark"] = str(remark or "").strip()
        if steps is not None:
            normalized_steps = ensure_step_ids(steps)
            if not normalized_steps:
                return FragmentServiceResult(False, "片段至少需要一个步骤")
            steps_json = _dumps(normalized_steps)
            if len(steps_json.encode("utf-8")) > FRAGMENT_STEPS_MAX_BYTES:
                return FragmentServiceResult(False, "片段 steps 超过大小限制")
            if steps_json != row.steps_json:
                revision_bump = True
            values["steps_json"] = steps_json
        if variables is not None:
            variables_json = _dumps(cls._normalize_variables(variables))
            if variables_json != row.variables_json:
                revision_bump = True
            values["variables_json"] = variables_json
        if revision_bump:
            values["revision"] = row.revision + 1
        await StepFragmentDao.update_fragment(db, fragment_id, values)
        await db.commit()
        logger.info(
            f"更新步骤片段: fragment_id={fragment_id}, revision_bump={revision_bump}, "
            f"new_revision={values.get('revision', row.revision)}, operator={operator}"
        )
        refreshed = await StepFragmentDao.get_fragment(db, fragment_id)
        return FragmentServiceResult(True, "片段已更新", cls.to_fragment_model(refreshed))

    @classmethod
    async def delete_fragment(cls, db: AsyncSession, fragment_id: int, operator: str) -> FragmentServiceResult:
        """删除片段：存在任何版本阶段引用时拒绝，提示先解除引用。"""
        row = await StepFragmentDao.get_fragment(db, fragment_id)
        if not row:
            return FragmentServiceResult(False, "片段不存在")
        refs = await StageFragmentRefDao.list_stage_refs(db, fragment_id)
        if refs:
            sample = "、".join(f"v{ref.version_id}/{ref.stage_key}" for ref in refs[:3])
            return FragmentServiceResult(
                False, f"片段仍被 {len(refs)} 个版本阶段引用（{sample}…），请先在对应版本中解除引用或删除版本"
            )
        await StepFragmentDao.delete_fragment(db, fragment_id)
        await db.commit()
        logger.info(f"删除步骤片段: fragment_id={fragment_id}, name={row.fragment_name}, operator={operator}")
        return FragmentServiceResult(True, "片段已删除")

    # ---------- 从版本沉淀片段 ----------

    @classmethod
    async def create_from_version(
        cls,
        db: AsyncSession,
        *,
        version_id: int,
        fragment_name: str,
        stage_key: str = "",
        step_ids: list[str] | None = None,
        category: str = "",
        description: str = "",
        operator: str,
    ) -> FragmentServiceResult:
        """把版本中某个阶段（或一组连续步骤）沉淀为片段。

        沉淀是复制语义：片段创建后与源版本解耦（源版本后续编辑不影响片段）。
        步骤中的 ${var} 占位符原样保留，变量声明可在创建后于片段管理中维护。
        """
        fragment_name = str(fragment_name or "").strip()
        if not fragment_name:
            return FragmentServiceResult(False, "片段名称不能为空")
        if await StepFragmentDao.get_by_name(db, fragment_name):
            return FragmentServiceResult(False, f"片段名称已存在：{fragment_name}")
        version = await ConfigurationTaskVersionDao.get_version(db, version_id)
        if not version:
            return FragmentServiceResult(False, "版本不存在")
        steps = ensure_step_ids(load_json_list(version.steps_json))
        if not steps:
            return FragmentServiceResult(False, "版本没有任何步骤，无法沉淀片段")

        id_to_index = step_id_map(steps)
        if stage_key:
            definitions = await ConfigurationTaskStageDao.list_version_stages(db, version_id)
            definition = next((row for row in definitions if row.stage_key == stage_key), None)
            if not definition:
                return FragmentServiceResult(False, f"版本中不存在阶段：{stage_key}")
            source_ids = [str(item) for item in load_json_list(definition.step_ids_json) if item]
            mode = definition.mode
        else:
            source_ids = [str(item or "").strip() for item in (step_ids or [])]
            source_ids = [item for item in source_ids if item]
            if not source_ids:
                return FragmentServiceResult(False, "请提供 stageKey 或 stepIds 指明沉淀范围")
            unknown = [item for item in source_ids if item not in id_to_index]
            if unknown:
                return FragmentServiceResult(False, f"步骤不存在：{', '.join(unknown[:3])}")
            mode = "READ"

        # 沉淀步骤剥离 fragmentRef 元数据与 stepIndex（片段是独立模板，不携带来源信息）。
        fragment_steps: list[dict[str, Any]] = []
        for step_id in source_ids:
            index = id_to_index.get(step_id)
            if index is None:
                continue
            step = dict(steps[index])
            step.pop("fragmentRef", None)
            step.pop("stepIndex", None)
            fragment_steps.append(step)
        if not fragment_steps:
            return FragmentServiceResult(False, "沉淀范围内没有有效步骤")

        # 变量声明：扫描片段步骤中的 ${var} 占位符自动生成空声明（default 空、remark 空），
        # 提醒使用者在片段管理中补充默认值；也兼容手工创建时直接传入。
        variables: dict[str, Any] = {}
        for step in fragment_steps:
            params = step.get("params") if isinstance(step.get("params"), dict) else {}
            for key in ("value", "values"):
                raw = params.get(key)
                texts = [raw] if isinstance(raw, str) else list(raw or [])
                for text in texts:
                    if isinstance(text, str):
                        for token in text.split("${"):
                            name = token.split("}", 1)[0].strip() if "}" in token else ""
                            if name:
                                variables.setdefault(name, {"default": "", "remark": ""})

        return await cls.create_fragment(
            db,
            fragment_name=fragment_name,
            steps=fragment_steps,
            category=category,
            description=description,
            mode=mode,
            variables=variables,
            remark=f"沉淀自版本 {version_id}",
            operator=operator,
        )

    # ---------- 版本侧：插入 / 刷新 / 解除引用 / 引用状态 ----------

    @classmethod
    async def insert_fragment_ref(
        cls,
        db: AsyncSession,
        *,
        version_id: int,
        fragment_id: int,
        stage_key: str,
        stage_name: str = "",
        variables_override: dict[str, str] | None = None,
        operator: str,
    ) -> FragmentServiceResult:
        """把片段作为草稿版本的新阶段插入（步骤展开追加到版本末尾）。

        实现过程：
        1. 校验版本为 DRAFT、片段 ACTIVE、阶段标识不重复、阶段数未超上限；
        2. 片段步骤加 fragmentRef 元数据后经 ensure_step_ids 与已有步骤合并
           （撞号自动重生成），追加到 steps_json 末尾；
        3. 新阶段记录 fragment_id / fragment_revision / 变量覆盖，供后续同步检测；
        4. 片段变量（覆盖值优先，缺省用片段默认值）合并进版本变量：只补充版本
           中尚不存在的键，不覆盖用户已设置的值。
        """
        from modules.configuration_task.service.stage_service import MAX_STAGES_PER_VERSION

        version = await ConfigurationTaskVersionDao.get_version(db, version_id)
        if not version:
            return FragmentServiceResult(False, "版本不存在")
        if version.status != "DRAFT":
            return FragmentServiceResult(
                False, f"版本当前状态不允许插入片段：{version.status}；已发布版本请先复制为新草稿"
            )
        fragment = await StepFragmentDao.get_fragment(db, fragment_id)
        if not fragment:
            return FragmentServiceResult(False, "片段不存在")
        if fragment.status != "ACTIVE":
            return FragmentServiceResult(False, f"片段已停用，不允许新引用：{fragment.fragment_name}")

        stage_key = str(stage_key or "").strip()
        if not stage_key:
            return FragmentServiceResult(False, "stageKey 不能为空")
        existing_stages = await ConfigurationTaskStageDao.list_version_stages(db, version_id)
        if len(existing_stages) >= MAX_STAGES_PER_VERSION:
            return FragmentServiceResult(False, f"阶段数量不能超过 {MAX_STAGES_PER_VERSION}")
        if any(row.stage_key == stage_key for row in existing_stages):
            return FragmentServiceResult(False, f"阶段标识重复：{stage_key}")

        fragment_steps = load_json_list(fragment.steps_json)
        if not fragment_steps:
            return FragmentServiceResult(False, "片段没有任何步骤，无法插入")

        # 展开：每个步骤附 fragmentRef 元数据（展示角标 + 溯源）。
        ref_meta = {"fragmentId": str(fragment.fragment_id), "revision": fragment.revision}
        expanded: list[dict[str, Any]] = []
        for step in fragment_steps:
            if not isinstance(step, dict):
                continue
            item = dict(step)
            item["fragmentRef"] = dict(ref_meta)
            expanded.append(item)
        if not expanded:
            return FragmentServiceResult(False, "片段没有有效步骤")

        existing_steps = ensure_step_ids(load_json_list(version.steps_json))
        merged = ensure_step_ids(existing_steps + expanded)
        appended = merged[len(existing_steps):]
        steps_json = _dumps(merged)
        if len(steps_json.encode("utf-8")) > TASK_STEPS_MAX_BYTES:
            return FragmentServiceResult(False, "插入片段后 steps 超过大小限制")

        new_step_ids = [str(step.get("stepId") or "") for step in appended]
        new_step_ids = [step_id for step_id in new_step_ids if step_id]
        if not new_step_ids:
            return FragmentServiceResult(False, "片段没有产生有效步骤")

        override = {
            str(k or "").strip(): str(v if v is not None else "") for k, v in (variables_override or {}).items()
        }
        override = {k: v for k, v in override.items() if k}

        try:
            version.steps_json = steps_json
            version.update_by = operator
            version.update_time = datetime.now()
            await db.flush()
            # 变量合并进版本：覆盖值优先，未覆盖的用片段默认值；版本已有键不覆盖。
            applied = cls._merge_fragment_variables(
                load_json_object(version.variables_json), load_json_object(fragment.variables_json), override
            )
            version.variables_json = _dumps(applied["versionVariables"])
            await db.flush()
            stage_row = {
                "version_id": version_id,
                "stage_key": stage_key,
                "system_key": "",
                "stage_name": str(stage_name or "").strip() or fragment.fragment_name,
                "mode": fragment.mode,
                "stage_order": max((row.stage_order for row in existing_stages), default=0) + 1,
                "step_range_json": _dumps(list(range(len(existing_steps), len(merged)))),
                "step_ids_json": _dumps(new_step_ids),
                "evidence_policy_json": _dumps(EvidencePolicyModel().model_dump(mode="json", by_alias=False)),
                "fragment_id": fragment.fragment_id,
                "fragment_revision": fragment.revision,
                "fragment_variables_json": _dumps(override),
                "create_time": datetime.now(),
            }
            existing_stage_dicts = [
                {
                    key: value
                    for key, value in row.__dict__.items()
                    if not key.startswith("_") and key != "stage_id"
                }
                for row in existing_stages
            ]
            await ConfigurationTaskStageDao.replace_version_stages(
                db, version_id, existing_stage_dicts + [stage_row]
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        logger.info(
            f"插入片段为版本新阶段: version_id={version_id}, fragment_id={fragment_id}, "
            f"stage_key={stage_key}, steps+={len(new_step_ids)}, operator={operator}"
        )
        return FragmentServiceResult(True, "片段已插入为新阶段", {"appliedVariables": applied["applied"]})

    @classmethod
    async def refresh_fragment_ref(
        cls,
        db: AsyncSession,
        *,
        version_id: int,
        stage_key: str,
        variables_override: dict[str, str] | None = None,
        operator: str,
    ) -> FragmentServiceResult:
        """把引用阶段的步骤刷新为片段当前内容（显式同步）。

        原地替换：从版本 steps_json 中按阶段旧 stepIds 摘除旧步骤，在原位置
        插入片段最新步骤（重新生成 fragmentRef），阶段 stepIds/step_range 重算，
        fragment_revision 更新为片段当前 revision；变量覆盖随之更新。
        """
        version = await ConfigurationTaskVersionDao.get_version(db, version_id)
        if not version:
            return FragmentServiceResult(False, "版本不存在")
        if version.status != "DRAFT":
            return FragmentServiceResult(False, f"版本当前状态不允许刷新片段引用：{version.status}")
        stage_key = str(stage_key or "").strip()
        definitions = await ConfigurationTaskStageDao.list_version_stages(db, version_id)
        definition = next((row for row in definitions if row.stage_key == stage_key), None)
        if not definition:
            return FragmentServiceResult(False, f"版本中不存在阶段：{stage_key}")
        if not definition.fragment_id:
            return FragmentServiceResult(False, f"阶段 {stage_key} 不是片段引用阶段，无需刷新")
        fragment = await StepFragmentDao.get_fragment(db, definition.fragment_id)
        if not fragment:
            return FragmentServiceResult(False, "来源片段已被删除，请解除引用后手工编辑该阶段")

        fragment_steps = [dict(step) for step in load_json_list(fragment.steps_json) if isinstance(step, dict)]
        if not fragment_steps:
            return FragmentServiceResult(False, "片段当前没有有效步骤，无法刷新")
        ref_meta = {"fragmentId": str(fragment.fragment_id), "revision": fragment.revision}
        for step in fragment_steps:
            step["fragmentRef"] = dict(ref_meta)

        steps = ensure_step_ids(load_json_list(version.steps_json))
        old_ids = {str(item) for item in load_json_list(definition.step_ids_json) if item}
        # 原地替换：记录旧步骤首个位置，摘除旧步骤后在原位插入新步骤，
        # 保证阶段在执行序列中的位置不变。
        first_position = next(
            (index for index, step in enumerate(steps) if str(step.get("stepId") or "") in old_ids),
            None,
        )
        kept = [step for step in steps if str(step.get("stepId") or "") not in old_ids]
        insert_at = first_position if first_position is not None else len(kept)
        merged = ensure_step_ids(kept[:insert_at] + fragment_steps + kept[insert_at:])
        steps_json = _dumps(merged)
        if len(steps_json.encode("utf-8")) > TASK_STEPS_MAX_BYTES:
            return FragmentServiceResult(False, "刷新后 steps 超过大小限制")

        new_step_ids = [
            str(step.get("stepId") or "")
            for step in merged[insert_at : insert_at + len(fragment_steps)]
        ]
        new_step_ids = [step_id for step_id in new_step_ids if step_id]
        if not new_step_ids:
            return FragmentServiceResult(False, "刷新没有产生有效步骤")

        # 变量覆盖：显式传入则以传入为准，否则沿用阶段上已有的覆盖配置。
        override = (
            {str(k or "").strip(): str(v if v is not None else "") for k, v in (variables_override or {}).items()}
            if variables_override is not None
            else load_json_object(definition.fragment_variables_json)
        )
        override = {k: v for k, v in override.items() if k}

        try:
            version.steps_json = steps_json
            version.update_by = operator
            version.update_time = datetime.now()
            await db.flush()
            applied = cls._merge_fragment_variables(
                load_json_object(version.variables_json), load_json_object(fragment.variables_json), override
            )
            version.variables_json = _dumps(applied["versionVariables"])
            await db.flush()
            # 阶段行全量重建（保留其他阶段原样），更新本阶段的步骤关联与片段 revision。
            rebuilt: list[dict[str, Any]] = []
            for row in definitions:
                row_dict = {
                    key: value
                    for key, value in row.__dict__.items()
                    if not key.startswith("_") and key != "stage_id"
                }
                if row.stage_key == stage_key:
                    row_dict["step_ids_json"] = _dumps(new_step_ids)
                    row_dict["step_range_json"] = _dumps(
                        sorted(
                            step_id_map(merged)[step_id]
                            for step_id in new_step_ids
                            if step_id in step_id_map(merged)
                        )
                    )
                    row_dict["fragment_revision"] = fragment.revision
                    row_dict["fragment_variables_json"] = _dumps(override)
                rebuilt.append(row_dict)
            await ConfigurationTaskStageDao.replace_version_stages(db, version_id, rebuilt)
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        logger.info(
            f"刷新片段引用: version_id={version_id}, stage_key={stage_key}, "
            f"fragment_id={definition.fragment_id}, revision={fragment.revision}, operator={operator}"
        )
        return FragmentServiceResult(True, "片段引用已刷新到最新内容", {"appliedVariables": applied["applied"]})

    @classmethod
    async def detach_fragment_ref(
        cls, db: AsyncSession, *, version_id: int, stage_key: str, operator: str
    ) -> FragmentServiceResult:
        """解除引用：阶段降级为普通阶段，步骤原样保留（去掉 fragmentRef 元数据）。

        解除后阶段不再随片段更新而同步，用于"大部分复用、个别任务要魔改"。
        """
        version = await ConfigurationTaskVersionDao.get_version(db, version_id)
        if not version:
            return FragmentServiceResult(False, "版本不存在")
        if version.status != "DRAFT":
            return FragmentServiceResult(False, f"版本当前状态不允许解除片段引用：{version.status}")
        stage_key = str(stage_key or "").strip()
        definitions = await ConfigurationTaskStageDao.list_version_stages(db, version_id)
        definition = next((row for row in definitions if row.stage_key == stage_key), None)
        if not definition:
            return FragmentServiceResult(False, f"版本中不存在阶段：{stage_key}")
        if not definition.fragment_id:
            return FragmentServiceResult(False, f"阶段 {stage_key} 不是片段引用阶段")

        ref_fragment_ids = {str(definition.fragment_id)}
        steps = ensure_step_ids(load_json_list(version.steps_json))
        for step in steps:
            ref = step.get("fragmentRef")
            if isinstance(ref, dict) and str(ref.get("fragmentId") or "") in ref_fragment_ids:
                step.pop("fragmentRef", None)
        try:
            version.steps_json = _dumps(steps)
            version.update_by = operator
            version.update_time = datetime.now()
            await db.flush()
            rebuilt: list[dict[str, Any]] = []
            for row in definitions:
                row_dict = {
                    key: value
                    for key, value in row.__dict__.items()
                    if not key.startswith("_") and key != "stage_id"
                }
                if row.stage_key == stage_key:
                    row_dict["fragment_id"] = 0
                    row_dict["fragment_revision"] = 0
                    row_dict["fragment_variables_json"] = _dumps({})
                rebuilt.append(row_dict)
            await ConfigurationTaskStageDao.replace_version_stages(db, version_id, rebuilt)
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        logger.info(f"解除片段引用: version_id={version_id}, stage_key={stage_key}, operator={operator}")
        return FragmentServiceResult(True, "已解除引用，该阶段步骤现为独立内容")

    @classmethod
    async def list_version_fragment_refs(cls, db: AsyncSession, version_id: int) -> list[dict[str, Any]]:
        """查询版本的片段引用状态（编辑器同步提示的数据源）。

        返回每个引用阶段的：片段名、存储 revision、片段当前 revision、片段状态、
        变量覆盖与是否过期（stored != current 或片段已停用/删除）。
        """
        definitions = await ConfigurationTaskStageDao.list_version_stages(db, version_id)
        refs: list[dict[str, Any]] = []
        for definition in definitions:
            if not definition.fragment_id:
                continue
            fragment = await StepFragmentDao.get_fragment(db, definition.fragment_id)
            refs.append(
                {
                    "stageKey": definition.stage_key,
                    "stageName": definition.stage_name,
                    "fragmentId": str(definition.fragment_id),
                    "fragmentName": fragment.fragment_name if fragment else "",
                    "storedRevision": definition.fragment_revision,
                    "currentRevision": fragment.revision if fragment else None,
                    "fragmentStatus": fragment.status if fragment else "DELETED",
                    "variablesOverride": load_json_object(definition.fragment_variables_json),
                    "outdated": fragment is None or definition.fragment_revision != fragment.revision,
                }
            )
        return refs

    # ---------- 内部辅助 ----------

    @staticmethod
    def _normalize_variables(variables: dict[str, Any] | None) -> dict[str, Any]:
        """归一化片段变量声明：只保留 {default, remark} 形态，键去空白。"""
        result: dict[str, Any] = {}
        for name, spec in (variables or {}).items():
            key = str(name or "").strip()
            if not key:
                continue
            if isinstance(spec, dict):
                default = str(spec.get("default") if spec.get("default") is not None else "")
                result[key] = {"default": default, "remark": str(spec.get("remark") or "")}
            else:
                result[key] = {"default": str(spec), "remark": ""}
        return result

    @staticmethod
    def _merge_fragment_variables(
        version_variables: dict[str, Any],
        fragment_variables: dict[str, Any],
        override: dict[str, str],
    ) -> dict[str, Any]:
        """合并片段变量到版本变量。

        生效值 = 覆盖值 > 片段默认值 > 空串；只补充版本中尚不存在的键，
        不覆盖用户已设置的值（避免插入片段悄悄改掉既有取值）。

        :return: {"versionVariables": 合并后的版本变量, "applied": 本次片段变量的生效值}
        """
        merged = dict(version_variables)
        applied: dict[str, str] = {}
        for name, spec in fragment_variables.items():
            default = spec.get("default", "") if isinstance(spec, dict) else spec
            value = override.get(name, default if default is not None else "")
            applied[name] = str(value if value is not None else "")
            if name not in merged:
                merged[name] = applied[name]
        return {"versionVariables": merged, "applied": applied}
