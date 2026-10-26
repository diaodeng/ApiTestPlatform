# 定位器健康度标记 + CSS 定位器生成器（详细设计）

- 日期：2026-10-26
- 状态：设计稿（未实施）
- 前置：录制锚点定位器已实施（2026-10-26，`d98cd41d`，见 `web/public/docs/updates/2026-10-26-recording-anchor-locator.md`）
- 范围：一期合做「定位器健康度标记」与「CSS 定位器生成器」，二者共用命中验证链路

## 1. 背景与目标

锚点定位器解决"录制时自动生成"，本设计解决"人工发现与手动修"：

- 用户在运行记录里看到步骤失败/靠索引兜底点错，但编辑器里看不出哪个步骤定位器质量差（健康度不可见）；
- 用户想手改定位器却不会 CSS 语法（`:has-text()`、属性选择器、组合器），没有辅助工具；
- 手改后无法在保存前验证效果，只能跑一次完整回放试错。

一期交付两个能力：

1. **健康度标记**：版本编辑器步骤列表/步骤详情里，每个带定位器的步骤显示定位器质量徽标（绿/黄/红），只读；
2. **定位器生成器**：步骤详情弹窗里的可视化定位器构造面板，分四段拼接选择器 + Agent 实测命中预览，改一段点一次立即看到"匹配 N 个"。

## 2. 总体架构与数据流

```
┌────────────────────────┐      ┌──────────────────────────────┐
│ web 编辑器（Vue3）       │      │ server（FastAPI）             │
│  步骤列表 ── 健康度徽标  │      │  POST /webcase/locator-probe │
│  步骤详情 ── 生成器面板  │ ───► │   （鉴权+参数校验+转发）        │ ───► Agent WS
│  （纯前端拼接/解释）      │      │   复用既有 agent WS 下发链路    │      （client_new）
└────────────────────────┘      └──────────────────────────────┘      │
        ▲                                                              ▼
        └────── 命中列表（每个元素的文本摘要+可见性） ◄──── locator_probe 结果事件
```

职责边界（遵循 AGENTS.md 分层）：

- **controller**：新增 `locator_probe` 下发接口，只做协议（Pydantic 模型）、鉴权（`hrm:webcase:edit` 或对齐录制回放权限）、Agent 在线校验与转发；响应模型复用网关桥契约（业务数据放 `result` 内）。
- **service**：新增 `web_locator_probe_service.py`（按职责命名，不塞进 web_case_service 主文件），负责：组装命令消息、跨进程派发（**必须用 `agent_send_gateway.send_message_cross_process`，禁直调 send_message**——Celery worker/多进程场景 WS 注册表不可见的既有结论）、等待结果（带超时）、落一条审计（复用 oper_log 或独立轻表，一期建议 oper_log 即可）。
- **client_new**：`web_test_service.py` 新增 `locator_probe` 命令处理：在录制会话**之外**打开一个临时 page（复用既有浏览器会话管理），执行选择器解析，返回命中摘要；不改注入脚本（探针不走录制事件）。
- **web 编辑器**：纯前端做选择器拼接、语义解释、健康度推导；不做任何 CSS 解析库引入（拼接是结构化的，不需要 parse 任意 CSS）。

## 3. 命中验证的两端实现

### 3.1 服务端/Agent 端（真值来源）

client_new `web_test_service.py` 新增命令 `locator_probe`：

```python
# 请求（服务端下发）
{
  "requestType": <复用 webui 整型通道或新整型，按网关桥枚举约定>,
  "type": "locator_probe",
  "payload": {
    "probe_id": "uuid",           # 关联请求与响应
    "url": "https://...",         # 可选：先导航再探（首次验证场景）；留空则复用当前页
    "selectors": [                # 支持一次批量探多个候选（编辑器把整条候选链都发来）
      {"locatorType": "css", "locatorValue": {"selector": "..."}},
      {"locatorType": "role", "locatorValue": {...}}
    ],
    "timeout_ms": 2000
  }
}
```

执行逻辑（复用 `_build_locator`，不重写解析器）：

