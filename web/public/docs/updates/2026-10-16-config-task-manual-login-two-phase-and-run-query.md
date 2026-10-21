# 2026-10-16 配置任务：手动登录两阶段修复与运行记录查询优化

## 变更主题

1. **修复：手动登录运行"秒回成功但页面未执行"**。开启「手动登录」发起运行时，第一阶段 `prepare_run_case` 返回的 `success=True + awaitingManualConfirm` 中间态被服务端当成了最终执行结果直接落 `SUCCESS`，生产环境表现为运行几秒就"成功"，但浏览器第一页都未加载、步骤一个没执行。
2. **任务管理列表新增「任务ID」列**，方便复制用于运行记录查询和接口调用。
3. **运行记录 Tab 支持全量查询**：不再强制要求先填任务ID，任务ID、状态均为可选筛选。

## 根因说明（修复1）

- Agent 端 `prepare_run_case` 在浏览器就绪后返回 `{"success": true, "status": "waiting_manual_login", "result": {"awaitingManualConfirm": true}}`，这是一个**等待人工确认的中间态**，不含任何步骤结果。
- 服务端 `ConfigurationTaskRunService.create_run_and_execute` 的手动登录分支把该响应用 `_extract_webui_run_response` 判定，`success=True` 且 `steps` 为空时无法否决，直接 `_finalize_success` 落 `SUCCESS` 终态。
- 生产验证：3 条"成功"运行的 `result_json` 均为 `steps=[]` + `awaitingManualConfirm: true`，`duration_ms` 约 9~14 秒（仅浏览器启动+goto 时间）。

## 修复方案（修复1，与 HRM Web 用例域既有两阶段模式对齐）

- `create_run_and_execute` 手动登录分支：prepare 响应只校验"浏览器就绪"，把等待中间态写入 `result_json`（`awaitingManualConfirm=true`），运行保持 `RUNNING`，接口返回"浏览器已就绪，请完成手动登录后在运行记录中确认继续"。
- 新增 `ConfigurationTaskRunService.confirm_run` + 接口 `POST /configuration-tasks/runs/{taskRunId}/confirm`：校验运行处于 `RUNNING` 且 `awaitingManualConfirm=true`，清除标记并下发 `continue_run_case` 同步等待最终结果落终态；重复确认/非等待态运行被拒绝。
- Agent 端无需改动（`continue_run_case` 协议已存在，HRM 域在用）。

## 其他改动

- `task_controller.py`：新增 `GET /configuration-tasks/runs`（全量运行查询，`TaskRunQueryModel.task_id` 作为可选筛选）与 `POST /runs/{taskRunId}/confirm` 两个路由。
- 前端：
  - `TaskTab.vue` 任务列表首列加任务ID；
  - `RunRecordTab.vue` 去掉"必须填任务ID"拦截，任务ID留空走全量接口；操作列新增「确认继续」按钮（仅 `RUNNING + awaitingManualConfirm` 行显示），确认后刷新列表；
  - `RunConfirmDialog.vue` 开启手动登录时显示两阶段说明警告；返回等待中间态时提示去运行记录确认；
  - `configuration_task.js` API：`listRuns` 支持 taskId 为空走全量端点，新增 `confirmRun`。

## 变更文件

- server/modules/configuration_task/service/task_run_service.py
- server/modules/configuration_task/controller/task_controller.py
- server/tests/test_configuration_task_run_domain.py（新增 2 个回归用例）
- web/src/api/hrm/configuration_task.js
- web/src/views/hrm/configuration-task/components/TaskTab.vue
- web/src/views/hrm/configuration-task/components/RunRecordTab.vue
- web/src/views/hrm/configuration-task/components/RunConfirmDialog.vue
- web/public/docs/configuration-task.md（同步用户说明）

## 验证

- `uv run ruff check modules/configuration_task/` 通过。
- `uv run pytest tests/test_configuration_task_run_domain.py`：18 通过（含新增"prepare 中间态保持 RUNNING + 确认后续跑落 SUCCESS"、"非等待态拒绝确认"两个回归用例）；全部 configuration_task 测试 69 通过。
- `npm run build:prod` 构建通过。

## 遗留风险与说明

- 存量数据：生产已有 3 条被误判 `SUCCESS` 的运行记录（2061446406327296 / 2061447236525056 / 2061460798155776，任务 2053467369917440 v1），实际未执行任何步骤，建议按需人工修正或忽略。
- 手动登录第二阶段确认后仍占用原并发租约直至终态，确认前需先停止旧运行才能发起新运行。
- 运行记录全量查询沿用现有 `limit≤200` 上限，未做分页。

