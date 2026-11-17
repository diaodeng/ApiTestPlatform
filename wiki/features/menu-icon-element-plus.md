---
title: 菜单图标全量迁移 Element Plus
type: feature
source_type: code
created: 2026-10-24
updated: 2026-10-24
---

# 菜单图标全量迁移 Element Plus

## 背景

侧边栏/顶部导航的菜单图标此前只认本地 SVG 雪碧图（`web/src/assets/icons/svg/*.svg`，共 86 个，经 `vite-plugin-svg-icons` 注入），后端 `perms.py` 注册的图标名一旦不在其中（如 cpu、calendar、setting、terminal 等 Element Plus 命名风格的 7 个名字、9 个菜单），`<use xlink:href="#icon-xxx">` 引用落空，菜单图标空白。

排查发现 `@element-plus/icons-vue@2.3.1` 早已是依赖且在 `main.js` 全量全局注册（`web/src/components/SvgIcon/svgicon.js`），站内已有 31 个 `.vue` 页面直接使用 EP 图标；而本地 86 个雪碧图图标本身是多来源杂凑（iconfont 导出、RuoYi 原版），粗细/网格并不统一。为彻底解决并统一风格，决策全量迁移：菜单图标统一切到 Element Plus 图标，本地图标库保留兼容（页面内部固定图标仍用）。

## 双轨渲染机制

菜单图标名约定两种前缀形态，由 `SvgIcon` 组件统一分流：

- `el-icon-` + EP 图标 kebab-case 名（如 `el-icon-cpu`、`el-icon-document-copy`）：走 `<el-icon><component :is="组件对象"/></el-icon>` 渲染；
- 其余名字：维持雪碧图 `<use xlink:href="#icon-xxx">` 渲染（兼容历史手工配置与本地图标）。

核心文件：

| 文件 | 职责 |
|---|---|
| `web/src/components/SvgIcon/elementIcons.js` | EP 图标 kebab ↔ 组件映射表（`elementIconMap`/`elementIconNames`）、前缀判断与解析函数，SvgIcon 与 IconSelect 共用 |
| `web/src/components/SvgIcon/index.vue` | 双轨渲染分流；EP 未知名回退雪碧图分支 |
| `web/src/components/IconSelect/index.vue` | 菜单管理图标选择器改双 Tab：Element Plus（默认，293 个全集、搜索过滤）/ 本地图标（兼容） |
| `server/*/perms.py`（8 个文件） | 73 个 M/C 型菜单 icon 值全部替换为 `el-icon-*` |

渲染链路注意：改 `SvgIcon` 组件本身而非 `SidebarItem`，因为 `TopNav` 顶部导航同样用 svg-icon 渲染菜单图标，改组件两处同时生效；菜单管理页图标输入框前缀预览也走 svg-icon，自动获得双轨能力。

## 图标映射表（73 个菜单）

- 系统监控：data-line / monitor(客户端日志) / cellphone(App日志) / coin(缓存监控) / box(缓存列表) / timer(定时任务) / trend-charts(资源采集服务) / user-filled(在线用户) / odometer(服务监控) / memo(服务端日志)
- 系统管理：setting(目录) / user / avatar(角色) / menu / office-building(部门) / postcard(岗位) / collection(字典) / edit(参数设置) / cpu(AI Provider) / chat-dot-round(AI提示词) / operation(AI配置中心) / document-checked(AI执行审计) / lock(二次认证) / bell(公告) / key(API Key) / credit-card(统一凭证) / map-location(Host管理) / tools(系统配置) / document(日志管理目录) / tickets(Logger列表) / position(登录日志) / list(操作日志)
- 门店配置：shop(目录) / set-up(配置任务) / folder-opened(资源管理) / document-copy(步骤片段)
- 测试管理：management(目录) / suitcase / briefcase / edit-pen(DebugTalk) / folder(模块) / chat-line-round(通用提示词) / set-up(配置管理) / notebook(用例) / stopwatch(测试计划) / folder-checked(套件) / alarm-clock(执行计划) / pie-chart(报告) / home-filled(环境组) / house(环境) / mouse(Agent) / promotion(转发) / link(接口) / view(Web用例) / monitor(桌面用例) / notification(推送) / magnet(MOCK) / compass(工具) / grid(JSON工具) / scissor(对比工具)
- 工单管理：tickets(目录) / document(工单列表) / download(日志拉取) / connection(AI仓库映射) / calendar(版本管理) / refresh(工单同步配置) / search(相似工单配置) / reading(知识库) / share(工作流) / data-analysis(工单统计) / magic-stick(轻量AI测试)
- 大数据：histogram(目录) / zoom-in(查询)

EP 无 `settings/terminal/tree` 等名字，一律用语义最近的有效名替代（全集 293 个经运行时导出自动生成 kebab 清单校验）。

## 后端同步机制

`server/module_admin/service/menu_sync_service.py` 的 `sync_registered_menus` 启动时把 `perms.py` 的 icon 全量覆盖进 `sys_menu.icon`（`_sync_menu_fields`），因此改 `perms.py` 重启服务即生效，无需手工 SQL，也无数据残留。

## 实施教训（重要）

用 AST 脚本批量替换 73 处 icon 时踩坑：**CPython ast 的 `col_offset`/`end_col_offset` 是 UTF-8 字节偏移，不是解码后字符串的字符偏移**。菜单名含中文的一行式调用（如 `M("ticket.root", "工单管理", ...)`），按字符偏移替换会把起点右移 2×中文字数，损坏字符串字面量（5 个多行调用文件未受影响，3 个含一行式中文调用的文件损坏）。修复：替换必须在字节流上进行（按 `b"\n"` 切行计算行起始字节偏移，行号-1 + 字节列 = 全文偏移），并从后往前替换。该教训对所有"AST 定位 + 文本手术"类批量改造适用。

