"""步骤稳定身份工具 ensure_step_ids 的撞号查重测试。

回归背景：录制重建步骤自带 stepId（录制事件序号，跨录制易撞号）。旧实现只对
"无 ID"的步骤生成 ID，已带 ID 的步骤一律原样保留，多段录制拼进同一版本时
同 ID 步骤共存，step_id_map 折叠成单索引，阶段归属与覆盖校验全部错位。
"""

from modules.configuration_task.util.step_identity_util import (
    ensure_step_ids,
    step_by_id,
    step_id_map,
)


def test_ensure_step_ids_regen_duplicate_existing_ids():
    """同输入内已带 ID 的步骤撞号时，第一个保留原 ID，后续重新生成。"""
    steps = ensure_step_ids(
        [
            {"stepName": "最大化1", "actionType": "maximize", "stepId": "901"},
            {"stepName": "最大化2", "actionType": "maximize", "stepId": "901"},
            {"stepName": "查询", "actionType": "click"},
        ]
    )
    ids = [step["stepId"] for step in steps]
    assert ids[0] == "901"  # 第一个撞号者保留原 ID
    assert ids[1] != "901" and ids[1]  # 后续撞号者重新生成
    assert ids[2] and ids[2] not in ids[:2]
    assert len(set(ids)) == 3, f"ID 应全部唯一: {ids}"
    # 映射不再折叠：每个步骤都有独立索引。
    mapping = step_id_map(steps)
    assert len(mapping) == 3


def test_ensure_step_ids_unique_ids_kept_unchanged():
    """不撞号的已有 ID 原样保留，行为与旧版一致。"""
    steps = ensure_step_ids(
        [
            {"stepName": "s1", "actionType": "click", "stepId": "step-a"},
            {"stepName": "s2", "actionType": "fill", "stepId": "step-b"},
        ]
    )
    assert [step["stepId"] for step in steps] == ["step-a", "step-b"]


def test_ensure_step_ids_generated_id_never_collides_with_existing():
    """无 ID 步骤生成的新 ID 不会与已有 ID 撞号。"""
    steps = ensure_step_ids(
        [
            {"stepName": "s1", "actionType": "click", "stepId": "step-x"},
            {"stepName": "s2", "actionType": "click", "stepKey": "x"},  # 会想生成 step-x
        ]
    )
    ids = [step["stepId"] for step in steps]
    assert ids[0] == "step-x"
    assert ids[1] != "step-x" and ids[1].startswith("step-x"), f"应带去重后缀: {ids[1]}"
    assert step_by_id(steps, "step-x")["stepName"] == "s1"


def test_ensure_step_ids_mixed_collision_and_fingerprint_stability():
    """撞号重新生成走指纹摘要路径时，同内容步骤获得不同且稳定的 ID。"""
    source = [
        {"stepName": "最大化1", "actionType": "maximize", "stepId": "901"},
        {"stepName": "最大化2", "actionType": "maximize", "stepId": "901"},
    ]
    first = ensure_step_ids([dict(step) for step in source])
    second = ensure_step_ids([dict(step) for step in source])
    assert [step["stepId"] for step in first] == [step["stepId"] for step in second]