1. 逐个 locator 构建 Playwright Locator；css 含 `:has-text()` 直接交给 Playwright（原生支持）；
2. 收集 `count()`；count>0 时取前 5 个元素做摘要：`innerText`（截断 60 字）、`visible`、`boundingBox`（前 5 不够就只报 count）；
3. 返回：

```python
{
  "type": "locator_probe_result",
  "payload": {
    "probe_id": "uuid",
    "results": [
      {"locatorType": "css", "selector": "...", "count": 3,
       "samples": [{"text": "...", "visible": True}, ...],
       "error": null}          # 解析异常时 error 带 Playwright 原始报错
    ],
    "page_url": "当前页面 URL"
  }
}
```

注意：探针 page 用完即关，不进录制事件流、不落步骤快照；探针执行期间要跳过录制注入脚本（`add_init_script` 只加在录制会话上，探针 page 不加即可天然隔离）。

### 3.2 编辑器端（离线快推导，无 Agent 时降级）

纯前端对**单个**选择器做"结构化拼接→字符串"，不做真实验证；健康度徽标一期不调 Agent（成本高），数据来源用两层：

- **录制期已知**：快照里存了 `matchCount/targetIndex/uniqueness`（锚点功能已有），编辑器直接展示——绿=unique、黄=indexed/ambiguous、红=missing；
- **回放期回填**：运行记录 attempts 里已有 `tries/rawCount/visibleCount/error`（这次排查就是靠它），编辑器把该步骤最近一次运行的 rawCount 映射为徽标（raw=1 绿、raw>1 黄、超时/0 红），并在徽标 tooltip 里给运行证据。

两层都没有的步骤不显示徽标。二期可再加"编辑器批量探活"按钮（对版本全部步骤发一轮 probe），一期不做。

## 4. 定位器生成器面板 UI 设计

### 4.1 入口与位置

步骤详情弹窗（StepDetailDialog，Web 用例与配置任务共用组件）的定位器卡片区域内：

- 每条定位器行尾加「编辑」按钮（hover 显示）→ 打开生成器抽屉（el-drawer，append-to-body，遵循既有弹窗层级规范）；
- 定位器卡片头部加「新建定位器」按钮 → 打开空面板；
- 现有"定位器优先级排序/启停"交互不动，生成器保存即插入候选列表并置为可拖动项。

### 4.2 面板结构（自上而下）

```
┌─ 定位器生成器 ────────────────────────────────┐
│ 目标元素预览：[录制快照 elementText / 截图小图]  │
│──────────────────────────────────────────────│
│ ① 定位方式（单选 radio，中文说明）：            │
│   ○ CSS 选择器（默认，功能最全）               │
│   ○ 角色定位 role（推荐用于按钮/选项，最稳定）  │
│   ○ 文本定位 text（按可见文字匹配）             │
│   ○ 属性定位（id/name/data-testid/placeholder）│
│──────────────────────────────────────────────│
│ ② 分段拼接（CSS 方式时显示，四段）：            │
│  锚点容器  [tag▼][class▼ 或手输]  ⓘ"在哪个容器内找" │
│  容器文字  [输入框________]  ⓘ"容器内包含的文字，如字段名 Store" │
│  目标元素  [tag▼][class▼] ⓘ"目标长什么样"      │
│  附加条件  [无▼: 前N个/文本等于/文本包含/可见]   │
│──────────────────────────────────────────────│
│ ③ 生成结果：                                   │
│   selector: div.search-form-item:has-text("Store") input.ant-select-search__field │
│   语义解释：在包含文字「Store」的 search-form-item 容器内，      │
│           找 class 为 ant-select-search__field 的 input 元素    │
│──────────────────────────────────────────────│
│ ④ 验证区：                                     │
│   [在 Agent 上验证 ▼ 选浏览器会话]  → 结果：      │
│   ✔ 命中 1 个（可见，文本 "Store"）             │
│   ✖ 命中 0 个：请检查容器文字拼写               │
│   ⚠ 命中 3 个：加附加条件或扩大容器文字区分度      │
│──────────────────────────────────────────────│
│            [取消]  [保存并设为首选]  [保存]      │
└──────────────────────────────────────────────┘
```

