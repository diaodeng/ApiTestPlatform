## 2026-11-10
- 工单概览表格溢出与日志搜索结果列表越界修复：概览 tab 最新 AI 结论中的 Markdown 宽表格把整个概览撑宽、右侧被相似工单面板遮挡（descriptions table 布局被内容撑破）——已改 fixed 布局 + 单元格宽度收敛，表格自身横向滚动；日志查看弹窗搜索结果很多时列表溢出覆盖到详情收起区（结果表格高度按固定窗口值推算与实际面板脱节）——已改按内容区实测高度计算 + 面板溢出防御。纯前端改动，重建 dist 生效。详见：[变更记录](2026-11-10-ticket-overview-table-and-log-result-overflow.md)。
- AI分析结果飞书回帖卡片 2.0 不兼容元素修复：AI 分析完成后回帖工单群失败（飞书 400，code 230099 "unsupported tag note/action"）——11-09 卡片升级 schema 2.0 时底部置信度备注仍用经典 note 元素、"查看工单"按钮仍用经典 action 容器，2.0 卡片均不再支持。已改为 markdown 组件灰字备注行 + 独立 button 元素（behaviors.open_url 打开链接），修复后卡片已在测试群实发验证通过。服务端重启生效。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。
- AI分析记录完整展示所有人追问与结果 + 按类型分页拉取：工单详情「AI分析」tab 消息拉取改为按类型过滤（question/analysis/conclusion），20 条窗口不再被飞书同步镜像消息挤占，所有人的追问与 AI 结果完整可见（此前 prod INC00002245653B 早期追问被挤出窗口根因）；记录超一页显示「加载更早记录」按钮（接口新增 messageTypes 类型过滤与 beforeId 向前翻页游标，纯增量兼容，App 端等旧消费方零影响）；失败与取消任务也写入消息流（此前仅成功写消息），AI 结果消息带状态标签（分析完成/分析失败/已取消）；AI 消息发起人归属任务提交人（修复占位未生效遗留），自动化链路发起的显示「自动分析+系统」标识。服务端重启 + 前端重建 dist 生效，无库表变更。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。
- mitmproxy 管理本地规则弹窗表格布局优化：弹窗宽度改为主窗口 90%；表格增加边框线、单元格不换行（溢出省略+悬停看全文）；列宽调整——规则名 18%/匹配 14%/路径 30% 完整展示；操作列固定右侧（sticky），横向滚动时启停/编辑/删除按钮始终可见。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-rules-modal-table-layout.md)。
- mitmproxy 复制 cURL/HTTPie 报错修复：复制 ▾ 菜单选 cURL/HTTPie 报 `'Export' object has no attribute 'export'`——根因为调用 Export addon 实例时方法名写错（真实命令方法是 `export_str(format, flow)`），单测替身契约不一致 + 真实 Master 未真正注入导致漏测。已修 `export_str` 调用并让测试真实走到 Export 实例。raw 系列 3 种格式不受影响。仅 client_new 改动，需重新打包。详见：[变更记录](2026-11-10-mitm-export-curl-httpie-fix.md)。
- mitmproxy 存为 Mock 行为调整 + 规则列表即时可见：存为 Mock 不再自动打开「启用本地文件 Mock」总开关（只追加规则，是否启用由用户自行操作）；修复存为 Mock 后「管理本地规则」弹窗看不到新规则（须切页刷新）的问题——根因为只同步 session.config 未同步页面闭包 config。另附复制菜单 7 项格式说明与 locust/HAR 澄清：mitmproxy 12.2.3 原生 Export 体系即 5 种格式（curl/httpie/raw/raw_request/raw_response），无 locust 无 HAR，此前实现已完整对齐非缺失。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-save-mock-no-auto-enable-and-rules-refresh.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 保存配置无响应修复：设置弹窗点「保存配置」无任何响应——根因为 11-07 脚本配置升级为列表管理时（e670d9eb），保存回调中对已删除输入框的残留赋值行 `scriptPathInput` 未清理，执行即抛 ReferenceError 中断整个保存（含期间新增的录制回放、内存上限、粘性 Cookie 等配置均无法保存）。已删除残留行，仅 client_new 前端静态资源改动，需重新打包。详见：[变更记录](2026-11-10-mitm-save-config-scriptpathinput-fix.md)。
- mitmproxy 复制导出收敛 + 列表过滤表达式 + 粘性 Cookie：详情工具栏「复制 ▾」下拉收敛原三个复制按钮并新增 mitmproxy 原生导出格式（HTTPie/原始请求报文/原始响应报文/完整报文，共 7 项）；列表搜索框支持 `~` 开头的过滤表达式（~d 域名/~u 路径/~m 方法/~c 状态码/~s 状态说明，支持 & | ! 与括号组合，无效表达式不过滤并提示）；新增「粘性 Cookie」开关——命中表达式的请求服务器下发的 Set-Cookie 自动回填到后续同域请求，重放/文件回放时自动续登录态。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-copy-export-filter-stickycookie.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 内存保留上限配置化 + 清空按钮联动清理内存：原硬编码的内存保留上限（200 条/256MB LRU）开放为设置项「内存保留条数（50~2000）/内存保留上限 MB（64~2048）」，默认不变，保存后实时生效（调大=新建流量按新上限保留、已淘汰不复活；调小=立即淘汰超限旧记录），列表条数与重放按钮显隐自动跟随配置；「清空」按钮改为同时清理前端列表与代理内存原始数据（重放/完整 Body/存为 Mock 数据源立即释放）。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-live-flow-limit-config.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 存为 Mock + 列表/内存条数联动修正：流量详情区新增「存为 Mock」按钮——把选中流量的真实响应一键沉淀为本地 Mock 规则并立即生效（响应体落盘 mock_captured/ 目录、自动生成精确匹配规则追加进本地规则、总开关自动打开），零手写规则零造文件的 Mock 沉淀方式，仅响应已到达且未被内存淘汰的 HTTP 流量可用；同时列表条数上限与内存保留上限（200 条 LRU）对齐——默认 500→200、保存与消费两侧钳制、超过内存上限的列表旧行不显示重放按钮，消除"页面有数据、操作取不到"的错位。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-save-as-mock-limit-alignment.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 流量文件录制 + 从文件回放（Client Replay 二期）：设置弹窗新增「流量文件录制」组——开启后流量实时写入指定 .flows 文件（mitmproxy Save addon 机制，开关/路径保存即热生效，关闭即落盘收尾，仅记录 HTTP 流量，同文件重复录制为追加）；工具栏新增「从文件回放」——选择录制文件后其中全部 HTTP 请求按录制顺序批量重新发送（走当前完整处理链路，WS/TCP 自动跳过），兼容 mitmproxy 官方 -w 保存的文件。带副作用请求回放会真实再次执行，请确认文件内容。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-record-replay-file.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 流量重放（Client Replay 一期）：流量列表「状态」列新增「重放」按钮——把抓到的流量请求原样重新发送给真实服务器（与 mitmproxy 自带 web 页面 replay 行为一致），无需前置操作；结果为新流量记录（与原条目并存可对比），重放流量重新走完整处理链路（净化/改写/Mock/断点均生效）；仅 HTTP 流量可重放（WS/TCP/流式行不显示按钮），仅运行期间未淘汰的流量可重放。带副作用请求（POST/DELETE）重放会真实再次执行，请先确认。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-10-mitm-replay-flow.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。

## 2026-11-09
- AI分析结果代码块配色修复：MarkdownView 代码块文字淡灰不显眼（prod 工单 INC00002245653B 日志代码块实证）——根因是全局引入的 highlight.js monokai 主题给 `.hljs` 设深色底/浅灰字（color:#ddd），与组件浅色底叠加后文字与背景对比度极低；且日志代码块标注 `log` 语言不在 hljs common 语法集内走纯文本转义路径，文字继承浅灰。修复为 MarkdownView 内部接管代码块配色（`pre.hljs` 双类 + !important 强制浅底 #f6f8fa / 深字 #24292f），hljs 语法着色 span 正常显示，行内 code 同步设深字色。纯前端改动，重建 dist 生效。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。
- AI分析记录占位行内嵌消息流 + 追问发起人显示：活跃任务占位从记录区顶部独立卡片改为内嵌消息流末尾（紧跟最新追问之后，与普通 AI 记录同构、虚线边框区分），任务终态（成功/失败/取消）后被真实结果消息自然替换；占位行不再承载停止按钮（停止分析仍由发送按钮状态切换承担），出现时列表自动滚动到末尾保证状态可见；追问消息发起人从写死"我的追问"改为显示真实姓名（消息 createdByName，后端本就返回，prod 实证 question 消息 92 条全有真实姓名），AI 消息固定"AI分析"。纯前端改动，重建 dist 生效。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。
- AI分析tab「同步工单群」勾选项：工单详情「AI分析」tab 的「发送并分析」按钮旁新增「同步工单群」勾选（默认不勾）——默认不勾时本次追问的分析结果只留在 AI分析记录中、不回帖工单群话题，适合同一话题内反复追问而不频繁打扰群；勾选后本次结果回帖（与发起弹窗"本次回帖"效果一致）。后端消息接口新增 aiResultFollowUp 字段（follow/on/off，非法值归一 follow）并透传给AI追问任务，复用既有 aiResultFollowUpOverride 终态回帖判定；发起AI分析弹窗的三态下拉与同步自动化链路行为不变。前端重建 dist + 服务端重启生效，无库表变更。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。
- mitmproxy 启动异常修复（Unknown options）：周末提交把 anticache/anticomp/modify_headers/modify_body/map_local/scripts 六个 addon 动态注册选项提前到了 Options 构造参数，而默认插件集在 Master 构造时才装载注册选项表，构造即抛 Unknown options 导致 mitmproxy 会话秒退；修复为仅核心选项走构造参数，六个 addon 选项在 Master 构造完成后 options.update 写入（与热更新共用同一口径）。仅客户端改动，client_new 需重新打包。详见：[变更记录](2026-11-09-mitm-addon-options-unknown-fix.md)。
- 工单AI分析记录实时状态与页内停止 + 结果Markdown渲染：工单详情「AI分析」tab 新增活跃任务占位卡（等待执行/执行中/恢复中，3秒条件轮询仅活跃期产生请求，刷新页面状态不丢），「发送并分析」按钮在有进行中分析时自动切换为「停止分析」（复用既有取消接口，无需进任务历史弹窗）；AI 结果按 Markdown 渲染（新增公共 MarkdownView 组件），接入 AI分析记录/任务历史"原始输出"与"分析结果"分区渲染（保留"原始JSON"页签）/概览页结论字段；飞书结果回帖卡片升级为 schema 2.0 结构（markdown 组件支持表格/代码块渲染，正文一级标题自动剥除）；AI 分析提示词骨架同步新增 Markdown 输出格式与 JSON 编码约束（原模板中与之冲突的格式要求段建议在 prod 模板管理中删除）。前端重建 dist + 服务端重启生效，无库表变更、Agent 零改动。详见：[变更记录](2026-11-09-ticket-ai-status-markdown.md)，用户说明：[工单深度AI分析](../ticket_ai_analysis.md)。

