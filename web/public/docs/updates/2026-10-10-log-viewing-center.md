# 2026-10-10 - 日志中心：服务端日志/客户端日志/App日志在线查看

## 新增

- 新增「系统监控 → 服务端日志」：在线查看平台后端自身运行日志（app/error/mock 三类，按天），支持末尾视图、分页浏览、2 秒增量实时刷新、ripgrep 关键字搜索（无 rg 自动 Python 降级）、搜索命中跳转与级别着色。权限 `monitor:serverlog:view`。
- 新增「系统监控 → 客户端日志」：远程查看在线 client_new 桌面客户端本机运行日志，支持文件清单、末尾预览、增量实时刷新、客户端本机关键字搜索（日志不出客户端，只回传命中行）。权限 `qtr:agentlog:view`。
- 新增「系统监控 → App日志」：查看用户主动上传的移动端 App 运行日志，按用户、按上传批次组织，支持关键字过滤；每用户保留最近 5 次。权限 `qtr:applog:view`。
- App 端新增「允许服务端查看运行日志」授权开关（个人中心，按账号存 sys_user_config，默认关）与「上传到服务端」按钮（运行日志页，上传前二次校验云端授权）。
- 服务端日志查看的通用文件能力下沉为独立工具 `server/utils/log_file_reader.py`（行索引/分页/倒序/搜索/增量读取），供后续工单日志等场景复用。

## 技术说明

- 服务端日志接口前缀 `/monitor/server-log`（dates/files/page/tail/increment/search/line/offset-by-line），新模块 `server/modules/monitor_log/`。
- 客户端日志走既有 Agent WebSocket 通道新协议 requestType=9（log_files/log_read/log_search，只读，白名单锁定客户端 logs 目录内 `*.log`），server 侧代理 `/qtr/agent-log/*`；增量读取基于字节偏移，文件轮转（跨天）时返回 rotated 标记由前端重置。
- App 日志上传 `POST /monitor/app-log/upload`（登录态即可，服务端二次校验授权开关 `app/log_upload_enabled`），查看 `/monitor/app-log/users|uploads|content`（管理员）。上传为 JSON 体 logText 字段，服务端按用户落盘 `server/data/app_logs/{user_id}/`。
- 三类日志接口路径参数全部白名单化（日期正则、类型枚举、文件名模式），杜绝任意文件读取。

## 影响范围

- Web 系统监控新增三个页面（serverLog/agentLog/appLog）。
- client_new 升级到含 requestType=9 协议的版本后才能被远程查看日志。
- App 端升级后个人中心与运行日志页新增开关与上传入口。
- 日志内容含敏感信息，三个权限标识默认仅授予管理员角色。
