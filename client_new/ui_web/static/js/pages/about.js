/** 关于页面：版本信息、检查更新、执行更新。 */
const { Bus, call, el, toast, textInput, checkbox } = window.QTR;

export function aboutPage(mount) {
  const versionTip = el("span", { class: "muted", text: "当前版本: -" });
  const checkBtn = el("button", { class: "btn", text: "检查更新" });
  const updateBtn = el("button", { class: "btn primary", text: "更新" });
  const forceCheck = checkbox("强制更新", false);
  const progressLabel = el("span", { class: "muted", text: "-" });
  const infoPre = el("pre", { class: "panel flex-fill", text: "点击“检查更新”查看版本说明" });
  const tips = el("div", {
    class: "hint", style: "color:var(--danger);font-weight:600",
    text: "更新过程中不要离开当前页面。支持单文件 exe、portable zip 和连续分片文件更新，分片建议使用 .001、.002 这类命名。",
  });

  // ===== 开机自启 =====
  // 开关状态以注册表 Run 键为事实源（后端 get_auto_start），源码态返回
  // supported=false，隐藏开关只留提示，避免用户打开一个必然失败的选项。
  const autoStartCheck = checkbox("开机自启", false, null);
  const autoStartTip = el("span", { class: "muted", text: "" });
  autoStartCheck.querySelector("input").addEventListener("change", async (e) => {
    const target = e.target;
    const enable = target.checked;
    target.disabled = true;
    const res = await call("app", "set_auto_start", enable);
    target.disabled = false;
    if (!res.ok) {
      // 失败回滚勾选状态，保持与注册表实际状态一致
      target.checked = !enable;
      toast(res.message || "设置失败", "error");
      autoStartTip.textContent = res.message || "";
      return;
    }
    toast(res.message || "已保存", "success", 1200);
    autoStartTip.textContent = "";
  });

  (async function initAutoStart() {
    const res = await call("app", "get_auto_start");
    if (!res.ok) {
      autoStartTip.textContent = res.message || "开机自启状态查询失败";
      autoStartCheck.querySelector("input").disabled = true;
      return;
    }
    if (!res.supported) {
      // 源码运行态：隐藏开关，提示仅在打包后可用
      autoStartCheck.style.display = "none";
      autoStartTip.textContent = "源码运行态不支持开机自启（打包后可用）";
      return;
    }
    autoStartCheck.querySelector("input").checked = !!res.enabled;
  })();

  mount.append(
    el("div", { class: "toolbar" },
      el("span", { text: "QTRClient 客户端", style: "font-weight:600;font-size:15px" }),
      versionTip, checkBtn, updateBtn, forceCheck,
      el("label", { text: "下载进度" }), progressLabel),
    el("div", { class: "toolbar" }, autoStartCheck, autoStartTip),
    tips,
    infoPre
  );

  checkBtn.addEventListener("click", async () => {
    checkBtn.disabled = true;
    versionTip.textContent = "正在检查更新...";
    const res = await call("about", "check_update");
    checkBtn.disabled = false;
    versionTip.textContent = res.message || "检查失败";
    if (res.info) infoPre.textContent = res.info;
  });

  updateBtn.addEventListener("click", async () => {
    updateBtn.disabled = true;
    checkBtn.disabled = true;
    progressLabel.textContent = "准备更新...";
    const res = await call("about", "perform_update", forceCheck.querySelector("input").checked);
    if (!res.ok) {
      toast(res.message, "error");
      updateBtn.disabled = false;
      checkBtn.disabled = false;
      progressLabel.textContent = res.message;
    }
  });

  const offProgress = (() => {
    const onProgress = (p) => (progressLabel.textContent = p.text || "");
    const onDone = (p) => {
      progressLabel.textContent = p.message || "";
      toast(p.message || (p.ok ? "更新完成" : "更新失败"), p.ok ? "success" : "error");
      updateBtn.disabled = false;
      checkBtn.disabled = false;
      // 退出后尝试 window.close()：pywebview 模式窗口已由 quit_app 销毁（无副作用），
      // 浏览器回退模式下关闭 --app 窗口/标签页（进程退出由后端 SSE 生命周期监视兜底）
      if (p.ok) call("quit_app").then(() => window.close());
    };
    Bus.on("update_progress", onProgress);
    Bus.on("update_done", onDone);
    return () => {
      Bus.off("update_progress", onProgress);
      Bus.off("update_done", onDone);
    };
  })();

  (async function init() {
    const res = await call("about", "get_info");
    if (res.ok) {
      versionTip.textContent = `当前版本: ${res.version}`;
      if (res.build_label) versionTip.textContent += `（${res.build_label}）`;
      tips.textContent += ` 当前运行形态：${res.package_mode_label}，升级资源策略：${res.preferred_asset_label}。`;
    }
  })();

  const observer = new MutationObserver(() => {
    if (!document.body.contains(mount)) {
      offProgress();
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return { destroy: offProgress };
}
