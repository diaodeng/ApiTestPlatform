# 2026-10-17 配置任务回写凭证失效修复 + 录制回放超时/无记录修复

## 背景

用户报障两个问题（生产环境）：

1. **门店配置任务开启了「回写凭证」，但每次执行仍重新登录**——凭证 6（生产来客-MY）绑定 `writeback_enabled=1`，运行结束后本应回写最终登录态供下次免登录。
2. **录制记录 2061831317453824 回放"打开浏览器就退出"，且没有任何失败记录**。

## 根因分析（生产数据实锤）

### 问题一：配置任务自动回写从未成功过

- `configuration_task_run` 中带 `writebackCredentialEnabled=True` 的运行（v4 12:14、v5 12:28）结束后，`auth_credential.revision` 与 `auth_credential_operation_log` **均无变化**——自动回写从未生效。
- 唯二两条 `writeback success`（rev=7/rev=8）来自录制页手动「回写凭证」接口（`/recording/{id}/credential/{binding}/writeback`），与自动回写无关。
- **根因**：`task_run_service.py` 的 `_writeback_credential_after_finish` 用 `binding.revision` 取乐观锁期望版本号，但 `AuthCredentialBinding` 模型**没有 `revision` 列**（revision 在 `auth_credential` 凭证表上）→ 每次抛 `AttributeError` → 被外层 `except Exception` 吞掉只打 warning → 回写静默失败、无审计。
- 附带发现：v5 运行结束时 Agent 上报了新登录态（`__token_` 过期时间 12:44），12:28 运行下发的 seed 用的是凭证里 rev=6 的旧登录态（`__token_` 04:51 过期）——只要回写不生效，每次运行 seed 永远是旧的，就会反复登录。

### 问题二：录制回放"开了就退 + 无任何记录"

三处叠加：

1. **服务端同步等待只有 120 秒**：`replay_recording_services` 调 `send_message` 未传 `timeout_seconds`（默认 120s）。多步录制回放必然超时；浏览器打开执行一两步后，服务端超时返回，但浏览器侧实际仍在跑/被关闭，用户看到"开了就退"。
2. **oper_log 全历史 0 条回放日志**：`sys_oper_log.json_result` 是 varchar(2000)，回放响应携带完整步骤结果+最终浏览器状态（storageState 20+ cookies），远超列宽 → 整条 insert 报错 → `_add_operation_log_sync` 的 except 静默吞掉 → 回放接口从未有过审计日志（正常/失败都没有）。
3. **前端无失败提示**：`submitReplay` 只有 `.then/.finally` 没有 `.catch`，且 webcase 页关闭了全局错误弹窗——超时/失败用户毫无感知。

## 修复内容

| 文件 | 修改 |
|---|---|
| `server/modules/configuration_task/service/task_run_service.py` | `_writeback_credential_after_finish` 改从凭证读 `credential.revision`（并补凭证存在性校验）；新增凭证不存在时明确跳过日志 |
| `server/module_hrm/service/web_case_service.py` | 回放 `send_message` 传 `timeout_seconds`（按步骤数估算：每步 180s + 60s，上限 540s，前端 axios 全局 10 分钟） |
| `server/module_admin/entity/vo/log_vo.py` | `OperLogModel` 加 `field_validator`：`oper_param/json_result/error_msg` 超 600 字符截断（保证审计日志必然落库，同步/异步两条落库路径都生效） |
| `web/src/views/hrm/webcase/composables/useRecordingManager.js` | `submitReplay` 补 `.catch`：失败/超时弹出红色错误提示 |
| `server/tests/test_configuration_task_run_credential_writeback.py` | 新增 3 个回归测试：期望版本号取自凭证、回写被拒绝时不改凭证、缺最终状态跳过 |

## 验证

- 新增回归测试 3 个通过；`test_configuration_task_run_domain.py` 等相关套件 21+13 用例通过。
- `OperLogModel` 截断 validator 手工验证：5000 字符输入截断为 605 字符带"…(截断)"尾巴，短文本透传。
- 前端 `vite build` 通过。
- 未执行项：生产环境部署后的真机回放验证（需要部署后实际操作）；回放 120s→按步估算的实际等待时长需真机确认体验。

## 剩余风险

- 回放仍是同步长请求（架构如此）：步骤很多时前端 10 分钟 axios 超时仍会先到；长期方案是回放异步化（像配置任务运行一样落库+轮询），本次未做。
- 回写修复部署后，首次回写会以当时凭证 revision 为基线；若运行期间凭证被手动编辑仍走乐观锁冲突保留服务端较新状态（符合设计）。
- oper_log 截断长度 600 字符为保守值（中文 3 字节估算落在 2000 字节内）；如需完整响应可后续把列改 TEXT。