### 4.3 交互细节

- **候选值来源**：tag/class 下拉选项从该步骤 targetSnapshot 的 css 链拆解预填（录制时已保存）；没有快照（手写场景）时自由输入；
- **role 方式**：两个输入（role 下拉：button/link/option/textbox/checkbox…带中文说明；name 文本），role 值列表与执行端 `inferRole` 的产出对齐；
- **附加条件**：`:nth(n)`（"取第 N 个，从 1 开始"）、`:has-text("x")`（追加到目标段）、`visible`（提示：执行器天然等待可见，一般无需选）；
- **实时拼接与解释**：输入变化即重拼字符串并更新中文解释；解释文案模板按段组合，空段自动省略；
- **验证按钮**：调 §3.1 探针接口，把面板当前选择器**连同该步骤既有候选链一起**发过去（一次往返看全部对比）；Agent 离线时按钮禁用并提示"Agent 不在线，可保存但暂无法验证"；
- **保存护栏**：命中 0 → 红，禁止设为首选（允许保存为禁用候选）；命中>1 → 黄，可保存可设首选但确认框提示"匹配 N 个元素，回放将取第 1 个"；命中=1 → 无拦截；
- **保存动作**：写入步骤 locators 数组（复用现有步骤编辑保存链路，本地草稿态，走既有"保存版本"落库）。

### 4.4 覆盖的语法集合（第一期定死这六种）

| 语法 | 面板操作 | 中文说明（面板内 tooltip） |
|---|---|---|
| `tag.class` | tag+class 下拉 | 标签和样式类名 |
| `#id` / `[name="x"]` / `[data-testid="x"]` | 属性定位 radio | 元素的唯一标识属性，最稳定 |
| `ancestor descendant`（空格） | 分段的容器→目标 | 空格表示"在…内部找" |
| `:has-text("x")` | 容器文字输入 | 容器内包含该文字（子串匹配，Playwright 专属写法） |
| `[属性="值"]` | 附加条件扩展位 | 按属性精确匹配，如 `[data-id="123"]` |
| `.first()` / `.nth(n)` | 附加条件"前 N 个" | 多个匹配时取第几个（从 1 开始；尽量不用，页面变化会点错） |

XPath 不进第一期（语法复杂、易写出脆弱选择器，且面板分段模型不适配）；`>>` 链、`xpath=` 前缀同理。

## 5. 后端接口设计

### 5.1 探针下发

`POST /hrm/webcase/locator-probe`（路径归属 webcase 域控制器；配置任务编辑器复用同一接口，权限对齐配置任务编辑权限）

```python
class WebLocatorProbeItemModel(BaseModel):
    locator_type: Literal["css", "role", "text", "label", "placeholder", "test_id", "id", "name", "xpath"]
    locator_value: dict[str, Any]

class WebLocatorProbeRequestModel(BaseModel):
    agent_id: str | None = None          # 与执行/录制同一套 AgentSelect 双值形态
    agent_code: str | None = None
    url: str | None = None               # 可选导航地址（新浏览器会话场景）
    browser_session_id: str | None = None  # 可选：复用已有浏览器会话（有登录态验证才有意义）
    selectors: list[WebLocatorProbeItemModel] = Field(min_length=1, max_length=10)
    timeout_ms: int = Field(default=3000, ge=500, le=10000)
```

响应：`{"probeId": "...", "results": [...]}`（网关桥契约：业务数据放 result 内；BIGINT 无，无需字符串化处理）。

实现要点：

- service 层 `web_locator_probe_service.py`：
  - 组装命令消息 → `send_message_cross_process` 下发；
  - 结果等待：probe_id 关联，`asyncio.Event` + timeout（探针总耗时控制在 timeout_ms + 5s 网络/启动余量内）；
  - Agent 离线 → 立即返回明确错误码（不静默）；
  - 浏览器会话复用：无则临时开 headless 新会话（无登录态，仅适合不用登录的页面），有则复用（URL 不导航）；响应里回 `pageUrl` 让前端判断"探的是不是登录页"；
