/** Agent 页面：连接控制、服务器管理、连接设置、浏览器设置、请求/响应日志。 */
const { Bus, call, el, $, clear, toast, openModal, textInput, checkbox, select } = window.QTR;

export function agentPage(mount) {
  let config = null;
  let state = "stopped";
  let localMac = "";
  let configSyncing = false;

  // ===== 顶部工具栏 =====
  const stateChip = el("span", { class: "chip", text: "已停止" });
  const statusLabel = el("span", { class: "muted", text: "就绪" });
  const macLabel = el("span", { class: "muted small", text: "MAC: -" });

  // 服务器选择下拉框：选项显示服务名称（config.server_list 结构为 {地址: 名称}，value 存地址）
  const serverSelect = select([], "", () => saveQuickSettings(), { style: "min-width: 260px" });
  const showLogCheck = checkbox("显示请求/响应日志", false);
  const btnStart = el("button", { class: "btn primary", text: "启动" });
  const btnStop = el("button", { class: "btn", text: "停止", disabled: true });
  const btnServers = el("button", { class: "btn", text: "服务器管理" });
  const btnConn = el("button", { class: "btn", text: "连接设置" });
  const btnBrowser = el("button", { class: "btn", text: "浏览器设置" });
  // AI 设置：工单 AI 分析使用的本地目录配置（迁移自旧版 PySide 页面的 AI 配置区）
  const btnAI = el("button", { class: "btn", text: "AI 设置" });
  // 资源保留：截图等证据文件在 Agent 本机的保留时长配置
  const btnEvidence = el("button", { class: "btn", text: "资源保留" });
  const btnSync = el("button", { class: "btn", text: "同步配置" });
  const btnClearLogs = el("button", { class: "btn ghost", text: "清空日志" });

  // ===== 日志区 =====
  const requestPre = el("pre", { class: "panel flex-fill", text: "请求日志..." });
  const responsePre = el("pre", { class: "panel flex-fill", text: "响应日志..." });

  mount.append(
    el("div", { class: "toolbar" },
      el("span", { text: "Agent", style: "font-weight:600;font-size:15px" }), stateChip,
      statusLabel, macLabel,
      el("div", { style: "flex:1" }),
      btnStart, btnStop, btnClearLogs
    ),
    el("div", { class: "toolbar" },
      el("label", { text: "服务" }), serverSelect,
      showLogCheck,
      el("div", { style: "flex:1" }),
      btnServers, btnConn, btnBrowser, btnAI, btnEvidence, btnSync
    ),
    el("div", { class: "split-v flex-fill" },
      el("div", { class: "col", style: "flex:1" }, el("span", { class: "sub-label", text: "请求" }), requestPre),
      el("div", { class: "col", style: "flex:1" }, el("span", { class: "sub-label", text: "响应" }), responsePre)
    )
  );

  // ===== 交互 =====
  btnStart.addEventListener("click", () => call("agent", "start"));
  btnStop.addEventListener("click", () => call("agent", "stop"));
  btnClearLogs.addEventListener("click", () => {
    requestPre.textContent = "请求日志...";
    responsePre.textContent = "响应日志...";
  });
  btnSync.addEventListener("click", async () => {
    const res = await call("agent", "sync_config");
    if (!res.ok) toast(res.message, "error");
  });
  showLogCheck.addEventListener("change", saveQuickSettings);

  function collectData() {
    return {
      ...config,
      current_server: serverSelect.value,
      show_logs: showLogCheck.querySelector("input").checked,
    };
  }

  function saveQuickSettings() {
    if (!config) return;
    call("agent", "save_config", collectData());
  }

  function applyConfig() {
    if (!config) return;
    const list = config.server_list || {};
    const urls = Object.keys(list);
    clear(serverSelect);
    // 占位项：未选择时提示如何添加服务器
    serverSelect.append(el("option", { value: "", text: urls.length ? "请选择服务器" : "请先在服务器管理中添加" }));
    for (const url of urls) {
      // 选项显示服务名称，无名称时兜底显示地址
      serverSelect.append(el("option", { value: url, text: list[url] || url }));
    }
    // 历史遗留：当前服务器不在列表中时兜底展示地址，避免选中值丢失
    const current = (config.current_server || "").trim();
    if (current && !urls.includes(current)) {
      serverSelect.append(el("option", { value: current, text: current }));
    }
    serverSelect.value = current;
    // 回显「显示请求/响应日志」勾选状态：状态持久化在后端 config.show_logs，
    // 页面切换重挂载后 DOM 是新建的，必须从配置恢复，否则显示未勾选但日志仍在输出
    showLogCheck.querySelector("input").checked = !!config.show_logs;
  }

  function applyState() {
    const running = ["starting", "running", "stopping"].includes(state);
    btnStart.disabled = running;
    btnStop.disabled = !running;
    // 连接状态下不允许修改服务器选择（与旧版 server_combo.setEnabled(not running) 一致）
    serverSelect.disabled = running;
    stateChip.className = "chip " + (state === "running" ? "ok" : running ? "warn" : "");
    const labelMap = { stopped: "已停止", starting: "连接中", running: "运行中", stopping: "停止中" };
    stateChip.textContent = labelMap[state] || state;
  }

  // ===== 弹窗：服务器管理（新增/修改/删除，沿用原版三按钮交互） =====
  btnServers.addEventListener("click", () => {
    const tbody = el("tbody", {});
    const syncUrlInput = textInput(config.config_sync_url || "", { placeholder: "配置拉取地址", style: "flex:1" });
    // 选中行按服务地址标识（config.server_list 结构为 {地址: 名称}）
    let selectedUrl = "";

    function renderRows() {
      selectedUrl = "";
      clear(tbody);
      for (const [url, name] of Object.entries(config.server_list || {})) {
        const tr = el("tr", { onclick: () => {
          selectedUrl = url;
          for (const row of tbody.children) row.classList.toggle("selected", row === tr);
        } },
          el("td", { text: name || url }),
          el("td", { text: url }),
          el("td", { class: "muted small", text: url === config.current_server ? "当前使用" : "" })
        );
        tbody.append(tr);
      }
    }

    /** 新增/修改共用的小弹窗；editUrl 为空表示新增。 */
    function openServerEditor(editUrl = "") {
      const nameInput = textInput(editUrl ? config.server_list[editUrl] || "" : "", { placeholder: "名称" });
      const urlInput = textInput(editUrl, { placeholder: "地址 ws://...", style: "width:100%" });
      let editorModal;
      editorModal = openModal({
        title: editUrl ? `修改服务器：${config.server_list[editUrl] || editUrl}` : "新增服务器",
        body: el("div", { class: "form-grid" },
          el("label", { class: "sub", text: "名称" }), nameInput,
          el("label", { class: "sub", text: "地址" }), urlInput),
        footer: el("button", {
          class: "btn primary", text: "保存",
          onclick: async () => {
            // 后端 server_list 按 {地址: 名称} 组织，第三个参数为修改前的地址
            const res = await call("agent", "save_server", nameInput.value.trim(), urlInput.value.trim(), editUrl);
            if (!res.ok) return toast(res.message, "error");
            config = res.config;
            applyConfig();
            renderRows();
            editorModal.close();
            toast("已保存", "success", 1200);
          },
        }),
      });
    }

    const body = el(
      "div", {},
      el("div", { class: "toolbar", style: "margin:0" },
        el("button", { class: "btn small primary", text: "新增", onclick: () => openServerEditor() }),
        el("button", {
          class: "btn small", text: "修改",
          onclick: () => {
            if (!selectedUrl) return toast("请先在列表中选择要修改的服务器", "error");
            openServerEditor(selectedUrl);
          },
        }),
        el("button", {
          class: "btn small danger", text: "删除",
          onclick: async () => {
            if (!selectedUrl) return toast("请先在列表中选择要删除的服务器", "error");
            const res = await call("agent", "delete_server", selectedUrl);
            if (!res.ok) return toast(res.message, "error");
            config = res.config;
            applyConfig();
            renderRows();
          },
        })),
      el("div", { class: "table-wrap", style: "max-height:40vh; margin-top:8px" },
        el("table", { class: "data" },
          el("thead", {}, el("tr", {}, el("th", { text: "服务名称" }), el("th", { text: "服务地址" }), el("th", { text: "" }))),
          tbody)),
      el("div", { class: "form-row", style: "margin-top:10px" },
        el("label", { text: "配置拉取" }), syncUrlInput,
        el("button", {
          class: "btn small", text: "保存拉取地址",
          onclick: async () => {
            await call("agent", "save_config", { ...config, config_sync_url: syncUrlInput.value.trim() });
            await reloadConfig();
            toast("已保存", "success", 1200);
          },
        }))
    );
    openModal({ title: "Agent 服务器管理", body });
    renderRows();
  });

  // ===== 弹窗：连接设置 =====
  btnConn.addEventListener("click", () => {
    const inputs = {
      retry_times: textInput(String(config.retry_times ?? 0), { type: "number" }),
      retry_interval: textInput(String(config.retry_interval ?? 5), { type: "number" }),
      retry_forever_interval: textInput(String(config.retry_forever_interval ?? 300), { type: "number" }),
      max_send_size: textInput(String(config.max_send_size ?? 0), { type: "number" }),
    };
    const body = el(
      "div", { class: "form-grid" },
      el("label", { class: "sub", text: "启动时自动连接服务器" }), checkbox("", !!config.auto_connect, (e) => (config.auto_connect = e.target.checked)),
      el("label", { class: "sub", text: "连接失败后自动重试" }), checkbox("", config.retry, (e) => (config.retry = e.target.checked)),
      el("label", { class: "sub", text: "重试次数" }), inputs.retry_times,
      el("label", { class: "sub", text: "重试间隔(秒)" }), inputs.retry_interval,
      el("label", { class: "sub", text: "高频重试用尽后低频永续重连" }), checkbox("", config.retry_forever, (e) => (config.retry_forever = e.target.checked)),
      el("label", { class: "sub", text: "永续重连间隔(秒)" }), inputs.retry_forever_interval,
      el("label", { class: "sub", text: "单条消息上限(字节)" }), inputs.max_send_size
    );
    openModal({
      title: "连接设置",
      body,
      footer: el("button", {
        class: "btn primary", text: "保存",
        onclick: async () => {
          const data = {
            ...config,
            retry_times: Number(inputs.retry_times.value || 0),
            retry_interval: Number(inputs.retry_interval.value || 5),
            retry_forever_interval: Number(inputs.retry_forever_interval.value || 300),
            max_send_size: Number(inputs.max_send_size.value || 0),
          };
          const res = await call("agent", "save_config", data);
          if (res.ok) {
            config = res.config;
            toast("已保存", "success", 1200);
          } else toast(res.message, "error");
        },
      }),
    });
  });

  // ===== 弹窗：AI 设置（工单 AI 分析的本地目录，迁移自旧版页面的 AI 配置区） =====
  btnAI.addEventListener("click", () => {
    const inputs = {
      // AI 工作区根目录：AI 分析克隆/派生仓库的存放位置，留空使用客户端默认目录
      workspace_root: textInput(config.ticket_ai_workspace_root || "", {
        style: "flex:1",
        placeholder: "留空则使用客户端默认目录 storage/ticket_ai_analysis",
      }),
      // AI 本地仓库根目录：AI 分析优先在此目录下按仓库地址末段匹配同名仓库目录，
      // 未命中或目录下没有目标仓库时才按映射配置自动克隆到工作区。
      // 兼容旧存量：此处填单个仓库路径时，其 remote 与映射仓库一致也可命中。
      local_repo: textInput(config.ticket_ai_local_repo_path || "", {
        style: "flex:1",
        placeholder: "本地仓库根目录，如 E:\\xj\\dmall\\code\\rta；留空则按映射配置克隆到工作区",
      }),
      // Codex CLI 路径：AI 分析执行 codex 命令的可执行文件，留空按 PATH 自动查找
      codex_cli: textInput(config.ticket_ai_codex_cli_path || "", {
        style: "flex:1",
        placeholder: "留空则按 PATH 自动查找 codex",
      }),
      // AI 分析并发上限：本机同一时间允许执行的 AI 分析任务数，超出排队等待
      max_concurrent: textInput(String(config.ticket_ai_max_concurrent_tasks ?? 1), {
        type: "number", min: "1", max: "10", style: "width:120px",
      }),
    };
    const body = el(
      "div", { class: "form-grid" },
      el("label", { class: "sub", text: "AI 工作区根目录" }), el("div", { class: "form-row", style: "margin:0" },
        inputs.workspace_root,
        el("button", {
          class: "btn small", text: "浏览",
          onclick: async () => {
            const res = await call("choose_dir", "选择 AI 工作区根目录");
            if (res.ok) inputs.workspace_root.value = res.path;
          },
        })),
      el("label", { class: "sub", text: "AI 本地仓库路径" }), el("div", { class: "form-row", style: "margin:0" },
        inputs.local_repo,
        el("button", {
          class: "btn small", text: "浏览",
          onclick: async () => {
            const res = await call("choose_dir", "选择 AI 本地仓库目录");
            if (res.ok) inputs.local_repo.value = res.path;
          },
        })),
      el("label", { class: "sub", text: "Codex CLI 路径" }), el("div", { class: "form-row", style: "margin:0" },
        inputs.codex_cli,
        el("button", {
          class: "btn small", text: "浏览",
          onclick: async () => {
            const res = await call("choose_file", "选择 Codex CLI 可执行文件", "可执行文件 (*.exe;*.cmd;*.bat)|所有文件 (*)");
            if (res.ok) inputs.codex_cli.value = res.path;
          },
        })),
      el("label", { class: "sub", text: "AI 分析并发上限" }),
      el("div", { class: "form-row", style: "margin:0" },
        inputs.max_concurrent,
        el("span", {
          class: "hint",
          text: "本机同时执行的 AI 分析任务数，超出排队等待；建议与服务端 Agent 并发数一致",
        }))
    );
    openModal({
      title: "AI 设置",
      body,
      footer: el("button", {
        class: "btn primary", text: "保存",
        onclick: async () => {
          const data = {
            ...config,
            ticket_ai_workspace_root: inputs.workspace_root.value.trim(),
            ticket_ai_local_repo_path: inputs.local_repo.value.trim(),
            ticket_ai_codex_cli_path: inputs.codex_cli.value.trim(),
            ticket_ai_max_concurrent_tasks: Number(inputs.max_concurrent.value || 0),
          };
          const res = await call("agent", "save_config", data);
          if (res.ok) {
            config = res.config;
            toast("已保存", "success", 1200);
          } else toast(res.message, "error");
        },
      }),
    });
  });

  // ===== 弹窗：资源保留 =====
  btnEvidence.addEventListener("click", () => {
    const ttlInput = textInput(String(config.evidence_ttl_days ?? 30), {
      type: "number", min: "1", max: "3650", style: "width:120px",
      onchange: (e) => (config.evidence_ttl_days = e.target.value),
    });
    const body = el(
      "div", {},
      el("div", { class: "form-row" },
        el("label", { text: "证据保留天数" }), ttlInput,
        el("span", { class: "hint", text: "天（1-3650，默认 30）" })),
      el("div", { class: "hint", text: "配置任务运行产生的截图等证据文件保存在 Agent 本机受控目录，超过保留时长后自动清理删除，服务端仅保存元数据。修改保存后会立即对已保留的证据文件按新时长续期。" })
    );
    openModal({
      title: "资源保留",
      body,
      footer: el("button", {
        class: "btn primary", text: "保存",
        onclick: async () => {
          const res = await call("agent", "save_config", collectData());
          if (res.ok) {
            config = res.config;
            toast("已保存", "success", 1200);
          } else toast(res.message, "error");
        },
      }),
    });
  });

  // ===== 弹窗：浏览器设置 =====
  btnBrowser.addEventListener("click", () => {
    const b = config.browser || {};
    const bindInput = (key) => (e) => { config.browser[key] = e.target.value.trim(); };
    // 带输入框 + 选择按钮的路径行：type 为 dir 时选目录，否则选可执行文件
    const pathRow = (labelText, input, type = "file") =>
      el("div", { class: "form-row" },
        el("label", { text: labelText }), input,
        el("button", {
          class: "btn small", text: "浏览",
          onclick: async () => {
            const res = type === "dir"
              ? await call("choose_dir", `选择${labelText}`)
              : await call("choose_file", `选择${labelText}`, "可执行文件 (*.exe)|所有文件 (*)");
            if (res.ok) input.value = res.path;
            // 选择结果同步回配置，保存/手动下载时随 collectData 一并提交
            input.dispatchEvent(new Event("change"));
          },
        }));
    const inputs = {
      install_dir: textInput(b.install_dir || "", { style: "flex:1", onchange: bindInput("install_dir") }),
      host: textInput(b.playwright_download_host || "", { style: "flex:1", placeholder: "例如: https://npmmirror.com/mirrors/playwright", onchange: bindInput("playwright_download_host") }),
      proxy: textInput(b.playwright_download_proxy || "", { style: "flex:1", placeholder: "例如: http://127.0.0.1:7890", onchange: bindInput("playwright_download_proxy") }),
      chromium: textInput(b.chromium_executable_path || "", { style: "flex:1", placeholder: "留空则使用 Playwright 的 chromium", onchange: bindInput("chromium_executable_path") }),
      firefox: textInput(b.firefox_executable_path || "", { style: "flex:1", placeholder: "留空则使用 Playwright 的 firefox", onchange: bindInput("firefox_executable_path") }),
      webkit: textInput(b.webkit_executable_path || "", { style: "flex:1", placeholder: "留空则使用 Playwright 的 webkit", onchange: bindInput("webkit_executable_path") }),
      chrome: textInput(b.chrome_executable_path || "", { style: "flex:1", placeholder: "留空则自动查找系统 Chrome", onchange: bindInput("chrome_executable_path") }),
      msedge: textInput(b.msedge_executable_path || "", { style: "flex:1", placeholder: "留空则自动查找系统 Edge", onchange: bindInput("msedge_executable_path") }),
    };
    const body = el(
      "div", {},
      el("div", { class: "form-row" }, checkbox("浏览器缺失时自动安装", b.auto_install, (e) => (config.browser.auto_install = e.target.checked))),
      pathRow("安装目录", inputs.install_dir, "dir"),
      el("div", { class: "form-row" }, el("label", { text: "下载源" }), inputs.host),
      el("div", { class: "form-row" }, el("label", { text: "下载代理" }), inputs.proxy),
      pathRow("chromium 路径", inputs.chromium),
      pathRow("firefox 路径", inputs.firefox),
      pathRow("webkit 路径", inputs.webkit),
      pathRow("chrome 路径", inputs.chrome),
      pathRow("msedge 路径", inputs.msedge),
      el("div", { class: "form-row" },
        el("label", { text: "手动下载" }),
        // 与后端 playwright_browser_runtime 支持的五种内核保持一致
        el("button", { class: "btn small", text: "chromium", onclick: () => downloadBrowser("chromium") }),
        el("button", { class: "btn small", text: "firefox", onclick: () => downloadBrowser("firefox") }),
        el("button", { class: "btn small", text: "webkit", onclick: () => downloadBrowser("webkit") }),
        el("span", { class: "hint", text: "chrome/msedge 使用系统已装浏览器（可在上方指定路径），无内置内核可下载" }))
    );
    openModal({ title: "浏览器设置", body });
  });

  async function downloadBrowser(name) {
    // 下载前先把浏览器配置（含本次修改）保存到后端，与原实现一致
    await call("agent", "save_config", collectData());
    const res = await call("agent", "manual_download_browser", name, config.browser);
    if (!res.ok) toast(res.message, "error");
  }

  // ===== 事件订阅 =====
  const unsubs = [
    on("agent_state", (p) => { state = p.state; applyState(); }),
    on("agent_status", (p) => (statusLabel.textContent = p.message || "")),
    on("agent_error", (p) => toast(p.message || "", "error")),
    on("agent_mac", (p) => (macLabel.textContent = "MAC: " + (p.mac || "-"))),
    on("agent_request", (p) => appendLog(requestPre, p.text)),
    on("agent_response", (p) => appendLog(responsePre, p.text)),
    on("agent_install_log", (p) => appendLog(responsePre, p.text)),
    on("agent_config_syncing", (p) => {
      configSyncing = p.syncing;
      btnSync.disabled = configSyncing;
      btnSync.textContent = configSyncing ? "同步中..." : "同步配置";
    }),
    on("agent_config_sync_result", (p) => {
      toast(p.message || "", p.ok ? "success" : "error");
      reloadConfig();
    }),
    on("agent_manual_downloading", (p) => toast(p.message || "", p.ok === false ? "error" : "info")),
  ];

  function on(event, handler) {
    Bus.on(event, handler);
    return () => Bus.off(event, handler);
  }

  function appendLog(pre, text) {
    if (!text) return;
    if (pre.textContent.startsWith("请求日志") || pre.textContent.startsWith("响应日志")) pre.textContent = "";
    pre.textContent += text + "\n";
    pre.scrollTop = pre.scrollHeight;
  }

  async function reloadConfig() {
    const res = await call("agent", "get_state");
    if (res.ok) {
      config = res.config;
      localMac = res.local_mac;
      macLabel.textContent = "MAC: " + (localMac || "-");
      applyConfig();
      applyState();
    }
  }

  // ===== 初始化 =====
  (async function init() {
    const res = await call("agent", "get_state");
    if (!res.ok) return;
    config = res.config;
    localMac = res.local_mac;
    state = res.state;
    macLabel.textContent = "MAC: " + (localMac || "-");
    applyConfig();
    applyState();
  })();

  // 页面销毁时取消订阅
  mount.dataset.bound = "agent";
  const observer = new MutationObserver(() => {
    if (!document.body.contains(mount)) {
      unsubs.forEach((u) => u());
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return { destroy: () => unsubs.forEach((u) => u()) };
}
