/**
 * syntax.js 单测：语法判定、JSON/HTML/JS/CSS 分词、搜索与分段合并管线。
 * 运行：node --test tests/test_ui_syntax.mjs（或 node tests/test_ui_syntax.mjs）
 */
import assert from "node:assert";
import { detectSyntaxLang, tokenize, findMatches, buildSegments, MAX_SEGMENTS } from "../ui_web/static/js/lib/syntax.js";

// ---- detectSyntaxLang：Content-Type 优先 ----
assert.strictEqual(detectSyntaxLang("application/json; charset=utf-8", "{}"), "json");
assert.strictEqual(detectSyntaxLang("text/html; charset=gbk", "<html></html>"), "html");
assert.strictEqual(detectSyntaxLang("text/xml", "<a/>"), "xml");
assert.strictEqual(detectSyntaxLang("application/javascript", "var a=1"), "js");
assert.strictEqual(detectSyntaxLang("text/css", "a{color:red}"), "css");
assert.strictEqual(detectSyntaxLang("text/event-stream", "data: 1"), "");
assert.strictEqual(detectSyntaxLang("", "hello world"), "");

// ---- detectSyntaxLang：内容启发式 ----
assert.strictEqual(detectSyntaxLang("", '{"a":1}'), "json");
assert.strictEqual(detectSyntaxLang("", "[1,2,3]"), "json");
assert.strictEqual(detectSyntaxLang("", "{ 不是 JSON"), "");
assert.strictEqual(detectSyntaxLang("", "<!DOCTYPE html><html></html>"), "html");
assert.strictEqual(detectSyntaxLang("", '<?xml version="1.0"?><a/>'), "xml");

// ---- tokenize JSON：键/字符串/数字/布尔/标点 ----
const jsonTokens = tokenize('{"name":"张三","age":18,"ok":true,"x":null,"arr":[1,2]}', "json");
const jsonTypes = jsonTokens.map((t) => `${t.type}:${t.text}`).join("|");
assert.ok(jsonTypes.includes("key:\"name\""), "JSON 键着色");
assert.ok(jsonTypes.includes("string:\"张三\""), "JSON 值字符串着色");
assert.ok(jsonTypes.includes("number:18"), "JSON 数字着色");
assert.ok(jsonTypes.includes("bool:true"), "JSON 布尔着色");
assert.ok(jsonTypes.includes("bool:null"), "JSON null 着色");
// 分段拼接必须无损还原原文
for (const sample of ['{"a":"\\u4e2d\\\\"b"}', "  {  }  ", "[1e-3,-0.5]"]) {
  assert.strictEqual(tokenize(sample, "json").map((t) => t.text).join(""), sample, "JSON 分段无损: " + sample);
}

// ---- tokenize HTML：标签/属性/字符串/注释/script 内容 ----
const html = '<div class="a" data-x=1><!-- 注释 --><script>{"k":1}</script></div>';
const htmlTokens = tokenize(html, "html");
const hJoined = htmlTokens.map((t) => t.text).join("");
assert.strictEqual(hJoined, html, "HTML 分段无损");
assert.ok(htmlTokens.some((t) => t.type === "tag" && t.text === "<div"), "HTML 标签名着色");
assert.ok(htmlTokens.some((t) => t.type === "attr" && t.text === "class"), "HTML 属性名着色");
assert.ok(htmlTokens.some((t) => t.type === "string" && t.text === '"a"'), "HTML 属性值着色");
assert.ok(htmlTokens.some((t) => t.type === "comment" && t.text.includes("注释")), "HTML 注释着色");
assert.ok(htmlTokens.some((t) => t.type === "key" && t.text === '"k"'), "script 内 JSON 二次着色");

