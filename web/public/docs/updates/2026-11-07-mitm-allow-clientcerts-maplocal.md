# 2026-11-07 mitmproxy 拦截白名单 / 上游客户端证书 / 上游校验 CA / 本地目录映射

## 变更主题

接入四项 mitmproxy 自带能力（均为选项级接入，热生效）：

1. **拦截白名单（allow_hosts）**：直通域名的反向——开启后仅清单内域名/IP 被解密抓包，其余连接全部直通；判定顺序 allow 优先于 ignore，两者组合可实现"白名单内再排除"；
2. **上游客户端证书（client_certs）**：mitmproxy 连接上游时出示的 mTLS 客户端证书（单文件或按 `<SNI>.pem` 的目录），用于"服务端校验客户端证书 + 需要解密抓包"场景；
3. **上游校验 CA（ssl_verify_upstream_trusted_ca）**：校验上游证书所用 CA（PEM/hash 目录），配合关闭"忽略 SSL 校验"实现内网自签的精细化校验；
4. **本地目录映射（map_local）**：URL 正则映射本地文件/整目录树（正则捕获路径后缀→本地文件、index.html 回退、Content-Type 自动识别），静态资源整站离线；内核层执行、先于 Mock 链路且不受 Mock 开关与包含/排除控制；响应固定 200 不可自定义（单接口语义用本地文件 Mock）。

实现上抽取 `_runtime_options_updates` 统一运行时选项集口径（构建传入与热更新共用）：ignore_hosts/allow_hosts/anticache/anticomp/modify_headers/modify_body/client_certs/ssl_verify_upstream_trusted_ca/map_local 十项。

## 解决的问题

- "只抓少数域名"缺白名单能力（此前只能做减法：直通/过滤/排除逐一排除）；
- 服务端 mTLS 且想保留解密/Mock/断点能力此前无解（直通不可见）；
- 内网自签服务的上游校验只有"全关"一个选项；
- 静态资源整站离线此前只能逐文件配本地 Mock 规则。

## 功能入口

桌面客户端 → 抓包（mitmproxy）页面 →「设置」→「拦截白名单（TLS 层）」分组、基础配置「上游客户端证书/上游校验 CA」、「Mock 链路→本地目录映射」。

## 使用要点

- 白名单与直通域名同一匹配口径（域名含子域/通配/IP），保存即热生效；
- 上游客户端证书与校验 CA 每次上游 TLS 握手读取，热生效；校验 CA 需关闭"忽略 SSL 校验"才生效；
- 本地目录映射每行以 `|` 分隔符开头（Windows 路径含 `/` 不冲突）：`|过滤表达式|URL正则|本地目录` 或 `|URL正则|本地文件`；配置时校验本地路径必须存在。

详细说明见 [mitm-proxy 抓包与 Mock 使用说明](../client/mitm-proxy.md)。
