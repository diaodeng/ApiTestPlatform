# 上传文件 buffer 注入与文件留存

> 状态：已实施（2026-10-27，Agent 重打包后生效）。用户说明见 `web/public/docs/configuration-task.md`「内容插值」章节与更新记录 `2026-10-27-upload-file-not-found-buffer-injection.md`。

## 背景：ERR_FILE_NOT_FOUND 假成功

门店配置任务上传文件步骤 passed 但页面无反应，用户控制台网络面板实锤 `POST .../expenditureIncomeReasonConfig/fileUpload (failed) net::ERR_FILE_NOT_FOUND`。

### 根因链（竞态）

```
_stage_upload_files      → 受控资源复制到 Temp/qtr-upload-*
set_input_files(路径)    → Chromium 只登记路径，不读字节
页面 change → fileUpload XHR → 构建请求体那一刻才去磁盘读文件  ← (A)
finally: _cleanup_upload_staging → set_input_files 返回后毫秒级删副本   ← (B)
```

(A) 与 (B) 竞态：B 赢 → 页面读盘文件已删 → ERR_FILE_NOT_FOUND，服务端没收到请求，步骤结果却 passed（失败发生在页面网络层，步骤执行器不可见）。Windows 文件锁偶尔让删除失败（Temp 遗留 `qtr-upload-*` 目录即幸存者），那几次上传正常——间歇性来源。注入方式本身（隐藏 file input + filechooser 抑制监听）没有问题。

### 为什么本地模拟"正常"

排查时用一份**从不删除**的真实文件路径模拟注入，Chromium 任何时刻读盘都能读到——差异不在注入方式，在文件生命周期管理。

## 修复

### 1. buffer 形态注入（根治）

`_execute_action` upload_file 分支：暂存文件读成字节，`set_input_files([{name, mimeType, buffer}])`。Chromium 直接内嵌内容，与磁盘彻底解耦；暂存副本照旧用完即删（现在删除是纯安全的）。MIME 用 `mimetypes.guess_type`，回退 `application/octet-stream`。

- `_stage_upload_files` 对"无需复制"的条目（agentPath/名字一致且未插值）直接返回受控原件路径——buffer 方案下同样读字节，天然安全；
- 插值链路不变：`render_upload_file_content` 先渲染副本 → 读渲染产物字节。

### 2. 上传文件留存

```
storage/upload_history/{run_id}/step-{step_index}/{order:02d}_{注入文件名}
```

- 留存对象 = 实际注入的最终文件（插值场景=渲染后文件）；
- 步骤结果新增 `uploadFiles: [{fileName, fileSize, sha256, interpolated, historyPath}]`，随 result_json 落库；
- 留存失败只 warning 日志不阻断上传；单文件失败不影响其余文件；
- 用途：核对插值替换结果（打开文件直接比对/对照 SHA-256）、追溯"那次运行到底传了什么"。

### 3. 前端

`RunDetailDrawer.vue` 步骤结果表加展开行：上传文件步骤显示文件名/大小/SHA-256 前 8 位/插值标记与留存位置说明。

## 关键取舍

- **不选"等待上传响应再清理"**：要写死业务接口特征（fileUpload 路径），换页面就失效，脆弱；
- **不选"延迟到会话关闭再清理"**：Temp 堆积，且仍依赖文件锁的偶然性，非根治；
- buffer 方案对文件大小不敏感（上限本就 100MiB 资源约束内），内存占用瞬时可控。

## 验证

- 新增 `client_new/tests/test_web_upload_buffer_injection.py`（buffer 结构/留存落地/插值留存/失败隔离）6 用例 + 既有上传/插值 14 用例全过；client_new 全量 160 过（`test_ticket_ai_result_retry` 1 个存量失败与本次无关，stash 前后均失败）；
- 真实浏览器实测（testpartner 动支原因配置页 + 绑定 8 登录态）：副本注入后立刻 rmtree，fileUpload 200 到达服务端（页面弹业务校验提示=真实收到文件），ERR_FILE_NOT_FOUND 消失。

## 部署

- Agent：重打包 client_new 分发（upload_history 目录自动创建）；
- 前端：重建 dist 后步骤结果才显示上传摘要；
- 服务端：零改动。

