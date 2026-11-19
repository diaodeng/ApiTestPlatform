---
title: 2026-11-19 Jenkins 动态参数下拉支持修复
type: update
date: 2026-11-19
---

# 2026-11-19 Jenkins 动态参数下拉支持修复

## 变更主题

App「Jenkins构建」面板触发参数化构建时，动态参数（如 QTR 任务的 `BRANCH` 分支参数）由"文本手输"恢复为"下拉选择"。

## 背景

- `BRANCH` 参数是 Jenkins Active Choices（unochoice）插件的动态参数，`api/json` 中无 choices 字段；
- 后端本有"解析参数化构建表单 HTML 兜底"逻辑，但老定位标记 `name="value.{参数名}"` 只适配旧版 Jenkins 表单；
- dev Jenkins 升级到 2.555.2 后表单结构变化（参数名移到隐藏 input `<input name="name" type="hidden" value="...">`，select 的 name 统一为 `value`），定位失败 → 选项解析为空 → App 降级文本手输；
- 另一独立缺陷：新版 Jenkins 对 `GET /job/{job}/build?delay=0sec` 返回 HTTP 405（响应体即完整表单 HTML），旧状态码校验直接抛错，表单内容根本没被读到。

## 修复内容

1. `server/modules/jenkins/service/jenkins_job_service.py`
   - `_fetch_choices_from_form`：定位策略改为两代兼容——优先新版隐藏 input 定位（新增 `_extract_select_window_by_hidden_input`），失败回退老版 `name="value.{参数名}"` 标记；
   - 选项截取从"固定 20000 字符窗口"改为"到 `</select>` 收口"，避免同页多参数共用 `name="value"` 时误吞其他参数选项。
2. `server/modules/jenkins/service/jenkins_client_service.py`
   - `request_text` / `_raise_for_status` 新增 `allow_status` 参数，表单兜底场景放行 405 读响应体（401/403/404 等仍按错误处理）。
3. 新增测试 `server/tests/test_jenkins_form_choices.py`（7 个用例）：新旧两代表单结构、跨参数污染防护、无收口降级、405 放行。

## 验证

- dev 实例（Jenkins 2.555.2，QTR 任务）端到端实测：`BRANCH` 返回 choice + 8 个分支选项（feature/theme-pilot、master、master_params 等），App 渲染为下拉；
- `pytest tests/test_jenkins_form_choices.py` 7 passed；`ruff check` 通过。

## 影响范围与部署

- 仅服务端两个文件 + 新增测试，**App 端零改动**（choice 渲染链路原有）；
- 部署：服务端重启即可；Web/App 无需重打包；
- 兼容性：新版/旧版 Jenkins 表单均可解析；纯前端 AJAX 填充选项且表单无静态渲染的场景仍降级文本（原有行为）。
