"""流式透传决策纯函数与配置默认值/旧配置兼容的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import (
    MitmProxyConfigModel,
    StreamPassthroughConfigModel,
    WebsocketMonitorConfigModel,
)
from services.mitmproxy_service.stream_passthrough import (
    exceeds_threshold,
    match_file_type,
    parse_threshold_bytes,
    should_stream_request,
    should_stream_response,
)


class TestThresholdAndTypes:
    """体积阈值与类型匹配口径。"""

    def test_parse_threshold_bytes_default_and_clamp(self):
        """非法阈值兜底 1MB，最小 1 字节。"""
        assert parse_threshold_bytes(1.0) == 1024 * 1024
        assert parse_threshold_bytes(0) == 1024 * 1024
        assert parse_threshold_bytes(-3) == 1024 * 1024
        assert parse_threshold_bytes("abc") == 1024 * 1024
        assert parse_threshold_bytes(float("nan")) == 1024 * 1024

    def test_exceeds_threshold(self):
        """超过阈值判定：>= 阈值透传，缺失/非法 Content-Length 不判定。"""
        assert exceeds_threshold(1.0, 1024 * 1024) is True
        assert exceeds_threshold(1.0, 1023) is False
        assert exceeds_threshold(1.0, None) is False
        assert exceeds_threshold(1.0, "") is False
        assert exceeds_threshold(1.0, "not-a-number") is False
        assert exceeds_threshold(1.0, 0) is False

    def test_match_file_type_substring_case_insensitive(self):
        """类型关键词对 Content-Type 做子串匹配、忽略大小写。"""
        pattern = "video/,application/zip"
        assert match_file_type(pattern, "video/mp4") is True
        assert match_file_type(pattern, "Application/ZIP") is True
        assert match_file_type(pattern, "application/json") is False
        assert match_file_type(pattern, "") is False

    def test_match_file_type_multiline_and_spaces(self):
        """逗号/换行混排与空白清理。"""
        pattern = "video/,\n audio/ , application/pdf"
        assert match_file_type(pattern, "application/pdf") is True
        assert match_file_type(pattern, "audio/mpeg") is True
        assert match_file_type(pattern, "text/html") is False


class TestStreamDecision:
    """请求/响应透传判定（含总开关与方向开关）。"""

    def make_config(self, **kwargs) -> StreamPassthroughConfigModel:
        return StreamPassthroughConfigModel(**kwargs)

    def test_disabled_returns_false(self):
        cfg = self.make_config(enabled=False)
        assert should_stream_response(cfg, 10 * 1024 * 1024, "video/mp4") is False
        assert should_stream_request(cfg, 10 * 1024 * 1024, "application/zip") is False

    def test_response_threshold(self):
        cfg = self.make_config(enabled=True, size_threshold_mb=1.0)
        assert should_stream_response(cfg, 2 * 1024 * 1024, "application/json") is True
        assert should_stream_response(cfg, 1024, "application/json") is False

    def test_response_file_type(self):
        """类型命中不分大小透传；关闭文件类型开关后仅体积生效。"""
        cfg = self.make_config(enabled=True, file_types_enabled=True)
        assert should_stream_response(cfg, None, "video/mp4") is True
        cfg2 = self.make_config(enabled=True, file_types_enabled=False)
        assert should_stream_response(cfg2, None, "video/mp4") is False

    def test_direction_switch(self):
        """方向开关分别控制请求/响应侧。"""
        cfg = self.make_config(enabled=True, stream_request=False, stream_response=True)
        assert should_stream_request(cfg, 10 * 1024 * 1024, "video/mp4") is False
        assert should_stream_response(cfg, 10 * 1024 * 1024, "video/mp4") is True

    def test_request_multipart_hits_file_type(self):
        """默认清单包含 multipart/form-data：大文件上传类型命中即透传。"""
        cfg = self.make_config(enabled=True)
        assert should_stream_request(cfg, None, "multipart/form-data; boundary=abc") is True


class TestConfigCompat:
    """配置模型默认值与旧配置文件兼容（extra=allow）。"""

    def test_defaults(self):
        cfg = MitmProxyConfigModel()
        assert cfg.stream_passthrough.enabled is False
        assert cfg.stream_passthrough.size_threshold_mb == 1.0
        assert cfg.stream_passthrough.file_types_enabled is True
        assert cfg.stream_passthrough.stream_request is True
        assert cfg.stream_passthrough.stream_response is True
        assert cfg.websocket_monitor.enabled is True
        assert cfg.websocket_monitor.message_limit == 500

    def test_old_config_without_new_fields(self):
        """旧配置文件（无新字段）加载后新配置使用默认值，行为不变。"""
        cfg = MitmProxyConfigModel.model_validate({"port": 9080, "is_mock": True})
        assert cfg.port == 9080
        assert cfg.stream_passthrough.enabled is False
        assert cfg.websocket_monitor.message_limit == 500

    def test_threshold_validator_clamp(self):
        """before 校验器兜底：非法值回退默认，超上限收敛到 10240MB。"""
        cfg = StreamPassthroughConfigModel(size_threshold_mb="abc")
        assert cfg.size_threshold_mb == 1.0
        cfg = StreamPassthroughConfigModel(size_threshold_mb=-1)
        assert cfg.size_threshold_mb == 1.0
        cfg2 = StreamPassthroughConfigModel(size_threshold_mb=999999)
        assert cfg2.size_threshold_mb == 10_240.0

    def test_ws_message_limit_validator(self):
        assert WebsocketMonitorConfigModel(message_limit=0).message_limit == 500
        assert WebsocketMonitorConfigModel(message_limit="x").message_limit == 500
        assert WebsocketMonitorConfigModel(message_limit=10**9).message_limit == 100_000
        assert WebsocketMonitorConfigModel(message_limit=100).message_limit == 100
