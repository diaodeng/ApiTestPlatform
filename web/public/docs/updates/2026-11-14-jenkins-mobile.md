# 2026-11-14 Jenkins构建移动端模块上线（App + 后端代理 + 凭证托管）

## 变更主题

新增「Jenkins构建」能力：移动端 App 直接触发/观察/停止 Jenkins 构建并查看控制台日志。整体架构为「一个 App + 一套平台登录 + 后端托管 Jenkins 凭证 + 后端代理调用 Jenkins API」，App 不接触 Jenkins 账号密码。

## 新增

- **后端 `server/modules/jenkins/`**（controller/service/dao/entity/perms 全套分层）：
  - 实例管理：`jenkins_instance` 表（地址 + 统一凭证绑定引用，App/调用方只传实例 ID，杜绝客户端传 URL 的 SSRF 风险）；连通性测试接口。
  - Job 服务：列表/详情/参数定义归一（text/choice/boolean/password 四类）。Active Choices 动态参数在 `api/json` 不暴露选项（实测确认），尝试构建表单 HTML 兜底解析（`<option>` 提取），Jenkins 对 API Token 会话的 GET 表单返回 405 时按「选项缺失」降级（`choicesMissing=true`，App 转文本输入预填默认值）。
  - 构建服务：`buildWithParameters` 触发（201 + `Location` 队列项）→ 短轮询 `/queue/item/{id}`（最多 8 秒）关联构建号，超时返回 `queueItemId` 降级；状态查询、最近构建、停止（落审计）。
  - 日志服务：`progressiveText` 增量代理（`X-Text-Size`/`X-More-Data` 协议实测验证），**清洗 ANSI 转义与 ansicolor 压缩帧**（实测日志 35621 字节清洗后 21891 字符纯文本），单次返回 12 万字符封顶（超限标记 `truncated`）。
  - 操作审计：`jenkins_build_audit` 表记录真实操作人（触发/停止），Jenkins 侧只看到共享服务账号。
  - 权限：`jenkins:*` 权限码经 `perms.py` 注册（目录 + 8 个按钮权限），角色管理界面可直接分配。
- **统一凭证管理扩展**：新增 `basic_auth` 凭证类型（用户名 + 密码/Token → `Authorization: Basic` 投影），`jenkins` 业务绑定类型；Web 凭证页同步新增类型选项与表单。
- **App 端**：新增 `panel-jenkins` 面板（实例芯片切换 / Job 列表 / 参数化构建动态表单 / 构建历史弹层 / 停止构建二次确认）与 `pages/jenkins/console` 增量日志页（3 秒轮询、自动滚动开关、暂停/继续、离开页面停止轮询、50 万字符展示上限）；菜单/默认页面/权限过滤同步接入。
- **SQL**：`server/sql/20261114_jenkins_instance_build_audit.sql`（create_all 自动建表，脚本仅手动初始化环境用）。

## 实测验证（真实 Jenkins 2.555.2，http://192.168.100.12:8081）

- Basic + API Token 认证通过；Jenkins ≥2.96 对 API Token 豁免 CSRF crumb（后端保留 403 自动取 crumb 重试兜底）。
- Job 列表/详情、参数定义（含 Active Choices 降级路径）、构建列表、构建状态全链路通过。
- 触发构建：201 + 队列项解析通过（修复了 httpx 头转 dict 后键小写、`Location` 大小写敏感取不到的缺陷——头键统一小写化）。
- 日志增量：首屏 35621 字节 → 清洗 21891 字符，`start=offset` 续拉 0 字符（增量语义正确）。
- 队列阻塞场景（执行器占用）按设计返回 `queueItemId`、`resolved=false` 降级。
- `uv run ruff check` 新增代码全绿；凭证相关测试 17 条通过；web `npm run build:prod`、app `npm run build:h5` 构建通过。

## 发现的既有问题（与本次改动无关）

- QTR 任务 #312 构建失败，原因为 Jenkins 侧 `Error fetching remote repo 'origin'`（git 拉取失败），此前 3 次构建均成功，属 Jenkins 环境问题。

## 已知限制

- 不支持文件夹/多分支子任务（Job 名仅顶层路径段）。
- Active Choices 参数在移动端降级为文本输入（选项由 Groovy 脚本动态计算，API 无法稳定获取）。
- 当前 Jenkins 未发布 JUnit 测试结果（`testReport` 404），测试报告页暂未提供，后端已预留。
- Web 端实例管理页未实现，暂通过 `POST /jenkins/instances` 接口维护。

## 相关文档

- 用户说明：`web/public/docs/jenkins_mobile.md`（新增）、`mobile_app.md`（九模块同步）、`credential_management.md`（凭证类型）。
- wiki：`wiki/features/jenkins_mobile_build.md`。