## 追加修复（同日）

- `GET /configuration-tasks/runs` 上线后报 422：该路由原注册在 `GET /{task_id}` 之后，`/runs` 被单段路径参数路由捕获，`task_id="runs"` 转 int 校验失败。已把 `/runs` 路由挪到 `/{task_id}` 之前注册并加注释说明，OpenAPI 验证通过。

## 追加修复（同日二）：产物下载入口与回写凭证

- **产物下载/预览入口缺失**：后端 preview/download 接口与权限完整，但运行详情抽屉产物 Tab 只有只读表格。已加「预览」「下载」操作列（下载全部可用、预览限五类安全 MIME），API 封装走 Blob；生成报告成功后直接弹出报告文件下载。产物本体位置说明：截图/日志在 Agent 本机 `storage/resources/`（下载时实时经 Agent file_read 取回，Agent 离线不可下载），报告在服务端 `storage/configuration-task-reports/`。
- **回写凭证失效根因**：配置任务回写前把 Agent 上报的 `runtimeDebug.persistContextPath` 非空当"本地缓存启用"判据，而配置任务链路从不启用本地缓存（`persistContextEnabled` 恒不设置），判据恒为 False → 回写服务以"仅在启用本地浏览器状态缓存时允许回写"拒绝，勾选开关也永远不生效。修复：回写对象本来就是 Agent 上报的最终浏览器状态，与本地缓存文件无关，对齐 HRM 录制域语义直接传 `local_cache_enabled=True` 放行该项检查。另注意绑定上的「允许回写」开关（默认关闭）必须开启才会回写。

涉及文件追加：server/modules/configuration_task/service/task_run_service.py（回写判据修复）、web/src/views/hrm/configuration-task/components/RunDetailDrawer.vue（产物操作列）、web/src/api/hrm/configuration_task.js（downloadArtifact/previewArtifact）。

## 追加修复（同日三）：产物取回、报告嵌图、执行异步化与运行弹窗体验

- **产物 ACCESS_DENIED 根因**：登记时 file_stat 探测超时（AGENT_TRANSPORT_407）被兜底映射为 ACCESS_DENIED（生产版本2运行 5 张截图全部如此，文件本体其实还在 Agent 上）。修复：①传输类/解析类错误码改标 AGENT_OFFLINE；②访问时对 AGENT_OFFLINE 产物重新探测自愈（file_stat 校验通过即恢复 ONLINE 并落库）。存量 ACCESS_DENIED 记录中属传输超时的，下次访问会自动恢复。
- **报告嵌图**：运行报告新增「截图证据」章节，截图类产物以 Base64 data URI 嵌入 Word 兼容 HTML；单图读取失败/超大（>1MiB）降级为占位说明，不阻塞报告生成。生成接口返回 artifactId 可直接下载。
- **执行异步化**：运行创建接口改为立即返回（RUNNING + 提示到运行记录查看），下发 run_case 与终态落库移至后台任务（独立 AsyncSessionLocal 会话 + 异常兜底收敛）；解决前端同步等待超时问题。手动登录两阶段语义不变。
- **运行弹窗**：说明文案改为问号悬停提示（HintIcon 渲染函数实现）；版本号改为下拉选择（仅已发布版本，标注当前版本）；步骤超时默认 300000ms（5 分钟）、步骤等待默认 1000ms（1 秒）。
- **预览异常图标根因**：产物访问失败响应是 HTTP 200 + JSON，前端 responseType=blob 时被当图片打开。前端 API 层按 content-type 甄别并转为错误消息。

涉及文件追加：server/modules/configuration_task/service/{artifact_service,artifact_access_service,report_service,task_run_service}.py、dao/stage_artifact_dao.py（新增 update_artifact）、tests/test_configuration_task_run_domain.py 与 test_configuration_task_schedule.py（异步化适配 + 后台会话工厂指向测试引擎）、web/src/views/hrm/configuration-task/components/{RunConfirmDialog,RunDetailDrawer}.vue、web/src/api/hrm/configuration_task.js。

## 追加修复（同日四）：失败截图不可取回与回写凭证排查结论

