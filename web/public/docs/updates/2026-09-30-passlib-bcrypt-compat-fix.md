# 2026-09-30 登录密码校验告警修复：移除 passlib 改用 bcrypt 直连

## 问题背景

登录、修改密码等首次触发密码校验时，后端日志持续输出如下告警堆栈（登录功能正常，返回 200，仅产生噪音日志）：

```
passlib.handlers.bcrypt - (trapped) error reading bcrypt version
AttributeError: module 'bcrypt' has no attribute '__about__'
```

根因：passlib 1.7.4（2020 年后已停止维护）在加载 bcrypt 后端时读取 `bcrypt.__about__.__version__` 检测版本，而 `__about__` 模块在 bcrypt 4.1+ 中已被移除。项目 `pyproject.toml` 固定 `bcrypt==4.1.2`，必然触发该告警。passlib 捕获异常后按回退逻辑继续工作，因此校验结果正确，此前 changelog 亦将其标记为"既存无害告警"。

## 修复内容

- `server/utils/pwd_util.py`：弃用 passlib 的 `CryptContext`，改为直接调用 bcrypt 库的 `checkpw` / `hashpw`。`PwdUtil.verify_password` / `PwdUtil.get_password_hash` 两个公开方法签名与语义不变，6 处调用方（login_service、user_service、user_controller、api_key_service、ai_provider_service）零改动。
- `server/pyproject.toml`：移除 `passlib[bcrypt]==1.7.4` 依赖，`uv sync` 已剪除该包。

## 兼容性说明

- 存量数据库哈希为 `$2a$` 前缀（passlib 生成），bcrypt 库的 `checkpw` 可直接校验；新生成哈希为 `$2b$` 前缀，两者互认，存量用户密码无需任何迁移。
- 新哈希默认轮次为 12，与原 passlib 默认一致，加密成本不变。
- 超过 72 字节的密码仍在算法层按 72 字节截断参与哈希，与原 passlib 行为一致（已实测验证）。

## 验证

- 存量 `$2a$` 哈希校验：admin123 通过、错误密码拒绝。
- 新 `$2b$` 哈希（轮次 12）写入后再校验闭环通过。
- `uv sync` 输出 `Uninstalled passlib==1.7.4`；`import passlib` 抛 ImportError 确认已剪除。
- `ruff check utils/pwd_util.py` 通过。

## 注意事项

- 若后续将 bcrypt 升级到 5.0+，超 72 字节密码将由"静默截断"变为"直接报错"，属上游更严格语义变化，正常长度密码不受影响。
