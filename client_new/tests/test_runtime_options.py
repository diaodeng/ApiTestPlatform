"""mitmproxy 运行时选项集（白名单/客户端证书/上游CA/本地映射）的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.mitmproxy_service.helper_process import HelperRuntime


def _config(**overrides) -> object:
    """构造带新字段的配置替身（属性访问语义与 pydantic 模型一致）。"""
    base = {
        "passthrough_enabled": False,
        "passthrough_domains": "",
        "intercept_allow_enabled": False,
        "intercept_allow_domains": "",
        "anticache_enabled": False,
        "anticomp_enabled": False,
        "modify_headers_rules": "",
        "modify_body_rules": "",
        "client_certs_path": "",
        "upstream_verify_ca_path": "",
        "map_local_rules": "",
    }
    base.update(overrides)

    class _Cfg:
        pass

    cfg = _Cfg()
    for key, value in base.items():
        setattr(cfg, key, value)
    return cfg


class TestRuntimeOptionsUpdates:
    """_runtime_options_updates：构建与热更新共用口径。"""

    def test_defaults_all_off(self):
        updates = HelperRuntime._runtime_options_updates(_config())
        assert updates["ignore_hosts"] == []
        assert updates["allow_hosts"] == []
        assert updates["anticache"] is False
        assert updates["anticomp"] is False
        assert updates["modify_headers"] == []
        assert updates["modify_body"] == []
        assert updates["client_certs"] is None
        assert updates["ssl_verify_upstream_trusted_ca"] is None
        assert updates["map_local"] == []

    def test_allow_hosts_uses_domain_converter(self):
        """白名单复用直通域名的转换口径（域边界+端口锚定）。"""
        updates = HelperRuntime._runtime_options_updates(
            _config(intercept_allow_enabled=True, intercept_allow_domains="api.example.com")
        )
        assert updates["allow_hosts"] == ["(^|\\.)api\\.example\\.com(?::\\d+)?$"]
        # 未启用时为空
        assert HelperRuntime._runtime_options_updates(
            _config(intercept_allow_domains="api.example.com")
        )["allow_hosts"] == []

    def test_client_certs_and_verify_ca_none_when_empty(self):
        """路径空 → None（mitmproxy Optional[str] 关闭语义）；有值原样传入。"""
        updates = HelperRuntime._runtime_options_updates(
            _config(client_certs_path=" D:\\certs\\client.pem ", upstream_verify_ca_path="D:\\ca.pem")
        )
        assert updates["client_certs"] == "D:\\certs\\client.pem"
        assert updates["ssl_verify_upstream_trusted_ca"] == "D:\\ca.pem"
        # 纯空白也归一化为 None
        blank = HelperRuntime._runtime_options_updates(_config(client_certs_path="   "))
        assert blank["client_certs"] is None

    def test_map_local_lines_parsed(self):
        """映射规则按行解析（空行/注释跳过）。"""
        updates = HelperRuntime._runtime_options_updates(
            _config(map_local_rules="|~u cdn.example.com|D:\\local\\static\n# 注释\n")
        )
        assert updates["map_local"] == ["|~u cdn.example.com|D:\\local\\static"]


class TestMapLocalSpecContract:
    """map_local spec 与 mitmproxy 解析器的格式契约（分隔符在首字符）。"""

    def test_directory_mapping_spec(self, tmp_path):
        from mitmproxy.addons.maplocal import parse_map_local_spec

        spec = parse_map_local_spec(f"|~u cdn.example.com|{tmp_path.as_posix()}")
        assert spec.matches is not None
        assert spec.local_path == tmp_path.resolve()

    def test_file_mapping_spec(self, tmp_path):
        from mitmproxy.addons.maplocal import parse_map_local_spec

        target = tmp_path / "app.js"
        target.write_text("console.log(1)", encoding="utf-8")
        # 单文件映射统一用 | 分隔符：Windows 路径中的 / 不会与分隔符冲突
        spec = parse_map_local_spec(f"|~u \\.js$|{target.as_posix()}")
        assert spec.local_path == target.resolve()

    def test_missing_local_path_rejected(self, tmp_path):
        """配置时校验本地路径必须存在（map_local 源码 strict resolve）。"""
        import pytest

        from mitmproxy.addons.maplocal import parse_map_local_spec

        with pytest.raises(ValueError):
            parse_map_local_spec(f"|~u cdn.example.com|{(tmp_path / 'missing').as_posix()}")