- **失败截图"Agent 资源定位键不合法"根因**：失败步骤自动截图走 Base64 兼容分支（正文随事件直传服务端），历史上登记为 agent 侧资源（三段式 object_key `artifacts/{run}/{type}/{idx}_{sha16}`），但正文既不在 Agent 也不在服务端——该资源天生不可取回，读取时报 OBJECT_KEY_INVALID。修复：Base64 分支正文原子落盘到服务端 `storage/configuration-task-reports/inline-artifacts/{run}/{type}/{idx}_{sha16}.png`，资源登记为 server 侧（provider_execution_side=server），读取路径 `_read_server_report` 兼容内联键；资源身份查找按 (resource_agent_code, object_key) 对齐。端到端验证：上报→落盘→按键读回字节一致、重复上报幂等。
- **存量死数据**：历史 Base64 分支登记的资源（agent 侧三段式键）正文未保存，无法恢复，访问会一直报"产物当前不可取回"；新失败截图不受影响。
- **回写凭证排查结论（生产实锤）**：任务 2053467369917440 的 v1/v2 版本均**未绑定登录凭证**（credential_binding_id 为空），回写在入口即跳过（"未绑定凭证"）。回写目标=版本绑定的凭证，需在版本编辑的「凭证绑定」下拉中选择一个统一凭证浏览器状态绑定，且该绑定开启「允许回写」，勾选"回写凭证"运行后才生效。

## 追加修复（同日五）：产物读取"资源操作失败"根因（Agent 侧 bug）

- **生产实锤**：任务 2053467369917440 运行 2061531263761408（v3）结束后，产物预览/下载报"资源操作失败"、生成报告提示 Agent 离线，但 Agent 实际在线。Agent 本地日志（`logs/2026-10-16.log`）出现 `Agent资源命令异常: command=file_read, error=cannot assign to field 'last_used'`，异常被兜底成 `RESOURCE_INTERNAL_ERROR`（对外文案即"资源操作失败"），服务端又把该错误码映射为 AGENT_OFFLINE → 报告链路提示离线。
- **根因**：Agent 端 `ResourceManifest` 是 `frozen=True` 的 dataclass，`file_read` 成功路径直接 `manifest.last_used = utc_now_iso()` 原地赋值，必然抛 `FrozenInstanceError`——**所有 file_read 成功读取全部被这个崩溃毁掉**，与 Agent 是否在线无关（此前"重探测自愈"能恢复是因为重探测走 file_stat，不写 last_used，file_stat 通过后读取正文才崩）。
- **修复**：改用 `dataclasses.replace(manifest, last_used=utc_now_iso())` 生成新实例保存，frozen 语义不变。
- **验证**：①新增回归测试覆盖 file_read 成功后 last_used 更新（修复前必失败）；②重打包 dev 版 Agent 并替换本机部署 exe，Agent 重连生产服务端成功；③用 prod 库该运行 4 张 AGENT_OFFLINE 产物登记的大小/SHA-256 对 Agent 真实受控目录走 file_read + 摘要校验，全部通过——文件本体完好，重新预览/下载/生成报告即可恢复（AGENT_OFFLINE 产物访问时会先重探测自愈）。
- **注意**：其他 Agent 机器仍运行旧版 exe，需重打包分发后才能正常读取产物。

涉及文件追加：client_new/services/agent_file_service.py（replace 替代原地赋值）、client_new/tests/test_agent_file_service.py（新增回归测试）、web/public/docs/configuration-task.md（file_read last_used 说明）。

## 追加修复（同日六）：报告嵌图缺重探测自愈

- **现象**：Agent 侧 file_read 崩溃修复并重部署后，产物预览/下载已正常，但生成报告仍提示"截图未能取回（Agent 离线或文件不可用）"——只有之前手动预览过（触发自愈恢复 ONLINE）的图能嵌入。
- **根因**：报告嵌图 `_load_embedded_images` 对 `availability_status != "ONLINE"` 的产物直接跳过，而存量 AGENT_OFFLINE 产物要靠访问链路的重探测自愈恢复；生成报告不走访问链路，所以永远跳过。
- **修复**：嵌图前对非 ONLINE 产物先调用重探测自愈（`reprobe_offline_artifact` 从私有改为公开方法供两链路共用），恢复成功即嵌入并把状态落库为 ONLINE；仍未恢复才降级为清单文字行。
- **验证**：新增 tests/test_configuration_task_report_embed.py 三个用例（自愈恢复后嵌入且状态落库、自愈失败跳过并保持原状态、已 ONLINE 不触发重探测），连同既有产物访问测试 19 个全部通过。

涉及文件：server/modules/configuration_task/service/{report_service,artifact_access_service}.py、tests/test_configuration_task_report_embed.py（新增）、web/public/docs/configuration-task.md。
