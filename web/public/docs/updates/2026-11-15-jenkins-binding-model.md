# 2026-11-15 Jenkins实例合并进绑定 + 个人连接自助 + 默认连接

## 变更主题

按评审结论对 Jenkins 模块做模型收敛：**实例概念取消，"业务类型=jenkins 的启用绑定"即实例**；新增用户个人连接自助（Web「Jenkins账号」页）与每用户默认连接。App 接口契约从 `instanceId` 统一改名为 `bindingId`。

## 模型变化

- **实例层删除**：`jenkins_instance` 表废弃（启动时自动 DROP 兼容清理）；`/jenkins/bindings` 取代 `/jenkins/instances`，绑定 `target_url` 即实例地址，绑定自身即凭证选择依据（无按业务类型隐式匹配）。
- **绑定归属**：`auth_credential_binding` 新增 `owner_scope` 列（`shared`=管理员配置的共享实例，所有人可见；`personal`=用户自建个人连接，仅创建者可见），启动时自动补列。
- **审计**：`jenkins_build_audit` 重建为 `binding_id` + `owner_scope`（归属快照）口径；旧结构审计表启动时自动检测删除重建（审计数据可丢弃）。

## 新增

- **Web「Jenkins账号」页**（`views/jenkins/index.vue`，菜单 Jenkins构建→Jenkins账号，权限 `jenkins:job:list`）：
  - 我的 Jenkins：自助添加多个个人连接（名称+地址+用户名+API Token），保存时**实时验证**（调一次 Jenkins /api/json），失败整体回滚；编辑 Token 留空沿用原值；删除即停用本人凭证与绑定；
  - 共享实例区只读展示，可设为默认；
  - **设为默认**：共享/个人均可，按用户独立存储（sys_user_config，`jenkins/default_binding`），Web 与 App 共用。
- **接口**：`PUT /jenkins/my-jenkins`（自助保存）、`DELETE /jenkins/my-jenkins/{id}`、`GET/PUT /jenkins/default-binding`；可见性/所有权服务端强制校验。
- **个人地址白名单**：新增系统参数 `jenkins.personal.allowed_hosts`（系统管理→参数设置 可见，启动时自动播种；**默认为空=禁止用户自填地址**），保存时+调用时双重校验，防 SSRF。
- **App**：`bindingId` 契约改名（api/面板/日志页）；实例芯片支持「我的」角标；进面板自动选中用户默认连接；默认项缺失回退首个可用连接。

## 追加修复（同日晚，App 空态根因）

- **个人连接保存 500**：调凭证 DAO 误传 ORM 对象（应为字段字典），已改传字典并用返回行继续。
- **App 连接列表空态**：批量改名残留 `currentInstanceId` 引用（fetchJobs 中两处），运行时 ReferenceError 被 catch 静默吞掉导致空态。已修残留；面板 catch 补 `logError` 运行日志（排查教训：此前失败无任何日志），失败时同步清 `currentBindingId` 保持状态一致。
- **共享地址豁免白名单**：个人连接地址与共享实例一致时不再要求白名单（"共享实例换个人账号"合法场景）；Web 添加弹窗自动预填共享地址。
- **白名单可视化**：`GET/PUT /jenkins/personal-hosts-config`（jenkins:instance:edit），配置卡放「Jenkins账号」页顶部管理员区，参数设置同步可见。
- H5 真实复现验证：连接芯片（含「我的」角标）+ Job 列表 + 日志页增量（88766 字）全链路通过。

## 验证

- 真实 Jenkins 联调：绑定列表/可见性、默认项存取、Job 列表、触发（队列关联 #8/#9）、状态、增量日志（21891 字符/offset 续拉 0）、审计落库（binding_id+owner_scope=shared+操作人）全通过。
- dev 库迁移已执行：旧实例表已删、审计表已重建、绑定 3 已补 `owner_scope='shared'`、白名单参数已播种。

## ⚠️ 部署

- **App 与后端必须同步发版**（接口契约 instanceId→bindingId 为破坏性变更）；Web 重建 dist。
- 服务端重启自动完成：删旧实例表、审计表重建、绑定表补列、参数播种。

## 相关文档

- 用户说明：`jenkins_mobile.md`、`mobile_app.md`、`credential_management.md`（同步更新中）
- wiki：`wiki/features/jenkins-mobile-build.md`
