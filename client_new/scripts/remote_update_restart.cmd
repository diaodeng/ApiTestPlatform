@echo off
REM =====================================================================
REM QTRClientNew 远程覆盖更新 + 计划任务重启脚本（远程终端执行）
REM
REM 用法（示例，按实际路径调整）：
REM   1. 先把新文件上传到远端某个暂存目录，例如 C:\update_staging\portable\
REM      （即新版的 QTRClientNew_portable 目录内容，含 QTRClientNew.exe、_internal 等）
REM   2. 修改下方三个变量后执行本脚本
REM   3. 执行完可再执行验证命令确认自动连接结果（见文件末尾注释）
REM =====================================================================

REM ---- 三个按实际环境修改的变量 ----
set "STAGING=C:\update_staging\portable"
set "TARGET=C:\QTRClientNew_portable"
set "TASKNAME=QTRClient"

REM ---- 1. 杀旧实例（必须：单实例互斥体会让新启动静默退出；旧进程锁文件导致覆盖失败）----
taskkill /f /im QTRClientNew.exe 2>nul
timeout /t 2 /nobreak >nul

REM ---- 2. 覆盖程序文件：/e 含子目录 /xd 排除 storage(配置) logs(日志) ----
robocopy "%STAGING%" "%TARGET%" /e /xd storage logs
REM robocopy 退出码 0-7 均为成功，>=8 才是失败
if errorlevel 8 (
    echo [错误] 文件覆盖失败，robocopy 退出码 %errorlevel%
    exit /b 1
)

REM ---- 3. 开启启动自动连接（新版 exe 自带该参数；改写 TARGET\storage\data\agent_config.json）----
"%TARGET%\QTRClientNew.exe" --agent-auto-connect on
if not exist "%TARGET%\storage\data\agent_config.json" (
    echo [警告] 配置文件不存在，请确认 storage 目录是否被误覆盖
)

REM ---- 4. 注册并运行计划任务：把 GUI 进程投到已登录的控制台会话 ----
REM /it = 仅在用户已登录的交互会话运行；/rl highest = 最高权限；/sc onlogon = 登录时也自启
schtasks /create /tn "%TASKNAME%" /tr "\"%TARGET%\QTRClientNew.exe\"" /sc onlogon /it /rl highest /f
schtasks /run /tn "%TASKNAME%"

REM ---- 5. 确认进程已启动 ----
timeout /t 5 /nobreak >nul
tasklist | findstr /i QTRClientNew

REM =====================================================================
REM 验证自动连接结果（构建完成后手动执行或追加到脚本末尾）：
REM   type "%TARGET%\logs\<当天日期>.log" | findstr /i "自动连接"
REM 预期日志：
REM   自动连接已开启，启动时自动连接服务器: ws://...
REM   启动 Agent 连接: ws://.../<MAC>
REM   [agent-client-loop] Agent 连接成功 / state_changed
REM =====================================================================