## 同日关联排查（同一任务，配置级修复，无代码改动）

1. **录制多余 click 步骤**：录制把隐藏 file input 生成了 click 步骤，`_resolve_locator` 唯一命中分支（rawCount==1）不查可见性 → click 等可见重试卡满步超时（187s 手动取消）。修复=编辑器禁用该步骤；upload_file 的 set_input_files 本就不需要先点击。代码级防御（唯一命中加 is_visible 短检查）未做，`_all_candidates_invisible` 全隐藏防御（5d6c0652）只覆盖索引兜底路径的口径未变。
2. **步骤 13 断言配置错误**：`text_contains 跳至頁` 挂了分页跳页输入框的录制 css（长链 nth-of-type），断言先定位该元素再读 innerText——元素定位不到卡 60s，且该元素文本本就不含「跳至頁」（那是旁边的 label）。应改整页文本断言（page_contains）。
3. **凭证无 seed 无回写**：`version.credential_binding_id=''` 且阶段 `system_key=''`（阶段未选目标系统）→ run_params.credentialBindingId='' → 既不下发登录态 seed（每次裸启浏览器要手动登录），结束后 `_writeback_credential_after_finish` 首行判空直接跳过（**回写不看运行成败，只看开关+绑定**）。任务级凭证映射（rta→绑定8）配了但无人引用。修复=阶段切分选目标系统 rta 或版本抽屉设默认绑定 8；回写还要求绑定 business_type∈{web_case,config_task}+writeback_enabled=1。

## 追加（同日晚）：manifest 资源插值扩展名误判

- 现象：资源绑定模式 + 插值开关，报「文件 2065489922399232 不支持内容插值」（文件实际是 xlsx）。
- 根因：Agent 落盘资源文件名 = 资源 ID（无扩展名），`path.suffix` 为空；真实扩展名在 manifest `original_file_name`。10-25 验证时用的 agentPath 模式（真实文件名）未暴露。
- 修复：`_execute_action` 校验段、`_stage_upload_files`、`render_upload_file_content`（新增 `type_name` 参数）统一按注入文件名判断类型，回退受控路径名。回归 2 用例（资源 ID 名 + 拦截仍生效）。
- 教训：**受控落盘名（resourceId）与注入名（originalFileName）是两套命名**，所有按文件名/扩展名的判断必须用注入名口径。

## 「暂不指定」模式为何不给插值开关（设计说明，维持现状）

- 「暂不指定」= 步骤不落资源引用，运行时靠输入绑定（fileKey→资源ID）注入，**编辑器此刻无法知道将来绑定的是什么类型文件**；
- 开关显示条件 `agentCode && sourceMode !== 'none'`：有明确文件来源才显示；
- 实际可用性不受影响：勾选与否是步骤参数（`interpolateContent`），运行时 Agent 对输入绑定注入的资源同样执行插值；只是 UI 上必须先选一种文件来源才出现开关。若用户只想用输入绑定，选「资源绑定」后不点具体资源保持占位即可（保存空 resourceIds 仍走输入绑定兜底）。

## 追加（同日夜）：openpyxl 按扩展名拒开资源 ID 落盘文件

- 扩展名判断修复后，插值仍失败：`openpyxl does not support file format`。openpyxl 的 `load_workbook` **按文件扩展名做入口校验**（`inspect_format` 检查后缀，不看内容字节），资源 ID 落盘名无后缀直接拒绝；文件内容本身合法（ZIP 完好、可替换）。
- 修复：`_render_xlsx` / `collect_placeholders` 打开前复制为带 `.xlsx` 后缀的临时输入文件（内容零改动），`TemporaryDirectory` 自动回收。csv 分支不受影响（纯文本读取无后缀校验）。
- 实测：prod 真实资源 2065489922399232 渲染成功，10 个 `${storeId}` 全部替换为 S396。
- 口径总结：**资源绑定链路上，文件名有两个口径（受控落盘名=资源ID / 注入名=originalFileName）+ openpyxl 有入口后缀校验**——凡按文件名/扩展名处理的逻辑必须用注入名，凡 openpyxl 入口必须经带后缀路径。
