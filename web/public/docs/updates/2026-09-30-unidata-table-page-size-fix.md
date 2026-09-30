# 修复大数据查询展开库节点报错（pageSize 校验 500）

- 现象：大数据查询页左侧树能显示库清单，但展开库节点加载表清单时接口报错，日志为 `UnidataTableQueryModel` 的 `pageSize Input should be less than or equal to 100` 校验异常（HTTP 500）。
- 原因：前端按「分块加载」每次请求 200 张表（`pageSize=200`），而后端表列表查询模型的 `page_size` 上限误设为 100（误镜像了 Unidata 上游单页 100 的限制）。实际上该分页是对网关内存收集结果的本地分页——网关内部固定按 100/页调用 Unidata、最多收集 1000 行——并不会把 `pageSize` 透传给 Unidata。
- 修复：后端表列表查询参数 `page_size` 上限放宽到 1000（与网关单次收集上限一致），前端 200 条分块请求正常通过；`Unidata` 上游调用方式不变。
- 顺带说明：该错误发生在 Pydantic 依赖解析阶段，控制器内的 `ValueError` 捕获覆盖不到，因此表现为未处理 500；属契约配置错误，已在模型层修正，并补充回归测试（`pageSize=200` 可通过、1001 拒绝）。

涉及文件：`server/modules/unidata/entity/vo/unidata_vo.py`、`server/tests/test_unidata_query_service.py`。
