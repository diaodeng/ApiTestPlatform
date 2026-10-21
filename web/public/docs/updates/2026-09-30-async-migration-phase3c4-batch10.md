# 2026-09-30 后端异步化批10：AI Provider 管理域反向双态（httpx.AsyncClient 收口）

## 变更主题

AI Provider 管理域（module_admin）完成反向双态异步化：DAO 2 文件 +15 个 async 方法、
protocol/connection/catalog/provider 4 个 service +21 个 async 门面、UserDao +1、
ai_provider_controller 16 接口全部切换 AsyncSession 直 await（含此前同步直调阻塞
事件循环的 7 个接口）。httpx.Client 在管理域收口为 httpx.AsyncClient。

## 功能影响

- AI Provider 管理页面（列表/详情/新增/编辑/删除/模型目录/连接测试/密钥查看）
  全链路事件循环零阻塞；
- 接口路径、请求响应契约、权限、错误转译完全不变，前端无需任何改动；
- ticket 域 AI 调用方（light_ai/topic_stats/analysis/sync_notify）仍走同步版
  （其宿主函数均为同步，位于未迁移大编排内，属阶段5 范围），行为不变。

## 验证

- pytest 失败集与 HEAD 基线逐项 IDENTICAL（30 项预存在）；ruff 归一化 474=474 一致；
- sqlite E2E 冒烟 19 步全通过（CRUD、模型目录、连接测试假地址错误转译、密钥查看
  密码校验），never awaited=0、greenlet=0。

## 注意事项

- SQLite 自动种子的管理员密码为 `admin123`（bcrypt 哈希来自初始 SQL）；
- 阶段6 清理时将删除本批保留的全部同步版双态方法。
