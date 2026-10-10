# 日志中心（服务端日志 / 客户端日志 / App日志）功能设计

> 2026-10-10 实施。目标：在 Web 端集中查看三类日志——平台服务端自身运行日志、
> 各台在线 client_new 客户端本机运行日志、用户授权上传的移动端 App 运行日志，
> 全部只读，支持搜索与（前两者）准实时查看。

## 背景与决策

- 排查线上问题时日志分散在三处：server 机器 `server/logs/`、各客户端机器
  `client_new/logs/`、用户手机 App 私有目录 `_doc/app_runtime.log`，此前只能
  登录对应机器或由用户手动复制，效率低。
- 三类日志的可达性不同，方案分三路：
  1. **服务端日志**：文件就在 server 本机 → 直接读文件系统；
  2. **客户端日志**：文件在客户端机器 → 经既有 Agent WebSocket 通道转发只读命令
     （新协议 requestType=9），日志不出客户端，只回传清单/增量文本/搜索命中行；
  3. **App 日志**：手机日志无长连接、量小（约 200KB 旋转），实时不值得 →
     用户授权后**手动上传**全量到 server，Web 端事后查看。
- 实时方案选择：服务端日志用"前端 2 秒轮询增量字节偏移"而非 WebSocket 推送——
  轮询无状态、断线自愈、实现简单；增量接口读文件尾部新字节，成本可忽略。
  客户端日志同理（中间还隔着 client WS 一跳，推送需要客户端维护订阅状态，不做）。
- 权限收敛管理员：三类日志都可能含工单数据、配置、凭证等敏感内容。
  `monitor:serverlog:view` / `qtr:agentlog:view` / `qtr:applog:view`。

## 架构与代码位置

### 通用文件读取工具（跨链路共享能力下沉）

`server/utils/log_file_reader.py`——无 DB、无网络副作用的纯工具：

- `ensure_line_index`：为日志文件建"行号→字节偏移"索引（`.lineidx` 同目录文件，
  size/mtime/encoding 校验，变化自动重建），任意行区间 O(1) seek；
- `read_lines_by_index` / `read_tail_lines` / `read_page_lines`：分页与倒序取尾，
  超长行按 `MAX_LINE_LENGTH=102400` 截断；
- `search_keywords`：ripgrep 子进程（fixed-strings 多 `-e` 任意匹配，
  `--max-columns` 防超大行），无 rg 自动 Python 逐行降级；
- `iter_new_text`：从字节偏移读新增完整行（实时 tail 核心），无完整新行时
  偏移不推进避免半行撕裂；
- `LogFileReadError(code, message)`：业务错误（FILE_NOT_FOUND/OFFSET_INVALID 等）。

设计参照工单日志 `LogService` 的行索引+rg 模式但完全解耦；工单 LogService 后续
可逐步迁移到该工具（本次未动，避免回归）。

### 一期：服务端日志

- 模块：`server/modules/monitor_log/`（service + controller + perms）。
- 数据源：`utils/log_util.py` 的 `log_dir`（cwd/logs），新式按天目录
  `YYYY-MM-DD/{app,error,mock}.log` + 历史平铺 `YYYY-MM-DD.log`/`error_*.log`/
  `mock_*.log`（读取时目录优先、平铺回退；列表两来源归并）。
- 接口（router `/monitor/server-log`，全部 `run_in_threadpool` 包同步文件 IO）：
  - `GET /dates` 日期列表；`GET /files?date=` 文件清单（含行数，顺手建索引）；
  - `GET /page|/tail` 分页/末尾；`GET /increment?offset=` 实时增量（返回
    text/offset/fileSize）；
  - `POST /search` 搜索；`GET /line` 单行上下文；`GET /offset-by-line` 行号转偏移。
- 防注入：日期正则 `^\d{4}-\d{2}-\d{2}$` + resolve 后必须位于日志根内；
  类型仅 app/error/mock 枚举白名单，不接受前端传文件路径。
- 权限菜单：`admin.monitor.serverlog`（component `monitor/serverLog/index`）。

### 二期：客户端日志（requestType=9）

