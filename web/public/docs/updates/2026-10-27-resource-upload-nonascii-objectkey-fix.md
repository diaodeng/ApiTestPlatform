# 资源上传中文文件名 objectKey 报错修复

- 日期：2026-10-27
- 影响范围：配置任务资源管理页面（前端 `resource/index.vue`）+ 服务端 Agent 资源读取/删除链路（`resource_extended_service.py`）；服务端改动部署仅需重启 server，前端改动需重建 dist

## 问题

门店配置 → 资源管理 → 上传资源，点击「开始上传」即报 422：

```
objectKey 仅支持字母、数字、点、下划线和短横线
input: "manual/8d2fe662447f80ea/动支原因HNB.xlsx"
```

根因：前端把原始文件名直接拼进 `objectKey`（`manual/{sha16}/{file.name}`），而服务端 `ResourceCreateModel.validate_object_key` 的 `OBJECT_KEY_SEGMENT_PATTERN`（`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`）只允许 ASCII 安全字符——这是路径安全设计，不该放宽。中文文件名（乃至空格、括号等）一律被拒。

## 排查中发现的连带缺陷（比报错本身更严重）

Agent 侧 manifest 落盘定位键**固定**是 `resources/{resourceId}`（`agent_resource_storage._validate_locator` 只接受该两段形态，落盘文件名就是资源 ID），与登记时传什么 objectKey 无关。而服务端两处从 objectKey 末段解析资源 ID：

- `_read_agent_resource`（下载回传）：要求 objectKey 恰为 `resources/{xxx}` 两段，否则报「Agent 资源定位键不合法」；
- `_delete_provider_file`（删除清理）：同样要求，否则返回错误文本，资源永久卡在 DELETING、文件留在 Agent 磁盘。

页面上传的 `manual/...` 三段形态即使通过校验（纯英文文件名），删除也会报「Agent 资源定位键不合法」卡死。产物链路（artifact_service）不受影响——Agent 主动上报时本就上报 `resources/{id}` 形态。

## 修复

1. **前端**（`resource/index.vue`）：objectKey 改为 `manual/{sha256前16位}/{sha256前16位}{安全扩展名}`，中文等任意字符文件名只存 `originalFileName`（展示与运行时注入副本命名本就用它）。同一文件 SHA-256 相同 → objectKey 相同，重复上传幂等语义保持（命中 `(agent_code, object_key, version)` 唯一约束返回已有资源）。
2. **服务端**（`resource_extended_service.py`）：读取与删除不再解析 objectKey，直接按行主键下发 `resource_id`（Agent 定位键固定 `resources/{resourceId}`）。登记端自定义 key 形态不再影响读取/删除链路。

## 验证

- `test_configuration_task_resource.py` + `test_configuration_task_resource_sftp.py` + `test_configuration_task_resource_transfer.py` 17 用例全过；
- `test_configuration_task_artifact_access.py` + `test_configuration_task_stage_artifact.py` 35 用例全过（其中 1 个断言按新契约更新：`file_read` 的 `resource_id` 现在来自行主键而非 objectKey 末段）；
- `ruff check` 改动文件仅存量基线 13 个 E402（改动前后一致，非本次引入）；
- 前端 vite build 通过。

## 部署注意

- 服务端改动与前端改动相互独立：只发前端也能修上传报错；只发服务端能修「上传成功但删除卡 DELETING」的存量隐患（对存量 `manual/...` 形态资源同样生效——读取/删除已按主键下发）。
- Agent 零改动。
