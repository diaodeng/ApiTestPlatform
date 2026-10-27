# 上传文件 ERR_FILE_NOT_FOUND 修复与文件留存

- 日期：2026-10-27
- 影响范围：Agent 执行器 upload_file 步骤（`client_new/services/web_test_service.py`）、运行记录步骤结果展示（`RunDetailDrawer.vue`）；Agent 改动需重打包部署，前端改动需重建 dist

## 问题

门店配置任务上传文件步骤显示 passed，但页面无任何反应，后续步骤全部失败；用户控制台网络面板看到 `fileUpload` 接口 `(failed) net::ERR_FILE_NOT_FOUND`。

## 根因：暂存副本清理与 Chromium 延迟读盘的竞态

upload_file 执行时序（修复前）：

1. `_stage_upload_files` 把受控资源复制到 Temp（`qtr-upload-*` 目录）；
2. `set_input_files(路径)` 给 input 登记文件路径 —— **此时 Chromium 并不读文件内容**；
3. 页面 JS 监听 change 发起 `fileUpload` XHR，**构建请求体那一刻才去磁盘读文件字节**；
4. `finally: _cleanup_upload_staging()` 在 set_input_files 返回后**毫秒级删除 Temp 副本**。

2/3 与 4 是竞态：删除赢 → 页面读盘时文件已不存在 → `net::ERR_FILE_NOT_FOUND`，服务端根本没收到请求，步骤结果却显示 passed（假成功）。Windows 文件锁偶尔让删除失败（Temp 里遗留的 `qtr-upload-*` 目录即"幸存者"），那几次上传就正常——间歇性表现的来源。

## 修复

### 1. buffer 形态注入（根治）

`_execute_action` 的 upload_file 分支改为把暂存文件读成字节，按 Playwright 的 `{name, mimeType, buffer}` 结构传给 `set_input_files`——Chromium 直接内嵌文件内容，与磁盘文件生命周期彻底解耦，暂存副本照旧用完即删。MIME 按文件名推断（`mimetypes.guess_type`），推断不出回退 `application/octet-stream`。

### 2. 上传文件留存（可核对"实际传了什么"）

注入成功后把实际注入文件（插值场景=渲染后文件）留存到执行 Agent：

```
storage/upload_history/{运行ID}/step-{步骤序号}/{序号}_{注入文件名}
```

同时在步骤结果里新增 `uploadFiles` 摘要（fileName/fileSize/sha256/interpolated/historyPath），随运行记录落库。**插值是否替换成功**的直接核对方式：打开留存文件比对内容，或对照步骤摘要里的 SHA-256 与本地渲染后期望值的 SHA-256。留存失败只记日志不阻断上传。

### 3. 前端步骤结果展示

运行记录「步骤结果」表增加展开行：上传文件步骤显示文件名、大小、SHA-256 前 8 位、"已插值/原始内容"标签与留存位置说明。

## 验证

- 新增 `client_new/tests/test_web_upload_buffer_injection.py` 6 用例（buffer 结构/留存落地/插值留存/单文件失败隔离）+ 既有 14 个上传/插值测试全过；client_new 全量 160 过（`test_ticket_ai_result_retry` 1 个存量失败与本次无关，stash 前后均失败）。
- 真实浏览器实测（testpartner 动支原因配置页）：模拟 Agent 时序——副本注入后**立刻 rmtree 删除**，`fileUpload` 请求依然 200 到达服务端（页面弹出业务校验提示=服务端真实收到文件），ERR_FILE_NOT_FOUND 消失。

## 部署

- Agent：重打包 client_new 并分发（`upload_history` 目录首次运行自动创建）；
- 前端：重建 dist 部署后才看得到步骤结果里的上传摘要展开行；
- 服务端：零改动。

## 追加修复（同日）：manifest 资源插值扩展名误判

用户把文件第一列改为 `${storeId}` 变量并勾上「内容插值」后报错：「文件 2065489922399232 不支持内容插值，仅支持 .csv、.xlsx」——文件实际是 xlsx。

根因：Agent 受控目录里资源落盘文件名就是**资源 ID 本身**（`storage/resources/2065489922399232`，无扩展名），真实文件名（cash_reason_HNB.xlsx）在 manifest 的 `original_file_name` 里；插值扩展名校验与渲染类型判断用的却是受控路径 `path.suffix`——空串不在支持集合里，合法 xlsx 被误拒。此前没暴露是因为 10-25 功能验证时用的是"Agent 目录文件"模式（落盘名天然带扩展名）。

修复：插值扩展名校验与渲染类型判断统一改用**注入文件名**（`original_file_name`，即临时副本的命名），无原始名时才回退受控路径名。涉及 `web_test_service.py`（校验段 + `_stage_upload_files`）与 `upload_content_renderer.py`（`render_upload_file_content` 新增 `type_name` 参数）。新增回归用例 2 个（资源 ID 落盘名 + 不支持类型仍拦截）。

仅 Agent 端改动，需重打包部署。

## 追加修复（同日二）：openpyxl 拒开无扩展名资源文件

扩展名判断修复后（报错变为真实文件名 cash_reason_HNB.xlsx），插值仍失败，Agent 日志实锤 `openpyxl does not support file format`——**openpyxl 按文件扩展名做入口校验（不看内容）**，直接 `load_workbook(资源ID落盘文件)` 被拒，而文件内容本身完全合法（ZIP 结构完好、可逐单元格替换）。

修复：`_render_xlsx` 与 `collect_placeholders` 在打开前把受控文件复制为带 `.xlsx` 扩展名的临时输入文件（内容零改动），再交给 openpyxl。已用 prod 真实资源文件（2065489922399232）实测渲染成功：10 个 `${storeId}` 单元格全部替换为 S396。

至此「资源绑定 + 内容插值」链路两连坑全修：①扩展名判断口径（用注入文件名）②openpyxl 入口校验（经带扩展名副本打开）。均仅 Agent 端改动，需重打包。