- 安全：url 参数做协议白名单（http/https）+ 禁止 file://；不校验凭证绑定域名白名单（探针只读页面，不写不截流），但响应不回页面截图，只回文本摘要，避免借探针绕权限看页面。

### 5.2 权限

新权限点 `hrm:webcase:locator-probe`，与 `hrm:webcase:edit` 同组默认授权；配置任务侧复用其编辑权限组。菜单/按钮不新增可见入口（面板内按钮），权限只在接口层校验。

## 6. 健康度徽标设计

位置：步骤列表行（定位器数量旁小圆点）+ 步骤详情定位器卡片头。

| 徽标 | 判定（优先取录制快照 uniqueness，无则取最近运行 rawCount） | tooltip 文案 |
|---|---|---|
| 绿 unique | 任一候选 `uniqueness=unique`，或 rawCount=1 | 定位器可唯一命中元素 |
| 黄 indexed/ambiguous | 全部候选 indexed/ambiguous，或 rawCount>1 | 多个元素匹配，回放按序号取第 N 个——页面结构变化时可能点错，建议改用语义定位 |
| 红 missing/timeout | 全部候选 missing，或最近运行超时/0命中 | 录制后未验证命中，或上次运行未找到元素 |

数据获取：编辑器加载版本步骤时快照字段已在 steps_json 内，零额外请求；"最近运行 rawCount"从运行记录详情接口的 attempts 取（编辑器不主动拉，打开步骤详情弹窗时若已有运行记录缓存则补显）。

## 7. 实施拆分（建议两个 PR）

**PR-1 服务端+Agent（可独立发布）**
1. client_new：`locator_probe` 命令处理 + 临时 page 管理 + 单测（stub page 对象验证 count/samples 组装）；
2. server：`web_locator_probe_service.py` + controller 路由 + Pydantic 模型 + 跨进程派发（走 agent_send_gateway）+ 审计落库 + 权限点；
3. 契约测试：请求/响应模型、超时分支、Agent 离线分支。

**PR-2 前端（依赖 PR-1）**
1. `LocatorBuilder` 组件（同域子组件，放 `web/src/components/web-step-editor/` 或既有的步骤详情组件目录）：四段拼接 + 实时解释 + 保存护栏；
2. StepDetailDialog 接入（入口按钮、抽屉、候选列表写回）；
3. 健康度徽标（纯前端，可先于探针独立上线——徽标数据源是快照与运行记录，不依赖探针接口）；
4. 用户文档：`web/public/docs` 补「定位器编辑与生成器」说明（功能、入口、每段含义、验证方法、常见问题），history.md 登记更新记录。

## 8. 风险与开放问题

- **探针 page 的登录态**：不复用会话时探的是未登录页面，命中数可能误导（元素被 SSO 重定向掉了）。前端在响应 pageUrl 与请求 url 不一致时显式提示"页面被重定向到 {pageUrl}，建议选择已登录的浏览器会话再验证"；
- **探针并发**：同一 Agent 同时只跑一个探针（Agent 端按 probe_id 串行丢弃后来的），编辑器侧防抖 500ms；
- **配置任务编辑器共用**：两域步骤模型同构（steps_json/locators），组件直接复用；但配置任务有"片段引用"的只读态，片段内步骤的定位器编辑入口要禁用（片段更新机制会覆盖），入口按钮对引用态隐藏；
- **`:has-text` 大小写**：Playwright 的 `:has-text` 大小写敏感、修剪空白；面板容器文字输入旁提示"区分大小写"，验证结果与预期不符时优先查大小写；
- **性能**：探针 timeout 上限 10s，超时即报错不重试（用户手动重发）；批量一次最多 10 个选择器（候选链全量对比够用）。

## 9. 与既有能力的衔接（后续迭代方向，本期不做）

- 锚点生成失败（录制时未生成锚点）的步骤，编辑器徽标黄色提示，一键"带入生成器"预填四段；
- 二期"批量探活"：版本发布前对全部步骤定位器跑一轮探针，出健康度报告（可作为发布前置检查项）；
- 智能修复建议：探针 0 命中时，用录制快照 css 链在当前页面做相似度匹配，给出"最接近的元素"候选（一期不做，Playwright `aria` 快照可支撑）。
