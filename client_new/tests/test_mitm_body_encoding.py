"""mitmproxy Body 编码链测试：编码推断、解码兜底、手动重解码、二进制判定。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.mitm_body_encoding import decode_body, infer_encoding


def test_utf8_json_default():
    """UTF-8 JSON 应按 utf-8 命中，不走兜底。"""
    text, encoding = decode_body('{"姓名": "张三"}'.encode(), "application/json")
    assert text == '{"姓名": "张三"}'
    assert encoding == "utf-8"


def test_gbk_with_charset_declaration():
    """Content-Type 带 charset=gbk 时应命中 gb18030（GBK 升级超集）。"""
    text, encoding = decode_body("中文内容".encode("gbk"), "text/html; charset=gbk")
    assert text == "中文内容"
    assert encoding == "gb18030"


def test_gbk_html_without_charset_falls_back():
    """GBK HTML 无 charset：推断默认 utf-8 失败，应兜底 gb18030 而非出替换符。"""
    html = "<html><body>中文测试</body></html>".encode("gbk")
    text, encoding = decode_body(html, "text/html")
    assert text == "<html><body>中文测试</body></html>"
    assert encoding == "gb18030"


def test_manual_encoding_overrides_inference():
    """手动指定 gb2312 应按 gb18030 解码（别名归一化）。"""
    text, encoding = decode_body("中文".encode("gbk"), "text/html", preferred_encoding="gb2312")
    assert text == "中文"
    assert encoding == "gb18030"


def test_manual_invalid_encoding_falls_back():
    """手动传入未知编码名应回退自动链，而不是抛异常。"""
    text, encoding = decode_body("中文".encode("gbk"), "text/html; charset=gbk", preferred_encoding="not-a-codec")
    assert text == "中文"
    assert encoding == "gb18030"


def test_utf16_bom_stripped():
    """UTF-16 BOM 内容解码后不应残留 U+FEFF。"""
    text, encoding = decode_body("中文响应".encode("utf-16"), "text/html; charset=utf-16")
    assert text == "中文响应"
    assert encoding.startswith("utf-16")


def test_utf8_sig_bom_stripped():
    """UTF-8 BOM 内容应按 utf-8-sig 命中且无 BOM 残留。"""
    text, encoding = decode_body("中文响应".encode("utf-8-sig"), "text/html")
    assert text == "中文响应"
    assert encoding == "utf-8-sig"


def test_binary_content_type_reports_empty_encoding():
    """二进制 Content-Type 且字节不可打印时应返回二进制占位与空编码。"""
    from services.mitmproxy_service.mock_handle import MockHandle

    handle = MockHandle()
    body, encoding = handle._format_content(b"\x00\x01\x02\xff\xfe", "application/octet-stream")
    assert encoding == ""
    assert body.startswith("<binary content:")


def test_decode_flow_body_manual_gb18030():
    """decode_flow_body：GBK 响应手动指定编码应返回正确文本与实际编码。"""
    from mitmproxy.http import Response

    from services.mitmproxy_service.mock_handle import MockHandle

    handle = MockHandle()
    flow_id = "test-flow-1"
    response = Response.make(
        200,
        "中文响应内容".encode("gbk"),
        {"Content-Type": "text/html"},
    )

    class _FakeRequest:
        id = flow_id

    class _FakeFlow:
        id = flow_id
        request = _FakeRequest()
        response = None  # 类属性占位，实例化后覆盖

    # 模拟 request 阶段注册存活 flow（decode_flow_body 只依赖 flow.response）
    fake_flow = _FakeFlow()
    fake_flow.response = response
    handle._live_flows[flow_id] = fake_flow  # type: ignore[assignment]

    result = handle.decode_flow_body(flow_id, "response", "gb18030")
    assert result is not None
    assert result["body"] == "中文响应内容"
    assert result["encoding"] == "gb18030"


def test_decode_flow_body_missing_flow_returns_none():
    """不存在的 flow_id 应返回 None 而不是抛异常。"""
    from services.mitmproxy_service.mock_handle import MockHandle

    handle = MockHandle()
    assert handle.decode_flow_body("no-such-flow", "response", "utf-8") is None


def test_infer_encoding_bom_priority():
    """BOM 优先于 Content-Type charset 声明。"""
    # UTF-8 BOM 内容但声明 GBK：BOM 优先命中 utf-8-sig
    encoding = infer_encoding("中文".encode("utf-8-sig"), "text/html; charset=gbk")
    assert encoding == "utf-8-sig"


def test_oversized_json_decoded_completely():
    """超 20 万字节的 JSON 必须完整解码，不得按采样截断（/pos/init 实测缺陷回归）。

    历史缺陷：decode_body 只解码前 DECODE_SAMPLE_LIMIT(200000) 字节并当完整结果
    返回，超长响应被从中间切断，前端 JSON 格式化报 Unterminated string /
    Expected ',' or '}'（position 恒紧贴 20 万），而代理转发的原始数据是完整的。
    """
    import json as _json

    big = {"code": "0000", "data": [{"name": f"param_{i}", "value": "x" * 40} for i in range(3000)]}
    raw = _json.dumps(big).encode("utf-8")
    assert len(raw) > 200_000, "测试数据必须超过采样上限才有回归意义"

    text, encoding = decode_body(raw, "application/json")
    assert len(text) == len(raw), "解码文本长度必须等于原始字节数（不截断）"
    # 完整性：解析成功且末尾数据仍在
    parsed = _json.loads(text)
    assert parsed["data"][-1]["name"] == "param_2999"


def test_oversized_gbk_decoded_completely():
    """超采样上限的 GBK HTML 同样必须完整解码（编码推断用采样、解码用全文）。"""
    html = "<html><body>" + "中文内容测试" * 30000 + "</body></html>"
    raw = html.encode("gbk")
    assert len(raw) > 200_000

    text, encoding = decode_body(raw, "text/html")
    assert text == html
    assert encoding == "gb18030"


def test_oversized_json_format_content_parses():
    """端到端：_format_content 对超长 JSON 响应应返回可解析的完整格式化文本。"""
    import json as _json

    from services.mitmproxy_service.mock_handle import MockHandle

    handle = MockHandle()
    big = {"code": "0000", "data": [{"name": f"param_{i}", "value": "x" * 40} for i in range(3000)]}
    raw = _json.dumps(big).encode("utf-8")
    body, encoding = handle._format_content(raw, "application/json")
    assert "JSON 格式化失败" not in body  # 展示链路不会走到前端报错文案（此处防御性断言）
    parsed = _json.loads(body)
    assert parsed["data"][-1]["name"] == "param_2999"
