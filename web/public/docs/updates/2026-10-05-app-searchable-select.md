# 2026-10-05 App 端日志拉取商家/门店选择改造为弹层式搜索选择

## 背景

App 工单详情「发起日志拉取」中，商家与门店此前是「值输入框 + 常显选项列表 + 独立过滤输入框」三块拼接：

- 选项列表常显，把弹层撑得很长；
- 值输入与过滤输入分离，交互与 Web 端（el-select filterable + allow-create）不一致；
- 输入框直接绑定原始 ID（venderNo / org_no），回显不显示名称。

## 变更内容

- 新增通用组件 `app/src/components/searchable-select/searchable-select.vue`（easycom 自动注册，无需手动 import）：
  - 收起态：展示当前选中项 label（内部维护 value→label 映射，选项异步就绪或回填变化后自动刷新；未命中时回显原始值，保留手输语义）；
  - 点击展开底部弹层：顶部一个搜索框输入即过滤，下方选项列表（最多渲染 50 条），点选即回填并收起；
  - `allow-create` 开启时，搜索无结果可点「使用 xxx」直接手输任意值；
  - 支持禁用态（门店在未选商家时禁用）与 `trigger-class` 透传（门店命中/未命中状态描边）；
  - value 统一按字符串比较，兼容 BIGINT 主键不做 Number 转换的项目规则。
- 改造 `app/src/pages/ticket/detail.vue`：
  - 商家/门店两个 form-item 替换为 `searchable-select`，删除常显选项列表、独立过滤输入框与相关过滤关键字状态；
  - 商家值变化（`onVendorChange`）联动清空并重载门店选项；门店值变化（`onStoreChange`）重算命中状态；
  - 回填优先级、环境切换联动、命中提示文案、提交前未命中二次确认等业务语义全部保持不变；
  - 清理不再使用的 `store-options` 常显列表、`option-filter-input`、`input-matched/unmatched` 样式。
- AI 分析弹窗高级参数的「执行器 Provider」「Agent」同步替换为 `searchable-select`：
  - 原「平铺点选标签 + 手填输入框」两块合并为一个组件，label 回显「编码 - 名称」，弹层内按编码/名称搜索；
  - `allow-create` 保留手填编码能力（选项加载失败或填平台新编码场景不受影响）；
  - Provider 选中后自动带出绑定 Agent 与默认模型的联动（`onAiProviderChange`）保持不变；手填编码不在选项中时不清空已带出的 Agent/模型。
- 键盘避让统一改为原生方案：工单详情页 `pages.json` 配置 `softinputMode: adjustResize`，键盘弹出时 webview 视口整体缩小，弹层（文档流 body 与 fixed 面板）自然落在键盘上方，先开键盘/后开键盘两种时序行为一致；此前尝试的页面级键盘监听 + mask padding、组件内 translateY 位移方案在部分时序下互相叠加（面板顶出屏幕/被键盘遮挡），已全部移除，页面与组件均不做 JS 层键盘补偿，输入框恢复默认 adjust-position。
- 页面弹层键盘避让（detail.vue）：全部弹层（状态流转/转派/评论/日志拉取/AI 分析）内输入框关闭 `adjust-position`，页面在 `onLoad` 统一监听键盘高度，键盘弹出时给弹层 mask（fixed 铺满、底部对齐）加 `padding-bottom` 把内容区底边抬到键盘顶沿，body `max-height` 放开为 mask 内容区高度、超高时在 body 内部滚动；键盘收起回落，`onUnload` 注销监听。mask 的 padding 不影响 searchable-select 搜索弹层的 fixed 视口定位。

## 交互对齐说明

与 Web 端 `LogPullConfigFields.vue` 的 el-select（filterable + allow-create + clearable）行为对齐：一个控件承担「回显选中项名称、点击展开/收起、输入即过滤」三件事；差异仅在展开形态——App 端用底部弹层而非浮层下拉（移动端触控体验更稳）。

## 涉及文件

- `app/src/components/searchable-select/searchable-select.vue`（新增）
- `app/src/pages/ticket/detail.vue`（商家/门店选择交互改造）
- `web/public/docs/mobile_app.md`（用户说明同步更新）