// ---- tokenize JS ----
const jsTokens = tokenize('const a = 1; // 注释\nfunction f() { return "x"; }', "js");
assert.ok(jsTokens.some((t) => t.type === "key" && t.text === "const"), "JS 关键字着色");
assert.ok(jsTokens.some((t) => t.type === "comment" && t.text === "// 注释"), "JS 注释着色");
assert.ok(jsTokens.some((t) => t.type === "number" && t.text === "1"), "JS 数字着色");
assert.ok(jsTokens.some((t) => t.type === "string" && t.text === '"x"'), "JS 字符串着色");

// ---- tokenize CSS ----
const cssTokens = tokenize(".a { color: red; /* c */ background: url('x') } .b {}", "css");
assert.ok(cssTokens.some((t) => t.type === "key" && t.text === ".a "), "CSS 选择器着色");
assert.ok(cssTokens.some((t) => t.type === "attr" && t.text === " color"), "CSS 属性名着色");
assert.ok(cssTokens.some((t) => t.type === "comment" && t.text === "/* c */"), "CSS 注释着色");

// ---- findMatches：大小写不敏感、区间正确 ----
assert.deepStrictEqual(findMatches("abcAbcABC", "abc"), [[0, 3], [3, 6], [6, 9]]);
assert.deepStrictEqual(findMatches("abc", ""), []);
assert.deepStrictEqual(findMatches("abc", "x"), []);

// ---- buildSegments：无搜索 = token 原样；有搜索 = 命中段 match=true ----
const plain = buildSegments('{"name":"value"}', "json", "");
assert.strictEqual(plain.map((t) => t.text).join(""), '{"name":"value"}');
assert.ok(plain.every((t) => !t.match));

const seg = buildSegments('{"Name":"valueName"}', "json", "name");
assert.strictEqual(seg.map((t) => t.text).join(""), '{"Name":"valueName"}', "命中分段无损");
assert.strictEqual(seg.filter((t) => t.match).length, 2, "两处命中（键 Name 与值 valueName）");
assert.ok(seg.every((t) => !t.match || t.text.toLowerCase() === "name"), "命中段文本恰为关键字");
// 搜索高亮保留语法色：命中段必须带所属 token 的类型（键=key、字符串值=string）
const hitTypes = seg.filter((t) => t.match).map((t) => t.type);
assert.deepStrictEqual(hitTypes, ["key", "string"], "命中段保留所属 token 类型（key/string）");
// 缩进 JSON（段起点落在空白/标点上）同样保类型不串色；值 'xname' 内含第二处命中
const pretty = JSON.stringify({ name: "xname" }, null, 2);
const prettySegs = buildSegments(pretty, "json", "name");
assert.strictEqual(prettySegs.map((t) => t.text).join(""), pretty, "缩进 JSON 命中分段无损");
const prettyHits = prettySegs.filter((t) => t.match).map((t) => t.type);
assert.deepStrictEqual(prettyHits, ["key", "string"], "缩进 JSON 命中段类型正确（起点不在命中处也保类型）");
// 跨 token 边界的命中：命中落在多个 token 内时各子段继承各自 token 类型
const cross = buildSegments('{"keyname":"x"}', "json", "name");
const crossJoined = cross.map((t) => t.text).join("");
assert.strictEqual(crossJoined, '{"keyname":"x"}', "跨 token 命中无损");
assert.ok(cross.some((t) => t.match && t.type === "key"), "跨 token 命中：key 部分带 key 类型");

// 搜索优先级：有关键字但无命中 → 保持 token 着色输出
const noHit = buildSegments('{"a":1}', "json", "zzz");
assert.ok(noHit.some((t) => t.type === "key"), "无命中时保持语法着色");

// 段数上限降级：命中密集超限时退化为纯文本+命中标记
const dense = ("x".repeat(3) + "abc").repeat(6000); // 18000 段候选
const fallback = buildSegments(dense, "", "abc");
assert.strictEqual(fallback.map((t) => t.text).join(""), dense, "降级后分段仍无损");
assert.ok(fallback.length <= MAX_SEGMENTS, "降级后段数不超上限");

console.log("test_ui_syntax ALL PASS");
