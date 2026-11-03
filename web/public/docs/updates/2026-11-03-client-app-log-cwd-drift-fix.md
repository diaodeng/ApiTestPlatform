# 2026-11-03 客户端程序日志tab「logs目录不存在」修复

## 现象

客户端（client_new）程序日志页签点击「监听日志」提示 `logs 目录不存在`，此前一直正常；多发生在通过开机自启动方式拉起的客户端上。

## 根因

- 写日志端 `client_new/utils/logger.py` 一直使用绝对路径 `get_client_root_dir() / "logs"`，日志文件正常落在程序根目录；
- 读日志端 `client_new/ui_web/api/log_api.py` 的 `list_log_files()` / `get_app_log_file()` 却用相对路径 `Path("logs")`，按进程当前工作目录（CWD）解析；
- 双击 exe 启动时 Windows 默认 CWD = exe 所在目录，相对路径碰巧命中，所以「一直正常」；
- 开机自启动（计划任务/注册表 Run 项/服务等）CWD 通常是 `C:\Windows\System32` 或用户目录，相对路径找不到 `logs`，于是报目录不存在。该缺陷自 log_api 上线即存在，非近期改动引入。

## 修复

- `client_new/ui_web/api/log_api.py`：两处 `Path("logs")` 改为 `get_client_root_dir() / "logs"`，与写日志端路径锚定一致；删除不再使用的 `pathlib.Path` 导入。

## 验证

- 语法检查通过；
- 模拟 CWD 漂移（`cd C:\Windows\Temp` 后调用接口）：`get_app_log_file` 与 `list_log_files` 均正确返回程序根目录下的日志文件。

## 部署提示

- 仅客户端（client_new）改动，需重打包客户端并更新现场；服务端与 Agent（web_case 执行端）无改动。
