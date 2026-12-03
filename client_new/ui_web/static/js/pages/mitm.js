/** mitmproxy 页面：启停控制、流量表、详情、断点放行、证书、设置。 */
import { detectSyntaxLang, buildSegments } from "../lib/syntax.js";
const { Bus, call, el, $, clear, toast, openModal, textInput, checkbox, select, copyText, kvTable } = window.QTR;

const FLOW_LIMIT_DEFAULT = 500;
// helper 内存原始 flow 保留条数上限默认值（mock_handle.py LIVE_FLOW_MAX_COUNT）：
// 已配置化（live_flow_max_count/live_flow_max_bytes_mb），实际值经 getLiveFlowMaxCount()
// 从配置动态取（列表钳制、重放按钮显隐、流量记录上限钳制三处联动）
const LIVE_FLOW_MAX_COUNT_DEFAULT = 200;
/** 当前配置的内存保留条数上限（配置未加载时用默认值） */
function getLiveFlowMaxCount() {
  const n = Number(session.config?.live_flow_max_count || 0);
  return n > 0 ? n : LIVE_FLOW_MAX_COUNT_DEFAULT;
}

// 新建脚本的初始模板：演示 mitmproxy addon 基本结构（慢请求日志 + 条件加头），
// 保存后可直接启用运行，再按需修改
const SCRIPT_TEMPLATE = `"""mitmproxy 自定义脚本模板：慢请求日志 + 条件注入响应头。

脚本文件变更自动重载，无需重启代理；钩子内异常会被隔离，不影响代理转发。
"""
import time

from mitmproxy import ctx, http


class DebugHelper:
    def load(self, loader):
        loader.add_option(
            "slow_ms", int, 2000,
            "超过该毫秒数的请求在日志中标记为慢请求",
        )

    def request(self, flow: http.HTTPFlow):
        # metadata 会随 flow 保留到响应阶段，用于计时
        flow.metadata["start_ts"] = time.time()

    def response(self, flow: http.HTTPFlow):
        # 1) 慢请求日志：ctx.log 输出进入客户端日志链路
        start = flow.metadata.get("start_ts")
        if start and (time.time() - start) * 1000 > ctx.options.slow_ms:
            ctx.log.warn(
                f"[慢请求] {flow.request.method} {flow.request.url} "
                f"耗时 {time.time() - start:.2f}s"
            )
        # 2) 演示：给登录接口的响应加排查头（按需修改条件）
        if flow.request.path.startswith("/api/login"):
            flow.response.headers["X-Debug-Node"] = "mitm"

    def done(self):
        ctx.log.info("debug_helper 已卸载")


addons = [DebugHelper()]
`;

// Body 语法着色的规模上限：展示文本超过该字符数时放弃着色（分段渲染易卡顿），仅保留搜索
const SYNTAX_MAX_CHARS = 200000;
// 行内搜索高亮的命中数上限：超过则只显示命中计数、不做逐处 mark（数千个 mark 节点会卡顿）
const MATCH_RENDER_LIMIT = 2000;

// ===== 模块级会话（跨页面切换保持，对齐 logs 页的 session 模式）=====
// 切到其他页面再切回来时流量列表与选中项不丢失；切换期间后端推送的流量
// 仍会累计到 flows（订阅常驻），不会出现"切页期间数据看不到"的空窗。
const session = {
  flows: [],          // FlowItem 字典数组
  selectedId: null,   // 选中流量的 id（存 id 而非对象引用，避免 flow_update 后引用过期）
  filter: "",         // URL 过滤关键字
  showDetail: true,   // 详情区显隐
  config: null,       // 最近一次 get_state / save_config 返回的配置
  breakpointPattern: "", // 断点关键字输入框的本地草稿（未保存前切页不丢）；实际生效值以 config.breakpoint_pattern 为准
  collapsedCards: {}, // 详情区分区卡片折叠状态记忆（卡片 key → 是否折叠；未记录的 key 使用卡片默认值）
  searchKeywords: {}, // Body 卡搜索关键字记忆（"request"|"response" → 关键字；放大弹窗与主界面共用）
  liveRefresh: true,  // 实时刷新开关：true=新流量即时上屏；false=只入内存，顶栏累计待显示数
  autoScroll: true,   // 自动滚动开关：true=列表跟随最新流量滚到底部；false=保持当前查看位置
  bodyWrap: {},       // Body 换行开关记忆（"request"|"response"|"zoom" → 是否换行；默认不换行）
};

// 当前页面实例的渲染函数引用（页面挂载期间有效，供常驻订阅刷新显示）。
// 必须放模块级：常驻订阅只绑一次，回调永远走这里，页面销毁时置空跳过渲染。
const renderRef = { renderFlows: null, renderDetail: null };

// 渲染节流：高频抓包时每条流量事件都整表重建一次会让列表在一秒内重建几十次，
// 拖慢界面且使用户点击的行在 mousedown 与 click 之间被替换（点击失效）。
// 事件先入 dirty 标记，用 requestAnimationFrame 合并到下一帧只刷一次；
// 页面未挂载时仅标记不渲染（切回时 mount 处会主动刷一次）。
const flowRenderState = { dirty: false, frame: 0 };

// 实时刷新开关关闭期间的待显示计数：新流量只入 session.flows 不渲染，
// 恢复（勾选开关/点击计数 chip）时一次性刷新，期间累计的数量在此展示。
const liveState = { pendingCount: 0 };

// 详情渲染调度状态（模块级）：scheduleDetailRender 被常驻 Bus 订阅引用，
// 状态放页面内会因 let 暂时性死区在事件早到时报 ReferenceError。
const detailScheduleState = { frame: 0 };
const detailLightState = { pending: false };

/** 请求一次列表重绘：同一帧内的多次事件合并为一次 renderFlows */
function scheduleFlowRender() {
  flowRenderState.dirty = true;
  if (flowRenderState.frame) return;
  flowRenderState.frame = requestAnimationFrame(() => {
    flowRenderState.frame = 0;
    if (!flowRenderState.dirty) return;
    flowRenderState.dirty = false;
    renderRef.renderFlows?.();
  });
}

// 流量事件的常驻订阅：整个应用生命周期只绑一次（幂等）。
// 数据始终写入 session.flows（切页期间不丢流量），仅当页面处于挂载状态时刷新视图。
let persistentBound = false;
function bindPersistentBusOnce() {
  if (persistentBound) return;
  persistentBound = true;
  /** 单条流量入列表 + 触发节流渲染（new 与 update 共用） */
  const applyFlowItem = (item) => {
    const idx = session.flows.findIndex((f) => f.id === item.id);
    if (idx >= 0) {
      // 已存在的流量（update）：始终更新数据但不强制重绘——实时开关关闭时
      // 更新多为"响应到达"，列表行内容（状态/大小）会在恢复时一并刷新
      session.flows[idx] = item;
    } else {
      session.flows.push(item);
      // 列表条数钳制到配置值与内存上限（live_flow_max_count，可配置）的较小者：
      // 防止"页面有数据、内存已淘汰"的不可操作行（旧版本写入的超限值也在此兜底）
      const limit = Math.min(
        session.config?.flow_record_limit || FLOW_LIMIT_DEFAULT,
        getLiveFlowMaxCount(),
      );
      if (session.flows.length > limit) session.flows.splice(0, session.flows.length - limit);
    }
    if (session.liveRefresh) {
      scheduleFlowRender();
    } else if (idx < 0) {
      // 实时开关关闭：新流量不渲染，累计待显示数（详情区照常更新选中项）
      liveState.pendingCount += 1;
      renderRef.renderPendingCount?.();
    }
  };
  // 后端按 50ms 窗口批量推送（mitm_flow_batch，items 为事件数组）：
  // 每窗口一次 evaluate_js，避免高频抓包时 evaluate_js 洪流灌满 WebView2 UI
  // 线程任务队列、用户点击被延后丢失。批量事件中同一条流量按数组顺序覆盖。
  Bus.on("mitm_flow_batch", (p) => {
    const items = p.items || [];
    let selectedUpdated = false;
    for (const entry of items) {
      applyFlowItem(entry.item);
      if (entry.item.id === session.selectedId) selectedUpdated = true;
    }
    // 批内只要包含选中流量的更新就重绘一次详情（等价于原单条语义的合并）；
    // 走 rAF 调度 + 降载渲染（Body 纯文本），UI 线程不出现大渲染任务。
    // 经 renderRef 间接调用：常驻订阅（模块级）无法直接引用页面内函数
    if (selectedUpdated) renderRef.scheduleDetailRender?.(true);
  });
  // 兼容：旧后端/直连场景的单条事件仍可用
  Bus.on("mitm_flow_new", (p) => applyFlowItem(p.item));
  Bus.on("mitm_flow_update", (p) => {
    applyFlowItem(p.item);
    // 只有被更新的正是当前选中的那条流量时才重绘详情区（如选中请求刚拿到响应）；
    // 其他流量的更新只刷列表，避免抓包活跃时详情区被无关流量反复重建、滚动位置归零。
    if (p.item.id === session.selectedId) renderRef.scheduleDetailRender?.(true);
  });
}

