# 配置任务证据资源 TTL 与过期时间同步机制

> 2026-10-22 实施。解决"截图产物执行次日即报资源不存在"问题的结构性改造。

## 背景与根因

配置任务截图（`capture_screenshot` / 失败诊断截图）是 `agent_local` 资源：服务端只存元数据，文件本体在 Agent 本机 `<客户端目录>/storage/resources/`。客户端 `AgentEvidenceFileService` 硬编码 TTL=24h，`AgentFileService.handle_command` 每条资源命令入口先 `cleanup_expired()`——到期 unlink 文件并从 manifest 移除。而服务端 `configuration_task_resource_object.expires_at` 恒 NULL、status 恒 READY，`availability_status` 恒 ONLINE，与 Agent 实际状态完全脱节：过期后每次访问都打 Agent 拿到 `RESOURCE_NOT_FOUND`（错误文案"资源不存在"逐字来自客户端 `AgentFileError`，服务端同分支文案是"产物资源不存在"，审计表 message 字段可区分错误侧）。

## 客户端侧（client_new）

### TTL 配置项

- `model/config.py` `AgentConfigModel.evidence_ttl_days`：默认 30，validator 兜底（非整数/非正/bool → 30，上限 3650，含小数判非法）。
- `ui_web/static/js/pages/agent.js`「资源保留」弹窗：数字输入 + 保存走既有 `save_config`。
- 生效点：`web_test_service.py` 截图保存处每次现构造 `AgentEvidenceFileService(store, manifest_ttl_seconds=配置天*86400)`，无需热更新机制。

### 存量续期

- `AgentFileService.extend_evidence_ttl(ttl_seconds)`：遍历 manifest 全部资源把 expires 重算为 now+ttl（幂等，跳过已同值），文件本体不动。
- `AgentApi.save_config` 检测 `evidence_ttl_days` 变化后调用一次；AGENT_FILE_SERVICE 是 agent_server 模块级单例。

### expires 回传

- `save_screenshot` 返回 dict 增加 `"expires"`（ISO8601 UTC）；随 `web_run_artifact` 事件 payload 与步骤结果 evidence 白名单上行。

## 服务端侧（server）

### 登记落库

- `AgentStepScreenshotModel.expires: datetime | None`（task_vo.py）。
- `artifact_service.register_agent_screenshot`：agent 侧资源 `expires_at = model.expires or _parse_agent_expires(probe[3])`；`_probe_agent_resource` 返回元组扩为 4 元（末位 expires）；重复登记回查命中且存量 `expires_at` 为 NULL 时 update 补写。内联 Base64（server 侧）保持 NULL。
- `_parse_agent_expires`：ISO8601/Z → 本地 naive datetime，失败返回 None 并告警。

### 状态收敛（artifact_access_service）

- `_converge_not_found_resource`：`_read_content` 抛 `ResourceDownloadError` 且 `exc.code == RESOURCE_NOT_FOUND` 且 agent 侧资源时，资源置 `FAILED`/error_code 收敛、产物置 `NOT_FOUND`；本次访问仍返回原错误；后续访问因 status!=READY 走"产物当前不可取回"，不再打 Agent。落库失败 rollback 不覆盖访问结果。

### 过期自愈

- `_reprobe_expired_agent_resource`：`expires_at` 已过且 agent_local/agent 侧时先 `_probe_agent_file`（从 reprobe 抽出的共用 file_stat 校验），成功则用响应 expires 更新服务端 `expires_at` 并恢复 READY，本次访问放行。
- `reprobe_offline_artifact` 扩展：允许 `status in {READY, FAILED, EXPIRED}`（此前只有 AGENT_OFFLINE availability 的资源能走到）；NOT_FOUND 不自愈。

### 列表展示

- `ArtifactModel.expires_at` 新字段；`list_artifacts` 按 resource_ids 批量查资源表（`ResourceDao.get_resources` 新增）组装，`to_artifact_model(row, expires_at=...)`。
- web `RunDetailDrawer.vue` 产物 Tab 加「过期时间」列（空显示 —）。

## 语义关系

- Agent 侧 manifest expires 是文件清理的唯一事实源；服务端 expires_at 是展示与提前判过期的镜像，两者通过"登记回传 + 访问时重探测"对齐，不做反向同步命令。
- 服务端定时清理任务 `cleanup_expired_resources`（task_maintenance_service）按 expires_at 收敛 EXPIRED——expires 回传后它开始对 agent_local 资源生效，收敛后仍可经自愈恢复，语义兼容。
- NOT_FOUND / FAILED（Agent 确认没了）不可自愈；AGENT_OFFLINE / EXPIRED（状态不确定）可自愈。

## 兼容性

- 旧客户端不回传 expires：服务端按 NULL 兜底，行为与改造前一致，可先发服务端。
- 旧服务端 + 新客户端：TTL 30 天与存量续期已生效（客户端本地行为），expires 上报字段被服务端忽略。
- 旧配置文件无 `evidence_ttl_days` 键：Pydantic 默认 30 兜底——首次启动即把存量未过期资源续到 30 天（期望行为）。

## 测试

- client_new：`test_evidence_ttl_config.py`（5 用例，validator 兜底矩阵）、`test_agent_file_service.py` 增 `extend_evidence_ttl` 续期/幂等/空清单 2 用例。
- server：`test_configuration_task_artifact_access.py` 增 5 用例（expires 落库双来源、RESOURCE_NOT_FOUND 收敛 + 二次访问不打 Agent、过期自愈成功/失败、幂等重复上报回归）。fixture 补 `TaskRunStage` 表。21/21 过。

## 10-22 同日缺陷修复

- **幂等分支 MissingGreenlet 500（已修）**：`register_agent_screenshot` 幂等分支原先先 `db.rollback()` 再读 `existing_artifact` ORM 属性——rollback 使事务内实体过期（`expire_on_commit=False` 只管 commit 不影响 rollback），读属性触发同步 IO 必抛 MissingGreenlet，幂等去重一打就炸；且 rollback 同时丢弃了本次已 flush 的资源状态复核写入。修复：先在实体存活时构造响应模型，再 rollback 再 refresh。回归用例 `test_register_idempotent_duplicate_returns_existing_without_error` 锁定（同证据身份二次上报返回"产物已登记"且产物不重复）。
- **file_stat 篡改测试口径错配（已修）**：`test_stat_rehashes_file_and_rejects_modified_content` 用不等长替换内容断言 CHECKSUM_MISMATCH，但校验先比大小，实际命中 SIZE_MISMATCH，测试自引入起恒红。修复：改为**等长替换**（16 字节换 16 字节）正确覆盖 CHECKSUM_MISMATCH 分支（更隐蔽的篡改形态），另补 `test_stat_rejects_size_changed_content` 覆盖 SIZE_MISMATCH。两个分支均有用例守卫。