## 验证

- 8 个 perms.py 语法全量 ast.parse 通过；diff 精确 73 增 73 删；
- 注册表重启模拟导入后 73 个 M/C 菜单 icon 全部命中 EP 有效名清单，0 非法；
- perms.py 8 文件 ruff 与改动前完全一致（7 个存量 E501），零新增；
- 前端 `vite build` 生产构建通过（环境无法联网安装存量缺失依赖 sql-formatter，验证时临时 external，未改动项目配置）。

## 第二轮：页面固定图标统一（同日追加）

全库排查发现除菜单外还有约 20 处静态本地图标与 3 类非 EP 写法，已全部统一：

| 位置 | 迁移前 | 迁移后 |
|---|---|---|
| `Navbar.vue` 顶栏帮助 | 雪碧图 question | `el-icon-question-filled` |
| `Screenfull` 全屏切换 | fullscreen / exit-fullscreen | `el-icon-full-screen` / `el-icon-scale-to-original` |
| `SizeSelect` 布局大小 | 雪碧图 size | `el-icon-operation` |
| `HeaderSearch` 全局搜索 | 雪碧图 search | `el-icon-search` |
| `Hamburger` 侧边栏折叠 | 自定义内联 SVG（含 180° 旋转样式） | `<el-icon>` + Fold/Expand 按状态切换，删除旋转样式 |
| `login.vue` / `register.vue` / `verify2fa.vue` 输入框前缀 | user / password / validCode / key | `el-icon-user` / `el-icon-lock` / `el-icon-key` |
| `profile/index.vue` 资料卡 7 处 | user / phone / email / tree / peoples / date | `el-icon-user` / `el-icon-iphone` / `el-icon-message` / `el-icon-office-building` / `el-icon-avatar` / `el-icon-calendar` |
| `qtr-docs.vue` 帮助入口 | 雪碧图 question | `el-icon-question-filled` |
| `system/user/index.vue` 搜索框 | `prefix-icon="Search"` 字符串传参（EP2 下不渲染，死代码） | `:prefix-icon="Search"` 组件传参 + 显式 import |
| `tool/gen/genInfoForm.vue` 下拉箭头 | `<i class="el-icon-arrow-down">` 遗留标签（不渲染，死代码） | `<el-icon><arrow-down /></el-icon>` + import |

排查结论：`components/RuoYi/Git`、`components/RuoYi/Doc` 为无引用死组件（Git 仅在 Navbar 注释中出现），其内部残留的 `github`/`question` 雪碧图引用未改动，建议后续清理死组件时一并删除。迁移后全库静态 `icon-class` 引用仅剩：IconSelect 本地兼容 Tab（动态 `item`）、菜单数据的动态值（`meta.icon`/`form.icon`/`scope.row.icon`，双轨渲染兜底），以及上述两个死组件。

页面固定图标的迁移方式：简单属性替换统一走 `svg-icon` + `el-icon-*` 前缀名（保持既有 hover/尺寸样式零调整）；需要按状态切换或修复死代码的位置直接使用 `<el-icon><组件 /></el-icon>` + 显式 import。

## 后续修复：侧边栏收起图标消失与展开对齐（2026-10-29）

迁移后暴露两个侧边栏样式回归，均已修复（`web/src/assets/styles/sidebar.scss`）：

1. **收起态 EP 图标全部消失**：收起态老规则 `.el-menu--collapse .el-sub-menu > .el-sub-menu__title > i` 原本隐藏 Element UI 时代的展开箭头 `<i>`；EP 图标经 SvgIcon 渲染的正是 `<i class="el-icon">`，被连带 `visibility:hidden`+宽高归零。雪碧图菜单渲染 `<svg>` 不受影响 → 收起后只剩雪碧图菜单（首页、手工建的 CPOS 目录）可见。修复：选择器收窄为 `&>i.el-sub-menu__icon-arrow`，只隐藏真正的 EP 箭头。**教训：菜单图标同时存在 `<svg>`（雪碧图）与 `<i>`（EP 组件）两种 DOM 形态，写图标相关 CSS 不能再假设只有 svg 一种标签。**
2. **展开态图标大小不一/文字错位**：EP 菜单组件自带 `.el-sub-menu .el-icon { width: var(--el-menu-icon-width)=24px; font-size:18px }`，雪碧图是 `1em=14px`，混排时图标 14 vs 24 宽、文字起点 50 vs 60 错位。修复：侧边栏作用域内新增 `.svg-icon.el-icon { width/min-width/height/font-size: 14px }` 几何归一。作用域仅限 `.sidebar-container`，IconSelect（内联 style 控制尺寸）与顶栏不受影响。

实测（dev 起后端+前端，浏览器 evaluate 几何测量）：收起态 7 个顶级菜单图标全部可见、展开态两类图标统一 14x14、iconCenterOffset 全 0、文字左缘一致。CPOS 双目录为 prod 库 2025-11-20 手工创建的重复死菜单（menu_id 1001202/1001203，无子菜单/权限/角色绑定，仅超管可见），非代码注册问题，由管理员手工删除。

## 关联文档

- 用户说明：`web/public/docs/menu-icon.md`
- 更新记录：`web/public/docs/updates/2026-10-24-menu-icon-element-plus.md`
