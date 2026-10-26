# 2026-10-25 上传文件内容插值——Excel/CSV 占位符按运行时变量动态替换

## 需求背景

门店配置场景：上传的 Excel 导入模板中某列（如门店编号、门店名称）需要按运行参数动态替换后再上传，同一模板在不同门店间复用。现状分析结论（10-25 会话）：运行时变量只插值步骤参数文本、资源管理是"静态字节 + SHA-256 完整性"模型，均无文件内容处理能力。

## 方案（单元格占位符插值）

`upload_file` 步骤新增 `interpolateContent` 开关；开启后 Agent 执行上传时把受控文件复制为临时副本，副本中 `${var}` / `{{var}}` 占位符按运行时变量（任务+版本+运行级合并，与步骤参数插值同源）替换后注入页面。受控原件与资源 SHA-256 不受影响，替换只发生在 `qtr-upload-` 临时目录内的副本上，注入完成后由既有清理逻辑删除——在正确的层（执行端临时产物）解决问题，不动资源完整性模型。

- **文件类型**：`.xlsx` 用 openpyxl 逐单元格替换（只处理字符串单元格，公式/数字/样式原样）；`.csv` 整文件文本替换（编码自动识别 UTF-8/GBK，输出 UTF-8 BOM）；其他类型运行时报错提示关闭开关。
- **未登记变量保留原文**：与步骤参数插值口径一致，不报错不置空。
- **前端配置**：UploadFileSourceEditor 在"资源绑定/Agent 目录文件"模式下显示「内容插值」开关（"暂不指定"时无文件可渲染故隐藏），关闭即删除参数键。
- 变量来源复用现有体系，服务端零改动（参数随 steps_json 透传），无 DDL。

## 变更文件

- `client_new/services/upload_content_renderer.py`（新增）：渲染器 + `collect_placeholders` 诊断工具
- `client_new/services/web_test_service.py`：`_stage_upload_files` 增加 `interpolate/variables` 参数；upload_file 执行分支读取 `interpolateContent`、预检文件类型、传变量
- `client_new/pyproject.toml`：新增 openpyxl 依赖
- `client_new/tests/test_upload_content_render.py`（新增）：10 用例（xlsx 插值/公式跳过/变量缺失保留、csv 双编码、不支持类型、坏文件可读报错、staging 接入、原件不变断言）
- `web/src/components/hrm/case/webcase/components/UploadFileSourceEditor.vue`：内容插值开关
- 文档：configuration-task.md 新增「内容插值」小节

## 验证

- 单测 30 例全过（渲染 10 + 上传资源 + evidence ttl）；`build:prod` 通过。
- 端到端脚本复演：门店模板 xlsx（`${storeId}`/`${storeName}`）走真实 `_stage_upload_files(interpolate=True)` 链路 → 副本按"门店导入.xlsx"命名且占位符全部替换、数字与固定文本不动、原件校验未变、清理完成。
- 浏览器实测未做：dev 环境 192.168.100.12（Redis/MySQL）当天整体不可达，登录 500；待环境恢复后在门店配置版本编辑器实测开关渲染与保存。

## 部署注意

- Agent 需重打包（新依赖 openpyxl）并部署；前端重建 dist；服务端无需发布。
- 旧版 Agent 收到 `interpolateContent` 参数会忽略（未知参数不消费），行为等于不开插值，兼容。
