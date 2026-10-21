"""mitmproxy 流量 Body 编码推断与解码工具。

设计口径（按展示优先级）：
1. 命中：mitmproxy 自带的 ``infer_content_encoding`` 推断编码
   （BOM → Content-Type charset → HTML meta / XML 声明 / CSS @charset →
   json/html/xml/js/css 默认 utf-8 → gb2312/gbk 升级 gb18030 → latin-1 兜底），
   用它成功解码出合法文本（无替换符）即直接使用；
2. 兜底：推断编码解码失败或结果含 U+FFFD 时，依次尝试 gb18030、utf-8，
   仍失败则按 utf-8 + errors="replace" 展示；
3. 用户手动选择编码时跳过推断，按指定编码解码（同样带 gb18030/utf-8 兜底）。

不使用"本机系统编码"参与解码：本机 ANSI 代码页与响应实际编码无关，
跟随本机编码展示会导致同一响应在不同电脑显示不一致。
"""

import codecs

from mitmproxy.net.http.headers import infer_content_encoding

# 常见编码候选：推断失败时按顺序兜底；同时作为前端下拉的可选值来源
SUPPORTED_ENCODINGS = (
    "utf-8",
    "gb18030",
    "big5",
    "shift_jis",
    "euc-kr",
    "latin-1",
)

# 推断失败后的自动兜底尝试顺序（gb18030 优先于 utf-8：GB 系误判为 latin-1 时
# utf-8 几乎总能"成功"出乱码文本，先试 gb18030 才能救回中文站点）
FALLBACK_ENCODINGS = ("gb18030", "utf-8")

# 单条 Body 参与解码的最大字节数：超长 Body（如文件流）按前缀采样推断，
# 避免整段解码的性能开销；展示层自身另有截断。
DECODE_SAMPLE_LIMIT = 200_000


def infer_encoding(content: bytes, content_type: str) -> str:
    """
    推断 Body 编码：基于 Content-Type 与内容特征（BOM/meta/xml 声明）。
    :param content: 原始字节
    :param content_type: Content-Type 头
    :return: 编码名称（始终有返回值，mitmproxy 实现自带 latin-1 兜底）
    """
    inferred = infer_content_encoding(content_type or "", content or b"")
    return _normalize_encoding(inferred) or "utf-8"


def decode_body(
    content: bytes,
    content_type: str,
    preferred_encoding: str | None = None,
) -> tuple[str, str]:
    """
    将 Body 字节解码为展示文本，并给出实际使用的编码。

    编码探测用采样（DECODE_SAMPLE_LIMIT 截断），**解码始终用完整字节**：
    此前版本把采样截断后的文本直接当结果返回，超长 JSON 会被从中间切断，
    前端 JSON 格式化报 Unterminated string / Expected ',' or '}'（position 恒
    紧贴 20 万），而代理转发的原始数据是完整的——应用能正常使用、抓包看不全。

    实现约定：
    - 编码"命中"的判定只用采样段（成功且无替换符），避免全文多次解码；
      采样能整段干净解码时，同一编码对全文解码几乎必然成功（多字节编码
      恰好切在字符边界外的概率仅存在于尾部 1 个字符，属可接受误差）。
    - 全文解码若仍失败（罕见：采样干净但全文含坏字节），按 utf-8+replace
      兜底展示，保证永不抛异常。

    :param content: 原始字节（完整）
    :param content_type: Content-Type 头
    :param preferred_encoding: 用户手动指定的编码；为空时走自动推断链
    :return: (解码文本（完整）, 实际使用的编码名称)
    """
    if not content:
        return "", "utf-8"

    sample = content[:DECODE_SAMPLE_LIMIT]

    # 用户手动指定编码：跳过推断，按指定编码解码全文，失败再走统一兜底
    if preferred_encoding:
        normalized = _normalize_encoding(preferred_encoding)
        if normalized:
            return _decode_full_with_fallback(content, sample, normalized)
        # 非法编码名按未指定处理，避免抛异常中断展示链路

    # 编码推断只用采样：BOM/charset/meta 特征都在头部，采样足够
    inferred = infer_encoding(sample, content_type)
    sample_text = _try_decode(sample, inferred)
    if sample_text is not None and "\ufffd" not in sample_text:
        # 采样命中：同一编码对全文解码（文本类 Body 通常一次成功）
        full_text = _try_decode(content, inferred)
        if full_text is not None:
            return full_text, inferred
        # 采样干净但全文含坏字节（罕见）：utf-8+replace 兜底展示，不丢内容
        return content.decode("utf-8", errors="replace"), inferred

    # 推断编码失败或采样出现替换符（推断错误/编码不完整），按候选顺序兜底
    return _decode_full_with_fallback(content, sample, inferred)


def _decode_full_with_fallback(content: bytes, sample: bytes, first_encoding: str) -> tuple[str, str]:
    """
    按 first_encoding → 兜底候选顺序确定可用编码，并用该编码解码**完整字节**。
    编码可用性仍按采样段判定（成功且无替换符），避免对全文反复试错解码；
    确定编码后全文一次解码，全文解码失败时按 utf-8+replace 展示。
    :param content: 完整原始字节
    :param sample: 采样字节（前 DECODE_SAMPLE_LIMIT 字节）
    :param first_encoding: 首选编码
    :return: (解码文本（完整）, 实际使用的编码名称)
    """
    tried = [first_encoding]
    tried.extend(enc for enc in FALLBACK_ENCODINGS if enc != first_encoding)
    for encoding_name in tried:
        text = _try_decode(sample, encoding_name)
        if text is not None and "\ufffd" not in text:
            full_text = _try_decode(content, encoding_name)
            if full_text is not None:
                return full_text, encoding_name
            return content.decode("utf-8", errors="replace"), encoding_name
    # 采样上全部失败：全文按 utf-8+replace 展示（与旧兜底语义一致，永不抛异常）
    return content.decode("utf-8", errors="replace"), "utf-8"


def _try_decode(data: bytes, encoding_name: str) -> str | None:
    """
    用指定编码解码，失败返回 None。
    :param data: 原始字节
    :param encoding_name: 编码名称
    :return: 解码文本或 None
    """
    normalized = _normalize_encoding(encoding_name)
    if not normalized:
        return None
    try:
        text = data.decode(normalized)
    except (UnicodeDecodeError, LookupError):
        return None
    # UTF-16/32 的 BOM 分支解码后首字符会残留 U+FEFF（ codec 不吞 BOM），展示前剥离
    if normalized.startswith(("utf-1", "utf-3")):
        text = text.lstrip("\ufeff")
    return text


def _normalize_encoding(encoding_name: str | None) -> str | None:
    """
    归一化编码名称：小写别名统一为 Python codec 名，未知编码返回 None。
    :param encoding_name: 原始编码名称（可能是 gb2312/gbk/utf8 等别名）
    :return: 归一化后的编码名称或 None
    """
    if not encoding_name:
        return None
    name = str(encoding_name).strip().lower()
    if not name:
        return None
    # gb2312/gbk 是 gb18030 的子集，统一升级以扩大可解码范围（与 mitmproxy 口径一致）
    if name in ("gb2312", "gbk"):
        name = "gb18030"
    # 常见无连字符别名统一为标准 codec 名，保证前端展示与手动传参口径一致
    alias = {"utf8": "utf-8", "utf-8-sig": "utf-8-sig", "latin1": "latin-1", "latin-1": "latin-1"}
    name = alias.get(name, name)
    try:
        codecs.lookup(name)
    except LookupError:
        return None
    return name
