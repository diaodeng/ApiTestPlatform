# 2026-10-10 Host 管理写入修复：Docker bind-mount EBUSY 兜底

## 问题

Docker 部署的服务端新增 Host 条目报错：

```
OSError: [Errno 16] Device or resource busy: '/etc/hosts.atp.tmp' -> '/etc/hosts'
```

根因：容器内 `/etc/hosts` 是宿主机 bind-mount 进来的文件，`os.replace`（rename 替换）
会改动目录项指向的 inode，而挂载点被内核钉住，rename 必然 `EBUSY`。Windows 下 hosts
被 DNS Client 等进程短暂占用时替换同样可能失败。

## 修复

`write_hosts_lines`（服务端 `module_admin/service/host_manage_file_service.py` 与
客户端 `client_new/services/host_manage_service.py` 镜像同步）改为两段策略：

1. 仍优先"临时文件 + `os.replace`"原子替换（普通文件场景保持原子性）；
2. 捕获 `EBUSY/EPERM/EACCES` 后清理临时文件，退化为**打开原文件 `r+` 截断重写**
   （保持同一 inode，bind-mount 场景可用），`fsync` 落盘；其他错误码原样抛出。

未采用"纯追加"方案：停用（注释）、启用（取消注释）、删除、建托管区都无法用追加表达，
整文件重写才是完整语义；就地重写窗口极小且写前备份（5 份轮转）始终有效，可随时找回。

## 验证

- 冒烟新增 4 项：EBUSY 模拟下就地重写成功、临时文件清理、inode 保持不变、
  非兜底错误码（EIO）原样抛出——合计 27 项全过；
- 服务端/客户端双引擎合并输出对比逐字节一致；ruff、双端编译、`import server` 通过。

详见：[Host 管理使用说明](../host_config.md)；设计文档：wiki/features/host-manage.md。
