# 2026-10-08 前端依赖修复：rollup peer 缺失导致 Jenkins 构建失败 + 死依赖清理

## 变更主题

修复 Jenkins 前端镜像构建在 `npm ci` 阶段报 `Missing: rollup@4.64.2 from lock file` 而失败的问题，并借此完成两轮死依赖清理（共移除约 300 个包）。根因是 `package-lock.json` 中 rollup 4.x 以嵌套形式存在但未满足两个 peer 消费者（`unimport`、`unplugin-auto-import` 下的 `@rollup/pluginutils`），且本机 npm 11 与 Jenkins npm 10 对 peer 解析行为不同，导致"本地怎么装都过、Jenkins 必挂"。

## 故障链

1. `@antv/g2plot → fmin → rollup@^0.25.8` 把一个 2016 年的远古 rollup 0.25.8 占住了根节点 `node_modules/rollup`。
2. vite 5.2.11 依赖 `rollup@^4.13.0`，只能嵌套安装在 `vite/node_modules/rollup`。
3. `unimport` 和 `unplugin-auto-import` 下的 `@rollup/pluginutils` 通过 peerDependencies 声明 rollup `^1.20||^2||^3||^4`，peer 实际未满足（根上的 0.25.8 不在范围内）。
4. 2026-10-06 的旧 lock（`f97c01b8`）为这两处 peer 各嵌套了 rollup@4.63.1，结构健康。
5. 2026-10-08 提交 `2f87f05a`（"web依赖锁定"）重新生成的 lock 丢弃了这两条嵌套 rollup 条目，peer 陷入未满足状态。
6. Jenkins node:22-alpine（npm 10.9.9）执行 `npm ci` 时重新解析 peer，命中 registry 最新版 4.64.2，而 lock 中没有 → 报错退出。
7. 本机 npm 11.6.2 的 `npm ci` 不做这层 peer 重解析校验，且仓库内已有健康安装的 `node_modules`，所以本地构建一直正常、复现不了。

## 为什么第一次修复（重生成 lock）没生效

提交 `049ac885` 用本机 npm 11 重新生成 lock 后，`npm ci` 在本机通过，但 Jenkins（npm 10.9.9）仍报同样的错。用 npm 10.9.9 对同一份 lock 做 dry-run 复现确认：npm 11 对未满足 peer 的 lock 校验宽松，npm 10 严格。生成 lock 的 npm 版本与消费 lock 的 npm 版本行为不一致，是这个坑反复出现的直接原因。

## 修复过程（两步）

### 第一步：显式固定 rollup（解除故障）

在 `web/package.json` 的 `devDependencies` 中显式声明 `"rollup": "4.64.2"`（精确版本），再执行 `npm install` 重新生成 lock。rollup 4.x 提升到根节点，peer 从根上被满足，`fmin` 的 0.25.8 退到 `fmin/node_modules/rollup` 嵌套位，互不影响。npm 10 与 npm 11 的 `npm ci` 均通过。

### 第二步：删除死依赖 `@antv/g2plot`（根治）

考证发现 g2plot 是"装了没用"的死依赖：

- **2024-04-30 项目 init**（`296e3adb`）：作为 RuoYi-Vue3-FastAPI 脚手架自带依赖引入，当时首页 dashboard 用它画雷达图（`import { Radar } from "@antv/g2plot"`），是真实使用过的；
- **2024-09-14 首页数据统计改造**（`b47e2d2d`）：dashboard 重写，g2plot 的 Radar 图被替换为自研 ECharts 封装组件（`@/components/hrm/common/echarts.vue`），从这一刻起 g2plot 再无任何引用；
- **2026-03-08 删无用依赖**（`696bb9f7`）：清理了 ant-design-vue 等死依赖，但漏掉了 g2plot。

同时 fmin（g2plot 传递依赖）是 2016 年后停更的远古包，其 rollup 0.25.8 只是作者把构建工具错标成运行时依赖，运行代码根本不引用。尝试升级 g2plot（最新 2.4.35）依然依赖 fmin，升级甩不掉，因此直接删除。

从 `dependencies` 中移除 `@antv/g2plot`，同时移除第一步的 `"rollup": "4.64.2"` 显式固定（远古 0.25.8 来源消失后，rollup 4.64.2 自然提升到根，peer 天然满足，无需再人工固定）。重新生成 lock 后移除 86 个无用包，fmin/contour_plot/rollup 0.25.8 等远古链条全部消失，lock 中 rollup 仅剩根节点一个条目。

### 第三步：全量死依赖扫描清理（移除 5 项、210 个包）

对 `package.json` 全部依赖做源码引用扫描后，追加清理 5 项：

| 依赖 | 位置 | 死因 |
| --- | --- | --- |
| `npm` | dependencies | 2024-10-25 提交 `3660cf49` 加 markdown-it 批次时手滑混入，把整个 npm CLI 装进了运行时依赖，源码零引用，连带约百个包 |
| `install` | dependencies | 同一提交混入的"垃圾包"（`npm install install` 敲错产物），源码零引用 |
| `json-editor-vue3` | devDependencies | 5 处引用全部已注释（已换其它实现），连带 `jsoneditor` 及其依赖树约 17 个包 |
| `@ant-design/icons-vue` | dependencies | 2026-03-08 删 ant-design-vue 时漏删的配套 icons，源码零引用 |
| `@vue/compiler-sfc` | devDependencies | 冗余声明：`vue` 包自身传递依赖同版本 compiler-sfc，删根声明后仍会被拉入，构建行为零变化 |

同批甄别确认"看似可疑但在用"的依赖（免后续复查）：`qrcode`（二次验证安全设置页）、`@vueup/vue-quill`（main.js 全局 Editor 组件，公告页在用）、`fuse.js`（Navbar 菜单搜索）、`markdown-it-highlightjs`（about 页 qtr-docs-back 链路）、`ace-diff`/`vue3-ace-editor`（HRM 工具页）、`pako`/`sortablejs`/`@vueuse/core`/`vue-i18n`/`xlsx`/`vue-cropper`/`jsencrypt`/`@metrichor/jmespath` 等均有实际引用。

效果：

- npm 10 与 npm 11 的 `npm ci` 均通过（已用 Jenkins 同款 npm 10.9.9 验证）。
- 完整构建链路 `npm ci → npm run build:prod` 在 npm 10.9.9 下验证通过。
- 以后 rollup 发新版不会再触发"peer 重解析导致 lock 缺条目"的问题：rollup 4.x 稳定位于根节点，peer 天然满足。
- 构建产物体积与依赖安装时间同步下降（三轮共移除约 300 个包）。

## 主要变更文件

| 文件 | 变更 |
| --- | --- |
| `web/package.json` | 移除死依赖：`@antv/g2plot`、`npm`、`install`、`json-editor-vue3`、`@ant-design/icons-vue`、`@vue/compiler-sfc` |
| `web/package-lock.json` | 多轮重新生成，rollup 4.64.2 为根节点唯一条目，累计移除约 300 个包 |

## 注意事项

- 修改 `package.json`（新增/升级任何依赖）时必须连同 `package-lock.json` 一起提交。
- 生成 lock 时不要使用 `--legacy-peer-deps` 或 `--force`，否则会产出过不了 `npm ci` 严格校验的 lock。
- 若 CI 构建机的 npm 版本与开发机差异较大，建议统一以 node:22-alpine（npm 10.x）为准验证 lock（快速验证：`npx -y npm@10.9.9 ci --dry-run`）。
- 引入新依赖前确认确实被使用；删除使用方代码时应同步检查其专属依赖是否成为死依赖（g2plot 就是这样被遗漏两年的）。