- **client_new 侧** `services/agent_log_service.py`（只读，无任何写/删）：
  - `log_files`：列 logs 目录一层 `*.log`（name/size/mtime_ms）；
  - `log_read`：按 name+offset 读增量（返回 text/offset/file_size/rotated），
    offset > file_size 判定文件轮转返回 `rotated=True` 让服务端重置；
    **大行处理（2026-10-10 修复）**：窗口内无换行时先扩窗重读（上限 1MB
    `MAX_LINE_WINDOW_BYTES`），扩窗后仍无换行且已到文件末尾则截断输出半行并
    推进偏移（`truncated_line=True`），仅当后面还有字节才保守等待——原实现
    "无换行不推进"遇超 256KB 的单行（任务下发 payload 全量记录，实测 337KB+）
    偏移永久卡死，实时刷新从此不再更新（根因复盘见 updates/2026-10-10）；
  - `log_page`（2026-10-10 新增）：按页码读行区间，真实行号（1-based），
    page 负数表示倒数第 N 页（-1=最后一页）；行索引 `_get_line_offsets` 按
    `(文件路径, 文件大小)` 缓存、变化即全量重扫（MB 级毫秒完成）；默认 500 行/页
    上限 2000；单行截断 4096 字符标 `truncated`；单响应字节软上限 2MB；
    文件以 `\n` 结尾时剔除索引末位幻影空行；
  - `log_search`：关键字逐行扫描（任意匹配、可忽略大小写），单次上限 200 命中、
    60 秒扫描保护；
  - 路径校验：拒绝 `\\ / : ..` 前缀、仅 `.log` 后缀、resolve 后必须位于
    `get_client_root_dir()/logs` 内。
  - **响应契约**：命令结果统一包装为 `{success, data:{...}}`——业务数据必须收在
    `data` 字段。原因：server 的 `agent_service.py` 会把响应装进 `AgentResponseWebUI`
    Pydantic 模型（`extra="ignore"`），顶层未声明字段（如 files/text/hits）会被
    **静默丢弃**导致服务端取空报"未知错误"；与 requestType=7 资源协议的 data
    契约对齐（实施首日实测踩坑后修正）。**层级澄清**：`AgentResponseWebUI.data`
    收到的就是 client `_wrap` 里 `data` 键的值——即 client 原始 result 本身
    （success 与业务键同层），`_extract_business_payload` 原样返回该 dict，
    代理层直接从中取业务键，**不存在第二个 data 层**。
  - 分发挂接：`server/agent_server.py` `RequestTypeEnum.client_log = 9`，与
    hosts_manage=8 同构的 elif 分支。
- **server 侧**：
  - `agent_service.py`：`CLIENT_LOG_REQUEST_TYPE = 9` 加入响应打包与超时分支的
    类型白名单（AgentResponseWebUI 形态，业务数据在 `data` 字段）；
  - `module_qtr/service/agent_log_proxy_service.py`：包装 `send_message` +
    响应契约校验（success/error 透传），`_extract_business_payload` 从
    `AgentResponseWebUI.data` 取业务数据；`_camel_keys` 把 client 返回的 snake 键
    （mtime_ms/line_no/scanned_lines）统一转 camel（mtimeMs/lineNo/scannedLines）
    供浏览器契约，files/read_page/read_increment/search 四方法；
  - `module_qtr/controller/agent_log_controller.py`：`/qtr/agent-log`
    （agents/files/content/page/search），agent_code 取自连接池 `agents` 即在线事实源；
    page 接口参数 name/page/pageSize(alias)/order（asc|desc 正则校验）；
  - 权限菜单：`admin.monitor.agentlog`（component `monitor/agentLog/index`）。
- **web 侧** `views/monitor/agentLog/index.vue`：浏览/实时双模式（2026-10-10 重构）——
  浏览模式（默认）按页翻阅全文件（page=-1 加载最后一页，真实行号，首页/上下页/
  末页/跳到最新）；实时模式勾选后从"文件大小-512KB"起读 + 增量轮询追新
  （行号为展示序号，增量模式的结构性限制）；「自动换行」开关切换
  `pre-wrap`（折行）/`pre`（不折行横向滚动）；超长截断行带「超长截断」标记；
  搜索结果直接展示（命中行留在客户端）。

### 三期：App 日志（授权上传）

- **授权模型**：`sys_user_config`（type=`app`，key=`log_upload_enabled`，
  value=`{"enabled":bool}`），按账号云端存储；App 个人中心 switch 直写
  `/system/user-config/current`（与 Web 共用接口）。
