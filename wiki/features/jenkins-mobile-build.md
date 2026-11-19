# Jenkins 构建移动端管理（jenkins 模块）

> 状态：已上线（2026-11-14；2026-11-15 模型收敛：实例合并进绑定，见文末）
> 用户文档：`web/public/docs/jenkins_mobile.md`
> 变更记录：`web/public/docs/updates/2026-11-14-jenkins-mobile.md`

## 背景与目标

在移动端 App 内完成 Jenkins 的日常操作闭环：触发构建（含参数化）→ 观察状态 → 查看日志 → 停止异常构建。设计原则：

1. **一个 App、一套认证**：App 只用平台自身登录，Jenkins 账号/Token 由后端托管（统一凭证管理），App 不接触任何 Jenkins 凭证。
2. **后端代理，App 不直连**：App 只调 `/jenkins/*` 业务接口，只传实例 ID，永不传 Jenkins URL（SSRF 收敛）。
3. **复用既有体系**：凭证加密/绑定/域名白名单复用 `modules/credential`；权限走 `common/permission` 注册 + 角色分配；审计独立建表。

## 实测摸底结论（Jenkins 2.555.2，2026-11-14）

| 验证项 | 结论 |
| --- | --- |
| 认证 | Basic + API Token 有效；Jenkins ≥2.96 对 API Token 豁免 CSRF crumb（POST 201/302 均无 crumb 成功）。后端保留 403 自动取 crumb 重试兜底（老版本实例）。 |
| 触发 | `POST /job/{job}/buildWithParameters` → 201 + `Location: .../queue/item/{id}/`；队列项 `/queue/item/{id}/api/json` 轮询 `executable.number` 关联构建号；LeftItem 语义注意。 |
| 日志 | `logText/progressiveText?start=` 增量协议（`X-Text-Size`/`X-More-Data`）；日志中混有 ansicolor 压缩 ANSI 帧（`ha:////...` Base64），必须清洗（实测 35621 字节 → 21891 字符）。 |
| 参数 | `ChoiceParameterDefinition` 在 api/json 暴露 `choices`；**Active Choices（unochoice）不暴露**，插件专用端点 404。2026-11-19 实测修正：新版 Jenkins（2.555.2）对 `GET /job/{job}/build?delay=0sec` 返回 **405 但响应体即完整参数化构建表单 HTML**（unochoice 动态参数选项已服务端渲染进 `<select>`），`request_text` 放行 405 读体后解析选项成功——BRANCH 分支参数恢复下拉（此前降级文本的根因有二：①表单定位标记 `name="value.{参数名}"` 只适配旧版，新版参数名在隐藏 input `<input name="name" type="hidden" value="...">` 中、select 统一 `name="value"`，须两代兼容定位+按 `</select>` 收口；②405 被状态码校验拦截读不到表单）。测试：`tests/test_jenkins_form_choices.py`。 |
| 报告 | 该实例 `testReport` 404、构建产物为空（未发布 JUnit/HTML 报告），报告页暂缓，后端已预留位。 |

**关键缺陷教训**：httpx `Headers` 大小写不敏感，转普通 dict 后 `location`/`x-text-size` 均为小写键，调用方必须用小写键取（已统一在 client service 规范化为小写）。

## 架构与边界

```
App(uni-app)
  panel-jenkins(面板) + pages/jenkins/console(日志页)
        │ /jenkins/*（平台 Token + jenkins:* 权限）
  server/modules/jenkins
        controller（路由/鉴权/Pydantic VO）
        ├── service/jenkins_client_service.py      # httpx.AsyncClient、Basic 注入、crumb 兜底、ANSI 清洗、错误转译
        ├── service/jenkins_instance_service.py    # 实例 CRUD + 连通性测试
        ├── service/jenkins_job_service.py         # Job 列表/详情/参数归一 + Active Choices 表单 HTML 兜底
        ├── service/jenkins_build_service.py       # 触发（队列轮询）/状态/历史/停止 + 审计
        ├── service/jenkins_console_service.py     # progressiveText 增量代理（12 万字符封顶）
        ├── dao/jenkins_dao.py                     # 实例/审计 DAO（无业务逻辑）
        ├── entity/do/jenkins_do.py                # jenkins_instance、jenkins_build_audit
        ├── entity/vo/jenkins_vo.py                # camelCase Pydantic 契约；JOB_NAME_PATTERN 限顶层 Job
        └── perms.py                               # jenkins.root 目录 + 8 个 F 按钮权限
        │ credential_binding(business_type=jenkins, projection_type=basic_auth)
  modules/credential（加密快照 / 域名白名单 / 解析投影）
        │ Basic Auth
  Jenkins REST API
```