## 2026-11-07
- mitmproxy 自定义脚本列表管理 + 直通连接可见性：原 script_path 单文件字段为死配置（从未被消费），升级为脚本列表——「管理脚本」弹窗维护（路径/备注/启停、支持选择文件），启用条目经 scripts 选项热加载/卸载（ScriptLoader 机制，脚本文件变更自动重载、异常隔离）；新增「直通连接可见性」开关（默认关）：开启后直通域名改走 tcp_hosts，仍不解密不可 Mock 但列表显示 TCP 占位行（域名/端口/透传字节数，消息上限 500 条/连接清理防累积），关闭走 ignore_hosts 最轻路径；tcp/ignore 互斥切换并入 _runtime_options_updates 统一口径。仅客户端改动，client_new 需重新打包。详见：[脚本列表与直通可见性](2026-11-07-mitm-scripts-list-tcp-visibility.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 过滤流量记录开关与设置分组顺序修正：新增「过滤流量记录到列表」开关（默认关=完全静音旧行为；开=命中过滤规则的流量仍显示在列表，带「滤」徽标仅展示、不参与断点/延迟/Mock，用于确认过滤规则命中情况）；设置弹窗分组顺序按链路判定顺序修正为「拦截白名单（allow）→直通域名（ignore）」（allow 判定在前），并在直通/白名单提示中明确：TLS 层直通的连接未解密无内容，机制上不产生流量记录（无法用开关改变）。仅客户端改动，client_new 需重新打包。详见：[过滤记录开关](2026-11-07-mitm-filter-record-switch.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 拦截白名单 / 上游客户端证书 / 上游校验 CA / 本地目录映射：新增「拦截白名单」（TLS 层 allow_hosts，直通域名的反向——仅清单内域名/IP 解密抓包、其余直通，判定顺序 allow 优先，可与直通组合"白名单内再排除"）；基础配置新增「上游客户端证书」（mTLS 场景 mitmproxy 出示客户端证书，单文件或按 SNI 命名目录）与「上游校验 CA」（配合关闭忽略 SSL 校验实现内网自签精细化校验）；Mock 链路新增「本地目录映射」（map_local：URL 正则映射本地文件/整目录树，正则捕获后缀自动对应本地文件，内核层执行不受 Mock 开关与包含/排除控制，响应固定 200，静态资源整站离线用）。实现抽取 _runtime_options_updates 统一十项运行时选项口径（构建传入与热更新共用），全部热生效免重启。仅客户端改动，client_new 需重新打包。详见：[白名单/证书/映射](2026-11-07-mitm-allow-clientcerts-maplocal.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 请求净化 / 规则化改写 / 断点过滤表达式：新增「请求净化」开关组（anticache 剥条件缓存头强制完整响应避免 304、anticomp 剥 Accept-Encoding 让上游返回明文）；新增「规则化改写」（modify_headers/modify_body 规则文本，规则以分隔符字符开头的 mitmproxy spec 格式，支持过滤表达式条件、\1 组引用与 @文件路径，改写先于断点与 Mock 执行）；断点规则升级支持 `~` 开头的 mitmproxy 过滤表达式（~d 域名/~m 方法/~u 路径/~b 内容，可用 & | ! 组合），与旧关键字子串口径按行混用向后兼容，非法表达式按不命中处理；三项均热生效（helper 统一为 _apply_runtime_options 热更新运行时选项）。设置弹窗链路表同步插入净化/改写环节。录制回放（save+replay）按规划单独立项。仅客户端改动，client_new 需重新打包。详见：[净化/改写/断点表达式](2026-11-07-mitm-sanitize-modify-breakpoint-filter.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。

## 2026-11-06
- mitmproxy 直通域名与设置链路化改版：新增「直通域名」（TLS 层 ignore_hosts）——清单中的域名/IP 整条连接不解密、不缓冲、原样转发，解决证书固定/mTLS/自带证书库应用走代理握手失败的问题（该域名流量列表不可见、不可 Mock）；清单支持域名含子域、`*.example.com`、IP 字面量与段内 `*` 通配，匹配在 TLS 握手前按 SNI/IP 判定（无法按数据类型）；属重启敏感配置，保存后自动重启代理。设置弹窗同步链路化改版：首屏新增「处理链路与优先级」表（环节顺序/配置位置/命中后效果），分组按链路顺序重排并标注作用层（直通域名 TLS 层 → 流量过滤观察层 → Mock 链路含包含排除本地规则 → 流式透传 Body 层 → WebSocket 监控 → 延迟），作用域/优先级/条件一眼可读。仅客户端改动，client_new 需重新打包。详见：[直通域名与设置改版](2026-11-06-mitm-passthrough-domains.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- mitmproxy 流式透传 / WebSocket 监控 / 内存治理：新增可选「流式透传」（超过体积阈值或命中文件类 Content-Type 的请求/响应体不整包缓冲、边收边转发，大文件上传下载不再撑爆代理；命中流量 Body 不可见，Mock/断点命中自动不透传，四项配置保存即热生效）；WebSocket 帧级消息在列表与详情展示（「WS」徽标+最近消息预览，消息条数上限默认 500，旁路记录不影响连接）；大 Body 展示文本超 10 万字符自动截断并支持「查看完整」按需取回全文（放大/复制/断点编辑自动取全文）；存活 flow 改为 LRU+字节预算淘汰（最近 200 条/总量 256MB），修复代理会话内存随时间无限增长。仅客户端改动，client_new 需重新打包。详见：[流式透传与内存治理](2026-11-06-mitm-stream-ws-memory.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- 客户端浏览器回退模式：缺少 WebView2 Runtime 的机器不再白屏——启动时自动切换浏览器回退（优先 Edge `--app` 独立应用窗口，无 Edge 用系统默认浏览器），本地 HTTP 服务托管页面并分发 Bridge 调用与 SSE 事件，前端经垫片无感替换 js_api 通道、业务代码零改动；零新增依赖（纯标准库），关闭窗口/页面后客户端自动退出（SSE 连接数生命周期监视）；回退模式下文件选择对话框与桌面覆盖层降级不可用，安装 WebView2 重启即恢复完整模式。仅客户端改动，需重新打包。详见：[浏览器回退模式](2026-11-06-client-new-browser-fallback.md)，用户说明：[桌面客户端界面](../client/pywebview-ui.md)。

## 2026-11-05
- 客户端渲染环境探测与白屏提示：桌面客户端启动时主动探测 WebView2 Runtime（含版本/通道/.NET Release）落日志并记录最终渲染引擎，解决"没有 Edge 的机器 pywebview 静默降级 IE 内核导致整页空白且日志查不到原因"的问题；缺少 WebView2 时启动前弹窗提示官方下载地址（可继续/退出），页面模块 8 秒未完成启动时窗口顶部注入缺失提示条（ES5 看门狗，错误以 boot_watchdog 落日志）。仅客户端改动，需重新打包。详见：[渲染环境探测与白屏提示](2026-11-05-client-webview2-env-probe.md)，用户说明：[桌面客户端界面](../client/pywebview-ui.md)。
- mitmproxy 本地文件 Mock：抓包页面新增本地 mock 规则能力——超大响应模板（如 15MB 的套餐商品 JSON）不再需要存进平台 mock 规则库（受数据库单包 16MB 限制，写入困难且每次命中都走远程探测+大文件网络回传），规则值直接指向本机文件，请求命中后由代理直接读文件内容构造响应，短路远程 Mock 探测。支持四种匹配方式（包含/精确/前缀/正则）、请求方法过滤、状态码/响应格式/附加响应头/响应延迟设置；规则保存即热生效（运行中的代理无需重启），直接编辑本地文件内容后下一次请求自动生效（按修改时间+大小缓存）；本地规则未命中落回远程 Mock 链路，行为与改造前一致。命中流量在列表显示「本地」标记。仅客户端改动，client_new 需重新打包，服务端零改动。详见：[mitmproxy本地文件Mock](2026-11-05-mitm-local-file-mock.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- 工单筛选联动与折叠区显示改版：工单列表与统计页的项目-模块联动改按操作类型区分——增加项目不自动补模块、减少项目只剔除被移除项目的模块、清空项目仅清系统模块（模块Code 为跨项目条件始终保留不自动清空）；模块下拉候选收敛为"选了项目只显所选项目模块、未选项目提示先选项目（已有值时回退全量防孤儿值）"；列表页「更多筛选」折叠区改为逐条件保活隐藏（折叠不再丢组件状态），收起时展开按钮以徽标数字提示生效条件数，首次进入默认收起不再自动展开，新增齿轮「筛选显示设置」：勾选常驻外显条件 + 自动展开开关（默认关），随默认筛选配置按账号持久化；默认筛选回填后按项目范围剔除失效的模块/模块Code。纯前端改动，重建 dist 部署即生效，无库表变更。详见：[筛选联动与折叠区改版](2026-11-05-ticket-filter-linkage-and-collapse.md)，用户说明：[工单列表筛选与显示设置](../ticket/ticket-list-filters.md)。

## 2026-11-04
- 后端日志探查独立菜单页与关键字模式：探查新增独立菜单「工单管理 → 后端日志探查」（不依赖工单，任意 tid/关键字均可查，与工单详情面板共用权限 `ticket:logpull:query`），tid 模式支持按工单号搜索自动提取三段式 tid；新增关键字模式——1~5 个日志内容固定串（逗号/空格分隔，grep -F 精确匹配 OR 合并，单键≤128字符），给出关键字时优先于 tid，适合无 tid 场景按报错文案/异常类名检索。`POST /ticket/backend-log/probe` 请求体新增可选 `keywords`（纯增量兼容，旧调用不变）。服务端重启 + 前端重建 dist 生效，**Agent 需重打包**；无库表变更，菜单自动同步。详见：[独立页与关键字模式](2026-11-04-backend-log-probe-standalone-page.md)，用户说明：[后端日志探查](../ticket_backend_log_probe.md)。
- 凭证通用提醒（临期/刷新失败按配置推送）：凭证管理新增"提醒配置"页签——临期（expire_time 提前量窗口）与刷新失败两类事件独立开关，提醒位置复用推送配置管理（pushIds 多选或飞书应用直发），模板可自定义（8 个变量渲染），同凭证同事件节流窗口内只发一次防轰炸；新增定时任务 check_credential_alerts（建议 1~6 小时周期，需登记）。服务端重启 + 前端重建 dist 生效，需在定时任务管理登记任务；无库表变更。详见：[凭证通用提醒](2026-11-04-credential-alert-generic.md)，用户说明：[凭证管理](../credential_management.md)，任务说明：[定时任务总览](../job_tasks.md)。
- 后端日志探查二期（AI 分析自动取证 + 前端入口）：AI 分析任务下发后，Agent 在启动分析 Worker 前自动按工单中的三段式 tid 拉取后端应用日志到任务工作区 evidence 目录（INDEX.md 索引 + 按应用日志文件），AI 在沙箱内只读证据文件，凭证 Cookie 全程不进 Worker 进程环境；功能未开/未提取 tid/凭证失败/无命中只跳过该数据源不阻断分析。前端新增两处入口：工单详情-日志拉取页签"后端日志探查"折叠面板（tid 一键提取/locate 图谱/fetch 结果）、同步自动化配置页"来源与拉取"页签配置卡（主开关/端点/匹配策略/应用注册表表格编辑），并新增 PUT 保存端点（服务端校验）。服务端重启 + 前端重建 dist 生效，**Agent 需重打包**；无库表变更。详见：[后端日志探查二期](2026-11-04-backend-log-probe-phase2.md)，用户说明：[后端日志探查](../ticket_backend_log_probe.md)。

## 2026-11-03
- 群推送条件路由与 contains 条件函数：工单群消息推送「优先级路由」升级支持条件表达式路由——每条路由可填条件表达式（按模块/严重等级/商家等任意工单字段路由群目标），与既有优先级路由并存（表达式非空时优先、首条命中即停不叠加、存量路由行为不变），保存时校验语法防静默丢弃，运行期求值异常按不命中降级不阻断推送；条件引擎新增 `contains(字段, '关键字')` 函数（大小写不敏感子串匹配），自动推送条件、圈人规则、路由条件三处通用。字段转换函数同步下沉到 util 层供三链路复用。服务端重启 + 前端重建 dist 生效，无库表变更、Agent 零改动。详见：[群推送条件路由](2026-11-03-group-push-condition-route.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
- AI分析恢复链路双缺陷修复：① 服务端重启期间 Agent 补交的迟到响应被旧口径错误解析，缓存实际存成 response:null 空壳，任务恢复必然报「恢复的迟到结果无法解析（响应键: []）」置败——现孤儿补交路径按与正常链路同构的信封格式写入缓存，恢复读取对历史空壳脏数据按无缓存处理交由正常流程执行；② 缓存复用（重试直接返回 Agent 本地历史结果）时 Token 被无条件丢弃，补交超期置败后重试的真实模型消耗会永久丢失——现按重试审计链回溯判定：链上已有记录不重复计入（防翻倍），从未记录则计入本次审计（防缺失）。服务端改动重启即生效，前端与 Agent 零改动，无库表变更。详见：[AI分析恢复链路修复](2026-11-03-ai-recovery-empty-cache-and-token-audit-fix.md)，用户说明：[工单AI分析](../ticket_ai_analysis.md)。
- 轻量AI超时失败定时补偿与审计时长列：新增定时任务 retry_light_ai_timeout——扫描审计表时间窗内错误码 AI_TIMEOUT 的失败记录（统一提取/翻译/标题总结），按工单聚合只补最新一次失败，用工单当前数据重跑（非旧参回放），多层幂等防重（后继成功跳过/补偿上限3次/活跃工单跳过/缓存命中跳过），不触发群通知等同步副作用；审计表加两个复合索引支撑扫描与幂等点查（部署须先跑 SQL）。同批修复⑥AI分类统计配置 timeoutSec 保存后被独立归一化方法丢弃、读回恒为默认值的问题（连带修复 modelName 同样保存不下来的存量问题）；AI 执行审计列表与详情新增「执行时长」列（终态更新-创建时间差）。部署：先执行 server/sql/20261103_ai_task_execution_retry_index.sql，服务端重启，前端重建 dist，并在定时任务管理登记任务（建议1~2小时周期）。详见：[轻量AI超时补偿](2026-11-03-light-ai-retry-job.md)，任务说明：[定时任务使用说明](../job_tasks.md)。
- 定时任务下拉显示友好中文名与说明弹窗空白修复：任务注册键下拉改为上行中文名（取自任务说明首行标题）+ 下行灰色注册键的双行展示，搜索同时匹配中文名与注册键；说明弹窗 Markdown 渲染 breaks:true→false，消除硬换行渲染成换行符导致的大面积空白。后端 taskKeys 接口改为返回中文标题，新增契约测试拦截漏写标题的任务。服务端重启 + 前端重建 dist 生效，无库表变更。详见：[定时任务下拉中文名与说明空白修复](2026-11-03-job-dropdown-friendly-name-and-doc-spacing.md)。

## 2026-11-02
- 轻量AI超时可配置化与超时错误码结构化：统一提取、翻译、标题总结、状态总结、AI分类统计、知识提炼六类轻量 AI 的调用超时此前写死 60 秒（生产约 7 万条审计中 7 千余条超时失败无法调参缓解），现每类任务在工单同步自动化配置页独立设置「调用超时(秒)」（10~600，默认 90 秒，存量配置未设置自动按 90 秒生效）；超时失败在 AI 执行审计写入结构化错误码 `AI_TIMEOUT`（历史失败记录错误码为空），审计查询支持按错误码筛选，为后续定时补偿任务铺路。服务端重启生效，前端需重建 dist，无需改库表。详见：[轻量AI超时可配置化](2026-11-02-light-ai-timeout-configurable.md)，用户说明：[工单轻量AI](../ai_ticket_light_ai.md)。
- 评论编辑器输入体验双修复：① 中文拼音组合期按退格反而重复输入——prosemirror-view 升级 1.42.9（新增组合期按键分发守卫，组合期退格只由输入法处理）；② @圈人弹层回车不选中只能鼠标点——@tiptap/suggestion 的 onKeyDown 回调约定不含 command（仅 onStart/onUpdate 有），原代码调用恒抛 TypeError 中断事件链，现缓存 command 供回车使用，并加组合期守卫（拼音候选未确认时回车先确认拼音、不误选 @ 人）。纯前端改动，重建 dist 部署即生效。详见：[评论编辑器IME与回车修复](2026-11-02-comment-editor-ime-enter-fix.md)。
- 工单编辑弹窗「发生版本」显示为数字ID修复：8 条工单的发生版本引用了其他项目的版本（疑似项目变更后遗留，prod 只读核查确认），版本下拉按当前项目过滤后该版本不在选项列表，el-select 匹配不上直接显示原始版本ID数字。现编辑回填时对四个版本字段（发生/计划修复/实际修复/实际发版）检查选项外引用，缺失时用编辑详情返回的版本名追加「(当前项目外)」后缀兜底选项，回显显示版本名而非ID。纯前端改动，重建 dist 部署即生效；防脏数据再产生的根因防御（同步链路项目变更时版本引用校验）尚未实施。详见：[发生版本显示ID修复](2026-11-02-ticket-edit-affected-version-id-display-fix.md)。

## 2026-10-29
- 侧边栏收起图标消失与展开对齐修复：菜单图标迁移 Element Plus 后，侧边栏收起态只剩首页等雪碧图菜单（EP 图标菜单被收起态隐藏箭头的老规则 `&>i` 误伤隐藏）、展开态 EP 图标（24px 槽宽/18px 字号）与雪碧图（14px）大小不一文字起点错位。现收起规则收窄为只隐藏 `.el-sub-menu__icon-arrow` 箭头，并在侧边栏内对 `.svg-icon.el-icon` 做几何归一（14px 方形），收起态全部图标恢复、展开态混排图标统一对齐。纯前端样式改动，重建 dist 部署即生效。另：prod 菜单库两个空「CPOS测试工具」目录（menu_id 1001202/1001203）为 2025-11-20 手工创建的重复死菜单（无子菜单/权限/角色绑定），需管理员在菜单管理手工删除，与代码无关。详见：[侧边栏收起图标修复](2026-10-29-sidebar-collapse-icon-fix.md)，用户说明：[菜单图标](../menu-icon.md)。

## 2026-10-29
- 日志拉取记录按环境筛选查不到数据修复：日志拉取管理页选择环境（如 UAT）后查询结果恒为「暂无数据」，而「全部环境」正常。原因是记录表 `environment` 存的是「环境分组:子环境」复合值（如 `UAT:UAT1`），查询区下拉传的却是分组 key（`UAT`），后端用等值匹配永远命中不到。现按「分组 key / 分组:子环境前缀 / 该分组下的历史子环境 key」三口径匹配（`_`、`%` 按字面处理），管理列表与工单详情日志拉取 Tab 的 `environment` 参数行为统一；同期「环境」列改为展示「分组名 / 子环境名」，`vendor-store-options` 的 `environments` 补充子环境 `items`。服务端重启即生效，前端需重建 dist，无需改库表与数据修复。详见：[日志拉取记录按环境筛选修复](2026-10-29-log-pull-record-environment-filter.md)，用户说明：[日志拉取](../ticket_log_pull.md)。

## 2026-10-28
- 产物 stageKey=all 宽松路由 + 步骤断言"疑似跳过"排查结论：① 录制后追加、未纳入任何阶段的步骤（如补加的截图步骤）证据计划下发 `stageKey="all"`，登记产物时按该 key 查不到阶段被拒（"阶段不存在或不属于当前运行"），截图执行了却无产物；现宽松路由到该运行的实际阶段（多阶段归入第一个），其他未知 stageKey 仍拒绝。服务端改动重启即生效。② 配置任务断言显示 passed 耗时几十毫秒并非"被跳过"——断言在动作完成后立即检查：test 环境界面已切英文（h1="Tools"）断言真实通过；"Not Found Data" 断言在查询结果渲染前读到的仍是点击前默认空态文本故通过。已通过生产网关三组裁剪诊断运行实锤（必败断言 failed 300s actual=Tools / 原版断言 passed / 末尾截图证实英文界面+1条数据）。用户文档新增「步骤断言的执行语义与常见误区」。详见：[产物宽松路由与断言排查](2026-10-28-artifact-stagekey-lenient-routing-and-assertion-timing.md)，用户说明：[配置任务](../configuration-task.md)。
- 运行报告去掉产物清单板块：报告「截图证据」段已按产物逐条展示（文件名+资源ID+截图本体/取回失败占位），产物清单表格与其重复，予以移除；产物的预览/下载/过期管理仍在运行详情「产物」页签。服务端改动重启即生效，历史报告文件不重生成保持旧版式。详见：[运行报告去掉产物清单](2026-10-28-run-report-remove-artifact-list.md)，用户说明：[配置任务](../configuration-task.md)。
- Chosen 下拉点选录制漏步骤修复：rta-os 门户页（partner/testpartner）的 Chosen 多选下拉是定制版行为——点选下拉结果项时页面瞬间移除并重建结果项 DOM 且对事件 preventDefault，浏览器根本不派发 click（test 环境真机探针实测），录制器只监听 click 会永久漏录"选择下拉项"步骤（录制里只有点搜索框+逐键输入，回放下拉永远选不上）。现录制器在 mouseup 捕获阶段识别结果项（元素尚在 DOM 可生成完整定位器快照）：定制版站点自动补发「选择下拉项 <选项文本>」步骤（trigger=chosen_result_pick），标准版 Chosen 站点去重窗口保证只记一条不双记录。历史录制如漏步骤需在版本编辑器手动补 click 步骤（定位器 `li.active-result:has-text("${变量名}")`）或重录。仅 Agent 端改动，需重打包部署。详见：[Chosen下拉点选录制修复](2026-10-28-chosen-dropdown-recording-fix.md)，用户说明：[配置任务](../configuration-task.md)。
- mitmweb 地址链接外开修复：桌面客户端「mitmproxy」页 Web 模式下，证书状态旁的 mitmweb 地址链接缺少 `target="_blank"`，点击后属于当前窗口导航，客户端整个界面被 mitmweb 页面替换且无法返回（pywebview 主窗口无地址栏与后退按钮）；现补充 `target="_blank"` 与「打开 Web 页面」按钮行为统一——mitmweb 始终在系统浏览器新标签页打开，客户端界面不再被覆盖。仅前端静态资源单处改动，需重新构建客户端。详见：[mitmweb地址链接外开修复](2026-10-28-mitm-web-url-open-in-browser.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- 工单 DB 在线查看：DB 类型拉取记录（`commandDataType=2`）此前只能下载压缩包到本地用 SQLiteStudio 打开，现在操作列新增 **DB** 按钮，弹窗内像 SQLiteStudio 一样展开全部表/字段、双击表分页看数据、执行只读 SQL、导出 xlsx/csv。后端新增 `/ticket/db/{files,catalog,rows,query,export}` 五个接口与 `service/db_browse` 子服务，只读四层防护（`mode=ro` + `query_only` + SQLite authorizer 白名单 + SQL 预校验），路径越权/跨工单/伪 `.db` 均被拒绝；上限单文件 2GB、SQL 默认 500 行/15 秒、导出 5000 行。同日修正：表树默认折叠（字段按需展开）、宽表横向滚动收敛到表格内部（修复整页横向滚动条）、单元格去掉悬浮 tooltip 改为双击弹窗查看完整内容并支持 JSON 格式化（超长值按 rowid 调新增的 `/ticket/db/cell` 补全）。部署须部署新服务端并重建前端 dist，无需改库表。详见：[工单 DB 在线查看](2026-10-28-ticket-db-online-viewer.md)，用户说明：[工单日志查看器](../ticket_log_viewer.md)。
- 数据源表单类型联动三处修复：① 新增数据源选 MySQL 时未填默认库会提示"请输入 Oracle 服务名"（默认库本可留空、查询时按库浏览）——原因是 dbName 必填规则写死在表单级 rules 且文案固定为 Oracle 语义，表单项上 `:rules="isOracleType ? rules.dbName : []"` 无法抵消表单级规则（Element Plus 会合并 Form 与 FormItem 两级 rules），现改为按类型动态收敛规则、仅 Oracle 必填服务名并清掉切换后的残留提示；② 选 Oracle 时仍展示 MySQL 专有的「字符集」下拉，现按类型隐藏（服务名独占整行），且只隐藏不置空、切回 MySQL 系恢复原值；③ 选 OceanBase（MySQL 租户）时默认端口错带 `3306`，改为 `2881`，与用户说明一致。纯前端改动，重建 dist 部署即愈。详见：[数据源表单类型联动修复](2026-10-28-unidata-datasource-type-linkage-fixes.md)，用户说明：[数据查询配置](../unidata_datasource.md)。

## 2026-10-27
- 上传文件插值扩展名误判修复：文件来源为「资源绑定」时，Agent 受控目录里资源落盘文件名是资源 ID（无扩展名，如 `storage/resources/2065489922399232`），插值扩展名校验按受控路径判断会把合法 xlsx 误报「文件 2065489922399232 不支持内容插值」；现校验与渲染类型判断统一改用注入文件名（`original_file_name`）。仅 Agent 端改动，需重打包。详见：[上传文件ERR_FILE_NOT_FOUND修复](2026-10-27-upload-file-not-found-buffer-injection.md)。
- 上传文件 ERR_FILE_NOT_FOUND 修复与文件留存：upload_file 步骤此前按磁盘路径注入后毫秒级清理 Temp 暂存副本，而 Chromium 构建 fileUpload 请求体时才真正读盘——竞态删除赢时页面读不到文件报 `net::ERR_FILE_NOT_FOUND`（服务端没收到请求，步骤却显示 passed 假成功，间歇性出现）。现改用 buffer 形态注入（文件字节内嵌进 set_input_files，与磁盘生命周期解耦），并把实际注入文件留存到执行 Agent 的 `storage/upload_history/{运行ID}/step-{序号}/`（插值场景留存渲染后文件，直接打开即可核对变量替换结果），步骤结果新增 uploadFiles 摘要（文件名/大小/SHA-256/是否插值），运行记录「步骤结果」表展开行可视化展示。Agent 改动需重打包部署；前端改动需重建 dist；服务端零改动。详见：[上传文件ERR_FILE_NOT_FOUND修复](2026-10-27-upload-file-not-found-buffer-injection.md)，用户说明：[配置任务](../configuration-task.md)。
- 资源上传中文文件名修复：门店配置 → 资源管理上传含中文等非 ASCII 字符的文件名报「objectKey 仅支持字母、数字、点、下划线和短横线」——前端此前把原始文件名拼进存储键，服务端校验只允许 ASCII 安全字符（路径安全设计，保持不变）；现存储键改由 SHA-256 摘要自动生成（同文件重复上传幂等不变），任意文件名统一保存在 `originalFileName`（展示与运行时注入命名本就用它），上传中文文件名不再受限。连带修复：资源删除此前从存储键解析资源 ID，页面上传的 `manual/...` 三段形态会报「Agent 资源定位键不合法」卡在 DELETING（文件留在 Agent 磁盘），现读取/删除一律按资源 ID 主键下发（Agent 定位键固定 `resources/{resourceId}`），存量该形态资源同样自愈。前端改动需重建 dist；服务端改动重启即生效（两者独立，Agent 零改动）。详见：[资源上传中文文件名修复](2026-10-27-resource-upload-nonascii-objectkey-fix.md)，用户说明：[配置任务资源与 Agent 传输](../configuration-task-resource.md)。
- 飞书卡片/任务消息正文修复：群话题里的卡片消息（如 AI 分析结果回帖卡）与任务消息（飞书任务）此前同步为评论后正文是一大坨原始 JSON（卡片 55 条、任务 5 条存量），现已支持解析为可读文本（卡片显示标题+文本骨架如「🤖 AI 分析成功 | 工单号 | …」、任务显示「任务标题（截止 日期）」），合并转发/未知类型显示占位符不再落 JSON；存量 60 条已重算为可读文本（评论时间/人不变）。服务端改动，重启即生效，前端无需重建。详见：[飞书卡片/任务消息正文修复](2026-10-27-feishu-card-task-message-parse.md)，用户说明：[工单附件与评论](../ticket/ticket-attachment-comments.md)。
- 定位器生成器追补：① 验证区 Agent 下拉换回公共 AgentSelect 组件（此前自写下拉猜错在线字段导致全部显示离线，现在与调试/运行同一口径）；② CSS 模式新增「手写选择器」子模式——分段模型拼不出的形态（如 `ul.ant-select-dropdown-menu > li.ant-select-dropdown-menu-item:has-text("${storeId}")` 这类多级组合+运行时变量的下拉项定位）可直接输入完整选择器原样保存，`${var}` 执行前按运行时变量替换，附录制快照 CSS 一键带入，验证/保存护栏与分段模式一致；编辑既有候选时复杂选择器自动落手写模式回填。纯前端改动，重建 dist 部署。
- 定位器索引兜底全隐藏防御：回放时若步骤全部候选定位器都"解析到元素但可见数为 0"（典型场景：下拉已关闭后搜索框隐藏仍留在 DOM），不再走索引兜底把内容敲进隐藏元素——此前此类无效动作会报 passed 且硬等满 300 秒步超时（prod 实测每次运行白耗 5 分钟），现直接按定位失败秒级报错，错误消息注明"元素在 DOM 中但处于隐藏状态"。仅 Agent 端改动，需重打包 Agent。详见：[定位器索引兜底全隐藏防御](2026-10-27-locator-invisible-fallback-guard.md)。
## 2026-10-26
- 定位器生成器与健康度徽标：步骤详情弹窗「元素定位」卡片新增生成器入口（不用手写 CSS，分四段拼锚点容器/容器文字/目标元素/附加条件，支持 Role/Text/属性三种简单方式，实时中文语义解释），选择在线 Agent 点「验证」立即返回命中数量与元素文本摘要；保存护栏（命中 0 禁设首选、多命中需确认）。每条定位器显示健康度徽标（绿=唯一命中/黄=靠序号/红=未命中，来自录制时自动验证）。配合服务端探针接口与 Agent locator_probe 命令（同日 PR-1）。需部署新服务端+重建 dist+重打包 Agent，权限点 hrm:webCase:locatorProbe 需授权。详见：[定位器生成器与健康度徽标](2026-10-26-locator-builder-and-health-badge.md)，用户说明：[Web用例使用说明](../web_case_use.md)。
- 录制锚点定位器：录制时若元素全部候选定位器都"匹配到多个"（此前回放只能靠 nth 序号兜底硬点，页面结构一变就点错），自动从祖先容器找"字段名/标签"类静态文本生成语义锚点选择器（如 `div.search-form-item:has-text("Store") input.ant-select-search__field`），录制当场验证唯一性、不唯一则放弃，验证通过排到候选首位。服务端与回放执行端零改动（`:has-text` 为 Playwright 原生支持），存量录制不受影响。仅 Agent 端改动，需重打包 Agent。详见：[录制锚点定位器](2026-10-26-recording-anchor-locator.md)。
- 门店录制登录凭证/凭证映射下拉为空修复：10-23 凭证绑定列表接口改分页契约（rows/total 顶层平铺）后，门店配置录制链路（新建录制登录凭证、凭证映射、版本抽屉凭证绑定，共用同一数据源）仍读旧 `response.data`，`undefined.filter` 报错被 catch 静默吞掉导致下拉恒为空；改为读 `response.rows` 并显式传大 pageSize 防默认 10 条截断。与凭证 http 刷新方式无关。纯前端改动，重建 dist 部署即愈。详见：[录制凭证下拉为空修复](2026-10-26-recording-credential-options-empty-fix.md)。
- 工单评论支持发送任意文件（web 与 App 同日支持）：评论输入区新增「添加文件」按钮（App 端为评论弹层图片条末尾「📎 文件」入口），支持 csv/excel/word/pdf/txt/zip 等任意类型（单文件 ≤30MB、单条 ≤9 个、文件名不能为空），选择文件时本地先做名称与大小预校验（不支持的文件不上传飞书），上传即转存飞书换 file_key、本系统不落文件；文件以芯片展示可单独移除，评论列表按原始文件名展示、点击直接下载还原文件名。**文件无法与文字/图片合并为一条消息**（飞书 post 富文本不支持 file 元素，dev 实测 400 拒绝）：添加文件时已有正文/图片先弹确认，发送时混排再弹最终确认（拆分为 1 条正文 + N 条文件消息同步到飞书话题），取消回到编辑态且已上传文件不丢失，纯文件评论直接发送；同步到多维表格时以 `[文件]`/`[文件]xN` 占位；内部评论不支持文件附件（勾选自动移除）。App 端文件选择走系统文件选择器（Android content:// 复制临时文件后上传，真机待实测）。需部署新服务端并重建前端 dist；App 端需重新打包发布。详见：[工单评论发送文件](2026-10-26-ticket-comment-file-attachment.md)，用户说明：[工单详情](../ticket_detail.md)、[移动端说明](../mobile_app.md)。
- 飞书同步评论 @ 着色修复与 @ 搜索去重/群归属标识：① 修复 post 富文本（带图片）群消息同步入库后 @ 人无特殊颜色——占位符切分方法在正文无占位符时误返回"整段 text"非空列表跳过按姓名回退（10-25 引入的回归），修复后新消息恢复 text/mention 片段着色，存量消息由前端读 `attachments.mentions` 数组兜底着色；② 评论 @ 搜索候选按 openId 聚合去重（同一人在多个已同步群只显示一行，web 此前按群重复显示），搜索接口新增可选 `ticketId` 参数按工单最新锚点群返回 `inAnchorChat` 标识，web/app 候选对不在锚点群的人显示「不在本群」提示（@ 了群内无红点提醒，仅提示不拦截）。服务端重启即生效；web 需重建 dist，app 需重新打包。详见：[飞书同步评论@着色修复与@搜索去重](2026-10-26-comment-at-color-and-search-dedup.md)，用户说明：[工单详情](../ticket_detail.md)、[移动端说明](../mobile_app.md)。
## 2026-10-25
- 上传文件内容插值：门店配置上传的 Excel/CSV 可按运行时变量动态替换后再上传——upload_file 步骤新增「内容插值」开关，Agent 执行时把文件复制为临时副本、副本中 ${var}/{{var}} 占位符按任务/版本/运行级变量替换后注入页面（xlsx 逐单元格替换公式/数字/样式原样，csv 整文件替换 UTF-8/GBK 自适应），受控原件与资源 SHA-256 不变、替换产物即用即清；未登记变量保留原文。需重打包 Agent（新增 openpyxl）+ 重建前端 dist，服务端无需发布。详见：[上传文件内容插值](2026-10-25-upload-content-interpolation.md)，用户说明：[配置任务](../configuration-task.md)。
- 工单评论 web 编辑器升级（M3）：发表评论改为 Tiptap 行内图文编辑器——图片插在光标处（选图/粘贴截图/拖拽均原生接管，插入即传飞书、失败自动移除）、@人联想弹层键盘导航选中后插入携带飞书身份的节点；发布后在评论列表按原文位置行内穿插显示，飞书群话题回帖真行内图文（文字/@/图片混排），多维表格占位符原位保留。App 编辑端维持选图模式、展示端块级交替自动兼容。详见：[工单附件与评论来源扩展](../ticket/ticket-attachment-comments.md)，更新记录：[web编辑器升级M3](2026-10-25-ticket-comment-editor-m3.md)。部署须重建前端 dist 并部署新服务端。
- 工单评论 @人结构化与图文穿插展示：发布评论时选中 @人即捕获飞书 openId 随评论提交（封闭集合切分为结构化片段），群话题回帖直接用真实 openId 构建 @（修掉 "@zhang test" 类英文空格候选并名导致的漏 @），不再靠正则+模糊查询猜测；入站群消息切分改按飞书原始占位符位置（同名成员各归其位）；评论列表升级穿插展示——图文按原文顺序交替、@人主题蓝着色（web 行内穿插、App 块级交替且保留长按复制），旧评论展示不变。详见：[工单附件与评论来源扩展](../ticket/ticket-attachment-comments.md)、[移动端说明](../mobile_app.md)，更新记录：[@人结构化与图文穿插](2026-10-25-ticket-comment-mention-segments.md)。部署须重建前端 dist 并部署新服务端；App 端需重新打包发布。
- 工单评论支持发图片：评论输入区新增图片条，支持选择 / 直接 Ctrl+V 粘贴截图 / 拖拽三种方式（粘贴仅采集纯图无文本的剪贴板，防富文本复制误传），选图即传飞书、本系统不存图片文件，评论里保存飞书 image_key 查看时实时取图（30 分钟缓存）；非内部评论发布后在工单群话题回帖一条图文混排富文本（文字在前图片在后，@人保持真实 @），多维表格"排查过程"字段为纯文本追加 `[图片]` 占位；限制：jpg/png/webp/bmp/gif、单图 ≤10MB、单条 ≤9 张，允许纯图评论，内部评论不支持图片（勾选后图片条隐藏并清空）。@群成员输入体验与既有纯文本评论行为完全不变。同日二期补齐 **App 端发图**：评论弹层新增图片条（相册/拍摄选图即传、预览/移除、纯图评论、内部评论拦截），展示侧本就兼容、零改动；实测修复 App 最后一张图状态不翻转致发送按钮不可用的问题（Vue 3 响应式代理绕过缺陷，两端同修），并支持**上传中预览与删除**。详见：[工单附件与评论来源扩展](../ticket/ticket-attachment-comments.md)、App 端见 [移动端说明](../mobile_app.md)，更新记录：[工单评论支持发图片](2026-10-25-ticket-comment-image.md)。部署须重建前端 dist 并部署新服务端；App 端需重新打包发布。
## 2026-10-24
- 菜单图标全量迁移 Element Plus（两轮）：第一轮修复 9 个菜单（AI Provider管理、AI执行审计、AI配置中心、系统配置、客户端日志、版本管理、工单同步配置、轻量AI测试、步骤片段）图标空白（配置名不在本地 86 个雪碧图库），SvgIcon 双轨渲染（`el-icon-` 前缀走 Element Plus 组件、其余维持雪碧图），73 个菜单图标统一为 EP 线性风格，菜单管理图标选择器改双 Tab（Element Plus 全集默认可搜索 + 本地兼容）；第二轮把页面内全部固定图标（顶栏搜索/全屏/布局大小/帮助、侧边栏折叠开关内联 SVG、登录/注册/二次认证/个人中心等 14 个文件）也统一为 EP 图标组件，并修复 2 处本就不显示的死代码图标写法。服务重启权限同步自动落库，历史本地图标配置完全兼容；需同时部署新服务端并重建 dist。详见：[菜单图标全量迁移](2026-10-24-menu-icon-element-plus.md)，用户说明：[菜单图标](../menu-icon.md)。
- 工单评论 @ 人真实同步飞书群：评论 Tab 输入框接入 @ 搜索（同群成员缓存四口径模糊），非内部评论提交时按既有话题回帖链路同步到工单群，`@姓名` 占位自动替换为飞书 at 标签（人名含空格的英文名长名优先匹配）；回帖操作人前缀按操作人邮箱反查群成员缓存自动升级为 @ 形式飞书名（未命中回退站内账号名）；无锚点/开关关闭/内部评论行为不变，解析不出的 @ 保持原文照发不阻断。建议把回帖应用 open_id 加入「忽略发送者 open_id」避免回帖回流。详见：[工单同步自动化](../ticket-sync-automation.md)、[工单详情](../ticket_detail.md)。
## 2026-10-23
- 工单群成员本地缓存与手动发消息 @ 人：新增群成员同步（指定多个飞书群定时拉成员到本地表，姓名/拼音全拼/拼音首字母/邮箱四种模糊搜索，按邮箱软关联 sys_user 不自动建账号）与「发消息到工单群」弹窗（自由文本 + 输入 @ 拉起联系人搜索，服务端替换飞书 at 标签实现真实 @ 提醒）；新增定时任务 `sync_feishu_group_members` 与 4 个接口。部署须执行新表 SQL（或依赖 create_all）、配置群列表并刷新一次、登记定时任务。详见：[工单群成员本地缓存与手动发消息@人](2026-10-23-ticket-group-member-and-at-mention.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
- 浏览器刷新探活有效性校验可配置化：纯请求探活新增可配置断言（来源 status/cookie:名/json:路径/header:名称，操作符同 HTTP 刷新成功断言），探活响应摘要回传服务端二次校验，解决"探活 200 假阳性、刷新成功但会话未续期"问题；「自动」方式断言失败转页面兜底重刷，多个探活 URL 任意一个通过全部断言即有效；断言留空保持旧行为。详见：[探活有效性校验可配置化](2026-10-23-probe-assertion-configurable.md)，用户说明：[凭证管理](../credential_management.md)。部署须重打包 Agent 并重建 dist。
- 浏览器状态凭证支持纯 HTTP 保活刷新：HTTP 刷新的响应提取规则新增 `storageState.cookies.<名称>` 写回目标，浏览器状态凭证（playwright_storage 投影）可把纯 HTTP 刷新拿到的新 Cookie 写回 storageState（expires 自动推后 15 分钟滑动窗口），保活不再依赖 Agent 与浏览器，密文保持浏览器状态格式、任务执行链零改动。背景：rta-os `__token_` 为 15 分钟滑动窗口、业务接口响应 Set-Cookie 重新颁发，此前 browser_refresh 探活 URL 是 SPA 主页（不带 Set-Cookie）导致刷新无效但假成功。配置指南见用户说明。详见：[浏览器状态凭证纯HTTP保活](2026-10-23-storage-state-http-keepalive.md)，用户说明：[凭证管理](../credential_management.md)。
- 浏览器凭证手动刷新按钮：凭证列表「刷新」按钮此前只对 HTTP 类凭证显示，浏览器刷新凭证（browser_refresh）没有手动入口；现操作列也显示「刷新」按钮，点击立即调度 Agent 执行会话续期并回写（约 30 秒），不受自动刷新开关与间隔限制，凭证忙时提示原因；新增接口 `POST /system/credentials/{id}/browser-refresh`。适用于自动刷新失败后人工补刷、任务批次前主动续期。详见：[浏览器凭证手动刷新按钮](2026-10-23-browser-credential-manual-refresh.md)，用户说明：[凭证管理](../credential_management.md)。
- Agent 选择公共组件化：新增公共 `AgentSelect` 组件（在线排前、离线置底并标注状态，支持 agentId/agentCode 双值形态与"仅在线"模式），替换门店配置、Web 用例、桌面用例、工单、旧用例域共 17 处各自实现的执行 Agent/客户机下拉（含用例执行确认/测试套件执行/执行计划共用的转发"客户机"下拉）；数据加载收敛为全局单例（一次请求全站共享，下拉展开按需刷新），删除三套重复加载逻辑。纯前端改动，部署须重建 dist。详见：[Agent 选择公共组件化](2026-10-23-agent-select-common-component.md)。
- 凭证列表查询分页与失败原因列：凭证管理页「凭证」和「业务绑定」列表改为查询筛选 + 后端分页（关键字/认证方式/刷新状态/业务场景/投影方式/启用等条件）；凭证列表新增「失败原因」列（刷新失败直接显示原因，成功为空，截断+悬停完整），刷新失败状态标签红色；凭证编辑弹窗新增「最近刷新记录」折叠区（最近 20 条刷新/回写审计）。⚠️ 接口契约变更：`GET /system/credentials` 与 `GET /system/credentials/bindings` 从全量数组改为分页响应（rows/total 顶层平铺），内部链路（绑定下拉、自刷新调度）不受影响；部署须重建前端 dist 并部署新服务端。详见：[凭证列表查询分页与失败原因列](2026-10-23-credential-list-query-and-pagination.md)，用户说明：[凭证管理](../credential_management.md)。
- 网关桥请求契约两处缺陷修复（浏览器凭证刷新实测暴露）：网关回落 POST 的请求体此前多包一层导致 Agent 收不到 requestType（响应被判"数据类型【None】不支持"），现请求体平铺为命令消息本身、超时改走 query 参数；凭证刷新命令 requestType 由字符串 "webui" 改为整型 3（与服务端/客户端枚举匹配）。详见：[配置任务定时执行卡"执行中"修复](2026-10-23-config-task-scheduled-inline-dispatch.md)。
- 配置任务定时执行卡"执行中"修复 + Agent 派发网关下沉：定时触发的配置任务此前永久卡 RUNNING（Celery 临时事件循环关闭时取消后台下发协程，无代码落终态）；现定时路径改为内联等待终态落库，任务锁 TTL 需大于运行超时（建议 ≥3600 秒）；同时把凭证自刷新的"进程内直发 → 5008 回落本机 HTTP 网关"派发逻辑下沉为公共工具，配置任务下发/确认继续/停止运行与凭证刷新共用。详见：[配置任务定时执行卡"执行中"修复](2026-10-23-config-task-scheduled-inline-dispatch.md)，用户说明：[定时任务](../job_tasks.md)。

## 2026-10-22
- 浏览器凭证自刷新（browser_refresh）：凭证「浏览器刷新」方式现支持开启自动维护，由统一凭证刷新定时任务调度 Agent 以有头浏览器纯请求模式（可配页面兜底）完成会话续期并回写；新增刷新方式下拉（自动/仅纯请求/仅完整页面）与探活 URL 配置（留空自动推导）；调度含凭证忙/新鲜度双跳过检查；强制有头（无头实测被网关作废会话）。部署须重建前端 dist、重新打包 Agent 客户端；服务端启动自动补列。详见：[浏览器凭证自刷新](2026-10-22-browser-credential-auto-refresh.md)，用户说明：[凭证管理](../credential_management.md)。
- 步骤片段（跨任务复用的阶段级步骤模板）：新增「门店配置 → 步骤片段」管理页；任务版本编辑器支持把调整好的阶段「沉淀为片段」、在其他任务版本中「插入片段」引用（片段步骤展开为真实步骤，Agent 零改动）；片段更新后引用方草稿在编辑器顶部提示"待刷新"，显式刷新才同步、解除引用则阶段独立；已发布版本不受片段更新影响（发布即物化）。片段变量声明（默认值+说明）支持按任务覆盖，与既有 ${var} 插值链兼容。部署需执行 configuration_task_stage 补列 SQL 并重启后端。详见：[步骤片段](2026-10-22-config-task-step-fragment.md)，用户说明：[步骤片段](../configuration-task-step-fragment.md)。
- 阶段切分步骤顺序归一：阶段切分弹窗多选框按勾选顺序提交步骤 ID，从下往上勾选会导致阶段内步骤倒序落库（即执行顺序倒序）；现服务端把每个阶段的步骤按版本原始位置升序归一，无论怎么勾选阶段内顺序恒等于录制顺序。存量倒序版本重新保存一次切分即愈。详见：[阶段切分步骤顺序归一](2026-10-22-stage-split-step-order-normalize.md)，用户说明：[配置任务](../configuration-task.md)。
- 步骤详情弹窗布局改版：步骤身份信息（序号/名称/启停）收为顶部概览行；动作类型与该类型参数左右同栏对应，类型说明改问号弹出并随切换联动；超时/思考/失败继续/记录来源等步骤通用执行参数弱化集中到底部一行；元素定位卡片可展开收起（收起显示首选定位器摘要）；快照低频字段（指纹/稳定分/页面URL/FrameURL）收进「快照详情」折叠区并标注用途；移除无消费方的"步骤元素ID"输入框。Web 用例与门店配置版本编辑共用，纯前端变更需重建部署。详见：[步骤详情弹窗布局改版](2026-10-22-step-detail-dialog-layout.md)，用户说明：[Web用例使用说明](../web_case_use.md)、[配置任务](../configuration-task.md)。
- 证据资源 TTL 配置化与过期时间回传：配置任务截图产物在 Agent 本机的保留时长由硬编码 24 小时改为可配置（默认 30 天，Agent 页「资源保留」弹窗设置，保存后存量立即续期）；Agent 上报产物过期时间落库服务端（此前恒空导致服务端永不判过期）；服务端已判过期的资源访问时自动重探测自愈，Agent 确认文件已被清理的资源一次性收敛为不可取回；运行详情产物列表新增「过期时间」列。详见：[证据资源TTL配置化](2026-10-22-evidence-ttl-config.md)，用户说明：[Agent使用说明](../client/agent.md)、[配置任务](../configuration-task.md)。

## 2026-10-21
- 帮助文档目录结构整理：changelog/ 目录 102 篇并入 updates/ 收敛为唯一更新记录目录（history.md 补登 101 条并按日期重排）；分类规则修复（新增桌面客户端分类与目录前缀映射、整词匹配修 detail→ai 误判、补齐 5 篇无归类文档），343 篇文档根目录零其他文档；删除根目录 2 篇日期前缀临时文档与 1 篇同主题重复文档；重写首页为六板块功能导航；AGENTS.md 新增 AI 文档生成硬性规范 7 条防再次失序；全库死链清零。详见：[文档目录整理](2026-10-21-docs-restructure.md)。
- 帮助中心新增全文搜索：搜索框此前只匹配标题/文件名/分类，正文内容搜不到；现按回车触发全文检索——首次搜索时前端按需拉取全部文档正文建内存索引（约 1~2 秒，之后毫秒级检索），结果展示文档标题+章节+命中片段并可点击跳转到对应章节。选择"前端按需拉取"而非"构建期索引"的原因：docs 目录的 md 经常单独修改单独部署，构建期索引会让改文档牵连重新构建前端；按需方案对文档热更新免疫且不增加构建产物体积。详见：[帮助中心全文搜索](2026-10-21-docs-fulltext-search.md)。
- 新增 API Key 用户说明文档：系统管理 → API Key管理功能此前无用户文档，补齐功能简介、入口与权限点、新建参数、明文查看、调用方式（Authorization: ApiKey / X-API-Key / 媒体直链 query 回退）、权限交集模型与常见问题。纯文档新增无代码改动。详见：[API Key文档新增](2026-10-21-apikey-doc.md)，用户说明：[API Key使用说明](../apikey.md)。
- 桌面客户端新增开机自启：关于页新增开关，写 HKCU 注册表 Run 键（当前用户级、免管理员权限、注册表为唯一事实源），支持安装目录挪动后路径自愈，源码运行态隐藏禁用。详见：[客户端开机自启](2026-10-21-client-auto-start.md)，用户说明：[桌面客户端界面](../client/pywebview-ui.md)。

## 2026-10-20
- 查看密钥 AsyncSession 同步调用崩溃修复与同类隐患排查。详见：[查看密钥 AsyncSession 同步调用崩溃修复与同类隐患排查](2026-10-20-async-session-sync-call-fixes.md)。
- 客户端 mitmproxy Body 语法高亮与卡内搜索。详见：[客户端 mitmproxy Body 语法高亮与卡内搜索](2026-10-20-client-mitm-body-syntax-highlight-and-search.md)。
- 门店配置导入 BOM 表头缺陷修复与唯一键加固。详见：[门店配置导入 BOM 表头缺陷修复与唯一键加固](2026-10-20-store-config-import-bom-fix-and-unique-key.md)。

## 2026-10-18
- 配置任务草稿调试运行（含按阶段试跑、分组视图）。详见：[配置任务草稿调试运行（含按阶段试跑、分组视图）](2026-10-18-config-task-draft-debug-run.md)。

## 2026-10-17
- 客户端：chrome/msedge 指定路径 + 手动停止立即断开。详见：[客户端：chrome/msedge 指定路径 + 手动停止立即断开](2026-10-17-client-browser-path-and-stop-connect.md)。
- 运行级浏览器/无头覆盖。详见：[运行级浏览器/无头覆盖](2026-10-17-config-task-run-browser-override.md)。
- 阶段编辑支持从录制追加新阶段与阶段排序。详见：[阶段编辑支持从录制追加新阶段与阶段排序](2026-10-17-config-task-stage-append-recording-and-reorder.md)。
- 修复发布报"阶段包含不存在的 stepId"（阶段幽灵引用）。详见：[修复发布报"阶段包含不存在的 stepId"（阶段幽灵引用）](2026-10-17-config-task-stage-ghost-ref-fix.md)。
- 配置任务回写凭证失效修复 + 录制回放超时/无记录修复。详见：[配置任务回写凭证失效修复 + 录制回放超时/无记录修复](2026-10-17-config-task-writeback-and-replay-fix.md)。
- 录制回放异步化：回放执行记录落库。详见：[录制回放异步化：回放执行记录落库](2026-10-17-recording-replay-async.md)。
- 录制来源区分与公共录制组件（一期）。详见：[录制来源区分与公共录制组件（一期）](2026-10-17-recording-source-and-shared-components.md)。
- 录制回写开关禁用说明与停止按钮不复位修复。详见：[录制回写开关禁用说明与停止按钮不复位修复](2026-10-17-recording-writeback-switch-and-stop-button.md)。

## 2026-10-16
- 抓包页详情区布局优化：Body 放大、分栏拖拽、卡片折叠、断点行内放行。详见：[抓包页详情区布局优化：Body 放大、分栏拖拽、卡片折叠、断点行内放行](2026-10-16-client-mitm-detail-layout-expand.md)。
- 配置任务：手动登录两阶段修复与运行记录查询优化。详见：[配置任务：手动登录两阶段修复与运行记录查询优化](2026-10-16-config-task-manual-login-two-phase-and-run-query.md)。
- 配置任务支持分段录制转模板。详见：[配置任务支持分段录制转模板](2026-10-16-config-task-segmented-recording-convert.md)。
- 修复开始录制/保存凭证/回写凭证报错。详见：[修复开始录制/保存凭证/回写凭证报错](2026-10-16-recording-start-credential-session-fix.md)。
- 工单同步统一延后后处理（remote_pull 并轨）。详见：[工单同步统一延后后处理（remote_pull 并轨）](2026-10-16-ticket-sync-unified-deferred-post-process.md)。
- 工单版本登记对账优化（版本一致性检查与范围过滤）。详见：[工单版本登记对账优化（版本一致性检查与范围过滤）](2026-10-16-ticket-version-registration-check-v2.md)。

## 2026-10-15
- 自定义趋势指标支持模块业务码与条件枚举选择。详见：[自定义趋势指标支持模块业务码与条件枚举选择](2026-10-15-custom-trend-metric-modulecode-enum-options.md)。

- 自定义趋势指标增强：新增统计字段"模块业务码"（后端字段白名单与配置归一化同步放开，走 `module_code` 已有索引）；趋势指标条件匹配值枚举联动——选择项目/模块/模块业务码/工单状态/内部优先级/来源字段后，匹配值自动变为可搜索多选下拉直接勾选枚举项（项目/模块存内部ID，改名不影响命中、显示跟随新名称；下拉仍可手工输入，无枚举字段行为不变）。匹配引擎与快照链路零改动，存量配置不受影响。详见：[趋势指标枚举联动](2026-10-15-custom-trend-metric-modulecode-enum-options.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
- POS 工单一线回复评论与答复附件补录：生产字段映射已配全但存量工单同步时映射未配置，且记录快照未变化时主动拉取按快照跳过，导致存量工单缺一线回复评论（`l1Response`）与附件元信息。因 bitable_pull 场景开启了自动识别/自动拉日志/自动AI分析/群推送，未走全量 forceSync（会批量触发自动化），改用定向补录脚本：按表格"系统模块"POS 系列选项 + 登记时间 ≥ 2026-05-01 过滤（表格按更新时间拉取混入 3171 条老工单已剔除），复用评论同步服务幂等入库（与正式链路同一幂等键）+ 附件元信息合并写入（不覆盖已有键），不触发任何自动化。共补录一线回复评论 1835 条（129→1965）、附件 2167 组（含附件工单 315→1840），失败 0。详见：[POS评论附件补录](2026-10-15-pos-l1-reply-attachment-backfill.md)，用户说明：[工单附件与评论](../ticket/ticket-attachment-comments.md)。
## 2026-10-14
- 定时任务 Cron 表达式 Celery 兼容性修复。详见：[定时任务 Cron 表达式 Celery 兼容性修复](2026-10-14-cron-expression-celery-compat-fix.md)。
- 飞书长连接消息丢失修复（@classmethod 装饰器错位）。详见：[飞书长连接消息丢失修复（@classmethod 装饰器错位）](2026-10-14-feishu-ws-classmethod-decorator-drift-fix.md)。
- 抓包页断点拦截开关外移到工具栏。详见：[抓包页断点拦截开关外移到工具栏](2026-10-14-mitm-breakpoint-toolbar-quick-toggle.md)。
- 抓包页中文乱码修复与 Body 编码选择器。详见：[抓包页中文乱码修复与 Body 编码选择器](2026-10-14-mitm-encoding-fix-and-selector.md)。
- 工单列表列顺序自定义。详见：[工单列表列顺序自定义](2026-10-14-ticket-list-column-order.md)。

- Codex wire_api 非法取值导致 Worker 启动即崩修复：2026-09-30 运行时参数链路上线后，平台协议编码 `openai_responses` 被原样写入 Codex 任务级 config.toml 的 `wire_api`，而 Codex 只认 `responses`/`chat`，Worker 启动 0.4 秒即崩（实锤 INC00002073584），模板原值反被覆盖。现服务端在任务提交时按执行器转换协议编码（`openai_responses`→`responses`、`openai_chat_completions`→`chat`，无映射编码不写入），客户端对历史任务快照兜底转换。详见：[Codex wire_api 修复](2026-10-14-codex-wire-api-invalid-variant-fix.md)，用户说明：[AI Provider 管理](../ai_provider_management.md)。
## 2026-10-13
- 飞书长连接消息入库失败与表情回复事件报错修复。详见：[飞书长连接消息入库失败与表情回复事件报错修复](2026-10-13-feishu-ws-dispatch-engine-loop-fix.md)。
- 工单状态一句话总结功能说明。详见：[工单状态一句话总结功能说明](2026-10-13-ticket-status-summary.md)。

- 飞书长连接消息入库失败修复（跨事件循环引擎复用）：事件派发服务在独立线程独立事件循环消费队列，却复用主服务全局异步引擎连接池，池中 aiomysql 连接与主循环绑定，每条消息处理在第一条 DB 查询即抛 `Task got Future attached to a different loop`，消息全部不入库（仅靠对账补录，生产 2026-10-13 16:52 实锤）。修复为派发循环创建专属 engine 与会话工厂（`build_async_engine` 公开化），与主服务连接池完全隔离；另注册 `im.message.reaction.created_v1` 事件处理器（仅记日志），消除 SDK "processor not found" 持续报错。详见：[飞书长连接派发引擎修复](2026-10-13-feishu-ws-dispatch-engine-loop-fix.md)，用户说明：[工单附件与评论](../ticket/ticket-attachment-comments.md)。
## 2026-10-12
- 问题详情快速跳转与所属门店展示说明。详见：[问题详情快速跳转与所属门店展示说明](2026-10-12-ticket-issue-detail-jump-and-store-column.md)。
- 工单列表搜索筛选去重与关键字搜索范围说明。详见：[工单列表搜索筛选去重与关键字搜索范围说明](2026-10-12-ticket-search-dedup-and-scope.md)。

- AI 恢复结果解析错配修复：断线恢复链路（pending_recovery → 补交 → 恢复扫描写回）此前**结构上必然失败**——`_process_recovered_success` 对结果提取函数的返回值再取 `.analysis_result`，而该函数在恢复入参形态（model_dump dict）下返回的已是结果本体，再取恒为 None，任何断线任务恢复都报"恢复的迟到结果无法解析"（错误码 `AI_TASK_RECOVERED_RESULT_INVALID`），手动重试成功只是走了 Agent 本地缓存命中（生产 INC00002105432/414 实锤）。修复为多形态兼容解析（本体/包裹层统一收敛 + 空载荷拦截 + 置败信息带响应键列表），附 5 项形态回归测试。已置败的旧任务需手动重试（本地缓存保留，数据无损）。详见：[AI恢复结果解析错配修复](2026-10-12-ai-recovery-parse-fix.md)。
- Agent 假离线心跳阻塞修复：工单 AI 分析下发带整包日志、Web 端远程查看/搜索客户端大日志时，client_new 的同步阻塞操作（仓库运行目录解析含 git 子进程首次 clone 最长 30 分钟/日志下载最长 300 秒/解压/关键词扫描/日志搜索最长 60 秒）直接跑在 WebSocket 事件循环上，心跳停发超过 120 秒即被服务端误判离线并断连，AI 任务进入"恢复中"；现全部阻塞操作改 `asyncio.to_thread` 线程化（同步实现体 + 异步门面，协议与响应契约不变），服务端心跳循环 ping 发送加 5 秒超时防单连接冻结拖累全局离线判定。附恢复扫描任务（`scan_pending_recovery_ai_tasks`）调度建议 60 秒~2 分钟、任务必须存在。详见：[Agent假离线心跳阻塞修复](2026-10-12-agent-heartbeat-blocking-fix.md)。
- 工单统计排除功能上线：应对"意外批量新增"（外部故障批量上报、误操作导入）对新增走势的干扰。工单列表工具栏新增「统计排除」/「恢复统计」批量操作（权限 `ticket:statistics:exclude`，单次上限 5000 张），被排除工单仍在列表正常流转仅不参与统计（状态列带角标）；统计页新增「统计视角」切换（排除后/全量）与被排除数量提示（excludedCount），可查看已排除工单清单；实时/快照/自定义统计/群推送汇总通知全链路同口径。历史快照事后修正：每日快照任务传 `beginDate+endDate` 范围重算，或调用 `POST /ticket/statistics/snapshot/rebuild`。详见：[工单统计排除](2026-10-12-ticket-statistics-exclude.md)，用户说明：[工单统计](../ticket_statistics.md)。
- 飞书长连接消息同步加固与对账兜底：排查确认群话题消息经长连接同步存在多个静默丢失点（SDK 回调内同步 DB/外呼阻塞事件循环可致心跳断链、处理异常被吞飞书不重推、重连耗尽线程静默死亡无检测、锚点缺失消息匹配失败即丢弃），且纯推送模式无法回答"有没有漏"。现改为三级架构：SDK 回调只入队（容量 1000，满丢最旧并告警）→ 独立事件循环有界队列异步消费（全异步主链路）→ 看门狗 60s 巡检失活自动拉起，断线/重连落日志；新增 `reconcile_feishu_chat_messages` 定时任务按回看窗口拉群历史消息与本地评论按 message_id 幂等比对自动补录（不受 ws/webhook 开关约束，仅受总开关与群白名单）。评论同步页新增「对账回看窗口」「对账群」配置。详见：[飞书长连接加固与对账兜底](2026-10-12-feishu-ws-reconcile-hardening.md)，用户说明：[工单附件与评论](../ticket/ticket-attachment-comments.md)、[定时任务使用说明](../job_tasks.md)。
- 记录评论拉取与附件换链异步化：多维表格记录评论拉取（手动接口/定时任务）与附件临时链接换取（302 跳转接口）此前为同步实现（threadpool 包装/同步会话），现对齐 master_params 异步形态——服务层新增异步主方法（飞书请求/评论入库/工单扫描全异步，幂等键与同步版一致），手动接口改 `AsyncSession` 直接 await，定时任务改 `async def` + `AsyncSessionLocal`，不再占用线程池。字段评论同步（stepReason/l1Response）保持同步链路不变。详见：[记录评论拉取与附件换链异步化](2026-10-12-record-comment-attachment-async.md)，用户说明：[工单附件与评论](../ticket/ticket-attachment-comments.md)。
## 2026-10-11
- App 大数据查询二期（库表浏览 + 执行历史 + 行详情）：新增「库表」抽屉——权限库清单（库名过滤、分层标签）→ 表清单每块 200 张懒加载、点表插入 `SELECT * FROM 库.表 LIMIT 10` 模板（web 端同语义）；新增「历史」抽屉——本机最近 200 条执行记录（成功/失败都记、记录替换变量后的最终 SQL、按服务作用域隔离），点条目回填编辑器、可清空；结果单元格改**单行截断不换行**（扩展字段/大 JSON 不撑高行），**点行弹出字段详情**（完整值可滚动、单字段/整行复制）。字段级树/补全/导出继续留 web 端。详见：[App大数据查询二期](2026-10-11-app-unidata-query-phase2.md)，用户说明：[大数据查询](../unidata_query.md)。
- App 新增大数据查询（只读 SQL · 变量模板）：个人中心新入口（权限 `unidata:query:list` 与 web 同码），与 web 端同一套后端接口零后端改动；核心能力为 **`${变量}` 占位符模板**——编辑时自动识别变量并逐个填值、执行前全量替换、变量值本地记忆，常用 SQL 存模板后只填值即可复跑（web 端暂无此能力）；另含等宽编辑器（字号 4 档 + 编辑区/结果区全屏互斥）、本地只读预校验（web 同规则镜像）、引擎动态探测、结果横滚宽表（分批渲染 + 单元格/整表复制）、错误中文转译、常用 SQL 管理、草稿按服务作用域自动保存。库表浏览/补全/导出留 web 端。详见：[App大数据查询](2026-10-11-app-unidata-query.md)，用户说明：[大数据查询](../unidata_query.md)、[移动端App使用说明](../mobile_app.md)。
- App 运行日志"一直加载中"修复：日志落盘共享串行写链上的文件操作此前无超时保护，系统回调丢失（切后台/切服务时序窗口为高发）后写链永久挂起，所有日志读取排队死等，查看页只能重启 App 恢复；现全部文件操作加超时兜底（单操作 5 秒/整批落盘 15 秒/读方等待 8 秒），落盘超时自动重置写链丢弃当批，读取超时降级返回内存日志，查看页另加 15 秒护栏强制解除 loading。详见：[运行日志加载中修复](2026-10-11-app-log-loading-stuck-fix.md)，用户说明：[移动端App使用说明](../mobile_app.md)。
- 门店大数据同步增强（同日二轮）：同步链路支持**自动分页**（用户 SQL 不写分页，按每批 maxRows 自动 LIMIT/OFFSET 循环拉取，20 批护栏，解决 prod 全商家一库超 1 万行截断问题）；新增**可视化配置页**（门店配置弹窗 →「同步配置」：链路列表 + 编辑表单 + 列映射键值对编辑器 + "测试查询"按钮回显样本列名/行，环境下拉只到分组级，数据源下拉读 unidata 配置；保存时强校验重名/唯一键映射/只读 SQL）；探明并文档化大数据维表映射链（store_id=org_no、store_code=sap_org_no、store_name=org_name/英文名、vender_id=vender_no），配置示例改为 uat→UAT 环境配对；本地 1568 条门店（58974/58954/58944/58979/58994 商家）UAT 大数据无源，维持手工导入。新增接口 3 个（配置读写 + 测试查询，权限 `ticket:logpull:config`）。详见：[门店大数据同步](2026-10-11-store-sync-from-unidata.md)，用户说明：[日志拉取](../ticket_log_pull.md)。
- 门店配置支持从大数据平台定时同步：日志拉取门店信息此前只能刷系统导出 Excel 后手工导入，门店持续新增维护成本高；现新增同步链路，在系统参数 `ticket.logPull.storeSync` 维护同步配置（数据源编码/环境分组/只读 SQL/列映射），定时任务 `module_task.scheduler_maintenance.sync_store_from_unidata` 按链路从大数据平台（Unidata）拉取门店维表，按四元组（环境+商户+机构+SAP机构）增量合并进本地门店配置表；大数据中已消失的门店默认只记录日志不删除（`removeMissing=true` 才清理）；门店配置弹窗新增「从大数据同步」手动触发按钮（权限 `ticket:logpull:config`），单链路失败隔离、结果分链路计数。导入公共逻辑抽取 `store_config_row_util`，导入行为不变。详见：[门店大数据同步](2026-10-11-store-sync-from-unidata.md)，用户说明：[日志拉取](../ticket_log_pull.md)、[定时任务使用说明](../job_tasks.md)。

## 2026-10-10
- 工单AI分析：失败原因被递归爆栈覆盖的修复（INC00002098632）。详见：[工单AI分析：失败原因被递归爆栈覆盖的修复（INC00002098632）](2026-10-10-ticket-ai-worker-429-recursion-fix.md)。

- App 运行日志多服务归属与详细日志开关：接口失败日志此前只记接口路径不记域名，多服务切换后日志无法区分归属；现失败日志与发起日志均记录**完整 URL（含域名）**，每行日志自动附加当前服务标识 `[服务名@域名]`，落盘改为**按服务分文件**（`_doc/logs/app_runtime_<服务名>.log`，切换服务各自追加不混杂），运行日志页新增历史服务文件下拉回看；新增「详细日志」开关（本地持久化），正式包打开后可记录每次请求发起（此前 debug 级仅开发包记录，正式包看不到请求发起类日志的原因即 `process.env.NODE_ENV !== 'production'` 判断）。用户说明：[移动端App使用说明](../mobile_app.md)。
- 日志中心上线：系统监控新增「服务端日志 / 客户端日志 / App日志」三个页面。服务端日志在线查看后端 app/error/mock 按天日志（末尾视图/分页/2秒实时/rg 搜索/命中跳转，权限 `monitor:serverlog:view`）；客户端日志经 Agent WS 新协议 requestType=9（只读、白名单锁定客户端 logs 目录）远程查看在线 client_new 本机日志，支持增量实时与客户端本机关键字搜索（日志不出客户端，权限 `qtr:agentlog:view`）；App日志为用户授权后手动上传的移动端运行日志（App 个人中心新增「允许服务端查看运行日志」开关按账号云端存储，运行日志页新增上传按钮，服务端按用户保留最近 5 次，Web 管理员按用户/批次查看，权限 `qtr:applog:view`）。三类权限默认仅授管理员。通用文件能力下沉 `server/utils/log_file_reader.py`。详见：[日志中心上线](2026-10-10-log-viewing-center.md)，用户说明：[日志中心使用说明](../log_center.md)、[移动端App使用说明](../mobile_app.md)。
- Host 管理 Docker 写入 EBUSY 修复：容器内 /etc/hosts 是宿主机 bind-mount 文件，`os.replace` rename 替换目录项被内核拒绝（Errno 16 Device or resource busy），导致新增/启停/删除全部报错；改为优先原子替换、捕获 EBUSY/EPERM/EACCES 后退化"原文件 r+ 截断重写"（保持同一 inode，bind-mount 可用），其余错误码照常抛出；服务端与客户端镜像同步修复。未采用纯追加方案（停用/删除/托管区语义无法用追加表达），写前 5 份轮转备份不受影响。详见：[Host写入EBUSY修复](2026-10-10-host-write-ebusy-fix.md)，用户说明：[Host 管理使用说明](../host_config.md)。
## 2026-10-09
- App 用例执行页列表筛选对齐 web 端（默认收起）。详见：[App 用例执行页列表筛选对齐 web 端（默认收起）](2026-10-09-app-case-page-filters-align-web.md)。
- App 新增首页、工单统计面板与报告失败原因统计。详见：[App 新增首页、工单统计面板与报告失败原因统计](2026-10-09-app-dashboard-ticket-stats-error-summary.md)。
- App 宿主页单容器架构与默认页面设置。详见：[App 宿主页单容器架构与默认页面设置](2026-10-09-app-home-container-and-default-page.md)。
- App 用例执行结果：请求详情展示 + 响应格式化 + 日志换行切换。详见：[App 用例执行结果：请求详情展示 + 响应格式化 + 日志换行切换](2026-10-09-app-run-detail-request-and-format-toggle.md)。
- App 用例执行明细搜索筛选（名称/ID/状态/时间范围 + 执行ID/执行方式）。详见：[App 用例执行明细搜索筛选（名称/ID/状态/时间范围 + 执行ID/执行方式）](2026-10-09-app-run-detail-search-filter.md)。
- App 本地数据按服务隔离与错误提示跨服务泄漏修复。详见：[App 本地数据按服务隔离与错误提示跨服务泄漏修复](2026-10-09-app-server-scoped-storage-and-error-leak-fix.md)。
- 工单列表默认筛选配置（web/App 共用，按用户隔离）。详见：[工单列表默认筛选配置（web/App 共用，按用户隔离）](2026-10-09-ticket-default-filter-config.md)。

- 系统设置新增「Host管理」：集中维护服务端本机与各 Agent 执行机的 hosts 域名解析配置（数据库为唯一事实源，表 `sys_host_entry`），支持实时查看、新增、删除、启停、同域名多 IP；服务端启动、Agent 上线、页面「重新应用」三个触发点按"只增不改不删、冲突只提示"的规则自动增量恢复（解决 Docker 重建后容器内 hosts 丢失）；平台只写带标记的托管区块，手动内容绝不自动改动，删除同名手动行需页面二次确认，写前轮转备份 5 份、Windows 写后自动 flushdns。Agent 执行机需以管理员身份运行客户端才能写入（无权限降级只读）。详见：[Host管理功能上线](2026-10-09-host-management.md)，用户说明：[Host 管理使用说明](../host_config.md)。
- 圈人规则目标解析接入表格人员对象兜底：规则"工单字段/固定姓名"解析人名此前只查系统用户，sys_user 无记录即失败回退四角色；现与四角色链路对齐，优先从工单表格原始数据（raw_payload 人员字段自带邮箱）按姓名提取，三级兜底（表格→sys_user→放弃），表格来源工单不再要求人员先有系统账号。详见：[圈人目标raw_payload兜底](2026-10-09-mention-target-raw-payload-fallback.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
- 群推送圈人变量口径修复：规则命中后单角色 @ 变量（report_at/first_line_at/assignee_at 等）此前被清空导致"一线/当前处理人"行渲染为空；改为单角色变量始终按工单四角色解析、${mention_at} 按规则结果（未命中回退四角色），邮箱→飞书查询加 300s 短 TTL 缓存避免重复外呼。附带排查：规则"工单字段"目标解析人名需人员有系统账号，dev 库 sys_user 无龚浪记录导致规则3解析失败回退四角色（补账号后即可）。详见：[圈人变量口径修复](2026-10-09-group-push-mention-variable-split.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
- 群推送 @ 人全空修复：2026-09-30 全链异步化时 `TicketSyncNotifyService` 6 处 `await _request_feishu_json_async(...).get("data")` 少括号（先对协程对象取 .get，必抛 AttributeError 被吞），异步链路邮箱→飞书 open_id 全部失败，手动群消息 @ 变量渲染为空；定时催办走同步版方法不受影响（因此每天正常）。补括号修复 6 处；顺带修复群推送圈人规则链路取不到 status_name（条件含 status_name 的规则永不命中）与"规则命中但 open_id 全失败不回退四角色"两处缺陷；dev 配置圈人规则邮箱笔误 .cmom→.com 已修正。详见：[群推送await修复](2026-10-09-group-push-await-fix.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)。
## 2026-10-08
- 工单通知圈人规则：群推送 @ 指定人 + 催办按条件圈收件人。详见：[工单通知圈人规则：群推送 @ 指定人 + 催办按条件圈收件人](2026-10-08-ticket-mention-rule.md)。
- 前端依赖修复：rollup peer 缺失导致 Jenkins 构建失败 + 死依赖清理。详见：[前端依赖修复：rollup peer 缺失导致 Jenkins 构建失败 + 死依赖清理](2026-10-08-web-rollup-peer-lock-fix.md)。

## 2026-10-07
- 移动端App新增相似工单与日志查看。详见：[移动端App新增相似工单与日志查看](2026-10-07-app-similar-tickets-and-log-viewer.md)。
- 移动端：登录页返回修复与服务编辑。详见：[移动端：登录页返回修复与服务编辑](2026-10-07-mobile-login-back-and-server-edit.md)。
- 工单基础信息群推送与 AI/日志状态解耦、日志拉取失败收敛。详见：[工单基础信息群推送与 AI/日志状态解耦、日志拉取失败收敛](2026-10-07-ticket-group-push-decouple-ai-and-log-pull-convergence.md)。
- 相似工单向量自动刷新机制补全。详见：[相似工单向量自动刷新机制补全](2026-10-07-ticket-similar-vector-auto-refresh.md)。

## 2026-10-06
- 二次认证（2FA）功能上线。详见：[二次认证（2FA）功能上线](2026-10-06-two-factor-auth.md)。

## 2026-10-05
- 工单人员解析显示名与邮箱补齐幂等修复。详见：[工单人员解析显示名与邮箱补齐幂等修复](2026-10-05-ticket-person-display-name-and-email-enrich-idempotency.md)。

## 2026-10-03
- /04 移动端App第一版（工单查看与处理）。详见：[/04 移动端App第一版（工单查看与处理）](2026-10-03-mobile-app-v1.md)。
- pytest 存量失败测试修复（仅测试脚本，不动业务代码）。详见：[pytest 存量失败测试修复（仅测试脚本，不动业务代码）](2026-10-03-pytest-legacy-failures-testonly-fixes.md)。
- 工单描述翻译存储口径收敛（description 只存原文）。详见：[工单描述翻译存储口径收敛（description 只存原文）](2026-10-03-ticket-description-translation-storage-normalization.md)。

## 2026-10-02
- 会话连接占用治理、SFTP 事件循环阻塞修复与翻译链路异步化。详见：[会话连接占用治理、SFTP 事件循环阻塞修复与翻译链路异步化](2026-10-02-session-hold-external-io-fixes-and-translate-async.md)。

## 2026-09-30
- Worker 运行时参数与失败错误透出。详见：[Worker 运行时参数与失败错误透出](2026-09-30-ai-worker-runtime-config-and-error-detail.md)。
- dev 环境完整验证：aiomysql×OceanBase 真实库闭环。详见：[dev 环境完整验证：aiomysql×OceanBase 真实库闭环](2026-09-30-async-migration-dev-oceanbase-verification.md)。
- 后端异步化批10：AI Provider 管理域反向双态（httpx.AsyncClient 收口）。详见：[后端异步化批10：AI Provider 管理域反向双态（httpx.AsyncClient 收口）](2026-09-30-async-migration-phase3c4-batch10.md)。
- 后端异步化批11：AI 解读与通知外发桥接拆除（sync_notify 域零线程桥接）。详见：[后端异步化批11：AI 解读与通知外发桥接拆除（sync_notify 域零线程桥接）](2026-09-30-async-migration-phase3c4-batch11.md)。
- 工单 AI 分析全链异步化（阶段3c-4 批12）。详见：[工单 AI 分析全链异步化（阶段3c-4 批12）](2026-09-30-async-migration-phase3c4-batch12.md)。
- 轻量AI测试工作台全链异步化（阶段3c-4 批13）。详见：[轻量AI测试工作台全链异步化（阶段3c-4 批13）](2026-09-30-async-migration-phase3c4-batch13.md)。
- embedding写链路与Excel导入全链异步化（阶段3c-4 批14）。详见：[embedding写链路与Excel导入全链异步化（阶段3c-4 批14）](2026-09-30-async-migration-phase3c4-batch14.md)。
- metrics采集配置全链直await+hrm用例hook脚本线程池化（阶段3c-4 批15）。详见：[metrics采集配置全链直await+hrm用例hook脚本线程池化（阶段3c-4 批15）](2026-09-30-async-migration-phase3c4-batch15.md)。
- 工单协同链路异步化+修复快照接口故障（阶段3c-4 批16）。详见：[工单协同链路异步化+修复快照接口故障（阶段3c-4 批16）](2026-09-30-async-migration-phase3c4-batch16.md)。
- hrm模块通用提示词全链异步化+案例状态确认接口优化（阶段3c-4 批17）。详见：[hrm模块通用提示词全链异步化+案例状态确认接口优化（阶段3c-4 批17）](2026-09-30-async-migration-phase3c4-batch17.md)。
- 异步化阶段3c-4 批3：工单统计全链路。详见：[异步化阶段3c-4 批3：工单统计全链路](2026-09-30-async-migration-phase3c4-batch3.md)。
- 异步化阶段3c-4 批4：工单读取/相似检索与 embedding 查询链。详见：[异步化阶段3c-4 批4：工单读取/相似检索与 embedding 查询链](2026-09-30-async-migration-phase3c4-batch4.md)。
- 阶段3c-4批5：工单同步配置与交付链异步化。详见：[阶段3c-4批5：工单同步配置与交付链异步化](2026-09-30-async-migration-phase3c4-batch5.md)。
- 阶段3c-4批6：飞书开放平台外发核心层与同步页查询接口异步化。详见：[阶段3c-4批6：飞书开放平台外发核心层与同步页查询接口异步化](2026-09-30-async-migration-phase3c4-batch6.md)。
- 阶段3c-4批7：人员催办通知全链异步化。详见：[阶段3c-4批7：人员催办通知全链异步化](2026-09-30-async-migration-phase3c4-batch7.md)。
- 阶段3c-4批8：工单日报与群消息推送全链异步化。详见：[阶段3c-4批8：工单日报与群消息推送全链异步化](2026-09-30-async-migration-phase3c4-batch8.md)。
- 异步化批9：工单日志拉取接口层异步化。详见：[异步化批9：工单日志拉取接口层异步化](2026-09-30-async-migration-phase3c4-batch9.md)。
- 飞书消息回调全异步化+外部工单同步架构定论（阶段5）。详见：[飞书消息回调全异步化+外部工单同步架构定论（阶段5）](2026-09-30-async-migration-phase5-feishu-webhook.md)。
- 异步化改造收官：全局清理死代码（阶段6）。详见：[异步化改造收官：全局清理死代码（阶段6）](2026-09-30-async-migration-phase6-cleanup.md)。
- 登录密码校验告警修复：移除 passlib 改用 bcrypt 直连。详见：[登录密码校验告警修复：移除 passlib 改用 bcrypt 直连](2026-09-30-passlib-bcrypt-compat-fix.md)。
- prod 环境两处异步化遗留异常修复：定时任务会话误用与手动翻译会话穿透。详见：[prod 环境两处异步化遗留异常修复：定时任务会话误用与手动翻译会话穿透](2026-09-30-prod-async-session-misuse-fixes.md)。
- 工单列表异步懒加载崩溃与外部同步链路三处修复。详见：[工单列表异步懒加载崩溃与外部同步链路三处修复](2026-09-30-ticket-async-greenlet-sync-chain-fixes.md)。

- 客户端 Agent 启动自动连接：client_new 新增 `auto_connect` 配置（默认关闭）与「连接设置」弹窗开关，开启后客户端启动即自动连接所选服务器，无人值守远程机覆盖更新重启后无需有人点页面；新增 `--agent-auto-connect on|off` 命令行参数（不打开界面直接改写开关后退出，结果落日志），支持远程终端运维链路：杀旧进程 → 覆盖文件（保留 storage/）→ 计划任务启动 → 日志确认自动连接。详见：[客户端Agent启动自动连接与命令行开关](2026-09-30-client-agent-auto-connect.md)，用户说明：[Agent连接使用说明](../client/agent.md)。
- 下线 AI Provider 本机 CLI 原生遥测：CLI 自身 OTEL SDK 的批量导出会在可观测平台按 POST 拆成多行 trace 并重复计数 Token（任务粒度上报已由 Agent 侧任务级 span 承担）；删除 Provider 的"CLI原生遥测"开关（前端表单项、后端 VO/实体/服务、数据库列清理脚本 `server/sql/20260922_ai_provider_drop_observability_cli.sql`），client_new 移除 Codex `[otel]` 托管段写入与 Claude Code OTEL 环境注入，改为重试旧工作区时自动清除残留遥测配置；任务级上报超时 5s 放宽到 15s。详见：[CLI原生遥测下线](2026-09-30-cli-native-telemetry-offline.md)，用户说明：[AI Provider 管理说明](../ai_provider_management.md)。
## 2026-09-29
- 后端异步化改造（阶段1+2）。详见：[后端异步化改造（阶段1+2）](2026-09-29-async-migration-phase1-2.md)。
- 后端异步化改造（阶段3a：系统管理简单子域）。详见：[后端异步化改造（阶段3a：系统管理简单子域）](2026-09-29-async-migration-phase3a.md)。
- 后端异步化改造（阶段3b：用户/角色/部门/菜单与鉴权链）。详见：[后端异步化改造（阶段3b：用户/角色/部门/菜单与鉴权链）](2026-09-29-async-migration-phase3b.md)。
- 异步化阶段3c-2：credential 域全链路异步化。详见：[异步化阶段3c-2：credential 域全链路异步化](2026-09-29-async-migration-phase3c2.md)。
- 异步化阶段3c-3：configuration_task 域全链路异步化。详见：[异步化阶段3c-3：configuration_task 域全链路异步化](2026-09-29-async-migration-phase3c3.md)。
- 异步化阶段3c-4批1：ticket issue/version/release 核心子域异步化。详见：[异步化阶段3c-4批1：ticket issue/version/release 核心子域异步化](2026-09-29-async-migration-phase3c4-batch1.md)。
- 异步化阶段3c-4 批2：工单 CRUD 全链路。详见：[异步化阶段3c-4 批2：工单 CRUD 全链路](2026-09-29-async-migration-phase3c4-batch2.md)。
- 异步化阶段4：unidata 整域 + 飞书推送收口。详见：[异步化阶段4：unidata 整域 + 飞书推送收口](2026-09-29-async-migration-phase4.md)。
- 工单AI分析 Claude 执行器连接被拒修复（CLAUDE_CONFIG_DIR 隔离 + BASE_URL 归一化 + resume 适配）。详见：[工单AI分析 Claude 执行器连接被拒修复（CLAUDE_CONFIG_DIR 隔离 + BASE_URL 归一化 + resume 适配）](2026-09-29-ticket-ai-claude-worker-claude-config-dir-isolation.md)。

## 2026-09-24
- AI 分析连接中断误判失败修复（418→5009）与客户端独立心跳。详见：[AI 分析连接中断误判失败修复（418→5009）与客户端独立心跳](2026-09-24-ticket-ai-agent-connection-lost-5009-fix.md)。

## 2026-09-23
- mitmproxy 复制 cURL 报错修复与切页保留流量。详见：[mitmproxy 复制 cURL 报错修复与切页保留流量](2026-09-23-client-mitm-curl-fix-and-page-session.md)。
- mitmproxy 页面初始化 ReferenceError 修复。详见：[mitmproxy 页面初始化 ReferenceError 修复](2026-09-23-client-mitm-tdz-resize-col-keys-fix.md)。
- POS/SQLite 页面切页保留数据（对齐 mitm 会话化模式）。详见：[POS/SQLite 页面切页保留数据（对齐 mitm 会话化模式）](2026-09-23-client-pos-sqlite-page-session.md)。
- 客户端 POS 启动链路修复与配置目录锚定。详见：[客户端 POS 启动链路修复与配置目录锚定](2026-09-23-client-pos-start-and-config-dir-fix.md)。

- mitmproxy 详情区滚动位置重置修复：选中抓包记录后在详情区滚动查看时，其他流量的更新事件会无条件重绘详情区导致滚动条回顶（数据没变、阅读位置丢失）；修复为详情区仅在被更新的正是当前选中流量时才重绘（如选中请求刚拿到响应、断点状态变化），其他流量只刷列表；重绘时按「流量id+标签页」保持滚动位置，切换选中行或标签页仍回到顶部。后端无改动。详见：[mitmproxy详情区滚动位置重置修复](2026-09-23-client-mitm-detail-scroll-reset-fix.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- Mock 响应头透传修复：客户端 mitmproxy 在 Mock 命中后重建响应时只保留 Content-Type，导致 Mock 服务端的命中标记头 `mockId`（`规则id_响应id`）与用户在响应头模板中配置的全部自定义头（业务 token 头、多条 `Set-Cookie` 等）无法到达被测应用，出现"直连 Mock 正常、走客户端代理异常"且无法从应用侧定位命中规则；修复为按 `multi_items()` 全量透传（保留重复头），仅剔除 `Content-Length`（自动重算）、`Content-Encoding`（探测已解压 body，保留压缩声明会解压失败）与 `Transfer-Encoding/Connection/Keep-Alive` 逐跳头，头键值按 utf-8 显式编码（`Response.make` 元组入参不自动转 bytes）。Mock 未命中/超时放行/断点链路不受影响，Mock 服务端无改动。详见：[Mock响应头透传修复](2026-09-23-client-mock-response-header-passthrough.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
## 2026-09-22
- 配置任务文件上传录制与回放。详见：[配置任务文件上传录制与回放](2026-09-22-configuration-task-upload-recording.md)。

- 日志拉取门店编号空间治理（生产 INC00002013662 排查产物）：来源门店编码（store_code/SAP 编号）与日志接口机构号（org_no）在弹窗回显与 hints 落库两处混用——回显值 333 被前端三字段 OR 跨列匹配改写到 sap_org_no=333 的仓库门店（org 550944）且无告警，未匹配的来源编码会被当 org_no 落入 hints 并可被直接提交；修复为提交字段只承载 org_no（匹配收窄 org_no-only、hints 匹配失败不写并清除旧映射、来源编码仅展示映射关系），提交前对匹配不到 org_no 的值二次确认以保留手输新店 org_no 的合法场景。详见：[门店编号空间治理](2026-09-22-log-pull-store-id-space-fix.md)，用户说明：[日志拉取使用说明](../ticket_log_pull.md)。
## 2026-09-21
- 修复配置任务证据迁移在 MySQL/MariaDB 上为 `TEXT` 字段声明默认值导致的 1101 错误：改为先允许 NULL、回填空 JSON，再收紧为 NOT NULL；同时修正基线 SQL 中 `LONG BLOB DEFAULT NULL` 定义。
- 配置任务阶段步骤选择体验优化：阶段编辑器将稳定 `stepId` 改为“步骤序号 · 动作 · 步骤名称”多选项，用户不再需要从 JSON 手工复制 ID；保存时按稳定 ID 自动生成兼容的 `stepIndexes`，并对历史缺失步骤保留异常提示。非草稿版本的阶段控件统一只读。
- 配置任务证据策略与产物并发幂等收口：`requiredTypes` 按每种类型至少一项计算，同类型截图任意一项即可满足，精确证据继续使用 `requiredEvidenceKeys`；产物引用唯一键冲突时回滚并回查已存在记录，避免并发重复登记。新增 metadata-only 登记前 `file_stat` 探测、Agent `file_read` 完整性校验和运行产物 artifact 级 preview/download；外部访问统一使用 `artifactId`，并记录脱敏访问审计。测试数量以本轮完整定向验证结果为准。
- 配置任务第一期取证契约与回归补齐：上线口径明确支持显式 `capture_screenshot` 步骤、`evidenceType`/阶段 `evidencePolicy` 字段、Agent-local 产物元数据登记和稳定 `stepId`；旧 `stepIndex`/Base64 事件保留兼容。运行状态与证据完整性分开理解；当前已提供 artifact 级 preview/download，必须使用 `artifactId`，并经过归属、状态、元数据一致性和正文摘要校验；证据包仍未上线。同步补充截图参数、metadata-only 事件、业务状态/证据字段和幂等语义的回归覆盖。
- 配置任务证据状态收敛补齐：阶段成功/失败终态、阶段重试和孤儿运行恢复都会在同一事务内刷新证据状态；新增数据库增量迁移，补齐稳定步骤、阶段策略、运行/阶段双状态、产物元数据和引用级唯一约束。详见：[配置任务取证第一期更新](2026-09-21-configuration-task-evidence.md)。
- AI 分析结果解析失败修复（生产 INC00002000624N 排查产物）：模型在结果字符串值内嵌请求体 JSON 示例且不转义双引号，旧版单遍引号修复启发式无法处理"内层键值对"形态导致整个有效分析被丢弃（`AI_WORKER_RESULT_INVALID`，重试亦复现）；按新结果处理流程修复——`json.loads` 失败后先经**回溯式 json-repair**（键/值字符串上下文判定 + 嵌入花括号剪枝，纯标准库，实测挽救两次生产失败样本），仍失败触发 **Agent 端补救重试**（转存首次现场后 resume 会话发送纠错指令再执行一轮，成功合并 token 走成功链路），两道防线都失败才落库失败；服务端把解析失败的诊断摘要并入任务错误信息，列表页直接可见具体断点。无数据库结构变更。详见：[AI结果JSON修复与补救重试](2026-09-20-ticket-ai-result-json-repair-retry.md)，用户说明：[工单深度AI分析说明](../ticket_ai_analysis.md)。
- 桌面客户端 Agent 页补齐迁移遗漏配置：新增「AI 设置」弹窗（AI 工作区根目录 / AI 本地仓库路径 / Codex CLI 路径，迁移自旧版 PySide 页面的 AI 配置区，Codex CLI 为旧版缺失的新增入口），三项均支持「浏览」选择；浏览器设置弹窗手动下载恢复 chrome/msedge 两种内核（共 5 种）、chromium/firefox/webkit 手动路径补「浏览」按钮；无后端改动。详见：[Agent页AI设置与浏览器设置补齐](2026-09-20-client-agent-ai-setting-and-browser-fix.md)，用户说明：[Agent连接使用说明](../client/agent.md)。

## 2026-09-20
- 配置任务页面补充录制转模板、版本编辑和新建录制的操作提示：四个 JSON 配置字段新增可点击问号说明，明确步骤索引从 0 开始、变量/fileKey 的适用动作和输入绑定关系，并补充任务变量与版本变量的合并规则、资源 READY 状态和 Agent 归属要求。
- 配置任务新建录制补充断言操作提示：按住 Alt 点击元素可生成“文本包含”或“元素可见”断言，Alt+点击不会触发真实点击，默认追加到上一条步骤；普通点击不会自动生成断言。
- 修复配置任务版本步骤详情弹窗可能重复残留的问题：详情组件仅在打开时挂载，版本编辑器关闭时销毁子内容，连续查看不同步骤时只保留当前详情；同时补齐共享步骤详情断言编辑所需的领域方法引用，并修正录制转模板对 `select_option` 变量标记写入 `values` 的执行字段。
- 共享 Web 用例编辑组件库 locatorDomain 缺失定义修复：`locatorDomain.js` 引用 `extractLocatorMeta` 与 `isPlainObject` 但从未导入/定义（2026-04 页面拆分时这两个函数只留在了 useCaseEditor 副本里），任何真实渲染步骤详情（定位序号输入框）都会抛 `ReferenceError: extractLocatorMeta is not defined`。此前无暴露是因为 Web 测试管理页使用 views/hrm/webcase 下自己的一套实现，共享库组件一直没有真实使用方；配置任务版本步骤编辑成为共享库 StepDetail 的首个使用方后暴露。已在模块内补齐定义（isPlainObject 从 shared 导入、extractLocatorMeta 就近私有实现，与 useCaseEditor 副本逻辑一致），node 运行时烟测通过。另排查确认 stepDomain 的表格编辑类导出（addStep/copyStep 等）同样存在拆分遗漏，但其深度耦合 useCaseEditor 闭包状态且当前无调用方，暂不处理。
- 配置任务「新建录制」弹窗每次打开自动清空数据修复：弹窗显隐由父组件 v-model 控制、el-dialog 关闭不销毁组合函数内的表单状态，而状态复位函数此前没有任何调用方（死代码），导致第二次打开残留上一次的表单值/录制ID/失败提示；改为弹窗组件 watch 打开事件时调用 `resetRecordingState` 复位，并清理了组合函数中无用的弹窗显隐状态。
- 录制状态回写接口 NameError 修复：`writeback_recording_state_services` 使用了 `CredentialWritebackModel` 但漏了函数内导入（模型导入加在了相邻的"保存新凭证"方法里，函数内导入作用域不跨方法），停止录制后回写必现 `NameError`；已在回写方法内补上导入并做作用域静态检查。
- 配置任务「新建录制」保存凭证开关按凭证选择分语义（回写原凭证/保存新凭证）：此前无论是否选择登录凭证，开关都只会"创建新凭证"，选了凭证的用户会误以为登录态会写回原凭证；现改为——未选凭证时为「停止后保存为新凭证」（原有行为）；已选凭证时变为「停止后回写所选凭证」，把录制最终浏览器状态覆盖写回该凭证（要求绑定开启"允许回写"，开关在未开启时禁用并提示；乐观锁版本由服务端读取当前值，凭证期间被刷新会保留较新状态并提示）。新增后端接口 `POST /hrm/web-case/recording/{id}/credential/{bindingId}/writeback`（复用统一凭证回写服务的全部校验）。顺带修复一个历史缺陷：web_case_controller 缺失 `run_in_threadpool` 导入，导致既有「录制保存凭证」接口一调用即 NameError。详见：[配置任务管理](../configuration-task.md)。
- 配置任务「新建录制」新增「停止后保存凭证」开关：此前独立录制弹窗缺少状态保存入口——录制停止时 Agent 总会上报最终浏览器状态，但服务端自动回写已废弃、保存必须显式触发，导致手动登录后的登录态只留在录制记录里，下次执行仍需登录。现对齐 Web 录制页行为：开启开关（可自定义新凭证名称，默认 `录制凭证-{录制ID}`）后，停止录制延迟 3 秒等待最终状态上报，调用既有显式创建接口把登录态保存为新的统一凭证（创建新凭证不覆盖已有凭证），提示可在版本/运行配置中选用。复用既有接口，后端无改动。详见：[配置任务管理](../configuration-task.md)。
- 配置任务版本编辑弹窗两处体验修复：①浏览器下拉此前手写三项（chromium/firefox/webkit），漏掉 Chrome 和 Microsoft Edge，改为复用共享 `browserOptions` 常量（五项全集）；②「凭证绑定ID」由手工输入改为可选下拉，选项来自统一凭证的 `web_case` + `playwright_storage` 投影绑定（显示绑定名与凭证名，可搜索、可清空），不再要求用户手抄绑定 ID。

- 配置任务版本编辑支持可视化步骤编辑：版本编辑弹窗的「步骤JSON」文本域升级为「可视化编辑 / JSON」双模式 Tab——可视化模式提供步骤表格（新增/删除/上移下移/启停/摘要展示），双击行或点「详情」打开步骤详情编辑弹窗，直接复用 Web 用例编辑的自包含组件 `StepDetail`（动作类型/定位器/参数/断言/目标快照完整编辑能力，配置任务版本 steps 与 Web 用例同为 WebStepModel 结构，零拷贝复用）；JSON 模式保留原文本编辑。两种视图保存时以激活视图为准互相同步。Web 测试管理相关组件与逻辑零改动。

- 录制转模板成功后报 AttributeError 修复：转换本身已成功（版本草稿已创建），但服务端打日志时访问了 `result.result.versionNo`——`TaskVersionDetailModel` 的 Python 属性名是 `version_no`（camelCase 仅是 Pydantic 序列化别名），导致接口 500 但数据已落库；修正为 `version_no`。注意：遇到此报错时转换实际已生效，刷新版本列表即可看到草稿，无需重新转换。

- 配置任务「新建录制」弹窗步骤计数修复：录制中始终显示 0 个步骤——轮询取的是 `resultSummary.stepCount`，但该字段只在录制结束（`record_finished`）时写入且不含步骤数；改为取录制详情接口实时重建的 `steps` 数组（录制中每个操作事件实时落库并重建步骤列表），录制中实时显示已捕获步骤数，完成时显示总步骤数。

- Web 测试插件包补齐 playwright 传递依赖（pyee/greenlet）并修复录制弹窗体验：①插件构建脚本 `build_plugins.py` 此前只打包 playwright 本体，漏掉其声明的传递依赖 pyee 与 greenlet，导致插件安装后运行时 `import playwright` 报 `ModuleNotFoundError: No module named 'pyee'`，而守卫导入统一提示"插件未安装"误导用户反复重装；已补齐两个依赖条目，并在导入失败时区分"插件未安装"与"插件不完整/损坏"（后者附真实异常并提示重装插件）。②「新建录制」弹窗三处体验修复：状态信息由两列 descriptions 改为独立提示条（错误全文展示不再截断溢出）、录制失败后自动复位到表单态并显示"重新开始录制"按钮（不再停留在"停止录制"运行态）、失败原因以错误提示条常驻展示。

- 手动登录链路允许浏览器凭证内容为空：此前录制/执行只要选择了浏览器状态凭证就要求凭证已配置 `storageState`，导致首次录制/首次执行（浏览器状态还不存在）被"浏览器凭证未配置 storageState"拦死；修复为开启手动登录时凭证仅作为目标站点与回写目标的引用、允许空状态启动，登录后的最终状态由 Agent 上报（可显式保存新凭证或按绑定回写）；未开启手动登录时仍要求凭证有内容（无人工补录机会）。覆盖开始录制与 Web 用例运行两条链路，回放链路无手动登录参数维持原行为。详见：[统一凭证管理](../credential_management.md)。

- 配置任务「新建录制」弹窗浏览器选项补齐：弹窗内浏览器下拉此前手写为 Chromium/Firefox/WebKit 三项，漏掉了 Chrome 和 Microsoft Edge；改为复用 Web 用例录制页共享的 `browserOptions` 常量（Chromium/Chrome/Microsoft Edge/Firefox/WebKit 五项），与既有录制页保持一致。客户端 Agent 浏览器规格表本就支持全部五种（chrome/msedge 经 channel 启动本机安装浏览器），后端原样透传，无需后端改动。

- 配置任务页新增「新建录制」入口：任务管理 Tab 顶部新增录制按钮，弹窗内填写起始地址/执行 Agent/浏览器/手动登录/登录凭证投影后直接开始录制，支持实时状态轮询与停止；录制不关联 Web 用例（`webCaseId` 留空，后端本就支持），录制记录与 Web 测试管理共用同一会话表，完成后用「录制转模板」生成版本草稿。前端新建独立录制组合函数与弹窗组件，复用既有录制接口，后端无改动。详见：[配置任务管理](../configuration-task.md)。

- 修复录制记录列表接口 `isPage=false` 报错：`GET /hrm/web-case/recording/list` 在 `isPage=false` 时 DAO 返回模型列表，但控制器固定按分页对象处理导致 `AttributeError: 'list' object has no attribute 'model_dump'`；修复为按 `is_page` 分支返回（与 Agent 列表接口同模式），分页调用方行为不变。

- 录制转模板支持下拉搜索录制记录：「录制记录ID」手工输入改为可搜索下拉，弹窗打开自动加载最近录制记录（显示会话名称/ID/状态），支持按名称远程搜索；草稿和录制中的记录不在可选范围。任务列表操作说明已补充到用户文档（运行=立即同步执行、定时=仅保存配置需配合调度任务、版本=可执行快照）。详见：[配置任务管理](../configuration-task.md)。

- 配置任务执行 Agent 改为下拉选择：新增/编辑任务、运行确认、定时配置三处弹窗的「执行Agent」由手工输入改为下拉选择，选项来自系统已登记 Agent（显示名称/编码/在线状态），三处共享同一份列表避免重复请求；定时配置弹窗提示文案明确「保存定时配置不会自动创建调度任务，需到系统监控→定时任务手工创建」的两段式约定。详见：[配置任务管理](../configuration-task.md)。

- 配置任务菜单注册上线：新增顶级目录「门店配置」（独立于测试管理、工单管理，集中存放生产配置类功能），其下挂载「配置任务」页面菜单（组件 `hrm/configuration-task/index`）与全部任务/资源/产物/报告权限按钮；菜单和按钮由后端启动时的菜单同步自动写入，首次部署重启后端即可在左侧菜单看到「门店配置 → 配置任务」入口。详见：[配置任务管理](../configuration-task.md)。

## 2026-09-19
- 配置任务前端管理页面、录制转模板与定时触发上线：新增「配置任务」页面（任务管理 + 运行记录两个 Tab，版本抽屉含草稿编辑/发布/阶段切分，运行详情含阶段审批/重试/产物/报告入口，定时配置弹窗与录制转换弹窗）；后端新增 `POST /templates/from-recording`（录制步骤重建→变量/fileKey 标记→版本草稿）与任务级定时配置接口（5 字段 cron，存任务 remark 受控段），定时执行入口 `module_task.scheduler_configuration.trigger_configuration_task_run`（同步执行复用运行编排，triggerType=scheduled）。详见：[配置任务管理](../configuration-task.md)。

- 配置任务 SFTP 资源、下载回传与删除保护上线：新增 SFTP Provider（复用统一凭证绑定，远端先写 `.part` 再原子 rename，凭证加密保存不回显明文）；`POST /resources/sftp` 上传文件并登记 READY 资源；`GET /resources/{id}/download` 按 Provider 下载回传（SFTP 服务端直连 / Agent 本地经 `file_read` 命令），回传前重新校验 SHA-256；`POST /resources/{id}/delete` 带引用保护——被产物引用默认拒绝、管理员可 force，删除走 `DELETING → DELETED` 状态机，远端文件清理失败保留 `DELETING` 可重试。Agent 端新增 `file_read/file_delete` 受控命令。详见：[配置任务资源](../configuration-task-resource.md)。

- 配置任务阶段审批闸门、截图产物与报告归档上线：版本支持按步骤切分阶段（READ/PREPARE_WRITE/WRITE/VERIFY 模式），WRITE 阶段执行前强制审批（拒绝即取消运行，重试需重新审批）；Agent 失败步骤自动截图上报，服务端登记为受控资源并建立产物引用（task_artifact）；运行报告归档为 Word 兼容文件（零依赖，Word/WPS 直接打开）并登记产物，可选飞书机器人通知。需执行 `server/sql/20260919_configuration_task_stage_artifact.sql`。详见：[配置任务管理](../configuration-task.md)。

- 配置任务运行控制与维护能力补齐：运行接口新增停止/取消（复用 Agent `stop_run_case`，终态收敛 `CANCELLED`）、手动登录两阶段执行（先开浏览器等人工登录再继续步骤）、可配置超时（默认 1800 秒）；同一 Agent 同时只允许一个运行（并发租约拒绝新运行）；Agent `web_run_*` 实时事件按 ID+Agent 归属接入配置任务运行，步骤进度实时落库且不影响 Web 用例链路；新增两个定时任务——资源/传输过期清理（收敛 `EXPIRED`）与孤儿运行恢复（超时无进展的 `RUNNING` 收敛 `FAILED`）。详见：[配置任务管理](../configuration-task.md)。

- 配置任务运行域最小闭环上线：新增任务定义、版本快照（含 fileKey→资源 ID 输入绑定）和运行实例三张表与接口；版本发布校验绑定资源就绪且归属执行 Agent，运行时冻结输入快照并复用既有 Web `run_case` 协议下发 Agent（输入绑定注入 `resourceBindings`），同步返回终态。阶段审批、截图产物和报告归档仍未提供。详见：[配置任务运行域](2026-09-19-configuration-task-run-domain.md)，用户说明：[配置任务管理](../configuration-task.md)。

- 配置任务资源与 Agent 传输切片上线：在资源元数据表基础上新增资源传输表和服务端 `begin/chunk/commit` 编排，绑定 Agent WebSocket `session_id`，只有 Agent commit 返回的实际大小和 SHA-256 与资源元数据匹配时才进入 `READY`；旧 `ready` 入口不能绕过 Agent commit。资源创建者范围、已登记 Agent 和在线 session 校验已接入，资源 ID 继续按字符串返回。详见：[配置任务资源与 Agent 传输切片](2026-09-19-configuration-task-resource.md)。

- Agent 本地资源 manifest 与分片发布协议上线：新增受控 `storage/resources` 文件存储与原子 manifest，支持 `requestType=7` 的 `file_publish_begin/file_chunk/file_publish_commit/file_stat/file_cleanup` 小 JSON 控制命令，校验分片/文件大小与 SHA-256，支持乱序与同 hash 重复分片幂等；拒绝路径穿越、符号链接逃逸、目录和超限输入，不实现任意文件读取、目录浏览、SFTP 或 AI workspace 改造。详见：[Agent 本地资源分片发布](../client/agent-resource-protocol.md)。

- 门店配置任务文件存储设计规划：明确复用 Web 录制与 Agent 执行能力，首期允许输入文件保存在执行 Agent 的受控目录，服务端通过资源 ID、版本、大小和 SHA-256 追踪；后续以独立 Provider 接入 SFTP。该记录仅说明设计边界，文件上传、截图归档和 SFTP 功能尚未上线。详见：[门店配置任务文件存储设计](2026-09-19-configuration-task-file-storage-design.md)。

## 2026-09-18
- 自动拉日志 AI 门店编码映射修复（生产 INC00001988278 排查产物）：AI 统一提取的门店是外部门店编码（如 8555），而运行参数合并优先级 AI 高于字段识别，会把已映射好的内部 org_no（如 558464）覆盖回外部编码，提交前按 org_no 校验门店配置失败，自动拉日志被记为"参数不完整"跳过、只能人工补拉；修复为合并前先将 AI 门店按门店配置（`sap_org_no → org_no`，仅唯一候选）映射为内部 org_no 再参与合并，映射失败保留原值由提交前校验拦截，自动化审计新增 `aiStoreMappedFrom` 保留 AI 原始编码。详见：[自动拉日志门店映射修复](2026-09-18-ticket-auto-log-pull-ai-store-mapping.md)，用户说明：[工单同步自动化](../ticket-sync-automation.md)、[日志拉取使用说明](../ticket_log_pull.md)。

## 2026-09-17
- 统一凭证新增多步认证链（第二、三期）：支持"账密登录 → 提取一次性 ticket → TOTP → Set-Cookie"两步及以上全自动认证（登录链 `loginSteps` / 刷新链 `refreshSteps`），步骤间共享会话 Cookie、multipart 请求体、`url_query`/`regex` 提取加工、语义化步骤 id、条件步骤（兼容部分账号需要 OTP 的混合场景）、临时变量与凭证写回分离，任一步失败保留旧快照；编辑页新增多步认证链开关、步骤编辑器、流程预览与"测试登录/刷新流程"按钮（真实执行、不写回凭证）；新增 `POST /system/credentials/{id}/test-login-flow` 接口；需执行 `server/sql/20260917_credential_login_steps.sql`。旧单步登录/刷新配置行为不变。详见：[多步认证链](2026-09-17-credential-multi-step-login.md)，用户说明：[统一凭证管理](../credential_management.md)。

## 2026-09-15
- 桌面客户端 mitmproxy 流量列表单行显示。详见：[桌面客户端 mitmproxy 流量列表单行显示](2026-09-15-client-mitm-flow-list-nowrap.md)。
- qtr-webui 子仓库瘦身：历史清理 + dist 发布流程改造。详见：[qtr-webui 子仓库瘦身：历史清理 + dist 发布流程改造](2026-09-15-qtr-webui-repo-slim.md)。
- 新增工单详情页数据导出脚本（只读导出为 Markdown）。详见：[新增工单详情页数据导出脚本（只读导出为 Markdown）](2026-09-15-ticket-detail-export-md-script.md)。

- 日志拉取管理页自动拉取记录整行错位修复：`ac45a758` 新增"拉取人"列时模板调用了未定义的 `getPullSourceSceneLabel`（实际导入名为 `getLogPullSourceSceneLabel`），自动拉取记录（`pullSource=automation`）渲染"拉取人"单元格 tooltip 分支时行渲染函数抛 TypeError，生产构建下该行"拉取人" `<td>` 被渲染为注释占位节点、后续单元格整体左移一格且文字重叠（人工记录走 `v-else` 分支不受影响）；修正函数名一行修复，已用真实构建产物+模拟后端复现并验证新版后端/旧版后端/旧版后端系统账号三种数据场景均正常。详见：[日志拉取管理列错位修复](2026-09-15-log-pull-record-column-shift-fix.md)，用户说明：[日志拉取使用说明](../ticket_log_pull.md)。
## 2026-09-14
- 工单 AI 分析 Agent 断连治理（生产 INC00001967826 排查产物）：①AI 下发快速失败——提交时或排队期间 Agent 离线立即失败并明确提示，不再空转到 1 小时总超时；②服务端心跳判离线——改为按"最后收到消息时间"判定（2 分钟阈值），删除"有未完成请求跳过判定"，修复心跳时间被无条件刷新导致判定失效的缺陷；③客户端心跳看门狗——90 秒未收到服务端消息即主动断开自动重连，解决机器睡眠唤醒后连接已死但界面显示运行中且永不重连的问题；④执行中连接中断自动恢复——新增"恢复中（等待Agent补交）"任务状态，Agent 重连补交后由恢复扫描定时任务（60 秒，需执行种子 SQL 或在任务调度页创建）自动写回成功、不重复消耗 token，超恢复期限（任务超时+15 分钟）才置败通知；恢复期间可取消、不可重试。详见：[Agent断连治理](2026-09-14-ticket-ai-agent-connection-recovery.md)，用户说明：[工单深度AI分析说明](../ticket_ai_analysis.md)。
- 桌面客户端 Agent 页「显示请求/响应日志」勾选状态回显修复：勾选状态早已通过 save_config 持久化到后端 show_logs（日志输出正常），但页面每次挂载时勾选框硬编码为不勾选、applyConfig 未回显，导致切换页面再切回显示未勾选而日志仍在输出；修复为 applyConfig 中用 config.show_logs 回显勾选状态（初始化/配置同步/服务器保存三条路径均覆盖）。详见：[Agent日志勾选状态修复](2026-09-14-client-new-agent-log-checkbox-state.md)，用户说明：[桌面客户端pywebview界面](../client/pywebview-ui.md)。
- 桌面客户端 POS 列表优化：①操作列按内容决定宽度（`.pos-table` 操作列 `width:1%+nowrap` 贴内容收缩，右侧不再留大片空白）；②操作列六个按钮改为内联 SVG 图标按钮（core.js 新增零依赖 `icon()` 工具，Feather Icons 路径 + currentColor 跟随主题，语义由 title 悬停提示保留）；③路径列恢复旧版环境信息行动态更新——左侧列两行（完整路径+信息行），初始「环境: 未获取」，查看环境时显示获取中（主题色高亮）并按旧版 `_format_env_message` 格式回填摘要（本地/远端 商家 | 门店ID(sap/org) | 环境 | 版本 | POS，含商家与门店信息），信息行已完整故查看环境不再弹窗；本地环境切换成功后自动重新获取并刷新左侧列、自动关闭弹窗，状态按路径记忆、重渲染不丢失；④更多菜单补回「复制路径」（分隔线隔开，纯前端复制）；⑤路径支持鼠标选中复制，双击路径单元格即复制完整路径（对齐旧版交互）；⑥底部状态区——状态文本可选复制，停止POS后状态区以停止结果为准不再保留之前 POS 信息，新增「收起/展开」按钮整体显示或隐藏状态与日志面板。详见：[POS列表优化](2026-09-14-client-new-pos-list-optimization.md)，用户说明：[桌面客户端pywebview界面](../client/pywebview-ui.md)。
- 桌面客户端 mitmproxy 设置弹窗修复：①证书路径为空时占位提示直接显示实际生效的默认证书路径（取后端解析结果），脚本路径注明"留空使用客户端内置脚本"；②代理字段语义修正——新增「代理模式」下拉（local/regular/wireguard/socks5/dns）与仅 local 模式显示的「拦截应用」输入框（支持手动输入 + datalist 下拉选择，mitm_api 新增 list_processes 进程枚举接口，首次点击自动加载、旁有「加载」按钮刷新），移除后端不消费的遗留「代理客户端」字段；修复迁移遗留缺陷：`save_config` 调用的 `_is_proxy_active` 在迁移时丢失导致运行中保存配置必现 AttributeError，已按旧版语义补回；⑥详情区对齐旧版样式——总览/请求/响应三个标签页（总览摘要+17 项键值表、请求/响应信息卡+Form/Cookies/Headers/Body 分区卡片，卡片带复制、Body 支持 JSON 格式化且状态记忆，新增复制请求/响应/cURL），隐藏详情时详情整列收起、列表自动占满整行；③断点/包含/排除/流量过滤/Mock 等开关与对应内容输入框改为同一行展示，dump 模式下 web 相关复选框禁用；④全部输入框补充格式 placeholder，标签旁新增可点击「?」气泡说明（core.js 新增 helpTip 组件）；补回迁移时丢失的「附加 Body」字段。弹窗按基础配置/Mock 与请求改写/过滤与拦截/延迟设置重新分组。详见：[mitm设置弹窗修复](2026-09-14-client-new-mitm-setting-dialog-fix.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。

## 2026-09-13
- 桌面客户端一键发版构建与版本库跟踪清理：新增 `scripts/build_release.py` 统一编排 PyInstaller 两个 spec、插件包构建与产物整理，区分 dev/release 两种模式——release 三道硬闸门（工作区干净、tag==v{version.py} 且在 HEAD、Gitee 无同名 release）任一不满足拒绝构建；构建信息采用「进 git 的 version_build.py 固定加载器 + gitignore 的 version_build_local.py 动态值」两层设计，关于页版本号旁展示、插件 manifest 写入 build_mode/build_commit；正式产物按自更新资产匹配规则命名（QTRClientNew.exe / QTRClientNew_portable.zip）并附 .sha256 与 release-manifest.json 清单；插件 zip、build_webview、dist_webview、构建日志、.codeweaver 等约 150MB 构建产物退出 git 跟踪（分发走 Gitee release 附件），发版提交回归纯源码；确认版本比对按数字归一化与 tag 命名禁忌（禁字母+数字后缀）。详见：[一键发版构建](2026-09-13-client-new-one-command-release-build.md)。
- 桌面客户端 Agent 页服务选择改为名称下拉：顶部「服务地址」输入框移除，替换为「服务」下拉框（选项显示服务名称，value 存地址），连接中（连接中/运行中/断开中）下拉框锁定不可切换，停止后才可更换；恢复 server_list 旧版存储语义 `{服务地址: 服务名称}`、current_server 存地址（修正迁移时写反导致管理弹窗两列颠倒），修改/删除当前服务时 current_server 跟随/回退；开始连接的状态提示不再携带连接地址，地址仅记日志。详见：[Agent服务名称下拉](2026-09-13-client-new-agent-server-name-select.md)，用户说明：[桌面客户端pywebview界面](../client/pywebview-ui.md)。
- 桌面客户端日志页双路独立监听与文件对话框修复：本地日志/程序日志改为后端按 source 隔离的两路 tail（`start_tail/stop_tail` 按来源操作，启停互不影响，log_tail 事件携带 source），本地日志「选择文件」仅选中不监听（首次进入默认选中当天程序日志文件），勾选「监听日志」开始、取消停止，监听中换选文件自动切换；程序日志由独立开关完全监听当前程序自身日志；日志输出区支持鼠标选中复制（复制按钮优先复制选中文本，无选区复制全部）；修复文件选择框 TypeError（file_types 需传字符串列表而非元组列表）与 FOLDER_DIALOG 弃用告警（改用 FileDialog.FOLDER）。详见：[日志页双路独立监听](2026-09-13-client-new-log-page-independent-monitors.md)，用户说明：[桌面客户端pywebview界面](../client/pywebview-ui.md)。
- 桌面客户端移除插件 Pip 安装模式：内置嵌入式 Python 运行时（runtime/python，几十 MB）仅为该一种安装方式服务，体积代价过高；插件安装回归「在线下载 + 本地 zip 安装」两种方式，功能不变；同步移除 Pip 源配置、锁版本清单生成（plugins/pip_pins.py）、运行时准备脚本（scripts/setup_pip_runtime.py）与 spec 打包块，manifest 的 Python 版本兼容校验保留。详见：[移除Pip安装模式](2026-09-13-client-new-remove-plugin-pip-install.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端界面由 PySide6 迁移到 pywebview：原生窗口 + WebView2 渲染的无构建原生 HTML/CSS/JS 前端（新增 `client_new/ui_web/` 包：app.py 窗口装配、event_bus 事件推送、dialog_bridge 弹窗桥、api/ 七个子 API 门面、static/ 前端 SPA），服务层零改动复用，agent_client_service 剥离 Qt Signal 改回调注册；删除 ui/controller/workers/emitter 等全部 Qt 层与 pyside6 依赖，新增 pywebview>=5.4；配置文件无缝沿用；行为变化与注意事项见用户说明。详见：[pywebview迁移](2026-09-13-client-new-pywebview-migration.md)，用户说明：[桌面客户端pywebview界面](../client/pywebview-ui.md)。
- 桌面客户端插件安装新增 Pip 模式：新增内置嵌入式 Python 运行时（`scripts/setup_pip_runtime.py` 准备，华为云镜像下载 embeddable Python + get-pip 清华源引导 pip），两个打包 spec 在 runtime/python 存在时自动打入（目录版实测 87MB→128MB，单文件版压缩后约 +15~20MB）；插件管理新增「Pip 源」配置（默认清华 PyPI 镜像，可改内网私有源）与每行「Pip安装」按钮，执行 `pip install --target` 安装锁版本依赖（新增 `plugins/pip_pins.py` 由 build_plugins.py 自动从构建 venv 生成），装后补写 manifest 并复用原子替换逻辑；目录替换逻辑从 install_from_zip 抽取为 `_replace_plugin_dir` 两路共用。已实跑运行时准备、真实 pip 安装冒烟（playwright cp314 wheel）与便携版全量打包。详见：[插件Pip安装模式](2026-09-13-client-new-plugin-pip-install.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端插件包 manifest 版本兼容信息与跨版本回退下载：`build_plugins.py` 产物 manifest 新增 `python_version`（构建时 CPython 大.小版本，硬约束）与 `app_version`（配套客户端版本，参考）；`install_from_zip` 安装前对 Python 版本强校验，不兼容拒绝安装（在线/配置源/本地三路径统一生效，旧格式包跳过校验向后兼容）；Gitee 在线下载放宽为"同版本 release 优先、缺附件时按最新在前回退其他 release"，回退安装成功消息注明来源，应用版本不同仅软提示不拦截。详见：[manifest版本兼容与跨版本回退](2026-09-13-client-new-plugin-manifest-compat.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端插件在线下载支持 Gitee 按版本自动下载：未配置下载源时自动从 Gitee releases 中查找 tag 与当前客户端版本一致的 release，下载其中的 `{插件名}.zip` 附件（存在 `.sha256` 则强校验），配置了下载源仍优先走配置源；Gitee release 地址、版本归一化与附件定位逻辑从 utils/common 下沉为新增的 utils/gitee_release 共享 util，主程序更新检查与插件下载两链路共用；移除「在线下载」的"先配下载源"前置拦截。发版约定：tag 与 version.py 版本一致，同一 release 上传三个插件 zip 及可选 .sha256。详见：[插件Gitee按版本下载](2026-09-13-client-new-plugin-gitee-release-download.md)，用户说明：[插件管理](../client/plugins.md)。

## 2026-09-12
- 桌面客户端 Qt 运行时二次瘦身：定位出插件化后剩余体积大头为 PySide6 被 PyInstaller hook 连带收集的冗余 Qt 运行时（虚拟键盘插件拖入 QML/Quick 引擎约 17MB、qpdf 图片插件拖入 Qt6Pdf 约 5MB、软件 OpenGL 回退 opengl32sw 约 20MB、96 个翻译文件只保留 zh_CN），新增 `scripts/qt_slim.py` 在两个打包 spec 的 Analysis 后统一过滤 103 个条目；目录版 `_internal` 122MB→76MB，单文件版 55MB→37.6MB。详见：[Qt运行时二次瘦身](2026-09-12-client-new-qt-runtime-slim.md)。
- 桌面客户端 Agent 页面信息精简：①移除地址下方重复的 MAC/连接地址展示行（完整连接地址=地址+/MAC，页面不再展示，状态信息行保留）；②服务器选择后的最大发送、自动重试、重试次数、重试间隔、断线重连、低频间隔 6 项配置收敛到新增的「连接设置」弹窗（主开关联动禁用子项），顶栏只留状态/地址/别名/显示日志，小屏不再溢出；配置保存链路不变。详见：[Agent页面信息精简](2026-09-12-client-new-agent-page-declutter.md)，用户说明：[Agent连接使用说明](../client/agent.md)。
- 插件安装目录支持自定义：默认恢复为程序目录下 storage/plugins（拷贝程序目录整体带走插件，绿色便携）；插件管理页新增"安装目录"行（浏览/保存），修改时弹影响提示并三选一（迁移已装插件/仅保存/取消）；旧版本历史位置（exe 目录/LOCALAPPDATA）的插件启动时自动迁移到当前根目录；插件配置文件路径打包态固定到 exe 目录，保证 helper 子进程能读到自定义目录。详见：[安装目录自定义](2026-09-12-client-new-plugin-install-dir-config.md)，用户说明：[插件管理](../client/plugins.md)。
- 修复插件化后重新打包报 `PermissionError: WinDivert64.sys 拒绝访问`：根因是打包态插件根目录原为 exe 所在目录（即构建输出目录），运行数据写入其中后，local 模式加载的 WinDivert 内核驱动锁定 .sys 文件，PyInstaller 清理输出目录时删除失败；现插件运行数据可配置安装位置，构建产物目录不再被运行时污染。已在构建输出目录装过插件的用户升级后插件自动搬走；打包前若驱动残留锁定请 `sc stop WinDivert`（管理员）。详见：[插件目录解耦](2026-09-12-client-new-plugin-dir-decouple.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端 mitmproxy 页面体验优化：①首次使用提示"未找到 mitmproxy CA 证书"时自动追加引导——先点击「启动」运行一次代理，证书在首次启动时自动生成后再安装；②信息栏移除与设置重复的代理端口/Web 端口展示；③「当前模式说明」与「当前运行方式」收纳进信息栏右侧「?」按钮，点击弹窗查看完整说明；④主窗口启动时自动最大化，适配笔记本小屏。详见：[mitm页面体验优化](2026-09-12-client-new-mitm-page-ux.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。
- 桌面客户端拆分「抓包代理」插件 + 菜单按插件显隐：mitmproxy 内核及其独占依赖（tornado/aioquic/cryptography 等 36 包）拆为第三个插件 proxy，主程序 exe 从 71MB 降至 55MB（插件化累计从 100+MB 降 45%）；「mitmproxy」菜单在插件未安装时隐藏，安装重启后出现；helper 子进程启动前激活插件（插件根目录改 frozen 感知路径）；tornado 改 mitmweb 模式懒导入；补齐 6 个主程序不可达的标准库 hiddenimports（xml.dom.minidom 等在冒烟中实际暴露缺失）。详见：[拆分抓包代理插件](2026-09-12-client-new-proxy-plugin.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端插件化瘦身：主程序不再内置桌面测试依赖（cv2/numpy/pytesseract/pyautogui/pynput/pillow）与 Web 测试依赖（playwright），新增「插件管理」入口（主界面右上角「插件」按钮）——支持在线下载（可配下载源+sha256 校验）与本地 zip 安装，插件安装到 storage/plugins/ 后重启生效；插件缺失时对应功能返回明确提示、其他功能不受影响，安装失败自动回滚，所有插件异常仅记日志不波及主进程。打包 spec 排除上述重依赖并新增 scripts/build_plugins.py 插件包构建脚本，主程序体积大幅下降。详见：[插件化瘦身](2026-09-12-client-new-plugin-architecture.md)，用户说明：[插件管理](../client/plugins.md)。
- 桌面客户端 mitmproxy 抓包性能优化三项：①流量入口过滤——新增"过滤静态资源流量"开关与过滤路径规则（后缀/子串匹配，默认过滤 png/js/css/字体等静态资源），命中流量完全放行不记录不 mock，系统代理模式下无关流量不再拖慢代理与界面；②mock 探测连接复用——按代理会话持有单个 httpx 连接池，消除每请求重建连接与 TLS 握手，探测前清 cookie、会话结束显式释放；③UI 节流——流量列表改 250ms 定时批量渲染（整批只触发一次刷新），断点流量旁路立即显示保证放行按钮即时可用。设置弹窗「路径匹配」组可配置，保存热生效。详见：[mitm性能优化三项](2026-09-12-client-new-mitm-performance-optimization.md)，用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)。

## 2026-09-11
- AI 结果回帖新增消息形态开关与卡片字段白名单：`aiResultFollowUp.messageStyle`（card 默认 / text，仅回帖模板留空时生效，配置了自定义模板始终纯文本）决定模板留空时发卡片还是默认文本模板；`aiResultFollowUp.cardFields` 卡片展示字段白名单（工单信息/结论/根因分析/修复建议/依据/风险项/后续动作/置信度/查看工单按钮），勾什么显什么、留空全量、失败原因区块保留；前端配置页同步新增单选与多选（纯文本/模板时隐藏不清空）。已真实发送字段裁剪卡片验证渲染。详见：[消息形态开关与字段白名单](2026-09-11-ai-reply-style-switch.md)。
- AI 分析结果回帖改为飞书卡片消息：默认配置（回帖模板留空）下，AI 结果回帖从一整段纯文本改为交互卡片——结论、根因分析、修复建议分区块展示，附依据/风险/后续动作（有才展示）、置信度与「查看工单」按钮，成功绿色头/失败红色头；配置了自定义回帖模板的仍走纯文本不受影响。回帖时机、幂等、锚点等逻辑不变。已用群机器人真实发送成功/失败样例卡片验证渲染。详见：[AI结果回帖卡片化](2026-09-11-ai-reply-card-message.md)。
- 工单AI机台编号提取正则修复与唯一候选覆盖策略取消（背景：INC00001952225 修正提示词后模型已正确返回 posNo=2，但原文正则把标题时间 `23:56 POS#2` 的分钟 56 当成唯一机台候选并硬覆盖模型值，导致提示词修正永远无法生效、自动拉日志用错机台）：正则三处修复——编号数字排除时间语境（`HH:mm` 及前置冒号）、"数字在前 POS 在后"分支不再吞掉后跟编号的 POS token（`POS#2` 重新可见）、顺带修复 `N号POS` 中文前置编号数字组未捕获的存量缺陷；覆盖策略改为**模型优先、正则仅兜底**——模型值有效但不在原文候选中时（不论候选数量）统一保留模型值并告警人工复核，只有模型值无效/未填写才用原文候选兜底。存量已写错 posNo 的工单需等下次同步事件重提取或人工修正（提示词变更本身会使提取缓存失效）。详见：[机台编号提取正则与优先级修复](2026-09-11-ticket-ai-extract-machine-regex-and-priority-fix.md)。
- 扩展字段状态数据统一迁移 SQL：`sql/20260911_migrate_extra_data_state_to_tables.sql` 三段合一（锚点表回填 / 任务表幂等列回填 / 宽表状态回填），基于 JSON_TABLE 纯 SQL 实现且幂等可重跑，可替代 Python 版回填脚本；已对生产库（OceanBase 4.3.5，实测支持 JSON_TABLE、不支持 DEFAULT ON EMPTY、LONGTEXT 全表 LIKE 需 query_timeout hint 放宽超时）完成只读 preview：11 条锚点、3 条幂等记录、2507 个状态工单待回填，两个事故工单（INC00001934853/R）字段解析抽样验证正确。
- 同步过程状态宽表阶段 2b 存储地基：`ticket_sync_process_state` 建表（一工单一行，发布域+群推送执行域）+ DO + 带行锁 DAO（按域更新白名单、处理锁抢占/超时/幂等释放、批量拉取查询）+ 13 个 DAO 单测，纯增量零行为影响，DDL 可随阶段一窗口执行；服务层切换蓝图（group_push_service 状态方法改表、delivery/notify/payload 读方适配、回填脚本、R 单并发场景回归）已写入文档供下会话实施。automation 步骤状态明确保留 JSON 不列化。详见：[同步过程状态宽表 2b](2026-09-11-sync-process-state-foundation.md)。
- AI 结果回帖阶段二第一批（oncePerTicket / 抢占式幂等 / 手动补发）：`aiResultFollowUp` 新增 `oncePerTicket` 幂等粒度开关（默认关保持任务级，开启后工单回帖成功一次即不再回）；回帖幂等升级抢占式标记（发送前条件 UPDATE 占坑防并发重复发送，全部失败自动释放允许重试）；新增手动补发接口 `POST /ticket/{ticket_id}/ai-analysis/tasks/{task_id}/reply-resend`——不重跑分析直接读取任务持久化结果补发到群话题，存量锚点丢失工单先手动发群消息建锚点再补发即可。编排状态宽表（`ticket_sync_process_state`）为阶段 2b 待实施。详见：[AI结果回帖阶段二](2026-09-11-ai-reply-phase2.md)。
- 群推送锚点与回帖幂等拆表（INC00001934853/R 回帖丢失的根治方案阶段一）：话题锚点从 `extra_data` JSON 拆到独立表 `ticket_group_push_anchor`（message_id 唯一约束、单工单保留 20 条），回帖幂等改用 `ticket_ai_analysis_task.result_replied_at` 列（条件 UPDATE 防并发重复标记），两处 `build_meta` 白名单移除已拆字段，表为唯一事实源；飞书评论入站匹配从"全表扫描工单解析 JSON"改为锚点表索引查询。需按顺序执行：`sql/20260911_ticket_group_push_anchor.sql` → `scripts/migrate_group_push_anchor.py apply` → 部署（生产 preview 实测 23 单存量、4 单有锚点）。详见：[群推送锚点拆表迁移](2026-09-11-group-push-anchor-table-migration.md)。

## 2026-09-10
- 群推送话题锚点擦除修复（AI 分析结果不回帖工单群，生产工单 INC00001934853 / INC00001934853R 实测定位）：两处 `build_meta` 白名单重建 `sync_state` 时未包含 `group_push_message_refs`（话题锚点）与 `ai_result_reply_task_ids`（回帖幂等记录），外部同步更新/多维表格拉取等任何读改写工单扩展字段的链路都会把锚点静默擦除，AI 终态回帖因"无群消息锚点"被 skip；现两处白名单补齐字段并补默认空列表，新增 6 个回归测试；`.env.prod` 与该问题无关，回帖开关全部在 `sys_config('ticket.sync.automation')` 且生产配置正确。存量被擦除锚点的工单需按用户文档手动补发。详见：[群推送锚点擦除修复](2026-09-10-group-push-anchor-erasure-fix.md)。
- 启动脚本 apt 源切换归档修复 ripgrep 缺失（背景：工单 INC00001941655 日志搜索报"保护阈值"错误，实测生产容器没有 rg）：bullseye EOL 后 USTC 镜像站 security 池清理范围扩大到 libfreetype6（libcairo2 的依赖），apt 事务任一包 404 即整体失败导致 ripgrep 一直装不上，日志搜索被迫走 Python 降级并触发 256MB 保护阈值；另 start.sh 的 set -e 因 && 链写法豁免了 apt 失败，应用带着缺失依赖静默启动。现 apt 源切换阿里云 debian-archive 永久冻结归档（国内可达、承诺不清理、无 Valid-Until）、删除 security 源、兼容传统与 deb822 两种源格式、拆散 && 链让失败可被捕获、安装后自检 rg/libcairo 显式报错。详见：[启动脚本apt归档修复ripgrep缺失](2026-09-10-start-sh-apt-archive-ripgrep-fix.md)。

## 2026-09-09
- 自动拉日志同参数决策矩阵与拉取人列：外部工单重复同步时，同参数拉取记录失败后每次执行任务都会重复创建相同拉取并重复发送失败通知（根因：自动链路只查"成功"记录去重，失败记录永远匹配不到）；现改为按同参数最新记录状态决策——不存在/已取消则创建、进行中则等待并在需要时补充AI配置、成功则复用并按记录级AI任务去重、失败则静默跳过（不创建不AI不通知，仅内部留痕），人工修正参数重新拉取后自动恢复；日志拉取列表新增「拉取人」列区分自动拉取与人工拉取及具体拉取人；同时修复人工停止后后台线程把状态覆盖回成功/失败的竞态。需执行 `server/sql/20260909_ticket_log_pull_source.sql`。详见：[自动拉日志同参数决策矩阵与拉取人列](2026-09-09-log-pull-decision-matrix-and-puller.md)。
- 自动AI分析复用记录开关语义修复：他人手工提前拉取日志成功（未勾选自动AI）后，同步自动化链路复用该记录触发自动AI时按"被复用记录自身的快照"判断开关导致跳过分析（场景配置开了也白开，生产工单 INC00001939452 实测复现）；现复用成功记录触发自动AI时以本次自动化的场景级开关、分析条件与 Agent/Provider 为准覆盖记录快照，日志拉取自身链路与手工链路行为不变。详见：[自动AI分析复用记录开关语义修复](2026-09-09-auto-ai-reuse-record-switch-override.md)。

## 2026-09-08
- Agent 孤儿租约清理与 AI 回传协议瘦身（背景：当日 10:35 生产 fastapi 第三次被 cgroup OOM Kill，且两个工单重试后"一直 AI 分析中"约 24 分钟）：服务启动时自动清空上次进程遗留的 Agent 运行租约（原先要等租约自然过期，实测阻塞 24 分钟，现在秒级恢复排队）；量化确认 Agent 回传体 8MB 中 `raw_output`（完整 worker stdout）占 99.7%，Agent 客户端回传改为 8000 字符头部摘要（完整内容留在本地工作区文件），服务端增加旧版 Agent 大响应的就地截断兜底，消除 OOM 的直接诱因。详见：[Agent孤儿租约清理与AI回传协议瘦身](2026-09-08-agent-lease-cleanup-and-response-slim.md)。
- 相似工单检索内存优化与监控修复（背景：当日 12:31 生产 fastapi 进程被 cgroup 内存上限 OOM Kill 重启）：相似工单检索改为「精确信号预筛 + 分页扫描」，检索文本带错误码/Trace ID/Request ID 时先按信号索引筛候选再做向量比对（生产实测约 11 秒缩短到 0.2 秒内），无信号时按 500 条/页分页扫描并逐页释放，单次检索内存增量从约 30MB 降到 10MB 级；修复 cgroup v1 环境 OOM 计数恒为 0、Worker 进程任务指标被误标 `role=api`、服务重启后 AI 迟到结果缓存查询报错三个观测缺陷；新增 RSS 阈值触发的 tracemalloc 诊断快照并支持页面可视化配置（系统监控 → 资源采集服务 → 内存诊断快照，保存后约 5 秒全进程热生效，环境变量保留为回退来源），用于归因进程内存阶跃。详见：[相似工单检索内存优化与监控修复](2026-09-07-ticket-similarity-scan-memory-optimization.md)。
- 日志版本号提取正则收紧并支持可视化配置：日志拉取链路原先用宽松硬编码正则提取版本号，导致 `launcher_version:1.0.6.8`（启动器版本）被误提取为工单版本、`OpenGL parsed version: 4` 也有误提取风险；现默认正则锚定 `ms_h/ms_l/ls_h/ls_l` 特征行只取 `x.y.z` 起步版本号，且正则列表改为可在「同步自动化 → 来源与拉取 → 存储与资源限制」卡片可视化维护（JSON 数组），配置为空或非法时自动回退内置默认；工单标题/描述文本提取同样收紧（排除带前缀字段与单数字片段）。详见：[日志版本提取正则收紧与可配置](2026-09-07-log-version-extract-pattern-config.md)。

## 2026-09-07
- 修复 AI 分析完成后自动群推送被错误场景拦截。详见：[修复 AI 分析完成后自动群推送被错误场景拦截](2026-09-07-ai-finalize-group-push-scene-fix.md)。
- AI 分析结果回帖工单群话题（aiResultFollowUp）。详见：[AI 分析结果回帖工单群话题（aiResultFollowUp）](2026-09-07-ai-result-thread-reply.md)。

## 2026-09-06
- 资源采集通道配置轮询缺失修复：页面已启用采集服务但 Grafana/VictoriaMetrics 仍查不到 memory_pressure 等任何指标，根因是采集线程的通道配置注入方法（replace_profiles）没有任何周期调用方，配置从未进入采集线程，采集节拍全部空转；现采集线程启动时注入配置加载回调并每 5 秒自轮询数据库配置热生效（首轮立即加载），数据库异常时保留现有通道继续推送；修复后无需重启，页面"采集线程运行状态"的 activeProfileIds 可确认配置已加载。详见：[资源采集通道配置轮询缺失修复](2026-09-06-metrics-collector-profile-polling-fix.md)。
- 资源指标 role 标签分层修复：机器/容器级指标（cpu、memory、cgroup）被三个进程各推一条带 role 的序列导致聚合三倍虚高，扩展指标上线前进程序列缺失 role 导致三进程互相覆盖曲线锯齿跳变；现按指标归属分层——机器/容器级强制剥离 role，进程/任务级强制携带 role；历史数据约 2026-08-27 前标签形态不同，长期对比需剔除。详见：[资源指标role标签分层修复](2026-09-06-metrics-role-label-layering-fix.md)。
- 资源采集服务可视化配置：指标推送配置从 .env 环境配置迁移到数据库并提供「系统监控 → 资源采集服务」管理页面，支持添加多个采集服务（多推送通道）、随时启停（5 秒内热生效无需重启）、设置推送间隔/批次/超时/标签/认证（密码加密存储），可查看最近推送状态与失败次数及各进程采集线程运行状态；原 VM_URL/VM_USER/VM_PASSWORD/VM_JOB/VM_INSTANCE/VM_MERCHANT/QTR_METRICS_EXTENDED_ENABLED 环境配置失效，升级后需在页面新建并启用采集服务否则指标停止推送；采集线程重构为多通道模型，采集/推送异常全部隔离不影响主业务。详见：[资源采集服务可视化配置](2026-09-06-metrics-collector-ui.md)。
- 统一凭证编辑语义修正与自动刷新可见性：默认登录模板仅在新增凭证时自动填入（编辑不再被反复填回），登录接口新增"恢复默认模板"按钮；已保存敏感字段清空保存即从凭证中删除（原为留空保留旧值）；凭证列表新增"自动刷新"与"最近刷新"列；定时刷新跳过原因细分并对未开启自动刷新的 HTTP 凭证每天记录一条提醒审计；编辑页新增"到期时间"字段；刷新服务删除重复定义方法与死代码。UAT 凭证过期根因：自动刷新开关未开启被定时任务静默跳过（任务本身正常），三个 UAT 凭证已开启自动刷新（间隔 7200 秒）。详见：[凭证编辑语义与自动刷新可见性](2026-09-06-credential-edit-semantics-and-auto-refresh-visibility.md)。

## 2026-09-05
- supervisor 纳入 uv 依赖管理，修复 start.sh apt 404 启动失败。详见：[supervisor 纳入 uv 依赖管理，修复 start.sh apt 404 启动失败](2026-09-05-start-sh-supervisor-uv-install.md)。

## 2026-09-04
- 工单同步配置页面按入库执行顺序重组。详见：[工单同步配置页面按入库执行顺序重组](2026-09-04-sync-automation-page-reorg.md)。

- 客户端 Agent 连接卡死修复：点击"连接服务器"后页面卡住直到连接成败，根因是 UI 线程同步执行重型模块首次导入（约 1.5 秒，含 playwright/pyautogui/cv2）与 MAC 解析；现改为点击后按钮立即置灰进入"连接中"，导入与 MAC 解析全部移入后台线程，页面全程可响应；连接准备阶段可随时点"停止"取消，失败后按钮恢复可点。详见：[Agent 连接非阻塞修复](2026-09-04-client-agent-connect-nonblocking.md)。
- 工单AI分析重试复用缓存修复：重试新建的审计记录来源引用从系统工单ID统一为业务工单号（与首次创建同口径）；Agent 命中本地缓存结果直接回传时，服务端识别后不再把恢复出的历史 token 重复计入本次任务与审计（每次真实调用只对应一份 token 记录），任务状态明确提示"复用 Agent 缓存结果"。服务端重启即生效，旧版 Agent 由兜底识别兼容。详见：[重试复用缓存来源引用与Token修复](2026-09-04-ticket-ai-retry-cache-reuse-source-ref-and-token.md)。
## 2026-09-03
- 工单模块映射大小写回归修复：8/28 起新入库工单 module_id/module_code 全部为空，根因是 8/27 关键字归一化统一小写后，模块映射匹配的工单文本未同步小写导致映射永远无法命中（手动多维表格拉取只是触发面）；现已修复并补回归测试，同日已执行模块映射修复脚本回填 1045 条存量工单，剩余约 725 条需补齐映射配置后重跑。详见：[工单模块映射大小写回归修复](2026-09-03-ticket-module-mapping-case-fix.md)。
- 工单AI分析结果schema清洗与失败崩溃修复：部分模型未被 Codex 输出 schema 真实约束，会在结果中附加额外字段或把证据写成对象导致校验失败；现于校验前做保守清洗（剔除额外字段、证据对象转字符串），清洗动作留日志可审计；同时修复结果无效分支的变量先使用后赋值崩溃（此前会掩盖真实失败原因）。需更新重启 Agent 生效。详见：[AI分析结果schema清洗与崩溃修复](2026-09-03-ticket-ai-schema-sanitize-and-unbound-fix.md)。
- 工单相似精确信号召回修复与相似结果缓存：修复混合召回中 Trace ID/Request ID 命中候选被丢弃的缩进缺陷；相似工单查询结果按工单+数量+配置指纹缓存到 Redis（TTL 5 分钟），向量刷新与案例状态变更后主动失效，Redis 不可用自动降级直查。详见：[相似召回修复与结果缓存](2026-09-03-ticket-similarity-signal-fix-and-result-cache.md)。

## 2026-09-02
- 工单详情展示组件统一复用，独立详情页改为纯只读：相似工单面板与描述/翻译块抽取为共享组件（写操作通过 allowBindIssue/allowTranslate/readOnly 显式控制）；独立详情页移除问题实例关联、案例确认、追问、评论提交等写入口，定位为只读查看页；列表详情弹窗能力不变。详见：[详情组件复用与只读化](2026-09-02-ticket-detail-shared-components-readonly.md)。
- 独立工单详情页轻量加载提速：打开页面改用轻量概览接口，不再串行加载消息、全部快照和相似工单；相似工单拆为独立查询并在首次进入"相似工单"标签时懒加载，相似检索不再阻塞首屏；快速切换工单时旧响应自动丢弃。详见：[独立详情页轻量加载](2026-09-02-ticket-standalone-detail-light-load.md)。
- 问题实例绑定工单操作列新增外部地址按钮：点击在新标签页打开工单的外部系统详情链接（有链接才显示），链接解析与工单列表/详情页一致；绑定工单列表后端补同步摘要装饰支持链接兜底。详见：[问题实例绑定工单外部地址按钮](2026-09-02-issue-bound-ticket-external-link.md)。
- 工单导出新增 URL 列：工单列表导出和问题实例关联工单导出的导出列勾选新增"URL"选项，导出工单详情链接（取工单链接字段并按同步摘要兜底，无链接为空）；URL 仅用于导出，不在表格列设置中展示。详见：[工单导出新增 URL 列](2026-09-02-ticket-export-url-column.md)。
- 可观测上报迁移至 Agent 侧：实测测试服务端与生产可观测平台网络隔离导致服务端上报超时，任务级 span 改由执行 Agent 直连平台上报（六个终态出口全覆盖，INPUT 为最终渲染提示词）；服务端只下发配置不再出站；OTEL 环境注入分层（主开关=基础配置，CLI 开关=CLI 专属+TRACEPARENT）。详见：[可观测上报迁移至 Agent 侧](2026-09-02-ai-provider-observability-agent-reporting.md)。
- AI Provider 可观测上报（OTLP）：Provider 新增可观测配置（端点/鉴权/密钥加密存储），工单 AI 分析任务级调用（完整输入/输出/Token/耗时/错误）上报可观测平台；可选开启本机 Codex / Claude Code CLI 原生遥测，Claude 经 TRACEPARENT 挂接任务链路，Codex 经 session.id 关联；上报为旁路能力不影响任务执行。详见：[AI Provider 可观测上报](2026-09-02-ai-provider-observability.md)。
- AI分析任务取消、提交结果类型标识与并发锁标识：新增协作式取消接口与任务历史"取消"按钮（Agent Worker 前后检查点感知，迟到结果不覆盖取消态，已消耗 token 照实入审计）；提交/重试响应新增 outcome 字段区分"新建/重试/关联执行中任务/复用历史结果"并按类型提示；Agent 锁冲突返回携带原任务 ID 供定位。详见：[AI分析任务取消与提交结果类型](2026-09-02-ticket-ai-cancel-and-outcome.md)。
- AI分析并发防重、重试独立审计与Agent锁心跳续租：并发提交相同参数由数据库级活跃锁拦截（不再白耗 token）；重试每次新建独立审计记录，原记录不可变，历次尝试的 token 与失败原因可追溯；复用历史结果写入轻量复用事件（不计 token）；Agent 工作区锁改心跳续租，消除长任务双 Worker 并发写风险；执行入口状态白名单防取消任务误执行。详见：[AI分析并发防重与审计尝试](2026-09-02-ticket-ai-concurrency-guard-and-audit-attempts.md)。
- AI分析断链恢复与Token真实消耗记录：服务重启期间 Agent 已完成的任务自动恢复写回（Agent 本地待补交清单 + 服务端迟到响应入缓存 + 启动恢复检测），不再一律标记"服务重启中断"；失败/超时/缓存命中路径尽力提取真实 token 消耗计入审计，不再显示空值；成功写回创建者归属提交人；Agent 新增"断线重连"开关（高频窗口用尽后低频永久重连）。详见：[AI分析断链恢复与Token真实消耗记录](2026-09-02-ticket-ai-reconnect-recovery-and-token-usage.md)。

## 2026-09-01
- 日志拉取列表操作按钮改为常显：工单详情页的重新拉取按钮、管理页的资源曲线和重新拉取按钮不再依赖行悬浮；管理页操作列扩宽至 270px，避免右侧操作按钮被截断或溢出。详见：[日志拉取记录管理页操作列](2026-09-01-ticket-log-pull-action-column.md)、[工单详情日志拉取 Tab 操作列](2026-09-01-ticket-detail-log-pull-action-column.md)。
- 日志内存分析全面升级：扫描引擎复用 rg 搜索管道（保留降级与保护），数据点携带行号/epoch 并增加解析统计；弹窗内容区可滚动、内存面板可最小化、点日志行自动最小化；图表与日志双向联动（点曲线跳日志行、点日志行画标记线）；日志拉取记录管理页新增"曲线"独立入口（曲线+数据点列表，点击跳日志）。详见：[内存分析升级与双向联动](2026-09-01-ticket-log-resource-curve-linkage.md)。同日追加图表-日志分栏布局（宽屏左右/窄屏上下，拖拽调比例，联动不再折叠图表）。

- 日志查看器内存分析体验修复：解析完成后进度条定格 100% 并显示成功图标与总耗时提示（约 1.5 秒后切换图表）；扫描性能优化新增 `Process cpu` 字节锚点预过滤，跳过无关行的解码与正则匹配。详见：[完成态图标与扫描性能优化](2026-09-01-ticket-log-viewer-memory-progress-and-scan-perf.md)。

## 2026-08-31
- 工单AI分析结果未转义引号修复。详见：[工单AI分析结果未转义引号修复](2026-08-31-ticket-ai-analysis-unescaped-quote-fix.md)。

- 新增轻量AI测试工作台：支持选择工单、Provider/模型和提示词（可临时编辑），对信息提取、分类统计、翻译、标题总结、知识提炼五类任务试运行；展示模型原始输出、归一化结果、机台校验告警、Token 用量和耗时，不回写工单数据。详见：[轻量AI测试工作台](../ticket_ai_test.md)、[更新说明](2026-08-31-ticket-ai-test-workbench.md)。
- 修复相似工单向量刷新报"Column 'quality_status' cannot be null"的问题：向量刷新构造记录时未显式赋值非空列质量状态，导致已有向量的刷新（详情页相似工单、消息面板、案例索引、向量重建等）全部失败；现已在构造处显式赋值并新增回归用例，存量数据无需修复，建议执行一次全量向量重建统一到新文本方案。详见：[相似工单向量刷新quality_status非空约束报错修复](2026-08-31-ticket-similarity-quality-status-fix.md)。
- 修复工单AI提取参数回填日志拉取提示快照：延后处理阶段AI提取出的门店、POS/SCO和日志日期现在会同步写入 `log_pull_hints`，详情页手动拉日志弹窗能正确回填日期和机台（INC00001904725场景）。手动拉取过的参数继续通过最新拉取记录回显，用户实际操作优先。详见：[工单AI提取参数回填日志拉取提示快照修复](2026-08-31-ticket-ai-extract-hints-backfill.md)。
- 修复工单AI参数提取机台编号覆盖逻辑：模型正确提取的POS/SCO编号不再被原文正则第一个匹配无条件覆盖（INC00001899231中模型返回24被POS#05覆盖为5导致错误拉取日志）；归一化改为模型结果优先，原文候选仅在模型值无效、模型遗漏或原文唯一候选冲突时兜底纠正，多候选冲突时保留模型值并告警。详见：[工单AI参数提取机台编号覆盖逻辑修复](2026-08-31-ticket-ai-extract-machine-no-override-fix.md)。
## 2026-08-30

- 修复工单概览"最新AI结论"卡片摘要、根因、解决方案恒为空的问题（任务摘要序列化键名不匹配）。详见：[工单概览AI结论显示为空修复](2026-08-30-ticket-ai-summary-conclusion-fix.md)。
- 工单详情 Tab 职责收敛：将「协同/AI」更名为「AI分析」，隐藏角色、类型和发起AI开关，保留版本、Agent、Provider、模型及附件 JSON 配置并改为紧凑配置区；追问仍自动触发 AI，快照、知识库、任务历史统一为结果操作区。评论 Tab 保持普通评论且不触发 AI，仅优化编辑器、消息块和提交反馈。详见：[工单详情 AI分析与评论区布局优化](2026-08-30-ticket-detail-ai-followup-layout.md)。

## 2026-08-29
- 日志拉取门店配置支持环境隔离。详见：[日志拉取门店配置支持环境隔离](2026-08-29-log-pull-store-config-environment.md)。

- 协同/AI 标签页简化：移除独立“发起AI分析”按钮（提交消息即自动发起分析），任务历史按钮移入表单首行，版本/Agent、Provider/模型同行排列，附件 JSON 默认收起；消息流只展示 AI 分析相关消息，AI 结果 JSON 改为“详情”弹窗查看。详见：[协同/AI 标签页简化调整](2026-08-29-collab-tab-simplify.md)。
- 问题实例详情页绑定工单列表的状态列、独立工单详情页顶部状态由显示状态编码改为显示状态名称（含自定义工作流状态名），标签颜色与工单列表页一致。详见：[工单状态展示为状态名称](2026-08-29-ticket-status-name-display.md)。
- 独立工单详情页顶部新增「关联问题实例」按钮，支持在详情页内搜索并归因到指定问题实例，已归属时支持换绑（需二次确认）。详见：[独立工单详情页支持关联问题实例](2026-08-29-ticket-detail-issue-bind.md)。
- 工单详情弹窗概览 tab 相似工单由展示 3 条调整为 5 条；协同/AI tab 移除相似工单卡片，候选查看与归因操作统一收敛到概览 tab。详见：[工单详情页相似工单展示调整](2026-08-29-ticket-detail-similar-ticket-display.md)。
## 2026-08-28
- 工单AI分析结果校验修复。详见：[工单AI分析结果校验修复](2026-08-28-ticket-ai-analysis-schema-validate-fix.md)。

- 日志拉取管理列表的「关联工单」列支持点击跳转工单详情，新标签页打开；无关联工单的记录保持原展示。详见：[日志拉取记录支持跳转工单详情](2026-08-28-ticket-log-pull-ticket-link.md)。
- 修复日志查看弹窗关闭后再次打开重复发起下载的问题；详情页和日志拉取记录管理页复用同一记录的准备任务，并在列表恢复环形下载进度。详见：[工单日志查看准备进度复用](2026-08-28-ticket-log-viewer-prepare-progress.md)。
## 2026-08-27
- 工单导出功能。详见：[工单导出功能](2026-08-27-ticket-export.md)。

- 工单链路内存泄漏治理：修复 Agent 分片注册表泄漏，日志拉取与 AI 分析大字段改为延迟加载和超长裁剪，部署层注入 `MALLOC_ARENA_MAX=2` 缓解堆碎片；接口契约不变。详见：[工单链路内存泄漏治理](2026-08-27-ticket-memory-leak-fixes.md)。
- 工单 AI 历史、工单概览和 AI 执行审计新增 Token 用量展示，支持查看输入 Token、输出 Token、总 Token，以及单工单维度的累计汇总。详见：[工单 AI Token 用量记录与展示](2026-08-27-ticket-ai-token-usage.md)。
## 2026-08-26

- 补充工单 AI 分析 Worker 提示词约束，明确禁止用 shell/PowerShell heredoc 自行写结果文件，要求直接输出最终 JSON，降低 Windows 下 `<<`/heredoc 语法误触发概率。
- 修复工单 AI 分析通过本机 Agent 网关回收结果时，服务端对 `HandleResponse` 误用 `model_validate_json` 导致任务被错误标记为失败，页面只看到 `Cannot check isinstance when validating from json`；现在改为先解析传输 JSON，再按 Python 对象校验，并保留 Agent 返回的真实失败信息。（详细修复记录已归档）。
- 修复工单 AI 分析在 Agent 无活动任务时仍被历史陈旧队列头阻塞的问题；服务端现在会按排队租约、终态和总超时自动清理失效队列头，并减少排队阶段的大请求内存占用。详见：[工单 AI Agent 队列陈旧请求自动恢复](2026-08-26-ticket-ai-agent-queue-stale-recovery.md)。
- 修复工单自动拉日志在相同拉取参数已成功时仍重复提交的问题；自动化现在会直接复用已有成功日志记录。
- 修复只开启自动 AI 或命中历史成功日志时，未重新拉日志也无法继续自动分析的问题；系统会复用最近成功日志继续版本回填和自动 AI。
- 任务日志新增 `TID / trace_id` 持久化与查询展示，支持按同一次链路排查完整日志。详见：[工单自动日志去重与任务 TID](2026-08-26-ticket-log-pull-dedupe-and-job-tid.md)。

## 2026-08-25

- 修复生产环境自动 AI 通过本机 Agent 网关时错误拼接 `/prod-api` 代理前缀导致 404；内部直连改用 `/qtr/agent/ai-analysis/send/{agent_code}`，详见：[自动 AI 内部网关 404 修复](2026-08-25-ticket-ai-agent-gateway-root-path.md)。
- 修复工单 AI 分析结果回写失败后任务长期停留在“执行中”的问题；超长建议负责人字段按快照列长度安全截断，并在异常时先回滚事务再写入失败终态。
- 新增工单 AI Agent 并发配置 `Agent 并发数`，自动 AI 通过 FastAPI 内部网关跨进程派发，超过上限的请求进入 Redis 队列等待。
- 修复工单 AI 分析选择 Claude Code/Codex Provider 后仍使用旧 `workerEnv` 或任务工作区配置的问题，Provider 核心连接配置现在会覆盖旧值。详见：[工单 AI 分析 Provider 下发修复](2026-08-25-ticket-ai-provider-override.md)。

## 2026-08-17
- 修复工单 AI 历史任务恢复导致服务启动失败。详见：[修复工单 AI 历史任务恢复导致服务启动失败](2026-08-17-ticket-ai-startup-recovery.md)。

## 2026-08-14
- 新增工单模块映射与修复脚本。详见：[新增工单模块映射与修复脚本](2026-08-14-ticket-module-mapping-script.md)。

## 2026-08-13
- 日志拉取配置合并与并发数生效。详见：[日志拉取配置合并与并发数生效](2026-08-13-log-pull-config-merge.md)。

## 2026-08-11
- 日志拉取轮询改后台任务查询 + 停止功能落地。详见：[日志拉取轮询改后台任务查询 + 停止功能落地](2026-08-11-log-pull-background-scan.md)。
- 日志拉取停止功能与并发配置。详见：[日志拉取停止功能与并发配置](2026-08-11-log-pull-stop.md)。

## 2026-08 月（8 天，23 项变更）

### 自动日志门店编码映射修复
- 修复外部同步自动拉日志时将 SAP 门店编码直接作为日志接口 `storeId`，导致门店校验失败、未创建日志拉取记录的问题。
- 自动日志优先使用按商家门店配置映射后的 `org_no`，并保留 `sourceStoreCode` 原始值；参数校验跳过时增加明确告警日志。
- 详见：[自动日志门店编码映射修复](2026-08-25-ticket-log-pull-store-mapping.md)。

### 内存增长监控接入
- 新增 API、Celery Worker、Celery Beat 的进程和 cgroup 内存趋势指标。
- 新增 Celery、用例执行、工单日志拉取、工单 AI 分析的任务前后内存快照和结构化日志。
- Prometheus/VictoriaMetrics 使用低基数标签，具体任务 ID 通过日志关联；补充运维说明和诊断测试。
- 详见：[内存增长监控接入](2026-08-25-memory-growth-monitoring.md)。

### 工单详情页翻译内容显示修复
- 修复工单详情页翻译区域有时显示"原文 + 【AI翻译】标记 + 译文"拼接内容的问题。
- 后端 `ai_translation` 字段去掉了危险的 `translated_description` fallback，确保只存储纯译文。
- 前端两个详情组件的 `detailAiTranslation` 增加防御性 `【AI翻译】` 标记剥离逻辑；`TicketDetailView.vue` 的 `detailOriginalDescription` 补齐分割处理。
- 详见：[工单详情页翻译内容显示修复](2026-08-24-ticket-translation-display-fix.md)。

### 问题实例详情查询回归修复
- 恢复问题实例按 `issue_id` 查询绑定工单的 DAO 方法，修复详情、编辑和绑定区域报 `TicketIssueDao has no attribute list_tickets_by_issue_id` 的问题。
- 详见：[问题实例详情查询回归修复](2026-08-21-ticket-issue-dao-regression.md)。

### 问题实例新增可选字段校验修复
- 修复问题实例新增时未选择负责人，空字符串 `ownerId` 触发整数参数校验错误的问题。
- 后端归一化可选整数空值，前端提交前过滤空的可选字段。
- 详见：[问题实例新增可选字段校验修复](2026-08-21-ticket-issue-create-optional-fields.md)。

### 工单问题实例关联增强
- 问题实例绑定工单改为按业务工单号/标题搜索，首张工单不再展示内部 ID。
- 工单详情新增直接关联或更换已有问题实例，工单列表新增当前页多选批量关联问题。
- 批量归因默认不覆盖已有问题归属，服务端全量校验并在事务中更新；问题详情绑定工单展示四类版本信息。
- 详见：[工单问题实例关联增强](2026-08-21-ticket-issue-association.md)。

### 工单模块通用提示词
- 新增 HRM「模块通用提示词」管理入口，按 `module_code` 跨项目复用 AI 分析说明，同时保留各项目模块的专属说明。
- 工单详情和分析任务按项目默认、模块通用、项目模块的顺序展示和组装提示词层；历史任务继续使用原始快照。
- 详见：[工单模块通用提示词](2026-08-23-module-common-prompt.md)。

### 工单日志查看器横向滚动修复
- 修复日志上下文关闭换行时无法左右查看较长日志内容的问题。
- 关闭换行时保留单行布局并支持横向滚动，开启换行时按可视区域折行；超长行仍可通过独立阅读区查看完整内容。
- 详见：[工单日志查看器横向滚动修复](2026-08-21-ticket-log-viewer-horizontal-scroll-fix.md)。

### 工单日志拉取门店回填修复
- 修复工单详情轻量概览响应过滤 `extraData` 导致日志拉取弹窗无法回填商家、门店和 POS 的问题。
- 兼容历史 `external_field_mapping.ticketStore` 原始门店值；命中门店配置时按 `org_no` 提交并展示名称、`org_no`、`sap_org_no`，未命中则保留原值。
- 详见：[工单日志拉取门店回填修复](2026-08-21-ticket-log-pull-store-prefill.md)。

### 工单列表提交时间与性能索引调整
- 工单列表和详情的提交时间展示、筛选和排序统一使用主表 `submit_time`，不再以同步 JSON 时间或本地创建时间回退。
- ORM 同步声明模块业务码列表索引，以及按工单查询最新日志拉取/AI 分析状态的复合索引；生产物理索引需由运维手工创建。
- 详见：[工单列表提交时间与性能索引调整](2026-08-21-ticket-list-submit-time-performance.md)。

### 工单模块 Controller 异步阻塞修复
- 修复工单模块 6 个 Controller 文件中共 64 个 `async def` 接口在事件循环中直接执行同步 DB 操作导致阻塞的问题。
- 统一使用 `run_in_threadpool` 将同步 Service 调用包装到线程池执行，避免阻塞 FastAPI 主事件循环。
- 修复 `extract_ticket_knowledge` 接口在 async 函数中直接调用 `query_db.commit()`/`rollback()` 的错误。
- 仅改动 Controller 层，不涉及 Service/DAO 层，不影响接口契约和行为语义。

### 工单日志搜索内存优化
- 每次 rg 搜索完成后对搜索文件调用 `posix_fadvise(POSIX_FADV_DONTNEED)` 释放 OS 页缓存，避免多次搜索不同工单日志后内存持续增长。
- 移除 rg 搜索路径中 Python 侧的 `_match_keywords` 二次校验和 `_truncate_search_content` 冗余截断，rg 管道链已确保输出正确性。
- 优化 `_run_rg_pipeline` 子进程/线程清理：显式关闭 stdout 管道、join 超时从 200ms 延长至 3s、增加双重关闭异常保护。
- 文件编码检测优先从 `.lineidx` 索引读取缓存值，减少 `charset_normalizer` 实时探测。

### 修复 Codex Worker 使用旧 bearer token 导致的误报鉴权失败
- 修复工单 AI 分析 Agent 复制本机 Codex 配置后，仍沿用 `config.toml` 中旧的 `experimental_bearer_token`，导致 Provider API Key 实际可用但 Worker 请求 `/responses` 返回 `401 Unauthorized`。
- Provider 下发时现在同步覆盖任务级 `config.toml` 的 bearer token，并让鉴权诊断按 Codex CLI 实际优先级读取该配置，避免把 `auth.json` 的有效密钥误判为实际请求密钥。
- 补充 AI Provider 管理说明与故障排查指引。

### 工单模块映射修复脚本
- 新增一次性数据修复脚本 `server/scripts/sync_ticket_module_mapping.py`：按「工单同步配置」的 `moduleMappings` 将 `ticket.module_name`（现有模块名）与模块映射配置匹配，解析出正确模块后更新 `ticket.module_id`/`module_code`，不改 `module_name`。
- 工单有 `project_id` 时按 `(project_id + module_code)` 等组合在 `hrm_module` 内解析避免跨项目同 code 串模块；无项目时按全局唯一条件解析。脚本先预览确认后再执行，支持 `limit` 参数小范围验证。

### 日志拉取配置合并与并发数生效
- 「工单同步配置 → 外部接口」Tab 更名为「日志拉取配置」，统一收纳日志拉取三类配置：拉日志默认值、存储与资源限制、外部接口环境分组。
- 原「公共配置」页的「拉日志默认值」卡片与「日志拉取后处理」卡片迁移到新 Tab；「存储与资源限制」新增页面承载此前无入口的轮询/下载/入库/搜索护栏配置。
- 最大并发数从同步配置的 `logPullDefaults.logPullConcurrency` 迁移到存储配置的 `maxWorkers`，并真正生效：保存后按新值重建日志拉取线程池（1~20），修复此前线程池硬编码为 2、前端配置无效的问题。

### 工单 AI 分析执行器可配置（Codex / Claude Code）
- AI Provider 新增 `preferredExecutor` 默认执行器字段；工单 AI 分析支持 `codex` 与 `claude_code` 两种执行器。
- 发起 AI 分析弹窗新增“执行器”下拉，选项按当前 Provider 的兼容执行器收敛，并按默认执行器回填，用户可覆盖。
- Claude Code 以 `claude -p --output-format json --json-schema` 非交互模式执行，采用 `plan` 只读权限与 `Read,Grep,Glob,Bash(rg *)` 工具白名单，结果从 stdout 的 `structured_output` 解析。
- Provider 选项接口在分析场景不再硬编码 `executor=codex`，后端按分析执行器集合过滤，仅支持 Claude Code 的 Provider 也能出现在候选中。

### 凭证绑定新增模式修复
- 修复统一凭证管理里从“编辑绑定”切换到“新增绑定”时，表单残留旧绑定主键导致后续保存误走更新的问题。
- 现在新增绑定会始终创建新记录，同一业务、同一投影类型可以继续保留多条绑定。

### 旧日志拉取记录重拉环境与凭证错误显式提示
- 历史工单日志拉取记录重新拉取时，如果原记录没有保存 environment，不再默认回退到第一个环境，而是直接返回“当前记录缺少环境信息，无法重新拉取”。
- 外部请求头解析时保留统一凭证解析失败的具体原因，并包装为“日志拉取外部接口凭证不可用：...”的明确错误，便于区分凭证过期、解绑和域名不匹配等问题。
- 日志拉取配置页仍可一次性查看全部环境，不影响现有配置展示。
### 日志查看器体验优化
- 搜索结果列表迁移至虚拟表格，缓解大数据量滚动卡顿；新增列宽拖拽、时间排序箭头、多关键字轮换高亮。
- 关键字上限提升至 20 个（每词 200 字符），日志内容列单行省略避免行高变化。
- 修复列宽拖拽手柄表头撑高、按住拖拽事件丢失及搜索区全屏 Esc 还原逻辑。

### 凭证刷新与脱敏
- HTTP 刷新凭证支持 Cookie/Header 敏感脱敏日志、高级变量 `${secret.headerValue}`、变量插入按钮和保存前校验。
- 修复 Cookie Header 中 `${secret.cookie}` 未替换及结构化 cookies 写回矛盾；新增"刷新失败→自动登录→再刷新"兜底链路和对应配置入口。

### 工单日志查看器超长行展开优化
- 日志上下文区对单行内容继续保留截断展示，但”展开完整内容”后改为当前行下方的独立阅读块，不再挤在原始行内，避免展开后仍然字号太小、内容难以看清。
- 展开块增加更大的内边距、加粗标题、独立滚动和更大的正文行高，提升超长日志行的可读性。
- 展开块新增**全宽**按钮（撑满上下文面板宽度）、**全屏**按钮（固定全屏阅读）和**复制**按钮，支持一键复制完整内容到剪贴板。
- 用户说明同步补充超长行展开的使用方式，避免误以为展开后只是原地放大一小段文本。

## 2026-07 月（28 天，122 项变更）

### 同步自动化与多维表格
- 配置统一迁移至 `ticket.sync.automation`，整合轻量 AI、自动化关注范围、必填字段模型、必填校验和外部映射归类策略。
- 多维表格主动拉取补齐分页循环修复、`page_token` 熔断、富文本换行保留、人员 @ 解析、嵌套时间过滤、JSON 字段文档化预览、优先/责任兜底、强制同步翻译和 Celery 用户上下文。

### 轻量 AI 重构与 Provider 升级
- AI Provider 重构为平台/协议/用途/执行器/默认模型五维模型；密钥二次验证、远端模型目录、用途过滤和强校验。
- 工单翻译、标题总结、分类、参数提取、知识提炼统一到同步配置页，AI 配置中心只保留 AI 分析 Worker。
- Provider 下拉按用途/执行器过滤，执行前强校验；Codex Worker 失败脱敏诊断包含 API Key 长度/SHA-256 和轻量鉴权探测。

### 工单统计与分类
- 新增细分问题固定枚举、趋势统计图/表、提交时间口径、是否真实问题统计、根因/解决方式/关闭结果枚举配置。
- 分类 AI 提示词与 Provider 抽离到系统管理，同步页只选编码；状态变更触发分类支持防重复和强制覆盖。

### 日志查看与分析
- 搜索结果恢复 CSS Highlight API 高亮，避免 DOM 重建卡顿；文件范围下拉保持后端完整列表。
- 先全局搜索再按文件收敛、换行开关、选中文本同内容高亮及上一段/下一段切换。
- AI 分析日志缓存复用、手动选择分析来源、Agent 诊断失败鉴权。

### 版本中心与项目治理
- 新增项目版本中心：版本注册、待确认候选、版本管理页、发布历史、AI 仓库映射关联版本。
- 发生版本统一、影响版本列、协同版本默认值、版本权限修复、版本治理配置迁移。

### 前端交互与配置
- 工单列表补齐多选筛选、表头排序、处理状态列、用户列配置/统计块显示配置及下拉菜单联动隐藏。
- 详情弹窗组件化拆分、折叠/展开描述翻译、编辑保存非阻塞化、标签文本回填和模块名称回填修复。

### 通知与消息
- 群消息模板 @ 变量 `${report_at}`/`${assignee_at}` 等和当前处理人兜底逻辑。
- 催办任务覆盖飞书参数，修复全员分支未返回和单邮箱字符串兼容。

### 内存与资源
- 查询结果内存水位优化、内存更新调用降至单次、资源守卫及时释放 EventSource。

## 2026-06 月（13 天，118 项变更）

### 多维表格拉取与推送
- 飞书多维表格主动拉取从外部推单链路独立为定时任务配置页，支持字段映射、记录 URL、同步链接复制。
- 字段映射预览元数据、嵌套人员对象提取、富文本片段 @ 映射、排查过程评论同步幂等。
- 推送侧补齐邮箱幂等、拉取侧优先/责任兜底、必填字段模型化、分页循环修复、强制同步翻译。

### AI 分类与相似度
- AI 分类统计并入同步配置：外部/远端/手动三种入库触发、状态变更触发、comment 纳入防重、结构化回填。
- 相似度检索配置化 Provider：Qdrant + OpenAI Embedding、场景触发、历史向量重建。

### 日志拉取
- 下载来源语义修复（source=auto/service/original）、非阻塞代理下载、商家/门店/POSID 列。
- 日志切割显式开关、保存方式交互优化、日志拉取通知配置与推送。

### Git Worktree 与 AI Agent
- Agent 代码分析按仓库分支创建固定 worktree，复用已有目录、分支校验和本地 Git 凭据。

### 用户配置与展示
- 列设置/统计块用户级保存、模块多选筛选、模块代码过滤、处理状态列、评论延期加载。

### 通知与群消息
- 消息 @ 变量模板、必填字段配置、中文乱码修复。