- **App 端**：
  - `utils/logger.js` 新增 `uploadLoggerText(serverUrl, token, reason)`：
    flush → `readLoggerText()` 全文 → `uni.request` POST JSON
    `{logText, reason}` 到 `/monitor/app-log/upload`（不走 uploadFile：内存字符串无
    filePath，落临时文件徒增 IO 与兼容风险；**路径必须与 server 注册的
    `/monitor/app-log/{...}` 前缀一致**，实施首日写成 `/app/log/upload` 导致 404 后修正）；
  - `pages/mine/mine.vue`：授权开关（onShow 读云端回显，变更即存，失败回滚 UI）；
  - `pages/app-log/app-log.vue`：上传按钮 → 前端二次校验云端开关 → 确认弹窗 →
    上传；未授权提示去个人中心开启。
- **server 侧** `modules/monitor_log/`：
  - `service/app_log_upload_service.py`：`save_upload`（服务端**二次校验**授权
    ——HTTP 层认证不能代替业务授权；超 200 万字符截尾保留最新；每用户保留最近
    5 份 `_cleanup_old_uploads`；落盘 `server/data/app_logs/{user_id}/` + 同名
    `.meta.json` 元数据）、`list_users_with_uploads`、`list_uploads`、
    `read_upload`（文件名模式 `^\d{8}_\d{6}\.log$` 白名单，默认尾部 200KB）；
  - `controller/app_log_controller.py`：`POST /monitor/app-log/upload`
    （登录态即可、无菜单权限）；`GET /users|/uploads|/content`
    （`qtr:applog:view`）；
  - 权限菜单：`admin.monitor.applog`（component `monitor/appLog/index`）。

## 关键设计点

1. **安全三原则**：路径参数全部白名单化（日期正则/类型枚举/文件名模式），
   resolve 后校验位于基目录内；接口只接受"名字"不接受路径；日志查看动作
   （search/read）写审计日志（`log_view_audit`）。
2. **增量坐标系**：tail 返回的 offset 与 increment 的 offset 同一坐标系（文件
   字节偏移）；轮转（跨天/清理）时 offset 越界，`rotated`/`OFFSET_INVALID`
   显式上报，前端重置从头读——不留静默失败。
3. **上传授权双层校验**：App 端上传前查开关（体验层提示）+ 服务端落盘前再查
   一次（安全层强制），防止仅前端校验被绕过；开关关闭时服务端拒绝新上传，
   已上传历史由管理员侧可见（保留审计能力）。
4. **隐私边界**：App 日志由 logger 机制保证不含请求/响应体与 token；上传有
   确认弹窗；开关只放开"手动上传"，不做自动/静默上传。

## 验证记录

- `uv run ruff check`：本次新增/修改文件全部通过（仓库存量 594 个错误与本次无关，
  已用 stash 对照确认）。
- 服务端日志 service 直接对真实日志目录冒烟：日期归并 93 天（新式+legacy）、
  tail/increment 偏移衔接、legacy 日期读取回退、搜索、防穿越全部通过。
- client_new：stub 依赖单测 log_files/log_read（含 261KB 分块续读）/log_search/
  路径穿越拦截/后缀拦截/rotated 判定；真实环境导入 agent_server 成功
  （枚举=9）。
- app_log_upload_service：授权/未授权双路径、落盘、清单、尾部读取、文件名
  防注入通过；测试产物已清理。
- web `npm run build:prod` ✓、app `build:h5` ✓。

## 已知边界与后续方向

- server 全量 `ruff check .` 存在 594 个存量错误，不属于本次改动范围。
- 实时模式行号为展示序号（增量模式无法对齐文件真实行号）；浏览历史请用
  分页模式（真实行号）。
- 增量读取超长单行上限 1MB：超过 1MB 的单行会被截断输出（`truncated_line=True`），
  实时流不中断；分页模式单行截断 4096 字符（带「超长截断」标记）。
- 服务端日志页搜索暂无上下文展开（`/line` 接口已具备，前端未接），需要时补充。
- 工单 LogService 向 `log_file_reader` 的迁移（收编行索引/rg 重复实现）留作
  后续重构。
- App 上传 `reason` 备注字段已预留（UI 当前传空串）。