- 分层遵守 AGENTS.md：controller 只做协议/鉴权；service 单一职责分文件；dao 只数据访问；无 re-export shim。
- Job 名约束 `^[A-Za-z0-9][A-Za-z0-9._-]*$`：只支持顶层 Job，天然排除目录穿越；文件夹/多分支子任务为已知限制。
- 队列关联最多等 8 秒（1 秒间隔）；超时返回 `queueItemId` + `resolved=false`，App 引导去构建历史观察。

## App 端设计

- 宿主页新增 `jenkins` 面板（`HOME_PANELS` + `PANEL_PERMISSIONS['jenkins']`，`jenkins:job:list || jenkins:build:list || jenkins:instance:list` 任一即可见）。
- 构建表单按后端归一的四类参数渲染；`choicesMissing` 参数显示"选项不可用，按文本填写"。
- 日志页独立路由 `pages/jenkins/console`：3 秒增量轮询（`offset` 续传）、自动滚动开关、暂停/继续、onHide/onUnload 停轮询、50 万字符展示上限（超限停追加提示网页端）。
- 触发成功且已关联构建号 → 自动跳日志页形成闭环。

## 2026-11-15 模型收敛：实例合并进绑定（当前生效模型）

评审结论落地：实例层取消，**业务类型=jenkins 的启用绑定即实例**。

- `jenkins_instance` 表废弃（启动 `_drop_legacy_jenkins_tables` 自动 DROP）；资源路径 `/jenkins/bindings/...`，App 契约 `bindingId`（与后端同步发版，破坏性变更）。
- `auth_credential_binding.owner_scope`：`shared`（管理员建的共享实例，全员可见）/ `personal`（用户自建，仅创建者可见）；启动自动补列。
- 凭证选择 = 绑定显式引用（binding_id），无按业务类型隐式匹配；换 Token 就地换绑定引用的凭证，绑定主键不变。
- Web「Jenkins账号」页（`views/jenkins/index.vue`，C 菜单 jenkins.account，权限 jenkins:job:list）：个人连接自助 CRUD（保存实时验证失败回滚、Token 留空沿用、编辑不回显 Token）+ 设为默认。
- 每用户默认连接：sys_user_config（configType=jenkins / configKey=default_binding），Web/App 共用；绑定删除时清理引用。
- 个人地址白名单：系统参数 `jenkins.personal.allowed_hosts`（参数设置可视化，启动播种，默认空=禁止自填），保存+调用双重校验防 SSRF。
- `jenkins_user_binding` 中间表方案被否决：个人连接直接建 personal 绑定，解析无优先级/回退逻辑。
- 审计：`jenkins_build_audit` 重建为 `binding_id + owner_scope` 口径（旧结构自动删重建，数据可丢弃）。

## 部署清单

1. 服务端重启（`init_create_table` 自动建 `jenkins_instance`/`jenkins_build_audit`；手动初始化环境执行 `server/sql/20261114_jenkins_instance_build_audit.sql`）。
2. 角色管理为角色勾选「Jenkins构建」按钮权限。
3. 统一凭证管理：建 `basic_auth` 凭证 + `jenkins` 绑定（域名白名单必配）。
4. `POST /jenkins/instances` 创建实例（Web 管理页规划中）。
5. App 重新打包。
