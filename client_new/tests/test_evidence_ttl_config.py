"""证据资源保留天数（evidence_ttl_days）配置校验测试。

覆盖 AgentConfigModel 新字段的默认值、非法值兜底与旧配置兼容。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import AgentConfigModel


def test_evidence_ttl_default_is_30_days():
    """默认保留 30 天（此前硬编码 24h 导致截图次日不可取回）。"""
    config = AgentConfigModel()
    assert config.evidence_ttl_days == 30


def test_evidence_ttl_tolerates_missing_field():
    """旧版配置文件（无该字段）加载回退默认 30，不报错。"""
    legacy = AgentConfigModel.model_validate({"current_server": "ws://x"})
    assert legacy.evidence_ttl_days == 30


def test_evidence_ttl_rejects_invalid_values():
    """非法值（非数字/零/负数）回退默认 30。"""
    for bad in ("abc", None, 0, -5, 3.7):
        config = AgentConfigModel.model_validate({"evidence_ttl_days": bad})
        assert config.evidence_ttl_days == 30, f"非法值 {bad!r} 应回退 30"


def test_evidence_ttl_caps_at_3650():
    """上限 3650 天（10 年），超出截断。"""
    config = AgentConfigModel.model_validate({"evidence_ttl_days": 99999})
    assert config.evidence_ttl_days == 3650


def test_evidence_ttl_accepts_positive_int():
    """合法值原样保留。"""
    config = AgentConfigModel.model_validate({"evidence_ttl_days": 90})
    assert config.evidence_ttl_days == 90
