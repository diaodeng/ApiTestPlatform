# 2026-10-08 前端依赖修复：rollup peer 缺失导致 Jenkins 构建失败

## 变更主题

修复 Jenkins 前端镜像构建在 `npm ci` 阶段报 `Missing: rollup@4.64.2 from lock file` 而失败的问题。根因是 `package-lock.json` 中 rollup 4.x 以嵌套形式存在但未满足两个 peer 消费者（`unimport`、`unplugin-auto-import` 下的 `@rollup/pluginutils`），且本机 npm 11 与 Jenkins npm 10 对 peer 解析行为不同，导致"本地怎么装都过、Jenkins 必挂"。

## 故障链

1. `@antv/g2plot → fmin → rollup@^0.25.8` 把一个 2016 年的远古 rollup 0.25.8 占住了根节点 `node_modules/rollup`。
2. vite 5.2.11 依赖 `rollup@^4.13.0`，只能嵌套安装在 `vite/node_modules/rollup`。
3. `unimport` 和 `unplugin-auto-import` 下的 `@rollup/pluginutils` 通过 peerDependencies 声明 rollup `^1.20||^2||^3||^4`，peer 实际未满足（根上的 0.25.8 不在范围内）。
4. 2026-10-06 的旧 lock（`f97c01b8`）为这两处 peer 各嵌套安装了 `rollup@4.63.1`，结构健康。
5. 2026-10-08 提交 `2f87f05a`（"web依赖锁定"）重新生成的 lock 丢弃了这两条嵌套 rollup 条目，peer 陷入未满足状态。
6. Jenkins node:22-alpine（npm 10.9.9）执行 `npm ci` 时重新解析 peer，命中 registry 最新版 4.64.2，而 lock 中没有 → 报错退出。
7. 本机 npm 11.6.2 的 `npm ci` 不做这层 peer 重解析校验，且仓库内已有健康安装的 `node_modules`，所以本地构建一直正常、复现不了。

## 为什么第一次修复（重生成 lock）没生效

提交 `049ac885` 用本机 npm 11 重新生成 lock 后，`npm ci` 在本机通过，但 Jenkins（npm 10.9.9）仍报同样的错。用 npm 10.9.9 对同一份 lock 做 dry-run 复现确认：npm 11 对未满足 peer 的 lock 校验宽松，npm 10 严格。生成 lock 的 npm 版本与消费 lock 的 npm 版本行为不一致，是这个坑反复出现的直接原因。

## 最终修复方式

在 `web/package.json` 的 `devDependencies` 中显式声明 `"rollup": "4.64.2"`（精确版本），再执行 `npm install` 重新生成 lock。rollup 4.x 提升到根节点，peer 从根上被满足，`fmin` 的 0.25.8 退到 `fmin/node_modules/rollup` 嵌套位，互不影响。

效果：

- npm 10 与 npm 11 的 `npm ci` 均通过（已用 Jenkins 同款 npm 10.9.9 验证）。
- 完整构建链路 `npm ci → npm run build:prod` 在 npm 10.9.9 下验证通过。
- 以后 rollup 发新版不会再触发"peer 重解析导致 lock 缺条目"的问题；rollup 版本由 `package.json` 精确锁定。

## 主要变更文件

| 文件 | 变更 |
| --- | --- |
| `web/package.json` | devDependencies 新增 `rollup: 4.64.2` 精确版本 |
| `web/package-lock.json` | 重新生成，rollup 4.64.2 位于根节点 |

## 注意事项

- 修改 `package.json`（新增/升级任何依赖）时必须连同 `package-lock.json` 一起提交。
- 生成 lock 时不要使用 `--legacy-peer-deps` 或 `--force`，否则会产出过不了 `npm ci` 严格校验的 lock。
- 若 CI 构建机的 npm 版本与开发机差异较大，建议统一以 node:22-alpine（npm 10.x）为准验证 lock。
