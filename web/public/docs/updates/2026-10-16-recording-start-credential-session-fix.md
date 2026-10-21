# 2026-10-16 修复开始录制/保存凭证/回写凭证报错

## 问题现象

- 配置任务或 Web 测试管理点「开始录制」且选择了登录凭证时报错：`object ChunkedIteratorResult can't be used in 'await' expression`；
- 同类隐患：录制停止后「保存为新凭证」或「回写所选凭证」接口也会触发同一报错。

## 根因

Web 录制域控制器全部注入**同步数据库会话**（`Depends(get_db)`），但凭证域异步化后（e6cb7af8）相关读取接口只剩异步实现，对同步会话执行 `await db.execute()` 必然报错——同步 Session 的 `execute()` 返回 `ChunkedIteratorResult`，不是协程。此前未勾选凭证的录制不进这条分支，因此问题在凭证绑定被用于录制时才暴露。

## 修复

会话类型自适应（与 AgentDao 既有模式一致）：

- `CredentialResolveService.resolve_playwright_storage_state`：db 是同步 Session 时自动路由到新增的 `resolve_playwright_storage_state_sync`；异步链路（配置任务运行域）行为不变；
- `CredentialDao.get_credential / get_binding`：同步 Session 自动走对应 `*_sync` 变体。

## 涉及文件

- server/modules/credential/service/credential_resolve_service.py
- server/modules/credential/dao/credential_dao.py

## 验证

同步会话路由单测断言通过；credential/recording 相关 57 个测试全过；全量套件中与本次改动无关的既有交叉污染失败（test_post_async 组合运行时建表冲突、feishu 事件引擎测试）在 HEAD 上同样失败，单文件运行均通过。
