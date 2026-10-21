# 新增 API Key 用户说明文档

- 日期：2026-10-21
- 影响范围：帮助文档（纯文档新增，无代码改动）

## 变更内容

- 新增 [API Key 使用说明](../apikey.md)，覆盖此前系统管理 → API Key管理功能无用户文档的缺口。
- 文档内容包括：功能简介、菜单入口与权限点、新建参数表（Key 名称/接口权限/失效时间/永久有效/备注）、明文一次性展示与密码二次确认查看、手动过期/删除操作、三种调用方式（`Authorization: ApiKey`、`X-API-Key` 头、媒体直链 `authorization` query 回退）、Python 调用示例、权限交集收敛模型、`Bearer` 前缀不可携带 API Key 等注意事项与常见问题。
- 内容依据 `server/module_admin/service/api_key_service.py`、`login_service.py` 鉴权凭证解析、`utils/api_key_util.py` Key 格式与加解密实现核对，与当前行为一致。
- 帮助中心索引由 Vite 插件自动发现，无需手工登记菜单；分类按 `apikey` 关键词归入「配置说明」。
