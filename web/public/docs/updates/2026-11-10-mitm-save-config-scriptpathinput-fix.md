# 2026-11-10 mitmproxy 保存配置无响应修复（scriptPathInput 残留引用）

## 问题现象

mitmproxy 设置弹窗点击「保存配置」无任何响应，agent 日志报：

```
前端js_rejection: scriptPathInput is not defined
```

## 根因

`e670d9eb`（11-07）将脚本配置从单文件 `script_path` 升级为 `script_entries` 列表并删除了设置弹窗里的脚本路径输入框（`scriptPathInput`），但保存回调中的赋值行 `config.script_path = scriptPathInput.value.trim();` 漏删。此后每次点保存，回调执行到该行即抛 `ReferenceError` 中断——整个保存动作静默失败（Promise 异常无兜底提示），期间新增的配置项（录制回放、内存上限、粘性 Cookie 等）全部无法保存生效。

## 修复

- 删除保存回调中的残留赋值行（`ui_web/static/js/pages/mitm.js`，原 2384 行）。
- 全文件检索确认 `scriptPathInput` / `script_path` 无其他残留引用；`script_entries`（列表配置）保存逻辑不变。

## 教训

删除配置字段时必须同时清理「读（表单定义/回显）+ 写（保存回调赋值）」两端；本次只删了读端，写端赋值行存活 3 天后才被首次点保存暴露。`node --check` 只验语法不验未定义引用，此类漏删在保存前不会报错。

## 验证

- `node --check` 通过；`grep` 确认无残留引用。
- 修复后点保存可正常走到保存回调后续逻辑（保存 → 关闭弹窗 → 配置生效）。

## 部署

仅 client_new 前端静态资源改动，需重新打包客户端。