export function mitmPage(mount) {
  let config = session.config;
  let state = "stopped";
  let webUrl = "";
  let flows = session.flows; // 页面内操作别名，实际数据保存在 session.flows
  let showDetail = session.showDetail;
  // 后端解析出的默认证书路径（证书路径留空时的实际生效值，用于设置弹窗占位提示）
  let defaultCertPath = "";

  /** 选中项实时按 session.selectedId 从 flows 解析，避免与 flow_update 产生双份状态 */
  function getSelected() {
    if (session.selectedId == null) return null;
    return session.flows.find((f) => f.id === session.selectedId) || null;
  }

  // ===== 工具栏 =====
  const stateChip = el("span", { class: "chip", text: "已停止" });
  const modeChip = el("span", { class: "chip", text: "模式: -" });
  const countChip = el("span", { class: "chip badge-flow-count", text: "记录 0 条" });
  // 实时刷新开关关闭期间的待显示计数：点击恢复实时刷新并一次性渲染积压流量
  const pendingChip = el("span", { class: "chip warn", text: "", style: "display:none", title: "实时刷新已暂停，点击加载这些新流量并恢复实时刷新" });
  const certLabel = el("span", { class: "muted small", text: "证书状态：-" });
  // href 留空占位，运行后由 syncState 填入真实地址；target=_blank 触发 pywebview
  // 的 on_new_window_request → 系统浏览器打开，避免当前窗口被导航覆盖无法返回
  const webUrlLabel = el("a", { class: "muted small mono", text: "", href: "#", target: "_blank", rel: "noopener", style: "display:none" });

  const btnStart = el("button", { class: "btn primary", text: "启动" });
  const btnStop = el("button", { class: "btn", text: "停止", disabled: true });
  const btnClear = el("button", { class: "btn", text: "清空", disabled: true });
  const btnReplayFile = el("button", {
    class: "btn", text: "从文件回放",
    title: "选择 mitmproxy 流量录制文件（.flows），把其中的 HTTP 请求重新发送给服务器；录制文件通过「设置 → 流量文件录制」生成",
  });
  const btnToggleDetail = el("button", { class: "btn", text: "隐藏详情", disabled: true });
  const btnOpenWeb = el("button", { class: "btn", text: "打开 Web 页面" });
  const btnSettings = el("button", { class: "btn", text: "设置" });
  const btnInstallCert = el("button", {
    class: "btn small",
    text: "安装当前用户证书",
    title: "导入当前用户根证书库、追加到被拦截程序的 certifi/cacert.pem，并导入本地计算机根证书库（会弹 UAC）；被拦截程序需先启动才能定位 certifi",
  });
  const filterInput = textInput(session.filter, { placeholder: "按 URL 过滤，~ 开头走表达式", style: "width:200px" });

  // ===== 实时刷新开关 =====
  // 高频抓包时暂停列表实时更新：新流量只入内存，顶栏显示"+N 待显示"，
  // 点击 chip 或重新勾选一次性渲染积压流量。看包分析时暂停后界面完全静止，
  // 点击 100% 可靠——Charles/Fiddler 暂停按钮的标准做法。
  const liveToggle = checkbox("实时刷新", session.liveRefresh !== false);
  liveToggle.title = "关闭后新流量只在后台记录，不再刷新列表（点击右侧「+N 待显示」恢复）；看包分析时建议关闭，避免高频刷新影响操作";
  liveToggle.addEventListener("change", () => {
    session.liveRefresh = liveToggle.querySelector("input").checked;
    if (session.liveRefresh) resumeLiveRefresh();
  });
  pendingChip.addEventListener("click", () => {
    liveToggle.querySelector("input").checked = true;
    session.liveRefresh = true;
    resumeLiveRefresh();
  });
  // 自动滚动开关：与实时刷新配套。勾选时列表跟随最新流量滚到底部；
  // 取消后保持用户当前查看位置（即使实时刷新仍在追加新行）。
  // 仅当视口原本就在底部时才跟随，用户主动向上翻看时不会被强行拽回底部。
  const autoScrollToggle = checkbox("自动滚动", session.autoScroll !== false);
  autoScrollToggle.title = "勾选后列表自动跟随最新流量滚动到底部；取消后保持当前查看位置，便于翻看历史流量";
  autoScrollToggle.addEventListener("change", () => {
    session.autoScroll = autoScrollToggle.querySelector("input").checked;
    if (session.autoScroll) scrollFlowsToBottom();
  });
  /** 把流量列表滚动到底部（自动滚动开启时使用） */
  function scrollFlowsToBottom() {
    flowTableWrap.scrollTop = flowTableWrap.scrollHeight;
  }
  /** 恢复实时刷新：一次性渲染积压流量并复位待显示计数 */
  function resumeLiveRefresh() {
    liveState.pendingCount = 0;
    renderRef.renderPendingCount?.();
    scheduleFlowRender();
  }
  /** 刷新待显示计数 chip 的文案与显隐（开关关闭且有待显示流量时显示） */
  function renderPendingCount() {
    const show = !session.liveRefresh && liveState.pendingCount > 0;
    pendingChip.style.display = show ? "" : "none";
    pendingChip.textContent = `+${liveState.pendingCount} 待显示`;
  }
  renderRef.renderPendingCount = renderPendingCount;

  // ===== 断点拦截快捷开关（从设置弹窗外移到工具栏，变更即存即生效）=====
  // 断点配置不在后端重启敏感字段中，保存后走 update 命令即时生效，无需重启代理。
  const breakpointToggle = checkbox("断点拦截", !!config?.breakpoint_enabled);
  const breakpointPatternInput = textInput(session.breakpointPattern || "", {
    placeholder: "断点接口关键字或过滤表达式，如 /pos/token",
    style: "width:200px",
  });
  breakpointPatternInput.title =
    "断点匹配规则（任一行命中即暂停）：\n" +
    "① 普通关键字：URL/路径子串匹配，逗号分隔多个，如 /pos/token,/hrm/user；\n" +
    "② 过滤表达式：以 ~ 开头的行，如 ~d api.example.com & ~m POST，支持 ~d 域名 / ~m 方法 / ~u 路径 / ~b 内容，可用 & | ! 组合";
  // 断点关闭时关键字输入框置灰但不清空内容（切回时恢复原值）
  const syncBreakpointInput = () => {
    breakpointPatternInput.disabled = !breakpointToggle.querySelector("input").checked;
  };

  // ===== 流量表 =====
  const flowTbody = el("tbody", {});
  const flowTable = el(
    "table", { class: "data mitm-flow-table" },
    // 固定布局列宽：时间/方法/状态/大小/耗时/断点按内容定宽，Host 固定比例，Path 列占满剩余空间（超长省略）
    el("colgroup", {},
      el("col", { class: "col-time" }), el("col", { class: "col-method" }),
      el("col", { class: "col-host" }), el("col", { class: "col-path" }),
      el("col", { class: "col-status" }), el("col", { class: "col-size" }),
      el("col", { class: "col-duration" }), el("col", { class: "col-breakpoint" })),
    el("thead", {}, el("tr", {},
      el("th", { text: "时间" }), el("th", { text: "方法" }), el("th", { text: "Host" }),
      el("th", { text: "Path" }), el("th", { text: "状态" }), el("th", { text: "大小" }),
      el("th", { text: "耗时" }), el("th", { text: "断点" }))));
  // 滚动容器单独持有引用：renderFlows 整表重建时需要先记录/后还原 scrollTop（防自动滚回顶部）
  const flowTableWrap = el("div", { class: "table-wrap flex-fill" }, flowTable);

  // ===== 详情区（对齐旧 PySide 版：总览/请求/响应 tab + 信息卡 + Headers/Body 分区卡片）=====
  const detailTabs = el("div", { class: "toolbar", style: "margin:0" });
  const detailBody = el("div", { class: "detail-body" });
  const btnPass = el("button", { class: "btn small primary", text: "继续放行", style: "display:none" });
  const btnEditPass = el("button", { class: "btn small", text: "编辑并放行", style: "display:none" });
  // 复制下拉按钮：收敛原有「复制请求/复制响应/复制 cURL」+ 新增 httpie/raw/raw_response，
  // 点击弹菜单选格式（与 pos.js 更多操作同模式——无 hover 下拉组件，弹窗最稳）
  const btnCopy = el("button", {
    class: "btn small", text: "复制 ▾",
    title: "复制当前流量的请求/响应，或导出为 cURL/HTTPie/原始报文等格式",
  });
  // 下拉菜单项定义：[显示名, 类型]；type=local 为前端拼接（请求/响应文本），export 为 helper 导出格式
  const COPY_MENU_ITEMS = [
    ["复制请求文本", "local:request"],
    ["复制响应文本", "local:response"],
    ["复制 cURL 命令", "export:curl"],
    ["复制 HTTPie 命令", "export:httpie"],
    ["复制原始请求报文", "export:raw_request"],
    ["复制原始响应报文", "export:raw_response"],
    ["复制完整报文(请求+响应)", "export:raw"],
  ];
  const btnSaveAsMock = el("button", {
    class: "btn small", text: "存为 Mock",
    title: "把该流量的真实响应沉淀为本地 Mock 规则（精确匹配同一路径），之后命中该路径的请求直接返回这份响应",
  });
  // Body 卡片的显示格式（json/text），按请求/响应分别记忆，流量刷新不重置
  const bodyFormat = { request: "text", response: "text" };
  // Body 编码选择器状态：手动选择的编码按 "flowId|stage" 记忆（流量刷新不丢），
  // 值为空表示跟随后端自动推断（默认）；仅文本 Body 提供切换
  const ENCODING_OPTIONS = [
    { value: "", label: "自动" },
    { value: "utf-8", label: "UTF-8" },
    { value: "gb18030", label: "GB18030/GBK" },
    { value: "big5", label: "Big5" },
    { value: "shift_jis", label: "Shift-JIS" },
    { value: "euc-kr", label: "EUC-KR" },
    { value: "latin-1", label: "Latin-1" },
  ];
  const manualEncodings = {};

  const flowListCol = el("div", { class: "col", style: "flex:3" },
    flowTableWrap);
  // 左右分栏拖拽手柄：列表列与详情列之间的竖向分割条（拖动调整两列宽度比例，持久化 localStorage）
  const splitGrip = el("div", { class: "split-grip", title: "拖动调整左右区域大小，双击恢复默认" });
  // 详情独立成列：隐藏详情时整列（含分割条）display:none，列表列自动占满剩余空间
  const detailCol = el("div", { class: "col", style: "flex:2" },
    el("div", { class: "toolbar", style: "margin:0" },
      detailTabs, btnPass, btnEditPass, btnCopy, btnSaveAsMock),
    detailBody);

  // ===== 左右分栏拖拽 =====
  // 分栏比例按 px 持久化（localStorage），拖动后重启客户端仍生效；双击恢复默认弹性布局
  const SPLIT_STORE_KEY = "qtr-mitm-split-width";
  /** 应用已保存的详情列宽度（无保存值时保持 CSS 默认弹性比例） */
  function applySavedSplitWidth() {
    try {
      const saved = Number(localStorage.getItem(SPLIT_STORE_KEY));
      if (saved > 0) {
        detailCol.style.flex = "none";
        detailCol.style.width = saved + "px";
      }
    } catch (e) { /* localStorage 不可用时忽略，保持默认布局 */ }
  }
  applySavedSplitWidth();
  splitGrip.addEventListener("mousedown", (e) => {
    e.preventDefault();
    splitGrip.classList.add("dragging");
    const startX = e.clientX;
    const startW = detailCol.getBoundingClientRect().width;
    const onMove = (ev) => {
      // 详情列最小 260px，避免拖没；最大不超过容器一半再留列表最低可用宽度
      const container = splitGrip.parentElement;
      const maxW = container ? container.getBoundingClientRect().width - 300 : startW;
      detailCol.style.flex = "none";
      detailCol.style.width = Math.min(Math.max(260, Math.round(startW + startX - ev.clientX)), Math.max(320, maxW)) + "px";
    };
    const onUp = () => {
      splitGrip.classList.remove("dragging");
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      localStorage.setItem(SPLIT_STORE_KEY, String(Math.round(detailCol.getBoundingClientRect().width)));
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  });
  splitGrip.addEventListener("dblclick", () => {
    detailCol.style.flex = "";
    detailCol.style.width = "";
    localStorage.removeItem(SPLIT_STORE_KEY);
  });

  mount.append(
    el("div", { class: "toolbar" },
      el("span", { text: "mitmproxy", style: "font-weight:600;font-size:15px" }),
      stateChip, modeChip, countChip, pendingChip,
      el("div", { style: "flex:1" }),
      liveToggle, autoScrollToggle, breakpointToggle, breakpointPatternInput, filterInput,
      btnReplayFile, btnStart, btnStop, btnClear, btnToggleDetail, btnOpenWeb, btnSettings),
    el("div", { class: "toolbar" },
      certLabel, btnInstallCert, webUrlLabel),
    el("div", { class: "split-v flex-fill" }, flowListCol, splitGrip, detailCol)
  );
  flowTable.append(flowTbody);

  // 恢复跨页面保持的详情显隐状态（session.showDetail）；分割条随详情列一起隐藏
  if (!showDetail) {
    btnToggleDetail.textContent = "显示详情";
    detailCol.style.display = "none";
    splitGrip.style.display = "none";
  }

  // ===== 列宽拖拽调整 =====
  // Path 列保持弹性占满剩余空间，不设手柄；拖动其他列手柄时 Path 自动反向伸缩
  const RESIZE_COL_KEYS = ["time", "method", "host", "status", "size", "duration", "breakpoint"];
  const COL_WIDTH_STORE_KEY = "qtr-mitm-flow-col-widths";
  // Path 列在 colgroup / 表头中占下标 3，可拖拽列按下标 3 之后整体 +1 映射
  const colIndex = (i) => (i >= 3 ? i + 1 : i);
  // 必须在上方常量声明之后调用：setupColumnResize 内部引用 RESIZE_COL_KEYS / colIndex，
  // 若提前调用会因 const 暂时性死区抛 ReferenceError，导致页面后续初始化全部中断
  setupColumnResize();

  /** 读取用户手动调整过的列宽（localStorage 持久化，跨会话保留） */
  function loadColWidths() {
    try { return JSON.parse(localStorage.getItem(COL_WIDTH_STORE_KEY)) || {}; }
    catch (e) { return {}; }
  }

  /**
   * 给表头各列（除 Path 外）右缘安装拖拽手柄：
   * - 按住左右拖动调整该列宽度（固定布局下 Path 列自动吸收变化）
   * - 双击手柄恢复该列默认宽度
   * - 拖出的宽度持久化到 localStorage，重启客户端后仍生效
   */
  function setupColumnResize() {
    const cols = flowTable.querySelectorAll("colgroup col");
    const headCells = flowTable.tHead.rows[0].cells;
    const widths = loadColWidths();
    // 恢复已保存的列宽（覆盖 CSS 默认值；Path 列无对应 key，始终弹性）
    RESIZE_COL_KEYS.forEach((key, i) => {
      if (widths[key]) cols[colIndex(i)].style.width = widths[key] + "px";
    });
    RESIZE_COL_KEYS.forEach((key, i) => {
      const col = cols[colIndex(i)];
      const grip = el("span", { class: "col-grip", title: "拖动调整列宽，双击恢复默认" });
      // Path 列在 colgroup / 表头中的下标为 3，可拖拽列按下标映射跳过它
      headCells[colIndex(i)].append(grip);
      grip.addEventListener("mousedown", (e) => {
        // 阻止默认行为避免拖动时选中文本；不拦截 th 上其他交互（本表无排序）
        e.preventDefault();
        const startX = e.clientX;
        const startW = col.getBoundingClientRect().width;
        const onMove = (ev) => {
          // 最小 36px，防止把列拖没
          col.style.width = Math.max(36, Math.round(startW + ev.clientX - startX)) + "px";
        };
        const onUp = () => {
          document.removeEventListener("mousemove", onMove);
          document.removeEventListener("mouseup", onUp);
          widths[key] = Math.round(col.getBoundingClientRect().width);
          localStorage.setItem(COL_WIDTH_STORE_KEY, JSON.stringify(widths));
        };
        document.addEventListener("mousemove", onMove);
        document.addEventListener("mouseup", onUp);
      });
      grip.addEventListener("dblclick", () => {
        col.style.width = "";
        delete widths[key];
        localStorage.setItem(COL_WIDTH_STORE_KEY, JSON.stringify(widths));
      });
    });
  }

  let detailTab = "overview";
  // 上一次详情渲染的 key（"流量id|tab"）：仅当同一条流量在同一 tab 下重绘时才恢复滚动位置；
  // 切换选中行或切换 tab 时内容全新，应回到顶部。必须声明在首次 renderDetail() 调用之前
  // （let 无提升，放在调用后会因暂时性死区抛 ReferenceError 导致整页初始化中断）。
  let lastDetailKey = null;
  const TAB_LABELS = { overview: "总览", request: "请求", response: "响应" };
  ["overview", "request", "response"].forEach((tab) => {
    const btn = el("button", { class: "btn small", text: TAB_LABELS[tab] });
    btn.addEventListener("click", () => { detailTab = tab; renderDetail(); });
    btn.dataset.tab = tab;
    detailTabs.append(btn);
  });
  function markTab(tab) {
    for (const b of detailTabs.children) b.classList.toggle("primary", b.dataset.tab === tab);
  }

  // 注册渲染引用并绑定流量常驻订阅：常驻回调只经模块级 renderRef 刷新当前页面 DOM。
  // 必须放在 detailTab 声明之后：renderDetail 内部经 markTab 读取 detailTab（let 无提升，
  // 提前执行会因暂时性死区抛 ReferenceError 导致整页初始化中断）。
  // 空值统一显示 "-"（与旧版 InfoCard 行为一致）；须在初始渲染前声明（renderDetail 会用到）
  const dash = (v) => (v === null || v === undefined || v === "" ? "-" : v);
  renderRef.renderFlows = renderFlows;
  renderRef.renderDetail = renderDetail;
  renderRef.scheduleDetailRender = scheduleDetailRender;
  bindPersistentBusOnce();
  // 恢复显示历史流量与选中项详情（切页保留数据）
  renderFlows();
  renderDetail();

  // ===== 渲染 =====
  // FlowItem 过滤表达式编译（mitmproxy flowfilter 语法的 JS 子集）：
  // 支持 ~d 域名 / ~u URL(path+query) / ~m 方法 / ~c 状态码 / ~s 状态说明 前缀单元，
  // 以及 & | ! 与括号组合；& 优先级高于 |（与 mitmproxy 一致）。
  // 编译失败返回 null（调用方按不过滤处理），不因表达式写错中断列表渲染。
  function compileFlowFilter(expr) {
    try {
      const tokens = tokenizeFlowFilter(expr);
      let pos = 0;
      const peek = () => tokens[pos];
      const next = () => tokens[pos++];

      /** or 层：and（'|' and)* */
      function parseOr() {
        let left = parseAnd();
        while (peek() === "|") {
          next();
          const right = parseAnd();
          const prev = left;
          left = (f) => prev(f) || right(f);
        }
        return left;
      }

      /** and 层：factor（'&' factor)* */
      function parseAnd() {
        let left = parseFactor();
        while (peek() === "&") {
          next();
          const right = parseFactor();
          const prev = left;
          left = (f) => prev(f) && right(f);
        }
        return left;
      }

      /** factor：'!' factor / '(' or ')' / 单元（~x 值） */
      function parseFactor() {
        const tk = next();
        if (tk === undefined) throw new Error("表达式意外结束");
        if (tk === "!") {
          const inner = parseFactor();
          return (f) => !inner(f);
        }
        if (tk === "(") {
          const inner = parseOr();
          if (next() !== ")") throw new Error("缺少右括号");
          return inner;
        }
        if (tk && tk.startsWith("~")) {
          const value = next();
          if (value === undefined || ["&", "|", "!", "(", ")"].includes(value)) {
            throw new Error(`~ 单元缺少匹配值: ${tk}`);
          }
          const matcher = makeUnitMatcher(tk, value);
          return matcher;
        }
        throw new Error(`无法识别的记号: ${tk}`);
      }

      const fn = parseOr();
      if (pos < tokens.length) throw new Error("表达式末尾有多余内容");
      return fn;
    } catch (e) {
      // 编译失败不静默：控制台留痕便于排查，返回 null 由调用方提示
      console.warn("[mitm] 过滤表达式无效:", expr, e.message);
      return null;
    }
  }

  /** 过滤表达式分词：~ 单元/括号/运算符各自成词，连续非空白字符串聚为一词（含引号短语） */
  function tokenizeFlowFilter(expr) {
    const tokens = [];
    let i = 0;
    while (i < expr.length) {
      const ch = expr[i];
      if (/\s/.test(ch)) { i++; continue; }
      if ("()&|!".includes(ch)) { tokens.push(ch); i++; continue; }
      if (ch === '"') {
        // 引号短语：值可含空格
        const end = expr.indexOf('"', i + 1);
        if (end < 0) throw new Error("引号未闭合");
        tokens.push(expr.slice(i, end + 1));
        i = end + 1;
        continue;
      }
      // 普通词：连续到空白或运算符/括号
      let j = i;
      while (j < expr.length && !/\s/.test(expr[j]) && !"()&|".includes(expr[j])) j++;
      tokens.push(expr.slice(i, j));
      i = j;
    }
    return tokens;
  }

  /** 生成 ~ 单元的匹配闭包（对 FlowItem 字段做包含/相等判定） */
  function makeUnitMatcher(op, rawValue) {
    // 去引号短语
    const value = rawValue.startsWith('"') && rawValue.endsWith('"') && rawValue.length >= 2
      ? rawValue.slice(1, -1) : rawValue;
    const needle = value.toLowerCase();
    const contains = (field) => String(field || "").toLowerCase().includes(needle);
    switch (op) {
      case "~d": return (f) => contains(f.request_host);
      case "~u": return (f) => contains(f.url) || contains(f.path) || contains(f.request_query);
      case "~m": return (f) => String(f.method || "").toUpperCase() === value.toUpperCase();
      case "~c": return (f) => String(f.status_code ?? "") === String(value).trim();
      case "~s": return (f) => contains(f.response_reason) || contains(f.response_content_type);
      default: throw new Error(`不支持的表达式单元: ${op}（支持 ~d/~u/~m/~c/~s）`);
    }
  }

  function renderFlows() {
    const keyword = filterInput.value.trim();
    // 整表重建前记录滚动位置：高频流量下 tbody 反复清空重建，滚动容器内容瞬时为空，
    // 浏览器会把 scrollTop 钳回 0，用户正在查看（如断点暂停行）的条目被顶出屏幕。
    // 重建后立即还原；新流量追加在列表尾部，还原位置后视口内容不发生跳动。
    const prevScrollTop = flowTableWrap.scrollTop;
    // 自动滚动：仅当开关打开且重建前视口已在底部时才跟随到底部；
    // 用户主动向上翻看时保持原位置，不被新流量强行拽回。
    const wasAtBottom = prevScrollTop + flowTableWrap.clientHeight >= flowTableWrap.scrollHeight - 4;
    clear(flowTbody);
    // 搜索口径双模式：~ 开头走 mitmproxy 过滤表达式（~d 域名/~u 路径/~m 方法/~c 状态码/~s 状态说明，
    // 支持 & | ! 与括号组合，与断点过滤表达式同语法）；否则按 URL/host 子串匹配（原行为）。
    // 表达式对 FlowItem 字典匹配（无 mitmproxy flow 对象），编译失败返回 null 按不过滤处理
    const exprMatch = keyword.startsWith("~") ? compileFlowFilter(keyword) : null;
    if (exprMatch === null && keyword.startsWith("~")) {
      filterInput.title = "表达式无效，当前不过滤（检查语法：~d 域名、~u 路径、~m 方法等）";
    } else {
      filterInput.title = "";
    }
    const list = flows.filter((f) => {
      if (!keyword) return true;
      if (exprMatch !== null) return exprMatch(f);
      const kw = keyword.toLowerCase();
      return (f.url || "").toLowerCase().includes(kw) || (f.host || "").toLowerCase().includes(kw);
    });
    // helper 内存原始 flow 保留上限：列表条数超过该值时，最早的行（前段）原始字节已被 LRU 淘汰，
    // 重放/查看完整 Body 必败——这些行不显示重放按钮（近似判定：与 helper 同为"淘汰最早"口径，
    // _touch 续命造成的少量偏差由点击报错兜底）。filter 后的子列表无法按绝对下标判定，
    // 改用 flows 中的绝对位置：位置越靠前越老
    const absIndexById = new Map(flows.map((f, i) => [f.id, i]));
    for (const f of list) {
      const tr = el("tr", {
        class: getSelected() && getSelected().id === f.id ? "selected" : "",
        // 行点击走 tbody 事件委托（见下方 flowTbody click 监听）：
        // 高频重建时行节点在 mousedown 与 click 之间被替换，逐行绑定的 onclick
        // 会随旧节点一起被丢弃导致点击失效；委托 + data-flow-id 不依赖节点存活。
        "data-flow-id": f.id,
      },
        el("td", { class: "mono small", text: f.time || "" }),
        el("td", { text: f.method || "" }),
        el("td", { class: "small", text: f.request_host || "" }),
        el("td", { class: "mono small flow-path", text: f.path || "", title: f.path || "" }),
        el("td", { class: "small", text: f.status_code ? String(f.status_code) : "..." }),
        el("td", { class: "small", text: formatBytes(f.size) }),
        el("td", { class: "small", text: f.duration_ms != null ? f.duration_ms + "ms" : "-" }),
        el("td", {}, f.breakpoint_paused
          // 断点暂停：行内直接提供放行按钮（阶段按该条流量记录的 breakpoint_stage），免去先选中再看详情顶部
          ? el("button", {
              class: "btn small primary", text: "放行",
              title: "该流量已暂停等待断点处理，点击立即放行；编辑内容请在详情区操作",
              onclick: (e) => { e.stopPropagation(); passFlow({}, f); },
            })
          : (f.breakpoint_matched ? el("span", { class: "chip ok", text: "匹配" }) : ""),
          // 重放按钮：可重放流量（HTTP、非 ws/非 TCP/非流式）且仍在内存保留范围内；
          // 超过内存上限的最早记录原始字节已淘汰，不显示按钮（置灰意义不大，容易误点击失败）
          canReplayFlow(f) && (absIndexById.get(f.id) ?? Infinity) >= flows.length - getLiveFlowMaxCount()
            ? el("button", {
                class: "btn small", text: "重放",
                title: "重新发送该请求到服务器（走当前净化/改写/Mock/断点链路），结果为新流量记录",
                onclick: (e) => { e.stopPropagation(); replayFlow(f); },
              })
            : "",
          // WebSocket 连接标记：响应体字段承载最近消息预览
          f.is_websocket ? el("span", { class: "chip", text: "WS", title: "WebSocket 连接，消息数见详情" }) : "",
          // 流式透传标记：Body 未在代理缓冲，详情不可见 Body
          (f.request_streamed || f.response_streamed)
            ? el("span", { class: "chip warn", text: "流式", title: "Body 已流式透传：不整包缓冲，详情不展示 Body" })
            : "",
          // 流量过滤记录标记：flow_filter_record 开启时过滤流量仍入列表（仅展示）
          f.flow_filtered
            ? el("span", { class: "chip", text: "滤", title: "流量过滤命中：仅记录展示，不参与断点/延迟/Mock" })
            : "",
          // TCP 直通占位标记：passthrough_tcp_visible 开启时直通连接以 TCP 行展示
          f.is_tcp
            ? el("span", { class: "chip", text: "TCP", title: "直通连接（TLS 密文透传，未解密不可 Mock），字节数为透传量" })
            : "",
          // TLS 握手失败标记：该连接未能解密（如证书固定/不信任代理证书），响应体列承载失败原因
          f.is_tls_failed
            ? el("span", { class: "chip warn", text: "TLS", title: "TLS 握手失败：连接未能解密，常见根因为应用不信任代理证书或证书固定；失败原因见详情响应 Body" })
            : "",
          // 本地文件 Mock 命中标记：便于与远程 mock / 真实响应区分
          f.mock_source && f.mock_source.startsWith("local-file")
            ? el("span", { class: "chip", text: "本地", title: `本地文件 Mock：${f.mock_source}` })
            : "")
      );
      flowTbody.append(tr);
    }
    countChip.textContent = `记录 ${flows.length} 条`;
    // 自动滚动开启且原本在底部：跟随最新流量滚到底；否则还原原位置，避免打断用户查看
    if (session.autoScroll !== false && wasAtBottom) {
      scrollFlowsToBottom();
    } else {
      flowTableWrap.scrollTop = prevScrollTop;
    }
  }

  // 行点击事件委托：监听只绑一次在 tbody 上，行节点随 renderFlows 反复重建不影响监听。
  // 从点击目标向上找 tr，按 data-flow-id 从 flows 解析流量——即使重建发生在
  // mousedown 与 click 之间，click 落在 tbody 的新行上仍能正确选中。
  flowTbody.addEventListener("click", (e) => {
    const target = e.target;
    // 行内放行按钮自带 onclick 并 stopPropagation，正常不会冒泡到这里；兜底跳过
    if (target && target.closest && target.closest("button")) return;
    let node = target;
    while (node && node !== flowTbody) {
      if (node.tagName === "TR") {
        const flowId = node.getAttribute && node.getAttribute("data-flow-id");
        if (flowId && session.flows.some((f) => f.id === flowId)) {
          session.selectedId = flowId;
          renderFlows();
          renderDetail();
        }
        return;
      }
      node = node.parentNode;
    }
  });

  function formatBytes(size) {
    if (size == null) return "-";
    if (size < 1024) return size + "B";
    if (size < 1024 * 1024) return (size / 1024).toFixed(1) + "KB";
    return (size / 1024 / 1024).toFixed(2) + "MB";
  }

  function formatDuration(ms) {
    if (ms == null) return "-";
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
  }

  /** 键值信息卡内容表 */
  function infoRows(rows) {
    const tbody = el("tbody", {});
    for (const [key, value] of rows) {
      tbody.append(el("tr", {}, el("td", { text: key }), el("td", { text: String(dash(value)) })));
    }
    return el("table", { class: "detail-meta" }, tbody);
  }

  /**
   * Body 查看器：pre 展示 + 语法着色 + 卡片内搜索（计数/上一个/下一个），放大弹窗与主界面共用。
   * - 着色语言按 Content-Type 与内容自动判定（JSON/HTML/XML/JS/CSS），纯文本不着色；
   * - JSON 格式化切换（formatKey 提供时）与主界面 bodyFormat 共用记忆；
   * - 搜索关键字按 formatKey（request/response）或卡片标题记忆在 session.searchKeywords，
   *   切页 / 重绘不丢；命中处 mark 高亮，ENTER/上下按钮循环跳转（当前命中加深底色）；
   * - 展示文本超过 SYNTAX_MAX_CHARS 时放弃着色仅保留搜索（分段渲染防卡顿降级）；
   * - lightRender=true 时跳过分段着色直接纯文本展示（流量自动刷新触发的重绘用，
   *   避免 UI 线程在事件风暴中反复执行 tokenize+几千个 span 的同步大任务导致
   *   输入事件被丢弃——点击失效的残余根因；用户主动点击行后再以完整模式渲染）。
   * @param {string} rawText 原始完整文本（未截断）
   * @param {object} opts {formatKey?, contentType?, inline?, lightRender?} inline=true 为主界面卡（截断展示）
   * @returns {{node: HTMLElement, getCopyText: Function}} node 为 pre 元素；getCopyText 返回当前应复制的文本
   */
  function createBodyViewer(rawText, opts = {}) {
    const text = String(rawText ?? "");
    // 主界面 pre 防卡顿截断（与旧逻辑一致 20000）；放大弹窗全文
    const isInline = opts.inline === true;
    const display = isInline ? text.slice(0, 20000) : text;
    const keyword = session.searchKeywords[opts.formatKey || ""] || "";
    const state = { keyword, positions: [], current: -1, light: opts.lightRender === true };

    const pre = el("pre", { class: "detail-body" + (isInline ? "" : " zoom-body") });

    /** 按当前格式化状态与搜索关键字渲染 pre 内容 */
    function renderContent() {
      let content = display;
      if (opts.formatKey && bodyFormat[opts.formatKey] === "json") {
        // 用完整原文解析（截断后的文本必然 parse 失败报 Unterminated string），
        // 只对格式化后的展示结果截断——与旧版 textCard 行为一致
        try {
          content = JSON.stringify(JSON.parse(text), null, 2);
          if (isInline) content = content.slice(0, 40000);
        } catch (e) {
          content = `JSON 格式化失败: ${e.message}\n\n原始内容:\n${display}`;
        }
      }
      // 轻量渲染（流量自动刷新触发的重绘）：纯文本单节点，UI 线程开销最小；
      // 用户点击行 / 切 tab / 切格式的重绘走完整模式
      const lang = (!state.light && content.length <= SYNTAX_MAX_CHARS) ? detectSyntaxLang(opts.contentType || "", content) : "";
      const kw = state.keyword.trim();
      const segments = buildSegments(content, lang, kw);
      // 命中过多时（超过 MATCH_RENDER_LIMIT）退化为不着色仅首个高亮，避免海量 mark 节点
      const matchCount = segments.reduce((acc, s) => acc + (s.match ? 1 : 0), 0);
      state.positions = [];
      clear(pre);
      let nodeCursor = null;
      for (let idx = 0; idx < segments.length; idx++) {
        const seg = segments[idx];
        let node;
        if (seg.match) {
          // 命中段：mark 叠加所属 token 的 .tok-xxx，搜索高亮与语法着色共存
          node = el("mark", { class: "body-match" + (seg.type ? " tok-" + seg.type : "") });
          state.positions.push(node);
        } else if (seg.type) {
          node = el("span", { class: "tok-" + seg.type });
        } else {
          // 普通文本段直接文本节点（跳过 span 包裹，减少节点数）
          pre.append(document.createTextNode(seg.text));
          continue;
        }
        node.textContent = seg.text;
        pre.append(node);
        nodeCursor = node;
      }
      // 记录当前命中下标（默认第一个），供跳转与样式刷新
      state.current = state.positions.length ? 0 : -1;
      if (state.current >= 0) state.positions[0].classList.add("body-match-current");
      if (matchCount > MATCH_RENDER_LIMIT) {
        // 命中过多：保留已渲染的 mark（buildSegments 输出量已由 MAX_SEGMENTS 控制），
        // 仅在尾部追加提示
        pre.append(document.createTextNode(`\n…（命中 ${matchCount} 处，仅高亮前 ${MATCH_RENDER_LIMIT} 处）`));
      }
      return nodeCursor;
    }

    /** 跳转到第 idx 个命中：滚动进视野并刷新当前高亮底色 */
    function gotoMatch(idx) {
      if (!state.positions.length) return;
      const next = ((idx % state.positions.length) + state.positions.length) % state.positions.length;
      if (state.current >= 0 && state.positions[state.current]) {
        state.positions[state.current].classList.remove("body-match-current");
      }
      state.current = next;
      const node = state.positions[next];
      node.classList.add("body-match-current");
      // scrollIntoView 在 WebView2 可用；block:nearest 避免整页跳动
      if (node.scrollIntoView) node.scrollIntoView({ block: "nearest" });
    }

    // ===== 搜索控件行（关键字输入 + 计数 + 上一个/下一个）=====
    const countLabel = el("span", { class: "muted small body-match-count" });
    const searchInput = textInput(state.keyword, {
      placeholder: "在内容中搜索（大小写不敏感）",
      style: "width:170px",
    });
    let searchTimer = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.keyword = searchInput.value;
        // 记忆到 session：主界面与放大弹窗共用（同 formatKey 同关键字）
        if (opts.formatKey) session.searchKeywords[opts.formatKey] = state.keyword;
        renderContent();
        updateCount();
      }, 300);
    });
    const jump = (delta) => gotoMatch(state.current + delta);
    const btnPrev = el("button", { class: "btn small", text: "↑", title: "上一个命中", onclick: () => jump(-1) });
    const btnNext = el("button", { class: "btn small", text: "↓", title: "下一个命中", onclick: () => jump(1) });
    // Enter 下一个 / Shift+Enter 上一个，对齐通用编辑器习惯
    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); jump(e.shiftKey ? -1 : 1); }
    });
    function updateCount() {
      const n = state.positions.length;
      countLabel.textContent = state.keyword.trim()
        ? (n ? `${state.current + 1}/${n}` : "无命中")
        : "";
    }
    // ===== 换行开关 =====
    // 默认不换行（white-space: pre + 横向滚动），长行不折断、列对齐可读；
    // 开启后 pre-wrap 逐词换行。状态按 "request"|"response"|"zoom" 记忆：
    // 主界面与放大弹窗共用（放大弹窗无 formatKey，用 zoom 键）。
    const wrapKey = opts.formatKey || "zoom";
    const wrapToggle = checkbox("换行", session.bodyWrap[wrapKey] === true);
    wrapToggle.title = "长行是否自动换行：默认不换行（横向滚动查看完整行）；勾选后按窗口宽度换行。主界面与放大弹窗共用状态";
    wrapToggle.classList.add("body-wrap-toggle");
    wrapToggle.addEventListener("change", () => {
      session.bodyWrap[wrapKey] = wrapToggle.querySelector("input").checked;
      pre.classList.toggle("body-nowrap", !session.bodyWrap[wrapKey]);
    });
    // 初始态应用（默认不换行：session.bodyWrap 无记录时 bodyWrap[wrapKey] !== true）
    if (session.bodyWrap[wrapKey] !== true) pre.classList.add("body-nowrap");
    const searchRow = el("div", { class: "body-search-row" }, searchInput, countLabel, wrapToggle, btnPrev, btnNext);

    renderContent();
    updateCount();

    return {
      node: pre,
      searchRow,
      /** 当前应复制的文本（跟随格式化状态；与展示一致不含搜索标记） */
      getCopyText: () => pre.textContent,
    };
  }

  /**
   * 分区文本卡片（对齐旧版 StructuredTextCard 的定位）：
   * - 标题行 + 可选「复制」按钮 + 可选 JSON 格式化切换（bodyFormat 记忆状态）
   * - Body 场景（opts.bodyViewer）使用 createBodyViewer：语法着色 + 卡片内搜索
   * - 可选编码下拉（opts.encodingKey 提供时）：默认显示后端自动命中的编码，
   *   手动切换后按指定编码向后端请求重解码并刷新显示
   * - hideIfEmpty 时内容为空不渲染整卡（对应旧版 _set_optional_text_card）
   * - 可折叠（opts.cardKey 提供时）：点击标题折叠/展开，状态记忆在 session.collapsedCards，
   *   流量刷新 / 切换选中行后保持；opts.defaultCollapsed 提供未操作过的默认值
   * - 可放大（opts.expandable）：标题行加「放大」按钮，弹窗近全屏查看完整内容
   */
  function textCard(title, text, opts = {}) {
    const has = !!(text || "").trim();
    if (opts.hideIfEmpty && !has) return null;
    let viewer = null;
    let pre;
    if (opts.bodyViewer && has) {
      // Body 卡（有内容）：语法着色 + 搜索查看器；空内容走下方普通展示「（空）」。
      // lightRender 由 renderDetail 按触发来源传入（流量自动刷新=true 降载）
      viewer = createBodyViewer(text, {
        formatKey: opts.formatKey,
        contentType: opts.contentType,
        inline: true,
        lightRender: opts.lightRender === true,
      });
      pre = viewer.node;
    } else {
      // emptyText：自定义空态文案（如流式透传提示），缺省「（空）」
      pre = el("pre", { class: "detail-body", text: has ? String(text).slice(0, 20000) : (opts.emptyText || "（空）") });
      if (opts.formatKey) {
        if (bodyFormat[opts.formatKey] === "json") {
          try {
            pre.textContent = JSON.stringify(JSON.parse(String(text)), null, 2).slice(0, 40000);
          } catch (e) {
            pre.textContent = `JSON 格式化失败: ${e.message}\n\n原始内容:\n${String(text).slice(0, 20000)}`;
          }
        }
      }
    }
    const head = el("div", { class: "detail-card-head" },
      el("span", { class: "detail-card-title", text: title }), el("span", { class: "spacer" }));
    // 截断标记：展示文本被后端截断（IPC/渲染降载），点按需取完整 Body（helper 内存原始字节）
    if (opts.truncated && opts.encodingKey) {
      head.append(el("span", { class: "chip", text: "已截断", title: "大 Body 仅展示前一部分，完整内容请点「查看完整」" }));
      head.append(el("button", {
        class: "btn small",
        text: "查看完整",
        title: "从客户端内存取回完整 Body（流量已过期时无法取回）",
        onclick: async () => {
          const [flowId, stage] = opts.encodingKey.split("|");
          const enc = manualEncodings[opts.encodingKey] || "auto";
          const res = await call("mitm", "decode_flow_body", flowId, stage, enc);
          if (!res.ok) return toast(res.message, "error");
          const flow = getSelected();
          if (!flow || flow.id !== flowId) return;
          flow[`${stage}_body`] = res.body;
          flow[`${stage}_body_truncated`] = false;
          renderDetail();
        },
      }));
    }
    if (opts.formatKey) {
      head.append(el("button", {
        class: "btn small",
        text: bodyFormat[opts.formatKey] === "json" ? "文本" : "JSON",
        onclick: () => {
          bodyFormat[opts.formatKey] = bodyFormat[opts.formatKey] === "json" ? "text" : "json";
          renderDetail();
        },
      }));
    }
    // 编码下拉：后端自动推断时选中命中编码展示，手动切换后按选择重解码
    if (opts.encodingKey) {
      const [flowId, stage] = opts.encodingKey.split("|");
      const manual = manualEncodings[opts.encodingKey] || "";
      // 自动模式下显示后端命中的编码名，让用户知道当前展示用了什么编码
      const inferred = opts.encodingName || "";
      const options = ENCODING_OPTIONS.map((opt) => ({
        value: opt.value,
        label: opt.value ? opt.label : (manual ? "自动" : `自动(${inferred || "未知"})`),
      }));
      const encSelect = select(options, manual);
      encSelect.title = "Body 展示编码：自动=按 Content-Type/内容推断（含 GBK/UTF-8 兜底）；也可手动指定后重解码";
      encSelect.addEventListener("change", async () => {
        manualEncodings[opts.encodingKey] = encSelect.value;
        if (!encSelect.value) { renderDetail(); return; } // 切回自动：直接用原始解码结果重绘
        const res = await call("mitm", "decode_flow_body", flowId, stage, encSelect.value);
        if (!res.ok) {
          toast(res.message, "error");
          return;
        }
        // 用重解码结果覆盖本次展示（不回写 flow 对象，避免污染原始推断链）
        const flow = getSelected();
        if (!flow || flow.id !== flowId) return;
        flow[`${stage}_body`] = res.body;
        renderDetail();
      });
      head.append(encSelect);
    }
    if (opts.expandable && has) {
      head.append(el("button", {
        class: "btn small", text: "放大", title: "在弹窗中放大查看完整内容",
        // 传原始完整文本（主界面 pre 为防卡顿截断到 20000 字符，弹窗内不受此限）；
        // 后端已截断的大 Body 先按需取完整内容再弹窗（取不回时提示）
        onclick: async () => {
          let fullText = String(text);
          if (opts.truncated && opts.encodingKey) {
            const [flowId, stage] = opts.encodingKey.split("|");
            const res = await call("mitm", "decode_flow_body", flowId, stage, manualEncodings[opts.encodingKey] || "auto");
            if (!res.ok) return toast(res.message, "error");
            fullText = res.body;
          }
          openTextZoomModal(title, fullText, opts.formatKey ? opts.formatKey : null, opts.contentType || "");
        },
      }));
    }
    if (opts.copyable !== false && has) {
      head.append(el("button", { class: "btn small", text: "复制", onclick: () => copyText(viewer ? viewer.getCopyText() : pre.textContent) }));
    }
    if (viewer) {
      // Body 卡内容区 = 搜索行 + pre（纵向排列，搜索行固定在 pre 上方）
      const contentWrap = el("div", { class: "body-content-wrap" }, viewer.searchRow, pre);
      return buildCollapsibleCard(title, head, contentWrap, opts);
    }
    return buildCollapsibleCard(title, head, pre, opts);
  }

  /** 信息卡：标题 + 键值表（支持折叠，参数含义同 textCard） */
  function metaCard(title, rows, opts = {}) {
    return buildCollapsibleCard(title,
      el("div", { class: "detail-card-head" }, el("span", { class: "detail-card-title", text: title })),
      infoRows(rows), opts);
  }

  /**
   * 构建可折叠卡片：折叠状态记忆在 session.collapsedCards[cardKey]，
   * 点击标题直接切换内容显隐（不整页重绘，滚动位置天然保持）。
   * cardKey 不提供时卡片不可折叠、始终展开。
   */
  function buildCollapsibleCard(title, head, contentNode, opts = {}) {
    // body 卡（cardKey 以 :body 结尾）标记 body-card：CSS 下拉伸满详情区剩余高度
    const card = el("div", { class: opts.cardKey && opts.cardKey.endsWith(":body") ? "detail-card body-card" : "detail-card" }, head, contentNode);
    if (!opts.cardKey) return card;
    // 标题可点击折叠：加手型光标与箭头指示；未操作过时用卡片默认值（信息/Headers 收起、Body 展开）
    const collapsed = session.collapsedCards[opts.cardKey] ?? (opts.defaultCollapsed === true);
    const chevron = el("span", { class: "detail-card-chevron", text: collapsed ? "▸" : "▾", title: "点击折叠/展开" });
    head.prepend(chevron);
    head.classList.add("collapsible");
    contentNode.style.display = collapsed ? "none" : "";
    head.addEventListener("click", (e) => {
      // 点击标题行上的按钮/下拉时不触发折叠（让按钮自身逻辑处理）
      if (e.target && e.target.closest && e.target.closest("button, select")) return;
      // 当前可见 → 点击折叠；当前收起 → 点击展开（display 为 "" 视为展开）
      const collapse = contentNode.style.display !== "none";
      session.collapsedCards[opts.cardKey] = collapse;
      contentNode.style.display = collapse ? "none" : "";
      chevron.textContent = collapse ? "▸" : "▾";
    });
    return card;
  }

  /**
   * Body 放大弹窗：近全屏展示完整内容，复用 createBodyViewer（全文语法着色 + 搜索）。
   * zoomFormat 与主界面 bodyFormat 共用记忆（主界面切换格式后弹窗同步，反之亦然）；
   * 搜索关键字经 session.searchKeywords 与主界面同 formatKey 卡片共用。
   */
  function openTextZoomModal(title, rawText, formatKey, contentType) {
    const { helpTip } = window.QTR;
    const viewer = createBodyViewer(rawText, { formatKey, contentType, inline: false });
    const pre = viewer.node;
    const head = el("div", { class: "detail-card-head" },
      el("span", { class: "detail-card-title", text: `${title}（放大查看）` }),
      viewer.searchRow,
      el("span", { class: "spacer" }));
    if (formatKey) {
      head.append(helpTip("「JSON / 文本」切换与主界面 Body 卡片共用状态，切换后主界面同步生效。"));
      head.append(el("button", {
        class: "btn small",
        text: bodyFormat[formatKey] === "json" ? "文本" : "JSON",
        onclick: () => {
          bodyFormat[formatKey] = bodyFormat[formatKey] === "json" ? "text" : "json";
          // 整体重建查看器（搜索行与 pre 一并替换）：格式化状态变化影响着色与搜索基准文本
          const fresh = createBodyViewer(rawText, { formatKey, contentType, inline: false });
          pre.replaceWith(fresh.node);
          viewer.searchRow.replaceWith(fresh.searchRow);
          viewer.searchRow = fresh.searchRow;
          viewer.node = fresh.node;
          viewer.getCopyText = fresh.getCopyText;
          // 同步刷新主界面按钮文案与内容（renderDetail 保持滚动位置）
          renderDetail();
        },
      }));
    }
    head.append(el("button", { class: "btn small", text: "复制", onclick: () => copyText(viewer.getCopyText()) }));
    openModal({
      title: "内容放大查看",
      modalClass: "fullscreen",
      body: el("div", { class: "zoom-wrap" }, el("div", { class: "detail-card zoom-card" }, head, pre)),
    });
  }

  /** 复制用请求文本（对齐旧版 _build_request_text） */
  function buildRequestText(f) {
    const sections = [
      "[Request Line]\n" + [
        `${dash(f.method)} ${f.path || "/"} ${dash(f.request_http_version)}`,
        `URL: ${dash(f.url)}`,
        `Scheme: ${dash(f.request_scheme)}`,
        `Host: ${dash(f.request_host)}`,
        `Port: ${dash(f.request_port)}`,
        `Content-Type: ${dash(f.request_content_type)}`,
      ].join("\n"),
    ];
    if ((f.request_form || "").trim()) sections.push(`[Form Data]\n${f.request_form}`);
    if ((f.request_headers || "").trim()) sections.push(`[Headers]\n${f.request_headers}`);
    if ((f.request_body || "").trim()) sections.push(`[Body]\n${f.request_body}`);
    return sections.join("\n\n");
  }

  /** 复制用响应文本（对齐旧版 _build_response_text） */
  function buildResponseText(f) {
    const sections = [
      "[Response Line]\n" + [
        `${dash(f.response_http_version)} ${dash(f.status_code)} ${dash(f.response_reason)}`,
        `Content-Type: ${dash(f.response_content_type)}`,
        `Duration: ${formatDuration(f.duration_ms)}`,
        `Size: ${dash(f.size)}`,
      ].join("\n"),
    ];
    if ((f.response_headers || "").trim()) sections.push(`[Headers]\n${f.response_headers}`);
    if ((f.response_body || "").trim()) sections.push(`[Body]\n${f.response_body}`);
    return sections.join("\n\n");
  }

  // 复制下拉菜单：点击弹窗列出全部复制/导出格式（收敛原「复制请求/复制响应/复制 cURL」三按钮）
  btnCopy.addEventListener("click", () => {
    const f = getSelected();
    if (!f) return;
    const menu = el(
      "div", { style: "display:flex;flex-direction:column;gap:6px" },
      COPY_MENU_ITEMS.map(([label, spec]) =>
        el("button", {
          class: "btn", text: label,
          onclick: async () => {
            overlay.remove();
            const [kind, arg] = spec.split(":");
            try {
              if (kind === "local") {
                // 请求/响应文本：前端拼接（截断 Body 按需取完整内容）
                const body = await getFlowBodyText(f, arg);
                copyText(arg === "request" ? buildRequestText({ ...f, request_body: body }) : buildResponseText({ ...f, response_body: body }));
              } else {
                // 导出格式：helper 调 mitmproxy Export 函数生成
                const res = await call("mitm", "export_flow", f.id, arg);
                if (!res.ok) {
                  toast(res.message, "error");
                  return;
                }
                copyText(res.text || "");
              }
            } catch (e) {
              toast(`复制失败: ${e.message || e}`, "error");
            }
          },
        })),
    );
    const overlay = el("div", { class: "modal-overlay" }, el("div", { class: "modal", style: "width:280px" },
      el("div", { class: "modal-head" }, el("span", { text: "复制 / 导出" }),
        el("button", { class: "btn small", text: "关闭", onclick: () => overlay.remove() })),
      el("div", { class: "modal-body" }, menu)));
    overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) overlay.remove(); });
    document.getElementById("modal-root").append(overlay);
  });

  // 存为 Mock：抓包响应沉淀为本地 Mock 规则（helper 落盘响应文件 + 主进程追加规则并热生效）
  btnSaveAsMock.addEventListener("click", async () => {
    const f = getSelected();
    if (!f) return;
    if (f.status_code == null) {
      toast("该流量响应尚未到达，无法存为 Mock", "error");
      return;
    }
    const res = await call("mitm", "save_flow_as_mock", f.id);
    if (!res.ok) {
      toast(res.message, "error");
      return;
    }
    const rule = res.rule || {};
    session.config = res.config || session.config; // 同步新配置（local_mock_rules 已追加）
    config = session.config; // 同步页面闭包变量：设置弹窗按 config 深拷贝规则工作副本，不同步则「管理本地规则」看不到新规则
    toast(`已存为本地 Mock 规则并生效：${rule.name || rule.path || ""}（可在设置 → 本地规则中管理）`, "success", 3000);
  });

  /**
   * 取流量某阶段的 Body 文本：未截断直接返回展示文本；
   * 已截断时按需从客户端内存取完整内容（取不回时降级返回截断文本）。
   * @param {object} f 流量对象
   * @param {string} stage "request"|"response"
   * @returns {Promise<string>} Body 文本
   */
  async function getFlowBodyText(f, stage) {
    const body = f[`${stage}_body`] || "";
    if (!f[`${stage}_body_truncated`]) return body;
    const res = await call("mitm", "decode_flow_body", f.id, stage, manualEncodings[`${f.id}|${stage}`] || "auto");
    return res.ok ? (res.body || "") : body;
  }

  // ===== 详情渲染调度 =====
  // detailLight：当前待执行/已执行的详情渲染是否为"流量自动刷新触发"的降载渲染。
  // 用户主动操作（点击行/切tab/切格式/切编码）置 false 完整渲染（含语法着色）；
  // 流量自动刷新置 true：Body 卡跳过 tokenize 纯文本展示，UI 线程不再出现
  // 几十毫秒级的同步分段渲染任务——这类任务是高频抓包时输入事件被丢弃、
  // "点击无反应需要重新点击"的残余根因。
  /**
   * 请求一次详情重绘（rAF 合并：同帧内多次请求只渲染一次）。
   * @param {boolean} light true=流量自动刷新触发的降载渲染；false=用户主动操作完整渲染。
   *   合并时取两者中更"完整"的（一次 light + 一次完整 = 完整）。
   * 状态存模块级 detailScheduleState/detailLightState：本函数被常驻 Bus 订阅引用，
   * 订阅注册早于页面内 let 声明的执行，放页面内会因暂时性死区报 ReferenceError。
   */
  function scheduleDetailRender(light) {
    detailLightState.pending = detailLightState.pending ? (detailLightState.pending && light) : light;
    if (detailScheduleState.frame) return;
    detailScheduleState.frame = requestAnimationFrame(() => {
      detailScheduleState.frame = 0;
      if (!detailLightState.pending) return;
      detailLightState.pending = false;
      renderDetail();
    });
  }

  function renderDetail() {
    // 渲染期间给 textCard 透传降载标记；渲染完成后复位（下次调用重新判定）。
    // 主动同步调用（点击行/切tab等）未经过 scheduleDetailRender，pending 恒 false → 完整渲染
    const lightRender = detailLightState.pending;
    detailLightState.pending = false;
    // 重绘前记录滚动位置：detailBody 是 overflow:auto 的滚动容器，子元素整体重建后
    // scrollTop 必然归零；选中流量自身收到更新（如响应到达）需要重绘时，把位置还原，
    // 用户正在阅读的内容不跳变。换选中行 / 换 tab 时不继承旧位置。
    const f0 = getSelected();
    const detailKey = f0 ? `${f0.id}|${detailTab}` : null;
    const prevScrollTop = detailKey !== null && detailKey === lastDetailKey ? detailBody.scrollTop : 0;
    lastDetailKey = detailKey;
    btnPass.style.display = "none";
    btnEditPass.style.display = "none";
    const f = getSelected();
    const hasFlow = !!f;
    btnCopy.disabled = !hasFlow;
    // 存为 Mock：需响应已到达、非 ws/非 TCP/非 TLS 失败/非流式（与 helper 校验同口径，前置禁用减少必败点击）
    btnSaveAsMock.disabled = !hasFlow
      || f.status_code == null
      || f.is_websocket || f.is_tcp || f.is_tls_failed
      || f.request_streamed || f.response_streamed;
    clear(detailBody);
    markTab(detailTab);
    if (!hasFlow) {
      detailBody.append(el("div", { class: "hint", text: "点击左侧流量查看详情" }));
      return;
    }

    if (detailTab === "overview") {
      detailBody.append(
        el("div", {
          class: "detail-summary",
          text: [f.time_full, f.method, `状态 ${dash(f.status_code)}`, formatDuration(f.duration_ms), dash(f.url)].join(" | "),
        }),
        metaCard("总览信息", [
          ["时间", f.time_full],
          ["方法", f.method],
          ["URL", f.url],
          ["域名", f.request_host],
          ["路径", f.path],
          ["状态", f.status_code],
          ["响应说明", f.response_reason],
          ["耗时", formatDuration(f.duration_ms)],
          ["响应大小", formatBytes(f.size)],
          ["客户端", f.client_address],
          ["服务端", f.server_address],
          ["协议", f.request_scheme],
          ["端口", f.request_port],
          ["请求版本", f.request_http_version],
          ["响应版本", f.response_http_version],
          ["请求类型", f.request_content_type],
          ["响应类型", f.response_content_type],
          ["流式透传", (f.request_streamed || f.response_streamed) ? "是（Body 未缓冲，不可见）" : "-"],
          ["WebSocket", f.is_websocket ? `是（${f.ws_message_count || 0} 条消息）` : "-"],
          // TLS 失败行：失败原因占满响应 Body 字段，总览行同步提示（正常 HTTP 行显示 -）
          ["TLS 失败", f.is_tls_failed ? "是（握手未完成，连接未解密，原因见响应 Body）" : "-"],
        ]));
    } else if (detailTab === "request") {
      const cards = [
        metaCard("请求信息", [
          ["Request Line", `${dash(f.method)} ${f.path || "/"} ${dash(f.request_http_version)}`],
          ["URL", f.url],
          ["Host", f.request_host],
          ["Content-Type", f.request_content_type],
        ], { cardKey: "request:info", defaultCollapsed: true }),
        textCard("Form Data", f.request_form, { hideIfEmpty: true, cardKey: "request:form", defaultCollapsed: true }),
        textCard("Cookies", f.request_cookies, { hideIfEmpty: true, cardKey: "request:cookies", defaultCollapsed: true }),
        textCard("Headers", f.request_headers, { cardKey: "request:headers", defaultCollapsed: true }),
        textCard("Body", f.request_body, {
          cardKey: "request:body",
          lightRender,
          formatKey: "request",
          bodyViewer: true,
          contentType: f.request_content_type,
          // 仅文本 Body 提供编码切换；二进制内容（编码名为空）不渲染下拉
          encodingKey: f.request_body_encoding ? `${f.id}|request` : null,
          encodingName: f.request_body_encoding || "",
          expandable: true,
          truncated: !!f.request_body_truncated,
          emptyText: f.request_streamed ? "（已流式透传，Body 不在代理缓冲，不展示）" : undefined,
        }),
      ];
      for (const card of cards) if (card) detailBody.append(card);
    } else {
      const cards = [
        metaCard("响应信息", [
          ["Response Line", `${dash(f.response_http_version)} ${dash(f.status_code)} ${dash(f.response_reason)}`],
          ["耗时", formatDuration(f.duration_ms)],
          ["Content-Type", f.response_content_type],
          ["大小", formatBytes(f.size)],
        ], { cardKey: "response:info", defaultCollapsed: true }),
        textCard("Headers", f.response_headers, { cardKey: "response:headers", defaultCollapsed: true }),
        textCard("Body", f.response_body, {
          cardKey: "response:body",
          lightRender,
          formatKey: "response",
          bodyViewer: true,
          contentType: f.response_content_type,
          // 仅文本 Body 提供编码切换；二进制内容（编码名为空）不渲染下拉
          encodingKey: f.response_body_encoding ? `${f.id}|response` : null,
          encodingName: f.response_body_encoding || "",
          expandable: true,
          truncated: !!f.response_body_truncated,
          emptyText: f.response_streamed ? "（已流式透传，Body 不在代理缓冲，不展示）" : undefined,
        }),
      ];
      for (const card of cards) if (card) detailBody.append(card);
    }

    // 断点操作：暂停中的流量显示放行按钮（响应 tab 按响应阶段放行，其余按请求阶段）
    if (f.breakpoint_paused) {
      btnPass.style.display = "";
      btnEditPass.style.display = "";
    }
    detailBody.scrollTop = prevScrollTop;
  }

  function applyState() {
    const running = ["starting", "running", "stopping"].includes(state);
    btnStart.disabled = running;
    btnStop.disabled = !running;
    btnClear.disabled = false;
    btnToggleDetail.disabled = false;
    stateChip.className = "chip " + (state === "running" ? "ok" : running ? "warn" : "");
    stateChip.textContent = { stopped: "已停止", starting: "启动中", running: "运行中", stopping: "停止中" }[state] || state;
    modeChip.textContent = "模式: " + (config?.startup_mode === "web" ? "Web" : "dump") +
      (config?.startup_mode === "web" && config?.web_open_browser ? "(开浏览器)" : "");
    if (state === "running" && webUrl) {
      webUrlLabel.style.display = "";
      webUrlLabel.textContent = webUrl;
      webUrlLabel.href = webUrl;
    } else {
      webUrlLabel.style.display = "none";
    }
  }

  // ===== 事件 =====
  btnStart.addEventListener("click", () => call("mitm", "start"));
  btnStop.addEventListener("click", () => call("mitm", "stop"));
  // 清空：前端列表数组 + helper 内存原始流量一起清理（重放/完整 Body/存为 Mock 数据源同步释放）
  btnClear.addEventListener("click", async () => {
    const res = await call("mitm", "clear_flows");
    if (!res.ok) toast(res.message, "error");
    flows.length = 0;
    session.selectedId = null;
    renderFlows();
    renderDetail();
  });
  btnToggleDetail.addEventListener("click", () => {
    showDetail = !showDetail;
    session.showDetail = showDetail;
    btnToggleDetail.textContent = showDetail ? "隐藏详情" : "显示详情";
    // 整列隐藏（含分割条），列表列 flex 自动占满剩余空间
    detailCol.style.display = showDetail ? "" : "none";
    splitGrip.style.display = showDetail ? "" : "none";
  });
  btnOpenWeb.addEventListener("click", async () => {
    const res = await call("mitm", "open_web");
    if (!res.ok) return toast(res.message, "error");
    window.open(res.web_url, "_blank");
  });
  btnInstallCert.addEventListener("click", async () => {
    const res = await call("mitm", "install_cert");
    toast(res.message || (res.ok ? "安装成功" : "安装失败"), res.ok ? "success" : "error");
  });
  filterInput.addEventListener("input", () => { session.filter = filterInput.value; renderFlows(); });

  // ===== 断点拦截快捷操作（变更即存，走 save_config 全量保存；断点字段非重启敏感，运行中即时生效）=====
  let breakpointSaveTimer = null;
  /** 合并断点两项到 config 后保存；关键字输入防抖 500ms，避免逐字符打请求 */
  function saveBreakpointConfig() {
    if (!config) return; // get_state 未返回前不保存（控件状态初始化在 init 中完成）
    config.breakpoint_enabled = breakpointToggle.querySelector("input").checked;
    config.breakpoint_pattern = breakpointPatternInput.value.trim();
    session.breakpointPattern = breakpointPatternInput.value;
    call("mitm", "save_config", config).then((res) => {
      if (!res.ok) return toast(res.message, "error");
      config = res.config;
      session.config = res.config;
    });
  }
  breakpointToggle.addEventListener("change", () => {
    syncBreakpointInput();
    saveBreakpointConfig();
    const enabled = breakpointToggle.querySelector("input").checked;
    toast(enabled ? "断点拦截已开启" : "断点拦截已关闭", "success", 1200);
  });
  breakpointPatternInput.addEventListener("input", () => {
    session.breakpointPattern = breakpointPatternInput.value;
    clearTimeout(breakpointSaveTimer);
    breakpointSaveTimer = setTimeout(saveBreakpointConfig, 500);
  });

  btnPass.addEventListener("click", () => passFlow({}));
  btnEditPass.addEventListener("click", () => { const f = getSelected(); if (f) openBreakpointEditor(f); });

  // 从文件回放：选 mitmproxy 流量录制文件 → helper 读取其中 HTTP 流量批量重放
  btnReplayFile.addEventListener("click", async () => {
    if (state !== "running") {
      toast("mitmproxy 未运行，无法回放（请先启动）", "error");
      return;
    }
    // choose_file 返回 {ok, path}，ok=false 表示用户取消；过滤串只传一段（'|' 多段缺括号会致 pywebview 抛错）
    const res = await call("choose_file", "选择流量录制文件", "流量文件 (*.flows)");
    if (!res.ok) return;
    const filePath = String(res.path || "").trim();
    if (!filePath) return;
    const replayRes = await call("mitm", "replay_file", filePath);
    if (!replayRes.ok) toast(replayRes.message, "error");
    else toast(replayRes.message || "已开始回放，结果将陆续出现在列表", "success", 2500);
  });
  /**
   * 断点放行。
   * @param {object} payload 放行负载（空对象=原样放行；编辑放行时带 headers/body/status_code）
   * @param {object} [targetFlow] 要放行的流量；缺省用当前选中项（详情区按钮场景）。
   *   列表行内按钮直接传该行流量，阶段取其 breakpoint_stage（请求/响应阶段暂停时后端已记录）。
   */
  /** 判断流量是否可重放：仅 HTTP 流量；ws/TCP/TLS 失败/流式透传不可重放（helper 侧 ClientPlayback 也会原生拒绝）。 */
  function canReplayFlow(f) {
    return !f.is_websocket && !f.is_tcp && !f.is_tls_failed && !f.request_streamed && !f.response_streamed;
  }

  /** 行内重放：复制该流量请求重新发送给服务器（Client Replay），结果为新流量记录。 */
  async function replayFlow(targetFlow) {
    const f = targetFlow || getSelected();
    if (!f) return;
    if (!canReplayFlow(f)) {
      toast("该流量不支持重放（WebSocket/TCP/TLS失败/流式透传流量不可重放）", "error");
      return;
    }
    const res = await call("mitm", "replay_flow", f.id);
    if (!res.ok) toast(res.message, "error");
    else toast("重放请求已发送，结果见新流量记录", "success", 1500);
  }

  async function passFlow(payload, targetFlow) {
    const f = targetFlow || getSelected();
    if (!f) return;
    // 详情区按钮保持原逻辑：按当前所在 tab 推断阶段；行内按钮按流量自带阶段（缺失时兜底同规则）
    const stage = targetFlow
      ? (f.breakpoint_stage === "response" ? "response" : "request")
      : (detailTab === "response" ? "response" : "request");
    const res = await call("mitm", "continue_flow", f.id, stage, payload);
    if (!res.ok) toast(res.message, "error");
    else toast("断点已放行", "success", 1500);
  }

  /** 断点编辑弹窗：可编辑请求/响应体后放行。 */
  function openBreakpointEditor(flow) {
    const stage = detailTab === "response" ? "response" : "request";
    const headersArea = el("textarea", { class: "input mono", rows: 8, style: "width:100%" });
    headersArea.value = flow[`${stage}_headers`] || "";
    const bodyArea = el("textarea", { class: "input mono", rows: 8, style: "width:100%" });
    bodyArea.value = flow[`${stage}_body`] || "";
    // 大 Body 展示文本已被截断：后台按需取完整内容回填编辑框，避免"编辑放行"把截断文本当完整 Body 覆盖原值
    let bodyFullLoaded = !flow[`${stage}_body_truncated`];
    if (!bodyFullLoaded) {
      call("mitm", "decode_flow_body", flow.id, stage, "auto").then((res) => {
        if (res.ok) { bodyArea.value = res.body; bodyFullLoaded = true; }
      });
    }
    const statusInput = textInput(String(flow.status_code || ""), { type: "number", style: "width:100px" });
    const body = el(
      "div", {},
      el("div", { class: "form-section", text: `编辑${stage === "request" ? "请求" : "响应"}（放行时生效）` }),
      el("div", { class: "hint", text: "headers / body 为文本编辑，空则保持原值" }),
      // 截断 Body 场景：完整内容后台加载中，加载完成前放行会以截断文本覆盖原值，需阻止
      bodyFullLoaded ? null : el("div", { class: "hint warn", text: "大 Body 完整内容正在后台加载，加载完成前请勿放行" }),
      el("div", { class: "sub-label", text: "Headers" }), headersArea,
      stage === "response" ? el("div", { class: "form-row" }, el("label", { text: "状态码" }), statusInput) : null,
      el("div", { class: "sub-label", text: "Body" }), bodyArea
    );
    openModal({
      title: "断点编辑", body, wide: true,
      footer: el("button", {
        class: "btn primary", text: "继续放行",
        onclick: async () => {
          if (!bodyFullLoaded) return toast("大 Body 完整内容尚未加载完成，请稍候再放行", "error");
          const payload = { headers: headersArea.value, body: bodyArea.value };
          if (stage === "response") payload.status_code = Number(statusInput.value || 0);
          const res = await call("mitm", "continue_flow", flow.id, stage, payload);
          toast(res.message || (res.ok ? "断点已放行" : "放行失败"), res.ok ? "success" : "error");
        },
      }),
    });
  }

  // ===== 设置弹窗 =====
  btnSettings.addEventListener("click", () => {
    const c = config || {};
    const { helpTip } = window.QTR;

    // 带问号提示的表单标签：点击“?”显示字段说明
    const labelWith = (label, tip) => {
      const node = el("label", { class: "sub", style: "display:inline-flex;align-items:center;gap:4px;flex:none" }, label);
      if (tip) node.append(helpTip(tip));
      return node;
    };
    const textArea = (value, rows, placeholder) => {
      const area = el("textarea", { class: "input mono", rows, placeholder, style: "flex:1;box-sizing:border-box" });
      area.value = value || "";
      return area;
    };
    // 读取 checkbox 组件（外层 label 包裹 input）的勾选状态
    const isChecked = (box) => box.querySelector("input").checked;

    /**
     * 标签式规则编辑器（Clash 风格）：每条规则一个可删除 chip。
     * 输入框回车 / 逗号添加，支持逗号或换行批量粘贴；对外仍以逗号分隔
     * 字符串提交，保持与后端解析口径一致。
     */
    const tagEditor = (initialValue, placeholder) => {
      const values = [];
      const seen = new Set();
      const wrap = el("div", { class: "tag-editor" });
      const input = el("input", {
        class: "input tag-input",
        type: "text",
        placeholder: placeholder || "输入后回车添加，支持逗号/换行粘贴",
      });

      const render = () => {
        [...wrap.children].forEach((node) => { if (node !== input) node.remove(); });
        values.forEach((value, index) => {
          const removeBtn = el("button", {
            class: "tag-chip-remove", type: "button", text: "×", title: "删除该规则",
            onclick: (e) => {
              e.stopPropagation();
              seen.delete(value.toLowerCase());
              values.splice(index, 1);
              render();
            },
          });
          wrap.insertBefore(
            el("span", { class: "tag-chip" }, el("span", { text: value }), removeBtn),
            input,
          );
        });
        if (input.parentNode !== wrap) wrap.append(input);
      };

      const add = (raw) => {
        let changed = false;
        for (const part of String(raw || "").split(/[,\n]/)) {
          const value = part.trim();
          if (!value) continue;
          const key = value.toLowerCase();
          if (seen.has(key)) continue;
          seen.add(key);
          values.push(value);
          changed = true;
        }
        if (changed) render();
        input.value = "";
      };

      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === ",") {
          e.preventDefault();
          add(input.value);
        } else if (e.key === "Backspace" && !input.value && values.length) {
          const removed = values.pop();
          seen.delete(removed.toLowerCase());
          render();
        }
      });
      // 粘贴含逗号/换行的多值：直接拆分添加，避免整段变成一个 chip
      input.addEventListener("paste", (e) => {
        const text = e.clipboardData && e.clipboardData.getData("text");
        if (text && /[,\n]/.test(text)) {
          e.preventDefault();
          add(text);
        }
      });
      // 失焦时把未回车的内容也收进来，避免用户以为已保存
      input.addEventListener("blur", () => { if (input.value.trim()) add(input.value); });

      wrap.append(input);
      add(initialValue);
      return { node: wrap, getValue: () => values.join(","), getList: () => [...values] };
    };

    // ---- 基础配置 ----
    const portInput = textInput(String(c.port ?? 9080), { type: "number", style: "width:120px" });
    const webPortInput = textInput(String(c.web_port ?? 9081), { type: "number", style: "width:120px" });
    const recordLimitInput = textInput(String(c.flow_record_limit ?? FLOW_LIMIT_DEFAULT), { type: "number", style: "width:120px" });
    // 内存保留上限（可配置，实时生效）：重放/查看完整 Body/存为 Mock 依赖这份内存数据
    const liveMaxCountInput = textInput(String(c.live_flow_max_count ?? 200), { type: "number", style: "width:120px" });
    const liveMaxBytesInput = textInput(String(c.live_flow_max_bytes_mb ?? 256), { type: "number", style: "width:120px" });
    const startupModeSelect = select(
      [{ value: "dump", label: "dump（应用内展示）" }, { value: "web", label: "web（mitmweb 页面）" }],
      c.startup_mode || "dump");
    const webOpenBrowserBox = checkbox("启动后打开浏览器", !!c.web_open_browser);
    const webShowInAppBox = checkbox("Web 模式下同步显示到应用界面", c.web_show_in_app !== false);
    // 代理模式即 mitmproxy 的 mode：local 表示只拦截指定应用进程，其他为 mitmproxy 原生模式
    const proxyModelSelect = select(
      ["local", "regular", "wireguard", "socks5", "dns"].map((m) => ({ value: m, label: m })),
      c.proxy_model || "local");
    const proxyModelValueInput = textInput(String(c.proxy_model_value || ""), {
      placeholder: "输入或选择要拦截的应用进程名，如 CPOS-DF.exe",
      style: "flex:1",
      list: "qtr-mitm-process-options",
    });
    // 进程下拉数据源：datalist 保证仍可手动输入，选项供下拉选择（与旧版可编辑下拉一致）
    const processOptions = el("datalist", { id: "qtr-mitm-process-options" });
    let processListLoaded = false;
    const loadProcessOptions = async () => {
      const res = await call("mitm", "list_processes");
      if (!res.ok) return toast(res.message, "error");
      clear(processOptions);
      for (const name of res.processes || []) {
        processOptions.append(el("option", { value: name }));
      }
      processListLoaded = true;
      toast(`已加载 ${processOptions.children.length} 个进程`, "success", 1500);
    };
    // 首次点击输入框自动加载进程列表，之后可用「加载」按钮手动刷新
    proxyModelValueInput.addEventListener("mousedown", () => {
      if (!processListLoaded) loadProcessOptions();
    });
    const configDirInput = textInput(String(c.mitmproxy_config_dir || ""), {
      placeholder: "留空使用 C:\\Users\\<用户名>\\.mitmproxy",
      style: "flex:1",
    });
    // 证书路径留空时后端按 默认目录 下的 mitmproxy-ca-cert.cer 解析，占位符展示实际生效路径
    const certPathInput = textInput(String(c.cert_path || ""), {
      placeholder: defaultCertPath ? `留空使用默认证书：${defaultCertPath}` : "留空使用默认证书路径",
      style: "flex:1",
    });
    const sslInsecureBox = checkbox("忽略 SSL 校验（目标服务证书无效时仍抓包）", !!c.ssl_insecure);
    // 自定义脚本列表工作副本：管理弹窗内增删改启停先落副本，「保存配置」统一提交；
    // mitmproxy ScriptLoader 按启用条目热加载/卸载（脚本文件变更也会自动重载）
    const scriptEntries = Array.isArray(c.script_entries) ? JSON.parse(JSON.stringify(c.script_entries)) : [];
    // 上游连接级配置：mTLS 客户端证书与上游校验 CA（mitmproxy 每次上游握手读取，热生效）
    const clientCertsInput = textInput(String(c.client_certs_path || ""), {
      placeholder: "留空不使用，如 D:\\certs\\client.pem 或目录",
      style: "flex:1",
    });
    const upstreamCaInput = textInput(String(c.upstream_verify_ca_path || ""), {
      placeholder: "留空不使用，如 D:\\certs\\internal-root-ca.pem",
      style: "flex:1",
    });

    // 启动方式联动：仅 web 模式下可配置浏览器/应用内展示
    const syncStartupMode = () => {
      const isWeb = startupModeSelect.value === "web";
      webOpenBrowserBox.querySelector("input").disabled = !isWeb;
      webShowInAppBox.querySelector("input").disabled = !isWeb;
    };
    startupModeSelect.addEventListener("change", syncStartupMode);
    // 代理模式联动：仅 local 模式需要指定拦截的应用进程
    const proxyValueRow = el("div", { class: "form-row" },
      labelWith("拦截应用", "仅代理模式为 local 时生效：输入或从下拉中选择要拦截的本机应用进程名（不区分大小写），如 CPOS-DF.exe。点击输入框自动加载进程列表，「加载」按钮可手动刷新。"),
      proxyModelValueInput,
      processOptions,
      el("button", { class: "btn small", text: "加载", title: "刷新系统进程列表", onclick: () => loadProcessOptions() }));
    const syncProxyModel = () => { proxyValueRow.style.display = proxyModelSelect.value === "local" ? "" : "none"; };
    proxyModelSelect.addEventListener("change", syncProxyModel);

    // ---- Mock 与请求改写 ----
    const mockEnabledBox = checkbox("启用 Mock", !!c.is_mock);
    const mockServerInput = textInput(String(c.mock_server || ""), {
      placeholder: "Mock 服务地址，如 https://example.com/hrm/mock",
      style: "flex:1",
    });
    const addHeadersArea = textArea(c.add_headers, 3, "每行一个，格式：Content-Type=application/json");
    const addBodyArea = textArea(c.add_body, 3, "Mock 请求附加的 Body 文本，通常为 JSON");

    // ---- 本地文件 Mock 规则 ----
    // 规则值直接指向本地文件，命中后返回文件内容，不探测远程 mock；
    // 适合十几 MB 级别的大响应模板（不宜入库的场景）。
    // 设置表单只保留总开关与「管理本地规则」入口，列表与增删改在管理弹窗内进行。
    const localMockEnabledBox = checkbox("启用本地文件 Mock", !!c.local_mock_enabled);
    // 深拷贝一份工作副本：管理弹窗内的增删改先落工作副本，「保存配置」时统一提交
    const localMockRules = Array.isArray(c.local_mock_rules) ? JSON.parse(JSON.stringify(c.local_mock_rules)) : [];

    // 打开单条规则编辑弹窗；done 回调带回编辑后的规则对象（含 id）
    const openRuleEditor = (rule, done) => {
      const r = rule || {};
      const nameInput = textInput(String(r.name || ""), { placeholder: "规则名，如 获取套餐商品", style: "flex:1" });
      const matchTypeSelect = select(
        [
          { value: "contains", label: "包含（子串）" },
          { value: "exact", label: "精确匹配" },
          { value: "prefix", label: "前缀匹配" },
          { value: "regex", label: "正则匹配" },
        ],
        r.match_type || "contains");
      const methodSelect = select(
        ["ANY", "GET", "POST", "PUT", "DELETE", "PATCH"].map((m) => ({ value: m, label: m === "ANY" ? "ANY（不限）" : m })),
        (r.method || "ANY").toUpperCase());
      const pathInput = textInput(String(r.path || ""), {
        placeholder: "匹配路径（不含 query），如 /pos/v6/goods/querySetMealGoods",
        style: "flex:1",
      });
      const statusCodeInput = textInput(String(r.status_code ?? 200), { type: "number", style: "width:100px" });
      const contentTypeSelect = select(
        [
          { value: "application/json", label: "JSON（application/json）" },
          { value: "text/html", label: "HTML（text/html）" },
          { value: "text/plain", label: "纯文本（text/plain）" },
          { value: "application/octet-stream", label: "二进制（application/octet-stream）" },
          { value: "application/xml", label: "XML（application/xml）" },
        ],
        r.content_type || "application/json");
      const extraHeadersArea = textArea(r.extra_headers, 2, "可选，每行一条响应头，格式 k=v 或 k: v");
      const delayInput = textInput(String(r.delay_ms ?? 0), { type: "number", style: "width:100px" });
      const filePathInput = textInput(String(r.file_path || ""), {
        placeholder: "响应体来源文件绝对路径",
        style: "flex:1",
      });
      const enabledBox = checkbox("启用该规则", r.enabled !== false);
      const filePickBtn = el("button", {
        class: "btn small", text: "选择文件",
        onclick: async () => {
          // choose_file 返回 {ok, path}，ok=false 表示用户取消或窗口不可用；
          // 过滤串只传一段：'|' 会拆成多个过滤器，第二段缺括号会被拼成非法描述导致 pywebview 抛错
          const res = await call("choose_file", "选择 Mock 响应文件", "所有文件 (*.*)");
          if (!res.ok) return;
          filePathInput.value = String(res.path || "");
        },
      });
      const body = el(
        "div", {},
        el("div", { class: "form-section", text: "匹配条件" }),
        el("div", { class: "form-row" }, labelWith("规则名", "仅用于列表辨识，不参与匹配。"), nameInput),
        el("div", { class: "form-row" },
          labelWith("匹配方式", "路径匹配口径：包含=路径含关键字；精确=完全相等；前缀=以关键字开头；正则=按正则表达式 search 匹配。均忽略大小写，query 不参与匹配。"),
          matchTypeSelect),
        el("div", { class: "form-row" }, labelWith("请求方法", "ANY 不限方法；选择具体方法时严格按大写比较。"), methodSelect),
        el("div", { class: "form-row" }, labelWith("路径", "要拦截的请求路径关键字。"), pathInput),
        el("div", { class: "form-section", text: "响应定义" }),
        el("div", { class: "form-row" },
          labelWith("状态码", "返回给客户端的 HTTP 状态码，默认 200。"), statusCodeInput),
        el("div", { class: "form-row" },
          labelWith("响应格式", "响应 Content-Type。文件内容不会做格式转换，按文件实际内容选择。"), contentTypeSelect),
        el("div", { class: "form-row" }, labelWith("附加响应头", "可选，追加到响应中的自定义头。Content-Type 以「响应格式」为准，此处同名配置会被忽略。"), extraHeadersArea),
        el("div", { class: "form-row" },
          labelWith("响应延迟(毫秒)", "命中后等待指定毫秒数再返回，模拟慢接口；0 不延迟。"), delayInput),
        el("div", { class: "form-row" }, labelWith("响应文件", "响应体直接读该文件内容，文件变更后下一次请求自动使用新内容。"), filePathInput, filePickBtn),
        el("div", { class: "form-row" }, enabledBox),
      );
      const editorModal = openModal({
        title: rule ? "编辑本地 Mock 规则" : "新增本地 Mock 规则", body,
        footer: el("button", {
          class: "btn primary", text: "确定",
          onclick: () => {
            const path = pathInput.value.trim();
            const filePath = filePathInput.value.trim();
            if (!path) return toast("路径不能为空", "error");
            if (!filePath) return toast("响应文件不能为空", "error");
            editorModal.close();
            done({
              id: r.id || `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
              name: nameInput.value.trim() || path,
              match_type: matchTypeSelect.value,
              method: methodSelect.value,
              path,
              status_code: Number(statusCodeInput.value || 200),
              content_type: contentTypeSelect.value,
              extra_headers: extraHeadersArea.value,
              delay_ms: Number(delayInput.value || 0),
              file_path: filePath,
              enabled: isChecked(enabledBox),
            });
          },
        }),
      });
    };

    // 打开「管理本地规则」弹窗：规则列表、新增/编辑/删除/启停都在弹窗内操作，
    // 变更实时写回 localMockRules 工作副本，最终随设置弹窗「保存配置」统一提交生效。
    const openRulesManager = () => {
      const rulesTableWrap = el("div", {});
      const countLabel = el("span", { class: "sub", text: "" });
      const syncCount = () => {
        countLabel.textContent = `共 ${localMockRules.length} 条规则（变更将在设置弹窗点「保存配置」后生效）`;
      };
      const renderRulesTable = () => {
        clear(rulesTableWrap);
        syncCount();
        if (!localMockRules.length) {
          rulesTableWrap.append(el("div", { class: "sub", text: "暂无规则。新增规则后，命中请求将直接返回本地文件内容，不再请求远程 Mock 服务。" }));
          return;
        }
        const table = el("table", { class: "rules-table" });
        table.append(el("tr", {},
          el("th", { text: "状态" }), el("th", { text: "规则名" }),
          el("th", { text: "匹配" }), el("th", { text: "路径" }),
          el("th", { text: "状态码" }), el("th", { text: "响应文件" }),
          el("th", { text: "操作" })));
        localMockRules.forEach((rule, index) => {
          const enableBtn = el("button", {
            class: "btn small", text: rule.enabled === false ? "启用" : "停用",
            title: rule.enabled === false ? "当前已停用，点击启用" : "当前已启用，点击停用",
            onclick: () => { rule.enabled = rule.enabled === false; renderRulesTable(); },
          });
          const editBtn = el("button", {
            class: "btn small", text: "编辑",
            onclick: () => openRuleEditor(rule, (updated) => {
              localMockRules[index] = updated;
              renderRulesTable();
            }),
          });
          const delBtn = el("button", {
            class: "btn small", text: "删除",
            onclick: () => {
              const confirmModal = openModal({
                title: "删除确认",
                body: el("div", { text: `确定删除规则「${rule.name || rule.path}」？` }),
                footer: [
                  el("button", { class: "btn", text: "取消", onclick: () => confirmModal.close() }),
                  el("button", {
                    class: "btn primary", text: "删除",
                    onclick: () => {
                      localMockRules.splice(index, 1);
                      renderRulesTable();
                      confirmModal.close();
                    },
                  }),
                ],
              });
            },
          });
          table.append(el("tr", {},
            el("td", {}, el("span", { class: "chip" + (rule.enabled === false ? "" : " ok"), text: rule.enabled === false ? "停用" : "启用" })),
            el("td", { text: rule.name || "-", title: rule.name || "" }),
            el("td", { text: `${rule.method || "ANY"} ${rule.match_type || "contains"}`, title: `${rule.method || "ANY"} ${rule.match_type || "contains"}` }),
            el("td", { class: "mono", text: rule.path || "-", title: rule.path || "" }),
            el("td", { text: String(rule.status_code ?? 200) }),
            el("td", { class: "mono", text: rule.file_path || "-", title: rule.file_path || "" }),
            el("td", {}, enableBtn, " ", editBtn, " ", delBtn)));
        });
        rulesTableWrap.append(table);
      };
      renderRulesTable();
      const addBtn = el("button", {
        class: "btn small primary", text: "新增规则",
        onclick: () => openRuleEditor(null, (rule) => { localMockRules.push(rule); renderRulesTable(); }),
      });
      openModal({
        title: "管理本地 Mock 规则", body: el("div", {}, countLabel, rulesTableWrap),
        modalClass: "rules-modal", // 90% 主窗口宽：表格列多（路径/文件完整展示）需要更宽空间
        footer: addBtn,
      });
    };
    const manageRulesBtn = el("button", {
      class: "btn", text: "管理本地规则",
      title: "打开本地 Mock 规则列表，进行新增、编辑、删除与启停",
      onclick: openRulesManager,
    });

    // ---- 自定义脚本（mitmproxy scripts 机制，列表式管理）----
    // 单条脚本编辑弹窗：路径（支持选择文件）+ 备注 + 启停；done 回调带回编辑结果
    const openScriptEditor = (entry, done) => {
      const e = entry || {};
      const pathInput = textInput(String(e.path || ""), {
        placeholder: "脚本文件绝对路径（.py）",
        style: "flex:1",
      });
      // 从已登记脚本条目复制路径与备注（新增引用同一脚本文件时使用）
      const existingSelect = scriptEntries.length
        ? select(
            [{ value: "", label: "从已登记脚本选择…" }].concat(
              scriptEntries.map((s, i) => ({
                value: String(i),
                label: `${s.remark || s.path}（${s.enabled === false ? "停用" : "启用"}）`,
              })),
            ),
            "",
          )
        : null;
      if (existingSelect) {
        existingSelect.addEventListener("change", () => {
          const idx = Number(existingSelect.value);
          const source = scriptEntries[idx];
          if (!source) return;
          pathInput.value = String(source.path || "");
          if (!remarkInput.value.trim()) remarkInput.value = String(source.remark || "");
        });
      }
      const pickBtn = el("button", {
        class: "btn small", text: "选择已有文件",
        // 过滤串只能传一段且必须带括号（pywebview 约定，多段经 | 拆分后每段都要有括号）
        onclick: async () => {
          const res = await call("choose_file", "选择 mitmproxy 脚本", "Python 脚本 (*.py)");
          if (!res || !res.ok) {
            if (res && res.message) toast(res.message, "error");
            return;
          }
          pathInput.value = String(res.path || "");
        },
      });
      // 新建脚本：选目录 + 文件名，写入内置模板后回填路径
      const createBtn = el("button", {
        class: "btn small", text: "新建脚本",
        onclick: async () => {
          const dirRes = await call("choose_dir", "选择脚本保存目录");
          if (!dirRes || !dirRes.ok) return;
          const dir = String(dirRes.path || "").replace(/[\\/]+$/, "");
          const nameInput = textInput("my_script.py", { placeholder: "文件名（.py 结尾）", style: "flex:1" });
          const nameModal = openModal({
            title: "新建脚本文件",
            body: el("div", {},
              el("div", { class: "form-row" }, el("label", { text: "保存目录" }), el("span", { class: "mono small", text: dir })),
              el("div", { class: "form-row" }, el("label", { text: "文件名" }), nameInput),
              el("div", { class: "hint", text: "将以内置模板创建文件（慢请求日志 + 条件加头示例），创建后可直接编辑内容。" })),
            footer: el("button", {
              class: "btn primary", text: "创建",
              onclick: async () => {
                const name = nameInput.value.trim();
                if (!name || !name.toLowerCase().endsWith(".py")) {
                  return toast("文件名必须以 .py 结尾", "error");
                }
                const newPath = `${dir}\\${name}`;
                const res = await call("mitm", "save_script_file", newPath, SCRIPT_TEMPLATE, false);
                if (!res.ok) return toast(res.message, "error");
                nameModal.close();
                pathInput.value = res.path;
                toast("脚本文件已创建", "success");
              },
            }),
          });
        },
      });
      const remarkInput = textInput(String(e.remark || ""), {
        placeholder: "备注，仅用于列表辨识，如 加调试头脚本",
        style: "flex:1",
      });
      const enabledBox = checkbox("启用该脚本", e.enabled !== false);
      // 脚本内容编辑区：点「编辑内容」读取文件回填，保存写回（覆盖）
      const contentArea = el("textarea", { class: "input mono", rows: 14, style: "width:100%" });
      const contentWrap = el("div", { style: "display:none" },
        el("div", { class: "form-section", text: "脚本内容" }),
        el("div", { class: "hint", text: "编辑后点「保存内容」写回文件；保存后 mitmproxy 会自动重载脚本。" }),
        contentArea,
        el("div", { class: "form-row", style: "margin-top:6px" },
          el("button", {
            class: "btn small primary", text: "保存内容",
            onclick: async () => {
              const path = pathInput.value.trim();
              if (!path) return toast("请先填写脚本路径", "error");
              const res = await call("mitm", "save_script_file", path, contentArea.value, true);
              toast(res.ok ? "脚本内容已保存" : res.message, res.ok ? "success" : "error");
            },
          })),
      );
      const editContentBtn = el("button", {
        class: "btn small", text: "编辑内容",
        onclick: async () => {
          const path = pathInput.value.trim();
          if (!path) return toast("请先选择或填写脚本路径", "error");
          const res = await call("mitm", "read_script_file", path);
          if (!res.ok) return toast(res.message, "error");
          contentArea.value = String(res.content || "");
          contentWrap.style.display = "";
        },
      });
      const body = el(
        "div", {},
        el("div", { class: "form-section", text: "脚本定义" }),
        existingSelect ? el("div", { class: "form-row" }, labelWith("从已登记脚本选择", "复制已有条目的路径与备注（引用同一脚本文件，可再编辑）。"), existingSelect) : null,
        el("div", { class: "form-row" },
          labelWith("脚本文件", "mitmproxy 附加脚本（.py），模块级 addons 列表会被加载；脚本文件变更自动重载，无需重启代理。可从已登记脚本选择、选择已有文件、或新建脚本（内置模板落盘）。"),
          pathInput, pickBtn, createBtn, editContentBtn),
        el("div", { class: "form-row" }, labelWith("备注", "仅用于列表辨识，不传给代理内核。"), remarkInput),
        el("div", { class: "form-row" }, enabledBox),
        contentWrap,
      );
      const editorModal = openModal({
        title: entry ? "编辑脚本" : "新增脚本", body, wide: true,
        footer: el("button", {
          class: "btn primary", text: "确定",
          onclick: () => {
            const path = pathInput.value.trim();
            if (!path) return toast("脚本路径不能为空", "error");
            editorModal.close();
            done({
              id: e.id || `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
              path,
              remark: remarkInput.value.trim(),
              enabled: isChecked(enabledBox),
            });
          },
        }),
      });
    };

    // 脚本列表管理弹窗：列表（路径/备注/启停）+ 新增/编辑/删除/启停，变更写回工作副本
    const openScriptsManager = () => {
      const tableWrap = el("div", {});
      const countLabel = el("span", { class: "sub", text: "" });
      const syncCount = () => {
        countLabel.textContent = `共 ${scriptEntries.length} 条（变更将在设置弹窗点「保存配置」后生效）`;
      };
      const renderTable = () => {
        clear(tableWrap);
        syncCount();
        if (!scriptEntries.length) {
          tableWrap.append(el("div", { class: "sub", text: "暂无脚本。新增脚本后，mitmproxy 会自动加载并在脚本变更时热重载。" }));
          return;
        }
        const table = el("table", { class: "kv-table", style: "width:100%" });
        table.append(el("tr", {},
          el("th", { text: "状态" }), el("th", { text: "脚本文件" }),
          el("th", { text: "备注" }), el("th", { text: "操作" })));
        scriptEntries.forEach((entry, index) => {
          const enableBtn = el("button", {
            class: "btn small", text: entry.enabled === false ? "启用" : "停用",
            onclick: () => { entry.enabled = entry.enabled === false; renderTable(); },
          });
          const editBtn = el("button", {
            class: "btn small", text: "编辑",
            onclick: () => openScriptEditor(entry, (updated) => {
              scriptEntries[index] = updated;
              renderTable();
            }),
          });
          const delBtn = el("button", {
            class: "btn small", text: "删除",
            onclick: () => {
              const confirmModal = openModal({
                title: "删除确认",
                body: el("div", { text: `确定删除脚本「${entry.remark || entry.path}」？` }),
                footer: [
                  el("button", { class: "btn", text: "取消", onclick: () => confirmModal.close() }),
                  el("button", {
                    class: "btn primary", text: "删除",
                    onclick: () => { scriptEntries.splice(index, 1); renderTable(); confirmModal.close(); },
                  }),
                ],
              });
            },
          });
          table.append(el("tr", {},
            el("td", {}, el("span", { class: "chip" + (entry.enabled === false ? "" : " ok"), text: entry.enabled === false ? "停用" : "启用" })),
            el("td", { class: "mono small", text: entry.path || "-", title: entry.path || "" }),
            el("td", { class: "small", text: entry.remark || "-" }),
            el("td", {}, enableBtn, " ", editBtn, " ", delBtn)));
        });
        tableWrap.append(table);
      };
      renderTable();
      const addBtn = el("button", {
        class: "btn small primary", text: "新增脚本",
        onclick: () => openScriptEditor(null, (entry) => { scriptEntries.push(entry); renderTable(); }),
      });
      openModal({
        title: "管理自定义脚本", body: el("div", {}, countLabel, tableWrap), wide: true,
        footer: addBtn,
      });
    };
    const manageScriptsBtn = el("button", {
      class: "btn", text: "管理脚本",
      title: "打开自定义脚本列表，进行新增、编辑、删除与启停",
      onclick: openScriptsManager,
    });

    // ---- 过滤与拦截（开关与配置内容同行展示）----
    // 断点拦截已外移到页面工具栏（快捷操作），此处不再重复提供
    const openIncludeBox = checkbox("启用包含规则", !!c.open_include);
    const includeEditor = tagEditor(c.include, "输入路径后回车添加，如 /hrm/token");
    const openExcludeBox = checkbox("启用排除规则", !!c.open_exclude);
    const excludeEditor = tagEditor(c.exclude, "输入路径后回车添加，如 /hrm/heartbeat");
    const flowFilterEnabledBox = checkbox("启用流量过滤", !!c.flow_filter_enabled);
    const flowFilterEditor = tagEditor(
      c.flow_filter_pattern,
      "输入规则后回车添加：.png 后缀 / /health 路径 / feishu.cn 域名（域名规则按 host 匹配，连接仍正常解密；需连接级直通用「直通域名」）");
    const flowFilterRecordBox = checkbox("过滤流量记录到列表", !!c.flow_filter_record);
    flowFilterRecordBox.title = "开启后命中过滤规则的流量仍显示在列表（带「滤」徽标，仅展示不参与断点/延迟/Mock）";

    // ---- 流量文件录制（save_stream_file，Save addon 热生效）----
    // 开启后流量实时写入文件供「从文件回放」；关闭即收尾落盘（Save addon 原生行为）
    const recordEnabledBox = checkbox("启用流量文件录制", !!c.record_to_file_enabled);
    recordEnabledBox.title = "开启后抓到的流量实时写入下方文件（mitmproxy 二进制格式），供「从文件回放」使用";
    const recordPathInput = textInput(String(c.record_to_file_path || ""), {
      placeholder: "录制文件完整路径，如 D:\\records\\test.flows（手动输入，目录需已存在）",
      style: "flex:1",
    });
    // 录制详情行：开关关闭时置灰但不清空路径（切回恢复原值）
    const recordDetailRows = el("div", { class: "form-row" },
      labelWith("录制文件", "流量录制文件完整路径（.flows 后缀便于辨识，所在目录需已存在）。运行中开启/修改路径立即生效；关闭开关停止写入并落盘收尾。注意文件随录制持续增长，长期开启注意磁盘占用。"),
      recordPathInput);
    const syncRecordRows = () => {
      const enabled = isChecked(recordEnabledBox);
      recordPathInput.disabled = !enabled;
    };
    recordEnabledBox.addEventListener("change", () => {
      syncRecordRows();
      if (isChecked(recordEnabledBox) && !recordPathInput.value.trim()) {
        toast("请先填写录制文件路径", "warn");
      }
    });

    // ---- 流式透传 ----
    // 大请求/响应体不整包缓冲、边收边转发；命中流量 Body 不可见（用户已确认的取舍）。
    const spCfg = c.stream_passthrough || {};
    const spEnabledBox = checkbox("启用流式透传", !!spCfg.enabled);
    spEnabledBox.title = "开启后超过阈值或命中文件类型的请求/响应体不整包缓冲，边收边转发；该类流量 Body 在详情中不可见";
    const spThresholdInput = textInput(String(spCfg.size_threshold_mb ?? 1), { type: "number", step: "0.1", style: "width:110px" });
    const spFileTypesBox = checkbox("文件类类型全部透传", spCfg.file_types_enabled !== false);
    const spFileTypesArea = textArea(spCfg.file_types, 2, "逗号或换行分隔关键词，与 Content-Type 做子串匹配，如 video/,application/zip");
    const spRequestBox = checkbox("请求侧（上传）透传", spCfg.stream_request !== false);
    const spResponseBox = checkbox("响应侧（下载）透传", spCfg.stream_response !== false);
    // 主开关联动：仅启用透传时展示细化配置（隐藏字段不清空，切回恢复原值）
    const spDetailRows = el("div", {},
      el("div", { class: "form-row" },
        labelWith("体积阈值(MB)", "Content-Length 超过该值的请求/响应体直接透传；分块传输（无 Content-Length）仅类型命中时透传。"),
        spThresholdInput),
      el("div", { class: "form-row" },
        labelWith("文件类类型", "命中关键词的 Content-Type 不分大小直接透传，适合视频/安装包下载与 multipart 大文件上传。"),
        spFileTypesBox),
      el("div", { class: "form-row" }, spFileTypesArea),
      el("div", { class: "form-row" }, labelWith("生效方向", "分别控制大文件上传（请求体）与下载（响应体）是否透传。"), spRequestBox, spResponseBox),
    );
    const syncStreamPassthrough = () => {
      spDetailRows.style.display = isChecked(spEnabledBox) ? "" : "none";
    };
    spEnabledBox.addEventListener("change", syncStreamPassthrough);

    // ---- WebSocket 监控 ----
    // 帧级流量在 UI 展示 + 消息条数上限；只影响查看，不影响连接转发。
    const wsCfg = c.websocket_monitor || {};
    const wsEnabledBox = checkbox("UI 展示 WebSocket 消息", wsCfg.enabled !== false);
    wsEnabledBox.title = "开启后 WebSocket 帧级消息在流量列表与详情中展示（旁路记录，不影响连接）";
    const wsLimitInput = textInput(String(wsCfg.message_limit ?? 500), { type: "number", style: "width:110px" });

    // ---- 直通域名（TLS 层）----
    // 命中的连接不解密不缓冲原样转发，用于证书固定等无法解密的应用；热生效（运行中经 ignore_hosts 更新，免重启）。
    const ptEnabledBox = checkbox("启用直通域名", !!c.passthrough_enabled);
    ptEnabledBox.title = "开启后清单中的域名/IP 整条连接不解密，流量列表不可见；Mock/断点/流量过滤全部无效";
    const ptDomainsArea = textArea(c.passthrough_domains, 2, "逗号或换行分隔；域名自动含全部子域，也支持 *.example.com、IP 字面量，如 pinned.example.com,10.1.2.3");
    const ptTcpVisibleBox = checkbox("直通连接可见性（TCP 占位行）", !!c.passthrough_tcp_visible);
    ptTcpVisibleBox.title = "开启后直通域名改走 TCP 透传：仍不解密，但列表显示 TCP 占位行（域名/端口/字节数）";
    const ptDetailRows = el("div", {},
      el("div", { class: "form-row" },
        labelWith("直通域名清单", "在 TLS 握手前按目标域名（SNI）或 IP 匹配——无法按数据类型判断，此时内容还是密文。命中后连接原样转发：不解密、不缓冲，流量列表不可见，Mock/断点/流量过滤全部不生效。典型场景：证书固定(certificate pinning)、mTLS 等开启代理后握手失败的应用。保存配置后立即生效（运行中免重启）。"),
        ptDomainsArea),
      el("div", { class: "form-row" },
        labelWith("直通连接可见性", "开启后直通域名改走 TCP 透传通道：仍不解密、不可 Mock，但列表会显示 TCP 占位行（域名/端口/字节数，带「TCP」标记），用于确认直通连接的活跃情况；每条连接最多保留 500 条消息记录（仅影响统计展示）。关闭时走最轻路径，列表完全不可见。"),
        ptTcpVisibleBox),
    );
    const syncPassthroughDomains = () => {
      ptDetailRows.style.display = isChecked(ptEnabledBox) ? "" : "none";
    };
    ptEnabledBox.addEventListener("change", syncPassthroughDomains);

    // ---- 拦截白名单（TLS 层，allow_hosts）----
    // 与直通域名同层反向：仅白名单内解密抓包，其余全部直通；判定顺序 allow 优先于 ignore。
    const allowEnabledBox = checkbox("启用拦截白名单", !!c.intercept_allow_enabled);
    allowEnabledBox.title = "开启后仅清单中的域名/IP 被解密抓包，其余连接全部直通（不解密不记录）";
    const allowDomainsArea = textArea(c.intercept_allow_domains, 2, "逗号或换行分隔；域名自动含全部子域，也支持 *.example.com、IP 字面量，如 api.example.com,*.uat.example.com");
    const allowDetailRows = el("div", {},
      el("div", { class: "form-row" },
        labelWith("白名单清单", "TLS 握手前按目标域名（SNI）或 IP 匹配，口径与「直通域名」一致。开启后：白名单内正常解密抓包（Mock/断点可用），白名单外连接全部直通、列表不可见——与直通域名的判定顺序为 allow 优先，两者组合可实现「白名单内再排除」。适合机器/进程流量杂、只关心少数域名的场景。保存配置后立即生效（运行中免重启）。"),
        allowDomainsArea),
    );
    const syncAllowDomains = () => {
      allowDetailRows.style.display = isChecked(allowEnabledBox) ? "" : "none";
    };
    allowEnabledBox.addEventListener("change", syncAllowDomains);

    // ---- 请求净化（缓存与压缩）----
    // mitmproxy 自带 anticache/anticomp addon：剥条件缓存头 / 剥 Accept-Encoding，热生效。
    const anticacheBox = checkbox("剥除缓存条件头", !!c.anticache_enabled);
    anticacheBox.title = "剥掉 If-Modified-Since / If-None-Match 等条件请求头，强制服务器返回完整响应";
    const anticompBox = checkbox("禁用响应压缩", !!c.anticomp_enabled);
    anticompBox.title = "改写 Accept-Encoding，让服务器返回未压缩明文";

    // ---- 粘性 Cookie（StickyCookie addon，热生效）----
    // 命中过滤表达式的请求，服务器下发的 Set-Cookie 自动回填到后续同域请求（重放时自动续登录态）
    const stickyCookieBox = checkbox("启用粘性 Cookie", !!c.sticky_cookie_enabled);
    stickyCookieBox.title = "服务器下发的 Set-Cookie 自动回填到后续同域请求，重放/回放时自动续登录态";
    const stickyCookieArea = textArea(c.sticky_cookie_filter, 2, "过滤表达式（留空匹配全部请求）：~d api.example.com、~u /api/ 等，可用 & | ! 组合");
    // 开关联动：关闭时表达式置灰但不清空（切回恢复原值）
    const stickyCookieDetailRows = el("div", { class: "form-row" },
      labelWith("Cookie 作用范围", "仅命中表达式的请求参与粘性 Cookie；留空匹配全部请求。表达式语法同断点过滤：~d 域名、~u 路径、~m 方法等。"),
      stickyCookieArea);
    const syncStickyCookie = () => { stickyCookieArea.disabled = !isChecked(stickyCookieBox); };
    stickyCookieBox.addEventListener("change", syncStickyCookie);

    // ---- 规则化改写（内核层，先于断点与 Mock）----
    const modifyHeadersArea = textArea(c.modify_headers_rules, 3, "每行一条，以分隔符开头：/头部名/值 或 |过滤表达式|头部名|值；值留空删除该头。例：/X-Debug/1");
    const modifyBodyArea = textArea(c.modify_body_rules, 3, "每行一条，以分隔符开头：/正则/替换文本；支持 \\1 组引用与 @文件路径");

    // ---- 本地目录映射（map_local，内核层先于 Mock 链路）----
    const mapLocalArea = textArea(c.map_local_rules, 3, "每行一条，以分隔符开头：|过滤表达式|URL正则|本地目录 或 |URL正则|本地文件。例：|~u cdn.example.com|D:\\local\\static");

    // ---- 处理链路与优先级表（弹窗首屏）----
    // 交互设计：一眼看清每个配置作用在链路哪个环节、先命中先生效、命中后哪些环节不再执行；
    // 下方分组即按该顺序排列，组名标注作用层。
    const chainNote = el("div", { class: "hint", text: "一条请求自上而下经过以下环节，先命中的环节生效后不再进入后续环节；下方分组即按此顺序排列，组名标注作用层。" });
    const chainTable = el("table", { class: "kv-table chain-table", style: "width:100%" },
      el("tr", {}, el("th", { text: "顺序" }), el("th", { text: "环节（作用层）" }), el("th", { text: "配置位置" }), el("th", { text: "命中后效果" })),
      el("tr", {}, el("td", { text: "0" }),
        el("td", { text: "直通域名 / 拦截白名单（TLS 连接层）" }), el("td", { text: "「直通域名」「拦截白名单」" }),
        el("td", { text: "直通=整条连接不解密不可见；白名单=仅清单内解密（判定顺序 allow 优先）" })),
      el("tr", {}, el("td", { text: "1" }),
        el("td", { text: "流量过滤（观察层）" }), el("td", { text: "「流量过滤」" }),
        el("td", { text: "正常解密转发，不参与断点/延迟/Mock；是否记录到列表由「过滤流量记录到列表」开关决定" })),
      el("tr", {}, el("td", { text: "2" }),
        el("td", { text: "请求净化（开关）" }), el("td", { text: "「请求净化」" }),
        el("td", { text: "剥缓存条件头 / 禁压缩：强制完整明文响应，不影响转发语义" })),
      el("tr", {}, el("td", { text: "3" }),
        el("td", { text: "规则化改写（内核层）" }), el("td", { text: "「规则化改写」" }),
        el("td", { text: "按规则改请求/响应头与 Body；先于断点与 Mock，断点/mock 看到的是改写后内容" })),
      el("tr", {}, el("td", { text: "4" }),
        el("td", { text: "本地目录映射（内核层）" }), el("td", { text: "「Mock 链路→本地目录映射」" }),
        el("td", { text: "URL 正则映射本地文件/目录并短路；先于 Mock 链路，不受 Mock 开关与包含/排除控制" })),
      el("tr", {}, el("td", { text: "5" }),
        el("td", { text: "断点拦截（支持 ~ 过滤表达式）" }), el("td", { text: "页面顶部工具栏" }),
        el("td", { text: "请求/响应暂停等待人工处理，放行后继续后续环节" })),
      el("tr", {}, el("td", { text: "6" }),
        el("td", { text: "Mock 链路：包含→排除→本地规则→远程探测" }), el("td", { text: "「Mock 链路」" }),
        el("td", { text: "命中返回 Mock 响应；未命中（505/超时）放行真实请求" })),
      el("tr", {}, el("td", { text: "7" }),
        el("td", { text: "流式透传（Body 层，仅未进 Mock 链路的流量）" }), el("td", { text: "「流式透传」" }),
        el("td", { text: "Body 不缓冲直转真实服务器，列表可见但无 Body；体改写规则对其不生效" })),
      el("tr", {}, el("td", { text: "8" }),
        el("td", { text: "请求/响应延迟" }), el("td", { text: "「延迟设置」" }),
        el("td", { text: "注入固定延迟" })),
    );

    // ---- 延迟设置 ----
    const delayBoxes = {};
    const delayRows = el("div", {});
    for (const key of ["request_delay", "response_delay"]) {
      const name = key === "request_delay" ? "请求" : "响应";
      const d = c[key] || { enabled: false, delay: 0, delay_path: [] };
      const enabledBox = checkbox(`启用${name}延迟`, !!d.enabled);
      const delayInput = textInput(String(d.delay ?? 0), { type: "number", step: "0.1", style: "width:100px" });
      const pathEditor = tagEditor(
        (d.delay_path || []).join(","),
        `输入路径关键字后回车添加，留空对全部${name}生效`);
      delayBoxes[key] = { enabledBox, delayInput, pathEditor };
      delayRows.append(
        el("div", { class: "form-row" }, enabledBox, el("label", { text: "延迟(秒)" }), delayInput),
        el("div", { class: "form-row" }, pathEditor.node));
    }

    const body = el(
      "div", {},
      el("div", { class: "form-section", text: "处理链路与优先级（自上而下，先命中先生效）" }),
      chainNote,
      chainTable,
      el("div", { class: "form-section", text: "基础配置" }),
      el("div", { class: "form-row" }, labelWith("代理端口", "mitmproxy 代理监听端口，客户端需将代理指向 127.0.0.1:该端口，默认 9080。运行中修改会自动重启生效。"), portInput),
      el("div", { class: "form-row" }, labelWith("Web端口", "启动方式为 web 时 mitmweb 页面的监听端口，默认 9081。"), webPortInput),
      el("div", { class: "form-row" }, labelWith("流量记录上限", "列表最多保留的流量条数（1~内存保留条数上限，超出自动收敛）。列表条数与内存保留上限对齐保证显示的流量都支持重放/查看完整 Body/存为 Mock；默认与内存上限一致。"), recordLimitInput),
      el("div", { class: "form-row" },
        labelWith("内存保留条数", "原始抓包数据在代理内存中最多保留的条数（50~2000，LRU 淘汰最旧）。重放/查看完整 Body/存为 Mock 都依赖这份内存数据。保存后实时生效：调大=新建流量按新上限保留（已淘汰不复活）；调小=立即淘汰超限旧记录。调大内存占用随之增加，请按机器内存量力而行。"),
        liveMaxCountInput),
      el("div", { class: "form-row" },
        labelWith("内存保留上限(MB)", "原始抓包数据在代理内存中的总字节预算（64~2048MB），与条数双约束先到先淘汰。按实际抓包内容占用等量内存——单条大响应多时注意调大或配合「流式透传」减少缓冲。保存后实时生效。"),
        liveMaxBytesInput),
      el("div", { class: "form-row" },
        labelWith("启动方式", "dump：流量直接显示在应用界面；web：通过浏览器 mitmweb 页面查看流量。"),
        startupModeSelect, webOpenBrowserBox, webShowInAppBox),
      el("div", { class: "form-row" },
        labelWith("代理模式", "mitmproxy 的抓包模式：local 只拦截指定应用进程；regular 为普通代理；其余为 mitmproxy 原生模式。"),
        proxyModelSelect),
      proxyValueRow,
      el("div", { class: "form-row" }, labelWith("配置目录", "mitmproxy 配置与证书所在目录，留空使用当前用户目录下的 .mitmproxy。"), configDirInput),
      el("div", { class: "form-row" }, labelWith("证书路径", "自定义 mitmproxy CA 证书路径，留空时使用默认目录下的 mitmproxy-ca-cert.cer（见输入框占位提示）。"), certPathInput),
      el("div", { class: "form-row" },
        labelWith("自定义脚本", "mitmproxy 附加脚本（.py）列表：适合规则化改写/开关覆盖不了的一次性逻辑（自定义协议解析、特殊统计等）。脚本按模块级 addons 列表加载，文件变更自动重载，启停/增删保存后热生效（无需重启代理）；脚本异常会被隔离，不影响代理转发。"),
        manageScriptsBtn),
      el("div", { class: "form-row" }, sslInsecureBox),
      el("div", { class: "form-row" },
        labelWith("上游客户端证书", "mitmproxy 连接上游服务器时出示的 mTLS 客户端证书（服务端校验客户端身份时使用）。填单文件（pem，含私钥+证书链）或目录（目录下按 <域名>.pem 自动匹配目标 SNI）。想保留解密/Mock/断点能力的服务端 mTLS 场景用此项；证书不可得时改用「直通域名」。保存配置后立即生效（运行中免重启）。"),
        clientCertsInput),
      el("div", { class: "form-row" },
        labelWith("上游校验 CA", "mitmproxy 校验上游服务器证书所用的 CA（PEM 文件或 OpenSSL hash 目录）。需配合关闭上方「忽略 SSL 校验」使用（忽略开启时本项不生效）。用于内网自签服务多、又要保留上游校验的精细化场景；日常测试保持忽略即可。"),
        upstreamCaInput),
      // 分组按「处理链路与优先级」表顺序排列，组名标注作用层——
      // 用户对照首屏表格即可理解每个配置的作用域与先后关系
      // 分组按链路顺序排列：TLS 层判定顺序 allow（白名单）优先于 ignore（直通），
      // 故白名单组在前；用户对照首屏表格即可理解每个配置的作用域与先后关系
      el("div", { class: "form-section", text: "拦截白名单（TLS 层：仅抓白名单内）" }),
      el("div", { class: "form-row" },
        labelWith("启用白名单", "与直通域名同层反向、且判定顺序在前：开启后仅清单内域名/IP 被解密抓包（Mock/断点可用），其余连接全部直通、列表不可见。适合机器/进程流量杂、只关心少数域名的场景。注意：直通与白名单外的连接不解密，机制上不产生流量记录（列表无该连接）。保存配置后立即生效（运行中免重启）。"),
        allowEnabledBox),
      allowDetailRows,
      el("div", { class: "form-section", text: "直通域名（TLS 层：整条连接不解密）" }),
      el("div", { class: "form-row" },
        labelWith("启用直通", "仅对清单中的域名/IP 生效；命中后整条连接不解密、列表不可见（未解密无内容，机制上不产生流量记录），Mock/断点/流量过滤全部无效。保存配置后立即生效（运行中免重启）。"),
        ptEnabledBox),
      ptDetailRows,
      el("div", { class: "form-section", text: "流量过滤（观察层：解密转发）" }),
      el("div", { class: "form-row" },
        labelWith("流量过滤", "与 Mock 开关无关的全链路跳过：命中规则的请求不参与断点/延迟/Mock（本地与远程都不参与），但流量仍正常解密转发，目标应用无感知。适合静态资源等无关流量；既想留记录又想跳过 Mock 的场景也可勾选下方「记录到列表」（比排除规则省心）。"),
        flowFilterEnabledBox, flowFilterEditor.node),
      el("div", { class: "form-row" },
        labelWith("过滤流量记录到列表", "开启后，命中过滤规则的流量仍会记录到列表（带「滤」徽标，仅展示不参与断点/延迟/Mock），用于确认过滤规则是否按预期命中；默认关闭保持完全静音。注意：记录模式下过滤流量会整包缓冲，大文件场景注意。"),
        flowFilterRecordBox),
      el("div", { class: "form-section", text: "流量文件录制（供从文件回放）" }),
      el("div", { class: "form-row" },
        labelWith("启用流量文件录制", "开启后抓到的流量实时写入下方文件（mitmproxy 二进制 .flows 格式，含完整请求+响应），配合工具栏「从文件回放」可跨会话重放录制内容。仅记录 HTTP 流量（WS/TCP 直通无流量对象不写入）。运行中开关/路径保存即生效（免重启）。"),
        recordEnabledBox),
      recordDetailRows,
      el("div", { class: "form-section", text: "请求净化（缓存与压缩，热生效）" }),
      el("div", { class: "form-row" },
        labelWith("剥除缓存条件头", "开启后自动剥掉请求中的 If-Modified-Since / If-None-Match / If-None-Match 等条件缓存头，强制服务器返回完整响应——避免调试时反复看到 304 空响应或命中本地缓存的旧数据。适合反复调用同一接口的调试场景。"),
        anticacheBox),
      el("div", { class: "form-row" },
        labelWith("禁用响应压缩", "开启后改写请求的 Accept-Encoding，让服务器返回未压缩明文：Body 查看、卡内搜索与 Mock 探测负载都更干净（mitmproxy 本身会自动解压展示，此开关解决的是上游不再发压缩数据的场景）。注意上游不再压缩会略增流量，仅建议测试环境开启。"),
        anticompBox),
      el("div", { class: "form-section", text: "粘性 Cookie（重放自动续登录态，热生效）" }),
      el("div", { class: "form-row" },
        labelWith("启用粘性 Cookie", "开启后，命中下方范围的请求其服务器下发的 Set-Cookie 会自动回填到后续同域请求——重放/文件回放时自动续上录制时服务器新下发的登录态，避免 Cookie 过期导致回放失败。保存后实时生效。"),
        stickyCookieBox),
      stickyCookieDetailRows,
      el("div", { class: "form-section", text: "规则化改写（先于断点与 Mock，热生效）" }),
      el("div", { class: "form-row" },
        labelWith("请求/响应头改写", "每行一条规则，规则以分隔符字符开头（mitmproxy 约定：首字符即分隔符），其后按同一字符切分：/头部名/值 = 全部流量生效；|过滤表达式|头部名|值 = 按条件生效（过滤表达式含 / 时换用 | 等分隔符）。值为空删除该头，值以 @ 开头时从文件读取。示例：/X-Debug/1（全部请求加调试头）、|~u /api/login|X-Trace|abc（按条件加头）。改写在链路最前执行——断点编辑与 Mock 探测看到的都是改写后的内容。运行中修改规则即时生效。"),
        modifyHeadersArea),
      el("div", { class: "form-row" },
        labelWith("请求/响应体改写", "每行一条规则，以分隔符开头：/正则/替换文本，或 |过滤表达式|正则|替换文本。正则命中的部分被替换，替换文本支持 \\1 组引用与 @文件路径；正则/替换文本中不能出现所选分隔符。先于断点与 Mock 执行；流式透传的流量 Body 未在代理缓冲，体改写对其不生效（头改写不受影响）。非法正则会导致启动/保存报错，请先用简单规则验证。"),
        modifyBodyArea),
      el("div", { class: "form-section", text: "Mock 链路（按以下顺序判定，先命中先生效）" }),
      el("div", { class: "form-row" },
        labelWith("启用 Mock", "开启后，通过下方包含/排除筛选的每个请求都会先 POST 到 Mock 服务器探测是否命中（未命中返回 505 或超时即放行真实请求）。探测会把请求体按 JSON/表单原样附上（multipart 文件类解析不出则不带文件体）。大文件类路径建议加入排除规则或用包含白名单收敛，避免探测链路的传输与内存开销。"),
        mockEnabledBox, mockServerInput),
      el("div", { class: "form-row" },
        labelWith("包含规则(白名单)", "开启后只有路径命中本列表的请求才进入 Mock 链路（本地规则与远程探测），其余直接放行真实请求——连本地文件 Mock 规则也不判定。适合只 mock 少量接口的场景，未列入的路径（含文件类）自动不参与探测。"),
        openIncludeBox, includeEditor.node),
      el("div", { class: "form-row" },
        labelWith("排除规则(黑名单)", "开启后路径命中本列表的请求直接放行真实请求：不判定本地规则、不探测远程 Mock。大文件上传/下载路径加入此处后，配合「流式透传」可实现可见且不缓冲的正常转发。"),
        openExcludeBox, excludeEditor.node),
      el("div", { class: "form-row" },
        labelWith("本地规则", "规则值直接指向本地文件，命中后直接返回文件内容，不请求远程 Mock 服务；适合十几 MB 级别的大响应模板。优先级高于远程 Mock。保存配置后立即生效（无需重启代理）。"),
        localMockEnabledBox, manageRulesBtn),
      el("div", { class: "form-row" },
        labelWith("本地目录映射", "map_local：把 URL 正则映射到本地文件或**整目录树**（正则捕获路径后缀自动对应本地文件，含 index.html 回退），Content-Type 自动识别。适合静态资源整站离线。注意：它在内核层执行，**先于本组其他环节且不受 Mock 开关与包含/排除控制**；响应固定 200、Content-Type 自动识别，不可自定义状态码/附加头（单接口语义请用上方本地规则）。配置时校验本地路径必须存在。每行一条，以 | 分隔符开头（路径含 / 不冲突）：|过滤表达式|URL正则|本地目录 或 |URL正则|本地文件。"),
        mapLocalArea),
      el("div", { class: "form-row" }, labelWith("附加请求头", "启用 Mock 后，转发到 Mock 服务的请求会附加这些请求头，每行一条 k=v。"), addHeadersArea),
      el("div", { class: "form-row" }, labelWith("附加 Body", "启用 Mock 后，转发到 Mock 服务的请求会附加此 Body 文本。"), addBodyArea),
      el("div", { class: "form-section", text: "流式透传（Body 层：仅未进 Mock 链路的流量）" }),
      el("div", { class: "form-row" },
        labelWith("总开关", "开启后，超过体积阈值或命中文件类型的请求/响应体不再整包缓冲，边收边转发，避免大文件把代理内存打爆。注意：命中的流量 Body 在详情中不可见、不能改写、不能重放；Mock/断点命中的流量自动不透传。与 Mock 链路互斥——能走到 Mock 探测的流量不会透传，需要透传的文件类路径请加入上方「排除规则」或用「包含规则」把 Mock 收敛到指定接口。保存配置后立即生效（无需重启代理）。"),
        spEnabledBox),
      spDetailRows,
      el("div", { class: "form-section", text: "WebSocket 监控（观察层旁路，不影响转发）" }),
      el("div", { class: "form-row" }, wsEnabledBox),
      el("div", { class: "form-row" },
        labelWith("消息条数上限", "每条 WebSocket 连接最多保留的帧记录数，超限丢弃最早记录；只影响 UI 历史查看，不影响连接转发。"),
        wsLimitInput),
      el("div", { class: "form-section", text: "延迟设置" }),
      delayRows
    );

    openModal({
      title: "mitmproxy 设置", body, wide: true,
      footer: el("button", {
        class: "btn primary", text: "保存配置",
        onclick: async () => {
          config.port = Number(portInput.value || 0);
          config.web_port = Number(webPortInput.value || 0);
          // 流量记录上限钳制到 1~内存保留条数上限（可配置值），保证列表里的流量都可操作
          const liveMaxCount = Math.min(Math.max(Number(liveMaxCountInput.value || 200), 50), 2000);
          config.flow_record_limit = Math.min(
            Math.max(Number(recordLimitInput.value || FLOW_LIMIT_DEFAULT), 1),
            liveMaxCount,
          );
          // 内存保留上限（实时生效）：条数 50~2000、内存 64~2048MB，超范围收敛到边界
          config.live_flow_max_count = liveMaxCount;
          config.live_flow_max_bytes_mb = Math.min(
            Math.max(Number(liveMaxBytesInput.value || 256), 64),
            2048,
          );
          config.startup_mode = startupModeSelect.value;
          config.web_open_browser = isChecked(webOpenBrowserBox);
          config.web_show_in_app = isChecked(webShowInAppBox);
          config.proxy_model = proxyModelSelect.value;
          config.proxy_model_value = proxyModelValueInput.value.trim();
          config.mitmproxy_config_dir = configDirInput.value.trim();
          config.cert_path = certPathInput.value.trim();
          config.ssl_insecure = isChecked(sslInsecureBox);
          config.passthrough_enabled = isChecked(ptEnabledBox);
          config.passthrough_domains = ptDomainsArea.value;
          config.passthrough_tcp_visible = isChecked(ptTcpVisibleBox);
          config.intercept_allow_enabled = isChecked(allowEnabledBox);
          config.intercept_allow_domains = allowDomainsArea.value;
          config.anticache_enabled = isChecked(anticacheBox);
          config.anticomp_enabled = isChecked(anticompBox);
          config.sticky_cookie_enabled = isChecked(stickyCookieBox);
          config.sticky_cookie_filter = stickyCookieArea.value;
          config.modify_headers_rules = modifyHeadersArea.value;
          config.modify_body_rules = modifyBodyArea.value;
          config.client_certs_path = clientCertsInput.value.trim();
          config.upstream_verify_ca_path = upstreamCaInput.value.trim();
          config.map_local_rules = mapLocalArea.value;
          config.script_entries = scriptEntries;
          config.is_mock = isChecked(mockEnabledBox);
          config.add_headers = addHeadersArea.value;
          config.add_body = addBodyArea.value;
          config.local_mock_enabled = isChecked(localMockEnabledBox);
          config.local_mock_rules = localMockRules;
          config.stream_passthrough = {
            enabled: isChecked(spEnabledBox),
            size_threshold_mb: Number(spThresholdInput.value || 1),
            file_types_enabled: isChecked(spFileTypesBox),
            file_types: spFileTypesArea.value,
            stream_request: isChecked(spRequestBox),
            stream_response: isChecked(spResponseBox),
          };
          config.websocket_monitor = {
            enabled: isChecked(wsEnabledBox),
            message_limit: Number(wsLimitInput.value || 500),
          };
          // 断点拦截两项在页面工具栏维护，弹窗保存时保持 config 现值不覆盖
          config.open_include = isChecked(openIncludeBox);
          config.include = includeEditor.getValue();
          config.open_exclude = isChecked(openExcludeBox);
          config.exclude = excludeEditor.getValue();
          config.flow_filter_enabled = isChecked(flowFilterEnabledBox);
          config.flow_filter_pattern = flowFilterEditor.getValue();
          config.flow_filter_record = isChecked(flowFilterRecordBox);
          // 流量文件录制：开启但路径为空时阻止保存（save_stream_file 空路径等于关闭，静默失效会误导用户）
          config.record_to_file_enabled = isChecked(recordEnabledBox);
          config.record_to_file_path = recordPathInput.value.trim();
          if (config.record_to_file_enabled && !config.record_to_file_path) {
            toast("已启用流量文件录制，请填写录制文件路径", "error");
            return;
          }
          for (const key of ["request_delay", "response_delay"]) {
            const d = delayBoxes[key];
            config[key] = {
              enabled: isChecked(d.enabledBox),
              delay: Number(d.delayInput.value || 0),
              delay_path: d.pathEditor.getList(),
            };
          }
          const res = await call("mitm", "save_config", config);
          if (res.ok) {
            config = res.config;
            session.config = res.config; // 同步到会话，供常驻订阅读取流量记录上限等
            applyState();
            toast("配置已保存" + (res.state === "stopped" ? "" : "（运行中的关键变更将自动重启生效）"), "success");
          } else toast(res.message, "error");
        },
      }),
    });
    syncStartupMode();
    syncProxyModel();
    syncStreamPassthrough();
    syncPassthroughDomains();
    syncAllowDomains();
    syncRecordRows();
    syncStickyCookie();
  });

  // ===== 事件订阅 =====
  // 流量事件为模块级常驻订阅（见文件头部 bindPersistentBusOnce），
  // 切到其他页面时继续累计，不会出现切页期间流量看不到的空窗。
  const on = (event, handler) => { Bus.on(event, handler); return () => Bus.off(event, handler); };
  // 页面级订阅（state/证书状态只影响当前 DOM，离开页面即退订）
  const unsubs = [
    on("mitm_state", (p) => {
      state = p.state;
      webUrl = p.web_url || "";
      applyState();
    }),
    on("mitm_cert_status", (p) => {
      certLabel.textContent = "证书状态：" + (p.message || (p.trusted ? "已信任" : "未信任"));
      certLabel.classList.toggle("err", p.message && p.message.includes("失败"));
    }),
  ];

  (async function init() {
    const res = await call("mitm", "get_state");
    if (!res.ok) return;
    session.config = res.config;
    config = res.config;
    state = res.state;
    webUrl = res.web_url || "";
    defaultCertPath = (res.cert && res.cert.cert_path) || "";
    // 工具栏断点控件按配置初始化；关键字以配置值为准覆盖本地草稿
    breakpointToggle.querySelector("input").checked = !!config.breakpoint_enabled;
    breakpointPatternInput.value = config.breakpoint_pattern || session.breakpointPattern || "";
    session.breakpointPattern = breakpointPatternInput.value;
    syncBreakpointInput();
    applyState();
    call("mitm", "refresh_cert_status");
  })();

  const observer = new MutationObserver(() => {
    if (!document.body.contains(mount)) {
      // 只退订页面级事件与断开 DOM 引用；流量常驻订阅保持，数据留在 session
      unsubs.forEach((u) => u());
      renderRef.renderFlows = null;
      renderRef.renderDetail = null;
      renderRef.scheduleDetailRender = null;
      renderRef.renderPendingCount = null;
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return { destroy: () => unsubs.forEach((u) => u()) };
}
