---
title: 操作日志
type: log
source_type: mixed
created: 2026-05-20
updated: 2026-12-23
---

# 操作日志

## [2026-12-23] FEATURE | 条件表达式字段集统一注入外部状态键

- 背景：INC00001421377 等 18 张外部状态 Canceled 的老单 12-23 被批量发飞书话题（位表 10:09:38 整表批量触碰 → SN 模块回填覆盖模式 + pushAfterBackfill 联动推送；详见 server/scripts 定案）。暴露的结构缺陷：群推送 autoPushCondition/优先级路由/圈人规则三条链的条件字段只含内部 status，"取消"只存在于外部状态快照（extra_data.external_field_mapping.ticketStatus/customerExternalStatus），条件表达式想拦也拦不了；而人员映射规则链（_build_assignment_condition_fields）已有外部事实键（external_status_text/external_state_is_terminal 等），四链字段集分裂。
- 修法（方案 A，一处注入四链同源）：ticket_to_condition_fields（util 层唯一字段构建器）新增 _extract_external_facts——从 extra_data.external_field_mapping 用 TicketExternalFactsService.from_mapping 派生外部事实键 setdefault 注入（不覆盖既有键，source_system 取 external_sync.system 与人员链同口径）；无快照（手动创建等）不注入键，缺失键求值语义安全（!= 恒真、has() 恒假，测试固化）。人员链的显式 facts 注入段保留（本轮快照优先于 extra_data 旧快照），仅补注释说明与 util 注入的覆盖关系。
- 关键口径：terminal 判定沿用 from_mapping 既有语义（incident: resolved/closed/canceled/cancelled；sc_task 按 SN 服务单终态，Canceled 不算 sc_task 终态——精确拦取消须用 external_status_text != 'Canceled'，terminal 守卫会连"已解决未关"一起拦）。pushAfterBackfill 联动自动复用群推送条件，配置侧只需在 autoPushCondition 追加外部状态子句即可覆盖回填触发路径。
- 教训：条件引擎多消费方必须共享唯一字段构建器，新增事实键只改一处；"某状态只存在快照不在模型列"是字段集缺口的固定成因，排查条件不生效先对照消费方字段集。
- 验证：新增 8 例测试（注入/终态语义/sc_task 口径/推送条件拦截复刻 1421377 场景/活跃放行/无快照语义），条件路由文件 26 passed；人员映射/圈人/分派/对账相关 7 个测试文件 227 passed；改动文件 ruff 全净；uv 冒烟验证无循环导入（util→external_facts_service 单向依赖 dataclass 纯模块）。
- 部署欠账：服务端重启（fastapi+celery-worker 一起），无 SQL、无 dist；配置动作（用户自行执行）=阿里云群推送「推送条件」按需追加 and external_status_text != 'Canceled'（或 not external_state_is_terminal，注意后者会拦已解决未关单）。

## [2026-12-23] FEATURE | 飞书日志拉取改为参数核验和本人确认

- 旧入口在工单匹配失败时提前返回；重拉依赖成功历史，复用旧请求时只覆盖筛选时间，可能保留旧拉取日期或时间点字段。续析标记也未按模型快照字段传递。
- 拆分参数解析、申请持久化、卡片渲染、执行和回帖。两种入口共用不可变确认快照，普通消息不借用工单或默认值。确认后重新校验配置，按实际日期构建新请求，分开处理消息去重、卡片领取和运行中任务检查。
- 验证使用隔离的内存表、真实权限查询和真实日志创建模型，覆盖编号碰撞、缺项、授权、重放、取消、跨天与续析。失败回帖复用已有的记录查询，避免给通用终态更新增加数据库读取。

## [2026-12-22] FIX | 工单人员池按一线人员统计在手量

- 当前处理人随转交变化，按其聚合会提前释放一线名额。公共查询改为按一线系统用户 ID 过滤和分组，保持客户状态清单与删除过滤，缺少一线 ID 时不回退。
- 拉取和模块回填共用选人服务，负载计算不改变角色保护策略、规则摘要或历史数据。日志明确记录一线在手量和客户状态清单。
- 测试数据需让一线和当前处理人不同，才能发现计数归属错误。回归覆盖转交、无 ID、池外人员、上限筛选和直连模块覆盖后仅补空角色。

## [2026-12-22] FIX | SG 表格独有工单按配置队列判定转出

- 根因：清单和库内候选限制了队列，表格独有候选按号补查漏传队列，且有效空结果只计数。统一传递查询范围，纯数字编号确认不可见时仅更新表格客户状态。
- 验证：覆盖范围过滤、前导零、尾号回退、异常、演练和不建单。跨来源对账需分别检验候选资格、查询范围、缺失语义和实际回写字段。

## [2026-12-21] FIX | 人员池按客户工单状态统计负载

- 内外状态独立流转，内部未结束会让客户已结束的单持续占用名额。改用客户状态白名单聚合，缺失不计，派单日志记录清单与计数。
- 分离新旧状态字段，保留旧规则摘要以避免升级触发重派。回归覆盖内外状态冲突、缺失、转出、清单覆盖与满池判断。

## [2026-12-21] FIX | SN 存量单更新被 deferred_dispatch 未赋值炸掉

- 根因：12-18 提交 585ead1e 把延后后处理派发的赋值语句误缩进进"新建单"分支内，而引用语句仍在外层；存量单（非新建）同步成功后必抛 UnboundLocalError，被 except 吞成 failedCount。已落库字段回滚、延后后处理（AI 提取/分类、向量化、群推送、飞书位表回写）全部被吞。INC00002438941 优先级 SN 侧 3→2 不同步即此因。
- 关键认知：新建单不受影响（分支内正常赋值），因此问题潜伏数天才暴露；异常发生在主库 commit 之后，产生"部分字段已提交、部分回滚"的中间态，排查时应以 ticket_event 流水对照工单列值，不能只看其一。
- 修复：赋值移回 `if result.is_success:` 层级并注释事故背景；新增 TestSyncSingleRecordDispatch 回归（存量单与新建单都必须派发后处理），红绿验证（修复前存量单用例复现 UnboundLocalError，修复后通过）。
- 影响：12-19~12-21 期间每轮拉取的存量单更新全部失败（日志实锤 52/14/40 次）；修复部署后下一轮拉取自然恢复（快照哈希含优先级字段，外部变化即重拉重写）。
- 教训：变量"赋值在条件分支内、使用在分支外"是高危模式；同步链路回归必须覆盖"存量单更新"路径，仅新建单路径的测试拦不住这类缩进事故。

## [2026-12-21] FIX | 直连工单解决时间保护与反向补空

- 根因是历史终态缺少库内时间时直接记录核验时钟，且空值清空先于仅填空判断，导致人工日期可能被覆盖或撤回。
- 统一依据可靠前态识别边界变化，定位后在短事务内优先使用已有表格日期，非空值互不覆盖。重开撤回需一次性事件标识，部分失败保留补偿。
- 回归覆盖同状态、首次观察、改名单、真实重开、人工值、日期异常、演练、并发变化及多行部分失败。回写成功日志不能证明旧值，历史恢复须单独比对并确认。

## [2026-12-21] FIX | SN 与 SG 以外部系统核验两侧非终态工单

- 原因：数据库实体作为唯一入口会漏掉仅表格工单，单行缓存会掩盖同号差异，历史人工尾号在精确查询未命中后可能沿用错误的状态来源。
- 处理：只投影非空工单号及客户列，按外部终态排除，表格独有候选与本地候选共享轮转限额。外部精确命中优先，合法空结果才去尾字母补查，始终按原号回写。对账专用多行定位不复用单行缓存，部分失败保留补偿，普通同步仍拒绝歧义。
- 验证重点：候选并集、表格独有工单不入库、演练不写、部分成功不消费授权、外部查询异常不误判。核对任务摘要时还要检查同号所有行。

## [2026-12-21] PERF | Resolution SLA 刷新批量读写

- 候选关联不再加载完整工单扩展 JSON，按来源及轮转时间投影并批内索引，完整外部范围校验后才选定刷新对象。task_sla 分页逐行选优，避免在内存累积多条历史 SLA。
- 本地结果及错误留痕按主键批锁、核对身份、批量更新并提交。飞书已验证定位缓存按批持久化，相同状态不发 UPDATE。保留完整查询后才确认缺失、只更新 SLA 域、演练零写入和飞书逐列差异回写。
- 详见 [SN 拉取设计](features/ticket-snow-pull-design.md)。真实 ORM 测试验证批次 SQL 和事务计数、失败回滚、并发来源冲突及重跑缓存幂等。

## [2026-12-20] FIX | 统一直连工单内部状态与回流判定

- 多个入口分别从外部状态、人员规则和表格映射计算内部进度，重复拉取可能覆盖人工处理。统一在锁内比较前后事实，按同一份处理规则识别回流，历史与工单同事务落库，表格消费单次写入授权。
- [直连生命周期](features/ticket-sync-lifecycle.md)记录配置迁移和验证边界。对账候选要优先看外部处理范围，同时覆盖未知、名单调整、同快照回流、内部已关闭及重复回写。

## [2026-12-20] PERF | 模块回填改为按更新时间分批处理

- 原因是飞书分页结果被重新收集成完整列表，重复查询无关列和共享链接，工单分段查询后再次合并，字典匹配与写库逐条执行。单次回填上限无法限制前置内存。
- [模块回填设计](features/ticket-bitable-module-backfill.md)记录时间列发现、日期粗筛和毫秒截断、跨页去重、批量字典查找、锁内定向更新及分批提交。回归覆盖真实 SQL 次数、时间边界、后页中断、覆盖和联动幂等。日期粒度与任务周期需要区分，窗口大小要留出重试时间。
- 其余任务只读排查。优先考虑 SLA 候选分段和结果逐单提交、表格主动拉取按工单号预取、基础资料同步累积行集。向量重建已有分页和分批提交，可继续批查缓存。对账、日志轮询与 AI 恢复要保留单项状态守卫，尤其检查超时和恢复分支无上限的查询。消息发送、凭证刷新等带外部副作用的操作不能简单合并。

## [2026-12-20] FIX | 直连工单人员、外部处理范围与 SLA 同步

- 项目全链路核查和后续分期记录见 [SN 与 SG 同步生命周期](features/ticket-sync-lifecycle.md)。人员规则重放和首次建单并发曾可能复用不同人员，改为锁内重读、分角色补空和有限重算。规则来源识别与通知策略仍在后续清单。
- 外部处理范围与内部流转解耦。增量窗口不能证明记录已转出，必须有按号可见性证据。补齐 SG 存量核验、已转出保护和同快照恢复。保留历史配置映射模式，未命中显式规则不写清时间。
- 普通同步重建映射曾丢失独立 SLA 数据，SG 动态秒数又被业务快照跳过。改为独立字段保护、定向刷新、统一格式和时区，日期列写毫秒，数值零与空分别处理。验证覆盖内存数据库、并发插入桩、演练及异常响应，不涉及生产数据。

## [2026-12-20] FEAT | SN/SG 同步工单解决时间（resolved_at）按终态名单自动写/清+回写空值清空

- 需求：SN/SG 同步单解决后 `resolved_at` 恒空（同步链路从不写该字段，只有人工改状态/导入/事件三处会写）；用户口径=状态映射结果"无需处理"则无值补当前时间/有值不动，"需要处理"（reopen）则有值清空/无值不动，且表格与数据库要随之同步变更；终态集合由配置决定不由代码写死。
- 实现：①`TicketProcessingMetricService.apply_resolved_at_sync(ticket, to_status, resolved_statuses, update_data, now)`——终态名单内置默认 7 个（与人工链路 `_is_end_status` 同口径），置空=关闭（既不写也不清）；②调用点一=payload 服务 `build_upsert_payload` 状态定稿后（规则状态/状态事件/守卫全走完后取 `payload["status"]` 终值判定，仅 snow_pull/sg_pull 场景，从 `snowPull/sgPull.resolvedStatuses` 取名单，守卫 keep_internal 时 payload.status 已回退库内值天然幂等）；③调用点二=SN 对账 `_apply_direct_status_update` 补 `resolved_statuses` 参数（missing 置态与 legacy 终态回刷两条路都传，名单传 None=旧调用兼容），否则对账回刷 closed 的单 DB 有值但表格不一致；④配置=两侧 pull 默认键+`normalize_resolved_statuses`（逗号文本/数组双形态，空数组不回填默认防误开）；⑤回写表格清空=`fieldMappings` 新增 `clearWhenEmpty`（默认关，仅 date/text）：内部字段无值且目标列有值→写 None 清空飞书单元格，目标列本就无值→跳过留痕，新增行豁免；diff 既有 `_bitable_value_equal(None, 现值)` 恒不等故清空动作能进差异提交，飞书侧 null 清列语义沿 SLA 回写"明确清空"先例（date 列 null=清空）。
- 前端：SN 高级设置弹窗新增「解决时间同步」段（摘要卡+多选下拉，选项来自 workflowStatusOptions 可手输）+SG 拉取设置弹窗同款；回写字段映射表格 SN/SG 两侧各加「空值清空」开关列；hooks 六处（两侧默认/回显/保存）+语言包两侧 8 键。
- 用户侧配套（零代码）：回写字段映射加一行 `resolved_at → 日期列` 并开启「空值清空」即可表格随 DB 写/清。
- ⚠️教训：会话中两次 `git stash`/`pop` 对照 + 并行会话提交 96ca5da0（SLA 映射清单）收编了部分未提交文件——config_service 与 web 四文件改动一度"消失"，实为被并行提交收编进 HEAD；重做前先 `git show` 核对提交内容再补，避免重复实现。
- 验证：156 passed（metrics 6 新例=写/幂等/清/处理态不动/空名单关断/新单无实体；pull 配置 2 例默认+归一化+置空关断+SG 同款；writeback 4 例=清空/列空跳过/关断保旧口径/新增豁免+归一化 1 例；reconcile/guard 61 回归）；ruff 本次文件净（config_service 14 处 E501 全存量）。
- 部署欠账：服务端重启 + dist；无 SQL。

## [2026-12-20] FEAT | SLA 刷新回写改字段→列映射清单（writebackFields，用户单列需求）

- 需求：用户不想被迫配两列——SLA 任务与回写字段映射共用一列时文本/秒数两种口径互相覆盖（值恒不等→no_diff 去重失效→谁最后跑谁说了算）；拍板方向=把 SLA 回写从写死槽位改成映射清单，配几条都行、不配不写。
- 实现：`resolutionSla.writebackFields` 映射清单 `[{field, bitableField}]`，白名单 `SLA_WRITEBACK_FIELD_KEYS`（resolutionBusinessTimeLeft/resolutionSlaDueAt/resolutionSlaRemainingSeconds 三键，防误配写脏）；归一化过滤+同字段去重保最后；SLA 服务 `_build_writeback_field_mappings` 把旧 bitableField/dueAtBitableField 运行时合并进清单（旧键零迁移继续生效，新清单同字段覆盖旧键），回写主循环改为逐映射一轮批量定向回写。回写服务列类型校验放宽为文本(1)+数字(2)：数字列写 float、比较走 `_cell_value_equals` 数字口径（规避 "5230" vs 5230.0 文本不等重复写）、空值写 0.0；重试链路 `_retry_absent_async` 同口径。
- 前端：SnowPullAdvancedSettings SLA 段两个单值输入换成映射表格（内部字段下拉三选项+列名输入+增删行），hooks 三处（默认/回显/保存）补 writebackFields；i18n 两侧补 10 键（含 HelpTip 三段说明：单列即可/字段口径/同列一口径警告）。
- ⚠️工作区并行改动提醒：ticket_processing_metric_service.py / ticket_sync_payload_service.py / config_service 的 resolvedStatuses·apply_resolved_at_sync 是另一会话的未提交改动（同步解决时间功能），与本次 SLA 改动无关，提交时按文件粒度拆分，勿混入。
- 验证：SLA 53 + 批量回写 7（新增数字列 no_diff/float 写入/类型 17 拒绝 3 例）= 60 passed；映射合并+归一化纯函数 2 例新测；ruff 本次文件净（config_service E501 14 处全存量）。
- 部署欠账：服务端重启 + dist（本期已构建）；用户配置示例=只配一行 `resolutionSlaRemainingSeconds → SLA 剩余秒列`，删除回写字段映射里的同名列行即可。

## [2026-12-20] FIX | 回写「内部字段」下拉补登记 SLA/来源新键（前日部署后仍选不到的真根因）

- 用户反馈（12-20）：部署后配置页仍没有新下拉项——SG/SN 回写「内部字段」下拉依然选不到 ticketType/sla*/sourceSystem。
- 排查定案两条线：①SG 提取字段映射下拉走 externalFieldModelOptions（字段模型），后端归一化增量合并已验通，重启后端即出现——该线此前判断正确；②**回写「内部字段」下拉走的是另一个数据源** `/snow-writeback/ticket-fields` 接口（TicketSnowWritebackOptionService.build_ticket_field_options），其扩展键白名单 EXTRA_DATA_OPTIONS 是硬编码 7 项旧键，前日新增的 8 个键（ticketType/slaName/slaDueTime/slaCountdown/slaRemainingSeconds/resolutionSlaDueAt/resolutionSlaRemainingSeconds/sourceSystem）从未登记——这是真代码缺口，部署解决不了，前日"下拉选不到=纯部署欠账"的判断只对了一半（教训：同一页面名相似的下拉有多个数据源，必须逐个核实选项来源再下结论）。
- 修复：选项服务新增 SLA_SOURCE_EXTRA_OPTIONS 白名单并单独成组（key=sla_source，label=工单类型/SLA/来源（外部映射层）），追加在 SN 扩展字段组之后；SN 侧键落 external_field_mapping（SLA 任务写入）、SG 侧键落 external_field_mapping（拉取映射写入）、sourceSystem 落 external_sync 嵌套层——均经 read_ticket_field_value 第三/四层回退可取到，登记只为下拉提示，回写取值链路无改动。
- 另确认 SN SLA「SLA截止时刻回写列」（dueAtBitableField）输入框在 `v-if="form.resolutionSla.enabled"` 门控内——SN 拉取高级设置里 Resolution SLA 刷新开关未开时整个 SLA 区块（含新输入框）不显示，属设计内；本地 dist 已含新前端代码（grep 命中），若页面仍旧需强刷浏览器缓存（chunk 文件名已变）。
- 验证：选项服务 86 项含 8 新键；test_ticket_snow_writeback_option 两条断言同步更新（totalCount 计入新组/sla_source 组在末尾），99 passed；ruff 净。
- 部署欠账：服务端重启（选项接口是后端反射实现，重启即生效，无需改 dist）。

## [2026-12-19] FEAT | SLA 数值化二期：SN business 剩余秒 + 配置页说明补齐 + 下拉可用性收口

- 需求：SN 也要"剩余秒"字段（对齐 SG slaRemainingSeconds），使两侧各有倒计时文本/剩余秒/截止时刻三形态；同时确认所有新字段在配置处说明可见、回写下拉可选（用户反馈 ticketType 在下拉选不到）。
- 定案：SN business_time_left_to_seconds 解析函数一期已就绪，本期只在 SLA 刷新 `_persist_result` 挂上落 `external_field_mapping.resolutionSlaRemainingSeconds`——⚠️口径与 SG 不同源：SN 是 business 时间秒（工作日历计），超期恒 0 无负数；SG 是自然时间秒（dueTime-now），超期负数。文档明确"两侧秒值不宜直接混排比较"。
- 下拉选不到 ticketType 根因=部署欠账非代码缺陷：回写下拉选项来自后端归一化后的字段模型清单（externalFieldModel.fields），增量合并逻辑完整归一化链实测会把新字段自动补齐（36 字段全通过），但 60fae3fc/6ee19df2 均只推送未部署，存量环境归一化还是旧清单——部署（重启+重建 dist）后自动出现，无需改代码。顺带补漏：`snowTable` 此前只落快照未登记字段模型，本期补登记。
- 前端：SN 拉取高级设置 SLA 段新增「SLA截止时刻回写列」输入项（dueAtBitableField，HelpTip 说明近似推算口径/跨非工作时段偏晚/超期=采集时刻/留空只落库），hooks 默认表单/加载/保存三处补键；SG 字段映射 source 下拉补 `Solution Time Remaining Seconds`，说明列（sgFieldDesc）补 `solutionTimeRemainingSeconds`/`tSlaRemainingSeconds` 中英键。
- 文档：ticket-sync-automation.md 补 SN 剩余秒段与 SN/SG 三形态字段对照表（倒计时文本/剩余秒/截止时刻，各自口径与超期行为）；history 补一条；本节复盘。
- 验证：SLA+SG 相关 53 passed；ruff 本次文件净（config_service E501 全存量）；前端 build:prod 无报错。
- 部署欠账：服务端重启 + 重建 dist（本期已构建），与本日各提交合并部署一次；SN 侧 SLA 截止时刻回写需位表建列后填 dueAtBitableField。

## [2026-12-19] FEAT | SLA 数值化：SG 剩余秒 + SN 截止时刻近似推算

- 需求：SG/SN 统一"剩余时间数值化"口径——SG 可算超期负数秒；SN business_time_left 超期恒为 0 无负数，用户问能否在 SLA 刷新时按时间算一个截止时刻，使两侧都有可比字段。
- 定案口径：SG 用 `slaDueTime`（绝对时刻）对抓取时刻求差得 `slaRemainingSeconds`（超期负数），不解析页面倒计时文本（渲染时刻快照，抓取延迟必失真）；SN 用「task_sla.sys_updated_on + business_time_left 秒」推算 `resolutionSlaDueAt`——⚠️近似口径：business time 按工作日历计（如周一至五 9:00-18:00），跨非工作时段偏晚；SN 不暴露真实截止时刻（task_sla 无 ends_at/due 字段已核实）且不给负数剩余（超期恒 0），精确口径需 SN 侧支持，文档已标注误差。
- 实现：`ticket_sg_otrs_field_util.solution_time_remaining_seconds` 纯函数（due-now，naive 同口径不引入时区换算，与 OTRS 时间"按原值入库"一致）；`ticket_service_now_sla_util.business_time_left_to_seconds`（display "x d x h x m" 与 duration "1970-01-01 HH:MM:SS" 双形态解析）+ `compute_sla_due_at`（剩余不可解析按 0 处理=SN 超期单口径，不猜）；SG 转换层合成键 `Solution Time Remaining Seconds → slaRemainingSeconds`（默认映射内置，秒值随抓取时刻变化不纳入快照哈希防误判）；SLA 刷新 `_persist_result` 落 `external_field_mapping.resolutionSlaDueAt`，回写第二列 `dueAtBitableField`（默认空=只落库不回写，非空时复用同批 refreshed_rows 独立一轮批量定向回写，值空按明确清空口径）。
- 配置：`resolutionSla` 段新增 `dueAtBitableField`（默认空，归一化 strip）；字段模型登记 `slaRemainingSeconds`（SG）/`resolutionSlaDueAt`（SN），前端回写"内部字段"下拉自动出现。
- 验证：三纯函数 13 组断言（未来/超期/空/垃圾/双形态 duration/零/坏 base）；SG 端到端 slaRemainingSeconds=-200087 落快照；SLA+SG 相关 92 passed；ruff 本次文件净（config_service E501 stash 对照全存量）。
- 部署欠账：仅服务端重启（无 dist/SQL），与本日两提交合并部署；SN 侧启用截止时刻回写需用户在位表建列（如 Resolution Due At）后配置 dueAtBitableField；SG 侧位表落列需在 SG 回写字段映射映射 `slaRemainingSeconds`。

## [2026-12-19] FEAT | 工单来源/工单类型回写位表（external_sync 嵌套层回退 + SN 类型区分口径定案）

- 需求：回写位表需带「工单来源」（区分 ServiceNow/OTRS）与「工单类型」（区分 Incident/Service Request），且 SN 单也要能区分类型。
- 可行性定案：工单类型 SG 侧上一轮已通（ticketType 落 external_field_mapping 快照，回写第三层回退可达）；SN 侧无 Type 概念但拉取按表落 `external_field_mapping.snowTable`（incident/sc_task，2026-12-10 起已有），可作 SN 类型区分口径（incident→Incident、sc_task→Service Request 经 valueMap 换算）；工单来源两侧都落了 `external_sync.sourceSystem`（snow_pull/sg_pull）但 `read_ticket_field_value` 三层查找（ORM 列→extra_data 顶层→external_field_mapping）不穿透 external_sync 嵌套层，取不到值，需要代码。
- 修法（约 10 行）：`ticket_bitable_writeback_util.read_ticket_field_value` 增加第四层回退 external_sync 嵌套键（放在最后保证业务快照键优先不被元数据遮蔽）；`DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS` 登记 `sourceSystem`（label 工单来源，category source），存量配置归一化增量合并自动补齐、前端回写「内部字段」下拉自动出现。
- 配置口径（用户侧，零代码）：位表「工单来源」列=单选，SN 回写字段映射加 `sourceSystem→工单来源` + valueMap `snow_pull→ServiceNow`/`sg_pull→OTRS`（SG 回写同款）；「工单类型」列 SN 场景映射 `snowTable` + valueMap `incident→Incident`/`sc_task→Service Request`，SG 场景映射 `ticketType` 原文直写（单选列需 valueMap 或列选项含 Incident）。
- 边界：bitable_pull/手工单无 sourceSystem/snowTable/ticketType，留痕"无值跳过"不写列（符合"只标拉取单"预期）；同名键优先级 external_field_mapping > external_sync 不遮蔽。
- 验证：read_ticket_field_value 四场景单测（SN/SG 取值/优先级不遮蔽/无值 None）+ 回写端到端 valueMap 用例；test_ticket_snow_bitable_writeback + test_ticket_snow_writeback_option 99 passed；ruff stash 对照无新增错误（config_service 14 条 E501 全存量）。
- 部署欠账：仅服务端重启（纯 server 改动，无 dist/SQL），可与上一轮 SG SLA 字段改动合并部署。

## [2026-12-19] FEAT | SG 工单提取新增类型/SLA/解决时间字段（探查定案 + 默认映射 + 前端说明列）

- 需求：SG（OTRS/Znuny）详情页已有 Type（类型）、Service Level Agreement（SLA）、Solution Time（解决时间）等 label，此前链路未映射入库；用户要求类型/SLA/解决时间可配置映射到位表，解决时间需支持原样保留 + 拆分两键（绝对时间/倒计时）任选其一配置，且配置页能看到全部可配置枚举与作用说明。
- 探查定案（只读脚本，4 张真实工单英文界面实测）：Ticket Information widget 实际 label 精确拼写为 `Type`/`Age`/`Created`/`State`/`Priority`/`Queue`/`Service`/`Service Level Agreement`/`Solution Time`/`Customer ID`/`Owner`/`Responsible`/`Channel`/`Region`/`Site`/`Vendor Name`/`Locked`/`Accounted time`；`Solution Time` 值形态 `-2 d 0 h 54 m 12/17/2026 15:55 (Asia/Hong_Kong)`（前段动态倒计时+后段绝对期限）；解决期限行只在非终态单显示；Type 全量枚举下拉因 Helpdesk 会话无 Type 编辑权限抓不到（FreeText/Edit/Move/Service/Compose/搜索页均无该下拉，ACL 设计内），但每单当前值直接可读且 AgentTicketHistory 的 TypeUpdate 留痕含 name+id，落表用每单当前值即可无需预抓枚举集。
- ⚠️探查教训：OTRS「Session per user limit reached!」——探查登录与生产 sgPull 常驻会话互踢，连续登录被拒；后续对 OTRS 做探查必须避开生产拉取会话（换探查专用账号或停任务窗口），本轮为保生产主动收手未继续抢会话。
- 实现：`ticket_sg_otrs_field_util.split_otrs_solution_time` 纯函数拆分倒计时/绝对时间；`TicketSgPullService` 默认映射追加 `Type→ticketType`、`Service Level Agreement→slaName`、`Solution Time Due→slaDueTime`、`Solution Time Countdown→slaCountdown` 四条，转换层把页面 `Solution Time` 拆成两个合成键（原样键保留全文本），快照哈希白名单补 `ticketType`/`slaName`/`slaDueTime`（`slaCountdown` 每轮必变不纳入防误判）；`DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS` 登记四个新 target 键（存量配置归一化增量合并自动补齐，前端 target 下拉自动出现）。
- 前端：`sgFieldOptions` 补 `Type`/`Service Level Agreement`/`Solution Time`/`Solution Time Due`/`Solution Time Countdown`；SG 字段映射表格新增「说明」列（`resolveSgFieldMappingDesc` source/target 双向匹配，选中即展示该字段取值口径），语言包 zh/en 同步补 `fieldMappingDesc` + `sgFieldDesc` 全量键；`sgDefaultMappingHint` 更新含新默认映射。
- 文档：`web/public/docs/ticket-sync-automation.md` 6.9 节补字段说明与位表落列指引；`updates/history.md` 补一条；本 wiki 设计文档字段映射表更新。
- 验证：`split_otrs_solution_time` 5 组单测（负超期/正剩余/空/纯时间无倒计时/带秒）通过；`build_sg_pull_sync_object` 端到端打桩验证四键全部落 `external_field_mapping` 快照与默认映射；ruff/pytest 见后续全量验证。
- 部署欠账：服务端重启 + 重建 dist；位表侧需用户在 SG 回写字段映射中把目标列映射到 `ticketType`/`slaName`/`slaDueTime`（或 `slaCountdown`）后随回写落表。

## [2026-12-18] FIX | SN 评论同步"写入即蒸发"：评论段末尾独立提交

- 背景/现象：SN 工单侧有备注但平台评论列表为空；拉取任务日志"评论同步完成"每轮 `created=N` 反复出现而 DB 对应时段零行；存量侧 snow_pull 工单仅少数落过评论，凡"同轮有附件上传成功"的批次评论全灭（附件留痕表有值、评论表空的相关性 100% 命中）。
- 根因：评论段插入全程只 flush 不 commit，落库依赖同会话后续环节——①附件留痕段为防 1020 行版本冲突先 `rollback()` 清整个会话再行锁重读，把同轮已插入评论连带回滚，随后只 commit 附件留痕；②无附件上传且后续无任何 commit 的轮次，任务结束 session close 时未提交事务静默回滚。评论行只在"同轮后续恰好有其他环节 commit"时侥幸落库；SN 记录更新时间冻结滑出增量窗口后，丢失永久化（补拉窗口不再覆盖）。
- 修复：`_sync_table_comments` 处理循环结束、返回 summary 前 `db.commit()`——评论是独立数据，段末立即提交与附件留痕/SN 回写留痕"分步落库"先例一致；记录循环在此之前已按单 commit，无连带半截数据。
- 测试：SN 拉取 40 过（新增"段末必须独立 commit"断言，5 例 None 桩换 commit 记录桩）+ 附件同步 16 过；ruff 改动文件净。
- 连带勘误：SN 拉取任务存量补数参数口径勘误——`maxTickets`/`disableTimeWindow` 属 SG 拉取任务别名表，SN 任务不支持（SN 覆盖构造器别名表已核实）；SN 等价补法 = 任务参数 `{"snowPull": {"windowMinutes": <大值>}}` 大窗口全量进窗，评论/附件段对窗口内全部 snow_pull 单幂等补齐（快照跳过的单也走这两段）。用户文档与设计文档已同步修正。
- 部署欠账：服务端重启（fastapi+celery）；存量评论补数由用户执行（大窗口跑一轮）。
- 教训：①共享会话里"写完依赖别人提交"的段落，任何中途 rollback（哪怕目的是防并发冲突的清场）都会吞掉前面段落的数据——独立数据段落必须段末自提交；②排查"日志有写入、DB 无数据"类问题先查 commit 时序，再查幂等键；③跨任务复制的参数口径必须对照目标任务别名表核实，wiki 里的错误口径会被用户文档继承放大。

## [2026-12-18] FEAT | ①.5 人员所有权守卫：人工改人后同步规则不再覆写

- 背景：12-02 映射化改造后人员规则"命中即复写三槽位"，"已有人员不动"守卫只剩三处残留（replay 补空模式/SN 接单回写 SN 侧非空跳过/池粘性）；人工换人后静态槽位复写、异规则命中重选、replay 有留痕复写三类场景会把人员覆写回规则人。用户拍板方案 A：留痕即人员所有权凭证，人工改人清留痕，规则对"有人无留痕"的槽位不覆写。
- 实现（三文件）：
  1. 解析层守卫（ticket_assignment_rule_service）：槽位循环新增所有权守卫——库内槽位持有系统用户(id>0)且无有效留痕 → 跳过不解析不写（日志透出 heldUser）；库内无人=显式重新分配照常补位；纯姓名值（外部邮箱人）不拦截（邮箱兜底固化治理的纠错复写语义保留）；槽位列映射提为类常量供粘性/守卫共用。
  2. 人工接管（core/ticket_service 三写入点）：编辑弹窗（值有变化才接管，重复保存同人不误清粘性）、指派接口、流转自动指派——变更即清 assignment_rule_mark 并按新人重建 assignment_identity（系统人查库取邮箱；纯外部人同名沿用旧邮箱、异名置空），保证飞书圈人/邮箱类消费不指向旧人；编辑链路经 extra_data 写回条件把改动落库。
  3. 留痕写入收紧（ticket_sync_service）：主链路仅 roles 非空才写留痕，纯状态命中不留痕（无人员语义的留痕会错误解锁所有权守卫）；replay 本就 roles 非空才写，两链路口径对齐。
- 关键取舍：守卫只保护 id>0 系统用户值——初版"任何有值槽位都守卫"把规则邮箱兜底人（仅姓名）也锁死，被既有 replay 纠错用例当场打回；人工换人主场景是系统用户互切，与粘性守卫"库内有系统用户"判定口径对齐。变更识别按"请求实际携带字段"比对，未携带字段沿用现值，避免重保存误判接管。
- 测试：新增 TestManualPersonOwnershipGuard 5 例（静态跳过/池不选/留痕有效复写/清空补位/无留痕池保护）+ test_ticket_manual_person_ownership 10 例（变更识别 5/接管行为 4/同名沿用邮箱）；人员映射/池/决策/身份/回填/回写/契约/自动化/通知/同步链路 444 过；test_ticket_sync_module_guard 1 失败为 HEAD 存量（stash 基线复核，12-17 已记录）；ruff 改动文件净。
- 用户说明：ticket-sync-automation.md 2.5 节新增"人员所有权守卫"块；features/ticket-assignment-rules.md 同步；history.md 已记。
- 部署欠账：服务端重启；前端无改动。
- 教训：①"所有权"类守卫的作用粒度要和数据形态对齐——系统用户(id>0)是人工换人主形态，纯姓名值承载规则邮箱兜底，一刀切按"有值"判定会把纠错语义锁死；②留痕凭证的写入条件与消费条件必须同源收口（主链路纯状态命中也写留痕 vs replay roles 非空才写，两链路不一致靠测试暴露）。

## [2026-12-18] FEAT | ①.5 人员映射池满兜底无人向下流级联 + 留痕规则优先求值

- 背景：①.5 人员规则此前"首条命中即停"，池槽位全员达 cap 且未配兜底人时三槽位留空挂起（`resolve_ticket_assignment` 命中规则无人员产出直接 `return None`），后续按商家细分的静态规则永远没机会接单；用户拍板三口径：①全部人员槽位解析失败才级联（部分成功仍算命中）；②留痕规则条件仍命中时优先按留痕规则求值；③主链路与 replay 保持同一套。
- 实现（`ticket_assignment_rule_service.py` 单文件，纯后端零配置面）：
  1. 级联：命中规则的全部已配置人员槽位解析失败（池满 cap 剔除光且未配兜底/兜底人解析失败/静态人解析失败）且未配置 status 时，`return None` 改为 `continue` 继续向下求值（只向下不回头）；任一槽位成功或配置了 status 仍按命中返回（状态-only 命中口径不变）。
  2. 留痕优先：新增 `_resolve_marked_rule_index`——库内留痕（assignment_rule_mark）按 semanticKey 精确匹配（无 semanticKey 的历史留痕按规则名兼容），定位留痕规则并预判其条件仍命中时，循环中其前面的人员规则让位（`idx < markedRuleIndex`）；让位仅拦截**含池槽位**的前置规则（池重选是不确定结果，防级联落定单被洗回池），前置纯静态规则确定性落人不拦截——模块回填纠错（catch-all 兜底留痕单切到更精确前置规则）语义保留；留痕规则条件不再命中/规则删改 semanticKey 失配/纯状态规则留痕均不让位；级联落定后 mark 随 matchedRule 刷新为最终规则，粘性继续按同规则口径生效。
- 关键取舍：让位范围初版是"前置全部人员规则"，被既有 replay 纠错用例（兜底留痕单模块回填后应切 POS 规则）当场打回——留痕若是宽条件兜底规则，全量让位会把纠错语义永久锁死；收敛为仅池规则让位后两套拍板语义（12-13 模块纠错 / 12-18 防洗牌）并存不冲突。级联是"只向下"：留痕规则自身解析失败后继续向下，不给前面的池规则回头机会（溢出瞬时性，池腾空不回收已溢出单）。
- 验证：test_ticket_assignments 新增 `TestPoolCascadeAndMarkedRuleFirst` 12 例（级联落人/部分成功不级联/状态-only 不级联/全失败返 None/留痕让位防池重选/留痕池粘性零池选/留痕条件消失纠错/semanticKey 失配/留痕失败只向下/纯状态留痕合并不让位/前置静态不让位）+ 人员映射/池/决策/身份/回填/回写/字段规则/契约/自动化复用/通知回归共 287 过（含原 replay 纠错用例复原）；ruff 改动文件净。
- 用户说明：ticket-sync-automation.md 2.5 节池满兜底口径改级联描述 + 新增"池满兜底无人向下流"块；features/ticket-assignment-rules.md 规则处理段同步；history.md 已记。
- 部署欠账：服务端重启；前端无改动（dist 无需重建，用户文档属 public 随下次构建带上）；线上环境现有规则顺序零改动即生效（池规则溢出由后续条件更细分的静态规则接住，覆盖完整性已核对无漏）。
- 教训：①"首条命中即停"型规则引擎加级联时，必须排查所有依赖"命中即终止"的既有语义（replay 纠错/状态-only 命中/粘性互斥），测试桩要覆盖留痕×级联的正交组合而非只测新路径；②留痕优先类守卫的作用域要与"不确定操作"对齐（只有池重选不确定，静态解析幂等），按操作性质限定作用域比按规则顺序全量限定更不易锁死纠错路径。

## [2026-12-18] FIX | ①.5 人员映射规则拖拽排序联动错乱修复

- 现象：工单同步配置 ①.5 工单→人员映射规则表拖动一行时联动两行、落点不确定，与 930f6641 新增拖拽排序当日反馈。
- 根因（两缺陷叠加，均在 Sortable 操作 DOM 与 Vue 响应式重渲染的衔接处）：①`row-key="__dragRowKey"` 指向行对象上不存在的字段，所有行渲染 key 全为 undefined，Vue diff 对全 undefined key 列表按位置就地复用 patch，数组一变相邻行内容被连带改写（"拖一个联动两个"）；②Sortable onEnd 触发时已把被拖行 DOM 物理移动到新位置，onEnd 内再 splice 数组触发重渲染，Vue diff 以"DOM 仍在拖动前顺序"为基准打补丁，基准与实际 DOM 错位，patch 落点不可预测（"位置乱动"）。
- 修法（仅 TabInboundFlow.vue，两处必改缺一不可）：①row-key 改为按对象引用分配的稳定函数 key（WeakMap+自增序号）——规则行无业务主键，拖拽只挪数组位置对象引用不变，key 天然稳定，且不往行对象注入字段避免污染保存数据（el-table row-key 支持 `(row)=>key` 函数形式）；②onEnd 先 `removeChild` 被拖行再按 oldIndex `insertBefore`/末行 `appendChild` 还原 DOM 到拖动前顺序，然后才 splice 数组交给 Vue 按正确基准重排。
- 边界确认：该表无 fixed 列/展开行/合计行，`evt.oldIndex/newIndex` 与数组下标一一对应；`.el-table__body tbody` 选择器在 el-scrollbar 结构下有效；删除行仍走 `$index` splice 与拖拽共享数组顺序，自洽无冲突；弹窗 destroy-on-close 每次重开重绑，WeakMap 计数器跨弹窗递增无害。
- 验证：`npm run build:prod` 通过；拖拽行为验证（拖中间/首/末行、拖后编辑不串内容、保存重开顺序保持）待部署后页面实测。
- 教训：①el-table + SortableJS 拖拽排序的标准姿势是"DOM 还原 + 改数组"两段式，只改数组不复位 DOM 必然与 Vue diff 错位；②row-key 必须指向行上真实存在的稳定字段，指向不存在字段比不设 row-key（默认按引用）更糟；③同页 fieldRules 表后续若加拖拽必须套用同一套修法。

## [2026-12-17] FEAT | 模块回填覆盖模式+回填后自动群推送+回写仅填空（表格↔系统模块双向口径定案）

- 背景与根因（只读分析实锤）：表格是 POS 而系统非 POS 的单永远不回流——回填只处理 `module_id IS NULL`（补空守卫），已有非 POS 模块的单被结构排除；回填成功后只重放人员，不触发群推送也不触发回写（post_process 里群推送与回写均只在"快照哈希变化"的同步轮派发，回填写库不产生新快照）；POS 群话题路由 `contains(module_name,'POS')` + autoPushCondition `has(module_id)` 双条件都吃模块值，模块错/空则话题永远不发；回写方向系统→表格无"表格已有值不覆盖"语义（diff 有差异就写），会把表格人工模块值覆写回系统口径。
- 用户拍板（2026-12-17）：1.表格模块字段=表格有值就不更新（回写仅填空）；2.表格→系统始终覆盖；3.覆盖后自动推送沿用现有门槛（不做新幂等键——现有"发送一次"去重已保证不重复发）；4.覆盖后走人员分配（完整重求值）；5.新增幂等键不做；6.推送门槛保留。
- 实现（四层）：①回填服务 `ticket_snow_bitable_module_backfill_service.py`——新配置键 `overrideExisting`/`pushAfterBackfill`（默认双关）；覆盖模式三处放宽：前置门卫不再"无空模块单即跳过"（覆盖候选含非空单，必须扫表）、候选查询 `include_existing_modules` 不过滤模块空值、`_apply_module_backfill` 增 overwrite 分支（同模块幂等返回 skipped_same_module、异模块覆盖并留痕 previousModuleId/previousModuleName/mode）；②人员重放 `ticket_assignment_replay_service.py` 增 `full_recompute` 透传——覆盖分支跳过 assignment_origin_unknown 守卫走完整重求值，补空分支语义不变；③群推送联动 `_push_group_message_after_backfill`——延迟导入群推送服务，场景开关判定后调 `send_auto_group_message_once`（autoPushCondition/自动化范围/发送一次去重/锚点全沿用），异常仅告警不影响回填；④回写服务 `_build_write_fields_async` 增 `fillIfEmpty` 行级开关——目标列现值非空跳过写入（新增路径 current_fields 只含附件空列天然不拦截），归一化保留布尔。
- 关键设计取舍：覆盖模式留痕旧模块值（不删不藏，可追溯可回滚）；推送失败的工单下轮若模块再次变化会再尝试（模块不变则 no_diff 不进推送分支，天然限频）；回填的自动推送走 `update_by="system"` 与手动推送同链路不同入口，不产生额外配置面。
- 测试：backfill 19→29 用例（覆盖成功留痕旧值/同模块幂等/补空模式回归 conflict/整链路覆盖/pushAfterBackfill 触发与默认关/推送助手三态）+ writeback 增 TestFillIfEmptyMapping 5 例 + 归一化布尔保留；sync 链路 234 过；全量 2332 过（唯一失败 test_ticket_sync_module_guard 为 HEAD 存量，stash 基线复核与本改动无关）；ruff 改动文件净（config_service 14 处 E501 HEAD 存量）；web build:prod 过。
- 部署欠账：服务端重启 + dist 重建；阿里云开启顺序建议=先 dryRun 覆盖模式核对 overwritten 清单 → 确认 moduleMappings 解析口径 → 关 dryRun → 开 pushAfterBackfill。
- 教训：①"任务成功"≠候选全解析（unresolved 只在日志），回填健康度要看 matched/resolved/backfilled/unresolved 四联计数而非 run_count；②补空与覆盖是两种配置意志，候选查询/守卫/重放三处必须同步放宽，只改执行分支会形成"覆盖模式永远扫不到候选"的静默失效（本轮被测试抓住）；③群推送去重键是工单级"发送过一次"，模块修正后想让旧单进 POS 群只能靠未发送状态或手动 force，配置覆盖模式时须同步预期。

## [2026-12-17] FIX | 同步延后后处理落库改行锁重读短事务修复 1020 行版本冲突

- 现象（阿里云 17:59）：SG 单 00012275 同步延后后处理报 `(1020, "Record has changed since last read in table 'ticket'")`，SQL 为 `UPDATE ticket SET extra_data, update_by, update_time`（写入内容=AI 门店回填 external_field_mapping/_ai_extract，selectionReason=ai_value_contained）。
- 根因：`execute_deferred_sync_post_process` 同一会话内先读工单行，再经历 AI 统一提取、AI 翻译等秒级~分钟级外部调用（审计记录走独立 SessionLocal，主会话无未提交写入，但 RR 快照已老化），期间并发方（该单 AI 分析 worker 回写、SN 拉取等）提交同一行后，直接 `update_ticket_sync`+commit 触发 MariaDB RR 行版本冲突。与 12-11 worker 侧 1020（ai-worker-1020-long-transaction-conflict）为镜像方向：那次 worker 撞同步链，这次同步链撞 worker。异常仅 warning 不中断，本轮回填丢失、下轮同步自愈。
- 修法（复用 14dcbee7 SN 附件留痕先例，同款三层）：落库段抽成 `_merge_update_ticket_extra_data`——①落库前 `db.rollback()` 清掉旧读快照事务；②`TicketDao.get_ticket_for_update_sync` 行锁重读最新行（既有 DAO，populate_existing+with_for_update）；③基于锁内最新 extra_data 做键级合并（pending 各链路键覆盖、其余键保留并发方最新值，不整包覆盖 external_field_mapping 等并发块），短事务立即 commit。1020/1213 冲突 rollback 后幂等重试一次（新增 `_is_row_version_conflict`），仍失败只告警。原调用点只传标量 update_data（title/update_by/update_time），extra_data 合并下沉到新方法内。
- 边界：合并为键级浅覆盖（顶层键），_ai_extract/log_pull_config 等嵌套 dict 整键替换——与原行为一致（原实现就是整包 extra_data 覆盖，现在只是基线换成锁内最新行，并发方键不再被旧快照抹掉）。
- 验证：ruff 清零；test_ticket_sync_extract_state + test_ticket_sync_ai_extract_safety + test_ticket_sync_mapping_boundary + test_ticket_manual_automation_service 107 passed。SN 附件/回写/SLA 测试的失败均为工作区并行回写改造（util 函数迁移改桩未跟）所致，stash 回 HEAD 基线 130 passed 确认与本改动无关。
- 部署欠账：仅服务端重启（纯 server 改动，无 SQL/dist/Agent）。
- 插曲：期间用 stash 验证基线时与并行会话改动叠加，web/src/views/hrm/webcase/index.vue 出现 UU 冲突（4 月旧 stash 内容混入），已 checkout HEAD 恢复，该文件属并行任务范围未动其改动；三个历史 stash 备份（trace/客户端重构/panda62）均保留未动。

## [2026-12-17] FIX | SN/SG 回写定位缓存校验与 SLA 批处理确认边界

- 根因：回写定位若把缓存命中直接当成目标记录有效，可能跨目标表复用旧 recordId；字段反查把“未查到”和权限/网络失败混为一谈，会把不确定错误放大成新增或误写。空白变体逐一尝试既扩大查询面，也无法解决重复号下定位歧义。SLA 刷新若按整轮串行逐行远端读写，则批量限制、部分成功确认与本地事务边界都不清晰。
- 处理口径：`field_match` 缓存优先批量验证且校验匹配字段；`record_id` 仅使用已绑定目标表且验证存在的缓存，确认不存在时回退字段反查；legacy 无目标身份缓存需先做字段校验。成功定位保存 appToken/tableId/recordId，即使无差异也保存。统一 strip 后比较，不枚举四空格变体；同号多记录且无有效缓存时冲突跳过。权限、网络和其他未知结果不视为无记录。
- SLA 边界：每原始 batchSize 批 SN 查询、本地短事务保存后再访问飞书；batch_get 上限 100、search OR 上限 40 且完整分页；字段元数据每批一次、差异更新每批最多 50 串行。逐项成功回执，缺项与超时读回，1254043 重新定位一次，可定位行错误有界拆分，系统错误直接失败。无新建附件或通知，dryRun 零数据库写入；日志按阶段记录耗时和请求数。
- 时序边界：普通 SN/SG 一票一后处理保持原样，共享缓存仅优化定位，不引入跨任务聚合队列。文档只记通用行为，不写真实 app/base、客户或字段映射。
- 本次交付仅更新指定语言包与既有说明、设计和日志；未修改业务代码、数据库、外部数据或部署状态。未执行构建、测试或线上验证，不记录未经执行的通过结果。

## [2026-12-17] FIX | SN 附件留痕 1020 行版本冲突与级联失败治理

- 现象：阿里云 SN 附件同步在单工单上传成功后的留痕 commit 报 `1020 Record has changed since last read`，随后同会话评论段/附件段全部连锁 `PendingRollbackError`，整表拉取判失败。
- 根因：留痕前的定位/下载/上传耗时分钟级，会话一直持有"开始于工单查询"的旧读快照事务；期间并发方（拉取工单段、AI 回写等）提交同一 ticket 行后，MariaDB RR 下基于旧快照的 UPDATE 直接抛 1020（与 12-11 AI 分析回写 1020 同族，长事务撞行版本）。且 `_persist_attachment_state` 失败路径无 rollback，坏事务污染会话拖垮后续所有段。
- 修复（`ticket_service_now_attachment_sync_service.py`）：留痕改"先 rollback 清旧快照 → `get_ticket_for_update_sync` 行锁重读最新行 → 锁内合并 extra_data（不覆盖 external_sync 等并发块）→ 短事务立即 commit"，复用 `ticket_assignment_replay_service` 行锁先例；1020/1213 精确识别后幂等重试一次，仍失败只告警不阻断（留痕缺失下轮差集重传，幂等由飞书现值同名复用兜底）；`sync_table_attachments` 单工单异常处补 rollback 清场，防 PendingRollback 级联。
- 验证：附件同步 15 项（含锁内合并保留并发写入块、1020 重试成功、非冲突失败不重试、单工单失败回滚清场）+ 域相关回归共 162 项通过；Ruff 通过。未部署。

## [2026-12-17] FIX | ServiceNow 待处理查询复用、SLA 候选收敛与单次手动拉取

- 根因：SLA 原候选只扫描本地 SN 跟踪记录，不按 SN 当前待处理范围过滤，关闭单持续耗费查询与回写检查；手动任务未透传时间窗开关，临时查询容易重复叠加时间条件。
- 实现：共享纯查询工具统一主拉取窗口构造与 SLA 基础条件提取；SLA 按 SN 当前外部事实排除终态，按来源 ID 优先、精确工单号兜底关联已有实体，来源冲突或无平台单跳过，完整扫描后按 lastAttemptAt 公平排序再限额；退出范围保值，只有明确无适用 SLA 才清空，查询失败保值。
- 手动入口：操作页新增独立组件与 Pydantic 请求/响应契约，所选表使用保存条件或本次多行查询，窗口开关仅本次有效；覆盖按表合并保留映射，显式停用未选表，避免归一化补回默认表造成误拉。
- 对账口径：已跟踪 SN 单跨内部状态参与，candidateStatuses 只筛 legacy；resolved 后续变化的名单提示仅针对 legacy。未修改线上查询配置、未补跑、未部署。
- 验证：核心回归与任务文档契约 170 项通过，变更后端文件 Ruff 通过，前端生产构建通过；构建仍有既有 config.js 外置加载与 eval 提示。未执行真实 SN 拉取或飞书回写。

## [2026-12-17] FIX | SN/SG 附件素材父节点自动解析

- 实测结论：同一租户、同一应用凭证调用 `GET /open-apis/bitable/v1/apps/{configured_alias}`，响应 `data.app.app_token` 与配置别名不同；旧别名可读取 v1 records，但作为素材 `parent_node` 返回 `1061044`，canonical token 上传成功。记录 API 可用的兼容别名不等同于素材父节点。
- 处理口径：公共 `upload_bitable_attachment` 调用独立 parent service 查询应用信息，解析 canonical `app_token` 后上传；SN/SG 共享该入口，保留现有 `appToken` 配置，不新增父节点配置。应用信息查询失败则停止上传并记录原因，不得回退为盲传配置值；日志区分解析与上传失败。
- 文档同步：修订既有 SG/SN 设计、同步配置说明及 history 中的父节点表述，仅记录通用协议和结论，不写真实凭证、工单名、record 或 token 值；12 月 16 日相关说明同步精确化。
- 本次范围：更新五份既有文档，并对单个真实附件执行一次受控上传验证；未修改同步配置、未批量补跑、未部署。真实文件和记录信息不写入仓库文档。

## [2026-12-17] OPS | SN/SG 缺失工单 102 条静默导入（import 链路+向量化，零通知）

- 背景：12-16 三方对账发现一批真实记录缺失（分档明细与映射口径属业务细节，完整复盘见 `server/scripts/output/open_ticket_compare_20261216/复盘_20261217_静默导入.md`，不入库）。
- 执行方式：**零代码改动**——走现成 Excel 导入链路（`TicketImportService.import_excel`，服务器上直接调服务层），该链路天然满足约束：无群推送/话题/分派通知代码、无 AI 分析钩子、导入完按 `import` 场景调 `vectorize_tickets_for_scene_async` 一次完成向量化、项目/模块按行值查字典落库。
- 结果：导入行全部落库且向量化完成；重复单按工单号幂等跳过；终验群消息与话题锚点零新增（属旧单既有留痕）；对端锚点预查无需同步。
- 开关操作：`ticket.similarity.config.sceneTriggers.import` 临时 false→true（原值备份 /tmp，导入后已还原 false）。⚠️踩坑：aiomysql 直连脚本跑 async 服务层结束时报 `Event loop is closed` 是连接回收无害告警，不影响结果。
- 教训：①Excel 导入链路是"补录静默数据"的现成通道，比仿造同步场景干净得多（天然避开通知/AI/回写三重副作用）；②导入关系字段要求项目名精确匹配字典，业务值必须先对齐项目字典；③duplicate 检查按工单号幂等，重跑安全。

## [2026-12-17] FIX | 工单 AI 取证契约、拆分终态与 Codex 输出参数闭环

- 根因：取证 Worker 的 `findings.json` 可能带 UTF-8 BOM，旧读取方式把有效文件判为损坏；普通分析 schema 仍传给取证回执，导致 ack 与 findings 契约冲突；子任务失败/恢复超期没有统一推动父任务收尾；Codex 的 `model_max_output_tokens` 不会进入真实 Responses 请求体。
- 修复：新增取证专用 ack schema 和独立 findings 读取服务（兼容 BOM，区分缺失/编码/JSON/结构错误，清除旧 findings 防跨尝试串结果）；首轮、缓存和 resume 按 planning/forensic/merge 角色分流，失败回传保留 token/llm_turns。拆分失败、取消、恢复超期统一进入幂等层级终态聚合，规划回落延迟入队，恢复扫描补偿孤儿父任务；显式重试失败汇总任务时仅重开允许的 planning 父任务。
- Codex 输出：删除无效 `model_max_output_tokens` 配置写入，新增任务级 loopback Responses 窄代理，仅 Codex + Responses + 正整数 `max_output_tokens` 启用；原样透传 SSE/HTTP 状态、禁止自动重试和重定向、任务结束恢复端点并关闭代理，代理故障显式失败。
- 验证：客户端取证、主链生命周期、代理、resume 与 token 最终两组测试 56+14 项通过；其中真实 Codex 首轮与 resume 均通过本地 Mock Responses 验收，Windows Mock 测试改用原生 CLI 避免 npm 包装器管道超时。补充代理首轮/补救/关闭异常的明细保留与锁清理测试。服务端核心加任务契约复核 91 项通过；新增服务/测试及服务端改动 Ruff、双方 compileall、diff-check、相关用户文档相对链接检查通过。本次未执行部署或主动重跑真实工单。
- 早期服务端恢复测试因既有 mock 不完整，意外调用当前配置环境的 embedding/向量链路；日志显示 HTTP 200 和服务侧向量落库记录，已有输出不能确定目标环境和最终持久化状态。随后补齐 mock，最终回归无外部请求日志；未自行清理数据。
- 部署：需同批重打包 Agent、重启服务端；Provider 配置中的 `max_output_tokens` 仅在 Codex Responses 任务代理实际启动并验收后生效，Chat/Claude/未配置上限任务保持原链路。



## [2026-12-17] FEAT | SN/SG 客户状态、人员决策与 SLA 独立刷新

- 实施SN接单意图及有界pending恢复、PATCH前后读核验、任务摘要；新增Resolution SLA独立任务与指定文本列回写，0值保留字符串0。
- 统一SN/SG外部人员事实与内部规则身份、客户派生状态、处理组未指派事件、规则状态槽位进入语义及回放/对账局部JSON合并；主同步不再覆盖ACK/SLA独立字段。普通人工edit按字段存在性更新并支持明确清空。
- 演练覆盖、对账轮转、缺失/未知外部事实和status/task表状态差异均有专项回归；新客户状态列必须显式映射`customerExternalStatus`，旧`ticketStatus`仍保持外部原文。
- 验证：最终25组定向与联合pytest共561项通过；前端生产构建与配置加载/保存往返验证通过；51个变更Python文件Ruff对比基线无新增问题（保留15项历史长行/重复方法告警）；diff-check与本次文档相对链接检查通过。没有执行真实SN PATCH、飞书写入、生产配置变更、任务登记/启用、补数或部署。人工字段锁/全局CAS按用户决定暂缓；SQLite验证不替代生产行锁验证。

## [2026-12-16] PLAN | 工单外部状态、人员决策、客户状态与 Resolution SLA 统一方案

- 只读核对并记录后续分阶段改造：外部状态原文与客户侧派生状态分开保存；转出判定只作用于指定来源和非终态；Resolution SLA 通过独立刷新链路读取并按文本回写，零值必须保留；接单回写继续使用独立外部账号，不与内部人员规则耦合。
- 人员映射口径收敛：产品只有一个工单人员映射入口，外部人员字段作为事实留档，规则是最终自动分派；状态事件与人员规则并行求值，避免首条规则截断人员分派。
- 更新策略采用字段级人工锁、规则稳定性和外部事实持续刷新，不采用所有非空字段永久冻结；后续统一主同步、对账、AI 重放、人工编辑和回写入口的 authority/CAS/审计边界。
- 本次仅更新设计与说明，未修改业务代码、同步配置、数据库、外部工单或飞书数据；详细实施清单见 `wiki/features/ticket-status-personnel-unification-plan.md`，本地操作项见忽略目录下的实施记录。

## [2026-12-16] FIX | SG/SN 附件查看、素材上传、附件映射与回写演练修复

- 根因：SG 附件已保存到飞书 IM，但详情接口把 `AsyncSession` 交给同步配置读取器，阿里云报 `AsyncSession has no attribute query`；公共附件上传路径写成错误的 `/drive/v1/medias/upload`；回写首次反查已有记录时未可靠使用本轮附件现值，演练仍可能下载上传附件；附件映射又被要求填写无关内部字段。
- 后端修复：新增 SG 附件读取子服务，详情查看使用异步配置读取；回写附件转换下沉独立子服务，读取源文件凭证与目标上传凭证分开；素材接口使用 `POST /open-apis/drive/v1/medias/upload_all`、`parent_type=bitable_file`，目标应用仍由现有 `appToken` 配置指定（素材父节点取应用信息返回的实际 `app_token`，见 2026-12-17 解析口径），执行前校验 20 MiB 上限；SN 附件同步上限与官方接口同步为 20 MiB，SG 保存到 IM 的 30 MiB 限制不变。
- 写入护栏：以本轮定位到的目标记录附件现值合并 token；现值读取失败、缺字段、解析不全或目标列非附件时停止写入；演练不下载附件字节、不上传素材；目标记录不存在且禁止新增或命中重复新增守卫时，在附件处理前退出。
- 配置与展示：附件映射可留空 `ticketField`，前后端保存均保留；前端附件类型由目标列元数据建议，混合图片预览按 SG/多维表格来源分别取地址。
- 文档：同步既有 SG/SN 设计、同步配置/任务说明与 history 摘要，说明配置入口、保存步骤、附件大小限制与演练边界；不新增文档，不记录真实单号、表 token、凭证或业务映射。
- 验证：附件、回写、配置、任务契约等 8 组相关测试 136 项通过；前端 `npm run build:prod` 成功；i18n 编译 0 失败；全站静态键检查另有 17 个既有缺键，均来自未修改的 AI 拆分配置组件；Ruff 对新增服务及核心控制器/回写服务通过；`git diff --check` 通过。未执行生产上传、配置变更、补跑或部署。
- 教训：上传路径、父节点标识和容量必须按具体素材接口文档核对；“演练不写记录”仍不足以保证无副作用，必须把字节读取和素材上传也放到演练门之后；整列覆盖的附件字段要用本轮可靠现值生成完整写入值。

## [2026-12-15] FIX | AI 分析整包日志下载瞬时网络故障自动重试（TLS 握手超时一票否决）

- 现象（阿里云 taskId 2082841035029504，INC00002380675）：任务 21:24:48 下发后 10 秒整失败，error_message 仅 `_ssl.c:1059: The handshake operation timed out`，error_code=AI_WORKER_EXECUTION_ERROR；同工单后续轮次分别死于 max_output_tokens 截断与 Anthropic 403 区域拦截（另有定案），网络故障呈间歇性。
- 根因：失败不在 AI Worker，而在前置「下载并解压整包日志」环节——Agent 侧 `_download_archive_sync`（client_new）对 `cpos.rtacdn-os.com` 的 CDN 压缩包 `httpx.stream` 下载 connect=10s，TLS 握手阶段即超时抛 `httpx.ConnectError`；该异常无捕获一路冒泡到任务主 try 按 AI_WORKER_EXECUTION_ERROR 置败，日志包下载一票否决整个分析任务；且报错文案完全看不出失败环节（TaskTimeoutExpired 与普通异常共用同一入口，误导排查方向）。事件时间线实锤：21:24:48 发出"下载并解压整包日志"事件 → 21:24:58 报错，恰为 connect 超时。
- 改法（client_new/services/ticket_ai_analysis_service.py，单文件三处）：
  - 新增类常量 `DOWNLOAD_MAX_RETRIES=3` + `DOWNLOAD_RETRY_BACKOFF_SECONDS=(2,5,10)`，口径对齐服务端日志拉取下载链路（ticket_log_pull_service._DOWNLOAD_MAX_RETRIES=3）；
  - 新增 `_is_retryable_download_error`：httpx ConnectError/TimeoutException/TransportError + HTTP 5xx 可重试，4xx 与未知异常不重试；
  - `_download_archive_sync` 改为最多 1+3 次尝试，退避 2/5/10 秒，重试前清理半成品文件；最终失败抛 RuntimeError（消息含 URL 与第 N/M 次尝试，`from exc` 保留原异常链）；`_download_archive` docstring 修正「失败返回 None」的失实描述（实际抛异常）。
- 设计取舍：不给下载失败降级为「无日志继续分析」——缺证据的低质量分析宁可失败可重试；退避合计 ≤17s，对 3600s 任务预算无影响；不改 300s/10s 超时参数。
- 测试：新增 `test_ticket_ai_log_download_retry.py` 9 用例（可重试判定/首次成功无重试/两败一成按退避序列/重试耗尽抛 RuntimeError 含 URL 与异常链且半成品清理/404 立即抛不重试/空 URL 返回 None）；相关既有测试 test_ticket_ai_failure_contract/failure_token_usage/result_retry 23 个全过，合计 32 passed；ruff 与基线持平（F/E9 类 0 错误）。
- 教训：前置网络 IO 与 Worker 执行共用同一失败入口时，异常消息必须带环节上下文，否则"看起来像 Worker 挂了"的错误会误导排查；CDN 类瞬时故障（握手超时/5xx）是重试友好型故障，与服务端同类下载链路对齐口径即可低成本兜底。
- 部署欠账：Agent 重打包（179 机器 client_new）。可与同日 resume 修复（0d1d6a63）、拆分链路（7c934aa5）同批打包。

## [2026-12-15] FIX | 状态流转弹窗状态一致整体拒绝改仅保存字段变更 + OK 按钮防重复提交

- 现象：工单列表状态流转弹窗，目标状态与当前状态一致时报"目标状态与当前状态一致"且弹窗内其他字段（根因/解决方案等）的修改完全不落库；首次点击 OK 请求在途无任何视觉反馈，再点第二次命中状态一致守卫，体感"无反应"。
- 根因：service `change_ticket_status` 方法入口处 `ticket.status == to_status` 直接返回失败，非状态字段保存路径被整体短路；前端 `submitStatus` 无 loading/防重，成功提示只有 .then 内一条，失败仅靠拦截器 601 warning。
- 改法：
  - 后端（ticket_service.py）：状态一致分支改走新增的 `_save_status_unchanged_fields`——逐字段比对请求值与库内值（13 个非状态字段），有实际变化才写 update_data，落库后写 TICKET_UPDATED 事件留痕（event_data 含 changed_fields 清单与 status_unchanged_save 标记）；全无变化才返回失败口径；该分支不产生状态历史/流转通知/AI 分类总结等流转副作用；细分问题类型 confirmed 的 verified_by/verified_at/source 联动口径与正常流转一致。
  - 前端（ticket/index.vue）：statusSubmitting ref + OK 按钮 loading + 取消按钮 disabled + validate 前防重 + finally 复位 + 弹窗 @closed 兜底复位；成功提示改用后端返回 msg（区分"状态流转成功/修改成功"两种口径）。
- 设计取舍：不改 TicketStatusChangeModel 契约（前端本来就传全部字段）；有变化字段提示"修改成功"复用 i18n 既有键；留痕事件用 TICKET_UPDATED 而非 STATUS_CHANGED，避免时间线统计把字段修改当状态变更。
- 验证：ruff 清零；新增 test_ticket_status_unchanged_save.py 3 passed（有变化落库+事件/全无变化拒绝/细分确认联动留痕）；test_ticket_feishu_card_action_service.py 13 passed（该测试对 change_ticket_status 全打桩不受影响）；web 构建通过。
- 部署欠账：服务端重启 + Web 重建 dist。

## [2026-12-15] FIX | AI 分析补救重试 resume 命令参数错位秒退（codex exec resume 不接受 -C）

- 现象（阿里云 taskId 2082697938332672，execution 2082697938451456）：任务失败 `AI Worker 已正常退出，但结果无法解析或未通过 JSON Schema 校验`，diagnostics 只有首轮输出预览（自由文本"关键点已明确：16:57 重传…"），补救重试轮死因不可见。179 工作区取证：`worker.stderr.txt`（198B）实锤补救轮秒退 `error: unexpected argument '-C' found`；result.json/attempt1 均为 203B 自由文本（模型把过程叙述当终稿输出，1 turn 即收工，522万 input/7.8万 output tokens）；补救轮 stdout 0 字节、result 未被重写。
- 根因（双层）：①命令构建把 `resume <id>` 插到 `exec` 之后，首轮模板的 `-C <ws>`/`--add-dir` 等旗标全部落在 `resume` 子命令之后——codex-cli 0.173.0 的 `codex exec resume` 只接受自己的 OPTIONS 子集（-m/-o/--output-schema/--json/--skip-git-repo-check/-c 等），不接受 `-C`/`--add-dir`，遇 `-C` 即参数报错秒退 rc=1；旧注释"codex CLI 允许 exec 的 OPTIONS 出现在子命令 resume 之后"是错误假设（179 实测证伪）。同一错位也存在于主链路"复用会话重析"（resumeFromWorkspacePath）分支，即该功能在当前 codex 版本下同样必败。②补救轮 rc≠0 只 log warning 后 return None，外层失败分支只报首轮病因，补救轮死因被吞。
- 改法（client_new/services/ticket_ai_analysis_service.py）：①两处（补救轮 `_retry_worker_after_unparseable_result` + 主链路）resume 拼接统一改为追加命令末尾——exec 层旗标保持在前，`resume <id>` 在最后；prompt 经 stdin 传入（resume 不带 PROMPT 位置参数时自动读 stdin，179 实测 `Reading prompt from stdin...` 确认）。②新增类属性 `_last_repair_failure_diag`：补救轮 rc≠0 或有 stderr 时暂存 `AI_WORKER_REPAIR_RETRY_FAILED` 摘要（退出码+stderr 尾部），外层失败分支组装 diagnostics 时并入并清空（Agent 本机并发信号量串行化，单机同时只有一个补救轮）。③纠错指令三分类：新增"首结果完全非 JSON（自由文本）"处方——要求模型继续完成上一轮未完成的核实并按 schema 输出 JSON，不再误开引号转义处方（自由文本无 JSON 值可转义）。
- 测试：`test_ticket_ai_result_retry.py` 12/12 过——更新 `test_codex_resume_uses_subcommand_position` 断言到新命令形态（exec 旗标在前/resume 在末尾）、更新 `test_build_repair_prompt_schema_violation_lists_fields`（旧用例的 string→array 偏差已被 sanitize 清洗层自动救回，改用缺失必填字段触发违规清单处方，属存量过时断言）、新增自由文本处方与补救轮失败诊断暂存两用例。全量 515 passed（注：本地跑需 `--with pytest-asyncio`，缺插件时 async 用例全判失败，此前基线 31 failed 大半由此误判）。179 实测验证：`codex exec -C ws --add-dir repo --approve-for-me --skip-git-repo-check --json resume <id>`（带/不带 stdin 占位 `-`）参数解析均通过。
- 教训：①「X 子命令必频紧跟主命令」类 CLI 约束不能凭注释假设，升级 codex 后必须实测子命令参数集（0.149 引入 exec resume 时与 0.173 的 OPTIONS 集已不同）；②失败分支 return None 前若已知死因，必须透出到诊断链，否则排查只能翻工作区文件；③模型"过程叙述当终稿"与"JSON 引号未转义"是两种病，纠错指令必须按病开方。
- 部署欠账：Agent 重打包（179 机器 client_new）；部署后对 INC-2082697938332672 同工单重新发起分析即可（首轮推理链已在 attempt1 stdout 事件流，resume 纠错轮可续）。与同日拆分链路（阶段三）可同批打包。

## [2026-12-15] FEAT | 工单 AI 分析大日志拆分链路（阶段三：规划轮+N子任务并行取证+汇总合并）

- **真单灰度首跑实锤（12-15 晚，任务 2082869153315840 / 工单 2080217700400128）**：规划轮成功→拆 4 片→4 个取证子任务全部创建并 running，未再撞 1406（截断守卫生效）。同时暴露第 4 个缺陷（83427930 修复）：服务重启打断拆分链路后，Agent 补交的规划轮产物经 `_process_recovered_success` 恢复写回被当成最终分析结果（任务 2082852275727360 "成功"但 analysis_result 全是 manifest 概要、root_cause 为空、无调用链）。根因=恢复链路不感知拆分角色——写回点在解析出结果 dict 后直接走标准成功写回。修复=恢复写回点按 `_resolve_task_slice_role` 分流：planning→manifest 写上下文+handle_planning_result（拆分派发 or 回落排队）、forensic→findings 直入+_after_slice_task_terminal 聚合、merge→标准写回+finalize_parent_on_merge_done 回填主任务（`slice_routed=True` 守卫防 merge 递归死循环——merge 任务 parent_task_id 恒非空，按角色判断会永远命中分支）。教训：**任何"产物直接写 analysis_result"的新链路（早期分流/补交恢复/手动重试）都必须带角色分流，标准写回只属于标准 schema 产物**。无调用链原因同源：恢复链路只有 llm_turns 非空才写调用链，规划轮零模型调用本来就没有轮次记录（非缺陷）。
- **第 5/6 缺陷：4 个取证子任务全部秒败且永久 running（12-16 凌晨，82577ddf+de390efe 修复）**：子任务 23:19 派发即炸 `TicketAiSliceService has no attribute 'SlicePlanItem'`，但 4 行全停在 running 无 error_message。两层缺陷叠加：①**82577ddf**：`SlicePlanItem` 是模块级 dataclass 不是类属性，`TicketAiSliceService.SlicePlanItem(...)` 引用方式错——单测没暴露是因为测试 import 的是模块顶层名字（`from ... import SlicePlanItem`）而非通过类属性访问；教训：**跨模块引用 dataclass 不要写成"服务类.数据类"形态，mock 测试掩盖不了真实 import 路径**（服务器侧 `importlib` 复现 `mod=True/cls=False` 一锤定音）。②**de390efe**：契约组装段（_process_task 前部）在大 try（派发链 try，7000+ 行处 except）之外，`raise ValueError` 穿透方法被 `_run_task` 的裸 `except Exception` 吞掉只打日志，无任何置败写库——任务永久 running；教训：**_process_task 内在大 try 之外 raise 的分支必须先显式置败再抛（rollback→_mark_task_status→commit→raise），_run_task 的裸 except 只防线程崩不兜业务终态**。处置：5 行僵尸状态已按真实结果置败（子任务 failed+主任务 failed），服务器已同步两文件+重启（健康检查 200）。

- 背景（承接 INC00002411957 定案）：codex CLI 任何版本/任何配置途径都不支持设置 Responses API 的 max_output_tokens（Mock E2E 实锤），网关默认截断线极小；阶段1 纯 prompt 分步指令被实测证伪（qwen 第二轮就 `Get-Content -Raw` 整吞 126KB context.json，prompt 对工具行为无约束力）。唯一出路=物理把子任务输入切小，用户拍板跳过 v3.1 直接上阶段三。
- 关键设计转折：服务端创建任务时拿不到日志文件清单（source_logs_manifest.json 是 Agent 解压后才在工作区生成的）——拆分规划不能在创建入口做。方案改为"主任务首轮=规划轮"：主任务正常派发但 Agent 检测 slicePlan.sliceRole=planning 时不启动 codex worker，读 manifest 概要写 slice_plan_result.json 零模型调用回传；服务端 handle_planning_result 按概要 build_slice_plan → create_slice_family 创建 N 个子任务逐个 queue_task → aggregate_parent_status 聚合 → 汇总任务（slice_no=0）跑 codex 合并 → finalize_parent_on_merge_done 回填主任务 analysis_result。不拆（<60KB）或规划轮拿不到清单自动回落普通分析（日志已缓存，清掉 sliceRole 标记重新排队）。
- 层级模型（复用任务表仅加两列 parent_task_id/slice_no + 聚合索引，DDL `server/sql/20261215_ticket_ai_task_slice_columns.sql`）：主任务壳（上下文 sliceRole=planning 标记）、子任务 1..N（analysis_context.sliceItem 存片元数据，派发链据此组装配证 prompt 与契约）、汇总任务 slice_no=0。传统单任务两列 NULL 零影响。
- 契约与执行分流：下发 payload 新增顶层 slicePlan 段（parentTaskId/sliceNo/totalSlices/sliceRole/sliceTarget，下发通道 message 是自由 dict 无 Pydantic 丢弃风险，Agent 侧才需显式解析）；_process_task 按 _resolve_task_slice_role 三分流——planning/forensic 走"早期分流"（schema 校验前，产物 findings/manifest 结构不走标准 result schema 校验、不走工单写回、直接入 analysis_result），merge 走标准链路（产物即标准 schema）。取证 prompt 硬约束：禁 Get-Content -Raw/cat 整读、grep/行窗定位、发现即写 findings.json、回复一行 status JSON；汇总 prompt 注入各片 topFindings 轻量摘要（防撑爆汇总上下文）。
- 坑三枚：①层级任务必须整份继承主任务 analysis_context（_inherit_parent_context 剥离 sliceRole/sliceManifest）——_load_workspace_context_payload 重建链只从快照恢复 selectedAiProviderCode/workerRuntimeConfig 等键，漏继承=子任务 worker 无 Provider 凭证；②规划轮产物不是标准 schema，若不提前分流会在 _validate_analysis_result_schema 处误判失败——早期分流分支插在 parsed_result 提取后、schema 校验前；③Agent 侧 handle_request 的 @classmethod 装饰器串位（新方法插在类方法与实例方法之间把 cls 参数弄丢）——重构后立即 ast.parse 验证。
- 并发语义：子任务逐个 queue_task（复用服务端总并发 BoundedSemaphore+Agent 本机信号量排队），真实并发=两层门控收敛，无新并发机制；取消主任务 cancel_slice_family 级联取消全部非终态层级任务；汇总失败保留子任务发现（error_message 提示可重试汇总）。
- 配置：4 个独立 sys_config 键（ticket.ai.slice.enabled/maxSlices/minBytesToSlice/singleFileMaxBytes，默认 false/4/60KB/150KB，maxSlices 收敛 2-6）；get/save 聚合接口 `/ticket/ai/analysis/slice-config`（VO TicketAiSliceConfigModel Pydantic 契约）；配置卡（摘要卡+设置弹窗+HelpTip）挂相似工单配置页底部，中英语言包补 sliceConfig 域。
- 验证：新增 test_ticket_ai_slice_service.py 14 例全过（规划边界/大文件独立/小文件合并/片数收敛/三种 prompt 约束/契约键位/配置收敛/上下文继承剥离）；全量 2019 passed（唯一失败 test_ticket_feishu_event_dispatch_engine 主循环压力测试 stash 基线同败=存量环境依赖，与本次无关）；服务端 4 文件 + controller/VO ruff 全净；前端改动文件 acorn 语法全过；slice 服务规划逻辑输出与方案预期一致。
- 灰度实测与两枚运行时教训（12-15 晚）：①**开关未落库=静默走旧链路**——代码部署+重启后重试任务仍报 max_output_tokens，根因是 sys_config 无 ticket.ai.slice.* 四键、is_slice_enabled 返回 false 直接回落传统链路；教训：默认关的设计，"开关落库"是部署清单里独立于重启的必要步骤。②**合并片 slice_target 撞 varchar(200)（1406 Data too long）**——规划轮成功拆 4 片（25 文件 manifest 实锤），第 4 片"其余文件"合并 16 个文件名 388 字符，`status_desc=f"子任务{no}待执行：{target}"` 超 varchar(200)，建子任务 INSERT 即炸、主任务悬在 running。修复=DB_SHORT_FIELD_LIMIT=190 + `_clip_db_text` 守卫应用到 create_slice_family 子任务 status_desc 与 _mark_row/_mark_parent 的 status_desc/error_message 全部写入点；补 3 单测（含 25 文件复现场景）共 17 例全过（606298f4）。教训：合并片 slice_target 是无上界字符串（文件数×文件名），入任何有限长字段前必须截断，不能只截 prompt。③热修补两连漏：第一次只 patch 了调用处漏插方法定义（AttributeError 隐患，靠 ast 断言抓回）、第二次漏 `_mark_row` 一处接线——教训：热修补后必须与本地提交逐字 diff，不能只验证"调用点存在"。
- 部署欠账：服务端重启（fastapi+celery）+ Web 重建 dist + Agent 重打包 + DDL 两列执行 + sys_config 开关落库（灰度：开关默认关，拿 INC00002380675 验证后开）。真单回归点：规划轮状态"日志清单就绪"、子任务 slice 状态流转、汇总后主任务 analysis_result 与前端展示、取消级联、回落轮正常出结论。（12-15 晚状态：阿里云 DDL 已执行+开关已落库+截断守卫已热修补且与 606298f4 逐字一致+fastapi/celery 已重启健康检查 200；余项 dist 与 Agent 重打包待用户执行。）

- 背景（承接 12-14 两案）：①工单 00012148 AI 归类 POS-促销后被 SG 同步轮覆写回队列原文 `CSSVDR Dmall Support`，群推送 `contains(module_name,'POS')` 路由不命中回退空全局（12-14 定案方案 B）；②12-09 上线的模块回填任务补出的模块存在被下一轮更新冲掉的结构风险（实测 0 条是"没触发"非"免疫"）。根因=`ticket_sync_payload_service.py` 映射未命中分支在 `moduleNameKeepRawOnMiss=true`（阿里云实测 true）时每轮清空 module_id 并写源原文，`has_incoming_module_value` 对 SG 恒为 true（module_name 恒带队列文本）。
- 改法（镜像状态守卫 TicketSyncStatusGuardService 结构）：①新增 `ticket_sync_module_guard_service.py`（ModuleGuardDecision + evaluate_main_flow + build_audit_with_context，~120 行）；②payload 服务接线三处：函数前部判定（紧挨状态守卫）、未命中分支拦截改写（库内 module_id 非空时保留三字段）、尾部审计 `meta["moduleGuard"]`（无条件写含放行轮）；③作用域白名单 snow_pull/sg_pull，external_sync/bitable_pull/remote_pull 不受影响。
- 设计取舍：无开关（结构性防复写=硬规则，与状态守卫/e2e83580 同口径）；映射命中轮不介入（配置意志照常覆盖）；库内仅 module_name 无 module_id 的历史原文单不保护（等回填/映射/人工）；`meta.source.moduleName` 保持记录源原文（12-14 排查正是靠它）；`moduleNameKeepRawOnMiss` 读取提到分支外（命中轮审计如实记录配置值，避免默认值假象）。
- 坑两枚：①审计块引用 `incoming_module_name` 只在未命中分支有定义，命中轮会 NameError——分支前显式初始化空串默认值，不用 `dir()` 作用域探测（反模式）；②`merge_external_text_fields` 只处理状态/人员/商家/门店，不碰模块三字段，守卫拦截值不会被下游冲掉（已核实）。
- 验证：新增 test_ticket_sync_module_guard.py 13 例全过（snow/sg 拦截、新单/空 module_id 放行、场景白名单、payload 级保留三字段+审计+meta.source 仍记原文、映射命中绕过、keepRawOnMiss=false 保留分支、其他字段照常更新）；回归 143 过（状态守卫+SN拉取+回填+映射边界）；全量 999 过 1 失败=飞书事件分发引擎测试需连内网 MySQL 192.168.100.12（环境依赖，与本次无关）；ruff 本次 3 文件全净（全仓 486 错为 HEAD 存量，stash 前后数量一致实锤）。
- 部署：仅服务端重启（fastapi+celery-worker）；无 SQL/dist/新任务。部署后 E2E 验证点：挑库内有模块+未命中文本的 SG 单跑 sync_single_record → module_id 保留 + meta.moduleGuard.kept=true + 日志"模块守卫拦截未命中覆写"；00012148 复测群推送应命中 POS 路由。

## [2026-12-15] FIX | Agent 整包日志解压按后缀分派导致 7z 包报 File is not a zip file（魔数嗅探修复）

- 现象（INC00002401294，阿里云 taskId 2082387867249664，execution 2082424142937088）：工单 AI 分析失败 `AI_WORKER_EXECUTION_ERROR: File is not a zip file`。只读探查：日志拉取记录 2082328719895552 的包为真实 7z（CDN 魔数 `37 7a bc af 27 1c` 实锤、Content-Length 与服务器一致），`commandResultUrl` 后缀 .7z、text 为空走整包分析模式，Agent 下载后解压即报错。该单同日更早失败为 git 凭据/仓库根问题（独立事项），17:08 这次已过 git 环节、卡在解压。
- 根因：client_new `_extract_archive_sync` 纯按文件后缀分派解压器，而整包日志落盘固定命名 `source_logs.zip`（工作区路径与 log_cache 缓存路径两处硬编码）——真实格式是 7z 也被强制走 `zipfile.ZipFile`，`.zip` 分支无兜底直接抛错。服务端 `ticket_log_archive_util.py` 本身已支持 7z（py7zr+系统 7z），问题只在 Agent 侧。
- 改法（方案A，魔数嗅探）：①新增 `_detect_archive_kind`：读文件头 8 字节识别 zip(PK)/7z/rar/gz/bz2/xz，tar 无魔数单独校验偏移 257 的 ustar；②`_extract_archive_sync` 改魔数优先分派（rar 直走系统 7z、gz 先判 tar.gz 再退单文件），魔数未识别退回按后缀旧行为；③zip 分支保留 7z 兜底（zipfile 失败转 py7zr→系统 7z），防魔数边界误判；④`_download_archive_sync` 按 URL 后缀校正落盘扩展名（纯排查便利，解压不依赖后缀）。缓存 key 基于 URL/路径+大小+mtime，不受改名影响。
- 验证：py_compile 通过；三场景脚本（server/scripts/verify_agent_archive_magic_detect.py，client_new 目录下运行）全过——7z 命名 .zip 按魔数识别并解压成功、真实 zip 不受影响、.7z 后缀路径回归正常。
- 教训：①「落盘统一命名 + 按后缀分派」组合在来源格式不可控时必然踩坑，解压器分派应以文件内容（魔数）为准、后缀仅作提示；②py7zr `getnames()` 含目录条目，断言解压结果要按 `is_file()` 过滤（既有行为，非本次引入）。
- 部署欠账：Agent 重打包（179 机器 client_new）；部署后对 INC00002401294 重新发起分析即可（CDN 包长期可下载）。

## [2026-12-15] FIX | AI聚合配置保存报 ChunkedIteratorResult await 崩溃（异步化3a漏改链路补齐）

- 现象：AI聚合配置页保存报 `object ChunkedIteratorResult can't be used in 'await' expression`，保存失败。
- 根因：9-29 异步化阶段3a（ec2a9b6f）把 `config_dao`/`config_service` 全链路异步化，但 `ai_config_controller`/`ai_config_service` 不在改动清单里漏网——controller 仍注入同步 Session（`Depends(get_db)`），保存后刷新缓存 `await init_cache_sys_config_services(同步Session)` 内部走异步版 `get_config_list` → `await db.execute()`，同步 Session 的 execute 返回 ChunkedIteratorResult 被 await 即崩。6-05 建链时 DAO 还是同步版所以当时正常。
- 隐藏第二坑（同次修复）：`_upsert_config` 调异步版 `edit_config_dao` 漏 `await`，协程从未执行——期间对已存在配置键的更新实际从未落库（新增键可落但被报错触发的 rollback 回滚），即"看似只报错、实际也没保存成功"。
- 改法：controller 两个端点注入改 `AsyncSession = Depends(async_get_db)`；service 全方法异步化（summary/update/_upsert/读辅助改 `get_config_detail_by_key` 异步版），`edit_config_dao` 补 `await`，commit/rollback 补 await；顺带修复 summary 接口同步 DAO 阻塞事件循环问题。
- 排查手法：报错文案全库 grep 定位到 log_annotation 的历史同款崩溃注释（module_hrm 域先例），再沿 init_cache 调用链反查各调用方 Session 类型，发现仅 ai_config 链路传同步 Session；`git log -S "async def get_config_list"` 锁定引入提交。
- 教训：异步化批量改造以「DAO 文件清单」为界容易漏掉旁路调用链（同一 DAO 的消费方散布在未列入清单的文件）；改 DAO 同步→异步后应全库 grep 该 DAO 方法名核对每个调用方的会话类型与 await，`Session` 类型注解的 async 接口是漏改的显性信号。
- 验证：ruff 通过；sqlite 内存库 E2E（summary 9行/新键保存/已存在键更新落库/回读核对值与操作人）全过；两模块 import 冒烟通过。AiConfigService 仅 controller 一个消费方，无其他调用方受影响。
- 部署欠账：服务端重启（无 SQL、无 dist）。

## [2026-12-14] FIX | 相似工单骤减根因=Qdrant 孤儿死点挤占检索窗口（清理+超额取+删除联动三收口）

- 现象（INC00002411323）：阿里云相似工单 1 条，prod 相同工单相似结果很多。只读实测：本单向量查 Qdrant top10 中 rank2/3/4/6 全是已不存在工单的残留点（score 0.83~0.87，恰为 12-09/12-12 同族 Bamboo 7E 日結點算单）——`search_qdrant_by_vector` 只取 top limit+1=6，死点挤占前排后回查 ticket 表装配被静默丢弃，窗口内只剩 1 条真单。
- 根因链：①12-13 prod→阿里云迁移整表替换 ticket 表，迁移前阿里云自建 2383 个工单（11-30~12-13 已向量化）被抹掉但向量残留（embedding_record 2383 行孤儿 + Qdrant 2381 死点，迁移时未迁向量、旧点一直没清）；②`delete_ticket` 只软删（del_flag=2）不清理向量，孤儿无生产者收敛路径；③每日兜底重建只补缺失/过期、不删孤儿 → 孤儿永不自愈。prod 无整表替换故向量与存活单一致，同族历史单全在。
- 三层修复（提交 e762da2c）：
  - **A 一次性清理**（脚本 server/scripts/tmp_cleanup_orphan_embeddings.py，阿里云已执行）：备份孤儿行 3891 行到 /tmp/orphan_embedding_backup_20261214_185818.json → 先删 Qdrant 死点 2383（先点后行，失败即终止不删行，防行先删死点失去定位依据）→ 删本地行 3891。复核：孤儿 0、Qdrant 10376→7999 点 ≈ 有效工单 8003。端到端复测本单前排 6 名全真单，5 条真相似回归。
  - **B 搜索加固**（ticket_embedding_service）：`search_tickets_by_vector` 同步/异步 Qdrant 分支改超额取 `limit×QDRANT_SEARCH_OVERSAMPLE_FACTOR(5)`（上限 500），装配层按 ticket 存活过滤后截断；装配层新增候选含死单 WARNING 日志（missingTicketIds 前 20）便于发现窗口污染。本地扫描路径本身按需全量打分不受影响。
  - **C 根因联动**：①`delete_ticket` service 在软删+事件同一事务内删本地向量行（delete_embedding_records_by_object_id），commit 后按当前配置 provider=qdrant 时调 `delete_ticket_from_qdrant_async` 删 Qdrant 点（失败仅告警不回滚工单删除，孤儿清扫兜底）；②`cleanup_orphan_ticket_embeddings` 同步/异步两变体（count/list_orphan + 批量删点 delete_qdrant_points_by_ids 500/批 + 删本地行，max_batches=20 防失控），接入 rebuild_ticket_embeddings 两变体尾部，重建结果带 orphanCleanup 摘要；DAO 新增孤儿识别（outerjoin ticket 反查）与批量删除方法。
- 测试：test_ticket_embedding_service 新增 11 例（超额取同步/异步、单点删 404 跳过、批量删点分块、清扫先点后行/删点失败终止不删行/无孤儿零操作/max_batches 上限/异步语义对齐）58 passed；全量 ticket 1389 passed（feishu dispatch 1 失败为存量，stash 对照同败）；ruff 清零。
- 教训：①向量类派生数据没有自己的生命周期管理（不随源删除、不随重建清扫）时，整表替换/清理迁移必然产生不可见孤儿——迁移方案要显式覆盖"派生索引怎么跟着变"；②top-K 窗口检索对集合纯净度零容忍，外部向量库结果必须超额取+回源过滤，不能信任库内数据与业务表一致；③先删可重定位的下游（Qdrant 点按 DB 行定位）再删定位依据（DB 行），失败终止优于部分成功。
- 部署：服务端重启生效（B/C 是代码改动；A 清理已直接生效，重启只为让加固+清扫上线）；下次兜底重建任务执行时 orphanCleanup 步骤自动核账。

## [2026-12-14] OPS | 阿里云模块「价签 ESL」改名「店务 - 价签 ESL」（字典+存量+配置三处闭环）

- 背景：bitable 源表「系统模块」列选项与 SN/SG 回写目标表选项均由外部同步改为新名「店务 - 价签 ESL」，平台侧字典/存量数据/同步配置需对齐（用户拍板三口径：源表会改名、回写目标表会改名、NULL 存量单挂 ID）。
- 现状摸底（全库只读清点）：hrm_module 11 行（一项目一行，module_code=price_tag_esl）；ticket 281 条旧名（243 条 module_id=NULL 为 12-01 字典回填前存量，38 条已挂 ID）；ticket_statistics_daily 1241 条快照；automation 配置含旧名仅 3 处（moduleMappings[4].moduleName 已是新名、snowPull/sgPull 回写 valueMap 各 1 旧键）；fieldRules/AI moduleOptions/相似案例/向量 metadata/问题实例/周期快照均零引用；ticket.extra_data 里 243 处 `"系统模块": "价签 ESL"` 是外部源数据快照不刷。
- 执行（脚本 server/scripts/rename_esl_module_aliyun_20261214.py，预演断言→备份 /tmp/esl_rename_backup_20261214.json→单事务→验证）：①hrm_module 11 行改名（ID/code 不动，引用方稳定）；②ticket 刷名 281 行；③按 project_id 挂 ID 240 行（3 条 project_id 为 NULL 的单保持 NULL 属预期）；④统计快照刷名 1241 行（module_id 保持原值不动统计口径）；⑤配置 JSON：SN/SG valueMap 旧内部值改指新选项文本+新增恒等键（旧键保留兼容），moduleMappings[4].keywords 补旧值「价签 ESL」过渡兜底（防源表改名落地前旧值断链，命中映射按 moduleCode 解析落新字典名）。零代码改动、无需重启服务（automation 配置实时读库）。
- 验证：字典新名 11 行/残留旧名 0/挂 ID 后 278 条分布在 8 个字典 ID 上/valueMap 回读 2 处就绪/keywords 兜底在位/新值精确匹配样例命中。
- 教训：①改名前先全库扫 COLUMN_NAME LIKE '%module%' 的快照列 + 配置 JSON 递归找路径分布，把"源数据快照"（extra_data）与"平台快照"（statistics）分开处置，前者保留原貌；②映射目标名先行（12-14 白天配置更新已写新名）反而提示了改名意图，摸底阶段别假设配置一定滞后；③keywords 精确匹配（lower 全等）是断链高危点——字典改名后源表旧值落空会重新堆积 moduleName-only，补旧值兜底是廉价保险。
- 遗留：①外部源表/回写目标表改名由表维护者执行，落地后新单走新值精确匹配；②3 条 project_id=NULL 单无字典归属保持 NULL（INC00001814637 等）；③模块下拉等前端展示走字典表自动出新名，无需发版。

## [2026-12-14] FIX | 人员规则条件字段注入库内定案模块（SN 每轮同步兜底复写回退人员）

- 现象（INC00002409715 只读定案）：SN 单 12:50 建单时模块为空 → 「其余」兜底规则写 Andrew Wong(10)；50 秒后 AI 分类补 POS-客户端（conf=0.8 达闸门合规）→ replay 命中「非港澳POS工单」成功写熊杰(3)（12:51 群推送日志实锤，非"被库内现值保护挡住"——初判勘误）；**13:00 第二轮同步又把人复写回 Andrew**，且 SN 每 10 分钟一轮会持续回退。
- 根因：模块的「字典命中>AI 回填>透传」优先级只管**写模块字段**，产物（定案模块）没有喂给**人员规则条件求值**——主链每轮规则评估时 `module_name` 来自本轮载荷/识别值/快照（SN 拉取均拿不到），`_build_assignment_condition_fields` 不从 `existing_ticket` 注入库内定案模块 → `contains(module_name,"POS")` 永不命中 → 兜底每轮复写。模块链定了案、人员链看不到，两层脱节。
- 修复（`ticket_sync_automation_service.py`）：①`_build_assignment_condition_fields` 在识别值/快照均无模块时从 `existing_ticket` 注入库内定案 module_name/module_id/module_code（识别值优先不覆盖，与模块链优先级同构；新建场景无存量行为不变；库内名称/ID 任一有值即视为定案；SG 透传文本场景库内也是透传文本，行为与旧版一致）；②ticketFieldRules 调用点同步传 `existing_ticket`（此前漏传，internal_* 人员键对归属规则也不生效，同类缺口一并补齐）。replay 链路自取 ticket 模块无需改。
- 效果：部署后 SN 存量错配单**下一轮同步自愈**（条件恢复命中专属规则），无需补数脚本；「其余」只在模块确实从未定案时生效。
- 测试：test_ticket_assignments 新增 6 例（更新注入/新建不注入/识别值优先/SG 透传不回退/仅 ID 无名称/库内全空不注入）；顺手修存量欠账 test_ticket_field_rules 桩缺 `extra_data`（12-13 sourceSystem 注入起 builder 必读该键，干净 HEAD 同败实锤）。相关 158 passed；全量 1943 passed（feishu_event_dispatch_engine 1 失败为存量，stash 对照同败与本次无关）；ruff 清零。
- 教训：①中间态证据（群推送人员日志）推翻"被保护挡住"的推断——最终态+留痕只能看到"谁写的"，两时点人员对比才能定位"谁改回的"；②上游定案产物要显式喂给下游条件求值，"字段写对了"不等于"条件能看到"。
- 部署：服务端重启（阿里云+prod）；与 facc9cc5（AI 置信度闸门+identify 守卫）同批上线收口两处模块优先级缺口。

## [2026-12-14] FEAT | SN/SG 回写拿到飞书链接后话题内补发链接回帖（幂等）

- 背景：SCTASK000000677198 飞书话题中链接为空只读定案——延后后处理链路里群推送（finalize_publish_state）先于 bitable 回写执行，SN 拉取单无 external_field_mapping.bitableRecordUrl（bitable_pull 专属），首轮推送时 feishuRecordUrl 必为空（即使现查飞书也无解，记录尚未创建）；且回写成功后留痕因未 commit 被会话回滚（与位表重复建行同根因），链接补查成功但没存住。
- 修复（writeback_service 两处）：①新增 `_send_feishu_link_reply_async`——回写拿到 recordUrl 且非 dryRun 后，读群推送锚点（同步 DAO，协程内 db 是同步 Session）逐群话题内补一条纯文本回帖（工单号+链接），复用群推送凭证解析与异步话题回帖接口；幂等用 extra_data.snow_bitable_writeback.feishuLinkReplied 标记，先占坑落库再发送（发送失败仅告警不回滚标记，下轮 no_diff 短路仍会走到补帖重试）。②`_attach_ticket_audit` 重建留痕段时保留 feishuLinkReplied 旧值（否则每轮回写覆写丢标记）并回写 ticket.extra_data 内存对象（同轮内补帖读最新留痕）。补帖整体失败不影响回写主链路；无锚点（未发过群推送）静默跳过，不触发补发工单信息。
- 拍板口径：补一条消息而非修改已发消息——本链路推送是纯文本，飞书 PATCH 更新仅支持 interactive 卡片；补帖时间线自然、有留痕可审计。
- 测试：writeback 56 passed（新增 4：逐锚点发送+标记落库/已补发跳过/无链接或演练跳过/发送失败标记已占坑）；群推送回归 36 passed；ruff 清零。
- 部署：与位表重复建行修复同一批（服务端重启）；存量三单（SCTASK677198/677190/INC00002408818）留痕回滚待补数，补数后链接即随下轮推送/回帖自然带出。

## [2026-12-14] FIX | SN 回写位表重复建行三层收口（反查失败降级新增+留痕回滚+新增守卫缺失）

- 现象：阿里云位表 2026-12-13/14 出现同工单多行（INC00002358830×2、INC00002407628×3 等 6 张）；INC00002358830 时间线=11:01 反查网络错（空描述）→新增 reczz28lH0F4fsDE，11:10 反查 400 →新增 reczz28lH9etSgtR。量化：两天反查失败 27 次（12-13 十次/12-14 十七次；形态一 9 次空描述网络抖动、形态二 400 Bad Request filter 公式偶发拒）、新增 21 次/更新仅 4 次、"反查落空退回缓存"日志 0 次命中。
- 根因三层：①`_search_record_id_async` except 返回空串，上层无法区分"接口失败"与"真查不到"，失败照走 createWhenMissing 新增；②`_attach_ticket_audit` 只 update 不 commit，Celery 延后处理会话 close 时未提交事务回滚，recordId 缓存从未落库→缓存兜底失效（与 SCTASK677198 话题链接空同根因）；③同一单多轮同步各带新快照哈希，dispatch 去重不拦，每轮都触发回写、每次反查失败都建行。
- 修复（三处全在 writeback_service）：①反查失败语义重构——`_search_record_id_async` 异常改为向上抛（返回空串仅=真查不到），`_locate_record_async` 捕获后间断重试（1s/3s 退避共三次），仍失败返回 `lookup_failed_no_create` 上层跳过本轮绝不新增；反查超时单独放宽 60s（LOOKUP_TIMEOUT_SEC，默认链路 30s 不动）；②留痕后立即 `db.commit()`（异常 rollback 清场）激活缓存兜底与守卫；③新增前 `_check_recent_create_guard` 二次确认——10 分钟窗口（RECENT_CREATE_GUARD_WINDOW_SEC）内已有 created=true 留痕拒绝再建（`recent_create_guard_hit`），超窗放行（表格行可能被人工删除需重建）。
- 测试：writeback 52 passed（原 39+新 13：重试跳过/二次恢复/真查不到不重试/端到端拦新增/守卫四分支/留痕 commit+rollback）；SN 链路回归 110 passed；ruff 清零。
- 教训：新增是不可逆写操作，查询失败的代价应是"本轮不写"而不是"写错方式"；类级瞬时状态标记传递失败语义在并发下不安全，改用异常契约更干净；留痕类"顺手写"必须跟 commit，否则在长事务会话里等于没写。
- 部署：服务端重启（无 SQL 无新任务）；位表存量 6 张重复行待人工删（可按工单号反查命中数>1 找出）。

## [2026-12-14] REFACTOR | SG 工单附件链路重构（全类型附件两阶段处理+查看端点+回写附件列）

- 背景：用户验证发现 SG 带图工单（实锤一张三图单）附件一张都没落库——每轮拉取日志"提取图片成功"紧随"附件无法上传飞书（feishuAuth 凭证未配置）"。根因是 `_resolve_ticket_attachments` 把同步配置总字典直传 `resolve_feishu_auth`，该方法只读平铺键（appId/feishuAppId/authAppId），而库内凭证存于 `feishuAuth` 嵌套段——全库其他十余处调用方都有 `{**feishu_auth, **config}` 平铺惯例，唯独 SG 这处漏了。附件丢弃仅 WARNING 不进 failures，全程无感。
- 次生缺陷：①旧链路只解析正文内嵌 `<img>`，OTRS 详情页附件区（`AttachmentData Hidden` 块，xlsx/log/word 真附件）完全未解析；②附件解析发生在快照 skip 判定之前，凭证修复后本会每轮重复下载+上传；③`sg_otrs_attachments` 无任何查看消费方（设计文档声称"复用评论媒体换链"实际没接线）。
- 重构方案：附件两阶段——详情阶段只采元信息（两源合并 `(articleId, fileId)` 去重）并纳入快照哈希签名，确认入库后才 finalize（下载字节+传飞书）；存储键 `otrsImages`→`attachments`；凭证修复按平铺惯例。查看链路新增流式端点 `GET /ticket/{id}/sg-attachments/{index}`（mediaKey 走 im 文件回源流式代理——im 文件无临时链接不能 302；url 形态 302），前端附件区 SG 分组特判渲染。
- 回写扩展：valueType 新增 `attachment`——读 SG 附件 → 现值 token 按文件名复用（幂等）→ 新文件现取现传 `upload_bitable_attachment` → 现值+新 token 合并整列写（飞书附件列 PUT 是覆盖语义，带全现值才实现追加）；`_bitable_value_equal` 补 token 集合比较（写形态 `[{"file_token"}]` vs 读形态 `[{"file_token","name",...}]` 结构不同，标量归一恒不等会破坏幂等防环）。关键认知：im 文件 mediaKey ≠ bitable 附件 file_token，必须现取字节重传。
- 存量补数机制：附件签名入哈希后存量单哈希必变，首轮拉取自动重入库补附件（无需手工 forceSync）；已关闭单不在拉取范围无法补。
- 教训：①外部服务凭证传参要用全库统一惯例（平铺合并），"直接透传总配置"看似省事实则依赖方法内部键形态假设；②设计文档声称的能力（"详情页可换链查看"）与实现是否接线要核对消费方存在性；③附件类每轮可变资源要么纳入哈希触发补数、要么确认入库后再处理，不能在 skip 判定前做有副作用的工作。
- 测试：新增 test_ticket_sg_attachment_chain.py 23 例（元信息签名/哈希纳入/两源合并/Zoom 块解析/收集分组/回写转换幂等/token 相等/Disposition 提取），回归 SN 回写 42+owner 2+job 契约+场景 21 全过；ruff 全过。
- 文档：wiki/features/ticket-sg-otrs-pull-design.md 第 6 节重写；ticket-sync-automation.md 6.9 节附件/回写口径更新；job_tasks.md SG 小节参数表+存量补附件指引；history.md 一句话条目。
- 待办：部署（服务端重启+dist 重建）后由用户跑存量补附件任务一轮。

## [2026-12-14] FIX | 重放规则复写邮箱不落盘致 SN 回写位表人员错配（含存量 6 单修复与飞书话题 230002 定案）

- 现象：SCTASK000000677021 系统内一线/负责人=熊杰，位表 (IT) L1 PIC / 1.5 当前负责人=Andrew Wong；同批另 5 单（SCTASK000000673400、INC00002368636、INC00002402577、INC00002396232、INC00002396447）同款错配；该单飞书话题未发出。
- 根因（人员错配）：`replay_assignment_after_module_fill`（补模块后重放）旧版只复写三槽位姓名，规则解析出的邮箱只进审计返回不写 `external_field_mapping` 快照；SN 回写人员转换 `_convert_user_async` 邮箱优先（emailField=firstLineAssigneeEmail）→ 读到 SN 拉取旧快照 andrew.wong → 位表写错人。主链路 `appliedEmails` 落点正确（ticket_sync_service），仅 replay 链路漏。
- 根因（话题未发）：推送链路本身正常触发且路由命中（P3+POS→oc_15203ab...），飞书 API 返回 230002 "Bot/User can NOT be out of the chat"——机器人不在路由配置的群里；发送 0 成功→未标记去重→分派通知/AI 回帖因无话题锚点跳过（no_anchor_and_create_disabled）。属环境配置（机器人加群），非代码问题。
- 修复（98c8d039）：①replay 三槽位循环里规则邮箱先于"同名同人跳过"收集（姓名/邮箱同轮解析必须同步落盘）；②新增 emails-and-not-changed 分支：姓名无变化也补落邮箱快照；③复写落库时邮箱并入 efm（与主链路 appliedEmails 同落点）。3 个新单测覆盖（落盘/只补邮箱/保留其他键），163 测试过。
- 存量修复（server/scripts/tmp_fix_efm_email_mismatch_20261214.py）：探查口径=三槽位有系统用户但 efm 邮箱缺失/与 sys_user 不一致；重放（replay）+回写（writeback_for_ticket）两步；7 单全部命中重放，回写 3 更新+3 新增+1 无差异；位表重复行 3 条（旧 Andrew Wong 行，反查瞬时报错走了新建）已删；终验 6 单 L1/负责人全对上（用户追认 396232/396447 按当前规则口径维持熊杰）。
- 坑：①replay 的 `config=None` 直接 return None 不现读配置（线上调用方都显式传 config，脚本首次跑 6 单全 skip 是这个原因）；②演练模式对 TicketDao.update_ticket_sync 打桩挡不住 ORM 属性脏检查——replay 内部改 ORM 对象后 db.commit() 照样落库，"演练只读"必须连 commit 一起拦截（本次 396232 槽位被演练改写，用户追认维持）；③SN 回写反查接口瞬时网络错（error 文本 URL 后为空）→ 按"找不到"新建 → 位表重复行，重放类脚本跑完必须查重；④群推送 sendMode=feishu_app 时机器人必须在每个路由 chatIds 的群里，230002 错误不重试且静默（发送完成日志 0 成功）。
- 部署：已部署阿里云（单文件覆盖 ticket_sync_field_mapping_service.py + fastapi/celery-worker/celery-beat 三进程重启），存量修复脚本与位表清理已执行完，无部署欠账。
- 待办：用户把机器人（cli_aa91fb192238dcc7）加进 P3+POS 路由群 oc_15203ab07d26c830240fdb9caa8de501（以及同款路由群核对），加群后下轮 SN 同步自动重发话题（group_push_sent_once=false 未锁）。

## [2026-12-14] FIX | feishuRecordUrl 对 SN/SG 单误返回外部链接（取值优先级设计错误）

- 现象：SN 单（SCTASK000000677021）模板 `${feishuRecordUrl}` 输出的是 SN 链接而非飞书链接。
- 根因：`extract_feishu_record_url` 三级优先级中的第 2 级 `external_sync.source.recordUrl` 语义实为"来源系统记录链接"——SN 拉取（ticket_service_now_pull_service:893）/SG 拉取（ticket_sg_pull_service:599）在该键写的是各自外部 ticket_url，仅 bitable 拉取（ticket_bitable_pull_service:537）恰好是飞书链接；设计时误把该键当 bitable 快照专用，SN 单第 1 级不命中（bitableRecordUrl 仅 bitable 拉取写）→ 第 2 级错误短路返回 SN 链接。
- 修法（方案 A+加固，用户拍板）：①删除第 2 级，只认两处飞书专用留痕（external_field_mapping.bitableRecordUrl / snow_bitable_writeback.recordUrl）；②飞书域名白名单（.feishu.cn/.larksuite.com，urlsplit 取 hostname 后缀匹配）——两处留痕构造上必是飞书域，校验纯防未来其他链路误写，防御性。
- 口径变化：SN/SG 单只有回写多维表格成功留痕后 feishuRecordUrl 才有值，否则空串+日志（回归"取不到日志提示不报错"原口径）；bitable 拉取单不受影响（其两键同值，优先级 1 覆盖）。
- 测试：工具 6→8 例（source_record_url_not_used/non_feishu_host_rejected/larksuite_host_accepted 新增、原 external_sync_source_fallback 删除）；分派通知测试桩链接改 example.feishu.cn（原 feishu.example 被白名单拒认后暴露断言失效——白名单生效的间接验证）；99 passed。
- 文档/提示同步：zh/en 语言包 varFeishuRecordUrlExample 两处（补"SN/SG 单须回写过才有值"）、ticket_notification.md 两处变量表、ticket-sync-automation.md ①.5 行。
- 部署欠账：服务端重启 + Web 重建 dist（与同日通知改动一并部署；用户要求部署前须其确认，勿自动部署）。

## [2026-12-14] OPS | 阿里云日志搜索启用 ripgrep（EXTRA_PATH_DIRS 机制）

- 现象：日志关键字搜索报"扫描量超过保护阈值"，日志显示 `tool=python，reason=rg_not_found`——代码本就优先 rg（`shutil.which("rg")`），但阿里云 Debian 13 服务器未装 ripgrep，一直走 Python 降级搜索被 `maxPythonSearchBytes`（256MB）拦截。
- 环境墙：fastapi/celery 以 **root** 运行（supervisor 托管），PATH 是 systemd 默认 6 个系统目录且全 root 只读；xj 的 sudo 仅免密 `supervisorctl`（/etc/sudoers.d 单条授权），apt 装 ripgrep 与写 /usr/local/bin 均需 root 密码，非交互 SSH 无法输入。
- 改法：①服务器下载 rg 14.1.1 musl 静态版放 `/home/xj/bin/rg`（github releases 直下，免依赖免 root，不随应用包重部署丢失）；②`server/config/env.py` 的 `parse_cli_args` 末尾新增通用 `EXTRA_PATH_DIRS` 环境变量支持：按 `os.pathsep` 拆分、前置注入进程 PATH（附加目录优先+去重），fastapi 与 celery 共用该入口统一生效；③服务器 `.env.dev` 配 `EXTRA_PATH_DIRS=/home/xj/bin`。
- 验证：本地 uv 模拟注入逻辑 PASS（附加目录前置+Linux 冒号分隔）；服务器以 root systemd 默认 PATH 模拟 `parse_cli_args` 后 `shutil.which('rg')` 命中 `/home/xj/bin/rg` PASS；`sudo supervisorctl restart` 三进程重启成功，celery 正常消费任务、fastapi startup complete；重启前查 `ticket_ai_analysis_task` 无 running、近 2h 0 条、`ticket_log_pull_record` 无 running。
- 坑：①`ssh -tt` 在无 stdin 通道下 sudo 仍失败且会挂死等待密码输入（180s 超时），非交互 sudo 密码不可行，只能走 NOPASSWD 白名单内命令；②fastapi.err.log 里的 bs4 ImportError 是 12-11 旧日志（stat mtime 实锤），与本次无关勿误判；③ruff B019×6 为 HEAD 基线存量，新增 13 行无新告警。
- 部署状态：已部署（env.py scp+md5 校验一致 `.env.dev` 已配+已重启），rg 生效待下一次真实搜索日志确认 `tool=rg`；本地改动（env.py+文档）待提交。
- 备份：服务器 `/home/xj/qtr/api/config/env.py.bak.20261214021936`、`.env.dev.bak.*`。

## [2026-12-14] IMPL | 工单 AI 分析弹窗与协同 tab 配置区简化（版本+分析日志外显，技术配置收高级折叠）

- 需求：发起 AI 分析弹窗 9+ 个技术字段全部平铺让用户觉得复杂；AI 分析 tab「AI 配置」栏整段提示文字挤压左侧表单。方案评估定案：收起≠清空不传，默认值照常填入表单照常提交，收起只是视觉折叠。
- 弹窗改法（TicketDetailWithList.vue）：①版本/分析日志两项外显置顶；②Agent/Provider/模型/执行器/强制刷新/MCP/结果回帖/日志模式/日志时间/额外说明/追加提示词/提示词层预览全部收进 `ai-advanced-collapse`（el-collapse，默认收起）；③收起时标题旁灰色小字摘要展示 Provider/Agent/MCP/执行器当前生效值（`aiAdvancedSummary` computed）；④Provider 与 Agent 均为空时 `openAiAnalysisDialog` 自动展开高级区（防御冷启动环境无默认值无感知提交）。Setting 图标补 import。
- 协同 tab 改法（TicketDetailCollabTab.vue）：①ai-config-hint 整段文字改 HelpTip 小问号（原 `.ai-config-hint` 类删除）；②默认外显版本+分析日志（新增 el-select，加载 listTicketLogPulls status=success 前 100 条，默认选中最新一条）；③Agent/Provider/模型/追加提示词/MCP 收进 `ai-config-advanced` 折叠；④表单新增 logPullRecordId 字段，resetMessageForm 时取 `messageLogPullOptions[0]?.id`，submitMessage 经 `...messageForm` 展开透传；⑤reloadDetailVersionsAndResetMessageForm 改 Promise.all 并行加载版本+日志选项。
- 后端契约补字段（关键坑）：TicketMessageCreateModel **原本没有** log_pull_record_id——评估时说"后端契约已支持"对协同链路不准确，Pydantic 不声明字段会静默丢弃（历史踩坑：分支智能匹配 requestType=13 同款问题）。补 ticket_vo.py 模型字段 + ticket_service.py 同步/异步两处追问 ai_request 透传 logPullRecordId（两处结构相同用 replace_all）。AI 分析请求模型 TicketAiAnalysisRequestModel 早已支持该字段，消费链路零改动。
- i18n：zh/en ticketMain.js 补 collab 域 4 键（aiConfigAdvancedHint/advancedSettings/analysisLog/latestLogPlaceholder）+ aiAnalysis 域 7 键（advancedSettings/summaryProvider/summaryAgent/summaryExecutor/summaryMcp/summaryNotSet/summaryAuto）+ aiConfigHint 原句扩充默认值口径；check_i18n_compile（18272 条 0 失败）+ check_i18n_keys（0 死键 0 en 缺失）双通过。
- 验证：npm run build:prod 构建通过；ruff check 两改动文件通过；Python 实测 TicketMessageCreateModel camelCase 别名解析（logPullRecordId→log_pull_record_id）OK。收起态提交与展开态 payload 完全一致（表单值在 resetAiAnalysisDialog 时已填好，折叠纯 v-show 层面）。
- 已知口径差异（不改）：日志模式前端默认 hybrid、后端系统配置默认 digest——前端照常透传自己的默认值故无影响；协同 tab MCP 三态（undefined=沿用上轮）与弹窗二态（布尔）口径不同，未混淆。
- 部署欠账：服务端重启（消息模型补字段）+ Web 重建 dist。

- 需求：①通知模板此前只有外部链接（ticket_url）与平台链接（platformTicketUrl），缺"飞书链接"（多维表格记录链接）；②分派通知默认角色行拼"角色名：昵称<at标签>"，飞书渲染 at 自带姓名显示成"张三@张三"重复，且模板占位符只有 {mentions} 全员连拼无法按角色排版。
- 取值链路（util 层单点）：`TicketWebLinkUtil.extract_feishu_record_url(ticket)` 三处留痕按优先级取值（external_field_mapping.bitableRecordUrl → external_sync.source.recordUrl → snow_bitable_writeback.recordUrl），只认 http/https 完整链接（recordId 拼不成链接不伪造，复用 _normalize_bitable_record_url 口径），取不到 info 日志返回空串不报错。
- SN 回写留痕：主链路成功分支（更新/新增）调 `_resolve_record_shared_url_async`（复用 `_batch_get_bitable_record_shared_urls_async` 单条批量查 shared_url）写入 summary.recordUrl；`_attach_ticket_audit` 落库 recordUrl（本次空值保留旧值防抖动丢链接）；查询失败 warning 不影响回写。存量单无留痕 → 走日志提示（用户拍板口径）。
- 三场景注入：群推送 `_build_group_ticket_variables` 加 feishu_record_url/feishuRecordUrl 双键（取一次复用防日志重复，空串不填"-"）；催办行 4 个 local 收集器 + 2 个 bitable 收集器行 payload 加 feishuRecordUrl（bitable 行直接透出自带 record_url/shared_url），`_build_rows_markdown_with_template` 加 feishuRecordUrl/feishuRecordLink 四键（空串不渲染，与 platformDetailUrl 同口径）；分派通知 replace 链加 {feishuRecordUrl}。
- 分派通知去昵称：默认角色行改"角色名：{at_tag}"，open_id 查不到退化昵称兜底 + warning 日志；新增三角色独立占位符 {currentAssigneeMention}/{firstLineMention}/{internalOwnerMention}（role_mention_map 收集，查不到为空串）；{mentions} 语义不变；模板尾部自动补 at 守卫不变。
- 前端/i18n：assignment.templatePlaceholder 与 groupPush 变量表/placeholder 加 feishuRecordUrl 与三 mention 占位符（zh/en 双侧），ticketSyncPanels 催办行 placeholder 加 feishuRecordUrl/feishuRecordLink；TabInboundFlow.vue 群推送变量表加 feishuRecordUrl 行。
- 文档：ticket_notification.md 两处变量表、ticket-sync-automation.md ①.5 通知模板行、updates/history.md 一句话摘要。
- 部署欠账：服务端重启 + Web 重建 dist；无 SQL 无新任务。

## [2026-12-14] IMPL | 人员池"统一选人"开关（sharedSelection）+ 同步配置页两处平铺文案改 HelpTip

- 需求：池三槽位默认各自独立随机选人，用户要可选"三槽位统一一个人"；同时保持现逻辑可用。
- 后端：`_normalize_assignment_person_pool` 新增 `sharedSelection` 布尔键（缺省 false，与 enabled 同口径 bool 强转）；`resolve_ticket_assignment` 槽位循环加统一选人——首个真实池选的槽位为"首选槽位"，结果复用到其余池槽位（`roles` 输出结构不变，粘性/replay/通知下游零改动）；粘性优先于统一选人（粘住的槽位不算首选，其余槽位仍池选一次并共享）；审计新增 `sharedSelection/sharedSlots`（首选槽位不在 sharedSlots）。
- 前端：池槽位阈值行加"统一选人"checkbox（仅池形态渲染），useSyncConfig 回显/保存归一化/模式切换兜底/buildAssignmentSlotDefaults 四处同步补键；HelpTip 弹层含 poolHint+sharedSelectionHelp 双段；zh/en 语言包各补 2 键（18 条语言包编译 0 失败）。
- 文案违规修复（AGENTS.md:67 既有条款，近期实现违反）：facc9cc5 置信度闸门输入框下平铺说明、8c9b926c 池槽位 poolHint 平铺段，均改 HelpTip（后者挂阈值行尾），删 `.assignment-pool-hint` 样式。
- 测试：新增 TestPoolSharedSelection 5 例（共享复用/独立选人/粘性优先/静态槽位不参与/归一化保留键）+ 回归 137 过（field_rules 1 例失败为存量：facc9cc5 加 sourceSystem 时旧测试桩 SimpleNamespace 缺 extra_data，stash 对照干净 HEAD 同败）；ruff 零新增（config_service 15 个 E501 全存量）；build:prod 通过。
- 部署欠账：Web 重建 dist + 服务端重启（field_mapping/config_service 均有改动）；无 SQL 无新任务。

## [2026-12-14] FIX | SG 回写字段映射删除报 a(...) is not a function（provide/inject 漏键第三次）

- 现象：工单同步配置页 SG 拉取回写字段映射「删除」按钮点击报 `TypeError: a(...) is not a function at onClick (TabSourcePull.vue:2264)`；SN 同位置正常。
- 根因：SG 回写映射功能落第三处变更单元时只补了 SN 侧——`useSyncConfig.js` 定义/导出与 `TabSourcePull.vue` inject 解构均有 `addSgWritebackMapping`/`removeSgWritebackMapping`，但 `index.vue` 两处（`useSyncConfig(proxy)` 解构列表 + `provide('syncAutomationCtx')` 对象）都只有 SN 两键。inject 解构出 undefined，`@click="removeSgWritebackMapping(scope.$index)"` 抛 TypeError。与 12-10 SN 回写漏 provide（现象为静默无响应）同一根因，现象形态不同：直接调用绑定会抛错，需两种症状都联想到本坑。
- 修复：index.vue 解构与 provide 两处补 `addSgWritebackMapping`/`removeSgWritebackMapping` 四行。
- 自检：node 脚本正则比对 6 个页签 inject 键集合 ⊆ provide 键集合，213/186/184 键全过（脚本一次性使用即弃，未入库）。
- 教训：SN/SG 成对新增的功能极易只补一侧；三处变更单元（useSyncConfig 返回 → index.vue 解构+provide → 子页签 inject）必须作为整体核对。
- 验证：npm run build:prod 构建通过。
- 部署欠账：Web 重建 dist。

## [2026-12-13] FIX×2 + OPS | 回写批量缺字段双代码修复 + 配置重建（openId 键名 / MultiSelect 列 / valueMap 乱码 / SG 段补行）

- 现象（用户报告）：回写位表今日数据缺工单号/商家/优先级/上报时间/系统模块/L1负责人/1.5负责人/当前负责人。两轮只读取证（probe/probe2 脚本留存 server/scripts）拆出 4 根因+1 审计断链：库内工单源数据全部完好，缺失全在回写转换/写入环节。
- 根因①（代码）：`query_feishu_user_by_email_async` 返回驼峰 `{"openId":...}`（notify_service.py 历史契约），回写 `_convert_user_async` 读下划线 `open_id` → 永远空；姓名兜底查群成员缓存表 0 行 → 人员两列全跳过（当日 330 条 WARNING 实锤，且无"飞书用户查询失败"告警=接口正常返回纯读错键）。终验当时成功是验证脚本自带 batch_get_id 解析不走此链路。
- 根因②（代码+列类型）：(IT)商家 列实为 MultiSelect(type=4)，valueMap 映射成功的值以字符串写入 → 飞书 MultiSelectFieldConvFail **整条 POST 拒绝**（INC00002405394/2396393 连行没建成）；映射不命中的值字段跳过 → 行建成但商家空。
- 根因③（配置损坏）：SN 段商家/系统模块 valueMap 中文键 mojibake（'WE-æåº·'=UTF-8 被 latin-1 二次解码），工单值查不到映射 → 回退原值 → 不在位表新选项集（位表已升级 /PO、/Promo 后缀口径）→ 跳过。引入环节未定案（幂等脚本/页面保存/SQL 均可能），建议观察复发。
- 根因④（配置缺行）：SG 段仅 9 行映射，缺工单号/响应等级/上报时间/响应时间 4 行 → SG 新增单（00011995）工单号列空，且下轮反查必落空**重复建行**。
- 审计断链：成功回写 `_attach_ticket_audit` 撞 pymysql 1020（与 ai-worker-1020 长事务同根因）、失败路径 except 不留痕 → extra_data 留痕全空，位表实际有写入但看起来"什么都没干"。
- 代码修复（A1+A2）：①`_convert_user_async` open_id 读取改三键兜底（openId/open_id/user_id）；②新增 `_wrap_multiselect_if_needed`：字段元数据 type=4（MultiSelect，宽松兼容数字/字符串形态）时写入值包单元素列表，已是列表（人员结构）不二次包装，无元数据透传兼容存量灰度。修复插入点在 `_build_write_fields_async` 转换后统一包装。
- 配置重建（tmp_aliyun_writeback_config_fix.py，幂等，备份 /tmp/aliyun_sync_automation_backup_20261213_221312.json）：SN 段 13 行值刷新——商家 valueMap 21 键（覆盖工单侧全部 ≥12 次频值，含恒等映射防选项校验拦截）、系统模块 valueMap 87 键（位表选项集 12-13 实拉对齐：DDR→/PO、库调→/IBT 后缀、商品→Master Data、促销→Promo、礼券-VMS→礼券等）、状态 valueMap 6→16 键（补 dev_done→5.产研处理完毕/wait_release→5.-Pending/wait_dev→3.待产研处理/handle_one→1线处理/processing_two→2.1.5线处理/duplicated→Duplicated record 等，位表选项集实拉核对）；SG 段补 4 行+商家/模块 valueMap 同步（SG 状态保持 6 键——SG 单状态值域小）。
- 对齐验证：customer_priority 库内 {Level A/B/C/D,P4} vs 位表选项 {Level A-D,...} ✅；internal_priority {P1-P4} vs {Level B,P1-P4} ✅（P4 有 1 条历史脏值暂无映射缺口）。
- 测试：+7 例（人员三键兼容 3 例+姓名兜底跳过 1 例+MultiSelect 包装 4 层 4 例）39 passed；SN 链路回归 11 passed；ruff 清零。
- 遗留：①SG 段状态 6 键若 SG 单出现产研状态值仍会跳过（按需补）；②留痕 1020 未修（独立排查线已有方案）；③反查四变体中带前空格变体公式触发飞书 400 被吞退新增（影响小，观察）；④CSSVDR Dmall Support 等 SG 队列名位表无对应选项，按设计跳过留人工（模块回填闭环）；⑤代码未部署（服务端重启生效），配置已落库。

## [2026-12-13] FIX | SG 工单 AI 误判模块错入 POS 池 + 模块回填被同轮识别步刷回（双修复）

- 现象：阿里云 SG 工单 00012145/00012172（队列 CSSVDR Dmall Support，非 POS）被分配给 Mary Joy/CHRIS JAN 并置 handle_one，而工单模块名仍是原始队列文本——模块与人员明显不匹配。同批 8 张单 5 张同模式（AI 判 POS-客户端/促销/管理端/销售回传）。
- 链路还原（三写方演进叠加，非并行）：①08-07 起识别步 detect_fields 兜底写透传文本+identify 原子覆盖（当时 AI 分类不写模块，无冲突）；②11-30 AI 分类开始回填模块（1a25b1ed），覆盖保护只认"非透传文本"，SG 队列名恒等于透传文本故 AI 必覆盖，但没防 identify 翻回来；③12-03 replay 接入（aa303d53）使 AI 模块直接驱动人员池复写。组合结果：AI 填 POS-管理端（conf 0.78）→ replay 命中 POS 池改人员/状态 → 0.8 秒后 identify 步用透传文本把模块刷回——模块成果丢失、人员错位固化。
- 修复两件套（优先级模型：字典命中 > AI 回填(conf≥阈值) > 透传文本）：①AI 分类模块回填置信度闸门 `aiClassification.moduleConfidenceThreshold`（默认 0.8，0=不限制），低于阈值 moduleName 不回填、统计字段照常，留痕 `ai_classification.moduleSkippedByConfidence`；②识别步模块更新抽 `_apply_module_update_with_guard`：现值为字典命中（module_id 有值）或 AI 归类（classification_source='ai' 且有名，含扩展名快照）且本次 detected 非字典命中时跳过覆盖，detected 字典命中仍可覆盖 AI 值（映射纠错语义）。
- 坑：①默认阈值常量定义了却没兜底（config 未配置时 threshold=None 走"不限制"），测试抓住后补 `DEFAULT_MODULE_CONFIDENCE_THRESHOLD` 回退；②测试断言写库走 mock 时 next_extra_data 不回写 ticket 对象，留痕要从 update_data.args[2] 提取；③patch 路径按真实导入位置写（ticket_image_recognition_service 在 service/ai 不在 util）。
- 实现：AI 置信度闸门在 `_execute_classification` 回填段（347-375 行区）；守卫独立类方法直接单测（不做笨重端到端 mock）。前端 useSyncConfig.js 三处同步（默认结构 480/加载解析 1432/保存组装 2371）——provide/inject 漏键教训的"三处变更单元"再次验证；TabInboundFlow 摘要卡+设置弹窗数值控件（0~1 步进 0.05）。
- 验证：新测试 12/12（置信度 5 + 守卫 7）；回归 test_ticket_auto_classification_gate/test_ticket_sync_automation_reuse/test_ticket_assignments 51 passed；契约 test_job_doc_contracts+test_ticket_sync_mapping_boundary 89 passed；ruff 本次文件清零；i18n 编译 18218 条 0 失败；build:prod 成功。
- 部署欠账：服务端重启 + Web 重建 dist；存量 5 张误归单（00012132/145/146/148/172）需改派+模块修正（按用户口径执行，未动）。

## [2026-12-13] FIX | 工单同步配置页空白：mentionFieldOptions 在 useI18n 解构前调用 t()（TDZ）

- 现象：进入工单同步配置页整页空白，控制台 `ReferenceError: Cannot access 'c' before initialization`（压缩后变量名）。
- 根因：i18n 化时把 `mentionFieldOptions` 的中文 label 替换为 `t()` 调用，但该常量声明在 `const { t } = useI18n()`（原 1018 行）之前——`t` 是 const 声明，setup 执行到 1009 行时还在暂时性死区（TDZ），直接 ReferenceError 中断整个 setup → 页面空白。与评论 tab SyntaxError 是两批不同的接线错误，都是"替换文案为 t() 时未核对声明顺序"。
- 修复：把 `mentionFieldOptions` 改为 `computed(() => [...])` 并移到 `useI18n` 解构之后——computed 惰性求值天然规避 TDZ，同时响应语言切换（原静态数组只求值一次，切英文后 label 仍是首次进页时的语言，正是 AGENTS.md"选项数组要随语言切换须改 computed"规则的又一个实例）。
- 排查：全站扫描脚本（useI18n 声明行之前直接调 `t('...')` 的行）覆盖 167 个含 `const { t } = useI18n()` 的 vue 文件，除本例外 0 隐患；脚本一次性用完即删。
- 教训：①`<script setup>` 内引用 `t()` 的常量/数组，声明必须放在 `useI18n` 解构之后，或直接改 computed（推荐，附带语言响应性）；②构建期编译过不代表运行时无 TDZ，这类错误只在进入页面 setup 时暴露，冒烟要覆盖到页面级而非仅登录页。
- 验证：`npm run build:prod` 通过；同域 6 个 tab 子组件扫描无同类问题。
- 部署欠账：Web 重建 dist（与双语系列提交同一动作）。

## [2026-12-13] FIX | 语言包 118 条值含 intlify 特殊字符致运行时 SyntaxError（评论 tab 空白）

- 现象：进入工单详情页评论 tab 空白，控制台 `SyntaxError: 10`（vue-i18n 运行时消息编译器 tokenizer 错误码）。
- 根因：主体改造时仅 ticketSyncInbound 子任务做了特殊字符转义自检，其余 15 包未检测——118 条值含裸 `@`（提及/@Bot/@PreAuthorize）、字面量 `{...}`（JSON 示例/占位符）、markdown 表格 `|`（被解析为复数分隔符 code=11），运行时现场编译抛错；`ticketMain.comments.composerCaption/editorPlaceholder`（"支持 @ 提及"）正是评论 tab 首屏渲染值，编译失败中断整个组件树。
- 修复：写 `server/scripts/check_i18n_compile.mjs`（@intlify/message-compiler baseCompile 全量 18208 条编译检测）+ `fix_i18n_escape_20261213.mjs`（按失败清单逐字符转义：`{`→`{'{'}`、`@`→`{'@'}`、`|`→`{'|'}`）；唯一例外 `sysAdmin.credentialDialog.variableNameInvalid` 的 `{location}`/`{expression}` 是真插值占位符须保留（消费方 CredentialDialog.vue:1673 带参调用）；顺带补 en 侧 4 条漏翻译残留中文值。
- 教训：①编译期检测必须全量覆盖，单包子任务自检挡不住其余包漏网；②含转义引号（`\'`）的长值行自动匹配易漏网（本次 4 条），修复后必须复检闭环；③code=11（Plural must have messages）是管道符特征、code=10 是 tokenizer 非法 token、code=2/7/8 是占位符解析，按错误码可快速定位字符类型。
- 验证：编译复检 18208 条 0 失败 + 死键 0 + `npm run build:prod` 通过。
- 部署欠账：Web 重建 dist（与双语主体同一动作）。

## [2026-12-13] IMPL | Web 全站中英双语 i18n 改造（vue-i18n 全站接入）

- 背景：英语伙伴需要使用平台，Web 界面此前全站硬编码中文（266 vue + 151 js 约 3.3 万处）。方案先只读分析后拍板：纯展示层改造，不动接口/权限/数据；中文为默认语言（老用户零感知）。
- **基建（主会话）**：`language/` 重构为 `locales/zh|en/` 按域拆分 + `glossary.md` 术语表（7 类含易错词辨析，翻译一致性唯一口径）+ `routeTitles.js` 中文标题→key 映射；Navbar 语言切换器（替换上游隐藏 select，修复写 `lang` 读 `language` 键名不一致）；`el-config-provider` 联动 EP 组件文案；app store `language` 状态 + `setLanguage` action（store action 内不能用 useI18n 组合式 API，须直接 `i18n.global.locale.value`）；菜单标题翻译在渲染点接入（SidebarItem/TopNav/Breadcrumb/TagsView/HeaderSearch 五处），**TagsView 标题缓存在 store，必须渲染时翻译而非存储时**；未登记菜单优雅降级显示原文。
- **公共层**：login 全量（rules 的 message 用函数式 `() => t(...)` 保证响应式）；`request.js`/`download.js`/`modal.js`（组件上下文之外用 `i18n.global.t`，勿用 useI18n）；`errorCode.js` 改 Proxy getter 动态取值（消费方 `errorCode[code]` 用法不变）；通用组件 8 个（FileUpload/ImageUpload/RightToolbar/SizeSelect/IconSelect/Editor/AiCallChainDialog/Settings 抽屉）；AiCallChainDialog 的 MCP 工具名映射改语言包动态取（未登记工具名回退原值）。
- **业务域（9 个并行子任务，文件集互不重叠+语言包独立前缀防冲突）**：ticket×4（ticketMain 1254/ticketPages 970/ticketSyncInbound 718/ticketSyncPanels 799 key）、hrm×3（hrmViews 1444/hrmCase 464/hrmWidgets 433）、sysAdmin+monitor 1691、misc 杂项 1088；加公共层 common/menu/login/settings/request/widgets 共 **16 包 9104 键/侧**。
- **全站通用规则沉淀**：①只译展示侧，逻辑值（===比较值/枚举 value/配置键/权限串）原样；②静态属性转绑定加冒号；③变量文案用 `{n}` 插值；④vue-i18n 特殊字符 `@`/`{}`/`${}` 在语言包值中须 `{'@'}` 字面量转义；⑤`defineProps` 的 default 内禁止引用 `t()`（会被提升到 setup 外编译报错），校验规则改 computed；⑥选项数组要随语言切换须改 computed（模块级常量只求值一次）。
- **集成期修复三处子任务遗留**：qtr.job.log 键名撞车（同对象内字符串被子对象分组覆盖——同层级 key 命名查重）；monitor/job 弹窗 `<el-row>` 开标签被误删+taskName/taskKey 两个表单项丢失（对照 git HEAD prop 序列补回，并补语言包 taskKey 两键）；statistics 表格属性多余引号。
- **验证**：死键检测脚本（server/scripts/check_i18n_keys.mjs，ESM 真实 import 语言包+括号配平提取内嵌包）8318 静态引用/9104 键**死键 0**、en 包缺失 0；6 个动态 key 模式人工核对全有定义；`npm run build:prod` 全量通过。各子任务自查：zh/en 同构零差异、插值占位符一致、SFC/babel 编译通过。
- 已知边界（写入 ui-language.md 用户说明）：后端 service 下发的中文错误文案、字典数据值、业务数据不翻译；少数页面列配置进页面时求值，切换语言后需重进页面。
- 长期约定：新增 UI 必须用 `$t` 并同步补 zh/en 两包（后续入 AGENTS.md）。
- 部署欠账：Web 重建 dist（纯前端改动，无服务端动作）。

## [2026-12-13] IMPL×2 | bitableCommon 恢复凭证入口 + SN/SG 回写独立飞书应用凭证

- 背景与实测：SN 回写阿里云实测 GET（token/反查/字段元数据）全通、POST/PUT 报飞书 91403 Forbidden——公共凭证 `cli_a9523b9e7f389cb0` 对调试表只读；而 bitableCommon 设置弹窗只有 appToken/tableId/viewId/pageSize/filterFormula 五个字段，数据模型（useSyncConfig.js 回显 ：817/保存 ：1675）有 appId/appSecret 键但 UI 未渲染，换应用只能 SQL，用户拍板恢复入口并把凭证统一收敛到 feishuAuth。
- 改动①（bitableCommon 恢复凭证入口，TabSourcePull.vue）：设置弹窗顶部新增 appId/appSecret 两个输入框（appSecret 密码框 show-password，占位写明留空回退统一凭证），弹窗说明补兜底链口径；纯前端恢复——后端 normalize_bitable_common_config/save payload/回显链路本就支持这两键，UI 清空保存即真实置空。
- 改动②（SN/SG 回写独立凭证）：后端 default/normalize_service_now_bitable_writeback_config 增加 appId/appSecret（strip 归一化，两处同段同形注意 replace_all 坑——writeback 与 moduleBackfill 归一化前四行相同须带 condition 行锚定）；前端 SN/SG 两段 form 默认值/保存 payload/回显解析六处同步 + TabSourcePull.vue 回写卡新增「独立飞书应用/独立应用 appSecret」输入框（disabled 联动 enabled）。
- 兜底链验证（运行时实测非静态）：`resolve_bitable_runtime_config` 与 `resolve_writeback_runtime_config` 均验证 bitableCommon 凭证置空后 appId/appSecret 正确兜到 feishuAuth（pull 段与回写段两条脚本断言全过）——apply_bitable_common_defaults 只兜空键，归一化空串不会被误填。
- 口径：凭证解析统一为「业务段独立 → bitableCommon → feishuAuth」；用户计划把 bitableCommon 凭证置空，全站多维表格链路（拉取/统计取数/回写兜底/邮箱补全）统一走 feishuAuth 应用，切换后须给该应用逐一授权各表（回写目标表要**可编辑**）。
- 验证：回写+选项 42 单测 + sync_config 9 单测全过；ruff 15 个 E501 逐行比对均为存量非本次引入；build:prod 两次（两轮改动各一次）过。SG 回写段同构一并支持（writeback_for_ticket_async 的 sg_pull 分支同走 resolve_writeback_runtime_config）。
- 部署欠账：服务端重启 + dist；用户置空 bitableCommon 凭证前须确认 feishuAuth 应用已授权全部在用表格，否则拉取/统计取数会从"可读"变"无权限"。阿里云侧调试表授权与新应用凭证待用户提供后配置。
- 勘误链：此前记忆称 bitableCommon 有 appId/appSecret 配置处，用户实测指正为"只配表格不配应用"——本次数据模型有键但 UI 未渲染属实，纠正记忆口径。

## [2026-12-13] IMPL×3 | 人员规则来源分流 + SG 补抓 Owner + 补模块后完整重求值（固化治理）

- 背景（承接 12-12 POS 固化定案）：40 条 POS 单因"入库时模块空→当日兜底规则(伍宇薇 userId=5)命中→AI 补模块后旧 replay 守卫跳过 id>0"三链叠加固化三槽位 (5,5,5)；且 SG 单恒无处理人信号，"未指派改一线"类空判断规则无法区分来源。
- **A 来源分流**：`_build_assignment_condition_fields` 注入 `sourceSystem` 键（extra_data.external_sync.system 快照，snow_pull/sg_pull/bitable_pull 区分度 100%；工单模型 source 列全库同值 external_sync 无区分度故不用）；replay 条件字段同步注入。规则可写 `not has(currentAssigneeName) and sourceSystem == 'snow_pull'`。
- **B SG Owner 补抓**：真实抓取 OTRS 详情页实锤 Ticket Information 有 19 个 label（Owner/Responsible/Created by/Locked/Channel/Region/Vendor Name 等，此前只映射 10 项）；SG DEFAULT_FIELD_MAPPINGS 补 `("Owner","currentAssigneeName")`+`("Responsible","internalOwner")` 两对。抓取层零改动（label/value 解析自动收全 label）。⚠️探查脚本日志目录 root 属权 PermissionError → cwd 切 /tmp 绕过。
- **C 完整重求值**：`replay_assignment_after_module_fill` 从"只补 currentAssignee 空ID"扩展为三槽位+状态槽位全部按规则重求值复写；新增规则留痕（主链路命中复写时写 `extra_data.assignment_rule_mark={rule,appliedAt}`，重放复写后刷新）——留痕存在=当前人员是规则兜底写入，守卫放宽允许复写系统人员（解决固化）；无留痕历史单保守守卫不变。纯邮箱人(person_id<=0)不覆盖口径保留（重写时曾丢失，测试拦截补回）。
- 数据事实：40 条固化单三槽位全 (5,5,5)；SG 60 条 currentAssigneeName 快照 0 有值（现有处理人值全是规则补位 appliedEmails 产物，邮箱与 sys_user 吻合实锤）；sys_job 表阿里云为空（任务登记方式待确认，回填服务配置已开但未跑）。
- 交付：`replay_pos_assignment_20261213.py`（server/scripts，git 忽略；--dry-run/--apply 两段式，目标=伍宇薇名下 POS 单 40 条，复用服务端 resolve_ticket_assignment 同口径求值）；未执行（待服务端部署 5b7c2c2e 后上云先 dry-run）。bitable 回填 replayAssignment=True 已配置，新口径下回填后自动三槽位+状态重放。
- 验证：新增 6 测试（sourceSystem 注入×1/SG Owner 映射×2/留痕放宽/状态+三槽位/replay sourceSystem 条件）+1 修复测试桩（extra_data 缺失），人员规则域 81 过；全量 964 过 +1 存量失败（feishu_event_dispatch_engine，stash 对照干净 HEAD 同样失败，与本次无关）；ruff 改动文件全净。
- 部署欠账：服务端重启（阿里云+prod）；部署后 ①dry-run 重放脚本 ②用户按新口径调整规则配置（SG 空判断加 sourceSystem 限定）③SG 新拉的单开始带 Owner。存量 40 条不自动纠正（无留痕守卫拦截），必须跑重放脚本。

## [2026-12-12] FIX | AI 分析成功结果写回撞 1020（长事务横跨 Agent 执行 + MariaDB RR 行版本冲突）

- 现象：阿里云 12-11 两单 AI 分析（2081309859175424 13:57 / 2081365856201728 17:42）Agent 执行成功后写回报 `(1020, "Record has changed since last read in table 'ticket'")`，任务置 failed，`ticket.ai_analysis` 为 NULL，本次模型消耗浪费。
- 根因：`_process_task` 在标记 RUNNING 的 commit 之后，`transform_result(ticket)`/`get_timeline_sync`（SessionLocal expire_on_commit=True，commit 后访问过期 ORM 对象）重开读事务且读集含 ticket 行；该事务横跨 `_send_agent_request_via_gateway` 全程（本单约 20 分钟）无 commit。执行期间 snow_pull 外部同步链路提交对同一 ticket 行的 UPDATE（两单窗口内均有 TICKET_UPDATED 外部同步事件：13:40:01 / 17:30:01），MariaDB REPEATABLE-READ 下 UPDATE 检测到"行最新版本比本事务快照新"直接抛 1020（MySQL 同场景静默按最新版本更新，故只在阿里云 MariaDB 11.8.9 爆发）。服务器一次性探针表实验复现同款 1020，机制实锤；wsrep 已确认关闭，排除 Galera 认证冲突。
- 改法（ticket_ai_analysis_service.py 四处 + 两辅助）：①根因修复——payload 构建完成后、派发 Agent 前显式 `db.commit()` 切断读事务（Agent 执行期间会话无活跃事务）；Agent 返回成功路径在 schema 校验后重读 ticket（`get_ticket_by_id_sync`，被删则置 AI_TICKET_NOT_FOUND 失败）再写回，读集窗口压到写回瞬间；②失败路径三处（HTTP 失败/结构化失败/结果解析失败/Schema 校验失败）raise 前先 commit 关闭取消检查开启的读事务，避免置败 UPDATE 叠在旧读集上；③断连 pending_recovery 分支进入前 commit；④兜底——`_persist_success_result` 调用处精确捕获 OperationalError，新增 `_is_row_conflict_error`（errno 1020/1213 + 文本兜底匹配）判定后 rollback、重读 ticket、幂等重跑一次写回（内部对 ticket 行写点仅 update_ticket_sync 一处，消息/RCA/快照/事件写子表，重试语义安全）；二次失败上抛走通用失败终态。
- 坑：SessionLocal 同步工厂未显式传 expire_on_commit（异步工厂传了 False），同步会话 commit 后 ORM 对象过期是长事务的隐蔽起点——凡"commit 后继续用 ORM 对象触发属性访问"都会静默重开事务。
- 验证：AI 恢复/锁相关回归 26 passed；全量测试套通过（详见提交信息）；ruff 清零。
- 部署欠账：服务端重启（阿里云 + prod）；重试 2081365856201728 可命中 Agent 缓存免重复消耗。
- 注意：本修复消除撞行主因，但理论上写回瞬间仍可能撞行（兜底重试覆盖）；`_process_recovered_success` 恢复链路本身是短事务（读缓存后直接写回），不需要同款处理。

## [2026-12-12] IMPL×2 | 回写人员嵌套回退 + 模块未命中留空开关（用户拍板实施）

- 承接同日 ANALYSIS 条目：两项修复方向获用户拍板，本条为实施记录。
- **回写人员嵌套回退**：`TicketSnowBitableWritebackService._read_ticket_field_value` 增加第三层回退（extra_data 顶层 → `external_field_mapping` 嵌套层），SN/SG 单的 `currentAssigneeEmail`/`firstLineAssigneeEmail` 快照 100% 在嵌套层，此前读取器只查 ORM 列+顶层导致邮箱路永远失败（169 次解析跳过的根因）；人员列回写将恢复写 `[{"id": open_id}]` 结构（邮箱→飞书 batch_get_id 解析 open_id，姓名兜底仍查群成员缓存）。ORM 列优先级不变，lookup 反查（ticket_no）与字段映射读取同函数受益。测试 +6 例（三层优先级/脏数据安全/空名）。
- **模块未命中留空开关**：新配置键 `moduleNameKeepRawOnMiss`（顶层，默认 true=现状行为）；false 时映射未命中的工单 `module_id`/`module_code`/`module_name` 全留空（原始文本仍在 `external_field_mapping` 快照与 raw_payload 可追溯），留空后回写"系统模块"列跳过、人工补填→模块回填任务反查闭环。实现：config_service 默认值+布尔归一；payload_service `build_upsert_payload` 未命中分支三分支按开关收敛（含 `sync_config` 新参数，缺省 None 兼容既有测试桩口径）；前端映射配置弹窗「模块映射」区块加 checkbox（form 默认/加载回显/保存归一三处同步）。测试 +3 例（false 留空/缺省保文本/归一化回落）。
- 验证：mapping_boundary 72 + writeback 32 + ai_finalize_scene 21 + SN 拉取/回填/契约等共 197 过；ruff 新增零问题（config_service 15 处 E501 为 HEAD 存量，与 HEAD 版本计数一致）；web build:prod 过。
- 部署欠账：服务端重启 + Web 重建 dist；开关生效需在配置页保存一次（新键随保存 payload 下发，默认 true 无需动作）。
- 注意：开关只影响**之后**的同步；存量 20 条 SG 伪模块名（CSSVDR Dmall Support）不会被自动清掉（同步/回填均只补空不覆盖），要不要清理由用户定。

## [2026-12-12] FIX×2 | SG 场景解析漏登记 + match_mapping_by_type 重复装饰器

- 背景：SG/OTRS 拉取上线后全链路只读体检（SN/SG 拉取→流转→回写→模块回补）发现四处代码问题，用户拍板修复其中两处（缺陷三为配置辅助 UI 问题不改、缺陷二口径不动）。
- 缺陷1：`resolve_sync_scene_from_meta`（ticket_sync_group_push_service.py）场景白名单与 source_system 推断均漏 `sg_pull` → AI 分析/分类完成后补发群推送时 SG 单降级判成 external_sync，`sendAfterSgPull` 开关在该路径失效（按 sendAfterExternalSync 判定）；与 `ticket_sync_owner_service.SOURCE_SYSTEM_SCENE_MAP` 已登记 sg_pull 不一致。修复：白名单集合 + 推断分支补 `sg_pull`，docstring 同步；测试补 2 例（持久化透传/来源推断）。
- 缺陷2（笔误）：`ticket_sync_field_mapping_service.match_mapping_by_type` 连续两个 `@classmethod`（Py3.10 下可正常运行，纯笔误）；删除重复行。
- 验证：test_ticket_sync_ai_finalize_scene.py 21 过（含新增 2 例）+ SN 拉取/模块回填回归 55 过 + ruff 三文件清零。
- 未提交未部署：本地工作区改动，待用户确认后提交，部署=服务端重启。
- 教训：新场景接入时"场景枚举白名单"散落多处（owner map / 群推送场景解析 / 状态守卫 / 后处理门控 / AI 场景 map），新增场景要全量 grep 枚举点逐一登记；设计文档声称"场景 map 全部补键"须对代码逐点核实，本次 `resolve_sync_scene_from_meta` 就是文档声称已补而实际漏的点。

## [2026-12-12] ANALYSIS | SN/SG 链路只读体检三定案（ackWrite 403 / 人员解析 / 模块兜底）

- **ackWrite 403 定案**（脚本 probe_ack_403_compare_20261212.py + probe_ack_403_sn_20261212.py，全只读）：日志收集 19 个被拒 sys_id 全部反查到工单号；SN 侧只读 GET 复查 12/19 现在 SN 已有指派人（RTA SUPPORT (RTA)×10、DFSG IT Helpdesk×2），7/19 至今为空（3 On Hold + 3 In Progress + 1 SCTASK New）。"人员已存在导致失败"不成立——代码在 PATCH 前就跳过 SN 侧已有指派人的单（skippedAssignToNotEmpty，日志 skipped=1 即此类），403 单在拉取时刻 assigned_to 确为空（候选前置条件）。最可能时序=拉取到 PATCH 的秒级窗口内被人工/旧链路抢先指派，集成账号对"已被他人认领"的单写 assigned_to 被 SN 记录级 ACL 拒绝（读探测通过、工单级拒绝与日志吻合）；至今为空的单疑似状态相关 ACL（On Hold）。终态：12 单期望终态已达成无需处理，7 单由用户在 SN 侧核对是否手工指派。
- **人员 open_id 解析失败根因定案**（probe_person_resolution_20261212.py + probe_person2，全只读）：两层断裂叠加。①回写字段读取器 `_read_ticket_field_value` 只查 ORM 列 + extra_data 顶层键，而 SN/SG 单的 currentAssigneeEmail/firstLineAssigneeEmail 100% 有值但全部存在 `extra_data.external_field_mapping` 嵌套层（SN 93/93、SG 56/56），顶层恒空 → 邮箱路永远查不到（日志 169 次 `email=-` 即此）。②邮箱失败后姓名兜底查工单群成员缓存表 `ticket_feishu_group_member`，该表 0 行（群成员同步未跑/未登记），姓名路也必然失败。sys_user 确有此人（伍宇薇 user_id=5、CHRIS JAN BEBOSO user_id=9，均带邮箱），但兜底链路设计上不查 sys_user。修复方向（待拍板）：`_read_ticket_field_value` 增加第三层回退读 `extra_data.external_field_mapping[field_name]`（约 3 行，SN/SG 同时受益，邮箱在嵌套层全量存在），群成员同步为补充项。
- **模块映射未命中兜底空定案**：现行为=映射未命中时 module_id 置空、module_name 兜底写原始文本（ticket_sync_payload_service.py 未命中分支，SG 20 条 `CSSVDR Dmall Support` 即此）；无任何配置开关可改为留空（fieldMappings 成对替换语义只能替换/追加默认映射、不能删除 `Queue→ticketModle`）。要实现"未命中留空"需小改代码：加配置键（如 `moduleMappings.keepRawNameOnMiss`，默认 true 兼容存量），false 时未命中 module_name 置空——原始 Queue 文本本就留存在 extra_data.external_field_mapping 快照不丢信息；留空后回写"系统模块"列跳过、表格列保持空，人工在表格补填后由模块回填任务反查回填，正好闭环期望工作流。
- **缺陷三澄清（不改）**：`ticket_snow_writeback_option_service.FEISHU_TYPE_TO_VALUE_TYPE` 以字符串键（SingleSelect/User）匹配飞书字段元数据的 type，但飞书 API 返回数字型 type（3=单选/11=人员）→ 回写配置页"写入类型建议"永远落 text 兜底。仅影响配置页自动建议（UX），不影响真实回写正确性（实际转换按用户手选 valueType）。

## [2026-12-11] FIX | 分派通知只发人名不圈人（query_feishu_user_by_email 返回键驼峰/下划线不匹配）

- 现象：工单人员变更通知（ticketAssignments.notifyOnAssign）在飞书话题回帖里只有人名文本，没有 @ 圈人（例单 INC00002391616，人员池分配 Mary Joy/CHRIS JAN BEBOSO）。
- 根因：`query_feishu_user_by_email` 返回结构是 **{"openId": ...}（驼峰）**，而分派通知构造 @ 标签处取的是 `.get("open_id") or .get("userId")`（下划线）——两个键都取不到值，open_id 恒为空 → at 标签永远不生成，通知退化为纯文本名字。其余调用点（群推送四角色解析、圈人规则、AI 回帖等）都用对了 `openId`，仅分派通知一处错。
- 佐证：roles 里有 email（池选人从 sys_user 带出）、独立调 query_feishu_user_by_email 能查到 ou_xxx（用分派通知的同一套凭证 cli_aa91fb192238dcc7）——数据与凭证都通，唯独键名错。
- 修复：ticket_sync_group_push_service.py 取键改为 `openId` 并兼容 `open_id`/`userId` 兜底（一行）；ruff + 相关回归 141 过；部署阿里云并重启 fastapi/celery-worker。
- 验证：清掉该单 notificationDigest 防重标记后重发分派通知（notified=true, anchor=thread_reply，真实回帖已发，可在飞书话题看到 @ 效果）；修复后构造链复验三个角色全部拿到 open_id（已圈人）。
- 教训：同类查询函数的返回键命名要全仓统一（驼峰 vs 下划线混用是本次根因）；排查"发的是名字不是 @"先看 @ 标签构造处取键与数据源返回键是否一致。

## [2026-12-11] OPS | 全量上线验证 + 定时任务开启（dryRun 全关，阿里云）

- 承接上一条：用户要求修复后自行部署、dryRun 试跑检查、正常则关 dryRun 开任务正式使用。
- **补修与部署**：回写映射写入类型持久落库（当前负责人/(IT) L1 PIC→user+emailField、(RD)工單狀態→single_select+选项映射——三列在目标表分别是人员/人员/单选类型，文本写会 UserFieldConvFail）；模块回填 sg_pull 来源过滤修复部署。
- **权限探测结论**：bitableCommon/feishuAuth 两套凭证对 QWPrbe/DOq7bEVh/CMGQwdq 三个基均只读（PUT 先字段校验后 1254302/91403 拒绝）。**飞书授权只能用户做**；授权前回写表格 PUT 会告警（不阻断），授权后零配置自动生效。
- 真实验证：SN 58/58、SG 50/50 入库；接单回写 assigned_to 实写成功（incident 1 + sc_task 7）；模块回填真实写库 snow 场景 36 张全成功（conflict=0）、sg 场景剩量解析不出不猜；AI 分类 101 单入库；人员分配与预演一致；群推送链路通但 appChatIds 为空未实发（用户需配渠道）。
- 上线动作：dryRun 全关（SG 拉取/SG 回写/SG 回填/SN 回写/SN 回填/ackWrite）；SG 拉取定时任务启用（每 2h）；登记并启用两个模块回填任务（错峰 30 分钟）；beat/worker 重启加载；bitablePull 保持关闭。
- 教训：飞书校验顺序=字段转换→权限（错误码会先暴露字段问题）；脚本"恢复原值"模式会回退中途落库的修正，长链路验证时修正类变更要一次落库不回退。
- 业务明细：server/scripts/aliyun_prod_ticket_analysis_20261211.md。

## [2026-12-11] FIX×3 + OPS | 回写反查三连 bug 修复与 SN/SG 链路只读/演练全量验证（阿里云）

- 澄清与纠偏：用户口径是"多维表格只做回写目标与模块回填数据源，不做工单来源"——此前误跑的 bitablePull 导入数据已随清库清除，bitablePull.enabled 显式置 false。
- **修复三个真 bug（本地修复+阿里云部署重启，各带回归测试）**：
  1. 回写反查 `await` 直调异步生成器（iter_bitable_records_async）→ 反查全部抛错被误判"查不到→将新增"；
  2. 该环境 records/search 端点 filter 参数不生效（实测全表返回 13919 行）→ 反查改走 records 列表 GET + 等值公式 filter，按 原值/前空格/后空格/两侧 四变体探测 + strip 精确比对（表格工单号列有带空格脏数据，且该公式引擎不支持 Find()）；
  3. 模块回填 sg_pull 场景误用 Ticket.source_system（ORM 无此列）→ 改 extra_data.external_sync.sourceSystem JSON 路径。
- **回写映射写入类型修正（配置层）**：(RD)工單狀態→single_select+六状态选项映射；当前负责人、(IT) L1 PIC 为人员类型列→user+emailField。文本写人员列会 UserFieldConvFail。
- 验证结果：SN 拉取 58/58；SG 拉取 50/50；SG 回写演练 50 单反查全命中、diff 正确；模块回填两场景 dryRun（命中 49/44、解析 36/33、未解析不猜）；反查命中→将更新→真实 PUT 已打到权限层。
- **遗留阻塞（用户处理）**：飞书应用对回写目标表无编辑权限（91403/1254302，GET 可读 PUT 拒绝）——需授权；(IT)商家 多选列选项不匹配需 valueMap。
- 教训：同一端点在不同环境行为可能不同（search filter 失效），先小样本实测再定实现；表格列类型（人员/单选/多选）决定写入 payload 形态，映射配置必须与列类型对齐；改 ORM 引用前先 show columns 验证列真实存在。
- 业务明细：server/scripts/aliyun_prod_ticket_analysis_20261211.md。

## [2026-12-11] OPS | 阿里云清库重建 + 多维表格同步实测（prod 弃用切换）

- 背景：用户拍板弃用 prod 环境、以阿里云为唯一环境（多维表格为数据源），要求清空阿里云工单数据、实测一次多维表格同步并依据日志判断能否关 dryRun。
- 执行（均为运维操作，无代码改动）：全库备份 /tmp/aliyun_apitest_bak_20261211_042647.sql.gz → 清 20 张工单域表（含评论/事件/消息/快照/统计/相似度/日志拉取记录）→ 带 14 天窗口手动跑 bitablePull。
- 结果：1878 行读入 → 174 同步成功、1440 SN 号段让位跳过（冲突口径正确）、264 必填缺失转换失败（系统模块/L1 PIC 空行，日志逐单透出）；SN 定时任务窗口期自拉 58 单。入库抽查映射/人员分配全正常（详见 server/scripts/aliyun_prod_ticket_analysis_20261211.md）。
- 结论：链路正常可关 dryRun；遗留口径决策——264 缺必填行是否放宽收单（外部字段模型"默认必填"开关）。
- 坑：bitablePull 无 dryRun 键（跑一次即真实写库），测试窗口设计要靠 createdAfter 覆盖控制范围；增量窗口默认只拉最近 1 小时，清库后补历史必须显式传窗口。

## [2026-12-11] ANALYZE | 阿里云/prod 工单数据盘点与人员分配只读预演（无代码改动）

- 背景：用户提出"阿里云 SN/SG 多段 dryRun，分析阿里云数据 prod 是否都有，能否清阿里云工单数据后导 prod 数据；先 dryRun 试跑看人员自动分配是否正确"。澄清：prod=本地 .env.prod 指向的库（rtatest-ob），192.168.100.12 是本地 dev 旧快照。
- 做法（全程只读/演练，无写库）：三库工单统计 + 阿里云/prod 工单号差集 + 两环境 sys_config dryRun 盘点；新增 server/scripts/preview_ticket_assignment_aliyun.py（复用真实链路 ticket_to_condition_fields + resolve_ticket_assignment 做分配预演，池负载分层口径透出）+ SG 拉取 dryRun 试跑一轮。业务数据明细记录在 server/scripts/aliyun_prod_ticket_analysis_20261211.md（git 忽略目录）。
- 结论：阿里云工单 84% 已在 prod；314 单阿里云独有（SN 首轮全量+12月增量+SG 链路单）；同步幂等无需清表，建议"prod→阿里云 append-only 补历史"而非清库重建；人员规则（contains POS→池/兜底静态）预演命中与选人正常；SG dryRun 试跑 23 新单候选、failed=0。
- 坑：阿里云/prod ticket 表均无 source_system 列（71 列），来源靠号段/extra_data 区分——按列名猜表结构前先 show columns；Git Bash 的 /tmp 与 Python 的 /tmp 在 Windows 不互通，跨工具传文件用 cygpath 转真实路径。

## [2026-12-11] FIX | 人员池切换单元格消失（EP change 晚于渲染）+ 纯池规则保存被静默丢弃

- 现象：工单→人员映射规则里点击"人员池"后单元格内容消失；配置纯人员池规则保存后规则不见了。
- 复现与根因（本地起 dev 前后端 + 浏览器自动化实测，错误捕获 `Cannot read properties of undefined (reading 'mode')`）：
  1. **渲染早于 @change**：Element Plus el-radio-group 的 changeEvent 是 `emit(update:modelValue)` 后 **`nextTick(() => emit('change'))`**——`@change` 兜底补池结构（fallback/poolMembers）晚于 Vue 渲染 job 执行。槽位对象（新增 emptySlot 与回填静态分支）只有 {mode,userId,email}，切池渲染读 `slot.fallback.mode` 时 fallback 还是 undefined → patch 中断、DOM 残留旧态（单元格"消失"），Vue 内部 vdom 被打断（后续 emitsOptions 报错链）。切"邮箱"不崩是因为 email 键初始就存在。
  2. **保存过滤不认池形态**：前端 handleSave 的规则过滤只看 `slot.userId || slot.email`，池形态提交 {mode:'pool', members,...} 无这两个键 → 纯池规则被静默丢弃（后端 `_slot_has_value` 池形态看 members，前端漏同步）。
- 改法（useSyncConfig.js）：
  1. 新增 `buildAssignmentSlotDefaults()`——新增规则与加载回填两条路径统一给槽位带全池 UI 辅助字段（poolMembers/low/high/cap/nonTerminalStatusesText/fallback），渲染永不缺键；`handleAssignmentPersonModeChange` 保留清理与兜底补结构职责，注释写明 change 晚于渲染不能依赖；
  2. 保存链路新增 `assignmentSlotHasPerson`（池形态看 members、静态形态看 userId/email，与后端 `_slot_has_value` 同口径）替换 userId/email 过滤。
- 验证（浏览器端到端）：切池渲染完整（成员多选/阈值/兜底人）且 errs=[]；三列全池 + 选成员保存成功（1 条）；刷新回填后存量池规则正常渲染、静态槽位切池无报错；空池规则按口径判空丢弃；前端 build:prod 过。测试痕迹已清理（规则删除、uitest 临时用户删除）。
- 教训：**el-radio-group 的 @change 是 nextTick 后触发**，依赖它在渲染前补数据结构必崩——结构性字段要在数据构造/回填层带全；前后端"有效规则"过滤口径要成对检查（与开关键白名单同类错法）。
- 部署欠账：Web 重建 dist（阿里云 12-10 版本同样存在此 bug）。

## [2026-12-11] FIX | 场景总表⑧自动群推送 SG 开关保存回弹 + SG 映射/回写字段落配置

- 现象：场景×步骤总表「⑧ 自动群推送」行「SG拉取」列开关打开保存后回弹关闭；随后用户要求直接配置 SG 的拉取映射字段与回写字段。
- 根因：与上一条 sgPullEnabled 回弹同类——groupPush 的 sendAfterSgPull 键后端早已支持（default/normalize 均有），但前端 useSyncConfig 三处重建只补了默认值与加载回填两处（保存走 form 深拷贝直传键不丢），漏了 `createDefaultForm` 与 `loadConfig` 两处，保存成功后 loadConfig 重建 form.groupPush 即丢键回弹。**教训重申：加场景开关键必须默认/回填/保存三处成对检查，本次此类错已是第二次。**
- 改法：useSyncConfig 两处补 `sendAfterSgPull`（默认值 + 加载回填）。
- SG 映射/回写配置（server/scripts/configure_sg_mapping_writeback.py，git 忽略目录，幂等可重跑）：
  1. 字段映射补充 Site→ticketStore（门店原值进快照，与服务器 round2 脚本同款）；
  2. 回写段启用（dryRun=true 演练）：目标表 QWPrbeQWFa9c1js6f8EcHs3Cnpd/tblI4sZg9UwCFKxl（IT 工单跟踪表），field_match 按 (IT)SNow工单号_TICKET_NO 反查 ticket_no，查不到可新增；9 行映射按目标表字段元数据实配——工单状态→status（valueMap 六状态码→选项文本）、事故等级→internal_priority（P0→P1…P3→P4）、系统模块→module_name、商家→merchant_name（多选列不匹配跳过不阻断）、事件简述 DETAILS/SUBJECT→description/title、当前负责人→current_assignee_name（user 型，open_id 按 extra_data.currentAssigneeEmail 解析）、StoreCode→ticketStore、L1 Response→l1Response（extra_data 顶层键）。
  3. 配置手法：目标表列元数据/单选选项用 query_bitable_fields_async 从字段 property.options 读取（不全表扫描）；valueMap 内部值口径 = statusCodes（pending/processing/wait_verify/wait_user/closed/rejected）。
- 风险与后续：wait_user→"6. Pending CSS Reply" 与 wait_verify→"5. 产研处理完毕" 为就近映射，用户可在配置页调整；(IT)商家 为多选列且 merchant_name（SG Helpdesk）不在选项内，写入会跳过告警属预期；当前负责人 open_id 解析依赖 SG 拉取单 extra_data 带 currentAssigneeEmail，解析不到跳字段；上线服务器需重跑该脚本（改 sys.path 为应用根）+ 服务端重启 + Web 重建 dist。
- **阿里云落库（2026-12-11）**：本地版 sed 适配（chdir /tmp + sys.path=/home/xj/qtr/api + 落库前备份 /tmp/sys_config_backup_sg_mapping_20261211_025241.json）后 scp 至 /tmp，`~/.local/bin/uv run python /tmp/...`（ssh 免密 xj@47.108.62.91，uv 不在非交互 PATH 需绝对路径）执行成功；回读验证 sgPull 既有键保留（enabled/dryRun/binding=23）、fieldMappings=Site→ticketStore、回写段 9 行映射与 valueMap 均在。本地版脚本 configure_sg_mapping_writeback.py 与服务器版 _aliyun.py 均留存 server/scripts/。注意：服务器代码仍为 12-10 版本（本会话新增的模块回填/下拉 UI/开关修复未部署），配置键写入不受影响；新代码部署欠账仍在。

## [2026-12-11] FIX+FEAT | SG 拉取配置补齐（字段模型开关/映射下拉/模块回填/场景开关回弹）

- 现象（用户反馈四点）：①外部工单字段模型只有「SN必填」没有 SG 开关；②SG 字段映射覆盖与回写字段映射是裸 input，不像 SN 的下拉模式；③SG 缺模块回填配置；④场景×步骤总表「SG拉取」列开关打开保存后又回弹关闭。
- 根因（④）：12-10 重构时后端六处场景 map 与场景矩阵列全补了 sg_pull，但前端 useSyncConfig 的三处重建（createDefaultForm 默认 / loadConfig 回填 / handleSave payload 重建）漏了 6 个 SG 开关键（sgPullEnabled/translateOnSgPull/runOnSgPull/auto 三键）——保存 payload 重建直接丢键，后端 default 兜底 false 回库，下次加载即回弹。与 snowPullEnabled 死键是同一类错：**前端 payload 显式重建 = 白名单，加场景必须三处同步**，这次把注释里的"15 键"口径一并更正为"21 键"。
- 改法：
  1. ④：useSyncConfig 三处补 6 个 SG 键（默认/回填/保存）。
  2. ①：字段模型行新增 `sgRequired`（后端 normalize_external_field_model_config 兼容 sg_required 蛇形；新增 derive_sg_required_fields_from_external_field_model，未配置返回空列表由调用方回落 required 派生链——SN 的 snowRequired 派生回落内置默认清单，SG 无既有兜底清单故回落 required，行为不变）；sg_pull_service 必填改为 sgRequired 派生 > required 派生；前端弹窗加「SG必填」列，load/save 两处补键。
  3. ②：字段映射覆盖两列改 el-select（sourceField=sgFieldOptions 新常量：OTRS 页面 label 原文+合成键，allow-create；targetField=externalFieldModelOptions）；回写字段映射整块照 SN 回写重做（添加映射/读取表格字段按钮、表格列名=sgWritebackFieldOptions 下拉+类型建议、内部字段=内部字段分组下拉复用 ticket-fields 反射接口、写入类型 text/single_select/user/date+选项映射/邮箱字段列）。旧 UI 的"数字"写入类型实为后端不支持的死选项（归一化回落 text），本次一并修正。
  4. ②后端：fields-preview 支持 pull_section（snowPull|sgPull），vo 加 pull_section 字段、controller 透传；service 内 SG 段回写覆盖合并先经 normalize_sg_otrs_pull_config 再叠 appToken/tableId（SG 段结构走 sg 归一化口径）。
  5. ③：sgPull 配置段新增 bitableModuleBackfill（默认/归一化复用 SN 回填结构）；回填服务 run_module_backfill(_async) 加 scene 参数（snow_pull|sg_pull）：读段切换（snowPull/sgPull）+ 查单过滤切换（sg_pull 加 source_system=sg_pull 守卫，防误回填其他来源同名号）；日志统一 {scene} 场景前缀；新增定时任务 backfill_sg_module_from_bitable（参数提取复用 SN 通用 builder，两段键名同构）；前端 SG 弹窗加"SG 模块回填"区段（照 SN 区段，反查列/模块列下拉按 sgPull 回填段数据源表读取）。
  6. 预览载荷 builder 泛化：buildSnowWritebackPreviewPayload(sectionKey, pullSection) 按 pullSection 取 form.snowPull / form.sgPull；新增 SG 回写/回填字段预览 state 与 handler（provide→inject 全链透传）。
- 验证：后端 ruff（改动文件）+ job_doc 契约测试；前端 build:prod。
- 教训：给"场景×步骤"加新场景列时，前端三处（默认/回填/保存 payload 白名单）与后端配置键必须成对检查；UI 下拉候选常量（snowFieldOptions/sgFieldOptions）与后端字段源键名要同源维护。

## [2026-12-10] REWORK | SG 拉取重构为 SN 同模式公共入库（废弃 POS 路由与直写飞书表）

- 背景与需求溯源：v1（同日部署的"抓取→直写飞书目标表"）dryRun 验证通过后，用户调整业务口径——①POS 路由配置与路由逻辑不需要，统一按平台公共系统模块逻辑处理；②"尽量保留原有逻辑"限定为**字段提取逻辑**（OTRS 页面解析/正文清洗/图片抓取）；③外部字段需配置映射进内部模型。用户拍板四点：按 SN 流程处理、场景开关独立配置、回写复用 SN 回写模式（不直写）、附件 URL 可直连存链接否则传飞书。
- 实现：
  1. 配置段重定义（default/normalize_sg_otrs_pull_config）：去 target/fieldMapping(列名)/merchantMap/priorityResponseMap/posRouting，新增 conflictPolicy/fieldMappings(行数组)/priorityMappings(P1→P0…)/attachmentMode(auto|always_upload)/bitableWriteback(复用 SN 回写配置结构)；归一化显式清除 v1 遗留脏键（存量配置平滑迁移）。
  2. 新编排 `ticket_sg_pull_service.py`（SN 服务同构）：DEFAULT_FIELD_MAPPINGS（Ticket No→ticketNo/Queue→ticketModle/Site→ticketVender/State→ticketStatus 等 10 对）+ 成对覆盖、P 码 priorityMappings→complete_ticket_priority_pair、complete_assignee_alias_pair、顶层别名映射、必填校验、双层查重（ticketNo+sourceRecordId=OTRS TicketID）、快照哈希（extra_data.sg_otrs_pull.snapshotHash）、冲突让位（owner_scene=bitable_pull，skip_reason=sg_conflict_bitable_owner）、sync_external_ticket(scene=sg_pull)+延后后处理；dryRun 到冲突判定为止输出 dryRunCandidates。
  3. 附件双形态：detail 服务 SgOtrsTicketImage 增 src_url 捕获；auto 模式匿名 GET（无 cookie）200+image/* 存 {"name","url"}，否则二进制 asyncio.run 包装 upload_feishu_file_async 传飞书存 {"name","mediaKey","size"}（feishuAuth 凭证），落 extra_data.sg_otrs_attachments={"otrsImages":[...]}。
  4. 场景接线（吸取 snowPullEnabled 死键教训，六处 map 全补 sg_pull）：SOURCE_SYSTEM_SCENE_MAP、post-process 向量/翻译/自动化三个 scene map、AI 提取 is_sync_extract_enabled_for_scene、AI 分类场景分支、群推送 scene_map；配置键新增 automationConfig 三键（autoIdentifyOnSgPull 等）、aiSyncExtract.sgPullEnabled、groupPush.sendAfterSgPull、translateConfig.translateOnSgPull（默认+布尔集合）。
  5. 回写接入：post-process 门控改 `sync_scene in ("snow_pull","sg_pull")`；`writeback_for_ticket_async` 场景感知取段（sg_pull→normalize_sg_otrs_pull_config(sgPull).bitableWriteback），复用全部回写机制（查到更新/查不到新增/record_id 缓存/condition/dryRun）。
  6. 删除 `ticket_sg_otrs_sync_service.py`/`ticket_sg_otrs_bitable_write_service.py`（v1 直写链路）；field_util 瘦身至三个纯函数（P 码提取/normalize_ticket_no/parse_otrs_datetime——"10/27/2026 09:02 (Asia/Hong_Kong)" 解析）。
  7. 前端：SG 卡片/弹窗整块重做（连接/限量/冲突策略/附件策略/字段映射表格/回写小节，去 POS/目标表），useSyncConfig 三处（默认/回填/保存）同构重写；场景矩阵 sceneMatrixScenes 加「SG拉取」列（七行 fields 各插 sgPull 键）。
  8. 任务 docstring 重写为新参数口径（task_key 不变 pull_sg_otrs_ticket_sync，服务器已登记任务无需重登记）。
- 坑与设计取舍：①查重从"目标表全表比对"改"平台库双层查重"，顺带消灭 1.3 万行全表拉取 10 分钟的性能问题；②SG 单号无前缀，不进 bitablePull.skipNumberPrefixes（冲突让位走 owner_scene 而非前缀）；③附件 URL 形态与飞书 mediaKey 形态分存（bitable_attachments 只认 fileToken，SG 用独立 sg_otrs_attachments 键，查看链 URL 直接 <a>、mediaKey 走评论媒体换链）；④pushedAt 用 OTRS Created 本地时区原值入库（原脚本口径，不做时区换算）。
- 验证：ruff 改动文件全过（存量 E501 已逐一核对非本次引入）；回归测试 524 过（config/snow/writeback/job_doc/assignment/sg/credential 子集）；新旧配置归一化冒烟（脏键清理/新结构/时间解析）过；全链导入+任务导入冒烟过；web build:prod 构建通过。
- 文档：ticket-sync-automation.md 6.9 节重写（SN 同模式口径）、job_tasks.md SG 小节重写、history.md 条目改写、设计文档全文重写（ticket-sg-otrs-pull-design.md，含 v1→v2 演进）。
- 部署欠账：服务端重启 + Web 重建 dist + 服务器 sys_config sgPull 段重写（沿用旧 setup 脚本口径改字段）。
- **同日追补（实测驱动三轮迭代，均已部署阿里云并重启生效）**：
  1. **实际同步实测**：两轮共 72/75 单入库（3 单 Customer 档案缺名卡 reporterName 必填，属真实数据边界，用户可在外部字段模型关必填）；createTime 为 OTRS 原文导致 pydantic 全量拒绝的 bug 已修（parse_otrs_datetime 预解析）。
  2. **商家/模块对比结论**：Queue 恒为 "CSSVDR Dmall Support"，**OTRS 页面无模块信息，模块做不成字段映射**——AI 分类解析率 33/72（46%），未解析单留 Queue 原文待人工/回填；prod 表"(IT)商家"大多为空，Site 原值（SGCS-SSC / SGCS-073 Great World City 门店形态）与平台门店口径同构——Site→ticketStore 一行映射已加（零代码），Site 前缀→商家需 sgPull 新增 sitePrefixVenderMappings 配置键（vendorMappings 是精确等值匹配做不了前缀，待用户确认文案后实现）。
  3. **状态清单与映射**：OTRS 全量 CSV 枚举状态共 7 种（open/Assigned/In Progress/Pending to Customer/Resolved/Cancelled/Closed），statusMappings 已落 7 条映射（→pending/processing/processing/wait_user/wait_verify/rejected/closed）；首轮 28 单在映射落库前入库状态为原文，等下次内容变更自愈或 forceSync 一轮。
  4. **增量窗口改造（用户指出全量口径不合理后）**：主查询从"仪表盘开放清单+In Progress 双路全量"改为 AgentTicketSearch CSV + 更新时间窗增量（TicketTimeNewerDate=now−窗口×重叠倍数，TimeSearchType=TicketUpdate，等价 SN sys_updated_on 口径）——所有状态进窗（关闭事件不丢）、每轮只拉变更单；disableTimeWindow 全量补数开关 + searchStates 状态过滤；删除 dashboard 分页机制（CSV 无 TicketID，详情按显示号-1 推算，原脚本同款且实测可用）。配置新增 windowMinutes/windowOverlapMultiplier/disableTimeWindow/searchStates，maxListingPages 废弃。
  5. **状态复写保护补 SG**：守卫原硬编码仅 snow_pull，已加 sg_pull（判定数据同构：State 原文沉淀在 external_field_mapping.ticketStatus）。
  6. **两个坑**：①httpx 0.27 `data=[tuple]` 多值键编码有缺陷（body 混入 tuple 触发 h11 TypeError），改手动 urlencode+content；②全量 CSV 上万行需 read 超时放大（Timeout(timeout_sec, read=120)）。
  7. **增量管道 dryRun 实测**：全量口径 1513 单一次拉回、限量 5 单处理、4 单 snapshot_not_changed 跳过（幂等生效）、1 新单候选、0 失败；回写表已配成 SN 回写同表（DOq7bE.../tblzL9ao...，dryRun 开）。
  8. 遗留待办：sitePrefixVenderMappings 商家前缀映射键（等文案确认）；首轮 28 单状态归一（forceSync 一轮或等变更自愈）；AI 解析率 46% 的提升观察（正文长的单解析率待观察）。
  9. **matchType 通用匹配增强（按用户思路落地，替代 SG 专用前缀键）**：项目映射/商家映射条目新增 matchType 字段（exact 精确=缺省兼容存量/prefix 开头为/contains 包含），统一在 field_mapping 服务新增 match_mapping_by_type 并替换 resolve_project_by_ticket_vender/resolve_vendor_by_ticket_vender 的匹配调用——SG 商家归属变为纯配置（项目映射加 {keywords:["SGCS"],"matchType":"prefix","projectId":...}），SN/其他链路同样受益；页面映射本就是 JSON 文本域零前端改动，仅更新两处示例提示文案；三种语义+缺省兼容冒烟过，回归 456 过，已部署重启。
  10. 遗留待办（更新）：商家映射改用 matchType 后原 sitePrefixVenderMappings 方案作废；首轮 28 单状态归一（forceSync 一轮或等变更自愈）；reporterName 必填由用户在页面自行调整。
- 设计文档：wiki/features/ticket-sg-otrs-pull-design.md（已按 v2 重写）。

## [2026-12-10] FIX | SN 回写「添加映射」点击无响应根因修复：provide 漏传两个映射方法

- 现象与误判史：用户三次反馈「工单同步配置 → ServiceNow 拉取设置 → 回写字段映射 → 添加映射」点击无响应（可点击、无请求、无控制台报错）。首轮误判为按钮 disabled（`:disabled="!bitableWriteback.enabled"`），但用户澄清按钮处于可点击状态仍无响应。
- 排查过程（本地复现，阿里云被 panda 账号权限挡住）：本地起独立 sqlite+memory 后端（19099 端口，`server/scripts` 目录思路的临时进程，用完即停）+ vite 代理临时切 19099，以 admin 登录后走到 SN 拉取设置弹窗，开启「启用回写」后点击「添加映射」——复现成功：无请求、无报错、映射行数不变。通过页面 Vue 实例树逐层检查：`TabSourcePull.vue` 实例 `setupState` 中 `'addSnowWritebackMapping' in ss === true` 但值为 **undefined**（键存在值缺失是 provide/inject 解构 undefined 的典型特征）。
- 根因：`useSyncConfig.js` 定义并返回了 `addSnowWritebackMapping`/`removeSnowWritebackMapping`（下拉化改造时新增），`TabSourcePull.vue` 也正确从 `inject('syncAutomationCtx')` 解构并在模板绑定 `@click`，但 `index.vue` 的 `provide('syncAutomationCtx', {...})` 列表**漏加了这两个键**——inject 解构得到 undefined，`@click="undefined"` 点击静默无响应（Vue 不报错不告警）。这是本页签拆分 provide/inject 架构第二次踩同类坑（上次是 `ticketStatusOptions` 漏 provide 导致下拉空，当时已加注释警示）。
- 修复：`index.vue` provide 列表补两键并加注释说明此类漏传的静默失效特征。
- 验证：修复后检查 vite 编译产物确认 provide 列表包含两键、TabSourcePull 编译产物 `@click` 绑定指向 `$setup.addSnowWritebackMapping`；`build:prod` 全量构建通过（产物 TabSourcePull.*.js 与 index.*.js 均含 `addSnowWritebackMapping`）。UI 端到端点击验证未完成——IAB 测试浏览器里本应用的 fade-transform 路由切换动画在该环境下挂死（transitionend 不触发、computed transition 属性解析异常），多次导航/刷新无法稳定进入目标弹窗，属测试环境渲染缺陷而非被测代码问题；逻辑链路（定义→hook 返回→provide→inject 解构→模板绑定）已全链路静态核实闭环。
- 教训：provide/inject 解构漏键是**静默失败**（undefined 绑定无告警），同类问题已出现两次；后续页签新增交互方法时，应把「useSyncConfig 返回 → index.vue provide → 子页签解构」三处作为同一变更单元核对，必要时用契约测试（渲染 TabSourcePull 断言 setupState 方法均为 function）兜底。
- 环境收尾：vite 代理已还原 9099、19099 后端进程已停、测试 sqlite 已删、测试浏览器标签已关。
- 文档：无用户可见行为变化（修复回归），history.md 记一句话。

## [2026-12-10] FEAT | SN 拉取信息补全：字段白名单扩展 + close_notes→排查过程评论 + sc_task 父单变量描述兜底

- 背景与需求溯源：同日只读实测（报告 server/scripts/sn_pull_probe_report_20261210.md）定案三件事——①Activity 拉不到是 `sys_journal_field` 表级 ACL 静默过滤（全表 0 条对照）+ `sys_audit` 403，需 SN 管理员授权，非代码问题；②sc_task 的 description 表字段在目录类单据（Leavers Form 等）上本身是空串，真身在父单 RITM 表单变量里；③关闭/解决类字段（close_code/close_notes/resolved_* 等）不在拉取白名单。用户拍板实施 ②+③（①走管理授权）。
- 补充探查（决定方案的两个事实）：SN `user_input` 字段（平台自动变量摘要）在该实例为空串不可用；`sc_item_option` 的 `parent`/`parent_scenario` 过滤无效（返回全表混合数据），唯一可用链路是 mtom 中间表 `sc_item_option_mtom(request_item=<RITM sys_id>)` → `sc_item_option(sys_id IN ...)`；题目表 `item_option_new` 受 ACL（单条 404/批量 403）拿不到题目文本，只拼答案值。另发现 SN 编码查询 `numberXXX` 不带 `=` 是模糊匹配会命中不相关单（探查脚本坑，与生产无关——生产 query 由 window 拼接不带 number 条件）。
- 实现（三层）：
  1. 新子服务 `ticket_service_now_variable_service.py`（纯 HTTP 拼装，无 DB 无业务状态机，按工程边界独立文件）：`fetch_variables_text` 二段查询——先解析父单 sys_id（优先从主拉取记录 `request_item.link` 直取，缺失回查 SCTASK 详情一次），再 mtom 关联 + `sys_idIN` 批量取 value/order，按 (order, sys_id) 稳定排序拼行；任何失败 warning + 返回空串不阻断入库；GET-only 与主拉取护栏同语义。
  2. 主拉取服务 `ticket_service_now_pull_service.py`：白名单追加 13 键（close_code/close_notes/resolved_at/resolved_by/closed_at/closed_by/hold_reason/impact/urgency/severity/u_source_system/u_vendor_ticket_number/request_item/parent——其中 request_item 是变量兜底与 dot-walk 共用的引用源，parent 留配置映射）；`DEFAULT_FIELD_MAPPINGS` 加 `close_notes→stepReason`（复用既有 `sync_step_reason_comments` 幂等评论链路，非空才写）；`build_service_now_pull_sync_object` 加 `request_headers` 参数（sync_single_record 透传），描述兜底链升级为 sc_task 专属两段：description 空 → 父单变量 → short_description；`SNAPSHOT_HASH_FIELDS` 加 stepReason（close_notes 追加能触发重新入库，与 bitable 拉取 stepReasonHash 语义对齐）。
  3. stepReason 落模型走 Pydantic to_camel 别名自动映射（payload["stepReason"] → step_reason），`_resolve_field_text` 的读取顺序（模型属性→extra_data→映射快照→raw_payload）天然覆盖。
- 坑与设计取舍：①变量子服务失败语义=返回空串+warning 而非抛异常：描述兜底是"锦上添花"，失败应回退 short_description 而非让整单入库失败；②request_headers 用 `| None = None` 缺省，老调用方（既有测试桩/手工构造）零改动兼容，且 incident 表不触发变量查询（table==sc_task 门控）；③close_notes 默认映射但扩展字段不默认映射——解决说明是通用语义（已有评论链路承接），close_code→resolutionCode 这类映射目标语义需业务确认，留给 fieldMappings 配置；④哈希白名单加 stepReason 而非把 close_code 等都加进去：只有进入 payload 的映射结果才参与哈希，未映射的扩展字段不触发无意义更新。
- 验证：新增 `tests/test_ticket_service_now_variable.py` 8 用例（link 直取不回查/缺失回查/order 排序空值过滤/mtom 失败/option 失败/无 RITM 放弃）+ 主测试 3 用例（sc_task 变量兜底/无 headers 保持回退/close_notes→stepReason 含空值语义/哈希感知 close_notes），SN 拉取+变量+接单回写+对账 82 过；job 契约 17 过；ruff 改动文件零新增（全仓 484 为存量）。未做阿里云实测（本机无 SN 凭证直连，部署后以线上定时任务日志观察 variables_text_length 与 close_notes 评论入库为准）。
- 用户说明：ticket-sync-automation.md 6.6 节字段映射段重写（白名单扩展清单+两条新机制说明）；history.md 已记。
- 部署欠账：服务端重启 + Web 重建 dist；上线后建议观察 sc_task 空描述单（如 SCTASK000000674875）重拉一轮验证描述补全；Activity/评论仍需 SN 管理员授权 sys_journal_field（另：阿里云 commentSync.enabled 当前为 false）。

## [2026-12-10] FEAT | SN 回写/模块回填四配置项下拉化 + 预览报错透出目标表组合

- 背景与需求溯源：上一轮（同日 FEAT）只覆盖了回写映射表格两列；用户实测反馈四控件仍手输（回写段「反查字段」「对应内部字段」+ 模块回填段「工单号反查列」「系统模块列」），且读取表格字段报 `TableIdNotFound` 不知哪个组合错了（后经用户确认为换表后 appToken/tableId 配置错位，非代码 bug）。
- 实现：
  1. 预览服务段化：`preview_target_table_fields_services_async` 加 `section_key` 参数（bitableWriteback 默认 | bitableModuleBackfill），回填段覆盖只补 appToken/tableId 不走归一化（回填段无 valueType 结构）；非法段名 ValueError。
  2. 报错增强：飞书查询失败时 warning 日志+ValueError 透出实际生效的 appToken/tableId（含回退后的值），提示核对"两键须来自同一张表"+应用权限；controller ValueError→failure 而非 500（既有口径）。
  3. VO：`TicketSnowWritebackFieldPreviewModel` 加 `section_key`（Literal 枚举）与 `bitable_module_backfill` 覆盖段。
  4. 前端：`buildSnowWritebackPreviewPayload(sectionKey)` 分段构建载荷；index.vue 新增模块回填字段选项三态（options/loading/loaded）与 `handleSnowModuleBackfillFieldSelectVisibleChange`（下拉展开自动加载，照回写段先例）；TabSourcePull 四控件改 `el-select filterable allow-create`（反查字段/工单号反查列/系统模块列选项带飞书类型后缀，对应内部字段复用 el-option-group 分组）。
- 坑与设计取舍：①回填段与回写段运行时配置合并语义相同但结构不同（回填段配置归一化不含 fieldMappings），服务内分流处理而非强转归一化；②报错文案同时列出两键实际值，配置错位一眼可辨（本次 TableIdNotFound 即此类）；③「添加映射无响应」复核为非代码问题——读取按钮与添加按钮 disabled 条件完全相同（`!enabled`），读取能报错说明 enabled=true，代码链路 grep 全量核对无回归。
- 验证：新增 2 用例（回填段独立配置解析/非法段拒绝）共 10 过；SN 相关回归 79 过；ruff 改动文件全过；web build:prod 过。
- 用户说明：ticket-sync-automation.md 6.7/6.8 节配置表两处更新下拉说明；history.md 已记。
- 部署欠账：服务端重启 + Web 重建 dist。
## [2026-12-10] FEAT | SG 工单提取上平台（sgPull：OTRS 抓取 → 飞书目标表差集补录）

- 背景与需求溯源：原 sg 工单提取为独立脚本集（compare_ticket/read_ticket/sync_tickets.sh），硬编码 OTRS 账密与飞书 app_secret、无幂等护栏、无运行可观测性；用户需求"接入当前系统，功能迁移尽量不要破坏原逻辑"。技术路线实测定案：网关层阻断 SOAP（rpc.pl 502）与 REST（nph-genericinterface.pl 503 upstream termination）且账号无管理员权限，HTML 抓取为唯一可行路线；阿里云 ECS（47.108.62.91）实测登录/仪表盘分页/In Progress CSV 全通（TCP 71ms），部署环境无网络障碍。
- 实现（分层）：
  1. 配置段 sgPull（default/normalize_sg_otrs_pull_config 挂 merged 主流程）：连接（host/凭证绑定/超时）+ 限量（maxTickets/maxListingPages/maxRetries）+ target（appToken/tableId/ticketNoField/viewId，飞书凭证留空走 feishuAuth 继承）+ fieldMapping（16 列名默认与原脚本一致）+ merchantMap/priorityResponseMap/posRouting；dryRun 默认开。
  2. 会话子服务 `ticket_sg_otrs_session_service.py`：表单登录（ChallengeToken 随机化，服务端不校验）+ GCLB 固定值同款、cookie 进程内缓存 + 互斥双重检查重登、失效三口径探测（登录页 title/session invalid/DataTable 缺失）、is_transient_error/call_with_retry 重试原语（退避=delay×attempt，全链路共用）。
  3. 列表子服务 `ticket_sg_otrs_open_pull_service.py`：dashboard 0130-TicketOpen 分页（following_start_hit 防跳页漏页 + RemoveFilters=1）+ AgentTicketSearch CSV 补 In Progress + ticket_no 去重；行 href 解析真实 TicketID（原脚本详情侧只用"显示号-1"推算，存在错单风险，现 href 优先、n-1 仅兜底）。
  4. 详情子服务 `ticket_sg_otrs_detail_service.py`：Ticket Information label/value（[...] 截断取 title、Email 提取）、customer widget、article ID 四级优先发现、正文清洗（隐藏元素/块级断行/邮件头与签名特例）、图片 FileID 下载（base64 JSON 落盘改内存 bytes 语义等价）。
  5. 写入子服务 `ticket_sg_otrs_bitable_write_service.py`：全表工单号查重（不用视图过滤防 Site '-' 空商家行被视图隐藏重复补录——原脚本踩过的坑）、字段裁剪（可选列跳过/核心列中止）、单选选项补建（保留颜色+透传 property 其余键）、附件上传；notify 服务新增公开 `get_tenant_access_token` 与 `upload_bitable_attachment`（早期版本使用 `drive/v1/medias/upload`，后续改为官方素材接口 `drive/v1/medias/upload_all`，`parent_type=bitable_file`）。
  6. 主编排 `ticket_sg_otrs_sync_service.py`：compare→dryRun 拦截→限量截断（truncated_by_max_tickets）→逐单提取-映射-写入；掉登录自动重登重试一次；POS 模块选项建记录前 ensure。
  7. 字段映射纯函数 `util/ticket_sg_otrs_field_util.py` + 数据模型 `entity/vo/ticket_sg_otrs_vo.py`（dataclass，dict 仅飞书响应边界）；凭证解析新增公开方法 `CredentialResolveService.resolve_basic_auth_credentials_sync`（basic_auth 投影+域名白名单，避免跨类调私有方法）。
- 前端：来源与拉取页签新增"SG 提取"二级分组（摘要卡+设置弹窗形态：连接/限量/目标表/POS 路由）；useSyncConfig.js 默认值/回填/保存载荷三处同构（与后端 normalize 口径一致）。
- 任务：`pull_sg_otrs_ticket_sync` 注册 + 参数别名覆盖构建器 + docstring 契约；job_tasks.md 新增"SG 工单提取"小节。
- 坑与设计取舍：①feishu 附件上传走 im/v1/files 拿到的 file_key 不能用于 bitable 附件列（须 drive/v1/medias upload + parent_type=bitable_file）；②`query_bitable_fields` 受 viewId 过滤，ensure 选项时若配了 viewId 可能漏列（文档注明 viewId 建议留空）；③ POS 路由负责人 open_id 从硬编码改配置（ownerOpenId 留空不写负责人列，行为可关）；④不进本系统工单库——数据落点按"不破坏原逻辑"口径直接写目标表；⑤**编排层必须自行合并飞书凭证兜底链**（sgPull.target → bitableCommon → feishuAuth，复用 SN 回写 resolve_writeback_runtime_config 同款语义）——notify 服务不做继承，首版漏合并导致 dryRun 在查重步骤报"appId/appSecret 未配置"，已修（_resolve_target_config）。
- 验证：ruff 新增/改动文件全过（全仓 488 错误为 HEAD 存量）；uv sync 装 beautifulsoup4==4.13.5；全链路导入冒烟 + sgPull 归一化 + POS 独立词/误伤判定冒烟过；test_job_doc_contracts.py 17 过；相关回归 432 过；web build:prod 过（两轮，第二轮含凭证业务类型枚举）；服务器 ast 语法校验 + 部署后服务三进程 RUNNING + 线上新 hash 生效 + 首页/API 200；**阿里云 dryRun 全链路试跑通过**：OTRS 登录抓到 75 开放单（dashboard 75 + In Progress 23 去重）、feishuAuth 读目标表 13202 条工单号、差集 missed=0（与原脚本持续补录的现状一致）、凭证密文回读解密 ✓。
- 增量补充：凭证绑定新增 `ticket_sg_otrs_pull` 业务类型枚举（credential_vo.py 两处 Literal + 前端 sgCredentialOptions 选项组），不复用 SN 业务类型避免语义混淆。
- 用户说明：ticket-sync-automation.md 6.9 节；job_tasks.md"SG 工单提取"小节；history.md 已记。
- 部署：**已完成（2026-12-10 阿里云）**——scp 变更文件（首轮 13 + 增量 credential_vo/sync_service 两轮）+ uv sync（bs4 4.13.5）+ 前端 dist 替换（config.js 保留还原）+ supervisor 三件套两轮重启全绿；配置落库：凭证 credential_id=26（basic_auth，密文加密）、绑定 binding_id=23（ticket_sg_otrs_pull，域名限定 helpdesk）、任务 task_id=12（`pull_sg_otrs_ticket_sync`，cron 0 */2 * * *，**enabled=false 待用户页面启用**）、sys_config sgPull 段合并（enabled=true + dryRun=true + target=QWPrbe.../tblI4s...，appId/appSecret 留空走 feishuAuth）；备份在 /tmp/aliyun_bak_1210。配置/验证脚本留存 server/scripts/（setup_sg_otrs_pull.py 幂等可重跑 + verify_sg_otrs_pull.py）。
- 优化建议（后续）：查重走 iter_bitable_records 每页带 shared url 补齐，目标表 1.3 万行全表约 10 分钟——可给查重链路加 field_names 精简 + 跳过 hydration 的轻量拉取路径。
- 设计文档：wiki/features/ticket-sg-otrs-pull-design.md（含原脚本语义逐项对照表）。

## [2026-12-10] FEAT | SN 回写字段映射两列改下拉选择（表格列名读目标表 + 内部字段 ORM 分组）

- 背景与需求溯源：回写字段映射此前两列纯手输（表格列名/内部字段），用户不知道内部字段有哪些；多维表格拉取的字段映射已有"下拉+手输"先例（`preview_bitable_pull_fields` + `bitablePullFieldOptions` + `visible-change` 自动加载）。用户拍板：方案 C（内部字段 ORM 全量反射+按语义分组）、表格列名照多维拉取同款、接口放现有 sync controller 权限沿用 `ticket:sync:config:list`。
- 实现（四层）：
  1. 选项子服务 `ticket_snow_writeback_option_service.py`：`build_ticket_field_options` 反射 `Ticket.__table__.columns` 全 71 列（列名+中文 comment+DateTime/Date/Time 类型标记 isDatetime），按 COLUMN_GROUP_MAP 九组归类（基础/状态/人员/模块/版本/结论/时间/其他 + SN 扩展键 5 项白名单组）；`preview_target_table_fields_services_async` 按回写段配置预览目标表字段（复用公开化的 `resolve_writeback_runtime_config` + `query_bitable_fields_async`），返回 name/type/valueTypeSuggestion（飞书类型→写入类型建议映射）。
  2. 回写子服务公开化：`_resolve_runtime_config` → `resolve_writeback_runtime_config`（唯一调用方同步改名，无 shim）；按规范方法被跨文件调用必须公开命名。
  3. 接口两枚（Pydantic 契约，无裸 dict 入参）：`POST /sync/automation/snow-writeback/fields-preview`（请求模型 `TicketSnowWritebackFieldPreviewModel`：bitableWriteback/bitableCommon/feishuAuth 三段覆盖，空值回退库内配置；目标表未配置抛 ValueError 转 failure 提示）、`GET /sync/automation/snow-writeback/ticket-fields`（纯反射无 DB，run_in_threadpool 包装防阻塞）。
  4. 前端：api 函数加 `ticket.js`（index.vue 现有 sync API 都从 ticket.js 导入，sync.js 同名函数是历史重复定义未动）；index.vue 新增两组选项状态+加载/建议函数（下拉展开自动加载照抄 bitablePull 先例）；TabSourcePull 回写映射表格两列改 `el-select filterable allow-create`（表格列名选项带飞书类型后缀、内部字段 el-option-group 九组），「读取表格字段」按钮与"添加映射"并排，禁用联动沿用 `:disabled="!enabled"`。
- 写入类型建议口径：仅 `row.valueType` 为空时写入建议值，不覆盖用户已手动选定的类型（避免隐藏配置被主动覆盖）。
- 坑与设计取舍：①回写目标表 ≠ 多维拉取源表（回写独立 appToken/tableId），不能复用现有 `/bitable-pull/fields-preview`，须按 bitableWriteback 段构建新预览入口；②内部字段不只是 ORM 列——回写 `_read_ticket_field_value` 兜底读 extra_data 顶层键，下拉加 SN 扩展键组、allow-create 兜底自定义键；③预览失败（目标表/凭证未配）不阻塞手输兜底。
- 验证：新增 `tests/test_ticket_snow_writeback_option.py` 7 用例（分组全量/时间标记/运行时合并优先级/未配置报错/类型建议/覆盖合并）全过；回写+配置+SN 回归 76 过；ruff 改动文件全过（全仓 483 错误均为 HEAD 存量，逐一核对与改动文件无关）；web build:prod 过；冒烟验证选项构建 9 组 76 项。
- 用户说明：ticket-sync-automation.md 6.7 节新增"回写字段映射的下拉选择"段；history.md 已记。
- 部署欠账：服务端重启 + Web 重建 dist。

## [2026-12-09] FEAT | 工单人员映射槽位"人员池"负载均衡分配（ticketAssignments 池形态）

- 背景与需求溯源：三槽位（currentAssignee/firstLine/internalOwner）此前只支持静态单人选人（userId/email），无法表达"按模块分给一组人并按在手负载动态选人"。用户拍板口径（五点全锁定）：cap 上限是配置项（达上限退出+兜底人接管）、wait_user 计入负载、池成员限系统人员库、并发无锁可接受、已分配单不洗牌（负载只在派单瞬间算一次）。
- 实现（四层）：
  1. 配置结构：槽位双形态——{"mode":"pool",members,strategy,lowThreshold,highThreshold,cap,nonTerminalStatuses,fallback} 池形态或原 {"userId","email"} 静态形态；`_normalize_assignment_person_pool` 成员去重保序/阈值负数归 0/策略枚举兜底（least_pending 唯一策略）；规则保留判定升级 `_slot_has_value`（池形态看成员数，静态看 userId/email，空池规则剔除防无效求值）。
  2. 池选人服务 `ticket_assignment_pool_service.py`（独立子服务，按工程边界不塞主服务）：统计在手负载（DAO 计数）→ cap 剔除 → 分层随机（low 层→high 层→全剩余，random.choice）→ 剩余空走 fallback（复用静态解析）；未配兜底且剔除光返回 None 跳过；选人日志透出 loads/层内候选/命中层供审计。
  3. DAO：`TicketDao.count_pending_by_assignees`（group by current_assignee_id 计非终态数；内置六工作态默认清单可被配置覆盖；del_flag 过滤；空成员返回空）。
  4. 接线：`resolve_ticket_assignment_person` 头部判 `_is_assignment_pool_slot` 委托池服务——**输出结构与静态形态完全一致**，下游入库链路/replay_assignment_after_module_fill/分派通知零改动自动继承；循环导入规避：field_mapping 顶层只 import config_service 判形态，池服务内用 Bridge 延迟导入转发静态解析。
- 前端：槽位 radio-group 增第三态"人员池"→ 多选 UserSelect（组件已支持 multiple 无需改）+ 低/高阈值与手上限 input-number + 非终态清单文本列（保存层解析回数组去重）+ 兜底人二选一子表单；mode 切换首次进 pool 补默认结构（low=3/high=10/cap=0）；回填/保存 normalizeAssignmentSlot 双形态分流；样式 .assignment-pool-* 追加 sync-automation.css。
- 坑与设计取舍：①`_pick_by_tiers` 漏传 db 参数 NameError（单测抓住）；②池形态非终态清单默认空数组=选人时用 DAO 内置六态，扩展码（handle_one 等）须显式配置；③随机分层而非严格最少优先：阈值内随机分摊避免同负载者扎堆单人。
- 验证：新增 `tests/test_ticket_assignment_pool.py` 19 用例（归一化 6/DAO 计数 3/算法 8/接线 2，含真实 ORM 计数口径与 wait_user 计入验证）全过；人员映射+回填+回写+契约回归 86 过；ruff 全过；web build:prod 过。
- 用户说明：ticket-sync-automation.md 2.5 节"人员槽位双来源"扩为三来源（池算法四条细则）；history.md 已记。
- 部署欠账：服务端重启 + Web 重建 dist；配置示例（POS 池）：规则条件 contains(module_name,'POS') + currentAssignee 槽位切"人员池"选成员配 3/10/3+兜底人。
- 设计文档：wiki/features/ticket-assignment-rules.md 后续补池形态小节（本文档为主记录）。

## [2026-12-09] FEAT | SN 空模块工单回填（snowPull.bitableModuleBackfill，多维表格 → 系统）

- 背景与需求溯源：SN 直连单同步时部分单解析不出模块（阿里云 1813 条中 487 条空模块）；人工在飞书多维表格"系统模块"列修正后无法回流——bitablePull 的 skipNumberPrefixes 语义是**整条跳过**（`resolve_bitable_pull_conflict` 命中 INC/SCTASK 前缀直接 continue，防表格覆盖 SN 单），表格改 SN 单字段现有链路永远看不到。用户拍板：定时任务触发（30 分钟一轮）、首轮通知量接受（另配单次上限限流）、只补空不覆盖、解析不出不猜。
- 实现（四层）：
  1. 配置段：`snowPull.bitableModuleBackfill`（enabled 默认关/dryRun 默认开/appToken+tableId 留空回退 bitableCommon→feishuAuth/ticketNoField+moduleField 列名/maxTicketsPerRun 单次上限 0-500/replayAssignment 回填后补人）；default+normalize 照 bitableWriteback 先例挂进 snowPull 两处。
  2. 回填子服务 `ticket_snow_bitable_module_backfill_service.py`：一次性分页扫表（pageSize 500 只取两列建映射，非逐单反查控制 API 用量）→ 查 `module_id IS NULL AND ticket_no IN` 候选（500/批拆分、ticket_id 升序保证截断语义稳定）→ `resolve_module_by_ticket_modle` 解析（resolved 为空只记 warning 跳过绝不猜）→ 定向 UPDATE 只写模块三字段+extra_data 留痕键 `snow_bitable_module_backfill`，**WHERE 附加 module_id IS NULL 乐观守卫**（rowcount≠1 计 conflict 跳过，并发/人工已补不覆盖）→ replayAssignment 开启时调 `replay_assignment_after_module_fill`（12-03 AI 补模块重放先例）只补空处理人；dual-mode 门面（无循环 asyncio.run/有循环借线程）照回写服务手法。
  3. 定时任务：`backfill_service_now_module_from_bitable` 照 reconcile 模板（参数覆盖构建函数平铺/驼峰别名 + 统一 docstring 契约，契约测试 17 过）。
  4. 前端三处补键（11-30 保存回弹教训显式键列表实锤核查）：useSyncConfig.js 默认值/回填/保存 payload 三段 + TabSourcePull.vue 配置弹窗新增「SN 模块回填」区段卡片（开关/演练/appToken/tableId/两列名/上限/补人七控件，禁用联动 enabled）。
- 为什么直接写库不会被 SN 同步冲掉：SN 同步按快照哈希增量，extra_data 未变化整条跳过（12-03 实锤 AI 补模块不会被清），回填不碰快照哈希天然幂等安全。
- 坑与设计取舍：①测试桩 ticket_id 与内存 SQLite 自增 id 错位 → UPDATE 守卫打不中真实行误报 conflict，改用真实 ORM 全链路用例（顺带覆盖查询→解析→回填整链）；②Ticket.create_time 是 DateTime 列测试传字符串触发 StatementError；③同步读封装方法名是 `query_bitable_records`（无 _sync 后缀，异步版才带 _async 后缀）；④config_service 13 处 E501 为 HEAD 存量（行号逐一核对新段外，12-04 wiki 已记录同数），不顺手修。
- 验证：新增 `tests/test_ticket_snow_bitable_module_backfill.py` 17 用例（归一化/跳过口径/映射构建/真实 ORM 守卫/dryRun/不猜/上限/全链路留痕）全过；回归 SN 拉取+同步自动化+回写 63 过；job doc 契约 17 过；ruff 新文件全过；web build:prod 过。
- 用户说明：ticket-sync-automation.md 新增 6.8 节；job_tasks.md 新增「ServiceNow 空模块工单回填」小节；history.md 已记。
- 部署欠账：服务端重启 + Web 重建 dist + 任务管理登记任务（建议 30min）+ 配置页开启（先 dryRun 观察 unresolved 与解析准确率）。
- 设计文档：wiki/features/ticket-bitable-module-backfill.md。

## [2026-12-07] FIX | 飞书详情链接改 history 形式（飞书链接识别 # 截断致自动登录后回首页）

- 现象：飞书内点卡片链接自动登录成功但落首页，日志实锤 authUrl redirect=%2Findex（授权发起时目标已是 /index，守卫/回调/state 链路全部正常）。
- 根因：服务端推送的是 hash 形式链接（{base}/#/ticket/detail/{id}），飞书对纯文本消息里的裸链接做识别时在 # 处截断——webview 实际打开 https://host/（hash 全丢），SPA 兜到 /index 后才发起自动登录，redirect 自然是 /index。登录后 10:44:18 的请求全是 dashboard 接口、无任何 ticket 详情接口，闭环印证。
- 修复两件套：①TicketWebLinkUtil 路径模板改 history 形式（{base}/ticket/detail/{id}，无 #），飞书链接识别对普通路径 100% 可靠；②web/index.html 内联改写脚本扩展（与 oauth callback 改写同一先例）：/ticket/detail/{纯数字} 无 hash 时改写为 /#/ticket/detail/{id}，vue-router hash 路由正确命中详情页。
- 兼容性：卡片按钮 open_url 本就带完整 URL 不经文本识别不受影响；浏览器书签旧 hash 链接原样可用（有 hash 不触发改写）；caddy SPA 兜底已把非静态路径回 index.html，history 形式首次加载正常。
- 验证：build_ticket_detail_url 冒烟（合法 id 出 history 链接/非法/未配置返空）+ ruff 清零 + npm run build:prod 过 + dist/index.html 含 isTicketDetail 改写逻辑。
- 部署欠账：服务端重启（链接模板生效，影响后续新推送消息）+ Web 重建 dist（改写脚本，已本地构建好待 scp）；已推送出去的旧 hash 消息无法修复（消息已发出），点旧消息仍会回首页，新消息即正常。

## [2026-12-07] FIX | AI分析连接中断恢复链路：失败信封死循环收口

- 背景：一次服务重启后，pending_recovery 任务在恢复期限过期后仍每 3 分钟被恢复扫描"检测到补交结果，重新排队"空转（数十次），任务永不收敛。完整根因链：Agent Worker 实际执行成功（result.json 已落盘），但补交回传前的事件发送（进度旁路）抛"WebSocket 未连接"异常，客户端外层 except 把**整个响应包装成失败契约**写进 Redis 结果缓存；服务端恢复扫描用"缓存 key 是否存在"判定补交就位（失败信封也算存在）→ 反复重新排队，而执行入口只接受成功信封 → 任务仍处 pending_recovery 被"继续等待"拦下 → 排队分支在期限检查之前 return，期限检查永远走不到 → 死循环到缓存 TTL 结束。
- 改法（三处）：
  - 客户端（client_new/services/ticket_ai_analysis_service.py `_emit_event`）：事件发送加 try/except 兜底——事件是尽力而为的展示旁路，发送失败只留痕告警，不向上抛，杜绝同请求内的通信异常污染业务结果回传（业务结果真实性由独立的结果通道+先落盘后发送机制保证）；
  - 服务端恢复读取（ticket_ai_analysis_service.py 新增 `_inspect_agent_result_cache` 三态探测）：区分"成功信封（可写回）"与"存在缓存但非成功（不可写回）"，替代恢复扫描处的纯存在性检查；
  - 服务端恢复扫描（ticket_ai_recovery_service.py `_process_one_task`）：只有成功信封才重新排队，非成功缓存落入恢复期限检查，到期置败自动收尾；期限到期置败消息明确提示"Agent 侧可能已执行成功，可在 Agent 工作区对应任务目录查看 result.json 取回结果，或重新发起分析"，避免用户误以为从未执行而盲目重试重复消耗 token。
- 语义口径：`resume_pending_tasks`（服务启动恢复）对 created/running 任务保持原"缓存存在即重新排队"口径不变——该链路失败信封会走正常重派发（非 pending_recovery 等待态），无死循环风险；`_peek_agent_result_cache` 保留仅服务该场景。
- 验证：新增回归测试 9 例（三态探测 4 + 扫描决策 4 + 置败消息 1），恢复链路存量 3 文件 23 例全过；ruff 过；改动行无新增违规（client_new 文件 33 处存量违规与本次无关，基线对照确认）。
- 教训：①"缓存存在"≠"结果可用"，存在性检查用于决策前必须区分内容语义；②旁路通道（进度事件）异常绝不能进入主链路异常边界——外层 except 包装契约时要想清楚它兜住的是什么；③循环体中提前 return 的分支必须自查是否绕过了兜底终止条件（本次期限检查被排队分支短路）。

## [2026-12-07] FIX | Agent 响应补发失败保留重试（撤销一次性丢弃口径）

- 背景：断连待补交清单中"已发送过（sentAt）"的记录，补发（覆盖"send 成功但服务端半关闭未处理"竞态的兜底）失败一次就立即清除记录——连接刚建立不等于链路稳定，网络抖动一次就把兜底记录丢掉，此时结果只剩 Agent 本地工作区文件，平台上永远看不到。同日事故中该行为与恢复期限置败叠加，会彻底封死迟到结果回传窗口。
- 改法（client_new/server/agent_server.py `_flush_pending_responses`）：补发失败不再立即清除，保留记录并累计 retryCount 随后续重连继续补发；新增滞留上限 `PENDING_DELIVERY_STALE_HOURS=24`（辅助函数 `_record_stale_hours` 以 queuedAt 为起点），超过上限的记录无论成败路径统一按过期清除，防永久滞留（结果本体仍由 Agent 工作区 result.json 承载）。补发成功清除记录的原行为不变。
- 验证：test_agent_pending_response_delivery.py 8 例全过（新增补发失败保留、滞留清除 2 例，既有 4 处硬编码 queuedAt 固件改 now() 避免跨夜后误触滞留清理）；ruff 过（3 处存量违规非本次引入）。
- 坑：测试用例里 `_install_send_mock` 是"单次失败注入"（失败一次自动复位），两条记录场景第二条会发送成功——断言"全部保留"的用例必须用恒失败 mock；既有测试固件硬编码日期会随时间推移悄悄改变用例语义（24h 滞留口径下 2026-12-02 的 queuedAt 在 12-07 已是"超期"）。
- 部署：需 Agent 重打包（含此前 0051bee2 事件兜底），服务端无改动。

## [2026-12-07] FEAT | 飞书群消息/催办模板新增平台工单详情页链接变量

- 背景：用户要求给阿里云环境飞书群消息模板增加内部（平台）工单详情链接。排查发现链路绝大部分早已就绪：`TicketWebLinkUtil`（utils/ticket_web_link_util.py）+ 群推送变量 `platformTicketUrl`（`_build_group_ticket_variables` 同步/异步两版共用）+ AI 结果回帖卡片 `cardLinkSource=platform` + 催办 local 收集器行键 `platformDetailUrl`（同步/异步共 4 处）；真正缺口是 ①阿里云 env 没有 `WEB_BASE_URL`（变量渲染恒空串）②催办行模板构建方法（`_build_rows_markdown_with_template`）变量表没透出平台键 ③前端/文档无变量说明。
- 改法：
  - `ticket_sync_notify_service.py` `_build_rows_markdown_with_template` 变量表补 `platform_detail_url`/`platformDetailUrl`/`platform_detail_link`/`platformDetailLink`（空串时 link 渲染为空串，不兜底外部链接，与既有"两键独立"口径一致）；
  - 前端 `TabInboundFlow.vue` ⑧同步通知变量说明表补 `${platformTicketUrl}`、`TabNotifyTasks.vue` 催办明细行 placeholder 补平台变量提示；
  - 用户文档 `ticket_notification.md` 补群推送完整变量表 + 催办行模板变量说明；
  - 阿里云 `/home/xj/qtr/api/.env.dev` 追加 `WEB_BASE_URL='https://ticket.tinkerlab.top'`（备份 /tmp/env_dev_backup_20261207）。
- 语义口径（重要）：`${ticket_url}` 外部链接语义不变（SN/外部系统链接）；平台链接一律独立变量（snake/camel 双写），`WEB_BASE_URL` 未配置时为空串而非回退外部链接——回退语义只存在于催办 `detailUrl`（本地工单 URL 缺失回退飞书记录 URL），平台键不做兜底。
- 验证：本地 ruff 过 + 三组冒烟（行模板新变量渲染/空串场景、群推送变量构建、`WEB_BASE_URL` 配置后链接生成 `https://ticket.tinkerlab.top/#/ticket/detail/{id}`）；阿里云 scp 代码 + env + 重启 fastapi/celery-worker（重启前确认仅 1 条 pending_recovery 非执行中任务，用户拍板重启）+ dist 部署（config.js 保留核对一致）；阿里云端到端变量构建实测 `platformTicketUrl=https://ticket.tinkerlab.top/#/ticket/detail/2079195247770624` ✓，服务三进程全绿。
- 坑：服务器手动 python 导入 service 链会因 logs 目录 root 属主 PermissionError（应用以 root 跑、日志文件 root 属主），验证脚本改 `os.chdir('/tmp')` + 重指 `BASE_DIR` 规避；fastapi.err.log 的 ImportError 是 12-04 旧日志非本次产生（err 文件 mtime 12-04）。
- 追补（239da230）：用户反馈 ⑧群推送设置弹窗里找不到变量说明——首改只补了 ①同步通知卡片变量表，⑧弹窗内的 PromptButton 变量表/自动模板 placeholder/AI 回帖模板 placeholder 三处漏补；教训=同一配置页可能有多处模板输入口，变量说明要按"弹窗内帮助表+placeholder"逐处核对，文档更新≠页面内说明同步。已补齐并重部署 dist。
- 待办：阿里云群推送模板由用户在 ⑧工单群消息推送 设置弹窗自行加 `${platformTicketUrl}` 行（模板是用户数据不改配置库）；催办 bitable 数据源行无 ticket_id 不提供平台链接（设计内）。

## [2026-12-07] FIX | 工单列表搜索区恢复默认展开（撤销默认收起口径）

- 背景：12-05 把 showSearch 默认改 false（搜索区整区收起靠徽标感知），用户实际使用后要求恢复默认显示——"不要默认隐藏"。
- 改法：useTicketList.js showSearch 默认值 false→true 单行回退；搜索图标手动收起/展开能力与 activeFilterCount 过滤总数徽标保留不动（徽标在展开态也可确认过滤项数量）；12-06 手机端筛选栏精简（仅关键词外显）不受影响。
- 验证：npm run build:prod 通过（46.43s 无错）。
- 教训：整区隐藏类交互改动先真机体验再定稿；徽标感知机制（12-05 建）在本轮回退后继续保留，两套口径（搜索图标=全部生效条件、更多筛选按钮=仅折叠隐藏有值）文档已区分。
- 部署欠账：Web 重建 dist（已构建未发布）。

## [2026-12-06] FIX | 发起AI分析弹窗MCP默认值在详情弹窗场景恒为关（summary 接口漏注入）

- 背景：ac361e9e 修复"弹窗 MCP 默认值数据源错误"后用户实测仍默认关。逐层考证：前端 hook 逻辑正确（`ticketAutomationDefaults.aiMcpEnabled ?? config…`）、部署 dist 非旧构建（TicketDetailWithList chunk import 的 qt=Wt 已含新逻辑）、全局配置 `ticket.sync.automation` 的 logPullDefaults.aiMcpEnabled=true、全量详情接口 `/ticket/{id}` 实测注入 True——最后定位**弹窗实际读取的是轻量概览接口 `/ticket/{id}/summary`（getTicketSummary→TicketReadService.get_summary_async），该链路从未注入 ticketAutomationDefaults**，前端 hook 首选键落空后回退的旧数据源键也不存在→恒 false。教训：一个默认值注到"详情接口"不等于注到"弹窗用的接口"，前端消费面要按接口核对而非按页面推断。
- 改法（3 文件）：①ticket_read_service.py 新增 `_build_automation_defaults` 公共 helper（单一口径构造 `{"aiMcpEnabled": bool(...)}`），get_summary（同步 135 行区）与 get_summary_async（异步 373 行区）各补 try 注入（异常降级 False + warning，与 ticket_service 详情接口同模式）；②ticket_read_vo.py `TicketSummaryModel` 增 `ticket_automation_defaults: dict|None`（驼峰序列化已验证）；③ticket_service.py 详情接口两处改为复用同一 helper（消重复口径）。
- 依赖方向：read_service → sync_config_service 单向 import，已核实 sync_config_service 不反向依赖 read_service，无循环导入。
- 验证：ruff 全过；uv run 冒烟（helper True/False 口径、model_validate 接受新字段、by_alias 序列化键名 camelCase 正确）；阿里云实测定案用（登录 panda→curl /summary 返回 ticketAutomationDefaults=None 复现根因）。
- 部署：仅服务端重启（无前端/Agent 改动）；web/public/docs/ticket_ai_analysis.md 已补"默认值数据源"说明 + history.md 一句话条目。

## [2026-12-06] FEATURE | uni-app 端飞书三方登录（webview 拦截回调）

- 背景：uni-app 移动端只有账密登录，token 过期需反复手输；后端三方登录链路（/oauth/authUrl、/oauth/login）现成，缺 App 端壳。
- 改法（app/ 4 文件）：①api/oauth.js 新建：getOauthAuthUrl/loginByOauth 用 uni.request 直连（与 auth.js login 同口径：sslVerify:false+90s 超时+token/msg 顶层取用）；②auth.js 的 buildServerUrl 加 export（oauth.js 复用同一地址口径，原本是文件内私有函数）；③新页 pages/login/oauth-webview.vue：App 端 $getAppWebview().children()[0].overrideUrlLoading({mode:'reject',match:'.*'}) 拦截一切导航，URL 命中 /oauth/callback/* 且带 code 时提取 code/state 调 /oauth/login，非回调 URL 用 childWebview.loadUrl(targetUrl) 显式放行；④login.vue 加「飞书登录」描边按钮：地址校验→setServerUrl→取 authUrl→navigateTo 事件通道传 authUrl/provider。
- 登录成功落库与账密完全一致：removePendingToken/setToken→getUserInfo（permissions 并入快照）→saveServerEntry→reLaunch 首页；失败 toast 后端文案回登录页（state 5min 一次性，中途返回无副作用）。H5 端退化轮询 iframe（跨域多半取不到，用户兜底账密登录）。
- 关键点：①overrideUrlLoading reject 模式默认全拦，授权页自身跳转（二维码页/确认页）也进拦截器，必须对非回调 URL 显式 loadUrl 放行，否则卡在第一屏；②callbackConsumed 防重入（一次授权只许换一次 token）；③不复用 intranet/webview-container（那边承载标题栏/UA切换/代登录注入重能力，这边只要导航拦截，职责不同独立页面更简单）；④App 包 UA 无 lark，免登码 /oauth/larkLogin 不适用，走标准授权码流程；⑤pages.json 注册新页（默认导航栏即可，标题"三方登录"）。
- 验证：npm run build:app 通过；真机待验（飞书开放平台应用重定向 URL 二期已配过平台回调地址）。
- 部署欠账：App 重新打包（用户自行云打包/本地打包安装）；无服务端改动。

## [2026-12-06] FEATURE | 移动端App（uni-app）AI任务详情分析结果概览化

- 背景：此前"AI分析记录详情概览化"一期二期只覆盖了 web 端（CollabTab 弹窗+任务原文弹窗），用户反馈手机 APP 里仍是原始 JSON——根因是排查时漏查了仓库根目录的 `app/`（uni-app 工程，AGENTS.md 项目结构清单未列），真 APP=uni-app 打包的安卓端，工单详情页 `app/src/pages/ticket/detail.vue`（3600+行单文件）的「AI 任务详情」弹层用的是任务列表接口行数据（promptText/rawOutput/analysisResult 大列直下发），分析结果段=JSON.stringify dump 纯文本。教训：**项目结构以实际 ls 根目录为准，配置清单不是全量事实**。
- 改法（单文件 3 处）：①模板「分析结果」段改结构化概览：主结论三字段（摘要/根因/解决方案）平铺（左色条中文标题）+ 7 组折叠分组（v-if+点击切换，无内容组不渲染）+ 段尾「原始JSON」折叠项兜底；②script 补 AI_OV_FIELD_LABELS/AI_OV_MAIN_KEYS/AI_OV_EXTRA_SECTION_DEFS 常量（与 web AiAnalysisResultOverview 组件同一套字段口径）、aiResultOverview computed（字符串形态 JSON.parse 兜底、驼峰键回退兼容、空字段过滤）、toggleAiOvSection 切换函数（aiOvOpenSections ref 收集展开组，'__raw__' 代表原始JSON段，openAiTaskDetail 打开时重置）；③样式补 ai-ov-* 系列（rpx 单位，色条/折叠头/条目标签）。
- 与 web 端差异：uni-app 无 Markdown 渲染组件，AI 输出按纯文本展示（##/- 等符号原样，selectable 长按可复制），不引入 md 解析依赖（H5 包体积敏感）；复制按钮仍复制完整 JSON 排障不回退。
- 验证：`npm run build:h5` 通过，概览文案确认进产物 `dist/build/h5/assets/pages-ticket-detail.*.js`。
- 部署欠账：App 重新打包（用户自行执行）；web/dist 与服务端无需动。
- 遗留：uni-app 端无 Markdown 渲染，长 Markdown 表格只能纯文本看，后续可评估轻量 md→纯文本预处理（表格转对齐文本）。

## [2026-12-06] FEATURE | 飞书内点卡片链接自动登录+回跳目标随 state 暂存

- 背景：飞书 webview 只对应用主页地址注入免登码，卡片/聊天里的普通链接（/article/detail/xxx）落地无 code 免登失效；且真机实测（阿里云日志交叉验证）飞书授权域往返后 sessionStorage 暂存丢失，OAuth 登录成功后固定回首页（账密登录路径正常续接，唯 OAuth 路径断）。
- 方案定案（A+B 合并）：①回跳目标改由 OAuth state 承载（Redis 5min TTL，跨整页跳转必存活）替代 sessionStorage 主通道；②守卫检测飞书 UA 未登录时自动发起授权（已授权过则飞书静默放行带 code 直回）；③回调页登录成功自动跳转（有明确回跳目标时隐藏"进入系统"按钮）。
- 后端改法（3 文件）：①state 值从纯 provider 字符串改 JSON（provider+redirect），consume_auth_state 返回 (bool, redirect) 元组并兼容旧版纯渠道值（历史 5min TTL 内的存量 state 不断链）；②新增 sanitize_redirect_target/extract_redirect_from_url（仅放行站内路径防开放跳转；from_url 兜底解析最后一个 redirect 参数并 unquote）；③login_by_oauth 返回 (token, redirect)，authUrl 接口新增 redirect query 参数，/oauth/login 响应顶层透出 redirect（OAuthLoginModel 新增 from_url 可选字段）。
- 前端改法（4 文件）：①新增 utils/oauthAutoLogin.js（isLarkWebview/防死循环标记三件套/shouldAutoOauthLogin）；②permission.js 守卫未登录分支插入 tryAutoOauthRedirect：标记先行+state 与 sessionStorage 双写回跳目标+authUrl 失败回落登录页（标记已打不会死循环）；③oauthCallback 登录成功分支 res.redirect 优先→stash 兜底→自动 replace（绑定分支保持手动确认），sanitizeRedirectTarget 剥离自动发起场景混入的 code/state 参数；④login.vue handleOauthLogin 传 redirect 参数+三条成功路径清自动发起标记。
- 坑：consume_auth_state 改元组后 bind_oauth 的 `if not await consume(...)` 布尔判断对 (False,'') 恒 False→绑定 state 校验形同虚设（测试抓住，DID NOT RAISE）；返回值语义变化的所有调用方必须同步改判定式，契约测试只覆盖同步版的坑再次印证。
- 验证：test_oauth_login_service.py 39 passed（新增 state 带 redirect/外部地址清洗/旧版兼容/from_url 解析 5 用例）+ ruff 清零 + vite build 通过。
- 部署欠账：服务端重启 + Web 重建 dist；真机终验待做（飞书内点卡片链接应直达详情页）。

## [2026-12-06] FEATURE | AI分析记录详情弹窗"分析概览"友好视图（纯前端）

- 背景：用户反馈工单详情页「AI分析」tab 的记录「查看详情」弹窗只有 attachments 原始 JSON dump（`<pre>{{ JSON.stringify(attachments, null, 2) }}</pre>`），人工不可读；web 桌面概览 tab 已有结构化字段渲染先例，本次把记录详情弹窗对齐为阅读友好形态。
- 改法（前端 2 文件）：① 新增公共组件 `web/src/components/common/AiAnalysisResultOverview.vue`：消费消息 `attachments = { taskStatus, taskId, errorMessage?, result? }`，渲染 状态行（终态tag+置信度+版本/分支）→ 失败原因 el-alert → 主结论三字段（analysis_summary/root_cause/fix_suggestion，中文标题+左侧色条，平铺）→ 7 组折叠分组（风险/预防后续/症状排查/证据/相似案例/补充建议/相关文件函数，el-collapse 默认全收、空组隐藏），全部经 MarkdownView 渲染；数组字段拼 `- item` 列表（与桌面任务原文弹窗白名单 `analysisResultDisplayFields` 同口径）；字段标题 snake_case→中文映射表 FIELD_LABELS。② `TicketDetailCollabTab.vue` 详情弹窗改双页签：overview（默认，新组件）+ raw（原 JSON dump 原样保留兜底）；新增 detailDialogTab/detailDialogItem 状态，openMessageDetail 每次打开回 overview；无 attachments 的消息兜底显示正文。
- 设计取舍：①默认平铺只放 3 个核心结论字段——移动端弹窗高度有限，阅读优先级分层；②空字段整块隐藏而非显示"-"——桌面 descriptions 的占位形态在移动端浪费版面；③原始JSON页签保留而非删除——排障习惯不回退，且失败/历史消息无 result 时需要原始数据；④不动后端——result 载荷字段已齐全，纯前端改渲染层，部署仅 dist。
- 验证：`npm run build:prod` 通过（44s），新组件文案确认进产物（TicketDetailCollabTab.chunk）；项目无 eslint 配置（v9 无 flat config 跳过 lint）。
- 部署欠账：Web 重建 dist（本次已构建未发布）。
- 二期（已实施）：桌面任务原文弹窗「分析结果」页签（TicketDetailWithList.vue）切换到同一概览组件——旧 `analysisResultDisplayFields` 白名单 computed+英文字段名标题+旧样式类删除；组件补 `showMeta` prop（任务弹窗顶部 descriptions/el-alert 已展示状态与失败原因，传 `:show-meta="false"` 且不传 errorMessage 避免重复展示）；attachments 形态包装 `{ taskStatus: 任务status兜底success, result: analysisResult }`。

## [2026-12-06] FEATURE | 仓库映射缺失自动派生（方案A，默认关）

- 背景：INC00002369255 在阿里云发起 AI 分析报"未找到可用的项目版本仓库映射"——阿里云映射表缺 1.4.1.6（prod 有 mapping 2078195575274496→wemn_vender_master_1.4.1.4，阿里云只有 7 条其他版本）。用户问"不是有自动获取分支吗"——厘清两层机制职责：智能匹配（方案A）是"映射已存在且分支留空"时按 versionKey 解析分支；映射记录本身（项目×版本→仓库）是人工配置事实，无自动创建。用户拍板方案A：发起分析时映射缺失→按同项目既有映射自动派生+智能匹配回填分支，带护栏默认关。
- 改法（后端 2 文件+前端 2 文件）：① 配置键 `logPullDefaults.autoCreateRepoMapping`（默认 False）+`autoCreateRepoMappingMaxPerProject`（1~50 默认 3），default_sync_config+normalize_sync_config 两处；② 核心方法 `_try_auto_create_mapping[_async]`（同步/异步双变体）：前置条件链（开关→有项目→同项目 enabled 映射取最新 repo_url→单项目 auto: 计数上限→唯一键预检）→`_build_auto_mapping_candidate`（repo_url 抄源映射并复用 `_normalize_mapping_repo_url` 协议归一、branch 留空、local/workspace/command 全空走 Agent 默认、remark=`auto: 发起AI分析自动派生 | version=xx | source_mapping_id=xx`、create_by=system(auto)）→IntegrityError 撞唯一键回滚回查幂等；③ 三条链路接线：同步 create（4071）、异步 create（7463）、同步 retry `_process_task`（5683）——resolve 失败后尝试派生，成功继续执行；create 链提交消息附注"已按同项目既有映射自动创建版本 x 的仓库映射（分支留空，将由智能匹配自动解析）"；④ 前端同步自动化页 logPullDefaults 卡新增开关+上限输入框（useSyncConfig defaults/normalize/payload 三处同步）。
- 设计取舍：①分支留空而非猜分支——智能匹配是现成能力且失败显式失败（resolved 回传留痕），猜错分支会静默分析错代码；②只按需派生不做批量预建——需求来自"发起被拦"，避免灌水；③上限按 remark like 'auto:%' 计数——软约束防版本混乱项目；④enabled=1 直接可用与手工同权——用户在列表可改可停，回滚=关开关或停用记录。
- 坑：①`_normalize_mapping_repo_url` 是类内既有方法（7263 行），不用新建 util（最初误写 function 内 import 不存在的模块，ruff 前自查发现）；②重试链路 `_process_task` 的 version_key 查询在 `_process_recovered_success`（5506 行）——**跨函数**，F821 被 ruff 拦住，改在调用处现查 `cls._get_version_key(db, task.version_id)`（教训：行号邻近≠同函数，跨函数引用 ruff 必拦）；③ticket_sync_config_service 13 个 E501 全存量（stash 对照实锤，我零新增）。
- 验证：ruff 改动文件零新增错误；pytest ticket 全量 1175 passed（排除 dev 库超时环境性失败）；`npm run build:prod` 通过（45.62s）。
- 部署欠账：服务端重启 + dist；**需在页面开启开关才生效**（默认关保持存量拦截口径）；阿里云开开关后 INC00002369255（1.4.1.6）即可直接发起分析。
- 遗留：智能匹配对"1.3.9.7→分支1.3.9.5""1.4.0.x 通配分支"类特例可能命中失败（显式失败可人工补），文档已注明。

## [2026-12-06] FEATURE | 工单列表移动端精简：筛选栏仅关键词外显+齿轮隐藏、工具栏收进更多下拉

- 背景：用户拍板口径——昨日实施的"搜索区整区默认收起"在手机端展开后仍太宽；改为手机端筛选栏固定精简（仅关键词外显），工具栏也精简（新增+更多）；外显设置是 PC 口径，齿轮在手机端隐藏（用户拍板，不加说明文案）。
- 改法（纯前端 index.vue 单文件）：① isMoreFilterVisible 加 isMobile 分支——手机端仅 keyword 外显、忽略 pinnedFilters（配置值原样保留不清空，切回 PC 恢复，符合"隐藏字段不得主动清空"规则）；② 齿轮 tooltip/button 加 v-if=!isMobile；③ 工具栏模板拆 isMobile 两分支：手机只渲染 新增+更多下拉（导入/导出/问题实例管理/列设置新增 openImport/openExport/openIssueManagement/openColumnConfig 四个 command 收进下拉，v-hasPermi 原样保留），PC 分支原样平铺；handleToolbarMoreCommand 的 handlers 表补齐 4 个新 command。
- 坑与细节：① 手机下拉的批量操作项复用 PC 的 needSelection 前置校验（未勾选点批量项弹提示）；② openColumnConfig 无权限指令（PC 端列设置按钮同样无），口径一致；③ activeFilterCount 徽标口径不变（统计全部生效条件含手机端隐藏的）。
- 验证：npm run build:prod 通过（46s 无错）；手机真机视觉未实测。
- 部署欠账：Web 重建 dist（本次已构建未发布）。

## [2026-12-06] FIX+FEATURE | MCP开关默认值数据源修复+追问MCP三态开关

- 背景：用户截图阿里云（已部署五件套）"发起AI分析"弹窗 MCP 自助取证仍为关。排查发现 ③ 接线接错数据源：前端 `buildTicketAiPreferenceDefaults` 读 `detail.extraData.ticket_automation.log_pull_config.aiMcpEnabled`，但后端写入 extraData 的 `ticket_automation.log_pull_config` 只装拉取提示参数（vendorId/storeId/posNo 等，`ticket_remote_sync_service.py:197`），全局开关真身在 sys_config `logPullDefaults.aiMcpEnabled`，从不进工单 extraData → 前端恒读 undefined → 默认恒为关。阿里云实核截图工单 INC00002369895：`ticketAutomation` 键只有 `notifyConfig`。实测没暴露的原因：E2E 脚本显式传 `mcp_enabled=True` 绕过了前端默认值链路（教训：前端默认值链路要用真实详情接口数据验证，直调服务只验后端语义）。
- 改法（后端 2 文件+前端 2 文件）：① 详情接口注入 `ticketAutomationDefaults.aiMcpEnabled`（读全局 `logPullDefaults`，仅此键不注 Agent/Provider——全局 aiAgentCode 在阿里云指向僵尸行，注入会误导默认选择；异步 `get_ticket_detail_services`/同步 `get_ticket_detail_services_sync` 两处，异常只告警不阻断详情）；② hook 数据源改 `detail.ticketAutomationDefaults.aiMcpEnabled ?? 旧键兜底`；③ 追问弹窗补 MCP 三态下拉（沿用上轮/开启/关闭）：`TicketMessageCreateModel.mcp_enabled: bool|None`（None=不传沿用后端继承），`ticket_service.py` 同步/异步两处 AI 请求构造透传 `mcpEnabled=message_object.mcp_enabled`（后端 `_resolve_inherit_mcp_enabled` 本就支持 None 继承，本轮只补 UI+透传）；前端表单 `mcpEnabled: undefined` 三态，提交时 undefined 不传字段（显式 true/false 才传）。
- 验证：ruff 改动文件全过；pytest ticket 全量 1175 passed（排除连 dev 库超时的环境性失败）；`npm run build:prod` 通过。
- 部署欠账：服务端重启 + Web 重建 dist（阿里云+prod）。
- 遗留：追问开关的端到端真机验证（发起一次追问看快照落库 mcpEnabled）待部署后补。

## [2026-12-06] FIX+FEATURE | AI分析链路五件套：评论图片识别解耦+入站旁路识别+MCP开关继承+预算配置化+商家参数示例注入

- 背景：INC00002369255（SCO单价12%off）两轮 AI 分析暴露五个问题——①群里 9 张研发贴的促销回包截图全部 `[图片（未识别）]`（评论图片识别被整体跳过）；②手动 forceRefresh 追问时 `mcpEnabled=None` 丢开关，AI 想自助取证调不了 MCP；③POS 拉取预算硬编码 5 次，多机台×多类日志正常取证就撞限；④小票号解析规则/离线判定/路径策略全靠用户手写进额外说明；⑤`parameterExamples` 只服务前端弹窗不进 AI 上下文。
- 根因（C1）：`ticket_ai_analysis_service.py` 同步创建链路把评论时间线的 `include_image_text` 耦合在"工单附件识别文本非空"上（`bool(ticket_image_info_text)`）——SN 渠道工单本体无 bitable 图片段 → 附件文本恒空 → 评论识别编排整体跳过。异步链路（`_resolve_image_info_for_analysis_async`）本来就用开关判定，无此 bug（同步有异步无的通病又一次实例）。
- 改法（后端 6 文件+前端 4 文件）：① `include_image_text` 改由 `enabled and injectIntoAnalysis` 决定，与附件文本解耦；② 识别服务新增 `recognize_comment_image_on_ingest_async`（NullPool 桥接会话+`Semaphore(2)` 并发闸门+开关短路秒回），消息同步 `handle_feishu_message_event_async` 在 commit 后对 created/updated 且带图评论 fire-and-forget 投递（`asyncio.create_task` 跑在派发循环专属 loop 上，异常只告警绝不影响入库）；`recognizeOnIngest` 从死键变真开关（前端 TabInboundFlow 设置弹窗补开关控件）；③ 请求模型 `mcp_enabled` 改 `bool|None`（None=未传），新增 `_resolve_inherit_mcp_enabled[_async]`（显式传值优先，未传读 `TicketAiDao.get_latest_task_by_ticket_id` 快照），同步/异步两条创建链路接线；前端弹窗默认值取 `buildTicketAiPreferenceDefaults` 新增的 `aiMcpEnabled`（来源自动化配置）；④ 预算收进 `logPullDefaults.mcpPosPullMaxPerTask`（归一化 1~100 默认 20），controller 校验与分析服务下发 Agent 工具描述两处消费点同口径读配置（缺失退回类常量兜底），前端 index.vue 补输入框（仅 autoAiEnabled+aiMcpEnabled 开启时显示）；⑤ 新增 `_build_vendor_log_hint_text[_async]`（项目→vendor_map→商家名+parameterExamples 全量），`_build_prompt` 新增 `vendor_log_hint_text` 参数与「商家日志拉取参数示例」区块（空串不产生该段、指纹不变），同步/异步创建链路接线并落 context 快照（`vendorLogHintText`）。
- 设计取舍：①入站识别选 fire-and-forget 而非内联——消息派发消费协程是单消费者串行（MAX_QUEUE_SIZE=1000），内联 120s/张的视觉调用会把整群消息拖住；②双层识别（入站+分析懒识别）靠 content_key+prompt_hash 缓存天然防重，无需额外去重协调；③parameterExamples 全量注入不按商家过滤——示例配置本就单点维护且量小（prod 21 条），先保正确性，按商家分组留作后续；④mcp_enabled 用 None 哨兵而非默认 True——保持"显式传值优先"语义兼容自动化链路（自动化仍由 aiMcpEnabled 决定）。
- 坑：①controller 里 `cls._resolve_pos_pull_budget_async` 写成了模块函数却用 cls 调用（NameError 级），改直接调模块函数；②新增 logger import 与既有 import 重复（F811），删新加行；③两处 PERF401（for-append）改 extend；④冒烟脚本用模块级访问类常量报 AttributeError——常量在 `TicketAiAnalysisService` 类上。
- 验证：ruff 全过（改动文件）；pytest 全量 ticket 相关 1177 passed（唯一失败 test_ticket_feishu_event_dispatch_engine 是连内网 dev 库超时的环境性失败，与改动无关）；`npm run build:prod` 通过；冒烟确认四个新方法/配置键存在且归一化钳制（invalid→20、150→100）正确。
- 部署欠账：服务端重启 + Web 重建 dist；阿里云环境同步部署；诊断配置的 playbook/identifier 条目（小票号规则+离线排查 SOP）由用户在页面维护（内容已在会话中给出，不入代码库）。
- 遗留：②入站识别的飞书图片下载走 resources 接口（comment_message 链路现成）未单独实测新图；③商家示例注入后 prompt token 增量（约数百字符）对指纹与注意力的影响待观察一轮真实分析；④预算计数口径仍按工单总次数（未改组合去重），多机台大场景若再撞限再议。

- 背景：用户反馈三处——①详情页标题占位太多（要求单行不换行）；②手机上"展开信息"按钮页内展开体验差，希望改成 App 式弹窗看全部信息；③列表页搜索项希望默认收起、顶部按过滤数提示、移动端操作列收纳为三点。
- 改法（纯前端 5 文件）：① TicketDetailView 标题加 white-space:nowrap + text-overflow:ellipsis 单行省略；② 手机模式"展开信息"按钮废弃，改「详细信息」全屏 el-dialog（column=1 descriptions 含工单编号/标题全字段，弹窗 footer 带刷新），页面主体直接从描述区开始；③ useTicketList.showSearch 默认 false（整个搜索区收起，点 RightToolbar 搜索图标展开）+ index.vue 新增 activeFilterCount（MORE_FILTER_META 全量 isFilterValueActive 计数，与 moreFilterActiveCount 的"仅折叠隐藏"口径区分）+ RightToolbar 加可选 badge prop（el-badge 包搜索按钮，不传零影响其他 17 处调用方）；④ ticket/index.vue 操作列 isMobile 分支：width 60、单个 MoreFilled dropdown 收纳详情/编辑/指派/流转+原更多三项（dropdown-item v-hasPermi 有既有先例），PC 分支原样保留；isMobile 用 useIsMobile 统一 hook。
- 坑与细节：① RightToolbar 是公共组件，badge 必须做成可选 prop 默认 0，避免影响其他页面；② 徽标两个口径并存——搜索图标=全部生效条件数（新），展开更多筛选按钮=仅被折叠隐藏且有值数（旧），文档已明确区分；③ showSearch 默认 false 对 standaloneDetailMode 无影响（该模式整个列表 template 不渲染）。
- 验证：npm run build:prod 通过（43.88s 无错）；手机真机视觉未实测（同前次风险）。
- 部署欠账：Web 重建 dist。

## [2026-12-05] FEATURE | SN 工单状态复写保护（状态文本变更守卫）+ SN 侧状态展示补偿

- 背景：SN 拉取的快照去重基于 17 字段白名单（SNAPSHOT_HASH_FIELDS，标题/描述/人员/模块/时间等），任一字段变化都会重新入库且状态被无条件覆写（merge_external_text_fields 中 detected.status 有值即覆盖）——内部人工改过状态后，一次无关字段同步就把状态打回 SN 映射值（复写）。而 SN 状态映射只覆盖内部状态的一部分，SN 侧状态文本没变时内部状态不应被打回。
- 方案（一期守卫）：只有 SN 侧状态文本相对上次同步变化时才覆写内部状态。判定数据全部现库已有、零新表新列：本次文本=sync_object.extra_data.external_field_mapping.ticketStatus（SN 拉取构建 sync_object 时原样写入），上次文本=ticket.extra_data.external_field_mapping.ticketStatus（上次同步沉淀）。两侧均非空且相等→拦截；任一侧为空（首次/老数据/配置移除 state 映射）→保守放行；不等→SN 状态真变（关闭/取消）→放行覆盖。
- 实现（新子服务 + 三处接线）：新建 `ticket_sync_status_guard_service.py`（独立子服务，evaluate_main_flow/evaluate_reconcile_flow/build_reconcile_audit_patch + StatusGuardDecision dataclass，符合作用域归类规范）。① 主链路：build_upsert_payload 入口（incoming extra_data 合并**之前**——合并后读只能读到本次值，守卫失效，这是实现唯一易翻车点）判定；拦截时 merge_detected 剔除 status 键 + payload["status"] 显式回填库内值（payload 初值取了 sync_object.status 顶层别名，必须回填；回填后 from==to，apply_status_time_fields 不推进时间字段）；审计写 external_sync.statusGuard（判定依据/拦截原因/两侧文本）。② 对账链路：_apply_legacy_final_status 在终态名单命中后加守卫（lastSnState 沉淀比较，legacy 单上次文本来自 bitable 与 SN 不可比所以单独沉淀）；_apply_direct_status_update 增加 sn_state_text 参数沉淀 lastSnState（拦截场景也要沉淀保证口径连续，由调用方在 dryRun/skip 前算好传入）。③ 场景门控：守卫只作用于 sync_scene=snow_pull，external_sync/bitable_pull/remote_pull 完全不受影响（对齐"哪条链路的问题哪条链路修"）。
- 一期补偿（展示位）：详情接口 _decorate_ticket_item 透出 externalStatusText（external_field_mapping.ticketStatus）与 externalStatusGuard（kept/reason/incomingStatusText）；列表详情弹窗状态标签旁加"SN: 文本"小标签+tooltip（拦截过时说明已保留内部状态），独立详情页顶部 meta 同款小标签。让"内部改过但 SN 还没变"的漂移可见。
- 测试：新建 test_ticket_sync_status_guard.py 15 用例（主链路 6 + 对账 4 + 审计补丁 2 + payload 级回归 3：状态保留且其他字段照常更新/文本变化正常覆盖/非 snow 场景不受影响）；test_ticket_service_now_reconcile.py 补守卫拦截回归（mock DAO 回查）。注意 dry-run 单测传 db=None，守卫判定处做了 db 可用性防御（生产恒有 db）。全部 64 passed + 拉取/对账/映射边界回归 118 passed；改动文件 ruff 干净。
- 部署欠账：服务端重启 + Web 重建 dist（无 SQL、无配置变更、无 Agent 改动）。
- 剩余风险：① 守卫保留期间 SN 非终态真实流转（如 In Progress→On Hold）不体现在内部状态（设计内取舍，SN 侧状态小标签补偿可见性）；② 上次文本为空的老数据首轮同步仍会覆盖一次（之后沉淀完成即受保护）；③ 对账守卫回查 candidate 每单多一次 get_ticket_by_id_sync 查询（单量=候选状态白名单内 legacy 单，量级可控）。
- 二期候选（未实施）：内部→SN 状态回写闭环（复用 bitableWriteback 先例），仅可逆映射状态开启+防环；本期不做。

## [2026-12-05] FEATURE | 工单详情页手机模式（飞书内打开）+ 三方登录回跳原页 + 平台详情链接下发

- 背景：飞书三方登录二期上线后，工单详情页会在飞书手机 WebView 内打开（宽约 375~430px），原 PC 布局错乱不可用。方案已与用户确认：独立详情路由页（/ticket/detail/:id）作为手机入口做适配，列表页全屏弹窗版（3188 行、约 20 个弹窗）不做手机适配；同时打通登录回跳与链接下发。
- 前端适配（4 文件）：① 新增 `views/ticket/hooks/useIsMobile.js`——独立详情页不在 Layout 内，全局 appStore.device 恒为 desktop 不可依赖，用 @vueuse useWindowSize 自判，断点 768 对齐项目内 @media 惯例（注意与 Layout 的 992 断点是两套口径，前者管业务页手机适配、后者管侧边栏抽屉化）；② TicketDetailView：descriptions 列数 isMobile?1:3 + 手机默认收起点按钮展开、标题 meta 加 word-break、768 断点收窄留白/字号、tab nav 允许横滑；③ CollabTab 详情弹窗与 SuggestedReplyDialog 改 v-bind attrs 模式（手机 fullscreen / PC 原宽，沿用 syncAutomation configDialogAttrs 先例）；④ 概览 tab 原本已是 :xs=24 :lg=12 无需改。
- 登录回跳（纯前端，sessionStorage 方案）：三方授权整页跳转走后端固定 redirect_uri，URL 带不回原目标。登录页跳授权前把 redirect 存 sessionStorage（键 oauth_pending_redirect），回调页/免登/账密登录成功时按「URL redirect 参数 > 暂存值 > 首页」优先级消费；回调页消费时仅放行站内相对路径（拒 // 开头）防注入；授权跳转失败与免登失败均清理/保留暂存的取舍已在注释说明。守卫原本就带 ?redirect=，无需改。
- 链接下发（服务端）：AppSettings 新增 web_base_url（env 键 WEB_BASE_URL，默认空=不启用零行为变化）；新建 `utils/ticket_web_link_util.py` 纯工具（无 DB/网络副作用）生成 /#/ticket/detail/{id}，ticket_id 仅接受纯数字防路径注入。**链接来源为独立配置、不做自动优先级/兜底**（用户拍板口径）：群推送/催办/自动化通知模板 ${ticket_url} 恢复外部链接原语义，新增独立变量 ${platformTicketUrl}（催办行为键 platformDetailUrl），模板引用哪个发哪个、可两个都放；AI 结果卡片新增 aiResultFollowUp.cardLinkSource 配置（external=外部链接默认 / platform=平台详情页，选 platform 但 WEB_BASE_URL 未配置时卡片无链接、工单号与按钮退化为纯文本，不回退外部链接），调用链经 group_push_service 透传。
- 验证：build:prod 通过（43s 无错）；ruff 对改动文件 0 新增告警（env.py 6 个 B019 为 HEAD 存量，暂存改动后复跑确认）；TicketWebLinkUtil 三态单测通过（配置生成含末尾斜杠归一/非法 ID 拒绝/未配置返回空）；两个大服务文件 import 冒烟 OK。手机真机视觉验证未做（本地无法模拟飞书 WebView），剩余风险见下。
- 部署欠账：Web 重建 dist + 服务端重启；如需平台详情链接下发，须在环境 env 配 WEB_BASE_URL=https://平台域名（不带末尾斜杠也可，工具会归一）。
- 剩余风险：① 飞书 WebView 内 Cookie 持久性未实测（若飞书清 WebView 存储，每次打开都要重新登录，届时再评估 homeUrl 免登跳转方案）；② 独立页"相似工单"表格多列在手机上横滚较长（按 wiki 响应式文档既有口径接受）；③ 链接来源完全由配置/模板决定，选了 platform 而未配 WEB_BASE_URL 时链接会静默消失（卡片按钮不渲染、模板变量为空串），配置文档已标注口径，部署时须检查配置与 env 是否配套。

## [2026-12-04] REFACTOR | 工单同步配置页卡片全面收敛为摘要卡+设置弹窗、提示统一问号化

- 背景：12-01 一期只收敛了含规则表/字段表的 6 张卡（①/①.5/①.6/②/⑧/统计枚举），其余 22 张参数卡仍整卡平铺，页面长、首屏渲染重；本次按用户要求把全部页签剩余卡片统一收敛，并把该模式沉淀为 AGENTS.md 硬性规则。
- 改法（纯前端 6 个文件，form 数据结构与保存 payload 零改动）：五个页签共 22 张卡改为"摘要卡（card-summary-grid 摘要块 + card-setting-btn 设置按钮）+ destroy-on-close 设置弹窗"，弹窗表单整体从原卡片搬入，配置跟随页面底部「保存配置」语义不变（弹窗 footer 统一带"此处修改跟随保存配置一起生效"提示）。摘要块只展示启用开关/条数/Provider 等轻量只读信息，个别摘要内嵌小尺寸 el-switch（size=small）保持可用性。
- 提示收敛：首屏大段 el-alert 与长 mapping-desc 说明改为 HelpTip 问号（`views/ticket/components/HelpTip.vue`），放在卡片标题或表单 label 后紧挨（vertical-align -2px 内联对齐，不换行）；涉及统计页顶部统计口径、连接解析预览继承顺序、级联提取候选来源、定时任务优先、对账全表口径、群成员同步说明、评论同步对账建议、图片识别 Provider 口径等 9 处；仅"保存方式说明"类重要口径保留 alert。
- 坑与细节：① Playwright 定位 `.sync-config-card` 配 hasText 会命中父容器（15 个匹配），浏览器验证时须用 header 内首个 span 文本精确匹配卡片；② Vue 模板内 el-dialog 的 v-model 绑本地 ref（Tab 组件内自持），无需回填父组件 provide——弹窗只是渲染位置搬移，值全部存在共享 form 对象；③ remoteFormRef 等 template ref 在弹窗内仍随 inject 上下文工作，保存前校验链路未断。
- 验证：`npm run build:prod` 通过（47s 无报错）；前后端本地起服务用 IAB 实机验证——panda 登录→工单同步配置页 6 页签遍历：⓪/⑥/ServiceNow/评论同步/通知任务/统计方案卡片摘要回显真实值、设置弹窗打开且回显完整（SN 弹窗 31 个表单项含对账/回写段）、问号 popover 内容正确；未点"保存配置"提交（避免写入测试环境配置），保存链路未改动属低风险。
- 部署欠账：Web 重建 dist（本次已本地构建，未发布）。
- 规则沉淀：AGENTS.md「工程实现边界」新增配置页摘要卡+设置弹窗与小问号提示规范；用户说明 ticket-sync-automation.md 收敛清单已扩展为全量卡片口径。

## [2026-12-04] FIX | CaseRunModel.ids 单值归一化（程序化调用裸数字炸 .in_() 根治）

- 现象：程序化调用方（API Key 客户端/定时任务参数）POST /hrm/runner/test 传 `"ids": 1845586631248896` 裸数字，后台执行炸 `IN expression list, SELECT construct, or bound parameter object expected`。Web 页面操作从不触发（运行弹窗始终传数组且前置校验非空），故长期未暴露。
- 根因：`ids: Optional[int | List | None]` 联合类型中 int 排前，Pydantic 对裸数字优先按 int 校验通过；下游 `get_case_data` 的 `HrmCase.case_id.in_(裸int)` 直接抛 SQLAlchemy ArgumentError（service 内部签名虽标 `ids: list` 但无人归一）。
- 改法（case_vo.py 单文件，模型层收口）：`ids` 类型收紧为 `Optional[List]`，新增 `model_validator(mode="before") normalize_ids`——裸 int（排除 bool 子类）与纯数字字符串（含负数）包成单元素列表；list/None/空列表原样放行（空列表走既有"请选择要执行的数据"提示链路）；非数字字符串不静默拆分（"1,2"这类误拼维持参数校验报错，避免静默改变语义）。所有下游消费点（runner_service 两处 `.in_()`）无需改动。
- 设计取舍：validator 放模型层而非 service 入口——定时任务 `CaseRunModel(**kwargs)`、debug 接口、未来任何新调用方全部自动收敛到同一契约；归一化点唯一，不在消费点散落 `isinstance` 分支。
- 验证：八场景行为验证全过（裸int/数字串/数组/null/缺省/空数组/非法串拒绝/布尔拒绝）+ 新增 test_case_run_model_ids_normalization.py 7 passed + log_annotation/memory_leak 回归 6 passed + `import app` 冒烟 OK；ruff 对该文件报 3 错均为 HEAD 基线存量（typing.Dict/List UP035 + 181 行 E501），非本次引入。
- 部署欠账：服务端重启（与 log_decorator 会话隔离修复一起部署）。
- 关联：同请求链的响应被拖成 500 由 [[log_decorator 会话隔离修复]] 根治；本条只解决"裸 ids 执行失败"本身。

## [2026-12-04] FIX | log_decorator 操作日志会话隔离（同步 Session 路由鉴权崩溃根治）

- 现象：未异步化域（module_hrm 等）带 `@log_decorator` 的接口在响应后记录操作日志时炸 `TypeError: object ChunkedIteratorResult can't be used in 'await' expression`（HTTP 500），操作日志丢失。
- 根因（两层）：①装饰器从 `kwargs.get("query_db")` 借用路由注入的会话——未异步化域注入的是同步 Session（`Depends(get_db)`），而 `get_current_user` 鉴权链（`6c2b62b0` 异步化收口）只接受 AsyncSession，await 同步会话的 execute 即崩；②日志记录异常未兜底，把原本正常的业务响应拖成 500（日志装饰器在响应链内执行）。
- 改法（log_annotation.py 单文件）：①删除对路由 `query_db` 的借用，新增 `_record_operation_log`/`_record_login_log` 两个私有函数，各自 `async with AsyncSessionLocal()` 自开独立短会话完成鉴权+落库，与请求会话彻底解耦；②两个记录函数整体 try/except 兜底，失败只 `logger.warning`（含 title/url/status/error），绝不向装饰器传播——审计日志丢失可接受，业务响应被拖死不可接受。
- 设计取舍：会话粒度选"每条日志一个短会话"而非复用请求会话——低频路径（每请求一次），短会话开销可忽略，换来与路由会话类型/生命周期/事务边界的完全解耦；不在装饰器层做 Session 类型判断分支（同步走同步链/异步走异步链），避免维护两套落库口径。
- 坑：测试桩 `current_user` 用裸 MagicMock 时，`OperLogModel` 的 Pydantic 校验拒收（`operName: str` 字段收到 MagicMock），须给桩赋真实 str 属性。
- 验证：新增 test_log_annotation_session_isolation.py 2 passed（独立会话断言=鉴权与落库收到同一自开会话；鉴权链崩溃不传播）+ memory_leak 回归 4 passed + ruff 全净 + `import app` 完整导入冒烟 OK。
- 部署欠账：服务端重启。阿里云端 git pull 后重启 fastapi+celery 时一并生效。
- 关联背景：排查过程定位到该环境三个异常均非 753176b5 引入（文件面零重叠）；本案修复其中异常3；异常1（CaseRunModel.ids 联合类型单值未归一列表）与异常2（TestResultPushHandler 兜底分支读未加载 ORM 属性）为存量缺陷，用户拍板暂不处理。

## [2026-12-04] FIX | 向量批量重建异常分类（接口级熔断/单条级跳过/连续失败熔断）

- 现象：阿里云批量重建三次提前终止（processed=0/194/296 即 abort）。第一次是 endpoint 少 `/embeddings` 404（接口级，终止合理）；后两次是不同工单在不同位置单条请求超时（发起时间与失败时间正好 15 秒=timeoutSeconds 默认值，httpx ReadTimeout 的 str() 为空串导致日志 `error=` 后空白），单条问题终止整个任务不合理。
- 根因（两层叠加）：①`embed_text`/`embed_text_async` 包装层把外部调用所有异常统一包成 `ExternalEmbeddingUnavailableError`，单条数据问题与接口故障在源头丢失类型；②重建主循环捕获该异常即 abort，无分类。
- 改法：①新增 `ExternalEmbeddingItemError`（单条级）与 `ExternalEmbeddingErrorClassifier`（模块级分类器）：连接失败/连接超时/401/403/404/405/501 → 接口级；读/写/池超时、400/413/422/429/5xx → 单条级；未知异常按接口级熔断兜底。包装消息统一 `类型名: 详情` 格式，根治超时空串。②两版重建循环（同步/异步）拆分处理：接口级立即 abort；单条级记 `itemFailed` 跳过继续；连续单条失败达 `REBUILD_ITEM_FAILURE_ABORT_LIMIT`（10）熔断；成功清零连续计数。③结果摘要新增 `itemFailed` 字段。
- 设计取舍：429/5xx 归单条级而非接口级——限流和瞬时故障换条重试可能成功，且哈希幂等保证重跑只补失败条；未知异常宁熔断不盲跑。
- 坑：①`httpx.ReadTimeout("")` 的 str 是空串，日志必须带 `type(exc).__name__`；②测试桩函数签名须对齐真实调用形态（DAO 分页 `db 位置参数+关键字`、`query_db.commit()` 存在），裸 `object()`/lambda 位置参数会 TypeError/AttributeError；③`return X(...) from exc` 是语法错误（raise 语句专属），包装异常要用 `raise wrapped from exc`。
- 验证：test_ticket_embedding_service.py 48 passed（新增分类器 2 + 异步包装 1 + 重建行为 3）+ conclusion_vector/similarity_cache 回归 15 passed + ruff 全净。
- 部署欠账：服务端重启（阿里云端需 git pull 后重启 fastapi+celery）；另建议阿里云相似度配置把 embedding timeoutSeconds 从 15 调到 30~60（本次两条大文本工单即超时于此）。

## [2026-12-04] FEAT | 相似工单 Qdrant 读侧异常回退本地库 + 熔断 + dataSource 标注

- 背景：provider=qdrant 时读侧严格模式（Qdrant 异常直接抛错不降级），用户提出"双写+Qdrant 优先+异常回退本地"诉求。分析确认写侧本就双写（vectorize_ticket 始终先落 embedding_record，provider=qdrant 时额外同步 Qdrant），只差读侧回退。
- 改法（ticket_embedding_service.py）：①配置新增 `qdrant.fallbackToLocal`（默认 true，读取/保存规范化 + DEFAULT_CONFIG 三处同步）；②新增 `_search_qdrant_with_fallback(_async)` 统一读入口：查询向量只生成一次，Qdrant 异常时回退 `search_embedding_records_by_vector(_async)` 本地扫描，返回 (scored, dataSource)；③连续失败 3 次熔断 5 分钟（进程级 `_qdrant_breaker_state`，time.monotonic 计时），熔断期直接走本地不再等 Qdrant 超时；任一成功重置；④四个读链路接入：search_tickets / search_tickets_by_vector / _search_scored_ids_async（经 config["_dataSource"] 短会话带出）/ search_tickets_by_vector_async；⑤结果装配 `_build_ticket_search_result(_async)` 加 data_source 参数，provider=qdrant 时每条结果带 `dataSource=qdrant|local_db`；⑥删除失去调用方的文本版 `_search_qdrant`/`_search_qdrant_async`（向量版 search_qdrant_by_vector(_async) 保留，被回退包装与 hybrid 复用）。
- 设计取舍：①写侧不回退——Qdrant 写入失败仍报错，防双写一致性被静默破坏；②Embedding 生成向量失败不属于回退范围（本地扫描同样依赖该向量），原样抛出；③hybrid 服务 Qdrant 分支透传 search_tickets_by_vector(_async)，回退与标注自动生效无需改动；④`dataSource` 仅在 provider=qdrant 时写入，本地 Provider 结果不带该字段（前端契约不变）。
- 验证：新增 TicketQdrantFallbackTests 8 用例（回退标注/正常标注/关闭开关原样抛/熔断打开/成功重置/缓存向量链路/异步链路/存量配置默认开）+ 全文件 42 passed + ruff 清零；前端 build:prod 通过（vue-tsc 报错为 CredentialDialog.vue 存量问题，非本次引入）。
- 坑：①熔断测试直穿 search_tickets 会踩 _search_embedding 内信号预筛真查库（FakeDb 无 query），改用 _score_embedding_pages patch 隔离或直接调包装方法；②搜索链路测试必须 patch get_similarity_config（search_tickets 内部读配置，object() 会话会炸 config_dao）。
- 部署欠账：服务端重启 + Web 重建 dist；存量配置无 fallbackToLocal 键时读取端默认 true、保存时规范化补齐，无 SQL 动作。

## [2026-12-04] FEAT | 工单建议回复（已验证案例 → AI 草稿 → 人工审核插入回复编辑器）

- 背景：工单处理演进分析（ticket-process-evolution-analysis.md 方向 A2）定案——相似检索与案例生命周期均已上线，唯一缺口是"基于已验证案例生成建议回复"。用户拍板先做本功能；入口选相似面板方案（案例数据在面板内，上下文自然），全程无自动发送（自动应答是远期 A3，需引用准确率数据）。
- 实现（后端四件）：①新子服务 ticket_suggested_reply_service（按 AGENTS.md 子服务拆分规范）：校验案例 verified → 配置段 suggestedReplyConfig（Provider 留空回退 aiClassification→translateConfig，与 aiStatsIntent 同口径）→ 复用 TicketSimilarityQueryService 召回参考案例（只取 verified 前 3 条、排除自身、主键字符串化、召回失败仅告警跳过）→ 复用 TicketLightAiService._call_model_api_async（temperature 0.3）+ 审计全闭环（task_type=ticket_suggested_reply，skipped/failed/success 均落 ai_task_execution）；②SECTION_DEFAULTS 追加 suggestedReplyConfig（默认关）；③DEFAULT_PROMPT_TEMPLATES 追加 ticket_suggested_reply_default（category=reply，AUTO_SEED 幂等导入免 SQL）；④POST /ticket/{id}/suggested-reply 权限沿用 ticket:similarity:case（相似案例消费端，不新增权限点免菜单 SQL），响应 VO TicketSuggestedReplyModel（to_camel+主键字符串化）。
- 实现（前端六件）：ticket.js API 封装；TicketSimilarPanel 案例卡片加"生成建议回复"按钮（仅 verified 可见）；新建 SuggestedReplyDialog（可编辑 textarea + 引用来源 + 重新生成/插入）；TicketDetailWithList 编排（handleGenerateSuggestedReply/handleInsertSuggestedReply/pendingCommentInsertText + 切 comments tab）；TicketDetailCommentsTab 新 prop insertText + nextTick watch 注入 + emit inserted；CommentRichEditor 新 expose insertTextAtCursor（按换行拆段落 insertContent）。
- 关键取舍：无结果缓存（重复生成不同措辞属预期）；不改评论链路 source_type（保持 local，草稿只是编辑器来源）；不做前端配置卡（一期依赖回退链即可用）；同步版服务方法不提供（相似查询链只有异步版且无同步消费方，禁止无调用方 shim）。
- 坑与教训：①AiProviderDao 在 module_admin/dao 不在 modules/ticket/dao（import 路径先 grep 再写）；②_resolve_error_code 只识别 httpx 异常类型名，测试用 TimeoutError 判不出 AI_TIMEOUT，须抛 httpx.ReadTimeout；③相似查询服务只有异步版 search_similar_tickets_by_ticket_async（探索结论勿凭记忆补"同步版"）。
- 验证：test_ticket_suggested_reply.py 7 passed（案例缺失/非 verified 拒绝、开关关闭、Provider 缺失写 skipped 审计、成功结构/只取 verified/审计闭环、参考上限 3 排除自身、超时写 failed 审计）+ ruff 清零 + npm run build:prod 通过。
- 部署欠账：服务端重启 + dist 重建；提示词种子随 AUTO_SEED 自动导入；无建表无菜单 SQL。使用前需开启 suggestedReplyConfig.enabled。

## [2026-12-04] FEAT | SN 同步变更回写多维表格（bitableWriteback）+ POS toast 换行补漏

- 背景与需求溯源：用户提出 SN 同步时反向同步飞书多维表格——表格没有该单则新增记录，有则按状态/人员变更更新对应记录；要求可设置目标表、查询条件、更新字段及与内部字段的对应关系。分析阶段确认现有能力覆盖 70%：records/search+filter 查询、单条读、PUT 更新封装、条件表达式引擎、延后后处理挂点全部现成，缺 POST 新增封装与编排层。用户拍板四点：人员字段写 open_id、失败仅告警不重试、触发范围=全部同步变更单、查询方式=自定义字段反查（查到改/查不到建，工单已存记录 ID 仅作免查表优化）。
- 实现（四层）：
  1. 飞书封装：`TicketSyncNotifyService` 补 `create_bitable_record(_async)`（POST records，照 update 模式）。
  2. 配置段：`snowPull.bitableWriteback`（enabled 默认关/dryRun 默认开/appToken+tableId 可空回退 bitableCommon→feishuAuth/condition 表达式/lookup{mode,bitableField,ticketField}/createWhenMissing/fieldMappings[{bitableField,ticketField,valueType,valueMap,emailField}]）；默认值+归一化照 reconcile 子段先例，前端 useSyncConfig 三处（默认值/回填/保存）同步补键（配置键读写两端显式键列表教训已核对）。
  3. 回写子服务 `ticket_snow_bitable_writeback_service.py`：同步门面双模式驱动协程（无循环 asyncio.run/有循环借线程，参照 AI 分析服务手法）；类型感知写入——single_select 走 valueMap 且按字段元数据校验选项集合、user 邮箱→open_id（emailField 优先，退回姓名匹配群成员缓存：同步 DAO+`match_members_for_names` 纯函数、executor 包装防阻塞事件循环，因后处理层是同步 Session 不能用异步成员服务）、date 转毫秒戳；**防环硬规则=更新前读现值逐字段 diff 无差异不写**（bitablePull 的 INC/SCTASK skipNumberPrefixes 也在链路侧保证不回环）；留痕写 `extra_data.snow_bitable_writeback`（recordId 缓存+摘要）。
  4. 挂载点：`execute_deferred_sync_post_process` 尾部 snow_pull 场景门控调用——后处理只在快照哈希变化时派发（天然"变更才触发"，满足拍板口径），对账回刷走 sync_single_record 全管线同样触发。
- 坑与设计取舍：①延后后处理层是同步 Session，成员匹配不能用 `search_members_async`（需 AsyncSession），改走同步版 DAO + 纯函数匹配；②测试替身 SimpleNamespace 无 `__table__`，条件表达式构造字段字典时补 `__dict__` 回退；③前端 valueMap 用行内"内部值=选项文本"逗号分隔文本编辑（单行表格列内编辑量最小），保存解析回对象、回填反向生成；④config_service 的 13 处 E501 为 HEAD 存量（对照 HEAD ruff 验证），本次新增未引入新违规，不顺手修；⑤TabSourcePull 模板里既有 `ticketStatusOptions` 引用实际不在 provide 上下文中（隐性空下拉问题，与本需求无关不顺手修），回写配置块避开状态下拉（condition 用文本输入与群推送路由一致）。
- 验证：新增 26 单测（配置归一化/跳过口径/条件/值转换/diff 防环/记录定位/dryRun/更新/新增/失败告警）全过；SN 拉取+对账回归 48 过；通知+契约 19 过；同步链路 34 过；ruff 新文件全过；web build:prod 过。
- 部署欠账：服务端重启 + Web 重建 dist；**飞书后台须为应用开通目标表编辑权限**（现有拉取链路只读）；配置默认关，启用后在同步配置页 ServiceNow 分组配置并先跑演练。
- 用户说明：web/public/docs/ticket-sync-automation.md 新增 6.7 节；history.md 已记。
- 附带修复：POS toast 换行补漏——12-03 修弹窗（white-space:pre-wrap）时漏了 toast 通道（`core.js` toast 渲染的 `.toast` 无换行规则），error/success 轻提示多行内容挤成一行；`client_new/ui_web/static/css/app.css` .toast 补 pre-wrap+break-word（部署=客户端重打包）。

## [2026-12-03] FIX+FEAT | 飞书指令机器人识别修复 + 统计指令数据源语义/默认源（方案A）

- 背景与需求溯源：阿里云环境工单 INC00002359181 话题内四次 @机器人 统计全部未出数据（只读探查定案，业务细节不入库）：三次 `source_ambiguous`（环境配了 prod/loca 两个启用数据源，指令只认尾部"数据源:编码"语法，说"生产"无效；第四次显式语法被消息尾部"时间范围"后缀破坏正则锚定）+ 一次落 pending 后用户点了"取消"未点"确认执行"（10 分钟有效期内）。用户拍板方案A：意图层加数据源语义提取 + sys_config 默认数据源键。另暴露：话题内圈任意人都会触发 AI 回复——`_resolve_bot_open_id_cached` 读 `bot/v3/info` 响应顶层 `open_id`，而真实结构是 `bot.open_id` 嵌套层，永远取空 → 长期降级"任意 @ 触发"。
- 实现（两修复一增强）：
  1. 机器人识别修复：`ticket_feishu_command_service._resolve_bot_open_id_cached` 改从 `payload["bot"]["open_id"]` 解析（兼容顶层旧字段）；`_is_bot_mentioned` 降级策略改严格——open_id 解析失败时**不再降级为任意 @ 触发**（防圈同事误触发），本次消息不触发并记 warning，凭证/网络恢复后自然回到严格识别。
  2. 方案A数据源链：统一意图 JSON schema 的 `statsTarget` 增 `source` 字段（LLM 从用户原话做环境语义→编码映射，未提及输出 null，绝不猜测）；`ticket_feishu_stats_command_service.run_snippet_branch_async` 数据源解析改五级优先级：显式语法 > LLM 语义提取 > sys_config 默认数据源 > 唯一启用数据源兜底 > 歧义提示；新增 `modules/unidata/service/unidata_stats_command_config_service.py`（sys_config 键 `unidata.statsCommand`，字段 `defaultSource`，默认空串不启用；db 会话不可用回默认不打断主链路；默认源必须对应已启用数据源否则跳过兜底走后续）；歧义提示文案补"可直接说统计生产xxx"引导。
  3. 存量测试欠账修复：`test_ticket_feishu_stats_command_service.py` 6 处引用上一次提交 83c621bb 已公开化的旧私有方法名（`_resolve_intent_async`→`resolve_intent_async`、`_build_intent_candidates`→`build_intent_candidates`）——stash 对照证实 HEAD 上就失败（6 failed 12 passed），非本次引入；新增 4 用例（语义命中 prod/默认源兜底/显式语法优先于语义/open_id 解析失败不降级触发）。
- 坑与设计取舍：①`bot/v3/info` 返回 200 且 token 有效不代表解析成功——嵌套层级读错字段静默降级，日志只有 warning 无异常，实调接口对照响应结构才定位；②测试桩 `db=None` 会让配置查询抛 AttributeError，配置服务对 None/缺 execute 会话显式回默认值防打断主链路；③显式语法用例桩数据源类型给 mysql 直连会被网关类型校验拦截（source_not_gateway），桩须给 unidata 类型。
- 验证：pytest 两个飞书指令文件 36 过 + 相邻链路（卡片回调/批量导出/话题统计）38 过；ruff 改动文件全过。
- 部署欠账：服务端重启（阿里云环境同）；可选：sys_config 增 `unidata.statsCommand` 键 `{"defaultSource": "prod"}`（阿里云 prod/loca 双源环境建议配 prod）。
- 用户说明：web/public/docs/ticket-sync-automation.md 八点二点六（@识别规则改严格口径）与八点二点七（数据源五级解析优先级）已更新；更新记录已入 history.md。

## [2026-12-03] FEAT | POS 启动提示补全 + 分组判定留痕 + DPI 缩放支持

- 背景与需求溯源：用户排查"本应某分组却发到另一分组"的切换错发问题（客户端侧只读分析定案，业务细节不入库）。根因候选有二：①切换动作的业务参数（商家/门店/机台组）全部取本地 pos_params，本地参数旧则一直发旧分组；②UAT 分组唯一依据是本地 env_group_vendor 静态映射表（dict 顺序命中第一个即停），映射表漂移或同商家多组命中即错发。且 pos/init（取服务端参数）不带分组字段、仅按 IP+MAC 匹配，返回哪组由服务端决定，客户端此前无任何请求留痕可查。另暴露提示缺口：不一致弹窗本地侧只有环境字符串无业务参数、多条确认弹窗无信息面板、分组判定全程无日志。
- 实现（客户端 client_new，分三块）：
  1. 统一信息面板：新建 `utils/pos_info_format.py` 纯函数（两侧面板行 + 差异明细行，比对字段与 is_mismatch 六字段对齐）；`server/config.py` 的 remote_pos_info 扩展环境参数并新增 local_pos_info / group_note（分组摘要：test 固定、UAT 查映射表、未命中给告警文案、生产返回空）；context 增 local_info/group_note 字段，service 层组装时打启动检查上下文快照日志；engine 各确认弹窗统一附面板行，不一致弹窗附差异明细，中止路径补决策日志。
  2. 分组判定留痕：`do/config.py get_pos_group` 重写为收集全部命中分组（返回值语义不变：仍取第一个），未命中/多组命中/环境不识别三分支告警日志——多组命中按 dict 顺序取第一个的隐式行为从此可见。
  3. pos/init 请求留痕：`utils/pos_network.py pos_init` 记录完整请求地址（含环境与 host 名）、请求头（含商家自定义头，default=str 兜底）、请求参数；不改请求体（按用户拍板，分组/MAC 扩展后置）。首包留痕上线后用户实机验证追加三点：①结果摘要补 msg 字段（此前失败只剩 code=0009 无法定位原因）；②完整响应原样入日志（模块常量 `_POS_INIT_LOG_MAX_CHARS=4000` 截断防图片 base64 刷爆日志）；③请求/结果日志改多行排版。④请求头默认带 `version`=当前 POS 版本（与 posVersion 同源；商家配置已显式配 version 任意大小写时不覆盖；无 POS 版本不加）——用户实测确认服务端按头里的 version 匹配，此前头为空是匹配失败的直接原因之一。
  4. DPI 缩放：`utils/dpi_scale_util.py`（HKCU AppCompatFlags\Layers 写 ~ HIGHDPIAWARE DPIUNAWARE，恢复=删值，条目不存在视为恢复成功）；StartConfigModel 增 dpi_scale 字段（默认关）；execute_start 动作链最前执行、失败只告警不阻断；pos_api 增 restore_dpi_scale；前端勾选框 + 更多操作菜单"恢复缩放"。
- 拍板记录（本次会话用户决策，防后续反复）：分辨率取值逻辑不动（值在本地 config_pos.json、选哪套由服务端参数决定——用户确认现状即对）；change_env 死配置不动；勾选"切换云端POS"的静默行为保持；pos/init 参数先不改只加日志；posChange 单 MAC 不改；缩放走 DPI 注册表方案且必须配恢复入口。
- 坑与设计取舍：①remote_config 深合并会覆盖本地映射表（_merge_partial_dict 对 dict 递归合并），是映射表漂移的机制来源，提示补全后用户可在弹窗直接看到错组；②弹窗桥 choice=0/1/2（0 取消），超时按取消，文案加长不影响协议；③注册表值名=exe 完整路径不带引号，HKCU 免管理员；④"没有本地且没有服务端"弹窗原本零信息，现 info_lines 为空时 rstrip 保底不出现尾部空行；⑤**弹窗换行的真根因在前端**：backendDialog 的 body 是普通 div，HTML 折叠 \n，须 white-space:pre-wrap——后端文案加换行只是前置条件，前端不渲染等于没改（首包实测才暴露）。
- 二次追加（用户实测反馈两轮）：①pos/init 结果摘要补 msg + 完整响应入日志（4000 字符截断防图片 base64 刷爆）+ 多行排版；②请求头默认带 version=POS 版本（用户实测确认服务端按头匹配，此前头空是 code=0009 的直接原因）；③**分辨率取值链调整**（用户拍板推翻首包"逻辑不动"口径）：由"只看服务端、无则默认"改为**服务端→本地→默认**三档降级（_build_env 返回 (env, 决策说明)，新增 _resolution_from_params 复用商家查表+类型选套，决策来源记"分辨率决策"日志行）；④弹窗提示消息换行=前端 core.js backendDialog body 加 white-space:pre-wrap。
- 验证：py_compile 12 文件全过；格式化/分组摘要/DPI 写读删闭环真实注册表自测全过（临时条目已清理）；pytest 全量 506 过 1 失败（test_ticket_ai_result_retry 为存量失败，stash 对照证实与本次无关）；ruff 待跑。
- 部署欠账：客户端重打包（client_new）；gray02 定案材料=现场日志"pos/init请求地址"行 + "启动检查上下文"行 + 切换"c："行。
- 用户说明：web/public/docs/client/pos.md 已更新（启动流程/信息面板格式/勾选表/恢复缩放/环境分组语义/常见问题 3 条新增）；更新记录已入 history.md。

## [2026-12-03] FEAT | 门店级联提取（规则松绑）：精确匹配失败时多口径补位

- 背景：SN 门店字段（u_site）直搬后仅支持"sap_org_no 精确等值查表"，形态对不上即透传。prod 实测（六轮只读探查）：2633 条 SN 工单快照中 49% 已映射，级联口径可救回未映射工单 89.8%。（勘误：复盘草稿曾把"hints 文本形态 storeId"误判为写入截断脏值，复测证实 523 条文本 sid 与原文完全一致、0 条前缀截断——是探查 SQL 展示层 [:N] 截断造成的假象；文本 sid 全部来自外部推送链路精确未命中后按空间防护设计原样透传的正常行为，部分还是补全后的店名，本就不该参与 org_no 查表。）
- 关键规律（按商家分叉，不能一刀切）：①尾缀商家（sap 6 位）倒数第2-3-4位=3位门店号，商家池内唯一率最高 99%；②另一大类 sap=4位=门店号3位+尾seq1位，同门店号最多挂 7 个 sap（多楼层机台），倒数234位歧义（org 唯一桶仅 3%）→ 其工单数字本身就是完整 4 位 sap，精确匹配即可；③org_no 与 sap 数字无关联（0%），org 是独立内部 ID，任何口径命中后返回的都是配置表 org_no，与原链路输出空间一致；④parent_org_no 绝大多数==sap；⑤字母门店码（3A25/S048 类）在 sap 池真实存在；⑥办公室/SSC 编码（SSPH/DHHK/SSID 等开头）须排除；⑦另一环境 u_site="名称+(编码)"形态，前导数字=完整 sap；SN 会把"Store N"形态写进 reporter。
- 实现（四级联，唯一命中才采纳，多候选不静默选值）：①`util/ticket_store_candidate_util.py` 纯函数候选提取（括号编码数字段/Store号/前缀编码含数字开头字母码/裸数字 2-6 位/字母码；办公室编码整段先抹除防裸数字捞回；字母码数字尾巴登记弱键防噪声挤占上限）；②`sync/ticket_store_cascade_service.py` 级联仲裁（sap精确补零→去字母→倒数234位唯一→parent双向补零）；③配置段 `storeExtractionConfig`（默认关、tail3/报告人/图片三子开关、候选上限 1-20）；④集成点=detect_fields 门店块精确未命中分支（`resolve_store_by_cascade`，命中走 org_no 空间计 storeMappingMatched，精确查表本身歧义时级联不越权）；⑤图片识别缓存表 extracted_json.storeNo 直连级联（该字段此前全库零消费，识别文本注入 prompt 是唯一间接通路，本次补上确定性直查路径）；⑥post_process 注入临时 ticketId 供读缓存。
- 执行阶段澄清：detect_fields 全链路跑三次（主入库/延后后处理/AI回填后），级联挂在所有轮次统一生效（精确未命中即补位），第3轮时图片缓存与 AI 提取已就位故候选源最全；autoIdentifyOn* 场景开关不控制 detect_fields 本身（只 gate run_sync_automation 编排），故开关做成⑦卡片独立配置段而非复用场景开关。
- 坑（测试驱动出的实现缺陷）：①正则无捕获组 group(1) 崩；②maxCandidates=0 被 `or 8` 吞掉显式 0（非法值回退默认的语义与 timeoutSec 风格一致，测试期望随之修正）；③括号字母编码原文带连字符 9 位超上限被静默丢弃（去连字符仍超限，字母门店由前缀/字母码路径覆盖，字母后缀场景 sap 池本无字母版）；④parent 补零口径双向性（候选 zfill 对齐上家长度，7 位 parent 与 3 位候选补零对不上是正确行为）；⑤tail3 桶会被 parent/sap 带出的数字撞键，测试样例须与 tail3 无交集才能真走到 parent 口径。
- 阿里云适配说明：阿里云 SN 工单 hints.storeId 全空（1464 条），其 u_site 前导数字形态已由 leading_digits 候选覆盖；名称+(编码)形态经 bracket_code_digits 覆盖；reporter 提取已内建。
- 测试：新增 test_ticket_store_cascade.py 20 过（形态谱系 9+级联口径 7+配置归一化 4）；存量门店相关 26 过零回归；ruff 净（config_service 剩余 E501 全为存量行）。
- 部署欠账：服务端重启 + Web 重建 dist；需在工单同步自动化⑦卡片开启「门店级联提取」（默认关闭）。用户说明 `web/public/docs/ticket-sync-automation.md` 新增 3.1 节；更新记录已入 history.md。

## [2026-12-03] FEAT | AI 仓库映射分支智能匹配 + tag 支持（方案A）

- 背景：仓库映射每版本手工建+手填分支，维护成本高；两条拉代码链路只认分支（候选仓 fetch 显式 --no-tags、POS 主仓 worktree 强校验分支名）不支持 tag。用户拍板方案A（Agent 运行时智能解析）+tag 支持，方案B（服务端自动生成映射）二期。
- 关键前置发现：服务端下发 mapping 由 ORM 直接 transform，**versionKey 从未下发**——Agent prompt"版本:"行恒为空、任务快照 versionKey 死字段恒 None。修复优先于智能匹配本身。
- 实现：①服务端 `_build_context_payload` 同步/异步两版 return 前注入 versionKey（查版本中心，查不到不注入保持无键）+ `_build_agent_request_payload` 顶层 mapping 同源注入；②Agent 新文件 `services/ticket_ai_repos/branch_resolver.py`（parse_ref_spec/normalize_version_token/match_version_ref 四级档位/list_remote_refs 真实 ls-remote/resolve_ref_for_version 失败降级不抛）；③主解析链路 ref 解析前置+tag 路径独立编排 `_resolve_tag_runtime_settings`（worktree add --detach+tag_ 前缀目录隔离+_ensure_repo_tag_matches HEAD==tag^{} 校验，绕开 detached HEAD 分支校验抛错点）；④审计 resolvedRefType/Source/Note 回写 mapping 与 request.snapshot.json；⑤前端映射分支改选填+文案。
- 定案口径：智能匹配仅分支留空时触发（显式指定含 tag: 完全按手填，存量零变化）；分支优先 tag 兜底；tag: 前缀约定免加表字段免迁移 SQL。
- 兼容：新服务端+旧 Agent（多余键忽略）、旧服务端+新 Agent（versionKey 空→回退默认分支不失败）双向安全；候选仓链路本次未动（二期）。
- 测试：server 新增 test_ticket_ai_context_version_key_injection.py 4 过（内存 SQLite 建表模式，注意 `_build_context_payload_async` 内有防御性 db.refresh——transient 对象直接 InvalidRequestError，测试必须真实入库实体；AsyncMock 处理 async 检索桩）；client_new 新增 test_ai_repo_branch_resolution.py 18 过（真实本地 bare 远端+worktree 端到端，含 detached HEAD 校验断言），回归 test_ai_repo_root_resolution/p0_resolve_settings_threaded/test_ticket_ai_candidate_repos 38 过；server ruff 净（全量 483 错误为存量与本次无关，干净树同数）。
- 教训：①大文件同步/异步双版本并存的方法（本文件 `_build_context_payload` 与 `_async` 逐行对齐）Edit 工具锚点会双命中，按行号脚本注入更稳；②git stash 往返验证存量 ruff 错误时要确认 pop 后改动完好（本次 diff 复核无丢失）；③pytest-asyncio 的 AsyncMock 才能正确处理 async 方法桩，side_effect 返回 coroutine 会 'coroutine object is not iterable'。
- 部署欠账：服务端重启 + Agent 重打包 + Web 重建 dist。设计文档 `wiki/features/ticket-ai-repo-branch-auto-resolve.md`；用户说明 `web/public/docs/ticket_ai_repo_mapping.md`（新增"分支智能匹配"节）。

## [2026-12-03] FEAT | AI 分析任务历史回传实际分支/tag + 二期方案B 定时探测自动回填

- 背景：方案A的解析结果只留在 Agent 本地 snapshot.json，任务表 branch_name 仍是映射原始值，任务历史看不到本次真实使用的分支/tag；映射维护与版本中心 default_branch 沉淀仍纯人工。用户拍板：一期补回传 + 二期落地方案B（自动回写映射+版本、只补缺口不覆盖）。
- 一期回传三段：①Agent 成功响应顶层加 repoResolution 键（仿 candidateRepoSummary 先例空值不带键，缓存命中与真实执行两点都回传，`_build_repo_resolution_payload` 四字段截断）；②服务端任务表加 resolved_branch_name/resolved_ref_type/resolved_ref_source 三列（迁移 SQL `server/sql/20261203_ticket_ai_resolved_ref.sql` 多列 AFTER 写法），提取抽共享方法 `_extract_repo_resolution`（主链路+恢复链路同口径四路兼容），`_mark_task_status` 加三可选参数 None 跳过；缓存命中刻意不置空（解析事实属于本次执行，与 candidateRepoSummary 的"本次真实刷新"语义区分）；③前端任务详情"分支名称"改显 resolved 值+tag warning 徽标+来源 info 徽标，原值作"映射配置"补充。⚠️AgentResponseWebUI 不声明新字段 Pydantic 静默丢弃（模型注释已警示，本事项第二次引用该坑）。
- 二期方案B：Agent 侧新增 requestType=13（RequestTypeEnum.git_ref_probe）+ `services/git_ref_probe_service.py`，只做只读 ls-remote（复用 branch_resolver.list_remote_refs，asyncio.to_thread 防阻塞事件循环），匹配规则收敛在服务端（服务端不能 import client_new，`modules/ticket/util/ticket_ref_match_util.py` 纯函数独立实现同档位语义）；服务端编排 `modules/ticket/service/ai/ticket_repo_ref_probe_service.py`（缺口集=分支留空启用映射 ∪ confirmed 且 default_branch 空版本，按 repo_url 合并去重，映射 tag 命中写 tag:名、版本中心只沉淀分支不沉淀 tag，只补空不覆盖，失败/无 Agent 跳过不失败）；定时任务 `module_task.scheduler_maintenance.ticket_repo_ref_auto_probe`（batchSize/timeoutSeconds 参数，docstring 契约齐全过 test_job_doc_contracts）；跨进程走 send_message_cross_process，响应归一兼容 dict/模型/非法三形态（backend_log_probe_service 同款教训）。
- 兼容性：老 Agent 无 requestType=13 → "请求类型错误" → 该仓按失败跳过不阻塞其他仓；老服务端收 repoResolution 多余键忽略。
- 测试：server 新增 test_ticket_ai_resolved_ref_extraction.py 8 过 + test_ticket_repo_ref_backfill.py 15 过（含 DAO 缺口口径单测），test_ticket_ai_task_status.py 补 2 断言，test_job_doc_contracts 过（新任务 docstring 合规）；client_new 补 repoResolution payload 3 用例 + 新增 test_git_ref_probe_service.py 4 过（真实 bare 仓 ls-remote），branch_resolution/candidate_repos 回归 42 过。ruff：本次改动文件全净（agent_server/branch_resolution 的 4 处错误经 stash 对照确认为存量基线非本次引入）。
- 重构注记：提取逻辑原本内联在 `_process_task` 与恢复链路两处，为可测性抽成 `_extract_repo_resolution` 类方法，两处调用点同口径替换——语义零变化（测试全绿佐证）。
- 部署欠账：服务端重启 + 跑迁移 SQL `20261203_ticket_ai_resolved_ref.sql` + Agent 重打包 + Web 重建 dist + 页面登记定时任务（CeleryPeriodicTask 创建 ticket_repo_ref_auto_probe）。
- 文档：`web/public/docs/job_tasks.md` 新增「工单仓库分支自动探测回填」小节；`ticket_ai_repo_mapping.md` 新增"分支自动回填（定时探测）"节+详情弹窗展示说明；history.md 一句话；设计文档 `wiki/features/ticket-ai-repo-branch-auto-resolve.md` 追加二期章节。

## [2026-12-03] OPS | 阿里云环境部署：补齐 12-03 三个提交（轻量AI意图识别/评论时间线注入/图片识别协议放行）

- 范围：服务器代码基线实为 855eaa16（12-02），落后 0d7eb04d / cf4d30e0 / fa917bc8 三个提交；DB 无新迁移（sys_user_auth 早已建、新配置走 automation JSON 嵌套键非独立 sys_config 键）；pillow 为本地 Agent 插件依赖，服务端代码无 PIL 实引用，未装。
- 执行：本地 `npm run build:prod` → dist.tar.gz（16MB）；后端按 `git diff --name-only 855eaa16..HEAD -- server/` 出 18 文件清单（13 服务+5 测试）打包 scp；服务器端备份原文件到 /tmp/aliyun_bak_1203 后覆盖，py_compile 全过（PYTHONDONTWRITEBYTECODE=1 绕过 root 属主 pycache 无权限写问题）；前端 vueapp 清空（保留 config.js）后解压还原；sudo supervisorctl restart fastapi celery-worker celery-beat 三件套一起重启。
- 坑：①tar 包内路径带 `server/` 前缀，直接在 ~/qtr/api 解压会嵌套成 `server/` 子目录不覆盖目标——须 `--strip-components=1`；②远端手动 python 导日志目录 PermissionError 属预期（服务日志 root 属主），不代表服务异常；③服务路由挂根路径无 /api 前缀（caddy handle_path /prod-api/* 剥前缀反代 9099），直测 9099 时 /api/xxx 404 是路径错不是服务挂。
- 验证：supervisor 三服务 RUNNING；https 首页 200 且新 hash（index.Chl7S1ot.js）已生效；/prod-api/captchaImage 200、login 422（参数校验正常响应）；Lark WS 重连、celery ready、err 日志无新增 traceback（sqlglot 报错为 11-28 旧 mtime 残留）。
- 部署欠账：无。服务器 /tmp 部署包与 vueapp_config.js.bak 已清，备份 /tmp/aliyun_bak_1203 保留。

## [2026-12-03] OPS | prod→阿里云配置同步：门店+29/版本+2/常用SQL+22

- 背景：用户问两环境日志拉取门店配置/版本映射/版本管理/常用SQL差异。只读diff结论：门店配置 prod 13968 vs 阿里云 13939（prod独有29条=PROD 28+UAT 1，全部 12-02 大数据同步任务新增的 Guardian 印尼/SG 新店）；版本表 84 vs 82（prod独有 ID-印尼 1.1.9.0、WE-惠康 1.4.1.6，12-02 新增 confirmed）；共有 82 条版本字段零差异；商户→项目映射完全一致；unidata_sql_snippet 阿里云表存在但 0 行（prod 22 条 HNB/HK711/SG 优惠券报表、审计、礼券核销等）。
- 执行：三表幂等 INSERT IGNORE（id/version_id/snippet_id 保留 prod 原雪花主键），SSH 直插阿里云 apitest 库（.env.dev 读密码），53 条一次执行成功；复验 ticket_version=84、store_config=13968、sql_snippet=22，抽样门店 5 条新行在位。服务器端 /tmp/sync_aliyun.sql 已删，本地导出临时文件已删。
- 关键事实：门店/版本两表 prod 侧均有自动同步机制（大数据 storeSync + 工单版本自动发现），阿里云缺量系其同步任务未跑或快照旧——本次为一次性补齐，后续还会漂移，根治需排查阿里云侧任务注册与执行。SQL 片段 create_by 归属：panda 在阿里云 sys_user 存在，jiqing.shi 不存在（snippet 1 归属显示缺失，数据不丢，其注册同名账号后自然接上）。
- 教训：SSH 内嵌 mysql 复杂引号（$()嵌套+单双引号转义）是翻车高发区——本次门店导出首次因引号丢失输出 0 行，改外层单引号包裹+0x7C 十六进制分隔符绕过；OB 查询 timeout（4012）时不要硬调 SQL，改拉全量到本地 python 过滤更稳。
- 部署欠账：无（数据同步即时生效）；阿里云侧门店/版本自动同步任务执行情况待排查（防再漂移）。

## [2026-12-03] FIX | 图片识别视觉协议放行 openai_responses（prod 948 条 unsupported 复活）

- 背景：方案C实施后用户要求实测。实测结果**推翻旧结论**——openai_com（api-ai.dmall.com，api_protocol=openai_responses）经网关 chat 风格透传（glm-5.3-flash-zp/qwen3.8-flash-ali/deepseek-v4.1-flash-1017-ali 三模型）视觉全部成功，工单截图文字逐字精确识别；`/responses` 端点官方 `input_image` 格式同样可用（detail=high，图 98 token）；deepseek_self(chat 协议) deepseek-v4-flash 可用；zhipu_self GLM-4.7-Flash 明确拒绝（HTTP400 content.type 仅 text）。11-23 判"responses 不支持"系旧版网关限制，现已升级——prod 948 条 VISION_UNSUPPORTED 是服务端硬编码拦截所致，非网关问题。
- 实现：①协议服务同步/异步视觉方法各加 `openai_responses` 分支（/responses 端点，input 数组 input_text/input_image + detail=high，复用 _extract_openai_text/_extract_openai_usage——后者天然兼容 responses 的 output 结构）；②能力矩阵 `PROTOCOL_CAPABILITIES.vision` 加 responses（ollama_chat 仍排除）；③识别提示词指纹 schemaVersion v1→v2：存量 948 条 unsupported/failed 记录 prompt_hash 全部失效，下次分析自动重识别（unsupported 历史沿用逻辑 L335 被指纹失配绕开，无需清库）。
- 附带探查结论（能力自动探查可行性，未实施仅记录）：/models 元数据只有 supported_endpoint_types（不反映视觉，40 模型全 'openai'）；1px 图探针 ≈84-323 token/次，结果三态明确（200 正确答=支持/400 明确报错=不支持/200 空 content=推理挤占可重试判别），自动视觉探查完全可行；上下文窗口可经 usage.prompt_tokens 回显探测（glm 实测吞 51 万 token 未截断），全量二分成本高建议仅手动单模型探测。qwen 对 <2px 极小图有尺寸下限校验。
- 教训：①"协议不支持"类结论有时效性——网关升级后实测口径必须复验，硬编码拦截分支应加"最后验证日期"注释；②glm responses 端点推理文本会混入 content（deepseek 放 reasoning_content 分离），识别解析已有 JSON 失败回退原文兜底，不丢内容但 extracted_text 可能带推理前缀，依赖 fields 的消费方需容忍。
- 验证：裸 httpx 三协议四模型横向实测 + 项目协议层真实代码端到端（responses 分支 200/319 token/识别文本正确）+ 更新后 50 例测试全过 + ruff 过。
- 部署欠账：服务端重启（无需 dist、无需改任何 prod 配置——providerCode=openai_com 原样可用）；存量工单图片随下次分析自动重识别。

## [2026-12-03] FEATURE | AI Provider 能力体系方案C：用途+能力双层标签

- 背景：视觉协议支持散落在协议服务 if 分支硬编码（chat/azure/anthropic 支持、responses/ollama 抛 VisionUnsupported），无"协议×能力"声明矩阵；模型粒度无能力声明位（同 provider 下无法区分哪个模型真能看图）；图片识别 provider 下拉复用轻量文本候选（ticket_light_text+direct_http），responses 协议网关也会出现在候选里。方案C（用户拍板）：双层标签——provider 级用途粗筛 + 模型级能力细粒度声明，业务按"用途+能力"选择。
- 实现：①`AiProviderCapabilityService.USAGE_OPTIONS` 增加 `ticket_image_recognize` 用途，`PROTOCOL_CAPABILITIES` 矩阵常量（vision=三协议、audio/video 空集合占位——服务端无生成实现，声明即不支持），`validate_provider_contract` 增加识别用途必须 direct_http+视觉协议约束；②`validate_runtime_config` 允许键增加 `capabilities`（dict，vision/audio/video 布尔，仅 capabilityOverrides 可声明，connectionConfig 带该键拒绝）；③识别链路 `_recognize_single_async` 双重预检：provider 未声明识别用途→skipped 跳过（替代逐图走协议层落 unsupported 脏记录，prod 948 条脏记录现状即此问题的实证）、模型 capabilities.vision 显式 False→skipped；④新增 `_resolve_model_capability_async`：查 sys_ai_provider_model.capability_overrides，wire_protocol 覆盖 provider 协议、capabilities 返回调用方；⑤协议服务 `generate_text_with_images_with_usage(_async)` 增加 `protocol_override` 仅关键字参数（服务端直连接入模型级协议覆盖的缺口，此前 _get_protocol 只读 provider.api_protocol）；⑥前端：模型能力参数弹窗增加三能力三态勾选框（capabilities 随现有 updateAiProviderModelCapability 接口，零后端 API 改动），识别 provider 下拉改按 usage=ticket_image_recognize+direct_http 独立加载（无候选回退轻量候选防呆）。
- 关键决策：audio/video 只做标签框架不做实现（现网无消费方，空集合=保存时即拦截）；wire_protocol 模型级覆盖仅接入视觉直连链路（worker 链路原有消费不动）；存量 provider 配置不需迁移（usage 标签是增量能力，未声明只影响识别候选）。
- 教训：①测试 stub provider 的 api_key_cipher_text 传非法值会在密钥解密层报错而非业务层——协议层测试 patch _build_headers 比逐字段造假数据稳；②异步分支 patch 目标必须是 _request_async（patch 同步 _request 会真实发起网络请求）。
- 验证：新增 test_ai_provider_capability_contract.py 14 例 + 识别注入测试扩至 14 例（模型覆盖解析/协议分派），104 例相关测试全过；前端构建过；ruff 过。
- 部署欠账：服务端重启 + dist；⚠️启用 prod 识别的操作步骤=AI Provider 管理给 openai_com（或专用 provider）勾「工单图片识别」用途 → 若协议是 openai_responses 则给 glm-5.3-flash-zp 配模型级 wire_protocol=openai_chat_completions + capabilities.vision=true → 识别配置页 provider 下拉出现该 provider 后选中。

## [2026-12-03] FEATURE | 深度分析评论时间线注入 + 图片识别注入开关后端生效

- 背景（prod 实证）：①深度分析 prompt 只含 ticket_id/ticket_no/title/description，评论从未进入分析上下文（抽查 10 条成功任务 prompt 与评论正文片段重合为 0，个别命中是发起时人工填的"额外说明"）；②图片识别上线以来 0 条成功——prod 配置 providerCode=openai_com 但该 provider api_protocol=openai_responses，协议层视觉调用只支持 openai_chat_completions/azure/anthropic（ai_provider_protocol_service generate_text_with_images_with_usage），948 条全 VISION_UNSUPPORTED；③injectIntoSyncExtract/Classification/Analysis 三开关前端可配、后端零消费（空挂开关），grep 全仓仅命中配置默认值与布尔归一化。
- 实现：①新子服务 `ticket_comment_timeline_service.py`（fetch_comment_rows_async 查询+build_comment_timeline_text 纯构建，时间线行格式"时间 人员：内容"，内部评论加标记，无字纯图评论正文用占位）；②评论图片识别文本按 contentKey 内联进时间线（评论 attachments 解析 image_key 与识别编排返回的 contentKey 精确匹配，无需改表；未命中显示[图片（未识别）]占位）；③深度分析三处接线：异步 _resolve_image_info_for_analysis_async 改返回二元组、同步版新增 resolve_comment_timeline_sync 桥接（NullPool 独立会话同既有模式）、重试回退分支从 analysis_context.commentTimelineText 快照恢复；④评论时间线不依赖识别开关（无开关直接启用，用户拍板），injectIntoAnalysis 关闭时时间线仍输出、图片只占位；⑤同步提取/分类链路 resolve_ticket_image_info_sync 加 inject_key 短路参数补齐开关消费；⑥深度分析平铺段 build_injection_text 加 sources 过滤（只给 bitable_attachment，评论图由时间线内联防重复），recognized 条目透传 source。
- 关键决策：评论时间线显示时间优先 external_created_at（外部同步评论更新分支只刷该字段不回写 create_time）；时间线文本入 context_payload["commentTimelineText"] 随任务快照落库（与 imageInfoText 同口径），纳入 request_fingerprint——评论更新后重分析自动重跑属预期。
- 意外收获：tests/test_ticket_ai_analysis_prompt.py 存量文件中间残留 `if __name__ == "__main__": unittest.main()`，后面 4 个测试方法缩进在 if 块内从未运行（pytest 收集 5/9）；归位后唤醒 2 个从未跑过的测试（test_prompt_injects_object_array_contract_from_schema 因缺 project_id 字段补齐 SimpleNamespace 后通过）。
- 教训：①collect_comment_image_refs 只认 message_type=image+media_content（单图）与 post_media（富文本）两种真实入库结构，裸 comment_images 数组不是图片入口（仅作 source 判定辅助）——测试数据必须按真实结构构造；②"空挂开关"类问题（前端可配后端不消费）应在实现期就对照消费点清单验收，grep 键名消费点为零即红旗。
- 验证：新增 test_ticket_comment_timeline_service.py 12 例 + test_ticket_image_recognition_inject.py 8 例 + prompt 时间线段 2 例全过；存量回归 85 例过（评论图片/评论同步/分类闸门/运行时配置）；ruff 过（全仓 484 错误为存量，本次 8 文件 0 错误）。
- 部署欠账：服务端重启 + dist；⚠️prod 识别真正出内容仍需第二阶段方案C（模型级 wire_protocol 覆盖或换 chat 协议 provider）。

## [2026-12-03] FEATURE | @机器人指令升级统一意图层：废关键词+拉日志自动续析

- 需求：关键词匹配要按业务配很多词维护重；希望一步说"拉11号的日志继续分析"自动串联；补充业务规则后继续分析。
- 架构：@机器人 消息经统一轻量 AI 意图识别（一次调用，候选=意图清单+统计方案/SQL片段）分发五类意图；置信度阈值 0.6（沿用统计意图机制），低置信度回帖候选不执行不落评论；识别失败回帖提示+消息落评论不丢；关键词配置整个删除（INTENT_CATALOG 常量替代，新增指令只改 prompt）。
- 拉日志串联：复用 _build_retry_payload 重建参数覆盖 logBeginTime/EndTime 为指定当天全天（清 point 模式字段），automation 快照注入 _pendingResumeCommand（_build_retry_payload 透传），_trigger_auto_ai_analysis 检测标记后跳过 autoAi 条件判断、request 带 resume+extra_instruction（用户原话）直接续析；无标记时行为完全不变。同步链路经 asyncio.to_thread + SessionLocal 独立会话执行（异步铁律）。
- 自由问答：aiFreeCommandConfig 独立 Provider/模型/超时（留空回退 AI 分类配置）；friendly_error_message 按异常类型映射友好文案（超时/Provider/配额/其他），异常栈只进日志。
- 教训：①大块代码用 heredoc python 内嵌三引号字符串极易踩 bash/python 转义坑——改"写临时文件+读入拼接"手法；②ruff E501 行宽按字符宽度计算与 python len 不一致（中文行 len<120 仍报 >120），长行拆分条件不能依赖 python len；③测试桩注入 provider capability 校验失败（真实校验器对 stub Provider 抛错）——mock 链路要覆盖校验层。
- 验证：指令单测 14 例全绿（意图分发/help 卡/独立配置/logpull 参数覆盖/串联标记/友好文案），65 例相关测试全过，构建通过。
- 部署欠账：服务端重启 + dist；帮助卡片需实发验证（飞书卡片改动教训）。

## [2026-12-03] FEATURE | 飞书话题@机器人指令增强：关键词可配置+帮助指令+自由问答

- 需求：@机器人指令关键词写死在代码（用户不知道有哪些）；希望收到纯问号/help 返回帮助；希望非关键词文本也能调轻量 AI 问答（可配置开关）。
- 实现：①关键词槽位化——messageSync.aiCommandKeywords（analysis/continueAnalysis/reAnalysis/stats 前缀匹配留空禁用 + helpKeywords 全等匹配），匹配改长关键词优先（原顺序表删除）；②help 命中回帖从当前配置渲染的指令帮助（含自由问答开关状态）；③aiFreeCommandEnabled（默认关，二级闸门）——非关键词文本组装工单上下文（截断 2000 字符）调 AiProviderProtocolService.generate_text_with_usage_async 回帖话题，Provider/模型/超时复用 AI 分类任务配置 resolve_task_settings("aiClassification")（复用已配好的 Provider 不新增配置面），回复超 4000 字符截断。
- 教训：①@机器人"没反应"排查=两处静默 return None（开关关/关键词未命中均无日志）+ 配置实时读库无缓存，发消息时开关未开是根因——静默分支应考虑打 debug 日志；②配置实时读库（load_sync_config 直查）意味着开关改动即时生效无需重启（长连接启动配置除外）。
- 验证：指令单测 16 例全绿（新增 help 全等/配置化覆盖/自由问答 mock/关闭回退 4 例）；前端构建通过。
- 部署欠账：服务端重启 + dist。

## [2026-12-01] FEATURE | 多维表格拉取加对称归属过滤（两层：号段前缀 + 场景归属）

- 需求：bitable_pull 与 snow_pull 双链路并行后，SN 侧已有"让位"护栏（遇 bitable 归属存量单 skip），但 bitable 侧无对称护栏——`should_skip_bitable_pull_record` 只做快照哈希去重，SN 直连维护的单会被 bitable 拉取继续拉取并覆盖状态；SG-only 单仍依赖 bitable 渠道，不能整体关停。
- 实现：跨链路归属判定下沉新子服务 `ticket_sync_owner_service.py`（scene 读取 + sourceSystem 推断收敛为单点，SN 侧 `resolve_service_now_conflict` 签名不变改委托）；bitable 侧 run 循环快照去重后加 `resolve_bitable_pull_conflict` 两层过滤——①单号命中 SN 标准号段（INC/SCTASK，配置 `skipNumberPrefixes`）跳 `bitable_conflict_snow_prefix`，②存量单归属 snow_pull 跳 `bitable_conflict_snow_owner`；策略 overwrite 时两层全放行（逃生门），forceSync 不豁免冲突过滤（与 SN 侧一致）。配置两键进 `default_bitable_pull_config` + 归一化（非法 policy 回退 skip、前缀统一大写去空）。
- 关键决策：渠道归属继续走 `extra_data.external_sync.sync_state.sync_scene` + sourceSystem 推断，不动 `ticket.source` 列（该列语义 external_sync/manual/excel，混写会破坏既有口径）；号段前缀是上游平台产品标准非业务映射，可入 git 默认值即开即用。
- 验证：新增 `test_ticket_sync_owner_filter.py`（19 用例：scene 推断/前缀匹配/冲突矩阵/配置归一化）+ SN 拉取 34 用例回归，53 全过；ruff 过（config service 存量 E501 与本次无关）。
- 部署：服务端重启 + Web 重建 dist。SG 直连落地时的扩展点见 `wiki/features/ticket-sync-owner-filter-design.md` 第 6 节。

## [2026-12-01] REFACTOR | "来源与拉取"页签按渠道二级分组（方案A：el-segmented + v-if 懒渲染）

- 需求：来源与拉取 7 卡平铺 1200+ 行渲染太长，按渠道拆 4 组：飞书（统一凭证/公共配置/连接预览/主动拉取/邮箱补全，5 卡）/ 远端同步（remoteSync 1 卡）/ ServiceNow（含对账与按表映射）/ 后端日志探查（BackendLogConfigCard）。依赖已核实：feishuAuth/bitableCommon/remoteSync 仅本页签消费，跨页签零依赖，分组不破坏引用。
- 实现：TabSourcePull.vue 内顶部加 el-segmented 分段切换条（不用第二套 el-tabs，避免"页签套页签"层级混淆；EP 2.10.7 已有 ElSegmented），4 组 `<template v-if/v-else-if>` 懒渲染——未激活分组不挂载（SN/后端日志体量大，切换才渲染、其请求顺延）；卡片与弹窗块用一次性脚本按行区间原样搬运零改写（`server/scripts/rewrite_source_groups.mjs`，区间完整性断言防切错）。表单值全在共享 form 对象，切换不丢值；分组状态 sourceGroup 是子组件本地 ref（刷新/切页签回仍回默认飞书组，与一期弹窗交互口径一致）。
- 懒加载收益：BackendLogConfigCard 自带 onMounted，挂载从"页签激活"进一步推迟到"分组激活"；SN 组同延迟。父组件 remoteSync watcher（清校验）与 remoteFormRef ctx 传递不受影响（clearValidate 有空值守卫）。
- 验证：生产构建通过；dev 实测 4 组切换内容正确且互斥、飞书组映射弹窗 15 行/SN 组映射弹窗/邮箱补全正常、后端日志组首切才发 backend-log/config 请求、切回飞书值保持、Vue errorHandler 全程零错误。
- 部署：Web 重建 dist。遗留：分组顺序为飞书/远端同步/SN/后端日志（凭证基座优先），如需按用户口述顺序（远端同步在前）改 options 数组即可。

## [2026-12-01] REFACTOR | 工单同步配置页三期：index.vue 按页签拆组件（8608 行 → 父 2947 + 6 子组件）

- 目标：index.vue 单文件 8608 行难维护，按页签拆为 tabs/ 下 6 个子组件（入库流程 2726 / 来源与拉取 1192 / 评论同步 415 / 通知任务 1125 / 统计与分类 1052 / 操作 580 行），父组件只留页壳、根级弹窗（①映射/⑦日志拉取/群消息）、action-bar 与全部脚本。
- 架构：**脚本零搬迁**——全部状态/方法留在父组件，`provide('syncAutomationCtx', {...184 个绑定 + remoteFormRef})` 一次性下发；子组件 `inject` 后按名解构（解构 ref/computed/函数仍是同一实例，跨页签共享状态不变），模板从 index.vue 原样搬运零改写，标识符解析语义与拆分前一致。远端同步链接表单的模板 ref 经 ctx 传回父组件（保存前 clearValidate 校验链路保持）。
- CSS：scoped 样式无法穿透子组件，整体外置 `tabs/sync-automation.css` 全局加载；碰撞类名统一加 sync- 前缀（card-header→sync-card-header、config-card→sync-config-card、action-bar→sync-action-bar、page-intro→sync-page-intro，模板+CSS 同步改）；`:deep()` 剥壳（全局无需穿透语法）；`.config-dialog`/`.condition-help-*` 是 append-to-body 弹层专用不能加页面根前缀。
- 两个坑：①拆分脚本把 `el-tab-pane` 壳连同内容一起替换导致页签导航丢失、内容平铺——pane 壳必须保留、只替换内部内容；②pane 内容换成子组件后，EP el-tabs"默认选第一个 pane"的隐式行为首屏不稳定（首次加载无激活页签），显式 `v-model="activeConfigTab"`（初始 '入库流程'）修复。
- 验证：生产构建通过；dev 实测（81 端口本实例，⚠️80 端口是用户旧实例勿混淆）——首屏自动激活入库流程、6 页签逐一切换内容完整、子组件内 3 弹窗 + 父组件根级 2 弹窗 + 来源与拉取 2 映射弹窗 + 统计枚举弹窗全开、保存/刷新按钮在位、HelpTip 在位、select-v2 虚拟下拉正常、Vue errorHandler + window.onerror 全程零错误、页签懒加载请求与二期设计一致。曾出现"首激活挂起无任何报错"假象，对照实验证明是自动化点击时机过早的偶发，用户真实时序（5s 稳定后）两种路径均稳定复现通过。
- 工具：一次性拆分脚本 `server/scripts/split_sync_tabs.mjs`（gitignore，保留备查）。部署：Web 重建 dist，无服务端变更。

## [2026-12-01] PERF | 工单同步配置页二期：首屏请求按页签拆分 + ①.6 大下拉虚拟化

- 需求：一期（bca52c2e）解决渲染瓶颈后，onMounted 仍并发 11+ 请求；二期拆请求并把 ①.6 每行 2 个数百项字典下拉虚拟化。
- 请求拆分实测口径：el-tab-pane 的 lazy 只惰性渲染模板、组件 onMounted 在页签首次激活才触发（BackendLogConfigCard 自带 onMounted 因此天然页签级）——但主组件 onMounted 的 11 个请求仍全在首屏。改法：el-tabs 加 name + @tab-change，首屏只保留 loadConfig/push-options/AI 选项/工作流状态 4 类；remote+SN 凭证→来源与拉取、群成员状态→通知任务、auto-category stats→操作、趋势枚举→统计与分类，各带 loadedTabNames 幂等标记。两处特殊：①趋势枚举被 ①.6 字典复用，挪到 openFieldRuleDialog 弹窗打开时加载（函数自带幂等守卫，与统计页签双入口安全）；②日志拉取两套 hook 配置与主保存完全独立（独立 API+独立保存按钮，已核实 useSyncConfig 不碰），挪到 openLogPullDialog 只拉一次。首屏实测 13 条资源记录（其中业务接口 6 个，getInfo/getRouters 为框架级）。
- ①.6 下拉：el-select 每行渲染全量 el-option（342 模块 × 行数），换 el-select-v2 虚拟滚动——⚠️ 前提核实：EP 2.10.7 的 select-v2 支持 allowCreate+filterable（defaults.mjs 实证），且**根元素无 el-select-v2 专属类名**（dist/index.css 零命中，复用 el-select 类），DOM 探测要用行为验证（虚拟列表只渲染 11 个可见项）而非类名。回显不受影响（options 数据恒传入）。
- 验证：生产构建通过；dev 实测首屏 6 业务请求；逐页签首切新增请求与设计一一对应（来源与拉取 2 凭证、统计与分类 2 字典、通知任务群成员、操作分类统计）；①.6 弹窗 select-v2 虚拟下拉 11 项可见渲染正常；⑦ 弹窗打开时拉 external/storage 两套配置。测试行已清理未保存。
- 部署：Web 重建 dist。三期（未做）：index.vue 按页签拆组件。

## [2026-12-01] REFACTOR | 工单同步配置页瘦身：表格类卡片收敛为摘要卡+设置弹窗（一期）

- 需求：配置页所有卡片内容平铺展开，页面长、进页慢；分析定案（方案 A+C）——表格类卡片收敛为"状态摘要 + 设置弹窗"，大段说明文字改标题旁问号提示，二期再做请求按页签拆分，三期拆文件。
- 慢的根因不是接口（onMounted 11 个并发请求只是次要因素），而是首屏渲染了 13 张 el-table、205 个 el-select：规则表行内编辑器（①.5 每行 3~4 个 remote UserSelect、①.6 每行 2 个大选项下拉、② 字段表 79 行输入框）全部在 mounted 时挂载。el-tab-pane 的 lazy 只惰性渲染模板，管不住本 tab 内平铺的卡片。
- 改造手法（低风险模式）：只换卡片外壳——`<el-card>+<template #header>` 摘要卡，原表单内容原样搬进同位置的 `<el-dialog class="config-dialog" append-to-body destroy-on-close>`（PC 90%/移动端 fullscreen，v-bind="configDialogAttrs" 统一适配）；绑定与保存 payload 完全不动，语义零变化。一期共收 7 处：①.5、①.6、②、⑧、多维表格字段映射、SN 字段映射（按表弹窗，openSnowMappingDialog 传表对象+下标保持双向绑定）、统计枚举配置（整卡 5 表+外部映射+趋势指标）。弹窗内容与"保存配置"主按钮关系沿用 ① 弹窗先例（footer 提示文案）。
- 新组件 `views/ticket/components/HelpTip.vue`：el-popover trigger=click + QuestionFilled 小问号，内容区 12px/限宽/420px 内滚动；用于 ⓪ 判定顺序、场景×步骤总表场景含义等首屏说明瘦身（el-alert 长描述改一行文案+问号）。首屏 el-alert 从 18 个显著下降。
- 踩坑：hooks 导出的 `notifySendModes` 是普通数组不是 ref，摘要计算属性按 ref 写法 `.value` 会静默失效（命中 `|| []` 兜底显示"未配置"），复用 hook 数据时先确认包装类型。
- 验证：生产构建两轮通过（改后复验）；dev 页面冒烟因本地 dev admin 密码非默认值未完成登录验证，待用户登录后补（静态核查已做：新增 ref/计算属性齐全、绑定项均沿用原模板同名符号）。
- 部署：Web 重建 dist 即可，无服务端变更。二期候选（未实施）：onMounted 请求按页签首次激活拆分、①.6 模块大下拉换 el-select-v2、index.vue 按页签拆组件。

## [2026-12-01] FEATURE | SN 工单对账（snowPull.reconcile）+ 人员规则状态槽位

- 需求：SN 工单返给用户/关闭/改组后离开 queryOverride 过滤范围（prod 实锤 `stateNOT IN6,7,8` + 组过滤），拉取链路永远看不到，内部状态冻结在工作态到不了终态。方案讨论三轮定稿：按工单号 `numberIN` 反查 SN 真实状态回刷（方案 B'），双轨口径防状态打粗。
- 关键实证（全程只读）：INC00001912630 按号反查 `state=Closed`（组/处理人照实返回，无视过滤）；prod 存量 INC/SCTASK 6718 条中 6701 条 sync_scene=bitable_pull（含 sourceSystem 推断），现有 `resolve_service_now_conflict` skip 策略已在保护——**方案讨论中计划新增的 externalSyncConflictPolicy 不需要实施**（曾误判存量单为 external_sync 推送桥来源）；SN API state 是 6 档标准状态，"10. 返回 DFI 工單"等业务文本来自多维表格桥自己的状态字典，与 statusMappings 等值匹配零冲突。sys_choice 接口 403，用逐 state 码查样本的方法拿到完整词汇表。
- 实现：新增对账子服务 `ticket_service_now_reconcile_service.py`（候选收集双轨 LIKE 分流 / numberIN 分批反查 / snowPull 来源走 `sync_single_record` 完整管线、legacy 来源仅终态直改 status+状态历史+snowReconcile 审计、反查不到置 missingStatus、dryRun 演练零写库）；配置段 `snowPull.reconcile` 全配置化（normalize_service_now_reconcile_config）；任务 `reconcile_service_now_ticket_sync`（docstring 契约测试通过）。拉取服务两私有方法改公开（`sync_single_record`/`request_service_now_records`，按工程规范外部调用不得 `_` 前缀）。人员规则（ticketAssignments）新增可选 status 槽位：归一化允许"仅状态无人员"规则、resolve 返回 statusOverride、detect_fields 应用处覆盖（规则 > statusMappings）；前端规则表加状态列（allow-create 支持扩展状态码）。
- 前端：snowPull 卡新增对账段 8 项配置（候选/兜底状态用 allow-create select 兼容 handle_one 等扩展码）；useSyncConfig 默认值/回填/保存三处同步（保存键列表教训已对齐——reconcile 与 rules.status 都进了保存归一化，防漏键回弹）。生产构建通过。
- 测试：新增 test_ticket_service_now_reconcile.py 14 例（配置归一化/分批反查/missing 与 legacy 终态 dry-run/状态槽位/入口跳过）；既有 86 例全绿（assignments/pull/job 契约）。
- 部署欠账：服务端重启 + dist 重建 + prod 需先 git pull；对账默认关闭，启用需配置开关 + 登记定时任务；上线先 dryRun 观察差集。遗留：statusMappings 死条目 `'1线处理'→pending_one`（与 →handle_one 关键词重复、永不命中）由用户自行清理；"待一线处理"状态码（handle_one vs pending_one）由用户配置决定。

## [2026-12-01] CONFIG | 阿里云环境①.5工单→人员映射启用 + SN assigned_to 映射挪移（纯配置，无代码变更）

- 需求：①.5 按模块落当前处理人——POS→jie.xiong@dmall.com、店务/主数据→na.chen@dmall.com、其余→andrew.wong@rtasia.com.hk。
- 生效前提实锤：①.5 规则只补"角色名称为空"的槽位（外部赢设计）；SN 拉取默认把 `assigned_to`（恒为组账号 "RTA SUPPORT (RTA)"）与 `assigned_to.email`（恒为 rta.support@rtasia.com.hk）写进当前处理人，占位 1268/1352 张，规则原样配置等于空转。阿里云两张表的 fieldMappings 是显式完整配置（非空走默认），直接改 targetField 即可，无需动代码：`assigned_to→assignedToRaw`、`assigned_to.email→assignedToRawEmail`（incident/sc_task 各两条，共 4 条）。原始组账号仍落字段映射快照可查，仅不占当前处理人槽位。
- 规则设计：首条命中即停，`contains(module_name,'POS')` → `contains(module_name,'店务')` → `contains(module_name,'Data Management')` → 空条件兜底；contains 大小写不敏感子串，天然覆盖 "POS-客户端"/"POS - 日结"/"Sales Management-POS Scanning"/"店务 - HHT" 等空格变体。字典无"主数据"命名模块，主数据口径=Data Management 前缀（69 张）。槽位全选 currentAssignee（一线=报障人、内部负责人=assignment_group 恒被占位，配了也不生效）；jie.xiong 是系统用户（userId=3，email_matched_user 实证），na.chen/andrew.wong 走纯外部邮箱（ID 置空、名称=邮箱前缀，邮箱保留供飞书@）。notifyOnAssign 保持关。
- 写入流程：导出 automation 配置→本地 move_assignee_mappings+构造 ticketAssignments→过真实 `normalize_sync_config` 校验（strict 语义）→真实条件引擎对 11 个票面模块名冒烟（归属全部符合预期）→服务器备份 `~/sys_config_automation_backup_20261201.txt`→UPDATE→读回复核（规则 4 条启用、挪移 4 条、fieldRules 40 条/snowPull 开关不受影响）→`resolve_ticket_assignment_person` 只读实证三邮箱落点。配置读取无缓存，即时生效，无需重启。
- 前端保存链路安全已核：useSyncConfig.js 保存 payload 对 snowPull.tables[].fieldMappings 原样保留（1580 行），页面保存不会清掉挪移后的映射。
- 遗留：①存量 1268 张 "RTA SUPPORT (RTA)" 当前处理人不自动变，需用户自行批量处理（用户口径：数据处理由用户执行）；②84 条空当前处理人单（主体 sc_task）在下次同步/规则触达时才补位，存量单不会因配置立即回填；③notifyOnAssign 如需分派通知到飞书，页面勾选即可。
- 本地留档：`server/scripts/tmp_aliyun_ticket_assignment_config.py`（构造+校验脚本，可复用不提交）+ `aliyun_automation_config.json`（写入前快照）/`aliyun_automation_config_new.json`（已写入值），scripts 目录 gitignore 不入库。

## [2026-12-01] BUGFIX | PyPI 镜像源整体由清华切换为阿里云（pip + uv.lock 全量换源）

- 现象：换 pip 源后容器启动继续失败——`uv sync --frozen` 下载 quickjs wheel 仍走清华源报 403。根因：`uv.lock` 每个发行版固化了 registry URL（3033 处），`--frozen` 原样使用，pip 的 `-i` 管不到 uv；真正源头是 `pyproject.toml` `[tool.uv] index-url`。
- 修复：`pyproject.toml` index-url 改 `https://mirrors.aliyun.com/pypi/simple/`，同时移除 2026-10-13 清华 TLS 证书过期时加的 `allow-insecure-host` 豁免（阿里源证书正常）；`uv lock` 重新生成，diff 3033 行对称增删、全部包版本号零变化（纯换源）、清华源零残留；报 403 的 quickjs wheel 阿里云端实测 206。
- 清华 403 定性：官方新闻页无 PyPI 相关公告；实测其对 `/packages/` 文件下载有 UA 维度 403 规则（Mozilla/python-requests 确定性拒、pip/curl/无UA 放行），本次事故请求为 pip UA 且同 URL 本机通、部署机 403 → 判定为按出口 IP/频率的动态限流（容器反复重启全量拉依赖易触发），间歇性、无公告、自动解除。
- 教训：镜像源要换就一处定源——`[tool.uv] index-url` 才是唯一事实源，pip `-i`、apt 源只是局部；`uv.lock` 固化 URL 意味着"改配置不重锁"等于没改。换源后必须 `uv lock` 并核对 diff 仅 URL 变化、版本零漂移。
- 部署：dev 容器拉取后重启即可（start.sh + pyproject + uv.lock 三个文件同属本次改动）；上次只改 start.sh 的提交（0d2c2423）不完整，以本提交为准。

## [2026-12-01] BUGFIX | 容器启动装 uv 清华镜像 403 改用阿里云 PyPI 镜像

- 现象：dev 容器启动执行 `start.sh` 时 `pip3 install -U uv` 报 `HTTP error 403 while getting .../uv-0.13.10-py3-none-manylinux_2_17_x86_64...whl`，`set -e` 使启动中断（同为 dev 容器 502 场景，与当日种子导入修复相互独立）。
- 根因：清华 PyPI 镜像站对包文件下载限流/拒绝（索引页可访问、wheel 本体 403），非凭证或网络问题。
- 修复：`server/start.sh` 第 38 行 pip 源由 `pypi.tuna.tsinghua.edu.cn/simple` 改为 `mirrors.aliyun.com/pypi/simple/`，与脚本内 apt 已用阿里云 debian-archive 归档源的口径一致；阿里云端同路径 wheel 实测 200。
- 部署：需同步 start.sh 到部署机并重启容器；后续注意 uv sync 的依赖下载源由 pyproject/uv 配置决定，与本次 pip 源无关。

## [2026-12-01] BUGFIX | 种子导入模块 scripts→config 迁移（修复 2e96e8fc 目录治理误伤导致 dev 容器启动崩溃 502）

- 现象：dev 环境（192.168.100.12 容器 qtr-api）部署最新代码后 `https://qtr.tinkerlab.top:8200/prod-api/*` 全部 502；容器日志实锤 `ModuleNotFoundError: No module named 'scripts'`，supervisor 反复拉起失败进 FATAL；容器内依赖（fastapi 0.162.5/starlette 1.10.0/pydantic 2.14.3/orjson 3.13.0）完好，与同日 orjson/框架升级无关。
- 根因：11-30 提交 2e96e8fc「临时脚本目录治理」把 `server/scripts/` 整目录退出 git 跟踪并加 .gitignore，**连带删除了 `seed_init_sql.py`（340 行 AUTO_SEED 正式功能实现，服务启动链路 `config/get_db.py` import 它）**。本机因目录里有未跟踪的残留文件一切正常（pytest 1413 通过也基于此假象），dev 按 git 代码构建镜像（Dockerfile `COPY . /app`）则 `/app/scripts` 不存在 → 启动即崩。教训：**"临时脚本目录"整目录退跟踪前必须逐文件核对是否有正式代码被引用（grep import 链），本地验证通过≠仓库自洽——残留文件会掩盖一切。**
- 修复：`seed_init_sql.py` 迁入正式包 `config/seed_init_sql.py`（文件头注释记录迁移背景），`config/get_db.py` 的 import 改 `from config.seed_init_sql import auto_seed_if_needed`；命令行入口改为 `python -m config.seed_init_sql`；删除 scripts 下旧残留文件。全项目 grep 确认无其他引用点（仅 get_db.py 一处 import + 文档无路径级引用）。
- 排查中的连带发现（非本次问题，记录备忘）：subprocess 直调 `init_create_table()` 时 sys_* 基础表建不出来（0 表）——因 sys_dept/user/role/menu 等模型靠 **server.py 导入链**注册，`get_db.py` 内只有少数 do 的显式导入；正常服务启动无此问题。验证种子功能必须先预载全部 sys do 模块。
- 验证：干净 sqlite 空库全流程实测——预载 9 个 sys do 模型后 `init_create_table()` 完整跑通，`初始化数据导入完成：backend=sqlite, tables=14, statements=423`，sys_user=2 行/sys_menu=176/sys_dict_data=85；幂等性验证（已有数据跳过）通过；pytest 1413 passed；`python -m config.seed_init_sql --help` 可执行。ruff I001 为 cf91c8b8 起的历史存量非本次引入。
- 部署：dev 重新构建镜像部署后 8200 即恢复；prod（阿里云）当前跑旧代码未受影响，但**下次 git pull 到含 2e96e8fc 的版本前必须带上本修复**，否则同崩。

## [2026-12-01] FEATURE | ResponseUtil 序列化链路 orjson 化（22x 提速 + 78% 内存降幅，浏览器全站回归捕获并修复 model 实例序列化缺陷）

- 背景：上一条升级记录的量化评估落地实施。全站接口统一走 `ResponseUtil` → `model_dump → jsonable_encoder → JSONResponse(json.dumps)` 手动序列化，其中 jsonable_encoder（fastapi 纯 Python 兼容层）占链路约 85% 耗时。
- 实现：
  - 新增 `utils/json_serialize_util.py`：`dump_json_bytes()` 统一序列化出口——orjson 快路径（`orjson.dumps(payload, default=_dump_json_default)`），default 钩子按序处理 **pydantic BaseModel 实例（model_dump(mode="json") Rust 内转换）→ set/frozenset（转 list）→ 其他罕见类型（str() 兜底）**；orjson 仍抛 TypeError 时整体回退旧链路（jsonable_encoder + 紧凑 json.dumps），接口契约零变化。
  - 改造 `utils/response_util.py`：六个封装（success/failure/unauthorized/forbidden/error）收敛为 `_merge_payload` + `_build_response` 两个私有出口（消灭 5 处复制粘贴），`model_content` 的 dump 加 `mode='json'` 让 pydantic-core 预转换；`JSONResponse` 换成 `Response(content=bytes, media_type='application/json')` 直出字节。
  - `exceptions/handle.py`：原从 response_util 转发的 `JSONResponse/jsonable_encoder` 导入改直连 fastapi（response_util 不再 re-export）。
  - `pyproject.toml`：显式加 `orjson==3.13.0`（0.115 起被清出 fastapi[all] extra，须自加）。
- ⚠️实施中被浏览器回归抓住的真缺陷（价值最大的一环）：首版 default 钩子只写 `default=str`，而**全站存在 367 处 `ResponseUtil.success(data=...)`，其中大量直接传 Pydantic 模型实例**（旧链路靠 jsonable_encoder 自动转 dict）。orjson 遇模型实例走 default=str → **整个模型被 repr 成字符串**（`"ticket_id='2073182006451200' ticket_no=..."`），工单详情页（getTicketSummary）首屏全空、字段全"-"。修复=钩子内 BaseModel 分支 `model_dump(by_alias=True, mode='json')`。**教训：序列化器替换的 default 钩子必须覆盖"业务实际会塞进 payload 的所有类型"，先 grep 调用面再定钩子，浏览器全站回归是此类改动的必要验收，单元冒烟测不到 data=模型实例的形态。**
- 等价性验证：模型实例/list 模型/set/datetime/date/中文/None 全部与旧链路逐字段一致；响应字节数相同（64873B）。
- 性能实测（真实 ResponseUtil 链路，500 行 rows x200 次均值）：旧 42.9ms/次 → 新 2.31ms/次（**18.6x**）；峰值临时内存 1195KB → 257KB（**-78%**）。
- 验证：pytest 1413 passed；ruff 新文件零告警；dev 重启后浏览器全站回归（34 核心页 + 工单详情下钻 INC00002284775 与升级前渲染一致：标题/编号/模块/人员/描述全出，审计钩子 0 JS 错误 0 接口异常）。
- 部署：仅服务端重启；无 SQL、无前端改动。
- NaN 口径：orjson 对 NaN 输出非标准字面量（旧链路 json.dumps allow_nan=False 抛错→500）——业务本不应产生 NaN，保持 orjson 默认行为不额外清洗。

## [2026-12-01] OPT | 工单→人员映射分派通知改为只圈变更后的人（changed_roles 过滤）

- 背景：①.5 分派通知（notifyOnAssign）原实现 @ 命中规则的全部三个角色（roles 里所有能解析出 open_id 的人），用户反馈"所有人都圈有点太过了"，拍板改为只圈变更后的人。
- 实现：
  1. `TicketSyncGroupPushService.resolve_assignment_changed_roles`（新增公开 classmethod）：主链路已有"同步前六元组快照"（`previous_assignment`，新建工单为 None），逐角色对比前后 (id,name)：值有变化且**当前值就是规则映射人**才进入 changed_roles。第三条判定是误圈防护——规则只补位空角色，若该角色是外部换人（当前值≠规则人），圈规则里配置的人等于 @ 一个根本没被分派的人。
  2. `notify_ticket_assignment` 新增 `changed_roles` 参数：非 None 时按其过滤 @ 与角色行（为空→reason=no_changed_roles 跳过不发）；None=兼容旧调用按全量角色圈（仅存量测试走这条）。**digest 同步改为绑定被圈角色集合**而非全量 roles——这是必要改动而非顺手：若 digest 仍绑全量，首轮只圈 A（digest 含 A+B），后续 B 变化时 roles 不变 digest 命中→B 永远收不到通知。
  3. 调用点 `TicketSyncService.sync_external_ticket`：assignment_changed 判定后先算 changed_roles 再传入。
- 验证：`pytest tests/test_ticket_assignments.py` 21 passed（新增 TestResolveAssignmentChangedRoles 三例：新建全圈/更新只圈变化角色/外部换人不圈规则人 + changed_roles 空跳过例；主路径测试改传 changed_roles 验证 digest 绑定被圈集合）；ruff 三个改动文件全过。
- 部署：仅服务端重启；无 SQL、无前端改动、无配置键变化（notifyOnAssign 语义增强，开关默认值不变）。
- 教训：**"防重 digest 绑定什么集合"必须与"实际通知了谁"同源**——通知范围收窄后 digest 若仍绑全量候选集，会把"未通知的人"也标记成已通知，属静默丢单；改通知范围时 digest 口径是必查项。

## [2026-11-30] OPS | fastapi 0.109.1→0.162.5 / pydantic 2.7.1→2.14.3 / starlette 0.35.1→1.7.0 依赖升级（Range 断点续传根治下载问题）

- 背景：unidata 批量导出大文件下载在 Edge 上"一次瞬时断流→永久 Network Error"（Edge XHR 自动续传探测 `Range: bytes=31878-31878` 撞上 starlette 0.35.1 无 206 能力，回 200 全量被判死，重启浏览器才恢复，详见 memory unidata-export-download-network-error-diagnosis）。根治=服务端支持 Range/206；fastapi 0.109.1 硬钉 `starlette<0.36`，必须连 fastapi 一起升。用户拍板取"Python 3.10 内上限"组合。
- 版本组合（uv lock 实测，Python 3.10.11）：fastapi[all]==0.162.5（0.162.6 起弃 3.10）、pydantic==2.14.3（0.140 起要求 ≥2.9）、starlette 1.7.0（1.8.0 起要求 ≥3.11；uv 按 python_full_version fork 解析，3.11+ 会装 1.10.0）、httpx/uvicorn 等既有钉版本全部不动。升级收益：FileResponse 原生 Range/206（Edge 断点续传真正可用）+ 0.130 Pydantic Rust JSON 序列化（官方口径 2x+）+ SSE/流式/请求体上限等。
- 适配改动 3 处（全部为兼容性最小修改）：
  1. `tests/test_ticket_db_browse.py`：fastapi≥0.137 起 `include_router` 不再把子路由拍平进 `app.routes`（新增 `_IncludedRouter` 包装），测试遍历 `app.routes` 注册认证替身失效（3 个 over_http 契约测试全挂，报"未提供认证信息"）；改为遍历 `ticketDbController.routes`（依赖仍挂在控制器路由的 APIRoute 上，`Depends.dependency` 属性名也变了——`d.dependency` 而非旧 `d.call`）。
  2. `module_hrm/entity/vo/case_vo.py`：pydantic≥2.14 对任意类型字段（IsInstanceSchema）生成 JSON Schema 直接抛 `PydanticInvalidForJsonSchema`，`CaseRunModel.http_client: httpx.AsyncClient`/`semaphore: asyncio.Semaphore` 两个运行时槽位致 `/openapi.json` 500；改 `PrivateAttr`（`_http_client`/`_semaphore`），pydantic v2 规定私有属性必须下划线前缀；同步改 3 个使用点（runner_controler/runner_service 赋值、case_runner 读取）。私有属性不进 model_dump、不进 Schema，语义严格等价。
  3. 排查期间确认 `ORJSONResponse/UJSONResponse` 在 0.162.5 仍存在（已弃用未移除），`log_annotation.py` 的 isinstance 引用不受影响，无需改。
- 验证：pytest 全量 1409 passed（含修复后 over_http 契约测试）；dev 环境真实启动（Agent manager/飞书监听/指标采集全拉起）、/openapi.json 200（1.16MB/641 paths）、/docs 200、/captchaImage 200、动态 CORS 预检 204+完整响应头、OAuth2 表单登录链路正常（验证码已开启未走完整登录，admin 密码非 admin123 不再猜）；Range/206 用隔离环境对 **starlette 1.7.0（与真实环境同版本）** 实测：`Range: bytes=31878-31878` → `206 Partial Content + accept-ranges: bytes + content-range: bytes 31878-31878/100000`，全量请求 200 字节完整。
- ruff 494 个错误为存量基线（E501 等，ruff 版本未变 0.15.0），与本次无关未动。
- 部署：仅服务端重启（依赖随代码部署），无 SQL、无前端改动。
- 教训：①升级 fastapi/pydantic 这种"平台级"依赖，必须先在隔离目录跑 `uv lock` 解析验证+进程内 `app.openapi()` 全量触发（一次性暴露全部 Schema 兼容问题，比逐接口重启试探快一个数量级）；②pydantic 2.14 把"任意类型字段生成 JSON Schema"从容忍变为抛错，凡是模型上挂运行时对象（client/锁/信号量）的写法都会在 /openapi.json 集中爆炸，运行时槽位一律用 PrivateAttr；③starlette/uv 按 Python 版本 fork 解析（同 lock 不同 py 版本装不同 starlette），验证必须对准真实运行版本的精确次版本号。
- 未做：fastapi 0.165（需 Python ≥3.11 + starlette ≥1.6 + pydantic ≥2.9），随 Python 升级专项再评估；`HTTP_422_UNPROCESSABLE_ENTITY`/`regex=` 两个弃用警告（starlette/fastapi 仍兼容，后续顺手清理）。
- 序列化收益实测（11-30 补充）：fastapi 0.130 宣称的"Rust JSON 序列化 2x"只在路由声明 `response_model` 时生效，**本项目全站走 ResponseUtil → model_dump → jsonable_encoder → JSONResponse 手动序列化，不走该路径，2x 收益吃不到**。基准（500 行 x10 字段，单次 15.12ms）：model_dump 7%（pydantic-core Rust，2.7.1 起就是 Rust，升级改善 <1%）、jsonable_encoder **85%（纯 Python 兼容层，本次无变化）**、json.dumps 7%。内存亦无显著变化。若未来想吃序列化红利，方向是 ResponseUtil 换 orjson 直序列化（覆盖 92% 耗时段），属独立优化不绑本次升级。
- orjson 改造量化评估（12-01 补充，基准脚本 `scripts/bench_orjson.py`，三路径口径与 ResponseUtil/starlette 实现严格一致）：**方案B（model_dump(mode="json") + orjson.dumps）比当前链路快约 22 倍**（500 行：53.9ms→2.4ms；100 行：10.0ms→0.43ms），峰值临时内存降约 63%（1360KB→502KB）；方案C（model_dump_json 拼装）反而略慢于 B。响应内容三路径解析后全等（输出字节数相同）。三个关键认知：①"orjson 被移出 fastapi[all]"系误传——0.109 时代就在 extra 里，0.115 起随 ORJSONResponse 弃用被清理，属依赖瘦身非性能否定，ORJSONResponse 类本身仍在可自行加依赖使用；②NaN 边界与直觉相反：starlette JSONResponse 用 allow_nan=False 本就抛错（当前基线遇 NaN 即 500），orjson 反而容忍 NaN 输出非标准 `NaN` 字面量——改造时用 orjson.OPT_ 序列化选项或 default 兜底，行为差异点在"报错时机"而非"是否报错"；③orjson 原生吃裸 datetime 输出 ISO8601（json.dumps 直接 TypeError），mode="json" 预转换后的产物两边都安全。未实施，等用户拍板。

## [2026-11-30] BUGFIX | 场景×步骤总表 ServiceNow 列 ⑦ 三开关保存后回弹关闭

- 现象：syncAutomation 页「场景 × 步骤 开关总表」中 ServiceNow拉取 列的 ⑦ 自动识别 / ⑦ 自动拉日志 / ⑦ 自动 AI 分析，打开后点保存立即弹回关闭；其他列不受影响。
- 根因：前端保存 payload 重建段（`useSyncConfig.js` 原 1887-1899 行）用显式对象**整体替换** `payload.automationConfig`，只列了 12 个键，漏掉 `autoIdentifyOnSnowPull` / `autoLogPullOnSnowPull` / `autoAiAnalysisOnSnowPull`；后端 `normalize_sync_config` 用 `{**default_automation, **provided}` 兜底，缺键回落默认值 `False` 落库，保存成功后 `loadConfig()` 回读即显示关闭。读写两端不对称：表单读取段（applyConfigToForm，1202-1212 行）当初随 snowPull（09c76936）加了三键，保存重建段漏改。
- 修复：重建对象补齐三键并加注释说明"必须覆盖全部 15 个开关键"；纯前端一处改动，后端归一化本就正确无需动。
- 排除项：同表 ③ `snowPullEnabled`（1817行）、⑤ `translateOnSnowPull`（1833行）、⑥ `runOnSnowPull`（1802行）、⑧ `sendAfterSnowPull` 均确认在各自 payload 段正常提交，无同类缺键。
- 教训：与 mitm"删字段须清读写两端"同型——给配置段新增键时，必须同步检查"表单读取构建 / 保存 payload 重建"两处显式键列表，两处都是白名单式重建，漏一端即静默丢数据（保存成功但值被默认值覆盖，无任何报错）。
- 验证：esbuild 解析通过；完整验证需 Web 重建 dist 后在页面实测开→保存→刷新仍为开。

## [2026-11-29] OPS | snowPull 凭证/绑定/字段映射/定时任务两环境配置（dev 待网络恢复）

- 背景：snowPull 代码链路已就绪（09c76936/a134138b），需要给 prod（阿里云）与 dev 环境落配置：凭证、绑定、字段映射、定时任务；任务只登记不启用，账号密码先占位（111/222）由用户后续在凭证管理改真实值。
- 落点与手法：全部走 pymysql 直写（临时脚本 `server/_tmp_snow_config.py`，幂等可重跑，dev 未完成前保留）。四件事分别是：`auth_credential`（credential_type='basic_auth'，secret JSON `{"username","password"}`，Fernet 密文=sha256(JWT_SECRET_KEY) 派生，dev/prod JWT 密钥相同故密文通用）、`auth_credential_binding`（business_type='ticket_servicenow_pull' + projection_type='basic_auth'，validate_binding 有硬校验）、`sys_config` 的 `ticket.sync.automation` 合并 `snowPull` 段（fieldMappings 显式落 15 项内置默认映射便于页面维护，enabled=true，instanceUrl 按环境分 prod/dev 实例，sc_task 暂关，commentSync 暂关）、`celery_periodic_task` 登记 `pull_service_now_ticket_sync`（cron 0-59/10，enabled=0）。
- 关键坑：①表结构强约束——`celery_periodic_task` 的 `one_off_consumed`/`run_count`/`create_time`/`update_time` 无默认值，INSERT 必须显式给值，逐列试错三轮才齐；②凭证密钥生效链——`load_dotenv(.env.{env})` 先于 `.env.base` 且默认不覆盖，生效密钥来自环境文件而非 base（用 base 密钥解密会 InvalidSignature，用 env 密钥成功，已从库回读密文验证 `{"username":"111","password":"222"}` 可还原）。
- prod 结果：credential_id=11、binding_id=11、task_id=2000026（enabled=0）、snowPull 段写入（15 项映射）；dev 库 192.168.100.12 不可达（历史已知 TCP 超时），网络恢复后重跑 `_tmp_snow_config.py` 即可补齐（幂等，prod 部分会自动跳过已存在项）。
- 后续：用户在凭证管理改真实 SN 账密 → 在定时任务页启用任务 → 观察首轮拉取日志（CREDENTIAL_EXPIRED/snow_conflict_bitable_owner 等语义见 job_tasks.md）。

## [2026-11-28] FEATURE | 站点备案信息可视化配置（版权文案 + ICP 备案号 + 内页页脚开关）

- 背景：平台备案号申请下来前网页无备案信息展示位；诉求是"初始为空不展示，申请到后后台配置即显示"，且不能靠改代码重新构建解决。方案评审后确定复用既有「系统管理-系统配置」全局配置机制（sys_config 表 + Redis 缓存 + 可视化页），不新建独立模块。
- 实现：
  - 配置键（`GlobalConfigKey` 新增 3 个，`sys.global.*` 系）：`sys.global.icpNumber`（ICP 备案号）、`sys.global.copyrightText`（版权文案）、`sys.global.layoutIcpVisible`（登录后内页页脚展示开关）。语义约定：空串=不展示；这一组是公开展示信息、无敏感语义，**不设环境变量回退**（与 `sys.global.*` 其他键"未配置回退 env"的约定刻意不同，注释已说明）。
  - `global_config_service`：GET 组装回显（未配置回退空串/False）、PUT 逐项 upsert（文本 strip 后落库）、`ensure_param_config_rows` 启动种子补 3 行（幂等，存量库下次启动自动补齐无需手动 SQL）、新增公开方法 `get_site_footer_services(redis) -> SiteFooterModel` 作为免登录下发统一出口。
  - 下发通道两条，均为既有请求顺带携带，零额外请求：`/captchaImage`（免登录，登录页用）响应模型 `CaptchaCode` 加 `icpNumber/copyrightText` 可选字段；`/getInfo`（登录后，内页页脚用）控制器组装 `CurrentUserModel` 时填充同字段 + `layoutIcpVisible`。
  - 前端：登录页启用原本注释掉的 `.el-login-footer` 占位（配置空 v-if 不渲染，备案号按合规要求 `<a>` 链至 beian.miit.gov.cn，`rel="noopener nofollow"`）；新增 `layout/components/FooterBar.vue`（`.main-container` 是 `grid-template-rows: auto 1fr`，footer 作第三个 grid 子项自然占一行 auto 高度，不影响 app-main 的 1fr）；user store 从 getInfo 回填 3 字段；系统配置页新增「站点展示（备案信息）」卡片。
- 语义细节：保存时 `None=不修改 / ''=清空`，用户清空输入框保存即恢复"不展示"；公安备案号暂不支持独立字段，可并入版权文案展示（文档已注明）。
- 验证：ruff 仅余 captcha_controller 既有 E501（改前已存在，非本次引入）；`pytest -k "global_config or config"` 250 passed；`npm run build:prod` 通过。
- 部署：服务端重启 + Web 重建 dist；无建表/迁移 SQL（种子行启动自动补齐）。
- 教训：给免登录接口（captchaImage）加下发字段时，新字段必须限定为公开展示信息，禁止顺带携带任何内部配置；`CurrentUserModel` 作为登录态通用模型，新增可选字段比新开公开端点更省请求，但语义上属于"站点配置搭了认证响应的车"，后续若站点级配置变多应考虑独立 `/public/websiteConfig`。

## [2026-11-28] FEATURE | 初始化种子数据自动导入扩展到 MySQL（sqlite/mysql 同管线）

- 背景：原自动 seed 仅 sqlite 生效（`SQLITE_AUTO_SEED`，`scripts/seed_sqlite_from_init_sql.py` 裸 sqlite3 执行），MySQL 新库的初始用户/字典/菜单要手动跑 `sql/apitest.sql`；且该 SQL 含 `drop table if exists`，手动执行到已有库有清库风险。
- 实现：
  - 配置改造：`DataBaseSettings` 三个 sqlite 前缀键改为通用键 `auto_seed`（默认 True）/`seed_sql_file`/`seed_table_prefix`（env 键 `AUTO_SEED`/`SEED_SQL_FILE`/`SEED_TABLE_PREFIX`），`.env.base`（false→true）与 `.env.dev` 同步换键；prod/test 未显式配置，继承默认开启（存量库表非空自动跳过，行为不变）。
  - 脚本重构：`seed_sqlite_from_init_sql.py` 删除，新建 `scripts/seed_init_sql.py` 通用版——解析/列补全/幂等判断不变，执行端从裸 sqlite3 统一改为 SQLAlchemy engine（sqlite 与 mysql 同一份管线）；sqlite 分支保留方言归一化（sysdate()→CURRENT_TIMESTAMP、去反引号），mysql 执行原始语句（sysdate()/反引号原生支持）。
  - 幂等保护不变且加强：目标表（sys_ 前缀）任一非空整批跳过；缺目标表直接报错提示先建表；导入整体单事务（engine.begin），任一语句失败全量回滚（原 sqlite3 路径是逐条 commit 语义，现更严格）。
  - 启动接入：`config/get_db.py` 的 `init_create_table()` 末尾改调 `auto_seed_if_needed()`；CLI 入口保留（`python scripts/seed_init_sql.py --create-schema --clear-existing`）。
- 菜单口径拍板（未动代码）：`sys_menu`/`sys_role_menu` 种子行**保留**在初始化 SQL——启动的 `sync_registered_menus` 虽会自动建菜单，但普通角色（role 2）的菜单授权（93 条 sys_role_menu）没有任何代码侧注册机制，且依赖固定 menu_id 锚点；admin（role 1）在 login_service 走 `*:*:*` 不依赖授权行。若未来要剔除 SQL 菜单，必须先做角色授权代码化。
- 测试：解析+导入管线用 sqlite 实测（见会话验证）；MySQL 路径逻辑同管线、方言差异仅 sysdate()/反引号原生支持，未对真实 MySQL 实测。
- 部署：服务端重启即可（新库自动初始化；已有库空表判断跳过，无数据风险）。
- 教训：启动期自动 seed 的安全边界=「只取 INSERT、不碰 DDL、空表才导、单事务」；MySQL 风格初始化脚本里的 `drop table` 永远不能进启动链路。

## [2026-11-26] BUGFIX | AI 仓库映射重复添加 1062 裸抛前端 + 列表版本号列空白

- 背景：prod 新增仓库映射（项目 1931574256135168 + 版本 2075973692263424）报 500，响应 msg 为完整 pymysql 1062 Duplicate entry（uk_ticket_ai_repo_mapping_project_version 唯一键）原始 SQL 错误；同时列表页"版本号"列全空。
- 根因一（唯一冲突裸抛）：`save_repo_mapping_services_async` 新增/编辑路径完全没有按唯一键口径预检——DAO 既有 `get_repo_mapping_by_project_and_version_id_async` 只查 enabled=True（用于仓库解析），唯一键却覆盖停用记录；controller 统一 `except Exception: ResponseUtil.error(msg=str(e))`，IntegrityError 的 SQL 原文直达前端。该版本此前已有映射（可能停用），用户新增即撞唯一键。
- 根因二（版本号列空白）：异步版 `list_repo_mapping_services_async` 的 decorate 漏了 `version_key` 赋值（同步版 4291 行有、异步版没有——异步化迁移漏字段的复发模式，`test_repo_mapping_list_uses_orm_entity_before_response_serialization` 早有断言但跑的是同步版拦不住异步版），响应模型 `version_key` 恒为 `""`，前端列 prop="versionKey" 恒空。
- 修复：
  - DAO 新增 `get_repo_mapping_by_project_version_any_async`（不过滤 enabled、支持 exclude_mapping_id，与唯一键同口径）。
  - service 新增 `_check_repo_mapping_conflict_async` 私有预检：新增与编辑（排除自身）均前置校验，冲突返回友好文案（含已有分支与启用状态，提示直接编辑）；try 块追加 `except IntegrityError` 窄兜底（预检后并发窗口），rollback 后返回友好提示而非裸抛。
  - 异步版 decorate 补 `version_key=item.version.version_key`。
- 测试：新增 `tests/test_ticket_ai_repo_mapping_save_conflict.py` 3 用例（停用记录也拦截/无冲突新增成功且 SSH 归一落库/编辑改绑冲突拦截+排除自身放行）；既有版本关联测试 3 passed。
- 部署：仅服务端重启（前端无代码改动，版本号列由后端字段修复，无需重建 dist）；无建表/迁移 SQL。
- 教训：异步化迁移时 decorate 类逐字段拼装方法极易漏字段，同步版与异步版并存期间契约测试必须覆盖异步版（或抽公共装饰函数单一来源）；"唯一约束"类数据库错误必须在 service 层按业务口径预检转友好文案，controller 的 `msg=str(e)` 只该兜真正的未知异常。

## [2026-11-27] IMPROVE | snowPull sc_task 适配实证（requested_for 走父单 dot-walk）+ Description 溯源脚本

- sc_task 字段实证（脚本 79 字段全量+白名单对照）：requested_for/caller_id/u_site/u_dfi_subcategory/category/subcategory 均不在 sc_task 表上（Table API 对 sysparm_fields 无效字段静默剔除，24 请求返 16 即证据）；web 页 Requested for = 父单 RITM 的字段，dot-walk `request_item.requested_for(.email)` 实证可用；sc_task 默认映射补 `request_item.requested_for(.email)→reporterEmail` 两条（incident 无 request_item 引用自动剔除，两表互补），白名单同步补该 dot-walk 与 u_rich_description。
- ticketModle 必填缺口：sc_task 无 u_dfi_subcategory/category/subcategory → 用 ①.6 归属规则按条件写 moduleId（零代码）；description 本表空由既有 short_description 兜底。
- Description 溯源：web Details 的大段描述不在 sc_task/RITM/REQ 本表字段（全部 API 空），疑为目录变量（sc_item_option，set=父RITM sys_id）；已加脚本第 8 段溯源（RITM 本表→目录变量 Q/A→REQ 本表三方比对），待用户跑结果定方案（一期先用 short_description 兜底）。
- sys_audit 403 与 comments 0 条定性：服务账号缺 journal 字段级读 ACL（incident.comments 拼接也返回空即证据），需管理员授权 sys_journal_field 读+comments/work_notes 字段读后 commentSync 才能实跑。
- 部署：服务端重启（白名单与默认映射变更）。

## [2026-11-26] FEATURE | 工单字段归属规则（ticketFieldRules）上线

- 背景：SN 工单商家/模块/门店需要多字段组合判断（location 判商家、报告人/门店账号判地区、u_site 判门店），现有关键词映射（单字段 keywords）表达不了；且用户确认归属判断与人员判断逻辑不同，拆成独立规则段（不并入 ticketAssignments）。
- 实现：
  - 配置 `ticket.sync.automation.ticketFieldRules`（enabled/rules[{name,condition,assignments{projectId,moduleId,ticketStore}}]）：normalize strict=True 校验条件语法（同圈人规则口径），assignments 全空规则保存时剔除。
  - 解析 `resolve_ticket_field_rules`（首条命中即停）接入 detect_fields 头部：规则命中→projectId/moduleId 按主键直查 HrmProject/HrmModule 短路关键词链（查不到记告警走原链兜底）、ticketStore 覆盖门店文本供门店解析链；未命中走原关键词链兜底（存量配置零影响）。
  - 条件字段集 `_build_assignment_condition_fields` 增加 snapshot_keys 并入：external_field_mapping 快照键（fieldMappings 的 targetField 名）补充进条件字段（不覆盖模型键，识别结果优先）——任意外部字段（location/u_site/requested_for…）经 fieldMappings 搬运后即可在规则条件中引用，实现多字段组合判断。
  - snowPull 字段白名单补 requested_for/requested_for.email/u_site/location；默认映射补 requested_for→reporterName（incident 无此字段空值跳过、sc_task 无 caller_id，申请人/报障人统一落报告人）。
  - 门店双源结论：探查发现 AI 提取门店的裁决机制已存在（延后后处理 extract_ticket_sync_fields→apply_extract_to_sync_object（select_store_id 选择+selection_reason）→重跑 detect_fields），u_site→ticketStore 配置即接入同一裁决体系，无需新代码（零代码配置项）。
- 前端：入库流程页签新增「①.6 工单字段归属规则」卡片（规则表：名称/条件/项目ID/模块ID/门店编码）。
- 测试：tests/test_ticket_field_rules.py 9 用例（首条命中/组合条件/语法跳过/strict/空规则剔除/快照键并入不覆盖识别结果）+ 相关套件 168 passed；ruff 清零。
- 文档：sync-automation.md ①.6 章节 + 6.6 默认映射更新（含零代码配置指引）+ history；wiki/features/ticket-field-rules.md + index。
- 教训：①AI 提取能力调研要先找"提取结果写到哪里、谁消费"再下结论——aiSyncExtract storeName 的双源裁决链（select_store_id）其实已存在，避免了重复建设；②detect_fields 头部插规则时注意 ticket_store 变量定义顺序（L126 先于规则块），覆盖点要放在规则解析之后。
- 部署：服务端重启 + Web 重建 dist；无建表/迁移 SQL。

## [2026-11-26] FEATURE | 工单→人员映射（ticketAssignments）上线

- 背景：外部单（尤其 SN 拉取）不带人员信息，需要按规则自动补位当前处理人/一线/内部负责人并可选 @ 通知。用户经三轮讨论收敛形态：从"模块→人"泛化为"**工单→人**"（条件→人员，与圈人规则同构），条件复用群推送推送条件引擎，人员槽位兼容人员库 userId 与纯邮箱。
- 实现：
  - 配置 `ticket.sync.automation.ticketAssignments`（enabled/notifyOnAssign/createThreadIfMissing/notificationChatIds/template/rules）：normalize strict=True 校验条件语法（同 mentionRules 口径），三槽位全空的规则保存时剔除；条件求值运行时语法错误按不命中跳过。
  - 解析 `TicketSyncFieldMappingService.resolve_ticket_assignment`（首条命中即停）+ `resolve_ticket_assignment_person`（userId→SysUser 主键；email→先反查 SysUser，未命中=外部邮箱人：ID 置空/名称邮箱前缀/邮箱保留——用户拍板口径）。
  - 接入 `detect_fields` 尾部兜底：仅对"角色名称为空"（外部无人员信号）的角色补位；外部带人→外部赢（bitable 单零影响）；外部有名解析失败→防串人口径优先不回填 ID。条件字段=`_build_assignment_condition_fields`（载荷字段基底+识别结果覆盖：module_name/status/project_name/merchant_name 以识别值为准）。
  - 邮箱快照：appliedEmails 写 `extra_data.external_field_mapping`（currentAssigneeEmail/reporterEmail/internalOwnerEmail），圈人规则/群推送 @ 按工单字段取邮箱自然成立。
  - 通知 `TicketSyncGroupPushService.notify_ticket_assignment`：digest=sha256(ticketNo+roles) 防重写 `extra_data.ticket_assignments`（独立键，避开同步元数据白名单重建）；邮箱→open_id→`<at>` 标签；发送路径=有锚点回帖→notificationChatIds 直发+写锚点→createThreadIfMissing 走 send_group_message_for_ai_reply 建话题回帖→否则跳过；凭证 groupPush 回退 feishuAuth；模板 {ticketNo}/{title}/{ruleName}/{mentions} 未带 @ 自动追加。
  - 主链路钩子：sync_external_ticket 在排查评论入库后调用（变更判定=created 或人员六字段前后不一致），通知失败仅记日志不影响同步结果；通知前重取工单保证锚点/extra_data 新鲜。
- 前端：入库流程页签新增「①.5 工单→人员映射」卡片（规则表：名称/条件/三角色槽位，槽位=人员库 UserSelect 与邮箱输入二选一 radio，切换清空另一来源；保存剥离 UI 辅助 mode 字段）。
- 测试：`tests/test_ticket_assignments.py` 17 用例（规则匹配/语法跳过/槽位解析三分支/strict 校验/空规则剔除/通知门控/digest 防重/独立群发送/锚点回帖/无锚点跳过）+ 相关套件 162 passed；ruff 本会话文件清零。
- ⚠️mentionRules 保留不删（用户确认）：统一映射后群推送 @ 走四角色兜底自然成立，圈人规则覆盖特殊场景；文档已标注降级说明。
- 教训：bash heredoc 两次尾部截断（本会话第三次），写文件必须用编辑工具；跨行替换测试参数时按精确行内容替换（含缩进），宽松 pattern 会静默 no-op。
- 部署：服务端重启 + Web 重建 dist；无建表/迁移 SQL。

## [2026-11-26] FEATURE | ServiceNow 评论同步二期上线（snowPull.commentSync 独立通道）

- 背景：一期评论不进工单载荷/哈希（journal 追加会推高 sys_updated_on，纳入哈希会让 RTA 内部日志高频刷出无意义 revision），评论按设计文档第 10 节口径走独立通道。设计口径：数据源 `sys_journal_field` 底表、幂等键 journal sys_id、写评论不动 revision/后处理、work_notes 默认关。
- 实现：
  - `_sync_table_comments`（ticket_service_now_pull_service）：工单范围=本轮窗口拉到的记录（快照跳过的单也走评论同步——评论追加使记录进窗口但工单哈希不含评论）；按 `get_ticket_by_no_sync` 解析内部工单并做 **snow_pull 来源门控**（`external_sync.sourceSystem==snow_pull`，防止 SN 备注挂到外部推送/多维表格来源的同号工单）；journal 批量查询 `element_idIN<ids>^elementINcomments[,work_notes]^sys_created_on>=窗口起点^ORDERBYsys_created_on`（offset 分页防循环复用）；逐条经 `TicketCommentCoreService.upsert_synced_comment` 幂等写入（幂等键 `sha256(snow_comment|{element_id}|{journal_sys_id})`，与 bitable_comment 键同构；content_hash 双口径；`work_notes`→`is_internal=True`；评论人取 display_value 的 `sys_created_by`）。
  - HTTP 层抽出通用 `_request_service_now_list`（工单/ journal 共用，GET-only 护栏保留在通用层）；窗口起点抽 `_resolve_window_start`（工单增量与评论增量共用）。
  - 配置 `snowPull.commentSync`（enabled 默认 False / includeWorkNotes 默认 False）+ 任务 kwargs commentSync 别名 + docstring 参数行 + 前端卡片两个开关（work_notes 随主开关禁用联动）。
  - 摘要 `commentSync: {queriedTickets/journalCount/created/updated/skipped}` 进任务日志；评论段异常只记 failures 不影响工单数据。
- 测试：`test_ticket_service_now_pull.py` 增至 29 用例（幂等键稳定/来源门控三种/未启用空摘要/无门控工单零外呼/journal 写入参数与 is_internal/查询条件 elementIN 构造/跨轮幂等键不变），相关套件 142 passed；ruff 清零。
- 文档：ticket-sync-automation.md 6.6 补 commentSync 机制表、job_tasks.md 参数与注意、history.md 一句话摘要、设计文档状态改 phase1-phase2-implemented。
- 教训：bash heredoc 追加大段代码到已有文件不可靠（尾部截断+EOF 警告，本次实际"写入成功但缺结尾"），写文件一律用编辑工具；journal 批查用 `element_idIN` 一次覆盖本批工单比逐单查询少 N-1 次外呼，IN 列表键（sys_id）无逗号注入风险。

## [2026-11-25] FEATURE | ServiceNow 工单拉取（snowPull）一期上线

- 背景：对方下发对接文档（dev 实例 `dfiretailgroupdev.service-now.com` + 专用服务账号 `rta_api_service_account`），需要把 SN 工单定时只读拉取入库流转。此前探查确认 Table API 边界支持 Basic 认证（401 + WWW-Authenticate），个人账号 Basic 被拒属账号策略而非实例禁用；完整设计见 `wiki/features/ticket-snow-pull-design.md`。
- 实现（复用 bitablePull 模式，5 场景化）：
  - 新子服务 `modules/ticket/service/sync/ticket_service_now_pull_service.py`：GET-only 护栏（非 GET 抛错）、httpx 同步客户端、`sysparm_display_value=true` 拉显示值、`sysparm_offset` 分页（seen_offsets 防循环 + 单表最大 200 页熔断）、优先级"3 - Moderate"取前导数字映射 P0-P4、默认字段映射内置 + tables[].fieldMappings 覆盖、ticketVender 固定 ServiceNow、模块/描述兜底、快照哈希只吃映射后白名单字段（SN 内部噪声字段剔除）。
  - 幂等三层：ticketNo（=number）权威主键；sys_id 辅助兜底（新 DAO `get_ticket_by_source_record_sync` 走 MySQL JSON_EXTRACT 查 `external_sync.sourceRecordId`）；号查不到但 sys_id 命中走"改号分支"更新原工单 ticket_no + 强告警，绝不新建（兜住 dev/prod 双实例同号不同 sys_id 与 SN 真改号两种场景）。
  - 变更检测：增量查询按 `sys_updated_on` 时间窗（windowMinutes×重叠倍数），⚠️绝不能用 stateNOT IN6,7,8 做日常增量（工单关闭那一跳后会永远拉不到）；快照未变化跳过不递增 revision。
  - 来源冲突：conflictPolicy=skip（默认）——ticketNo 命中的存量单 `sync_state.sync_scene==bitable_pull` 时跳过并记 `snow_conflict_bitable_owner` 审计日志，防止与飞书多维表格拉取（部分数据源自 SN）交叉覆盖；历史工单无 sync_scene 按 sourceSystem 推断。
  - 场景 4→5：automationConfig/translateConfig/aiClassification/aiSyncExtract/groupPush 五个配置段新增 SnowPull 场景键（默认全 False），scene_map 落点四处（automation_service/post_process×2/group_push）+ auto_classification 分支 + group_push 场景推断合法集合；前端场景总表加「ServiceNow拉取」列，useSyncConfig 三处（默认值/回填/保存归一化）+ index.vue 场景常量。
  - 凭证：凭证绑定新业务类型 `ticket_servicenow_pull`（Save/Option 两个 Literal + validate_binding 强制 basic_auth 投影 + basic_auth 凭证类型），拉取时经 `CredentialResolveService.resolve_http_headers_sync` 解析 Authorization 头，账密不落配置明文。
  - 定时任务 `module_task.scheduler_maintenance.pull_service_now_ticket_sync`（docstring 契约模板全量、`_build_service_now_pull_config_override` 平铺/嵌套双写法兼容）+ job_tasks.md 小节。
- 前端：同步配置页"来源与拉取"新增 ServiceNow 拉取卡片（实例地址/凭证绑定/窗口/分页/冲突策略/强制同步/双表开关+查询覆盖+字段映射编辑器，SN 字段下拉 17 项 allow-create）；SFC 编译校验通过。
- 测试：`tests/test_ticket_service_now_pull.py` 20 用例（转换/快照/冲突/改号分支/查询/配置归一化）+ 契约测试，相关套件 109 passed；ruff 本会话文件清零（存量文件历史行不动）。
- 文档：ticket-sync-automation.md 6.6 节、job_tasks.md「ServiceNow 工单拉取」、home.md 导航、updates/history.md 一句话摘要。
- 部署：服务端重启 + Web 重建 dist + 凭证管理创建绑定；⚠️实施前卡点仍是 `rta_api_service_account` 真实密码未到手，上线前需先打通连通性（探测脚本 scripts/test_snow_basic_auth.py 已 gitignore）。
- 教训：①外部同步模型别名双轨——`ticketVender/ticketModle/ticketStatus` 等外部字段不是模型属性，必须走 top_level_alias_map 转成 projectName/moduleName/status 再 model_validate（测试断言用 project_name 抓到了该缺口）；②display_value=true 下引用字段值是显示文本（priority 是"3 - Moderate"不是"3"），按原始值设计映射表会整体失效；③批量给既有配置段加场景键时，default/normalize/bool 强转/前端三处必须一一对应，漏一处保存即丢键；④编辑大文件时 old_string 包含函数签名的替换极易误删函数体（本次误删 pull_feishu_bitable_ticket_sync 签名后及时恢复，教训=对函数定义级别的替换要最小化锚点）。
- 二期预留：评论同步走 `sys_journal_field` 底表 + journal sys_id 幂等键（`source_segment_key=snow:{sys_id}` 复用 ticket_comment 双口径去重），work_notes 默认关；口径已写入设计文档第 10 节。

## [2026-11-24] REFACTOR | docs 更新记录收缩为单文件一句话摘要（方案A）

- 背景：用户确认 `web/public/docs/updates/`（447 个 `YYYY-MM-DD-主题.md` 单条文件 + history.md 汇总）与 wiki/log.md 内容重复；对最终用户而言技术细节（根因分析、⚠️部署动作等）属于噪音，只需要知道功能怎么用与"最近改了什么"。
- 实现（方案A，另两个候选为"整目录删除"与"保留近 N 天"）：删除 447 个单条变更文件；`history.md` 重写为唯一更新记录文件，每条压缩为一句话（主题 + 部署动作 + 用户说明链接），体量 760 行/2.7MB 目录 → 单文件约 640 行；2026-08/07/06 三段月度归并保留改写。压缩采用 node 脚本机械切分（主题句取首冒号前缀 + 异常修补），人工校对双句号/括号不平衡/反引号不成对等瑕疵并逐一修补。
- 关联修改：`unidata_datasource.md` 更新记录 4 处指向已删单条文件的引用清理；`home.md` 更新记录入口文案改为"变更摘要"；AGENTS.md 工作原则与文档规则同步改写（复盘只写 wiki/log.md；唯一更新记录文件 = updates/history.md，禁止新建单条变更文件与任何变更类新目录，命名规范去掉日期前缀文件规则）。
- 死链校验：docs 全库 59 个 md 全量 markdown 链接扫描清零（⚠️ 压缩时曾把用户说明链接的 `../` 前缀误剥导致 196 死链，已统一补回——updates/ 子目录内链接必须带 `../` 指向 docs 根）。
- 部署：纯文档改动，Web 重建 dist 后生效（docs-index 插件自动发现，无需改分类规则）。
- 教训：脚本批量改写文档后必须做结构化异常扫描（括号/引号配对、重复标题、残留引语），机械切分的边界瑕疵比想象多；相对链接前缀与文件所在层级强相关，移动/压缩内容时死链校验要放在最后一步兜底。

## [2026-11-23] IMPROVE | AI 分析并发两层可配置化（派发槽位合并删除）+ 本地仓库解析优先级翻转

- 触发：prod 只读分析确认两个问题。①仓库路径解析优先级为「映射表 localRepoPath > Agent 配置」，导致 Agent 本机配置的 `E:\xj\dmall\code\rta\cpos-df` 被映射表存量 `D:\...` 值压制（当日 42 条任务全走 D 盘，repo_worktrees 下 D__/E__ 两套并存）；②并发两层中服务端线程池 `max_workers=2` 硬编码且 Agent 端无本地并发控制，效率低且不可调。串数据风险复核结论：任务工作区/codex CODEX_HOME/claude CLAUDE_CONFIG_DIR/候选仓快照/审计均任务级隔离，共享点仅 worktree（同仓同分支并发只读安全）。
- 实现（两层并发，默认值全部维持现状，上线后配置页自调；同日用户确认①②语义重叠，派发槽位层合并删除）：
  - 服务端总并发：新键 `ticket.ai.server.maxConcurrentTasks`（默认 2，AI 配置中心「服务端并发数」）；线程池改 16 上限池 + `threading.BoundedSemaphore` 门控，`_run_task` 开头 DB 直查配置、值变化锁内重建信号量，获取/释放全链路日志；CONFIG_DEFS/VO/前端 aiconfig 页同步补字段 `analysisServerMaxConcurrentTasks`。
  - Agent 本机并发：`agent_config.json` 新字段 `ticket_ai_max_concurrent_tasks`（默认 1，校验器兜底 1-10）；`handle_request` 顶层 try 前经 `_wait_local_concurrency_slot` 排队（asyncio.Semaphore 惰性创建、5s 块轮询取消检查、预算=payload timeoutSec，超时返回 `AI_AGENT_BUSY`），尾部 finally 释放防泄漏；agent.js AI 设置弹窗加数字输入。
  - 派发槽位删除：`agent_dispatch_service.py` 收敛为薄封装（直接下发 + result 缓存 + 离线快失败 + 5009 映射），queue/active/lock/request/state 五类 Redis 键读写、`_try_admit_request`、排队超时循环、断连重入队、`cleanup_orphan_active_leases` 及启动钩子全删（全仓库无外部消费方，恢复链路只依赖 result 缓存）；`ticket.ai.agent.maxConcurrentTasks` 配置全链路（常量/种子行/CONFIG_DEFS/VO/前端「Agent 并发数」）删除，实际并发 = 两层最小值。⚠️HandleResponse 未开 populate_by_name，测试构造 `status_code=` 关键字被静默忽略回 200，必须走 handle_response 工厂。
- 优先级翻转：`_resolve_ai_repo_runtime_settings_sync` 段落交换为「① Agent 根目录推导（命中即短路）→ ② 映射 localRepoPath → ③ bare clone」，各级失败语义保持不变（映射路径空分支仍 raise）；日志文案区分来源。
- 测试：`test_ai_repo_root_resolution.py` 新增「配置根目录命中压制映射路径」「根目录未命中落映射路径」2 端到端用例（⚠️ 用例名过长会再触发 worktree `$GIT_DIR too big`，`_short_tmp` 加 name 短前缀参数）；`test_p0_resolve_settings_threaded.py` 4 用例统一 patch 空配置隔离本机。21 passed。
- 文档：`ai_config_center.md`（并发三层表+队列说明）、`client/agent.md`（AI 设置新字段+优先级）、`ticket_ai_analysis.md`（优先级调整）、wiki ticket-domain/automation-flow。
- 教训：跨机器语义的配置（路径）应以执行端（Agent）配置为准，服务端下发值只作兼容存量；线程池不支持在线改 max_workers，"上限池 + 信号量门控"是可配置并发的最小改法。

## [2026-11-19] FIX | App Jenkins 动态参数（BRANCH 分支）恢复下拉选择

- 背景：App「Jenkins构建」触发 QTR 任务时 BRANCH 分支参数一直是文本手输；用户确认 Jenkins Git Parameter/Active Choices 插件已装且 Web 端正常，要求 App 支持下拉。
- dev 代查（绑定3，pymysql 只读取凭证解密 + urllib 直调）：QTR 参数里 BRANCH 是 `org.biouno.unochoice.ChoiceParameter`（Active Choices，非 Git Parameter），api/json 无 choices、插件 fill 端点 404；但新版 Jenkins（2.555.2）把动态参数选项**服务端渲染**进参数化构建表单 `<select>`——表单 HTML 兜底路线本来就能通。
- 根因（两个叠加）：①`_fetch_choices_from_form` 老定位标记 `name="value.{参数名}"` 只适配旧版表单，2.555.2 的参数名在隐藏 input `<input name="name" type="hidden" value="...">` 中、select 统一 `name="value"`，定位失败→选项空→`choicesMissing` 降级文本；②新版对 `GET /job/{job}/build?delay=0sec` 返回 HTTP 405 但**响应体即完整表单**，`request_text` 状态码校验直接抛错，表单根本没被读到（wiki 11-14 摸底"405 稳定复现"的真正含义：表单在 405 体里，当时按错误丢弃了）。
- 修复：`jenkins_job_service.py` 新增 `_extract_select_window_by_hidden_input`（隐藏 input 定位 + 按 `</select>` 收口防同页多参数共用 name="value" 误吞），失败回退老标记；`jenkins_client_service.py` 的 `request_text`/`_raise_for_status` 加 `allow_status` 参数放行 405 读体。App 端零改动（choice 渲染链路原有）。
- 验证：dev QTR 端到端 `get_job_detail` 实测 BRANCH 返回 choice+8 分支；`tests/test_jenkins_form_choices.py` 7 passed（两代表单/跨参数污染/无收口降级/405 放行）；ruff 过。
- 部署：仅服务端重启。
- 教训：摸底结论要区分"接口报错"与"错误响应体仍可用"——405 带完整表单体是新版 Jenkins 的常态而非不可复现的偶发；表单结构是 Jenkins 版本强相关资产，HTML 解析必须双代兼容。

## [2026-11-18] FIX | 大数据查询编辑器分隔条拖动方向反了

- 触发：用户反馈分隔条「向下拉查询区域变小、向上拉变大」，与鼠标反向移动很怪。
- 根因：`web/src/views/unidata/index.vue` `startEditorResize` 位移写成 `startY - clientY`（向上为正），与「拖动分隔条跟随鼠标」的通用约定相反；编辑器高度 = 起始高度 + 位移，故向下拖反而压缩编辑器。
- 实现：改为 `clientY - startY`（向下为正，编辑器变高、结果区压缩），1:1 跟随鼠标；拖动期间置 `document.body.style.userSelect='none'`、松手恢复，避免快速拖动误选文本。上下限（120px ~ 卡片 body 高度-170px）与 localStorage 记忆保持原样。
- 全库同类实现盘点：工单日志查看器分栏（按指针绝对位置算 `--split-ratio`，且已锁 userSelect/cursor）、日志命中表列宽手柄（`startWidth + deltaX`）、HRM 共享 Ace 编辑器高度（`startHeight + diff`）、HRM split-window（`leftStartWidth + deltaX`）、JSON 工具原生 `el-splitter` 方向均正确——方向反了仅此一处。遗留观察：HRM 共享 Ace 编辑器 mouseleave 定时器会继续 ±5px 自动改高、正常拖动无上下限，未在本次改动范围。
- 验证：`npm run build:prod` 通过；GitNexus impact `startEditorResize` 风险 LOW、仅模板一处调用。
- 文档：`web/public/docs/unidata_query.md` 分隔条说明补方向；更新记录 `updates/2026-11-18-unidata-split-bar-direction.md`。

## [2026-11-18] FIX | 相似工单归因按钮未隐藏（投影白名单丢失issueId）

- 背景：用户报 prod INC00001846424 与相似工单 INC00001939452/INC00001857539 已同属一问题但"归入同一问题"按钮仍显示。
- prod 数据验证（pymysql 只读）：三工单 issue_id 全=2041758864608256（ISS202608212041758864604160 广告信息记录导致数据库锁竞争），del_flag=0，数据正确——问题不在数据。
- 根因：`TicketReadService._project_similar_item` 投影白名单无 issue_id——相似服务层返回完整实体（含 issueId），但这层摘要投影把它截断，前端 isSameIssue 拿到的 item.issueId 恒 undefined → 判定恒 false → 按钮恒显。11-17 实现时只验证到相似服务层，漏查了 read 层投影（AI payload 瘦身加的白名单）。
- 修复：TicketSimilarItemModel 加 issue_id 字段（str|None）+ _project_similar_item 白名单补 issue_id（_stringify_id 字符串化防雪花精度丢失）。
- 验证：ruff 过；test_ticket_read_service+test_ticket_similarity_cache 11 passed；冒烟 model_dump(by_alias=True) 输出 issueId='2041758864608256'。
- 注意：相似结果有进程内缓存（TicketSimilarResultCacheService，ready/disabled 才写），重启服务端即清；纯后端修复，部署只需服务端重启。
- 教训：跨层字段链路验证必须打通到"响应模型"——投影白名单是字段静默截断的高发点（防膨胀白名单与业务新字段需求天然冲突）。

## [2026-11-18] TWEAK | 大数据查询弹窗高度按视口自适应

- 触发：用户反馈新作弹窗（行详情等）高度都偏低。根因不是 EP 默认——内容区写死像素（表格 max-height 380/420、SQL 区 260px、编辑器 200px）+ EP 弹窗默认 top 15vh，高分屏留白明显。
- 实现：表格类 max-height 改 56~62vh（el-table 的 max-height 支持 CSS 字符串，parseHeight 原样透传）、任务详情 SQL 区 44vh、常用 SQL 编辑器 200→300px；六个弹窗 top 统一 7~8vh。小屏折算后与原像素相当，大屏自动变高。
- 验证：`npm run build:prod` 通过；更新记录 `2026-11-18-unidata-dialog-heights.md`（history 已加）。涉及 QueryResultTable/BatchExportDialog/SqlSnippetDialog/QueryHistoryDialog 四个组件，纯样式。
- 追加（同日，用户追问"是否都是定死尺寸"后全量盘点）：剩余固定值自适应——行详情宽 min(680px,92vw)、数据源表单宽 min(640px,92vw)、表结构表格 56vh、常用SQL编辑器 34vh、批量导出编辑器 24vh（SqlAceEditor 的 height 直接进 calc 表达式，vh 字符串可用）。保留：表格"固定窄列+min-width 弹性列"（el-table 响应式模式本身）、列设置弹层 240px 滚动区。页面主体（编辑器/结果区分栏、结果表高度 ResizeObserver 实测）此前即为响应式。

## [2026-11-18] TWEAK | 执行历史与常用 SQL 拆为直出按钮

- 触发：用户反馈两高频入口藏在「查询记录 ▾」下拉里不好发现，要求挪到外面。
- 实现：编辑器操作行删除「查询记录 ▾」下拉与 `onRecordCommand`，改「执行历史」「常用 SQL」两个独立按钮（el-tooltip 带用途说明，直接置 historyDialogVisible/snippetDialogVisible）；操作行最终：执行查询 · 清空 · 执行历史 · 常用 SQL · 大批量导出 ▾。功能与数据零变化。
- 验证：`npm run build:prod` 通过；文档 unidata_query.md 三处入口描述同步 + 更新记录 `2026-11-18-unidata-history-snippet-buttons.md`（history 已加）。

## [2026-11-18] FEATURE | 大批量导出入口移出结果区 + 查询结果单行详情

- 触发：用户指出①「导出任务…」挂在结果区导出下拉，不查询就没有入口，但任务创建/查看与查询结果无关；②要求结果表格加单行详情。
- 实现：①入口迁移——结果区「导出 ▾」只留已加载结果 Excel/CSV；编辑器操作行新增常驻「大批量导出 ▾」（发起=网关家族数据源+当前标签有 SQL；我的导出任务=不校验数据源类型，任务按人展示与当前数据源无关），`onResultExport` 瘦身为仅 xlsx/csv，新 `onBatchExportCommand`。②单行详情——QueryResultTable 每行固定右侧「详情」列（width 70，fixed=right 宽表滚动仍可见），弹窗按完整列逐字段展示（name/type/value，value 用 formatCell 展示格式、pre-wrap 换行、不受列设置影响），单字段复制=展示文本、复制整行=表头+数据两行 TSV；与 App 端点行看详情能力对齐。
- 顺带修正用户说明两处遗留过时：功能说明开头与执行节点小节仍写"执行节点不支持大批量导出"（11-13 已支持），统一为支持口径。
- GitNexus：QueryResultTable.vue 上游仅 index.vue，LOW（索引落后 71 提交为 rebase 带入的上游提交，该文件上游无改动）。
- 验证：`npm run build:prod` 通过。文档：unidata_query.md（操作分组/结果表格/大批量导出入口/使用步骤6/第10行修正）+ 更新记录 `2026-11-18-unidata-export-entry-and-row-detail.md`（history 已加）+ 设计说明（unidata-result-export.md、unidata-batch-export.md 追加章节）。
- 遗留：未实机回归（新入口、行详情弹窗、宽表固定列）。

## [2026-11-18] FEATURE | 大数据查询结果区与编辑器标签页绑定

- 触发：用户指出多标签只绑了编辑区，结果区也应跟随标签——切回标签要看该标签自己的查询结果。
- 实现：`tabResultStates` Map（key=标签 id，value={result,error,rawVisible}）内存持有各标签结果；`queryResult/queryError/errorRawVisible` 改可写 computed 代理当前标签（getter 纯读、setter 懒建），模板/导出/错误面板零改动。runQuery 发请求前捕获 requestTabId，then/catch 写发起标签的 state——执行中切标签不串页；markError 仅发起标签仍激活时执行；queryError setter 保留"错误变化自动收起堆栈"原行为；关标签 delete 释放。结果不落盘（1 万行体量超草稿量级），刷新清空、草稿仍恢复。
- 验证：`npm run build:prod` 通过。文档：unidata_query.md 多标签 bullet 补结果绑定 + 更新记录 `2026-11-18-unidata-editor-tabs-result-binding.md`（history 已加）+ 设计说明追加章节。
- 遗留：queryLoading 仍全局（同时只跑一个查询，可接受）；未实机回归切标签结果恢复/执行中切页场景。

## [2026-11-18] FEATURE | 大数据查询编辑器多标签页

- 触发：用户红框指编辑器上方空白区，要求 SQL 编辑器支持多 tab 并行编辑。
- 实现：单 Ace 实例 + 标签状态层（editorTabs=[{id,name,sql}]），`sqlText` 由 ref 改**可写 computed 代理当前标签**——既有读写点（v-model/格式化/清空/回填/导出默认 SQL/执行兜底）零改动。操作：+ 新建（SQL N 跳同名）、× 关闭（非空 confirm、末标签 closable=false、代码兜底重置）、双击重命名（prompt，≤32 截断）。持久化：`unidata.editorTabs` 存 {tabs,activeId}，deep watch 500ms 防抖写 localStorage，配额满仅告警不阻断；loadEditorTabs 校验结构非法回退单默认标签（等同草稿保留，对齐 App 端能力）。变量值仍全局记忆跨标签共用；切换标签 clearErrorMarkers。
- 分层判断：编辑器标签是查询页自身交互、无跨页复用，状态编排留在 index.vue，不新增组件/服务。
- GitNexus：index.vue 图内 UNKNOWN（路由动态加载组件，无静态调用边）——已按 riskNote 用文本检索确认唯一入口是菜单 component `unidata/index`；改动仅页面内部状态与模板。
- 验证：`npm run build:prod` 通过（首跑命中已知偶发 worker 崩溃 PostQueuedCompletionStatus，重跑 exit 0，与 10-29 wiki 记录同款现象）。
- 文档：用户说明 unidata_query.md 新增「编辑器多标签」bullet + FAQ 草稿恢复条目；更新记录 `2026-11-18-unidata-sql-editor-tabs.md`（history.md 已加条目）；设计说明 `wiki/features/unidata-sql-editor-tabs.md`（新建）。
- 遗留：未实机回归（多标签切换/关闭确认/刷新恢复/存储配额满）；标签持久化含完整 SQL 文本，若用户单机敏感语句多可后续加"清除草稿"入口。
- 追加（同日）：重命名 dblclick 从标签文字 span 改为标签栏容器事件委托（经 `.el-tabs__item` 的 DOM id `tab-{name}` 反查标签，EP tab-nav 源码已核实）——用户反馈双击标签内边距空白无反应，现双击标签任意区域均可改名；改名随草稿持久化。

## [2026-11-18] FEATURE | 大批量导出任务列表新增复制 SQL；修正执行节点导出过时文档

- 触发：用户要求「我的任务」像查询历史一样加「复制 SQL」（剪贴板），并确认下载文件名使用自定义任务名。
- 实现：操作列加「复制 SQL」（`copyRowSql`，clipboard，展示任务实际执行的最终 SQL）；原「复制」更名「复制任务」避免与剪贴板复制混淆；下载名兜底也优先用 `row.taskName`。下载文件名用自定义名称为 11-17 已实现能力（`downloadFilename` 下发 + `get_download` 同源构造），用户截图为旧版前端——文档 FAQ 写明生效条件（前后端同时升级 + Ctrl+F5；升级前旧任务无名称回退默认前缀属预期）。
- 顺带修正过时文档：`is_gateway_request_type` 含 unidata_grid、runner 有 `_AgentQueryExecutor`，执行节点大批量导出早已支持——更新 unidata_query.md 两处 FAQ、unidata_datasource.md 类型关系与能力差异表、DataSourceFormDialog.vue 表单提示（均为二期上线前遗留的"不支持"表述）。
- GitNexus：BatchExportDialog.vue 上游仅 index.vue，LOW。
- 验证：`npm run build:prod` 通过；更新记录 `2026-11-18-unidata-batch-export-copy-sql.md`（history.md 已加条目），设计说明同步。

## [2026-11-18] TWEAK | 大数据查询页弹窗宽度改百分比

- 触发：用户反馈常用 SQL 等弹窗在大屏上偏小、SQL 列截断展示不全。
- 实现：6 个 el-dialog 固定像素宽统一改百分比（随屏幕放大，弹性 min-width 列自动伸展）：常用 SQL 列表 72%、表单 58%、大批量导出 75%、任务详情 60%、查询历史 72%、表结构 55%。数据源表单弹窗（配置页，640px 字段表单）无截断问题不动。
- 验证：`npm run build:prod` 通过；更新记录 `2026-11-18-unidata-dialog-widths.md`（history.md 已加条目）。纯样式改动，交互与数据零变化。

## [2026-11-18] FEATURE | 常用 SQL 表单支持 SQL 语法编辑器与变量模板

- 触发：用户看「常用 SQL」新增/编辑弹窗（纯 textarea），要求与批量导出弹窗同口径——支持 `${变量}` 与 SQL 语法。
- 实现：`SqlSnippetDialog.vue` 内层表单 SQL 输入复用 `SqlAceEditor.vue`（语法高亮、20000 截断、格式化、Ctrl+Enter=保存；`showSave=false`），格式化方言经 `formatLanguage` prop 从 index.vue 传入（跟随当前数据源 spark/mysql/oracle）。变量：`extractSqlVariables` 在表单下方提示识别到的变量名；保存前 `validateSqlTemplate` 拦空占位符 `${}`；**片段原样存模板**（后端 sql_text 本就存原文，零改动），「使用」写回主编辑器后由既有变量面板填值执行。保存不强制只读/语法校验（执行时兜底），与片段跨环境模板定位一致。
- GitNexus：`SqlSnippetDialog.vue` 上游仅 index.vue，风险 LOW。
- 验证：`npm run build:prod` 通过；文档：`unidata_query.md`「常用 SQL 说明」补编辑器/变量两条，更新记录 `2026-11-18-unidata-sql-snippet-editor-variables.md`（history.md 已加条目），设计说明 `wiki/features/unidata-sql-snippets.md` 追加口径。
- 遗留：Ace 在 el-dialog 内首次打开时初始化（懒渲染），建议实机确认弹窗内编辑器渲染与滚动无异常。

## [2026-11-18] FEATURE | 大数据批量导出「我的任务」新增查看与复制

- 触发：用户看批量导出「我的任务」列表——SQL 列只显示省略号看不清全文，且想按某个历史任务快速再导一次。
- 实现：操作列加「查看」（任务详情弹窗：完整 SQL + 状态/进度/时间/下载文件名/失败原因，SQL 可复制到剪贴板，底部「复制到发起导出」）与「复制」（把任务 SQL 与目标行数填入「发起导出」页签、任务名重生成时间戳默认名，改完即创建新任务）。详情弹窗打开期间轮询按 taskId 重取最新行，避免旧快照。纯前端（BatchExportDialog.vue），后端契约零变化——详情所需字段 `taskName/targetRows/finishTime/errorMessage/downloadFilename` 上一轮已返回。
- 语义口径：任务存的是变量替换后的最终 SQL，查看/复制/回填拿到的都是实际执行语句（文档已写明）。
- GitNexus：`BatchExportDialog.vue` 上游仅 index.vue 引用，风险 LOW。
- 验证：`npm run build:prod` 通过（仅存量警告）。文档：`unidata_query.md` 大批量导出节新增「我的任务操作」小节；更新记录 `2026-11-18-unidata-batch-export-task-view-copy.md`（history.md 已加条目）；设计说明 `wiki/features/unidata-batch-export.md` 追加章节。
- 遗留：未做浏览器实机手测（需登录态与网关环境），建议部署后走一遍 查看→复制→改行数→创建。

## [2026-11-17] REFACTOR | 问题实例列表操作入口重构+绑定表单组件化+严重等级显示修复

- 背景：用户指出①列表"详情"与"绑定工单"打开同一个抽屉=同一功能；②绑定表单应抽公共组件避免双份维护；③详情抽屉严重等级直显 code；④操作列按钮换行。
- 组件化：新建 `detail-shared/TicketIssueBindForm.vue`——绑定已有工单表单（多选搜索 excludeIssueId + 批量绑定提交 + 成功/失败反馈）整体抽离，props: issueId/projectId/moduleId，emit success；抽屉 Tab1 与列表新弹窗两处共用。
- 入口分离：列表"绑定工单"按钮改 openIssueBindTickets——独立 el-dialog（含问题编号标题上下文）直出绑定表单，权限从 ticket:issue:query 收紧为 ticket:issue:bind（原按钮无绑定权限也可见）；成功后关弹窗刷新列表；"详情"按钮保留抽屉。
- 修复：详情抽屉严重等级 formatIssueSeverity 转名称（severityOptions，未命中回退原值，与列表页同口径）；操作列 270→310。
- 清理：抽屉删除内联 bindForm/ticketOptions/searchBindTickets/handleBindTicket/formatTicketOption/createDefaultBindForm，imports 收敛（batchBindTicketIssues/searchTicketIssueTicketOptions 移入公共组件）。
- 验证：vite build 51s 过。
- 部署：仅 Web 重建 dist。

## [2026-11-17] REFACTOR | 问题实例详情抽屉布局改双Tab结构

- 背景：用户提议详情抽屉纵向四卡片平铺（绑定列表/绑定表单/补充关系表单/关系列表）不合理，改为顶部基础信息+双tab。
- 实现（纯前端 TicketIssueDetailDrawer.vue）：el-tabs v-model=activeTab（tickets 默认/relations）；tab1=绑定已有工单表单在上+绑定工单列表在下；tab2=补充关系维护表单在上+关系列表在下；handleClosed 重置 activeTab 回 tickets；删除 scrollToBindForm/bindFormCardRef/"快速绑定"按钮（绑定表单已固定在首tab顶部，滚动按钮失去意义）；样式删 panel-header、issue-panel 加 :first-child margin-top:0 适配 tab 内首卡片。
- 验证：vite build 57s 过。
- 部署：仅 Web 重建 dist。

## [2026-11-17] FIX+FEATURE | 问题实例绑定工单排除已绑定+多选批量绑定+补充关系来源标识

- 背景：用户反馈①绑定工单搜索结果带出已在当前问题中的工单；②搜索列表不支持多选；③疑问"归为同一问题"后为何出现在补充关系列表（澄清：upsert_similarity_relation 故意留 similar 关系作归因复盘痕迹，source=manual/confirmed=true/置信度=相似度分；全库仅两处写关系——人工 create_relation + 归因留痕，同步/AI 不写；相似度命中不入库只在相似面板实时展示）。
- 后端：search_tickets_for_issue 加 exclude_issue_id 参数（`or_(issue_id.is_(None), issue_id != exclude)` 过滤）；TicketIssueTicketOptionQueryModel 加 excludeIssueId 字段；service 透传。ruff 过、15 用例过。
- 前端：抽屉绑定弹窗下拉改 multiple+collapse-tags（bindForm.ticketNo→ticketNos 数组）；searchBindTickets 传 excludeIssueId；handleBindTicket 单/多选统一走 batchBindTicketIssues（原 bindTicketIssueByNo 不再被该组件引用），按 successCount/failedCount+validationErrors 反馈；补充关系列表来源列加 formatRelationSource 判定——manual+similar+confirmed 组合显示灰色"归因留痕"标签（该组合是归因动作的确定签名，人工维护 similar 默认 confirmed=false 可区分）。
- 注意：batchBind 结果键为 validationErrors/conflicts/projectConflicts 合并展示首条原因。
- 验证：pytest 15 passed；ruff All checks passed；vite build 55s 过。
- 部署：服务端重启 + Web 重建 dist。

## [2026-11-17] FIX | 问题实例编辑弹窗负责人回显数字

- 背景：用户反馈问题实例编辑弹窗的负责人显示数字而非人员名称。
- 根因：下拉选项接口 `/ticket/users/options`（get_user_options）默认 limit=20 按 user_id 升序，存量实例的 ownerId 不在前 20 人时 el-select 匹配不到选项回显原始数字 ID。
- 修复（纯前端 issue/index.vue）：loadOwnerOptions 传 limit:100（接口上限 100）；新增 ensureOwnerOptionVisible——buildFormFromIssue 回显时当前 ownerId 不在已加载选项中则用存量 owner_name 补一条兜底选项（label 用存储名称），保证显示名称而非数字。
- 验证：vite build 通过。

## [2026-11-17] FEATURE | 问题实例删除功能（软删除+自动解绑归因+独立权限）

- 背景：归因规则重构后用户追加需求——建错的问题实例需要可删除；要求确认弹窗提示 + 权限控制。
- 后端：perms.py 新增 `ticket.issue.delete`（工单列表功能项 order=25，服务重启自动同步菜单）；TicketIssueService.delete_issue——软删除（del_flag='2'，get_issue_by_id 按 del_flag='0' 过滤天然隐藏）+ 事务内遍历 list_tickets_by_issue_id 逐张清空主归因（update_ticket_issue + 内存实体同步置空）并写 ISSUE_ATTRIBUTED 事件（action=unbind_by_issue_delete，含 issue_no 快照）；控制器 DELETE /ticket/issues/{issue_id:int}（CheckUserInterfaceAuth + log_decorator business_type=3，与 relation 删除同模板）。
- 前端：ticket.js deleteTicketIssue；issue/index.vue 操作列加红色删除按钮（width 220→270）+ handleDelete（$modal.confirm 文案含编号/标题/已绑定工单数影响说明/不可恢复提醒，v-hasPermi 控制）。
- 测试：test_delete_issue_soft_deletes_and_unbinds_tickets（双工单绑定后删除，断言归因清空+get_issue_by_id 查不到）、test_delete_issue_without_binding_succeeds（空实例直接删）；⚠️坑：测试文件用 TicketIssueDao 忘导入 NameError，已补。15 passed。
- 部署：服务端重启（权限码注册）+ Web 重建 dist + 角色管理分配权限；无迁移。

## [2026-11-17] FIX+FEATURE | 问题实例归因规则重构（当前工单优先、禁自动建实例）+ 根因分类显示修复

- 背景：用户反馈三问题——①问题实例管理编辑弹窗根因分类下拉无数据；②列表"根因分类"列直显编码；③详情页相似工单点"归入同一问题"会自动新建实例，且重复操作产生多个实例。
- 根因一（前端缺陷）：`ticket/issue/index.vue` 模板引用 `rootCauseTypeOptions` 但脚本从未定义/加载（该页只加载了 problemPatterns），下拉恒空、列表直显 `rootCauseType` 原值；`severity` 列同样直显编码。
- 根因二（后端语义）：`TicketIssueService.bind_from_similar` 以相似工单为中心——相似工单无 issue 时 `create_issue_from_ticket` 自动建实例（标题=工单标题的空壳），且不看当前工单已有归属直接改绑。
- 后端改动：`bind_from_similar` 重写为当前工单优先三分支——当前工单已绑→相似工单归入当前实例；当前未绑相似已绑→当前复用相似实例；双方均未绑→返回 `is_success=False + result.needCreate=True` 不自动创建。删除无调用方的 `create_issue_from_ticket`。测试：`test_bind_from_similar_uses_current_ticket_issue_first`（当前优先）、`test_bind_from_similar_without_issue_returns_need_create`（禁自动建）替换原自动建实例用例，13 passed。
- 前端改动（TicketDetailOverviewTab）：`bindSimilarIssue` 重构——同实例（本地比较 `issueId`，候选为完整工单实体序列化含该字段）提示后返回；双方未绑直接弹新建弹窗（不走必败请求，request.js 拦截器失败时丢弃 data 载荷故 needCreate 不可靠，后端"均未关联"错误文案作数据陈旧兜底再弹）；新建弹窗预填当前工单信息（与 TicketDetailWithList `buildIssueCreateBindForm` 字段一致），提交= `createAndBindTicketIssue` 建实例绑当前工单 → 再调 `bind-from-similar` 复用同实例绑相似工单。TicketSimilarPanel 新增 `sameIssueCheck` Function prop，同实例候选项隐藏按钮（零新增接口零性能成本）。
- 前端改动（issue/index.vue）：`rootCauseTypeOptions` 随 `loadProblemPatternOptions` 同接口（getTicketStatClassificationOptions）一并加载；列表根因分类/严重等级列加 formatter 转名称（未命中回退原值兼容历史数据）。
- 决策：不引入 useOptions hook（该页已有本地选项加载体系，避免双份加载冲突）；独立详情页 `allow-bind-issue=false` 本就只读不受影响。
- 验证：pytest 13 passed；ruff 过；vite build 过；模板 vue compiler 校验通过（node 直调 compileTemplate 缺 id 报错属工具误报，vite build 为准）。
- 部署：服务端重启 + Web 重建 dist；无迁移、无 Agent/客户端重打包。文档已同步：ticket_detail.md 问题实例关联章节、ticket/ticket-issue.md、updates/2026-11-17-问题实例归因规则重构与根因分类显示修复.md。

## [2026-11-13] FEATURE | App 用例执行体验改造 + Web 报告时长格式化（六个需求一次落地）

- 用户需求：①执行结果页请求 body 与 json 拆同级 tab；②日志显示全部而非只显示异常；③报告列表时长改时分秒（Web 报告列表同步）；④执行中报告可点击进入明细、3 秒自动刷新提示只在执行中数据上显示；⑤App 用例列表可查看用例详情；⑥套件点击打开套件内容列表。
- 实现：①`run-detail.vue` 请求区四页签（Query参数/请求头/请求体JSON/请求体Data 同级拆分）；②`normalizeStepLogs` 新增 `full` 字段（before→after→error 顺序拼接）；③新增 `utils/format.js` `formatDurationHms`（非零段拼接/零值省略/不足1秒一位小数），App 两处引用、Web `report/index.vue` 内同口径实现；④`goReport` 删执行中拦截，刷新提示改逐行 `v-if="status===9"`；⑤新增 `pages/case/detail.vue`（概要+用例配置卡+步骤卡片四页签，`normalizeCaseStep`/`normalizeCaseConfig`/`normalizeKeyValueList` 双形态兼容 dict2list 列表与对象），路由 `ROUTE_CASE_DETAIL`、API `getCaseDetail`（`GET /hrm/case/{id}` 既有接口）；⑥套件内容弹层（`GET /qtr/suite/detailList` 既有接口，dataType 1项目/2模块/3用例，用例条目下钻详情，分页触底加载）。
- 关键点：用例详情接口的 `TRequest.params/headers` 为 `dict2list` 列表形态 `[{key,value,type,enable}]`，与执行历史的 `{k:v}` 对象形态不同——`normalizeKeyValueList` 统一归一，避免详情页键值显示不出来。
- 验证：App H5 build 通过（pako 的 #ifdef 警告为依赖自带注释，非本次引入）；web build:prod 通过。后端零改动。
- 部署：App 重打包 + Web 重建 dist。文档：`web/public/docs/mobile_app.md`（用例执行章节）+ `updates/2026-11-13-app-case-experience-rework.md`。

## [2026-11-17] FEATURE | 大数据批量导出支持自定义名称与 SQL 变量

- 触发：批量导出窗口需要自定义导出名称，并希望 SQL 编辑体验包含变量填写和 SQL 语法支持。
- 实现：任务表新增 `task_name`，创建页默认生成时间戳名称，可自定义并在「我的任务」展示；服务端与任务列表共用安全 ZIP 文件名构造。存量 MySQL/SQLite 表由 `get_db.py` 启动迁移补列，旧任务回退显示「大数据导出」。
- SQL：批量导出弹窗复用 Ace SQL 编辑器（语法高亮、Spark 格式化），通过 `showSave=false` 隐藏常用片段保存动作；复用 `unidataSqlVariables.js` 识别 `${变量名}`、预填查询页 localStorage 值，创建前校验并替换后提交最终 SQL。后端仍只接收普通 SQL，既有只读与 Spark 语法检查不变。
- 文档：更新 `web/public/docs/unidata_query.md`，新增 `web/public/docs/updates/2026-11-17-unidata-batch-export-name-and-variables.md` 与 history 条目，新增本文件对应功能说明 `wiki/features/unidata-batch-export.md`。全库检查 434 篇 Markdown 的相对链接时顺手修正两处既有的 `server/docs/ticket_read_api.md` 链接层级错误，复查后无死链。
- 验证：后端导出服务/执行器/迁移测试 19 passed；`npm run build:prod` 通过。Ruff 对本次 Python 文件检查仅报既有 `server/config/get_db.py:1260` 行长度 137（本次未改该行）；`uv` 不在 PATH，改用 `server/.venv/Scripts/python.exe` 执行测试。
- GitNexus：索引原落后 157 个提交，先成功刷新。`UnidataBatchExportService.create_task/get_download` 风险 LOW；ORM 与请求/响应模型因共享 VO 文件返回 MEDIUM（lower-bound），直接影响集中在 Unidata 控制器/服务；数据库迁移钩子为 LOW 并经过 lifespan。批量导出关键词流程查询因 FTS 扩展无法加载未返回流程，已用 `context` 和精确调用图核验创建/下载/启动调用。

## [2026-11-07] FIX | client_new 脚本管理编辑器增强：选择文件修复 + 新建模板落盘 + 内容编辑

- 用户反馈三个问题：①「选择文件」无响应——过滤器串 `"Python 脚本 (*.py)|*.py"` 第二段缺括号，`_parse_file_types` 按 | 拆分后 pywebview 校验抛错（本地 Mock 编辑器注释里踩过的同款坑），改为单段；②新增脚本要能选已有/新建；③新增脚本需落盘、已有脚本支持再编辑。
- 实现：①编辑器新增「从已登记脚本选择」下拉（复制路径与备注，引用同一文件）；②「新建脚本」= choose_dir 选目录 + 文件名 → 后端 `mitm.save_script_file`（UTF-8、.py 后缀校验、新建拒绝覆盖已存在文件）写入内置模板（SCRIPT_TEMPLATE：慢请求日志+条件加头示例）后回填路径；③「编辑内容」= `mitm.read_script_file` 读取回填 textarea + 「保存内容」写回（overwrite=true），保存后 ScriptLoader 自动重载。
- 验证：node --check + esbuild 双门槛通过；read/save_script_file 为薄 IO 封装（MitmApi 构造依赖运行环境，未加单测），交互链路待实机验证。
- 遗留：choose_file 取消时 pywebview 返回空元组 → ok:false，编辑器内已静默处理（窗口不可用时会 toast 提示）。

## [2026-11-07] FEATURE | client_new 自定义脚本列表管理 + 直通连接可见性（tcp_hosts）

- 背景：①盘点确认 script_path 是死配置（声明/重启表/UI 齐全但 helper 零消费）；②用户要求直通连接"记录到列表"——ignore_hosts 机制上无流量对象不可行，评估后采用 tcp_hosts（同走 TCPLayer，ignore=True 不建 flow 纯 SendData；tcp 路径每块构造 TCPMessage+flow.messages.append+hook 派发，测试平台吞吐下开销无感，真正风险是 messages 无限累积→沿用 ws 监控的上限清理模式）。
- 实现：①ScriptEntryModel（id/path/remark/enabled）列表 + helper scripts 选项（仅启用条目、空路径跳过）经 _runtime_options_updates 热加载/卸载（ScriptLoader 默认集内），UI 按本地 Mock 弹窗模式做列表管理（路径+选择文件/备注/启停，工作副本统一提交）；移除 script_path 字段与重启敏感登记；②passthrough_tcp_visible 开关：开启时 _runtime_options_updates 把直通正则从 ignore_hosts 切到 tcp_hosts（互斥，避免同一连接双重处理，_build_master 同口径修正），新增 TcpMonitor addon（tcp_start 建 TCP 占位行：method=TCP/host/端口，tcp_message 累加字节+上限 500 清理，tcp_end 收尾；过滤 host 规则命中不记录；可见性关闭时空转）；FlowItem 加 is_tcp，UI「TCP」芯片。
- 语义边界（文档已写明）：TCP 占位行仅连接级信息（域名/端口/透传字节数），数据仍密文——不解密不可 Mock 不变；tcp_start 占位行不受 Mock 开关/包含排除控制（内核层），受流量过滤 host 规则约束。
- 验证：新增 test_scripts_and_tcp_monitor.py 9 用例（scripts 启停过滤/空路径跳过/tcp 可见性互斥切换/占位行/字节累计+上限清理/关闭空转/过滤 host 跳过）；esbuild 门槛通过；全量 323 过 / 12 失败为合并前基线。
- 文档：用户说明基础配置表"自定义脚本"行重写 + 直通节补可见性开关说明；更新记录 2026-11-07-mitm-scripts-list-tcp-visibility.md（history.md 已加条目）。
- 遗留：脚本错误经 mitmproxy ScriptLoader 隔离（日志可见），UI 暂无脚本级错误状态展示——需要时再加。

## [2026-11-07] FEATURE | client_new 过滤流量记录开关 + 设置分组顺序修正

- 用户两点反馈：①"allow 优先于直通"应把白名单配置放前面；②直通/白名单/流量过滤增加"是否记录到列表"开关。
- 实现：①设置弹窗分组顺序按 TLS 层判定顺序调整为「拦截白名单 → 直通域名」，链路表行 0 合并表述；②新增 flow_filter_record（默认关）：mock_handle 的 request/response 钩子按开关分流——关=完全静音（旧行为），开=过滤命中流量仍建 FlowItem（item.flow_filtered 标记 + 「滤」徽标）并更新响应展示，但断点/延迟/Mock 全部跳过（filtered 检查前置于各环节）。FlowItem 新增 flow_filtered 字段随 asdict 透传。
- 能力边界（写进提示与文档）：直通/白名单外连接在 TLS 握手前被内核直通，无流量对象（addon 无事件），"记录"与"不解密"机制互斥、无法开关改变——若需"看到直通连接存在"，可评估 tcp_hosts 方案（TLS 透传但产生 TCP 流量对象），单独立项。
- 验证：新增 test_flow_filter_record.py 4 用例（静音/记录+响应更新/跳过断点与 Mock/未命中不受影响，tflow + RuntimeConfig 注入）；esbuild 语法门槛通过；全量 314 过 / 12 失败为合并前基线。
- 文档：用户说明过滤节补记录开关行与直通/白名单"不产生流量记录"边界说明、链路总览 ② 更新；更新记录 2026-11-07-mitm-filter-record-switch.md（history.md 已加条目）。

## [2026-11-07] FIX | client_new mitm.js 语法错误导致前端启动失败与"WebView2 缺失"误报

- 现象（用户实锤）：仓库 `python main.py` 启动后弹"WebView2 缺失"提示， morning 前一直正常；agent 日志显示真实根因是 `Uncaught SyntaxError: missing ) after argument list @ mitm.js:1621`，随后 boot_watchdog 8 秒看门狗把"模块加载失败"误判为"疑似 IE 内核降级"——render_env 日志明确 WebView2 156 / edgechromium 正常，提示为**误报**。
- 根因：直通白名单功能（9289eb47）的设置弹窗提示文案里，`可实现"白名单内再排除"` 用了 ASCII 双引号嵌在 JS 双引号字符串内，字符串被截断。上午正常是因为该提交在上午运行之后才落库。
- 验证盲区复盘（重要教训）：`node --check`（Script/CommonJS 模式，V8 12.4）对坏文件**假阴性通过**，而浏览器按 **ES Module** 加载（WebView2 156 / esbuild 同口径）精确报 1621:320 `Expected ")"`——两种解析模式/版本对这行的判定存在分歧。**JS 语法校验门槛从 node --check 升级为 esbuild**（web/node_modules/.bin/esbuild --minify，与浏览器同为严格 Module 口径）；单行抽取法（sed -n Np → node --check）可作为快速定位手段。
- 修复：内层引号改为全角「白名单内再排除」；esbuild + node 双解析器验证通过；确认为唯一语法错误（esbuild 全文件无第二处）。
- 误报链改进备忘：boot_watchdog 的降级猜测文案可考虑在 js_error 为 SyntaxError 时不注入"WebView2 缺失"话术（本次未改，避免扩大改动面）。

## [2026-11-07] FEATURE | client_new mitmproxy 拦截白名单 / 上游客户端证书 / 上游校验 CA / 本地目录映射

- 背景：mitmproxy 自带能力盘点第二批四项，均为选项级接入（addon/消费方在默认集），无需自研。
- 源码核实：①allow_hosts 与 ignore_hosts 同在 next_layer 判定，**allow 优先**（不在白名单直接 ignore，再查 ignore_hosts）——可组合"白名单内再排除"；②client_certs 在 tlsconfig 每次上游握手读取（单文件或 `<SNI>.pem` 目录匹配），可热更新；③ssl_verify_upstream_trusted_ca 与 ssl_insecure 互斥语义（insecure=true 时 verify 关闭）；④map_local 在 request 钩子短路（flow.response 直接构造，不上游），目录映射按正则捕获后缀→本地文件（index.html 回退/URL 解码/safe_join 防穿越），Content-Type 走 mimetypes，配置时 strict resolve 校验路径存在。
- 实现：配置 intercept_allow_enabled/intercept_allow_domains（复用 build_ignore_hosts 转换器）、client_certs_path、upstream_verify_ca_path（空→None，Optional[str] 关闭语义）、map_local_rules（_parse_modify_rules 同款按行解析）；抽取 `_runtime_options_updates` 统一十项运行时选项口径（_build_master 传入与 _apply_runtime_options 热更新共用），避免两端口径漂移。
- UI：直通域名组后新增「拦截白名单（TLS 层）」分组（主开关联动清单显隐）；基础配置 ssl_insecure 后加「上游客户端证书」「上游校验 CA」两行；Mock 链路组本地规则后加「本地目录映射」文本域（tip 明确：内核层先于本组其他环节、不受 Mock 开关与包含/排除控制、固定 200 与本地 Mock 的差异）；链路表行 0 改为"直通/白名单"合并表述、插入映射环节（0~8 重排）。
- spec 格式坑补充：map_local 与 modify 同为"首字符即分隔符"——单文件映射示例 `/URL正则|D:\x` 会被 Windows 路径中的 / 截断，统一建议 `|` 分隔符（`|URL正则|本地文件`），单测以 parse_map_local_spec 锁定。
- 文档：用户说明新增「拦截白名单」「本地目录映射」两节 + 基础配置表两行 + 链路总览更新为 ①~⑮（白名单并入①、映射⑥）、更新记录 2026-11-07-mitm-allow-clientcerts-maplocal.md（history.md 已加条目）。
- 验证：新增 test_runtime_options.py 9 用例（选项集默认值/allow 转换复用/None 归一化/映射解析/map_local spec 三态契约）；全量 310 过 / 12 失败为合并前基线；node --check 通过。
- 遗留：录制回放三件套单独立项；白名单与直通组合行为（allow 内再 ignore）建议实际验证一轮。

## [2026-11-07] FEATURE | client_new mitmproxy 请求净化 / 规则化改写 / 断点过滤表达式

- 背景：mitmproxy 自带能力盘点后选定三项增量接入（均为选项级，addon 已在 DumpMaster 默认插件集，无需自研）：anticache/anticomp（请求净化）、modify_headers/modify_body（规则化改写）、flowfilter（断点表达式）。录制回放（save+replay）工作量最大，按规划单独立项。
- 源码核实：①modify_headers 在 requestheaders/responseheaders 钩子执行（modifybody 在 request/response）——默认插件先于自研 addon 触发，故改写先于断点/Mock/记录，断点编辑与 mock 探测负载看到的是改写后内容；②**spec 格式关键坑：分隔符=规则第一个字符**（utils/spec.py `sep, rem = option[0], option[1:]`），`~u /api|X-Debug|1` 这类"直觉写法"会因首字符 ~ 成分隔符而解析失败——正确写法 `/头部名/值` 或 `|过滤表达式|头部名|值`（表达式含 / 时换分隔符），以 parse_modify_spec 单测锁定契约；③anticache/anticomp 是 request 钩子里调 flow.request.anticache()/anticomp()，选项热更新即生效。
- 实现：配置 anticache_enabled/anticomp_enabled/modify_headers_rules/modify_body_rules（默认空/关）；helper `_parse_modify_rules`（按行、跳空行与 # 注释）+ Options 构建传入；`_apply_ignore_hosts` 升级为 `_apply_runtime_options`（统一热更新 ignore_hosts/anticache/anticomp/modify_headers/modify_body），非法规则触发 OptionsError 经 error 消息上报不中断代理。
- 断点表达式：`~` 开头的行走 mitmproxy flowfilter.parse（模块级编译缓存 + 64 条上限，跨请求复用），与旧关键字子串口径按行混用向后兼容；解析失败/匹配异常按不命中处理（与本地 Mock 正则容错同口径）。
- UI：设置弹窗新增「请求净化」「规则化改写」两组（含作用/边界说明：净化只影响请求头语义不影响转发、改写先于断点与 Mock、流式流量体改写不生效、非法正则报错提示）；链路优先级表插入"请求净化(2)/规则化改写(3)"两行并重排编号（0~7）；工具栏断点输入框 title 补双语法说明。
- 文档：用户说明新增「请求净化」「规则化改写」两节 + 断点规则行重写（双语法）+ 链路总览更新为 ①~⑭、更新记录 2026-11-07-mitm-sanitize-modify-breakpoint-filter.md（history.md 已加条目）。
- 验证：新增 test_breakpoint_filter.py 10 用例（关键字兼容/表达式命中/混合行/非法表达式容错/规则解析/spec 契约锁定）；全量 303 过 / 12 失败为合并前基线；node --check 通过。
- 遗留：录制回放三件套（save_stream_file + client_replay + server_replay）单独立项；流式透传流量体改写不生效为已知边界（文档已说明）。

## [2026-11-07] MERGE | master 合入 master_params：直通域名/流量过滤分层定案

- master 带入两处同域改动：①流量过滤支持按 host 匹配（utils/flow_filter.py，观察层增强，有价值，保留）；②把"形如域名的过滤规则"同步到 mitmproxy ignore_hosts（derive_ignore_hosts）——将 TLS 直通混进流量过滤配置。
- 冲突分析（为何不按 master 口径）：①语义污染：往"过滤"填域名会静默从"解密但不记录"变成"不解密不可见"，同名字段两种行为，与链路化设计冲突；②转换精度：derive_ignore_hosts 是 re.escape 后子串 search，无域边界（a.com 误伤 b-a.com）无端口锚定；③直通域名在本分支已有独立配置（passthrough_domains）+ 域边界/端口锚定正则 + 单测锁定。
- 合并口径：**保留 master 的 host 匹配过滤，移除其 ignore_hosts 同步**；直通域名职责收归独立配置。
- 采纳 master 更优机制：其 _apply_ignore_hosts 用 master.options.update 热更新 ignore_hosts（next_layer 监听选项变更重编译）——数据源从过滤规则换成直通域名清单，**直通从重启敏感改为热生效**（mitm_api RESTART_SENSITIVE_FIELDS 移除 passthrough 两项）。
- 自动合并踩坑：merge 把两套来源叠进同一 Options 调用产生重复 ignore_hosts kwarg（Python 语法错误级），且热更新链路仍指向过滤规则——逐一手工修正；requestheaders 过滤调用点补 host 参数（否则 host 规则在 headers 阶段漏判）。
- mitm.js 冲突：保留 master 的标签块编辑器（include/exclude/filter 三处 tagEditor）+ 自动滚动开关 + 本地文件 Mock 路径标签编辑，叠加本分支链路化布局（首屏优先级表/组名作用层/直通域名组）；flowFilterEditor 占位语"域名会完全绕过代理"改为"按 host 匹配，连接仍解密"。
- 测试：test_flow_filter.py 移除 derive_ignore_hosts 用例（死代码清理，职责移交注释说明）；全量 293 过 / 12 失败均为合并前基线（p0_async_facade / p0_resolve_settings_threaded / ticket_ai_result_retry）；node --check 通过。
- 文档：mitm-proxy.md 过滤路径字段补 host 匹配口径与"过滤=不想看/直通=解不了"区分、直通改热生效、补 master 缺失的自动滚动/证书三来源说明。

## [2026-11-06] FEATURE | client_new mitmproxy 直通域名（TLS 层 ignore_hosts）与设置链路化改版

- 背景：证书固定（pinning）/mTLS/自带证书库应用经 MITM 代理必然握手失败（密码学上无法解密）；业界标准解法按域名直通——代理不解密不缓冲，TCP 原样转发让真实客户端与服务端直接握手。mitmproxy 原生支持 ignore_hosts，客户端此前未暴露。用户同时要求设置交互能快速看清各配置的作用域/优先级/条件。
- 源码核实（mitmproxy 12.2.3 addons/next_layer.py）：ignore_hosts 候选串固定为 host:port（服务器 IP、Host 头、SNI），re.search + IGNORECASE 匹配；决策在 TLS 握手前，唯一依据是域名（SNI）或 IP，按数据类型判断原理上不可能（内容是密文）。因此用户输入 example.com 必须转 (^|\.)example\.com(?::\d+)?$：(^|\.) 保证域边界且天然含子域，端口锚定兼容候选串后缀——否则永远匹配不到。
- 实现：配置 passthrough_enabled/passthrough_domains（默认关）；纯函数模块 passthrough_domains.py（normalize_domain_token 剥通配/前导点/协议头/路径/端口；build_ignore_hosts 转正则、* 段通配转 [^.]*、去重保序）；helper _build_master 传入 Options(ignore_hosts=...)；登记 mitm_api RESTART_SENSITIVE_FIELDS（保存后自动重启）。
- 设置弹窗链路化改版：首屏「处理链路与优先级」表（0~5 环节/作用层/配置位置/命中后效果，先命中先生效）；分组按链路顺序重排并标注作用层——基础配置→直通域名（TLS 层）→流量过滤（观察层）→Mock 链路（包含/排除/本地规则统一归组，从"过滤与拦截"迁入）→流式透传（Body 层）→WebSocket 监控→延迟设置。
- 决策：域名自动含全部子域、*.a.com 与裸域等价（简单可预测）；重启敏感而非热更（与 port 同套生效语义，避免两套机制）；直通流量不显示（无解密内容，"占位行"列为可选二期）；数据类型判断不支持（TLS 层无内容，属流式透传职责）。
- 文档：wiki/features/mitm-passthrough-domains.md、用户说明 mitm-proxy.md 新增「直通域名」专节 + 链路总览加入 TLS 层环节 + FAQ 更新、更新记录 updates/2026-11-06-mitm-passthrough-domains.md（history.md 已加条目）。
- 验证：新增 test_passthrough_domains.py 8 用例全过（含按 mitmproxy 匹配语义的 re.search 验证）；相关回归 67/67；mitm.js node --check 通过；helper master 装配 ignore_hosts 断言冒烟通过。
- 遗留：直通连接的"占位显示"（挂连接层钩子，让用户在列表看到"已直通"记录）未做，需要时按二期启动。

## [2026-11-06] FEATURE | client_new mitmproxy 流式透传 / WebSocket 监控 / 内存治理

- 背景：mitmproxy 链路能力边界分析确认三类问题——大文件上传/下载整包缓冲（mitmproxy 默认收完 body 才触发钩子，本地 Mock 也整读内存，GB 级文件打爆代理）；WebSocket 帧级流量静默透传（MockHandle 未挂 ws 钩子，UI 不可见且 flow.websocket.messages 无限累积）；`_live_flows` 只增不清（所有流量含完整原始 Body 常驻 helper 内存直到代理重启，P0）。
- 源码核实（mitmproxy 12.2.3）：`Message.stream` 必须在 requestheaders/responseheaders 钩子设置（http.py 注释明示，request/response 里设置已晚）；两个 headers 钩子均在 stream 判定之前触发（proxy/layers/http/__init__.py），决策前移可行；ws 帧转发在 websocket 层完成，messages 列表仅 hook 顺序保真与 UI 历史，清理不影响连接。
- 流式透传：决策纯函数独立模块 stream_passthrough.py（阈值/类型子串匹配/方向），MockHandle 编排接入 requestheaders/responseheaders；硬排除断点命中、远程 mock 链路活跃（探测需整包 JSON）、本地规则命中、mock_applied——mock/断点与透传天然互斥；请求侧加"body 已流式则跳过远程探测"防御守卫（配置热变更极端时序）。配置 stream_passthrough 四项（总开关默认关/体积阈值 1MB/文件类类型默认开含 multipart/方向分别开关），均热生效不进 RESTART_SENSITIVE_FIELDS；命中流量标 request_streamed/response_streamed（「流式」徽标，Body 不可见，响应大小按 Content-Length 头展示）。
- WebSocket 监控：独立 addon websocket_monitor.py 与 MockHandle 同挂 master；复用同一 flow 的 ui_item 打 is_websocket（ws 升级请求本身是 HTTP 请求，避免列表重复行），计数/字节/预览（最近 30 条、单帧 500 字符、二进制占位），message_limit（默认 500）超限清 messages 最早记录；过滤命中/关闭/旧配置全空操作。
- 大 Body 截断 + 按需完整：BODY_DISPLAY_LIMIT=100_000 字符截断 FlowItem 展示文本，request/response_body_truncated 标记；「查看完整」复用 decode_flow_body（helper 内存原始字节按需重解码）并扩展 auto/空编码（自动推断链）；放大/复制请求响应 cURL/断点编辑全走按需链路，断点编辑对截断 Body 后台回填、加载完成前禁止放行（防截断文本覆盖原值）。
- LRU 治理：_live_flows 改 OrderedDict + threading.Lock（钩子在 helper 事件循环线程、decode_flow_body 由 stdin 线程调用的跨线程访问），双约束淘汰 200 条 / 256MB（按请求+响应 raw_content 估算），注册/响应到达/访问三时机重估淘汰。
- 决策：本地文件 Mock 的大文件流式（内嵌文件服务方案）按用户决定搁置——mitmproxy 流式数据源只能是上游连接，本地 mock 无上游；截断不丢查看能力（全文按需取回，仅 LRU 淘汰/代理停止后不可取）。
- 文档：wiki/features/mitm-stream-passthrough-ws-monitor.md、用户说明 client/mitm-proxy.md 三节+FAQ、更新记录 updates/2026-11-06-mitm-stream-ws-memory.md（history.md 已加条目）。
- 验证：新增 3 个测试文件 27 用例全过；存量 local_mock/body_encoding 回归全过（59/59）；全量套件 12 个失败经 git stash 对照确认为基线既有（p0_async_facade/ticket_ai 域）；mitm.js node --check 通过；ruff 与基线一致（新文件仅剩与既有风格一致的 datetime.now 无 tz）。
- 遗留：大文件本地 Mock 流式（内嵌文件服务）暂不做；QUIC/HTTP3 绕过代理问题不在本次范围（阻断 UDP 443 才能保证流量进 TCP 代理）。

## [2026-11-06] FEATURE | client_new 浏览器回退模式（缺 WebView2 不再白屏，零新增依赖）

- 背景：pywebview 迁移后真实遇到不带 WebView2 Runtime 的机器（LTSC/精简系统），此前只能弹窗提示下载或白屏，用户质疑迁移价值；要求实现回退且硬性约束零新增依赖。
- 方案：启动决策链 WebView2 可用→pywebview 正常路径（不变）；缺失→浏览器回退——本机有 Edge 则 `msedge --app=<本地地址>` 开独立应用窗口（Edge 是 Win10/11 系统组件，覆盖面远大于 WebView2 Runtime），无 Edge 用系统默认浏览器。复用"pywebview 模式前端本就走内置 HTTP 服务"的事实：自建标准库 http.server 服务（`ui_web/fallback/server.py`）托管静态资源 + POST /bridge 反射分发 Bridge（白名单 + 异常转 ok:false）+ GET /bridge/events SSE 推事件；前端垫片（`fallback/shim.py`）构造同构 window.pywebview.api（方法转 fetch、EventSource 转 __qtrDispatch），core.js 与页面模块零改动；event_bus 新增 bind_fallback(sink)，无窗口时 push 走 SSE（ui_dialog/ui_toast 弹窗桥自动兼容）。
- 生命周期：Edge/Chrome 启动器进程会移交后秒退（proc.wait() 失效，实测 rc=0 但进程树存活）——改用 SSE 连接数监视：页面全部断开超 10s 宽限期即退出（刷新重连不误退）；SSE 写线程每秒 MSG_PEEK 探测对端关闭实现"关窗即感知"。
- 踩坑：①同一 ThreadingHTTPServer 跑两个 serve_forever 循环，shutdown() 只能停先退出的那个，另一个永久 select 已关 socket（WinError 10038）——循环只在 start() 线程跑一份，serve_forever() 包装改等停止事件；②客户端关连接后服务端写未必立刻失败——MSG_PEEK 主动探测。
- 降级项（均有既有约定）：choose_file/choose_dir 返回"窗口不可用"；desktop_overlay 经 QTRCLIENT_RENDER_MODE=browser 置 None；quit_app 无窗口走退出钩子（前端 about.js 退出后补 window.close()）；删除被取代的 confirm_continue_without_webview2。
- 文档：更新记录 `2026-11-06-client-new-browser-fallback.md`（history.md 已加条目）、用户说明 pywebview-ui.md 新增「浏览器回退模式」专节与 FAQ。
- 验证：新增 tests/test_fallback_server.py 19 用例全过（白名单拦截内部方法/垫片唯一注入且先于业务脚本/目录穿越 403/SSE 与 event_bus 联动/生命周期触发与不触发/Edge 探测）；全量测试仅 3 个基线既有失败文件（git stash 对照确认无关）；真实冒烟：强制走回退分支，Edge --app 窗口拉起、页面完整渲染、get_bootstrap/状态栏轮询经 HTTP 桥全 200、SSE 连接、HTTP quit_app→清理→run_app 返回 0 无线程异常；ruff 与基线一致。
- 遗留：默认浏览器模式下用户始终不打开页面则进程驻留（日志已提示手动访问）；个别 Edge 版本策略可能拦截 window.close()，由 SSE 生命周期监视宽限期兜底退出；打包 spec 无需改动（新模块经 import 自动收集）。

## [2026-11-02] FIX | 工单评论编辑器 IME 组合期退格重复输入与 @人回车选中失效双修复

- 现象（用户实锤）：① 中文拼音组合期（候选词未确认）按退格想删拼音，反而把前面的拼音重复打进输入框；② @圈人弹层只能鼠标点选，上下键能移动高亮但回车从不选中。
- 根因一（IME 退格重复）：prosemirror-view 1.42.8 及以前，组合期（view.composing）的 keydown 会穿透到 keymap 插件链——Chrome 在组合期退格时会先删组合文本再触发一次 keydown，ProseMirror 把该次按键当真实编辑分发（undoInputRule/splitBlock 等），叠加 DOM 同步造成拼音重复。**1.42.9（2026-10-31 发布）新增 `dispatchKey` 守卫：`input.lastKeyDispatched || view.composing` 时直接 return false**，组合期按键不再分发；diff 对比 1.42.8→1.42.9 实锤该守卫正是此场景修复。升级 `prosemirror-view@1.42.9`（@tiptap/pm ^1.42.3 范围内，全树 dedupe 一致）。
- 根因二（回车不选中）：`createMentionSuggestion` 的 `onKeyDown` Enter 分支调用 `props.command(items[selectedIndex])`——但 **@tiptap/suggestion 的 onKeyDown props 约定只有 `{view, event, range}`，不含 `command`**（command 仅在 onStart/onUpdate 的 props 里）。调用恒抛 `props.command is not a function` TypeError，事件链中断：弹层不关、mention 不插入，M3 上线以来回车选中从未生效过。harness 页直调插件 handleKeyDown 复现实锤。
- 修复：① 升级 prosemirror-view 1.42.9；② `onStart`/`onUpdate` 缓存 `props.command` 到闭包 `currentCommand`，`onKeyDown` 用缓存值调用（弹层 mouse点选路径不受影响，其走 currentProps.command 原本就有）；③ onKeyDown 首行加 `event.isComposing || keyCode===229` 守卫——组合期回车是"确认拼音"（标准 IME 行为），放行给输入法，防止拼音候选未确认时被联想误消费（双保险，防御未来 suggestion 插件行为变化）。
- 验证（harness 独立页 + importmap 引生产同款 node_modules + 合成 KeyboardEvent）：非组合期 Enter 选中✓（@张→@张三+mention 节点+弹层关闭）；组合期 Enter 放行✓（不误选，弹层由后续确认流程关闭）；组合期 Backspace 守卫✓（hasGuard=true，文本不变不重复）；build:prod 通过。IME 真实组合路径无法用合成事件完全复现（ProseMirror 依赖 MutationObserver 读真实 DOM 变更），组合期退格的端到端效果以 1.42.9 官方守卫代码为准，待用户真机复测。
- 教训：**第三方包装层的回调 props 是"按约定裁剪"的子集**，onKeyDown 没有 command 不是 bug 是约定——写联想类渲染器必须在 onStart/onUpdate 缓存 command；Tiptap 插件优先级排序（priority 降序）决定 onKeyDown vs keymap 的消费顺序，但 TypeError 中断会让"看起来没生效"的根因藏在控制台报错里，行为异常先看控制台；升级依赖前先 diff 相邻版本源码（dispatchKey 守卫 3 行代码直接实锤根因，比翻 issue 快）。
- 文档：updates/2026-11-02-comment-editor-ime-enter-fix.md；用户说明 ticket_detail.md 评论输入区。

## [2026-10-28] FIX | Chosen 下拉点选录制漏步骤（定制版站点 click 不派发，mouseup capture 兜底）

- 现象：配置任务「价签初始化」版本1 第4/12步（type_text 输入 ${storeId}）后无"选择下拉项"步骤，录制记录同样缺失；回放下拉选不上。
- 根因（testpartner 真机探针实锤）：站点定制版 Chosen 点选结果项时 mouseup 处理器立即移除重建结果项 DOM 且 preventDefault，浏览器根本不派发 click（mouseup 冒泡末尾 target 已 connected:false 且 defaultPrevented:true）；录制器 RECORDER_SCRIPT 只监听 click/change 故永久漏录。本地标准 Chosen 1.8.7/1.4.2 复现 click 正常派发不丢，证实为站点定制行为差异。
- 修复（client_new/services/web_test_service.py RECORDER_SCRIPT）：① mouseup capture 阶段命中 li.active-result（向上找 classList）即保存待定点击（元素文本+preferStableLocators 快照，此刻元素尚在 DOM）；② 80ms 兜底定时器发现待定记录未被消费（click 未派发）则补发「选择下拉项 <文本>」（trigger=chosen_result_pick，eventType=mouseup）；③ click 去重按**文本比对**（不能按 DOM 类——click 时结果项类名已被 Chosen 改为 result-selected）：与待定记录一致仅消费记录继续走正常 click 记录（标准版一条），指向其他元素且超 500ms 丢弃过期待定记录。
- 测试：test_recorder_type_text_distinction.py 新增场景6/7/8（定制版兜底1条/标准版去重1条由click分支记/Alt+点击断言拾取不触发兜底），stub 的 window.setTimeout 改真实调度；Playwright+标准 Chosen 1.8.7 实浏览器回归不双记录；testpartner 真机终验（S001-Centrepoint Basement）捕获1条 chosen_result_pick 且无双记录、页面实际选中正确。
- 排查手法：注入 RECORDER_SCRIPT 前注入探针脚本（mousedown/mouseup/click 的 capture+bubble 双阶段记录 target.isConnected/defaultPrevented/isTrusted），一次点击即可定位事件链断点。⚠️ 兜底定时器与去重耦合：去重逻辑误吞 click 记录曾致标准版 0 条——去重只能"消费待定+继续正常记录"，不能 return。
- 关联实锤：门店编号 test 环境是 S001 非 7565（${storeId} 按环境配）；partner SSO 会话服务端作废后 Cookie（__token_）未过期也免登录无效（种子 Cookie 注入仍跳登录页），testpartner 凭证种子有效；testpartner 首开可能被 Chrome 本地网络访问权限弹窗拦截（脚本化需 --disable-features=PrivateNetworkAccessRespect,LocalNetworkAccessBlock + goto commit 模式）。
- 部署：仅 Agent 端改动，需重打包 client_new；服务端/前端 dist 零改动。文档：web/public/docs/configuration-task.md「Chosen 下拉选择的录制」、updates/2026-10-28-chosen-dropdown-recording-fix.md。

## [2026-10-28] FEAT | 工单 DB 在线查看（SQLite 表树 + 分页 + 只读 SQL + 导出）

- 动机：DB 类型拉取记录（`commandDataType=2`）的压缩包能下载能解压，但服务端 `_extract_archive_content` 对 DB 记录直接返回"当前版本不解析"，`LogService.files` 只收 `.log/.txt/.out`，导致 DB 归档"拉得下来打不开"，用户只能下压缩包本地用 SQLiteStudio。
- 方案：不引入 sqlite CLI/独立服务，服务端用标准库 `sqlite3` 只读打开解压目录里的 `.db`；新增 `modules/ticket/service/db_browse/` 四个子服务（file/catalog/query/export）＋三个 util（path/sqlite/sql）＋`ticket_db_controller.py`（`/ticket/db/{files,catalog,rows,query,export}`，权限复用 `ticket:logpull:query`）；前端新增 `DbViewerDialog.vue`（左表树/右数据+SQL 双页签）与 `DbResultGrid.vue`，日志拉取记录页与工单详情日志拉取 Tab 的 DB 记录显示「DB」入口。
- 只读四层：`mode=ro` 连接 + `PRAGMA query_only=1`（先于 authorizer 设置）+ `set_authorizer` 仅放行 SELECT/READ/FUNCTION/RECURSIVE 与白名单 PRAGMA + SQL 文本首关键字/PRAGMA 名称预校验（只为可读报错）。
- 关键坑：① 超时必须 `set_progress_handler` + 每语句 `arm(seconds)` 重置，否则目录构建的多条短查询共用一次性截止时间会误杀；② WAL 库 `mode=ro` 可能 connect 成功但读 schema 失败，加 `sqlite_master` 试探 + `db/-wal/-shm` 复制副本兜底并在会话关闭时清理；③ COUNT 3 秒超时降级 `rowCount=None`（前端显示"行数未知"并按 hasNext 估算分页总数），避免大表拖死目录；④ `files` 阶段必须按文件头过滤伪装 `.db`，否则用户点到打不开的条目。
- 安全：路径拒绝绝对路径/`..`/符号链接/非白名单后缀；带 `recordId` 时校验记录归属当前工单；单元格 bytes→utf8/hex 且 4096 字符截断；单文件 2GB、单库 500 对象、SQL 500 行/15 秒、导出 5000 行。
- 验证：新增 `server/tests/test_ticket_db_browse.py` 11 用例（含 `WITH ... DELETE` 与 `PRAGMA writable_schema` 拒绝、路径穿越、跨工单）；与 `test_ticket_log_service.py` 合跑 22 passed；ruff 清零；`npm run build:prod`（临时 outDir 后清理）通过，组件进入 `logPull.shared` 分包。
- 教训：日志准备链路（下载+解压+Redis 进度）可以直接被非文本产物复用，DB 查看不需要另建下载通道；"在线打开"类需求的安全边界应落在连接与语句层（authorizer/query_only），文本黑名单只负责体验。
- 文档：设计 `wiki/features/ticket-db-online-viewer.md`；用户说明 `web/public/docs/ticket_log_viewer.md` 第六章；更新记录 `web/public/docs/updates/2026-10-28-ticket-db-online-viewer.md`。

## [2026-10-27] FIX | 飞书卡片/任务消息入站正文为原始 JSON 修复（interactive/todo/merge_forward 解析补齐）

- 现象（prod 实锤）：SCTASK000000630733 话题内任务消息、INC00002189233 话题内 AI 分析回帖卡（interactive 卡片）落为评论后正文是一大坨原始 JSON；全量统计 interactive 55 条、todo 5 条、merge_forward 2 条均此形态。消息本身都入库了（未丢），纯解析层缺口。
- 根因：`TicketMessageSyncService._extract_message_text` 只特殊处理 text/post，其余结构化类型兜底 `json.dumps(content)` 直接把 JSON 当正文；`NON_TEXT_MSG_TYPES` 占位清单不含 interactive/todo/merge_forward。实时（webhook/WS）与对账补录两通道共用该函数，行为一致。
- 修复：新增 `_parse_todo_text`（解析 summary.content 段落 + due_time 毫秒转截止日期）、`_parse_interactive_text`（顶层 title 或 header.title + elements/i18n_elements/data/extra 段落，text/a/at/markdown 标签取文本骨架）、`_parse_post_rich_segments`（与 post 同构二维段落的公共拼接，todo/卡片共用）；未知结构化类型兜底改 `[未知消息类型: xxx]` 占位不再落 JSON。原始 content JSON 始终存 attachments.media_content 备查。**prod 卡片标题实际在顶层 `title` 字段而非 `header.title`（自家 AI 回帖卡形态），两处都兼容**。
- 存量修正：临时脚本按 `source_type=feishu_thread` + `attachments.message_type in (interactive,todo,merge_forward)` + content 以 `{` 开头筛选，复用线上同一提取函数重算 content 与 source_content_hash，apply 60 条成功（2 条 merge_forward 本就是纯文本 "Merged and Forwarded Message" 跳过），复验残留 0；幂等可重跑（正文非 JSON 自动跳过）。脚本用完即删。
- 决策：卡片消息正常展示不过滤机器人消息——55 条 interactive 绝大多数是自家 AI 回帖卡，卡片文本骨架有阅读价值；过滤需实时+对账两通道分别补 sender 判断，影响面大收益低。
- 验证：pytest `test_ticket_comment_and_attachment_sync.py` 30 passed（新增 8 用例：todo 带截止/无截止/空回退、interactive 带标题/解析失败回退、未知类型占位、bundle 链路）；ruff 清零。
- 教训：飞书 list 接口对 merge_forward 返回的 content 本身就是纯文本（"Merged and Forwarded Message"），不是所有非 text/post 类型都是 JSON——存量修正的"content 以 { 开头"判据把这类天然可读记录正确排除；结构性缺口修复（新消息类型）应同时在 NON_TEXT_MSG_TYPE_LABELS 登记占位符，解析失败也有可读兜底。
- 文档：用户说明 `ticket-attachment-comments.md` 三点五缺陷清单追加；更新记录 `updates/2026-10-27-feishu-card-task-message-parse.md`。

## [2026-10-25] FEAT | 工单评论 web 编辑器升级（M3：Tiptap 行内图文）
- 范围：M1/M2 交付后启动 M3——web 编辑器替换 el-mention/图片条（App 编辑端维持选图模式），完成三里程碑路线全量交付。
- 方案：新增 CommentRichEditor.vue（@tiptap/vue-3+starter-kit+extension-mention 2.27.3），仅保留段落/文本/撤销（禁用其余富标记）；图片为自定义行内原子节点（插入即传飞书、objectURL 预览、成功原位回填 imageKey/失败自动删除），粘贴截图与拖拽由 handlePaste/handleDrop 原生接管（仅"纯图无文本"剪贴板防误传）；@人为 mention 节点+自绘联想弹层（300ms 防抖接群成员搜索，↑↓/Enter/Escape 导航）。序列化按文档序导出 content（占位符/@"姓名"）+comment_images+mentions，提交契约与 M1 完全一致。
- 后端配套：build_comment_segments 重写为位置感知（[图片] 占位原位消费 image_keys，多退少补）；_build_post_rows_from_segments 图片改当前行内插入（post 单行 text/at/img 混排）→群话题真行内图文；_build_bitable_comment_text 正文含占位符时原样保留。composer 发布禁用条件由编辑器状态驱动。
- 教训：编辑器图片预览用 objectURL 时不可在成功回调立即 revoke（节点仍在展示），须随节点删除/清空统一回收；ProseMirror 文档序列化按段落 forEach 遍历而非 descendants 递归，段落边界即换行语义；starter-kit 需显式禁用硬换行（hardBreak）否则 Shift+Enter 产生 <br> 破坏换行约定；**组件模板不得引用父组件态**——模板里误写父组件的 editorState.imageCount（组件内为本地 imageCount）导致渲染即抛错、整个评论 Tab 渲染失败（表现为"无法输入"），控制台报错栈是定位这类问题的第一入口；图片展示形态三端（编辑器/列表/飞书回帖）应一次性对齐"块级独立成行"，行内混排与用户预期的换行不符。
- 实测修复：web 无法输入（模板引用错态渲染崩溃）+ 图文一行改块级换行 + 登录按钮 info 灰改 primary 蓝；pytest 71 passed、build:prod 通过；人工冒烟清单见更新记录。
- 文档：设计 `features/ticket-comment-interleave-mention.md`（M3 状态更新）；用户说明 `ticket-attachment-comments.md` 三点六/三点七；更新记录 `2026-10-25-ticket-comment-editor-m3.md`。

## [2026-10-25] FEAT | 工单评论 @人结构化与图文穿插展示（M1+M2，M3 待启动）
- 动机：出站 @人靠"开放世界正则提取+模糊查询+前缀容错"猜测（"@zhang test 一下"因英文空格并名候选漏 @）；入站富文本评论的图文顺序信息（正文占位符+post_media）在展示层被丢弃；入站 segments 把占位符替换成姓名后文本反查，同名误绑/假 @ 误切。
- 方案：三里程碑路线（wiki/features/ticket-comment-interleave-mention.md），M1+M2 本次交付，M3（web Tiptap 编辑器，App 编辑端维持选图模式）待启动。统一契约 attachments.segments（text/mention/image 有序，mention 含选定 openId），展示层三级回退（segments → 占位符+post_media 现场拆分 → legacy）。
- M1：web el-mention/App @弹窗选中即捕获 openId 随提交（mentions 按正文出现过滤）；新增 TicketCommentSegmentService 封闭集合长名优先切分+图片追加尾部 image 片段；出站有 segments 直接用 openId 构建 at（跳过猜测链路），post 回帖 _build_post_rows_from_segments 按原文顺序穿插（图片独立成行/换行拆行/相邻文本合并）；入站 text 消息 segments 改按飞书占位符位置精确切分（同名各归其位），post 无占位符回退姓名反查。
- M2：web commentDisplayNodes 行内穿插（@着色/图片行内预览/文件行内链接）；App commentBlocks 块级交替（文本块 selectable 内嵌着色 text、图片块独立预览、文件块链接）——拍板不用 rich-text 以保留长按复制。旧数据全部 legacy 回退零迁移。
- 教训：封闭集合（提交时选定的人）切分是消除开放世界正则歧义的关键——正则规则再精细也敌不过"文本里 @姓名 长得一样"；uni-app 嵌套 text 可实现块内着色且保留 selectable，无需 rich-text。
- 验证：ruff 改动文件全过；pytest 新增 test_ticket_comment_segment.py + 一期回归共 67 passed；web build:prod / app build:h5 通过。
- 文档：设计 `features/ticket-comment-interleave-mention.md`（含 M3 路线）；用户说明 `web/public/docs/ticket/ticket-attachment-comments.md`「三点七」、`mobile_app.md`「评论 @ 人」；更新记录 `2026-10-25-ticket-comment-mention-segments.md`。

## [2026-10-25] FEAT | 工单评论发图片二期（App 端选图发布）
- 范围决策：二期两项候选（移动端发图 / Web 行内图文编辑器）中本次只做移动端发图；Web 行内编辑器维持独立决策项（需重建 @联想 + 展示片段穿插，另行排期）。后端零改动，接口与契约一期已就绪。
- 方案：request.js 新增 uploadFile 统一上传封装（uni.uploadFile，与 request 同语义：Bearer token、401 清凭证跳设置面板、服务纪元快照防跨服务提示泄漏、res.data 字符串 parse）；api/ticket.js 新增 uploadTicketCommentImage；detail.vue 评论弹层加图片条（chooseImage 选图即传、缩略预览/移除/续加 ≤9 张、纯图评论放行、内部评论勾选隐藏并清空——内联取反改 toggleCommentInternal 挂清空逻辑、提交按钮按"无文本且无图/上传中"禁用）；展示区零改动（commentMediaItems 本就解析 post_media）。
- 教训：uni.uploadFile 的 res.data 是 JSON 字符串必须 parse；移动端 tempPath 由系统回收，web 端 objectURL revoke 模式不适用；**Vue 3 响应式陷阱**——push 进响应式数组前捕获的普通对象引用，之后直接改字段会绕过代理不触发更新（实测表现为"最后一张图一直上传中、计算属性缓存旧值致发送按钮禁用，再新增一张才恢复"），此类条目必须 `reactive()` 包裹后再 push；同陷阱还让 `img !== item`（代理 vs 原始对象）身份比较恒 false，失败移除逻辑静默失效。上传中图片已支持预览与删除（App 遮罩挂点击/删除常显，web 遮罩 pointer-events:none）。
- 实测修复：App 最后一张图状态不翻转 + 发送按钮不可用，根因与修复见上；两端构建通过。
- 验证：npm run build:h5 通过；后端无改动无需重跑 pytest；真机冒烟清单见更新记录。
- 文档：设计 `features/ticket-comment-image.md` 增二期章节；用户说明 `web/public/docs/mobile_app.md`「评论发图片」；更新记录 `2026-10-25-ticket-comment-image.md` 追加二期小节。

## [2026-10-25] FEAT | 工单评论支持发图片（飞书存储，一期）
- 需求：评论支持发图、图随评论同步飞书、本地不落文件只存飞书内容键；产品决策一期内部评论不支持图片。
- 前置实测：dev 应用 `im/v1/images` 上传通过（无需补权限）；image_key 上传即得且可 `GET /im/v1/images/{image_key}` 直连下载（应用自传图无需 message_id）；reply 接口同步返回 message_id（既有文本回帖已依赖）。
- 方案：评论输入框保留 el-mention（@联想零变化）加图片条（选择/粘贴/拖拽，粘贴仅采"纯图无文本"剪贴板防误传），选图即传飞书换 image_key，允许纯图评论；发布归一化派生 `media_content`（JSON 字符串 post_media，与入站 post 评论同构，前后端渲染/媒体接口零改动兼容），不回写 reply message_id（保留出站线程"外发后不写库"不变量）；本地查看走媒体接口新增的直连下载分支（30 分钟缓存键 `direct|{key}`）；出站带图评论在工单群话题回单条 post 富文本（@占位复用既有替换产物拆 text/at 元素，每图一行 img），纯文本路径逐行未动；bitable stepReason 追加 `[图片]`/`[图片]xN` 占位。
- 教训：静态路由必须声明在 `/{ticket_id:int}` 参数路由之前（与桌面用例详情路由同坑）；post 消息不支持文本内 `<at>` 标签写法，必须拆元素，以既有替换产物为唯一匹配源可避免双套语义漂移。
- 验证：ruff 改动文件全过；pytest 新增 test_ticket_comment_image.py 24 例 + 既有评论同步回归共 51 passed；dev 飞书实测上传/直连下载均 200；前端生产构建见更新记录。
- 文档：设计 `features/ticket-comment-image.md`；用户说明 `web/public/docs/ticket/ticket-attachment-comments.md`「三点六、评论发图片」；更新记录 `2026-10-25-ticket-comment-image.md`。

## [2026-10-24] FEAT | 菜单图标全量迁移 Element Plus（双轨渲染，修复 9 个菜单图标空白）
- 根因：侧边栏只认本地 86 个雪碧图图标，perms.py 里 9 个菜单配了 Element Plus 命名风格的图标名（cpu/document/setting/settings/calendar/terminal/document-copy）导致引用落空空白。
- 方案：SvgIcon 双轨渲染（`el-icon-` 前缀走 EP 图标组件、其余维持雪碧图），新增 SvgIcon/elementIcons.js 映射模块；IconSelect 改双 Tab（EP 全集默认 + 本地兼容）；73 个 M/C 菜单 icon 全量替换为合法 `el-icon-*` 名，重启由权限同步自动落库。TopNav/菜单管理前缀预览共用 SvgIcon 自动生效。
- 第二轮：全库排查页面固定图标，14 个文件统一切 EP（顶栏 Navbar/Screenfull/SizeSelect/HeaderSearch、Hamburger 内联 SVG 改 Fold/Expand、登录/注册/2FA/个人中心输入框与资料卡、qtr-docs），顺带修复 2 处死代码写法（prefix-icon 字符串传参、遗留 i 标签）；RuoYi/Git、RuoYi/Doc 为无引用死组件未动。迁移后静态雪碧图引用仅剩 IconSelect 本地兼容 Tab 与菜单动态值兜底。
- 教训：ast 的 col_offset 是 UTF-8 字节偏移而非字符偏移，含中文的一行式调用按字符偏移做文本手术会损坏字面量（3 文件曾损坏已还原重做），AST 批量替换必须在字节流上进行。
- 验证：8 个 perms.py 语法通过、diff 73 增 73 删、注册表 73 菜单图标 0 非法、ruff 零新增、vite build 生产构建两轮均通过。
- 文档：设计 `features/menu-icon-element-plus.md`；用户说明 `web/public/docs/menu-icon.md`；更新记录 `2026-10-24-menu-icon-element-plus.md`。

## [2026-10-20] FIX | 查看密钥 AsyncSession.query 崩溃修复 + 全服务同族隐患 AST 扫描（11 处已修）

- 触发：用户反馈「API Key 管理 → 查看密钥」报错 `'AsyncSession' object has no attribute 'query'`。根因 = `api_key_service.view_api_key_services`（异步）调同步版 `UserDao.get_user_basic_by_id`（内部 `db.query`），DAO 既有异步版 `get_user_basic_by_id_async` 只是漏改。
- 同类排查：写一次性 AST 脚本全量扫 `server/`（持有 AsyncSession 的异步函数体内：会话上裸调 query/commit/rollback/flush/refresh 未 await + 传会话给 *Dao 方法未 await），命中 85 处，逐一核实后真问题 11 处：`ticket_service.py` 的 `delete_ticket`/`assign_ticket`/`add_event` 裸调 `TicketDao.add_event_sync`（内部同步 flush 必炸）+ `add_event` 里 `_add_message`（同步链到 add_message_sync flush）+ workflow/knowledge 7 处 commit/rollback 未 await；`ticket_config_controller.py` 2 处、`ticket_log_pull_controller.py` 2 处 rollback 未 await（后者撞唯一键 IntegrityError 分支必经）。
- 修复：api_key 改 `get_user_basic_by_id_async`；add_event_sync→`await add_event`、`_add_message`→`await TicketCommentCoreService.add_message_async`、全部裸 commit/rollback 补 await。
- 误报三类（勿再当问题）：`db.add()` 在 AsyncSession 上合法；`credential_dao` 等双模式方法有 `isinstance(db, AsyncSession)` 自适应分支；`SessionLocal()` 独立同步会话桥接闭包（如 resend_result_reply）。
- 测试：`test_ticket_comment_and_attachment_sync` + `test_ticket_ai_reply_resend` 30 用例、`test_no_defer_in_async_dao` 8 用例全过；ruff 过；AST 复扫真问题归零。
- 文档：changelog `2026-10-20-async-session-sync-call-fixes.md`。
- 教训：异步方法裸调同步 DAO/commit/rollback 不报静态错误，跑到对应分支才炸；"isinstance 自适应"与"独立同步会话"是两类合法形态，扫描工具必须排除。

## [2026-10-20] FIX | 门店配置导入 BOM 表头丢列根治 + 空键校验 any→all + 四元组唯一索引

- 触发：用户反馈 prod 导入门店 Excel"成功"但 sap_org_no=491 查不到。实锤根因链：①xlsx 首列表头带 UTF-8 BOM（`\ufeffvender_no`），`cell_text()` 仅 strip 而 BOM 非空白字符去不掉 → 表头匹配不上别名 → vender_no 整列静默丢弃，176 行全解析成 `vender_no=''`，失败列表为空照报成功；②空键校验 `not any(match_key)` 因 environment 入口强制非空恒真，形同虚设，残缺行全放行；③表无唯一约束，判重纯靠内存 map，脏行与 `vender_no='7'` 存量 140 条同环境并存。
- 修复：`cell_text()` 统一 `lstrip("\ufeff")`（表头+单元格同受益）；空键校验改 `not all(match_key)`（Excel 导入同步+异步两处 + 大数据同步共三处，四元组任一为空整行失败）；实体加 `UniqueConstraint(environment, vender_no, org_no, sap_org_no)`，迁移 SQL `server/sql/20261020_ticket_log_pull_store_config_unique_key.sql`（MySQL 唯一索引对 NULL 不去重，空键仍靠应用层拦截）。
- 数据修复：prod 已删 176 条 `vender_no=''` 脏数据（created=2026-10-20 15:16:37 全 PROD，删前分布核对后执行，PROD 8378→8202）。
- 测试：新增 3 用例（BOM 清洗单测、BOM 表头不丢列、残缺键整行失败）+ 相关 30 用例回归全过；ruff 过；用真实事故文件复演修复后 header_map 正确识别 vender_no、491 键恢复 `('PROD','7','585381','491')`。
- 文档：`web/public/docs/ticket_log_pull.md` 注意事项补必填列/BOM 清洗/唯一约束说明；changelog `2026-10-20-store-config-import-bom-fix-and-unique-key.md`。
- ⚠️ 部署需手动执行唯一键迁移 SQL + 后端重启；排查手法教训：`strip()` 不去 `\ufeff`、"any 校验被恒真首项架空"、导入成功数字是内存计数不回查库，抽查数据才能发现。

## [2026-10-20] FEATURE | 录制自动区分 type_text/fill（keydown 追踪）

- 触发：用户要求录制时自动区分逐键打字与程序赋值，避免 Chosen 类控件录成 fill 后回放必败再手改。
- 实现：RECORDER_SCRIPT 注入脚本加 keydown 监听（capture 阶段）——input/textarea 收到可打印键（含 Backspace/Delete）写入 WeakSet 标记；change 时按标记分流 type_text（params.text，步骤名"逐键输入文本"）或维持 fill（params.value）。checkbox/radio 空格快捷键、file、button/submit/reset 排除；Enter 不算打字仍走 press。rawEvent 加 inputMode 字段。
- 测试手法：node --check 只能查语法（查不出运行时 TDZ/引用错），必须 stub DOM 真跑——新增 tests/test_recorder_type_text_distinction.py 构造 FakeElement/document/window 五场景断言（打字→type_text、赋值→fill、textarea、checkbox 不误判、Enter+change→press+fill）全过；全套件 119 过。
- 部署：与一期同属客户端改动，Agent 重打包后一并生效，无独立部署项。
- 文档：updates/2026-10-20-webcase-type-text-action-and-locator-variables.md 追加"二期"小节。

## [2026-10-20] FEATURE | 执行器新增 type_text 逐键输入动作 + 定位器变量插值

- 触发：prod v6 waire_info Chosen 下拉 fill 不触发过滤、press 单键无法表达变长门店 ID，需要"逐键输入 + 选项文本按变量过滤"。
- 改动①：`_execute_action` 新增 `type_text` 分支（`locator.press_sequentially`，逐字符触发完整键盘事件链，适配 Chosen.js 等只听键盘事件的控件；params.text 支持 `${var}`，兼容 value 别名）。
- 改动②：`_resolve_locator` 构建定位器前对 targetSnapshot 做变量插值（`${var}`/`{{var}}`，与 params 同源同语法），此前定位器里的变量写法不生效；定位器 css 如 `li.active-result:has-text("${storeId}")`（:has-text 即包含语义）。
- 前端配套：shared.js 动作选项"逐键输入文本"、WebStepEditor 参数单元格、WebStepDetailDialog 表单、stepDomain 参数归一化与摘要。
- prod v6 同步改库为 31 步形态：`type_text ${storeId}` + sleep 2500 + 点选项 `${storeId}`；版本 variables_json 给默认 storeId=7581（运行参数可覆盖）；阶段区间 [25-30] 同步。
- 测试：client_new 新增 8 单测全过；套件 118 过、2 失败为既有问题（agent_file_service stat 重哈希、ticket_ai_result_retry，与本改动无关已用 stash 验证）；npm run build:prod 通过。
- 文档：updates/2026-10-20-webcase-type-text-action-and-locator-variables.md。
- ⚠️ type_text 需 Agent 客户端重打包部署后生效；headless 页面白屏需有头/系统 Chrome。

## [2026-10-19] FIX | 录制拼接 stepId 撞号根治（ensure_step_ids 跨步骤查重）+ 阶段切分前置校验

- 触发：用户报 prod 录制追加阶段后勾选"窗口最大化"会全选同名步骤、保存报"步骤索引 27 被多个阶段重复覆盖"，且编辑版本时各阶段步骤显示混乱。
- 根因（脚本复现实锤）：录制重建步骤自带 stepId=录制事件序号（每段从 1 计数，跨录制必撞，如"窗口最大化"都是相近小序号）；ensure_step_ids 旧实现对已带 ID 的步骤一律原样保留从不查重，且 append_recording_stage 孤立调用不查版本已有步骤 → 撞号步骤进版本但被 new_step_ids 排除出阶段 → 显示"未归属"；勾选按 stepId 联动全选；两阶段引用同 ID → id_to_index 折叠 → 同一索引被两个阶段覆盖。**分段转模板同样撞号**（先拼接后全量 ensure 不查已带 ID 的重复）。
- 方案一（根治）：ensure_step_ids 同输入内查重——已带 ID 但与前面步骤撞号时只有第一个保留原 ID，后续视同无 ID 重新生成（stepKey/指纹路径不变，结果稳定）；append_recording_stage 改为 ensure_step_ids(existing+marked) 合并后一次性归一化，阶段引用完整包含全部新步骤；分段转模板自动获得保护。
- 方案三（前置校验）：save_version_stages 循环前检查同一步骤 ID 被多阶段声明，报"步骤 xx 同时被阶段「A」和「B」声明；通常是步骤 ID 重复（多段录制拼接撞号）导致，请先重新保存一次版本步骤再切分阶段"；循环内"索引被重复覆盖"兜底报错附带步骤名与成因提示。
- 存量数据修复：prod v6 撞号版本在编辑器重新保存一次步骤（触发 ensure 重写 steps_json）再重新保存阶段切分即可。
- 测试：新增 test_step_identity_util.py 4 用例 + append 撞号端到端回归 + 阶段前置校验用例；配置任务域+identity 109 用例全过；ruff 通过；纯后端改动部署服务端即可。
- 文档：updates/2026-10-19-config-task-stepid-collision-fix-and-stage-precheck.md 新增；configuration-task.md「从录制追加阶段」小节补撞号自动处理说明。

## [2026-10-19] FIX+FEAT | 阶段保存去掉前端索引口径（根治三次翻车契约）+ 运行记录翻页

- 触发：用户报删除整个阶段后保存仍报"阶段 ware_souce_check 的 stepIds 与 stepIndexes 不一致"，并要求运行记录加翻页。
- 关键发现：当天早些时候两个修复（4c33da96 快照刷新、95cbf572 索引扣减）均为纯前端改动，用户只重新部署了服务端，前端 dist 未重建——这是报错仍在的直接原因；但"前端算索引+后端校验索引"双口径契约已三次踩坑（旧快照/剔除错位/口径漂移），本次根治。
- 根治：StageEditor save() payload 彻底不传 stepIndexes，只带 stepIds+removedStepIds；后端 save_version_stages 本就按"剔除被删步骤后的列表"由 stepIds 单源推导索引（stepIds 为空才回退索引），双口径契约消灭。**必须重新构建部署前端（npm run build:prod）才能生效**。
- 运行记录翻页：TaskRunQueryModel 加 isPage/pageNum/pageSize（isPage 默认 False 完全兼容旧行为）；DAO 抽 build_run_stmt 公共筛选语句；service list_runs_paged 手工 count+分页取 ORM 实体行（坑：AsyncPageUtil.paginate 会把行经 CamelCaseUtil 转 camelCase dict，而 to_run_model 需要 ORM 实体做 BIGINT 字符串化——首次实现踩此坑测试立刻暴露）；两控制器端点 isPage=true 时 ResponseUtil.success(model_content=...) 返回顶层 rows/total/pageNum/pageSize/hasNext；RunRecordTab 加 el-pagination（10/20/50/100，改条数与重置回第一页）。
- 响应结构约定：分页模式下 rows/total 在响应顶层（与工单域分页一致），非 data 包裹；前端 res.rows/res.total 直取。
- 验证：新增 test_list_runs_paged（分页元信息/倒序/翻页/has_next/筛选口径/BIGINT 字符串化）；配置任务域 103 用例全过；ruff 通过；npm run build:prod 通过。
- 文档：configuration-task.md 运行记录描述更新；updates/2026-10-19-config-task-stage-index-single-source-and-run-pagination.md 新增。

## [2026-10-19] FIX | Agent ws 事件处理移出端点循环——修复调试运行三连断连死锁

- 触发：生产任务 2053467369917440 v6 调试三连失败 AGENT_SEND_FAILED(5009)，用户下载服务端日志（app_20261019-2.log）后联合 Agent 本地日志定位到实锤根因并授权实施。
- 根因（死锁链）：ws 端点循环在 receive 循环内直接 await 事件处理→截图产物登记触发 file_stat 探测(30s)→await 期间端点循环不读 socket→Agent 后续截图事件 send 背压挂起→websockets 写锁被占、心跳/pong 停发→服务端 ping 堆缓冲。三种断法同根因：run1 服务端 ping 5s 超时(close 1011)、run2 nginx read_timeout 60s 切断(1006)、run3 Agent 看门狗 90s abort 重连→接管清理取消 Future。file_stat 必然超时=自己等自己（响应只能由停摆的端点循环读出），日志全量"迟到响应写入结果缓存"实锤。
- 修复（module_qtr/controller/agent_controller.py）：新增每 Agent 事件队列+单消费协程（_enqueue_agent_event/_consume_agent_events/_teardown_agent_event_queue，上限 500 满则丢弃告警）；端点循环两处分发改为入队（纯内存操作，永不等待业务处理）；事件单 Agent 按序消费语义不变；disconnect 打关闭标记，旧协程消化完存量自然退出、重连新建队列（直接移除引用会丢尚未启动协程的存量事件——开发期实测发现并改为关闭标记）；白名单收敛为 AGENT_EVENT_KNOWN_TYPES。
- 关键坑：①"await 全是异步协程"不能避免此类问题——阻塞的不是 CPU 而是结构性不读 socket，且 file_stat 响应依赖同一个停止 receive 的循环，构成自等待；②生产日志与 Agent 本机时钟差 7-14s，跨端对时间线必须先校准；③PyInstaller 3.14 包本机 3.11 无法 marshal 解 pyc，字节流扫 zlib 可比对版本常量。
- 验证：新增 tests/test_agent_event_queue.py 5 用例（按序/慢处理不阻塞入队/teardown 不丢存量/重连新队列/队列满背压）全过；agent 域回归 24 用例全过；ruff 过；test_ticket_feishu_event_dispatch_engine 1 失败为既有问题（stash 验证）。
- 部署：无 SQL；观察点=调试运行不再 AGENT_SEND_FAILED、file_stat 不再"迟到响应"。后续建议：Agent 端发送超时/心跳独立写通道、nginx ws proxy_read_timeout 放宽至 ≥90s。
- 文档：updates/2026-10-19-agent-ws-event-queue-deadlock-fix.md 新增。

## [2026-10-19] FIX | 编辑页保存草稿 F.map 报错 + 删阶段带删步骤保存索引不一致

- 触发：改版后用户实测两处报错——编辑页删除分组内步骤保存草稿报 `F.map is not a function`；阶段编辑器删阶段勾选"同时删除步骤"保存切分报"阶段 ware_info 的 stepIds 与 stepIndexes 不一致"。
- 根因一：上轮改版 `saveVersion` 写成 `steps: editorSteps.map(...)` 漏 `.value`（script 中 ref 不自动解包，editorSteps 是 ref），提交即 TypeError，压缩后成 F.map。修复为 `editorSteps.value.map(...)`。
- 根因二：后端 `save_version_stages` 先把 removed_step_ids 从版本步骤列表剔除再校验 stepIds↔stepIndexes 映射（剔除在前校验在后），前端 stepIndexes 按完整列表算，被删步骤之后的索引全部偏大 → 集合不等被拒。修复：StageEditor 对带 removedStepIds 的 payload 按同一口径重算 stepIndexes（完整索引 - 排在前面的被删步骤数）；node 脚本验证前端调整值与后端剔除口径逐项相等。
- 关键坑：**前后端两处各自演化出来的"索引口径"必须逐字对齐**——后端"先剔除后校验"的顺序语义只看代码能发现，前端兜口径时以剔除后的序列为准；ref 在 script 中不自动解包，模板里却会，两处混用是 map/forEach 类报错高频来源。
- 验证：npm run build:prod 通过；索引等价性脚本验证通过；浏览器端到端待用户实测。

## [2026-10-19] FEAT | 版本编辑页改版：完整步骤列表 + 阶段分组头行（可展开/收起）

- 触发：用户反馈三期分组视图"分组后看不到步骤也改不了"——要求步骤列表显示全部步骤、按真实执行顺序排列，归属阶段的可展开/收起，未分组步骤穿插真实位置。
- 语义核实：运行下发（task_run_service 构造 run_case）就是整个 steps_json 按数组顺序执行，阶段只管归属/审批/试跑裁剪——编辑页显示 steps 真实顺序即执行顺序，需求语义成立。
- WebStepEditor（公共组件）新增可选 prop `stageGroups`：displayRows 计算属性按 steps 真实顺序在每个阶段第一个成员前插入 `__isStageHeader` 头行（span-method 整行合并 7/6 列自适应证据列），stageExpanded 按 stageKey 记录展开态、收起只隐藏成员行；15 处单元格/行操作下标从 displayRows 下标换算为真实步骤下标（realStepIndex），序号列按真实顺序编号；不传 prop 时 displayRows 直返 steps，web 用例两使用方零影响。头行样式进共享 web-step-editor.scss。
- VersionDrawer：openEditor 不再剔除已分组步骤（editorSteps 恒为全量），阶段定义作分组元数据传入；saveVersion 直接提交 editorSteps，删 composeFullSteps/stageStepsSummary/stageModeTagType 与 stage-block 样式；删步骤后幽灵引用靠后端 prune_stage_refs_for_version 兜底（既有）。
- 关键决策：分组内步骤直接可编辑=把"编辑能力"还给表格，阶段归属调整仍以「阶段」编辑器为准；头行成员连续性依赖后端重排语义，编辑器内移动分组步骤可能造成成员不连续（不丢数据，收起时非连续成员仍显示）。
- 验证：npm run build:prod 通过；element-plus 2.10.7 fixed 列=sticky 单表实现，与 span-method 合并兼容（源码核实）；浏览器端到端未实测，回归路径写入 docs 更新记录。
- 文档：configuration-task.md「步骤与阶段的分组视图」小节重写；updates/2026-10-19-config-task-editor-full-step-list-with-stage-groups.md 新增。

## [2026-10-19] FIX | 分组视图失效（漏 import）+ 阶段保存 stepIds/stepIndexes 不一致

- 触发：用户报两个问题——版本编辑页步骤列表没有按阶段分组（三期功能"看起来没实现"）；阶段编辑器调整阶段顺序后保存报"阶段 ware_souce_check 的 stepIds 与 stepIndexes 不一致"。
- 根因一：`VersionDrawer.vue` openEditor 调用 `listVersionStages` 但 import 列表漏了它（三期提交遗漏），运行时 ReferenceError 被 `catch {}` 静默吞掉退化为不分组视图；auto-import 只覆盖 vue/router/pinia 不兜底业务 API。
- 根因二：三期新增"保存阶段切分同步重排 steps_json"后，StageEditor 保存时仍用 `props.version.steps`（抽屉列表旧快照）算 stepIndexes；第一次保存重排后快照未刷新，第二次打开阶段编辑器再保存时旧索引与新库序映射集合不相等，命中 `stage_service.py` 一致性校验被拒。
- 修复：VersionDrawer 补 import；StageEditor 弹窗打开时先 `refreshVersionSteps()` 再加载阶段定义（步骤下拉与索引计算基于最新库序），保存成功后再刷新一次（抽屉列表行同步重排后顺序）。
- 关键坑：`catch {}` 兜底"阶段拉取失败退化整表编辑"同时掩盖了代码级 ReferenceError——静默兜底只应用于请求失败语义，编码错误应靠 ESLint no-def 拦截；重排语义落地后所有"按快照算索引"的调用点都要考虑快照过期问题。
- 验证：npm run build:prod 通过；浏览器端到端未实测（需前后端+Agent 环境），回归路径已写入 docs 更新记录。
- 文档：`web/public/docs/updates/2026-10-19-config-task-stage-grouping-and-save-fix.md` 新增；configuration-task.md 无语义变化不更新。

## [2026-10-18] FEAT | 阶段顺序同步重排步骤 + 编辑页分组视图 + 删阶段可选删步骤（三期）

- 触发：用户确认二期方案后追问"重排阶段是否同步重排步骤"——核实 `save_version_stages`/`reorder` 只写 stage_order 不动 steps_json，而执行顺序就是 steps 数组顺序，重排阶段实际没生效（语义缺口）；同时批准编辑页分组视图（阶段块+未分组步骤并存）、删阶段可选删步骤、试跑阶段改下拉。
- 后端：`save_version_stages` 保存时按阶段顺序重排 steps_json（新算法 `_reorder_steps_by_stages`：序列切成头部未分组 + [阶段块,尾随未分组]单元，块移动时尾随间隙跟随前方块；原顺序不变输出恒等）；`StageSplitRuleModel` 加 `removed_step_ids`（保存时校验存在性后从 steps_json 移除）；`StageReorderModel` 加 `reorder_steps`（reorder 路由透传，True 时同步重排并重算 step_range）。
- 前端：VersionDrawer 编辑弹窗步骤区分组视图——顶部阶段块（名称/模式/步骤数/动作概要）+ 下方"未分组步骤"WebStepEditor（打开编辑器时拉 listVersionStages 过滤已分组步骤，保存时 composeFullSteps 拼回完整序列，顺序以后端重排为准）；StageEditor 删阶段改确认框（仅解除归属/同时删除步骤，快照记录被删阶段步骤、排除仍被引用项），保存 payload 带 removedStepIds；RunConfirmDialog 试跑阶段改多选下拉。
- 关键坑：重排算法第一版按"块起点前的未分组"填充，夹在两块之间的未分组步骤被错拉到前方块——修正为"尾随间隙跟随前方块"语义（s1|A|s3|B 重排BA → s1,s4,s5,s2,s3）；测试断言初版写错预期，函数行为以独立脚本三场景验证为准。
- 验证：新增 2 用例（保存切分重排、removedStepIds 删步骤）共 28 用例通过；配置任务全量 102 用例通过；ruff 通过；3 个 Vue 文件 SFC 编译通过。
- 文档：configuration-task.md 新增「步骤与阶段的分组视图」小节（阶段顺序=执行顺序、未分组跟随前方块、删阶段二选一）；changelog 三期小节。

## [2026-10-18] REFACTOR | 调试入口复用运行确认弹窗 + 版本列表调试按钮

- 触发：用户指出自建调试弹窗缺运行参数（已补但与 RunConfirmDialog 形成两份漂移表单），并建议复用运行弹窗 + 列表直接发起调试。
- RunConfirmDialog 加 `debugVersion` prop 进入调试模式：标题/提示/按钮调试语义、版本固定为草稿、增加试跑范围（全部/按阶段勾选）、失败策略默认 continue、提交 debugRun+onlyStageKeys；运行参数与正式运行同源，后续新参数自动对调试生效。
- VersionDrawer：删除自建调试表单与阶段状态；列表 DRAFT 行加「调试」按钮（不进编辑器直接调试已保存内容）；编辑器「保存并调试运行」改为先保存→打开同一弹窗。
- 验证：两文件 SFC 编译通过；后端 100 用例回归通过（纯前端改动）。
- 文档：configuration-task.md（双入口说明）、changelog 补丁二。

## [2026-10-18] FEAT | 配置任务按阶段试跑（调试运行二期，onlyStageKeys）

- 触发：一期草稿调试运行上线当日，用户确认阶段试跑可做（单步试跑因依赖上一步页面状态不做），补充二期。
- 后端：`TaskRunCreateModel` 加 `onlyStageKeys`（去空白去重，仅 debug 放行，正式运行传该字段拒绝）；`_filter_steps_and_stages_by_stage_keys` 统一裁剪"步骤列表+阶段定义"为生效集合（key 不存在/未切分阶段/空阶段均报错不静默），下游步骤快照冻结、运行阶段快照、凭证 seed 合并、证据计划、run_case 下发全部消费生效值；`snapshot_run_stages` 加 `stage_definitions`/`steps_text` 可选入参（未传行为不变），运行阶段 `step_range_json` 按 stepId 重算到生效步骤位置（裁剪后版本全量索引失效）。
- 前端：VersionDrawer 调试改为两段交互——保存草稿 → 拉 `listVersionStages` → 调试选项弹窗（全部阶段/按阶段勾选，选项显示模式与步骤数；未切分阶段提示全量执行）→ 确认发起。
- 边界：只跑选中阶段时页面状态从起始 URL 自然到达，跳过前置阶段可能造成定位差异（用户文档已提示是"前置状态差异"而非定位器问题）。
- 验证：test_configuration_task_run_domain.py 26 用例通过（新增 3 个：正式运行拒绝 onlyStageKeys、未知 key 拒绝、query/write 两阶段裁剪断言下发步骤/快照/阶段快照/证据计划）；配置任务全量 100 用例通过；ruff 通过；4 个改动 Vue 文件 SFC 编译通过。
- 文档：configuration-task.md（按阶段试跑小节）、changelog/2026-10-18-config-task-draft-debug-run.md（二期小节）、configuration-task-domain.md。

## [2026-10-18] FEAT | 配置任务草稿调试运行（trigger_type=debug + 步骤快照 + 草稿删除级联）

- 触发：用户反馈录制转模板后每轮调试都要"复制新版本→编辑→发布→运行"，元素定位反复调整时版本号被调试垃圾刷爆；录制回放救不了（回放原始录制事件，感知不到版本里改过的定位器/变量/断言）。方案讨论后选定"草稿支持调试运行"，并确认阶段试跑可做、单步试跑不做（单步强依赖上一步页面状态，无可靠前提，"失败继续"策略等效）。
- 后端：`TaskRunCreateModel` 加 `debugRun` 开关（model_validator 强制 trigger_type=debug，防伪造）；`_prepare_run` 放行 DRAFT（仅显式 debug_run），正式链路 manual/scheduler 仍要求 PUBLISHED；调试运行创建时把草稿 `steps_json` 冻结进新列 `configuration_task_run.steps_snapshot_json`（迁移 SQL `20261018_configuration_task_run_steps_snapshot.sql`，存量无需回填）；响应模型加 `stepsSnapshot`，运行列表 DAO/Service/Controller 加 trigger_type 筛选。草稿删除（`version_lifecycle_service.delete_version`）级联删除其调试运行 + 运行阶段快照 + 产物引用，正式运行仍阻止删除。
- 前端：VersionDrawer 编辑弹窗加「保存并调试运行」（保存→二次确认→createRun debugRun，默认 failureStrategy=continue 一轮看全失败点）；RunRecordTab 加类型筛选（manual/scheduled/debug）+ 调试标签 + 调试记录禁重跑；RunDetailDrawer 加调试标签与「运行步骤快照」Tab。
- 关键决策：WRITE 审批闸门调试运行照常生效（定位 WRITE 元素也需要调试，但不绕过审批）；调试记录落库保留（不落库看不清上次失败在哪），生命周期靠标签+筛选+随草稿级联删除控制。
- 验证：pytest test_configuration_task_run_domain.py 18 用例通过（含改写后的未发布拒绝用例）；ruff 无新增告警；vite build 通过。
- 文档：configuration-task.md（草稿调试运行小节 + 生命周期表 + 运行执行差异说明）、changelog/2026-10-18-config-task-draft-debug-run.md。

## [2026-10-17] FEAT | 录制回放异步化：回放执行记录落库（二期）

- 触发：一期方案中批准的二期——回放是同步长请求（多步必超时、失败无提示、无执行留档），改造为对齐用例执行与配置任务运行的异步模式。
- 后端：`hrm_web_case_run` 加 `recording_id` 列+索引、`web_case_id` 改可空（迁移 SQL `20261017_web_case_run_recording_replay.sql` 需手动执行）；`replay_recording_services` 重写为两段式——创建 `trigger_type=recording_replay` 执行记录即返回 `webCaseRunId`，`asyncio.create_task` 后台下发给 Agent（timeout_seconds=None），下发失败经 `_fail_replay_run_in_new_session`（独立 SessionLocal）收敛失败终态且仅 RUNNING 时写；事件按 webCaseRunId 经既有路由回退 Web 用例链路 `handle_agent_run_event` 推进。
- 顺带修复：`web_run_error` 分支引用未定义变量 `run_success`（HEAD 既有 bug，error 事件到达即 UnboundLocalError）；同步链路定位回学/元素候选对 `detail` 判空（回放无用例时安全）；stop/cancel、详情查询对回放记录天然兼容已核实。
- 前端：回放弹窗提交后提示"已开始"并关闭（不再同步等结果），公共弹窗加 `replay-started` 事件；执行记录 RunTab 对回放记录显示录制会话名+「录制回放」触发标签，结果载荷兼容列表行 `resultJson` 字符串与详情行 `result` 对象双形态；useRecordingManager 注入 refreshRunTab 联动刷新。
- 验证：test_web_recording_replay_async.py 5 用例通过（DO 可空/recording_id 与 trigger_type 筛选/脏参数兜底）；ruff 对比 stash 基线无新增（F821 由 17 降 16 即修掉的 run_success）；vite build 通过。
- 文档：web_case_use.md（6.4 回放改异步、FAQ 7）、configuration-task.md（回放异步说明）、changelog/2026-10-17-recording-replay-async.md。
- 坑：查询 VO `@as_query` + alias_generator=to_camel 且未开 populate_by_name，测试构造必须用 camelCase 别名（recordingId/triggerType），snake_case 会被静默置 None。

## [2026-10-17] FEAT | 录制来源区分（source 列）与公共录制组件抽取（一期）

- 触发：用户指出用例录制与配置任务录制混在同一录制记录表且无法区分，批准"同表加 source 字段 + 公共组件 + 默认按来源收敛"的一期方案（回放落库异步化留二期）。
- 后端：`hrm_web_recording_session` 加 `source` 列（web_case/config_task 白名单，两端归一、非法值兜底不过滤）；启动链路写入、查询链路筛选；迁移 SQL `20261017_web_recording_source.sql`（已有环境需手动执行）。
- 前端：新建 `components/web-recording/` 四件套（Table/DetailDrawer/ReplayDialog/useDetail）+ recordingSource.js 枚举；`RecordingTab` 改薄壳复用公共表格并插槽注入用例专属动作（expose/emit 契约不变）；配置任务页新增「录制记录」Tab（默认 config_task、无用例列）+ 公共详情抽屉与回放弹窗；转模板/追加阶段下拉默认只列配置录制、加「包含用例录制」开关（选项带 [用例] 后缀）。
- 验证：test_web_recording_source.py 5 用例 + 既有 recording/run 套件 25 用例通过；vite build 通过；SQLite 验证 DAO 白名单过滤与脏参数兜底。dev 库不可达未执行迁移 SQL。
- 文档：configuration-task.md（录制来源区分）、web_case_use.md（10.1.1）、changelog/2026-10-17-recording-source-and-shared-components.md、configuration-task-domain.md（来源区分约束）。

## [2026-10-14] FEAT | 抓包页断点拦截开关外移到工具栏（快速启停）

- 触发：用户要求将 mitmproxy 页「启用断点拦截」设置从弹窗外移到页面，方便快速操作。
- 前提确认：breakpoint_enabled/breakpoint_pattern 均不在 RESTART_SENSITIVE_FIELDS，运行中 save_config 走 update 命令即时生效（MockHandle 每请求实时读 RuntimeConfig），后端零改动。
- 实现（纯前端 `ui_web/static/js/pages/mitm.js`）：工具栏新增「断点拦截」checkbox + 关键字输入框（URL 过滤框左侧）；change 即存、输入防抖 500ms 自动存（走既有 save_config 全量保存）；开关关闭时输入框置灰不清空；config 未加载前 saveBreakpointConfig 空保护；session.breakpointPattern 保存切页草稿，init 以配置值优先恢复；设置弹窗移除两项、保存时保持 config 现值不回写断点字段。
- 验证：node --check 过；后端重启敏感字段与运行时生效链路核对无误。前端真机交互未实测（本地无 pywebview 运行环境）。
- 文档：`web/public/docs/client/mitm-proxy.md`（路径匹配表 + 弹窗说明 + 使用步骤）、`web/public/docs/changelog/2026-10-14-mitm-breakpoint-toolbar-quick-toggle.md`。

## [2026-10-14] FIX | 抓包页中文乱码修复 + Body 编码链与手动编码选择器

- 触发：用户报告 mitmproxy 抓包页请求/响应 Body 中文乱码，仅部分同事电脑复现（用户本机正常），疑似电脑编码设置差异。
- 根因：helper 子进程 stdout 写协议 JSON（ensure_ascii=False 含中文）时未指定编码，写端跟随 Windows ANSI 代码页（GBK 机器写 GBK 字节），主进程读端固定 utf-8 解码 → 整页乱码；开启"Beta: UTF-8"（ACP=65001）的机器恰好掩盖。
- 修复①（方案A）：helper_process.py main() 对 stdin/stdout/stderr 显式 reconfigure(encoding="utf-8", errors="replace")，管道编解码与系统设置解耦。
- 修复②（编码链）：新增 `utils/mitm_body_encoding.py`（纯函数 util），解码优先级 = mitmproxy 内置 infer_content_encoding（BOM→charset 头→HTML meta/XML 声明→类型默认 utf-8→gb2312/gbk 升级 gb18030→latin-1 兜底）→ 失败或含 U+FFFD 时 gb18030→utf-8 兜底 → utf-8 replace 展示；不用本机系统编码参与解码。MockHandle._format_content 改返回 (text, encoding)，FlowItem 新增 request_body_encoding/response_body_encoding 随流量下发。
- 新增（手动重解码）：MockHandle 维护存活 flow 表（原始字节只在 helper 内存），helper 新命令 decode_flow_body（按 request_seq 的行协议请求-响应配对，main() 统一回传 request_seq），MitmApi.decode_flow_body 同步等待 5s 超时；前端 mitm.js Body 卡片右上角编码下拉（自动显示命中编码名 / UTF-8 / GB18030(GBK) / Big5 / Shift-JIS / EUC-KR / Latin-1），仅文本 Body 渲染（二进制编码名为空隐藏），切换后调 decode_flow_body 覆盖本次展示不回写原始推断，按「流量id|阶段」记忆。
- 测试：新增 `client_new/tests/test_mitm_body_encoding.py` 11 例全过（charset 命中/GBK 无 charset 兜底/手动覆盖/非法编码回退/BOM 剥离/二进制判定/重解码链/BOM 优先级）；管道编码端到端验证（GBK 写+UTF-8 读复现乱码、修复后中文完整）；既有套件 108 过、3 个存量失败（agent_file_service 断言 error_code、ticket_ai_result_retry prompt 转义）与本次文件无交集。ruff 新增文件全过（helper_process 存量 F821 tornado 为打包条件导入，未动）。
- 边界：代理停止后历史流量无法重新解码（原始字节随会话释放）；重解码仅运行中流量可用；二进制 Body 不提供编码切换。
- 文档：`web/public/docs/client/mitm-proxy.md` 新增「Body 编码」小节 + 乱码 FAQ；`web/public/docs/changelog/2026-10-14-mitm-encoding-fix-and-selector.md`。

## [2026-10-14] FIX | 定时任务 Cron 表达式 Celery 兼容性修复（0/1 报错 + 周六误跑周日）

- 触发：用户报告定时任务表达式生成器"每小时执行"生成 `0 0/1 * * *`，Celery 解析报 `Invalid weekday literal '0/1'`，任务保存/调度失败。
- 根因：Quartz 迁移 Celery 后生成器未改造。Celery `crontab_parser` 仅接受 `*`、`a-b`、`*/step`、`a-b/step`，"数字/步长"一律抛异常；分/时/日/月四个子组件"从X开始每Y"全生成 `X/Y` 形式。
- 连带发现两个隐藏缺陷：① `result.vue` 预览先判 `-` 后判 `/`，区间步长形式解析出 NaN；② 周字段语义映射错误——UI 键 1=周日…7=周六（Quartz），Celery 0=周日…6=周六，原代码把 7（周六）映射成 0（周日），选"每周六"实际周日执行（前端 `index.vue` 与后端 `_normalize_day_of_week` 同错）。
- 修复：前端生成端改产 `X-上限/Y` 等价形式并兼容反解析；`index.vue` 周字段 7↔6 正确映射；`result.vue` 支持区间步长且周字段按语义 +1 预览。后端 `celery_schedule_parser.py` 新增 `_normalize_step_field`（遗留 `X/Y` → `X-上限/Y`，`*/step` 透传）接入 normalize/parse 全部入口，**存量库中旧表达式不再导致 beat 报错**；周字段 7→6 修正。
- 测试：新增 `server/tests/test_celery_schedule_parser.py`（遗留形式转换/语义等价/周字段映射/非法输入拒绝），连同调度相关既有套件 40 项全过；ruff 过；前端 build:prod 过。
- 边界：秒字段仍拒绝（需用 interval 类型）、带年份 7 位仍拒绝、"周六误跑周日"存量任务修正后会按正确星期执行需知悉。
- 文档：`web/public/docs/about_jobs.md` 新增 Cron 语法说明小节、`web/public/docs/changelog/2026-10-14-cron-expression-celery-compat-fix.md`。

## [2026-10-13] FEATURE | 群消息图片/文件在评论中展示（懒加载流式代理）

- 需求：非文本消息落库保存的 image_key/file_key 能在系统内直接显示/下载，鉴权自动完成，不能拖慢详情页打开（用户明确要求：打开详情页不拼接，评论列表渲染时才加载）。
- 关键实测修正：原假设 resources 接口返回 302 临时链接，实测**直接 200 流式返回文件二进制**（PNG 203KB/zip 16KB 均验证）→ 方案从 302 跳转改为服务端流式代理。
- 实现：新子服务 `service/attachment/ticket_comment_media_url_service.py`（message_type+media_content → resources 参数解析；媒体二进制进程内缓存 30 分钟、单文件 ≤20MB 才缓存）；`TicketSyncNotifyService.request_feishu_resource_stream_async` 通用资源下载；controller `GET /ticket/comments/{id}/media/url` 流式返回（透传 content-type，文件附下载头，权限 ticket:ticket:timeline）；DAO `get_comment_by_id_async` 点查；前端评论组件图片 `<img>` lazy 直显/文件下载链接，src 指向后端接口由浏览器按需触发（详情页零媒体外呼），加载失败占位"原消息可能已被撤回"。
- 鉴权：完全复用消息同步 feishuAuth/groupPush 配置（tenant_access_token 同源），实测 1 个月前图片/2 个月前文件均可获取，零额外配置。
- 性能：首次约 0.5s（外呼飞书），缓存命中 0ms。
- 验证：ruff 改动文件全过（存量 36 告警均在未改动文件）；既有测试 80 项全过；端到端真实图片获取+缓存命中通过；前端 vite build:prod 成功。
- 边界：历史评论（上线前入库）无 media_content，需对账补录补齐（幂等，内容变化触发更新）；群消息媒体无"长期地址"概念，飞书临时链接 24h 过期故永不落库，全部走实时获取+短缓存。
- 文档：`web/public/docs/ticket/ticket-attachment-comments.md` 新增展示小节、changelog 第 8 节。

## [2026-10-13] FIX | 长连接通道 @用户占位符未还原（SDK Mention 模型对象未转 dict）

- 触发：用户发现 INC00002117454 唯一一条长连接实时入库的评论 @用户显示为 `@_user_1` 原文，对账补录的评论 @用户 显示正常。
- 根因：SDK 长连接事件 mentions 是 lark_oapi Mention **模型对象**（非 dict），`build_sdk_event_payload` 原样透传进事件体，下游 `_normalize_message_mentions` 及 `_extract_mention_*` 全部有 `isinstance(value, dict)` 守卫 → 模型对象全被跳过 → `attachments.mentions` 落库为空数组 → 占位符无法还原。存量 bug（非当日改造引入），违反该服务"事件体转纯 dict"设计原则。
- 修复：`build_sdk_event_payload` 新增 `_normalize_sdk_mention`，SDK Mention 模型逐字段映射为 webhook 等价纯 dict（key/name/id.open_id/user_id/union_id/tenant_key）。单测全链路验证 `@_user_1 → @Eddie Chan`，80 项既有测试全过。
- 数据修复：INC00002117454 那条已修复（飞书单条接口回查 mentions + 系统同款逻辑替换 content 占位符 + 同步更新 source_content_hash）。存量排查：6~10 月共 656 条同类占位符评论（mentions 与 content 均未还原，全部有 message_id 可反查修复），批量修复待用户确认。
- 文档：`web/public/docs/changelog/2026-10-13-feishu-ws-dispatch-engine-loop-fix.md` 第 7 节。

## [2026-10-13] DONE | 生产全量补录消息 + 存量 @占位符修复完成（收尾）

- 背景：图片/文件展示与占位符修复功能发布生产后，用户授权"补全所有消息记录；修复存量@占位符"。
- 补录结果：30 天窗口对账首轮 3 群 `fetched=2056, missing=440, created=271, failed=0`；收敛轮 created=0（重复 missing 的 169 条为无法匹配工单/空正文消息，预期）；365 天分段循环 12 段全部 created=0——历史已全覆盖（群数据最老至 2026-06-05 应用入群起点），**补录完成无遗漏**。
- 占位符修复结果：存量 656 条修复 **647 条**（按 message_id 反查飞书单消息 → 归一化 mentions → `_replace_mention_keys_with_names` 替换正文 → 同步更新 content/source_content_hash/attachments.mentions）。
- 剩余 9 条**不可修复已定论**：逐条反查飞书接口全部返回 `body={"content": "This message was recalled"}`——原消息在飞书侧已被发送人撤回，撤回后飞书不再提供 mentions 数据，占位符无法还原。评论正文保留 `@_user_N` 原样。
- 评论时间回填：存量 2060 条已按飞书毫秒时间戳回填真实发送时间，`feishu_thread` 评论 `external_created_at` 无 NULL 残留（总量 2331 条）。
- 临时脚本 `server/scripts/tmp_backfill_and_mention_fix.py` 已删除（用完即删，未入库）。
- 文档：changelog 第 9 节（最终数据）。

## [2026-10-13] FIX | 对账补历史扩展 + 评论时间毫秒字符串解析 + 非文本消息落库

- 触发：用户三连问——对账最多补多久（是否只能 24h）？评论列表时间是入库时间还是消息真实时间？图片消息为什么没保存图片地址（原不支持还是回归）？
- 实测：飞书 `im/v1/messages` 365 天窗口可正常返回（单群 365 天全量分页 2971 条，最老至应用入群起点 2026-06-05），24h 是代码护栏非飞书限制；`page_size=100`+超长窗口组合报 99992402，`page_size=50` 正常（现有代码默认 50 无碍）。
- 改造一（补历史）：`MAX_LOOKBACK_MINUTES` 1440→43200（30天），窗口按单段 2000 条折算**分段循环**拉取（拆 `_reconcile_chat_messages` 复用），单群总量护栏 20000；生产 30 天窗口验证 `fetched=1505, created=788, failed=0`。
- 改造二（评论时间）：入库链路本就优先取消息真实时间（`create_time=external_created_at or now`），但 `_parse_datetime_value` 不支持飞书 list 接口的**毫秒时间戳字符串**（`"1791888455261"`，字符串分支只走 fromisoformat 必败）→ 全部回退入库时间；补纯数字字符串分支。存量 2060 条评论按 source_record_id 回查飞书批量回填 `external_created_at`+`create_time`（限速 8/s）。
- 改造三（非文本消息）：确认**原不支持**（非回归）——text/post 之外 msg_type=image 等被 `empty_message_id_or_text` 整条丢弃；同步/异步两版加 `NON_TEXT_MSG_TYPES`（image/file/media/audio/sticker）占位文本落评论（`[图片]` 等），原始 content JSON（image_key/file_key）存 `attachments.media_content`，不下载不存文件，后续可经 resources 接口现取现用临时链接。
- 用户提出的"文档日期规则"（今天用当前时间/非今天只填日期 0 点）**未采纳实现**：飞书消息自带毫秒级真实时间戳，直接用真实时间比日期规则更准确；该规则仅适用于从文档提取日期的场景（多维表格记录评论已有 00:00:00 规则覆盖）。
- 验证：ruff 全过；相关既有测试 80 项全过；30 天分段对账生产实测通过；回填脚本生产执行（幂等可重跑，NULL 标记跳过不阻塞）。
- 文档：`web/public/docs/ticket/ticket-attachment-comments.md` 修复记录节、`web/public/docs/changelog/2026-10-13-feishu-ws-dispatch-engine-loop-fix.md` 第 4-6 节。

## [2026-10-13] FIX | 对账补录全部失败（发送人字段超长 + 单条失败毒化会话）

- 触发：用户反馈定时对账执行后，工单 INC00002117454 群话题 10 条消息只补回最新 1 条，历史消息没有补回。
- 排查（生产库 + 直调飞书 API）：话题 10 条消息飞书侧全部可拉（10:00-19:00 窗口 112 条）；模拟对账复现实锤——`fetched=115, missing=99, created=0, failed=99`，错误为 `DataError 1406 Data too long for column 'user_name'`，user_name 值为整个 sender 字典字符串。
- 根因（两层叠加）：①对账构造补录事件体时 `str(message.get("sender"))` 把 list 接口的 sender **字典**（`{"id": "ou_xxx", "id_type": "open_id", "sender_type": "user"}`）直接字符串化塞进 open_id → 显示名解析失败回退超长文本 → `ticket_comment.user_name`（varchar(100)）超长 1406；②对账循环复用同一 db 会话，第一条 1406 后会话进入 `PendingRollbackError`，同批次后续消息连锁全部失败（对账"执行完成"但 created=0 failed=99，无任何告警表象）。1 条成功者是实时 ws 通道在修复前恰好收到的消息（熊杰，19:36），与对账无关。
- 修复：新增 `_extract_reconcile_sender_open_id`（dict 形态按 `id_type=open_id && sender_type=user` 提取 id；app 机器人消息返回空回退"飞书用户"；字符串形态历史兼容）；补录循环单条失败后 `await db.rollback()` 隔离，不再毒化后续。
- 验证：ruff 全过；既有 dispatch/comment 测试 20 项全过；修复后生产手动重跑 24h 窗口对账 `fetched=116, missing=100, created=94, skipped=6, failed=0`，INC00002117454 话题 10 条全部补回且发送人（熊杰/李雪/龚浪/黄荣）正确解析为真实姓名。
- 文档：`web/public/docs/ticket/ticket-attachment-comments.md` 修复记录节、`web/public/docs/changelog/2026-10-13-feishu-ws-dispatch-engine-loop-fix.md` 第 3 节。

## [2026-10-13] FIX | 飞书长连接消息入库失败（跨事件循环引擎复用）与表情回复事件报错

- 触发：生产 2026-10-13 16:52 起飞书群消息事件处理全部失败，每条在第一条 DB 查询（`load_sync_config → ensure_param_config_rows`）即抛 `RuntimeError: Task got Future attached to a different loop`，消息不入库仅靠对账补录；同时 SDK 持续刷 `im.message.reaction.created_v1 processor not found` 错误日志。
- 根因：`TicketFeishuEventDispatchService` 在独立线程独立事件循环消费队列，但 `_process_payload` 复用主服务全局 `AsyncSessionLocal`（绑定全局 `async_engine`）。aiomysql 连接与创建它的事件循环绑定，派发循环从全局池取到曾绑主循环的连接时 `pool_pre_ping` 阶段即抛跨循环异常。
- 修复：`config/database.py` 的 `_build_async_engine` 公开化为 `build_async_engine`（每次调用返回独立引擎与连接池，注释写明适用场景）；`start_consumer` 为派发循环创建专属 engine + `async_sessionmaker`，`_process_payload` 改用专属工厂。规则沉淀：**凡在独立事件循环线程中访问数据库的子系统必须创建专属引擎，禁止复用全局 async_engine**。
- 顺带修复：`TicketFeishuEventListenerService` 注册 `register_p2_im_message_reaction_created_v1` 处理器（`_handle_reaction_event`，事件 Data 为平铺结构 message_id/reaction_type.emoji_type/user_id.open_id），仅记 debug 日志不参与业务，解析异常全吞，消除 processor not found 噪音。
- 验证：改动文件 ruff 全过；新增回归测试 `tests/test_ticket_feishu_event_dispatch_engine.py` 3 项（专属引擎实例隔离/主循环占池连接故障现场下派发循环完成真实查询/reaction 处理器吞异常）全过；既有 test_ticket_comment_and_attachment_sync + test_ticket_sync_mapping_boundary 77 项全过。本地 dev MySQL 不可达，跨循环约束经 SQLite 等价覆盖（连接绑定事件循环的语义两驱动一致）。
- 文档：`web/public/docs/ticket/ticket-attachment-comments.md`（修复记录节）、`web/public/docs/changelog/2026-10-13-feishu-ws-dispatch-engine-loop-fix.md`、wiki `flows/ticket-external-sync-flow.md` 步骤 15.2。

## [2026-10-13] FEATURE | 工单状态一句话总结（自动触发 + 手动批量生成）

- 背景：需要工单流转到指定状态（默认关闭）后自动生成"这是什么问题、怎么解决"的一句话总结供人快速了解；评审确认面向人读、不做统计维度，保留手动批量生成。
- 方案：新增子服务 `ticket/service/ai/ticket_status_summary_service.py`（触发判断 `is_auto_summary_triggered_for_sync` / 自动入口 `run_status_change_summary` / 生成落库 `generate_summary` / 批量 `generate_for_tickets`，单次上限 100 逐单独立会话失败隔离）；轻量 AI 新增 `summarize_ticket_status`（输入=标题+描述+根因+方案+最近30条评论，`maxInputChars` 默认 12000 超长按评论尾部→描述尾部截断，支持手动 override Provider/模型/提示词与跳过总开关）；落库=extra_data.status_summary(+meta) + TicketSnapshot(source_type=status_summary) + 消息流 status_summary 记录 + TICKET_UPDATED 事件，无新表无主表新列。
- 触发链：手动流转 `change_ticket_status` 副作用区 `_run_status_change_ai_summary`（与 AI 分类同点）；同步延后/非延后链路在分类后各挂一处；手动接口 `POST /ticket/status-summary/generate` + `GET /ticket/{id}/status-summary`（权限 `ticket:statussummary:generate`，perms.py 注册）。
- 配置：`ticket.sync.automation.statusSummaryConfig`（enabled 默认关 / runOnStatusChange 默认开 / statusChangeTriggerStatuses 默认 [closed] / regenerateOnReTrigger 默认 true / maxInputChars 12000），`TicketSyncAiConfigService.SECTION_DEFAULTS` + 归一化支持列表/数值字段；默认提示词模板 `ticket_status_summary_default`（sys_ai_prompt_template 种子，category=common）。
- 前端：同步自动化页新增「④b 工单状态总结」卡片；详情概览"状态总结"行（展示+生成/重新生成）；列表工具栏「批量生成总结」。详情返回经 `_decorate_ticket_item` 透出 statusSummary/statusSummaryMeta。
- 验证：改动文件 ruff 全过（modules/ticket 存量 36 告警均在未改动文件）；导入链/路由/配置归一化/触发判断 5 断言/上下文截断验证通过；回归 ai_finalize_scene+ai_extract_safety 35、mapping_boundary 60、config 类 117、job_doc_contracts 10、no_defer 1 全过；前端 vite build:prod 成功。
- 边界：触发时异步评论（群消息转评论/多维表格记录评论）可能未到齐，可手动重新生成；生产部署需权限注册+重启加载配置段与模板种子。文档：`web/public/docs/ticket-sync-automation.md` 5.1 节、`web/public/docs/changelog/2026-10-13-ticket-status-summary.md`。

## [2026-10-09] FIX | 定时任务锁续租 + 外部同步插入撞唯一键幂等兜底

- 触发：生产 16:32:31 飞书多维表格拉取入库报 `Duplicate entry 'SCTASK000000386608' for key 'ticket_no'`。时间线还原（app_20261009-2.log）：16:25 批次 job-b8140e94 持锁运行 → 锁 TTL（生产 task 1000008 实测 280 秒）到期自动过期且不续租 → 16:30:35 批次 job-566ee6f7 `set(nx)` 直接成功与前者并发（日志无"并发冲突已跳过"）→ 两批次 16:32:27 同时对同一记录补邮箱（并发实锤）→ 16:32:30~31 双方查重均不可见对方未提交事务、先后 INSERT，后提交方撞唯一键。
- 根因：①任务互斥锁为固定 TTL 不续租（知识库 task-scheduler-domain.md 既有记录），而单批次因逐条同步外呼飞书补邮箱（5~7 秒/条）必然超过 280 秒窗口；②`sync_external_ticket` 查重（`get_ticket_by_no_sync`）与插入（`add_ticket_sync`）非原子，并发窗口内双双判定"不存在"。
- 修复一（锁续租，`module_task/celery_tasks.py`）：锁值从固定 `"1"` 改为 uuid 令牌；心跳线程 `_refresh_task_runtime_state` 新增 `lock_token` 参数，每个心跳周期在校验 `get(lock_key)==lock_token` 后 `expire` 续租——仅锁持有者本人可续，锁被他人持有（记 warning 后停止续租）或已过期（不回写不抢占）均放弃，互斥语义不被破坏；令牌经 `_execute_job_inline` 新增参数从 `execute_registered_job` 传入，`allow_concurrent` 任务不传。附带：当天 15:30/16:20 批次另有 OceanBase 查询超时（2013 Lost connection）失败记录，属独立问题未处理。
- 修复二（upsert 兜底，`ticket_sync_service.py`）：插入路径捕获 `IntegrityError` → `db.rollback()` → 回查 `get_ticket_by_no_sync` → 命中则转 update 路径重放本同步（不写 status_history/sync_import 消息，避免重复创建痕迹），回查为空才向上抛；同步惯例取自 `ticket_ai_analysis_service` 并发提交幂等分支。多层防线：锁续租（主）→ upsert 兜底（锁失效残留窗口）→ 拉取侧 `should_skip_bitable_pull_record` 快照去重（重放场景）。
- 验证：ruff 两文件全过（修 3 处：新增参数 F821、消息行 E501）；`test_celery_job_trace_id.py`+`test_job_doc_contracts.py` 12 passed；同步链路子集（mapping_boundary/automation_reuse/extract_state/group_push_decouple/ai_finalize_scene/store_hints_space）114 passed；`test_no_defer_in_async_dao.py`+`test_post_async.py` 7 passed；mock Redis 运行时验证续租三分支（本人持锁续租、他人持锁不续、过期不回写）与 AST 结构检查通过。未跑全量后端套件。
- 生产配套操作：task 1000008 的 `lock_ttl_seconds=280` 建议调大为 3600（续租机制已消除对 TTL 余量的依赖，但保留合理上限仍是纵深防御）；部署需重启 Celery Worker 生效。
- 文档：wiki `task-scheduler-domain.md`（锁续租语义）、`ticket-domain.md`（upsert 幂等）、`web/public/docs/updates/2026-10-09-task-lock-renewal-and-sync-upsert.md`。

## [2026-10-08] FEATURE | App 工单列表多维搜索与详情页全部字段查看

- 背景：App 工单列表只有关键字+状态/日志AI+排序，无法按外部工单号/人员/模块Code/优先级/项目/时间范围筛选；外部工单号本质是 `ticket_no`（外部同步工单直接用外部编号作 ticket_no），后端 `ticketNo` 模糊查询早已支持但 App 未暴露，且 `keyword` 原不匹配工单编号（placeholder 与行为不符）；详情页字段常显已合适但其余字段（分类/版本/审计等）无处可看。
- 方案：搜索区采用「搜索框 + 横向滚动筛选条 + 更多筛选抽屉」三段式（行数恒定不换行，高频一触直达、低频收抽屉）。后端：`keyword` or_ 链加入 `ticket_no`（异步/同步两处；原 4 个 LIKE OR 本就无法走索引已按行扫描，追加短文本列边际成本可忽略，无性能问题）；`TicketQueryModel` 新增 `reporter_name` 模糊（提单人此前仅 `reporter_id` 精确，与 current_assignee_name/internal_owner_name 对齐）；`TicketSummaryModel` 补齐 `categoryId/categoryName/tags/firstResponseAt/totalProcessSeconds/createBy/createTime/updateBy/updateTime`（service ID 字符串化列表加 `categoryId`，否则 int 直接校验 str 会 ValidationError；顺带修复 web 端 TicketDetailWithList 读 `totalProcessSeconds` 恒 undefined）。App：新增 `ticket-filter-drawer`（外部工单号/项目/模块Code/三类人员，人员语义=选项命中按 ID 精确、搜不到手输姓名按姓名模糊，users/options 403 自动降级；选项首次打开加载一次失败不阻断）与 `ticket-field-viewer`（复用已加载 summary 零额外请求，五组渲染/空值默认隐藏/长文本展开/外链跳转）；list.vue 筛选条改 scroll-x + 行尾「筛选」角标入口，新增优先级弹层与提交时间范围弹层（快捷区间+自定义起止日期）。
- 验证：改动 4 个后端文件 ruff 通过（modules/ticket 存量 36 告警均在未改动文件）；`TicketSummaryModel` model_validate/camelCase 序列化实测通过；app `npm run build:h5` 构建通过。未执行真机人工回归与带库列表接口回归。
- 风险：人员选项接口权限未放宽（`ticket:ticket:assign|workflow:edit`），无权限账号走姓名模糊降级，需 ID 精确普及可后续放宽到 `ticket:ticket:query`；keyword 行为变化对 web 端同步生效（关键字可命中工单编号，预期增强）；接口均为向后兼容扩展。
- 文档：用户说明 `web/public/docs/mobile_app.md`（工单列表/详情章节 + 人员权限 FAQ + V1 范围）、更新记录 `web/public/docs/updates/2026-10-08-app-ticket-search-and-field-view.md`、wiki `concepts/mobile-app-architecture.md` 与 `entities/services/ticket-domain.md` 已同步。

## [2026-10-08] FIX | App「查看全部字段」弹层滚动失效与穿透

- 现象：弹层内容无法向上滑动，手势实际滚动下方详情页。
- 根因：① `.tfv-scroll`（scroll-view）裸 `flex: 1`，flex 子项 `min-height: auto` 被内容撑开，自身不产生内部滚动；② 详情页为页面级原生滚动（列表页 100vh+内部 scroll-view 所以从未暴露），遮罩空白区滑动直接滚页面。
- 修复：scroll-view 改 `flex:1; height:0` 定高；遮罩 `@touchmove.stop.prevent` + 内容区 `@touchmove.stop` 隔离；详情页模板首节点加 `<page-meta :page-style="fieldViewerVisible ? 'overflow:hidden' : ''">` 锁页面滚动（覆盖滚动到顶/底的链式穿透）。
- 验证：`npm run build:h5` 通过，uni-page-meta 已编入详情页包；真机手感待确认。记录见 `web/public/docs/updates/2026-10-08-app-ticket-search-and-field-view.md` 修复记录。

## [2026-10-08] FIX | page-meta 页面滚动锁关闭后不还原，导致详情页无法滚动（回退）

- 现象：「查看全部字段」弹层关闭后详情页永久无法滚动；未打开过弹层则正常。
- 根因：上一修复用 `<page-meta :page-style="fieldViewerVisible ? 'overflow:hidden' : ''">` 锁页面滚动，但 uni-app page-meta 的 page-style 置空串不会清除已应用的 overflow:hidden，弹层一开页面就锁死。
- 处理：回退 page-meta；链式穿透改由弹层内部滚动器自身承担——`.tfv-scroll :deep(.uni-scroll-view) { overscroll-behavior: contain }`，只作用于弹层滚动器、不碰页面样式。touchmove 拦截与 scroll-view 定高（`flex:1; height:0`）两层修复保留。
- 教训：uni-app page-meta 的 page-style 是单向应用、删除样式不可靠，不要用它做「开时锁、关时还原」的临时锁定。
- 验证：build:h5 通过；产物确认 uni-page-meta 已移除、两条 CSS 规则正确；弹层滚动用户已确认恢复，页面滚动恢复待复测。

## [2026-10-08] FEATURE | App 新增 QTR 定时任务管理（共用页面双作用域复用）

- 背景：App 已有系统级定时任务管理（/monitor/job/*，owner_type=sys），QTR 业务定时任务（owner_type=qtr）无移动端入口；后端 /qtr/job/* 早已存在（web 端「QTR-定时任务管理」同源，链路 qtrJob_controller → module_hrm/service/job_service.py（OWNER_TYPE=qtr 门面）→ CeleryJobService 共用实现），纯前端接入即可。
- 方案：与系统级任务共用页面 + `scope=qtr` 页面参数——两个作用域后端共用同一套 camelCase VO（module_task/celery_job_vo.py）接口形态一致，页面 onLoad 解析 scope 后装配对应 API 集（函数签名一一同构），模板/交互零改动复用；goLog 透传 scope，uni.setNavigationBarTitle 动态改标题「QTR任务/执行日志」。差异三点：数据范围（全部端点 GetDataScope(owner_user_id/owner_dept_id) 过滤 + 仅 owner_type=qtr）、权限码（列表/日志 qtr:job:list、详情与运行中快照 qtr:job:query、启停 qtr:job:edit 与系统级 changeStatus 不同、执行与取消/终止 qtr:job:run）、菜单入口按 qtr:job:list 显隐。
- 改动：新增 app/src/api/qtrJob.js（8 个接口封装）；pages/job/list.vue 与 log.vue 双作用域改造（调用点收敛 jobApi.*/logApi，默认 scope=sys 行为不变）；constants 新增 ROUTE_QTR_JOB_LIST；ticket/list.vue 菜单加「QTR任务」项（hasPermi('qtr:job:list')）。无后端改动。
- 验证：npm run build:h5 通过；grep 自查无残留裸 API 调用；权限码/请求体字段对照 qtrJob_controller.py 与 celery_job_vo.py 核对。未做真机联调（需测试账号绑定 qtr:job:* 权限后回归）。
- 风险：QTR 任务数据权限过滤为服务端行为，App 不提示，用户看不到他人任务需以角色数据权限口径解释；裁剪范围与系统级一致（任务增删改/日志清理/worker-check 留 web 端）。
- 文档：用户说明 web/public/docs/mobile_app.md（菜单六项/QTR 任务章节/FAQ/版本范围）、更新记录 web/public/docs/updates/2026-10-08-app-qtr-job-management.md、wiki concepts/mobile-app-architecture.md 已同步。

## [2026-10-08] FIX | 定时任务详情弹层滑动穿透（同「全部字段」模式修复）

- 现象：任务详情弹层内滑动实际滚动下方任务列表页。
- 根因：`picker-body`（普通 view + max-height/overflow-y:auto）内容超长时内部滚动不可靠，页面为页面级原生滚动，手势直接落页面滚动；短内容弹层则因无滚动区同样带动页面。
- 修复（app/src/pages/job/list.vue）：详情弹层 body 改 `detail-body`（80vh 定高 flex 列）+ 键值列表包 `scroll-view`（`flex:1; height:0` 定高）+ `:deep(.uni-scroll-view){overscroll-behavior:contain}` 阻断链式穿透；4 个弹层统一遮罩 `@touchmove.stop.prevent` + 内容区 `@touchmove.stop`。与 ticket-field-viewer 同一修复模式，可复用。
- 验证：build:h5 通过；产物确认 2 条 CSS 规则 + 8 个 onTouchmove 处理器编译到位；待真机复测。
- 备注：同类隐患排查——工单详情 AI 任务详情弹层内部区块已有 max-height 定高滚动，body 链式穿透暂未反馈，遇反馈按同模式处理。

## [2026-10-08] FIX | 用户/角色控制器漏 await 导致部门树加载失败修复

- 触发：Web 端进入系统管理→用户管理报 `[TypeError("'coroutine' object is not iterable"), TypeError('vars() argument must have __dict__ attribute')]`，部门树加载失败。根因：异步化阶段3b（6c2b62b0）把 `DeptService.get_dept_tree_services` 改为 async，但 `user_controller.py:48` 与 `role_controller.py:32` 两处调用漏加 `await`，协程对象直接进 `ResponseUtil.success` 的 `jsonable_encoder` 序列化崩溃。
- 排查扩展：全量扫描控制器层 service 调用未带 `await` 的点，同批异步化另漏 3 处（`role_controller.py:235` `add_user_role_services`、`:253`/`:271` `delete_user_role_services`，运行时会以 `'coroutine' object has no attribute 'is_success'` 形式暴露）；`post_controler.py:113` `export_post_list_services` 为同步方法，排除误报。
- 修复：5 处全部补 `await`，零其他逻辑改动，接口契约无变化。
- 验证：修复后复扫无遗漏；两文件 `ast.parse` 通过；ruff 无新增问题（`user_controller.py` F811 函数重定义为存量，stash 对比 HEAD 确认）；起服浏览器回归未执行（本地无运行环境），建议部署后回归用户管理页部门树与角色管理-分配用户弹窗。
- 教训：分域异步化改造时须对被改 async service 的全部调用点做静态核对，漏 `await` 的协程对象往往到序列化边界才报错，报错信息与真实根因相距甚远。
- 文档：`web/public/docs/updates/2026-10-08-system-user-role-dept-tree-await-fix.md`。

## [2026-10-07] FIX | 工单基础信息群推送与 AI/日志状态解耦 + 日志拉取失败收敛

- 触发：生产工单 INC00002088727（bitable_pull，revision=2）未发工单基础信息群消息。根因链：自动化创建日志拉取成功时把 `ai_analysis` 步骤标记 queued（via=log_pull_auto_ai，等拉取成功后提交 AI）→ 拉取轮询外部平台超时失败，失败路径不收敛，AI 任务从未创建 → `resolve_ai_pending_state` 把 queued 判为"AI 处理中"，`publish_status=processing_ai` → 自动群推送被 `publish_ready` 闸门（`send_auto_group_message_once` 内"同步数据未发布就绪"分支）无限期拦截，pending 拉取自愈走同一判定同样被拒，内网拉取一并阻塞。
- 改造一（解耦，核心）：`finalize_publish_state_after_post_process` 在 AI pending 时不再提前 return，`publish_ready` 只保留给内网 pending 拉取；`send_auto_group_message_once`/`send_group_message_for_ai_reply` 删除 publish 就绪检查。入库满足条件（范围/场景/条件表达式）即推送，AI 终态补发对新工单变 no-op、对历史卡住工单仍有效；AI 终态回调多一次自然重试，回帖锚点更早建立。
- 改造二（收敛）：新增 `TicketLogPullAiConvergenceService.converge_after_pull_failure`，在 `_fail_record`（覆盖轮询超时/外部失败/内容超限/重启清理 5 个调用方）与 `_process_submit`/`_process_download` 异常兜底接入；四重前置条件（automation 来源+autoAI 快照、queued+log_pull_auto_ai 标记、无活动 AI 任务、无其他存活自动化拉取）全部满足才把 `log_pull`/`ai_analysis` 置 failed 并恢复发布状态。手动拉取失败绝不收敛，AI 任务在跑绝不收敛（防止并发手动/自动拉取互相误伤）；不取消进行中拉取、不降级触发无日志 AI。
- 结构：`mark_automation_step`+`_json_safe_value` 从 `TicketSyncAutomationService` 下沉到新增 `modules/ticket/util/sync_state_util.py`（log_pull 收敛链路需复用，而自动化服务模块级依赖 log_pull 服务，反向导入成环）；automation_service 22 处调用点同步更新，无旧入口残留。
- 验证：新增 `tests/test_ticket_sync_group_push_decouple.py` 14 用例全过；存量 `test_ticket_sync_automation_reuse.py`（3 处 monkeypatch）、`test_ticket_sync_ai_extract_safety.py`（1 处直调，揪出 `_json_safe_value` 漏拷 datetime 分支）引用同步更新；工单域全量子集 549 passed/0 failed（test_post_async 6 个组合运行 sqlalchemy error 为存量基线，单跑通过）；改动文件 ruff 全过。
- 遗留：存量卡住工单需手动提交 AI 分析解卡补推（不添加运行时自愈，遵用户要求）；文档 `web/public/docs/ticket-sync-automation.md`（发布状态/自动 AI/排障 Q6）与 changelog 已同步。

## [2026-10-07] FIX | 相似工单向量过期无法自愈，补全自动刷新机制

- 背景：生产 3321 条有效工单中 316 条向量过期、125 条从未生成，详情页长期提示"当前工单向量已过期"且无任何自愈路径。根因叠加：2026-09-30 异步化改造（阶段3c-4批4）切相似查询到异步链路时移除了补偿刷新（当时 vectorize_ticket_async 未落地），异步零件后补齐却没接回，而唯一的同步补偿链路（详情 bundle）已无前端调用方成为死代码；AI 分析完成写 analysis_summary、手动翻译写 ai_translation 均改变向量文本但落库后不刷向量（自动分析工单入库后必然过期）；手动保存反而在事务内联同步调外部 Embedding 拖慢保存。
- 方案：新增 `TicketVectorRefreshService`（线程池+独立会话，与案例索引同模式）统一"内容变更提交后刷新向量"：查询补偿（异步链路 missing/stale 时 await vectorize_ticket_async 后查询，失败回落提示下次重试）、AI 分析两处落库 commit 后投递后台刷新、手动翻译 commit 后内联异步刷新、手动保存 commit 后按 manualUpdate 场景投递后台刷新。删除死代码：bundle 相似部分、同步版 search_similar_tickets_by_ticket/get_ticket_embedding_context/get_similar_tickets/get_messages_services、前端无引用 getTicket/getTicketDetail。缓存修正：missing/stale/error 不写相似结果缓存（原代码与注释矛盾，会挡住补偿重试）。新增每日兜底定时任务 `rebuild_ticket_similarity_embeddings`（全量哈希幂等）。
- 验证：pytest tests/ -k "ticket" 441 通过（补偿/缓存测试移植到异步链路）；ruff 592 与基线一致零新增；全库 grep 无被删方法残留引用；生产只读扫描确认 316 stale 样例全部为"工单内容晚于向量"，根因链路成立。
- 风险：查询补偿把外部 Embedding 调用引入 stale 工单首次打开路径（正常百毫秒级，外部服务故障时有 catch 兜底回落提示，不可接受可降级为投任务）；后台线程刷新在进程重启时丢失，由每日兜底任务与下次查询补偿收敛；每日兜底任务需在定时任务管理页面手动配置后才生效。
- 文档：用户说明 `web/public/docs/ticket_similarity.md`（新增"向量自动刷新"章节）、更新记录 `web/public/docs/changelog/2026-10-07-ticket-similar-vector-auto-refresh.md`、wiki `flows/ticket-similarity-case-flow.md` 与 `entities/services/ticket-domain.md` 已同步。

## [2026-10-06] FEATURE | App 日志拉取按路径参数示例选择（对齐 web）

- 背景：web 端「发起日志拉取」按路径时提供「参数示例」下拉（平台配置 ticket.logPull.parameterExamples，随 vendor-store-options 接口 data.parameterExamples 返回，元素 {name, value}），选中填入 path；App 端缺失，仅手输框。
- 实现：detail.vue 发起日志拉取弹层——loadLogPullVendorOptions 顺带保存 parameterExamples（同一次响应、同缓存，零额外请求）；拉取方式=按路径且示例非空时在 path 下展示「参数示例」searchable-select（复用既有组件，allow-create=false 对齐 web 无手输语义，label=「name：value」）；选中经 onParamExampleChange 填入 path（覆盖语义同 web）；onDataTypeChange(1/2) 切数据类型时清示例选中态、保留 path（对齐 web watch commandDataType）；openLogPullPopup 打开时重置选中态避免 prefill 后回显不符。
- 口径：示例为空/接口失败不显示选择器（同 web parameterExampleOptions.length 条件）；选中态仅回显用，path 以输入框为准，手改 path 后选择器仍显示上次选中（web 同行为）。
- 验证：npm run build:app 通过，产物确认 parameterExamples 提取与「选择参数示例」面板已编译；真机选择交互待人工验收。
- 风险：无后端改动；searchable-select maxCount=50 渲染上限，示例超 50 条超出不展示（组件既有行为）。
- 文档：用户说明 mobile_app.md「发起日志拉取」已同步，更新记录 updates/2026-10-06-app-log-pull-path-parameter-examples.md。

## [2026-10-06] FEATURE | App 文本长按选择复制与关键内容一键复制

- 背景：App（uni-app）各页面文本均以默认 `<text>` 渲染，`selectable` 默认 false 且全工程未开启过，也无任何 `@longpress` 处理，长按文本无任何反应，工单编号/描述/评论/AI 结果等无法选择复制。
- 方案（用户确认方案 A：原生选择 + 一键复制组合）：①内容型文本加 uni-app 官方 `selectable` 属性——detail.vue 10 处（工单编号/标题/描述原文译文/评论/协同消息/日志拉取参数与错误/AI 任务错误/AI 详情提示词·原始输出·分析结果）、mine.vue 2 处（服务器地址）、settings.vue 2 处（服务地址/账号），零 JS 逻辑；②长段落补「复制」按钮走 `uni.setClipboardData`——描述区按当前 Tab（原文/译文）复制（copyDescription，空内容提示不复制占位文案）、AI 详情三大区块标题行加复制按钮，共用 copyText（成功提示依赖框架自带 toast，App/H5 `showToast` 默认 true 已源码确认，不叠加自定义 toast；失败 warn+提示）。
- 两端落地确认：H5 端为组件 prop（`userSelect || selectable` 均生效，uni-h5 源码）；App-vue 编译为 `uni-text[selectable]{cursor:auto;-webkit-user-select:text;user-select:text}` 框架样式（dist 产物 app.css 确认），长按走 WebView 原生选择菜单。手势无冲突：内容文本块均无 @click；AI 任务列表行整行 @click 与长按选择是不同手势互不触发。
- 验证：`npm run build:app` 通过；产物 app-service.js 确认 selectable 落入 vnode、4 个复制按钮 onClick 接线、setClipboardData 2 处（新增 copyText + 原有链接复制兜底）。真机长按交互待发版后人工验收（本机无 Android/iOS 运行环境）。
- 风险：iOS 个别版本长按选择菜单 UI 有差异（复制按钮为整块复制兜底）；后续发微信小程序端需给 text 补 `user-select` 属性。
- 文档：用户说明 `web/public/docs/mobile_app.md`（新增「文本选择与复制」章节），更新记录 `web/public/docs/updates/2026-10-06-app-text-select-copy.md`。

## [2026-10-03] FIX | 工单描述翻译存储口径收敛：description 只存原文，向量化自建双语索引

- 背景：工单详情页频繁提示"当前工单向量已过期"。取证 INC00002071800（2026-10-02）：首拍翻译把"原文+【AI翻译】+译文"拼接（492 字符）写入 description 并生成向量（hash 6d2f17724969，textChars=607），5 分钟后外部同步回写用表格纯原文（278 字符）覆盖 description，向量瞬间过期，当拍尾部重算（393 字符）才自愈。根因是 description 存在两个写入方、两种语义：翻译链路视其为"双语展示字段"，同步回写视其为"表格原文镜像"；向量化直读该漂移字段导致哈希不稳定。生产数据画像：3129 有效工单，164 条含拼接标记、2231 条 extra_data 已有 origin_description、2069 条曾被回写覆盖为纯原文。
- 实现：按用户确认的口径收敛——description 只存原文。①翻译服务（ticket_light_ai_service 同步/异步）返回纯译文，删除 combined_text 拼接；②三个写入方（sync_post_process 延后翻译、ticket_service 手动新增/编辑自动翻译、手动翻译按钮）不再写 description，译文仅写 extra_data.ai_translation 并补写 ai_translation_source_hash（查重唯一依据）；③build_ticket_text 在 description 段自建"原文+\n\n+【AI翻译】+\n\n+译文"（仅索引用），与旧拼接字节级一致；④hybrid 关键词评分补拼译文；⑤读方兼容全部移除（用户明确"不要为兼容而兼容"）：resolve/详情组装/编辑原文/AI 分析上下文/知识提炼/测试上下文/手动创建后处理的 origin_description 读点全部直读 description，has_successful_ai_translation 简化为仅依赖 source_hash（无哈希存量译文按未翻译处理重翻自愈），_extract_ticket_origin_description 删除，主入库与延后两条链路停写 origin_description。存储迁移与 origin_description 清理同日执行完毕。
- 踩坑：①测试用 SimpleNamespace 模拟 Ticket 无 extra_data 属性，新增读取须用 getattr 防御（两处修正）；②编辑接口变量整理时误删 message 赋值行，需立即回读修复；③pytest 全量跑出现 6 个 test_post_async ERROR 为既有测试间状态污染（单跑通过、stash 对照无改动同样复现），不纳入基线 diff；④删 origin 读点后 F841 未使用变量需同步清理。
- 验证：迁移 SQL 执行 164 行、残留 0、抽验含 2 条缺口工单还原正确；origin_description 清理执行 2232 行、残留 1 条为已删除工单、译文 2232 条完整保留；hash 字节级一致性——新自建文本与生产首拍向量完全吻合（607 字符、6d2f17724969），回写覆盖场景前后哈希稳定；ruff 全过；pytest 剔除既有污染后与基线完全一致零新增。
- 风险：①极少数"有译文但缺 source_hash"的历史数据（理论不存在）会在下次同步翻译时重翻一次自动补齐，一次性自愈；②向量重建若未按 strip+固定分隔符对齐会触发 2231 条一次性重算，实现已对齐规避；③AI 分析写回 ai_analysis 后仍无向量刷新（另一独立缺口，待后续处理）。
- 文档：changelog/2026-10-03-ticket-description-translation-storage-normalization.md；用户说明 ai_ticket_light_ai.md 4.3 翻译规则已同步。

- 背景：.env.prod 暴露两个异步化改造遗留问题。①凭证刷新定时任务 `with AsyncSessionLocal()` 同步持有异步会话，`AsyncSession` 无同步 `__enter__`，任务一触发即 AttributeError；排查确认同款破损写法共 4 处（refresh_credentials、cleanup_configuration_task_resources、recover_configuration_task_runs、trigger_configuration_task_run），其余 3 处属未到期潜伏故障。②手动翻译接口 async 服务把 AsyncSession 传入同步轻量 AI 翻译链路，`load_section` 内 `db.query(SysConfig)` 崩溃；且同步 commit/rollback 在 AsyncSession 上返回未 await 的 coroutine（静默无效）。影响面确认：轻量 AI 其余调用方全部在同步域传同步会话，仅手动翻译一个入口破损。
- 实现：①4 个任务函数改 `async def` 协程注册——执行器 `_execute_job_function` 本就兼容 awaitable（自动 asyncio.run），`async with AsyncSessionLocal()` + await 使异步会话生命周期落在同一事件循环；顺带清理不再使用的 asyncio 导入。②手动翻译对齐 `create/update_ticket_with_independent_session` 既有惯例：对外 async 签名不变，内部 `run_in_threadpool` + 独立同步会话走 `get_ticket_by_id_sync`/同步翻译/`update_ticket_sync`/add_event_sync/commit/`get_ticket_detail_services_sync` 完整事务；副作用收益是同步模型 HTTP 调用移出事件循环不再阻塞其他请求。
- 踩坑：AsyncSession 同步调 commit/rollback/flush 返回 coroutine 不报错但静默不生效（实测确认），比 `with __enter__` 直接崩溃更隐蔽；排查此类问题不能只看异常点，要按"异步会话被同步 API 触碰"全链路扫。
- 验证：4 任务键注册且 iscoroutinefunction=True；stub 服务经真实 `_execute_job_function` 驱动跑通（异步会话 SELECT 1 成功）；手动翻译真实工单端到端成功（AI 调用、描述替换含【AI翻译】标记、原文保留、extra_data 落库确认）；ruff 通过（仅剩 1 个既有 E501，stash 验证无关）；test_configuration_task_schedule 6 passed、mapping_boundary -k config 5 passed、1 个既有失败 stash 复跑确认与本次无关。
- 风险：4 个定时任务待下次真实调度周期完整确认；async 方法内裸 commit（工单服务约 20 处）依赖 async_get_db 兜底 commit 才未暴露，属阶段6清理范围建议后续统一排查。
- 文档：changelog/2026-09-30-prod-async-session-misuse-fixes.md。

## [2026-09-30] FEATURE | 大数据查询预校验升级：本地语法解析（sqlglot Spark 方言）

- 背景：格式预校验只能拦多语句/非只读关键字，`FROM` 拼成 `FORM`、括号不配对等语法错误仍要打到 Unidata 才报（慢、信息是引擎风格）。方案 A（用户选定）：后端本地语法解析，不调上游。
- 实现：依赖新增 `sqlglot==30.22.0`（纯 Python 零传递依赖，部署需 uv sync）；`ensure_parseable_sql` 用 dialect=spark 的 `parse_one` 校验，ParseError 转 ValueError（剥 ANSI 转义——sqlglot 报错文本混有 ESC[4m 高亮、直接透传浏览器乱码——压单行、截断 300 字，自带 Line/Col 位置）。校验顺序：白名单格式 → 语法解析 → build_source_client（fail-fast 不解析凭证）。前端零改动：错误走统一业务提示链路。
- 探针先行：先实跑 17 个边界用例确定 sqlglot 真实行为再写测试预期——`FORM` 拼错/不完整/括号/悬空 WHERE 均可拦；`SELECT FROM t`、`SELECT id name FROM t` 这类宽松写法不拦（宁漏判不误杀，测试固化为预期行为）；EXPLAIN/SHOW CREATE TABLE 走 Command 回退解析、正常放行。
- 验证：`test_unidata_sql_guard.py` 扩到 10 用例（合法 Spark SQL 10 例全放行、5 例语法错误全拦且无 ANSI、宽松用例不拦截），unidata 域 23 用例全过；ruff 通过。纯后端变更，无需前端构建。
- 风险：sqlglot 与真实 Spark 语法存在差异，可能极少数误报或漏报（漏报无害、误报可按 dialect 调整）；语义错误（表/列/权限）本地不可判，后续可选 EXPLAIN 预检补齐（每次多一轮上游往返，未做）。
- 文档：用户说明 `web/public/docs/unidata_query.md` SQL 约束节、更新记录 `2026-09-30-unidata-syntax-parse.md`。

## [2026-09-30] FIX | 大数据查询导出 CSV 被前端误判为错误响应

- 背景：用户反馈导出 CSV 提示「导出失败」，DevTools 里多次 export 请求响应预览都是完整 CSV 文本（后端实际成功返回文件）；导出 Excel 正常。
- 根因：`exportResult` 判断错误响应的条件是 `blob.type === 'application/json' || blob.type.startsWith('text/')`（从工单导出 xlsx 场景复制的判错写法），而 CSV 响应类型是 `text/csv` 命中 `text/` 前缀，被当成错误体去 JSON.parse 后抛「导出失败」；Excel 类型 `application/vnd...sheet` 不含 `text/` 所以未踩中。
- 修复：判错只认 `application/json`（已核实后端 ResponseUtil.failure 统一 JSONResponse）；非 Blob 兜底封装补齐与格式一致的 type（CSV `text/csv;charset=utf-8`）。后端无需改动（attachment + text/csv 响应正确）。
- 验证：`npm run build:prod` 构建成功（期间构建失败一次，为并行会话新增 qrcode 依赖而本地 node_modules 未同步，`npm install` 后恢复，与本修复无关）。
- 风险：若后端未来以 text/plain 返回错误会被当文件保存——当前后端无此路径。
- 文档：更新记录 `2026-09-30-unidata-csv-export-type-fix.md`。

## [2026-09-30] FEATURE | 大数据查询界面第一阶段优化（UI/UX 报告落地）

- 背景：用户提供外部 UI/UX 分析报告（6 个问题 + 4 阶段计划），按其建议先做第一阶段「布局优化 + P0 快赢」，收敛四项：①编辑器/结果区可拖动分隔（含折叠 + localStorage 记忆，v-if 重挂代替 v-show 规避隐藏容器下 ace 尺寸为 0 的问题）；②顶部配置栏收敛（统一 small 控件、数字输入去加减按钮、长文案改 ？图标 tooltip）；③左树标签降噪（stable 常态不显示，仅 gray 层显示）；④结果表格增强（表头排序、双击单元格复制、表头两行式弱化类型）。
- 实现：index.vue（split-bar mousedown 拖动 + document 级 mousemove/mouseup，高度 clamp 120~卡片可用高度-170，持久化 `unidata.sqlEditor.height/collapsed`；工具栏 tooltip 用 el-button string-icon 保证图标注册兼容）；QueryResultTable.vue（el-table-column sortable 客户端排序、@cell-dblclick + navigator.clipboard 复制、#header 两行式插槽）。
- 验证：`npm run build:prod` 构建成功（exit 0）。纯前端变更。
- 风险：拖动上限按卡片 body 高度估算（预留 170px），极端小屏下结果区最小空间由 clamp 兜底；双击复制依赖 clipboard API（https 环境可用，失败有提示）；列宽拖动调整 el-table 原生不支持，列入第二阶段。
- 文档：用户说明 `web/public/docs/unidata_query.md`（树降噪/拖动分隔/结果表格节）、更新记录 `2026-09-30-unidata-ui-phase1.md`。

## [2026-09-30] FEATURE | 大数据查询界面第二/三/四阶段优化（用户批准全量落地）

- 范围：第二阶段查询体验 + 第四阶段效率增强 + 第三阶段视觉统一（页内）。多 SQL 标签页未做（需编辑器状态多实例化，现有「选中执行+历史+常用 SQL」已覆盖多语句工作流，待真实需求立项）。
- 查询体验：`sql-formatter@^15.9.0` 格式化（Spark 方言，失败提示不改内容）；Ace 补全器改造——自定义补全器**前置合并**（业务词=已加载树节点 库/表/字段+类型标注、关键字兜底，保留 language_tools 默认文档词/片段补全器，补注册 snippets/sql）；结果列宽拖动用 el-table 原生 header-dragend + localStorage 按列名持久化（组件内自持）；树过滤升级为库名/表名/字段名（含类型）全类型匹配；树右键菜单（复制名称/表全名/表.字段/插入模板，列节点沿 Node.parent 链找表）。
- 效率增强：本机查询历史（localStorage `unidata.queryHistory`，最近 200 条：SQL/时间/状态/行数/耗时/数据源/失败原因），QueryHistoryDialog 支持回填/复制/清空；sqlglot 语法错误自动 markError 到编辑器对应行（setAnnotations + gotoLine），每次执行前 clearErrorMarkers。
- 视觉统一：sql-actions 按钮间距交 flex gap（去 el-button 级联 margin）、结果表头浅底、右键菜单用 EP 弹层变量。
- 验证：`npm run build:prod` 构建成功（exit 0，两轮）。纯前端 + package.json。
- 风险：sql-formatter 对个别 Spark 特有写法可能解析失败（有 try/catch 提示，不改内容）；补全词只含已展开的树节点（懒加载边界，属预期）；双击复制/列宽记忆依赖 clipboard API 与 localStorage。
- 文档：用户说明 `web/public/docs/unidata_query.md`（各功能节）、更新记录 `2026-09-30-unidata-ui-phase234.md`。

## [2026-09-30] FEATURE | 大批量导出（>1万行）：COUNT 前置 + ROW_NUMBER 分批 + CSV 分片打包 ZIP

- 背景与决策（用户拍板）：行数上限 **100 万**、仅 CSV 且**拆分多 CSV 打包 ZIP**（10 万行/文件）、全局并发 1、产物保留 24h、重启中断标失败、**COUNT 前置**（用户要求：先查总行数再合理分批）。
- M0 探针（关键结论）：COUNT 包装 ✅；UAT 引擎（老版 Spark）**不支持 OFFSET / Hive 双参 LIMIT / `SELECT * EXCEPT`**（ParseException），`ROW_NUMBER() OVER ()` 缺 ORDER BY 被拒；**全列 ORDER BY 在 64M 行无过滤大表超时（>180s）**；带 dt 过滤后单列 `_unidata_id` 排序、全列排序、聚合 SQL 分页全部 ✅。定案：首批 LIMIT 1 取列 → 后续批 ROW_NUMBER 分页（优先 `_unidata_id` 单列排序，否则全列排序）；大表必须带过滤条件（对话框与文档双提示）。
- 后端：新表 `unidata_export_task`（PENDING/COUNTING/RUNNING/COMPLETED/FAILED/CANCELED；total_rows/exported_rows/batch_no/total_batches/file_path）；`unidata_batch_export_runner.py` 执行协程（Semaphore(1) 串行、凭证/网关客户端每任务构建一次、COUNT→分批→流式写分片→ZIP→清理、批次边界响应取消、进度独立短会话推进）；`unidata_batch_export_service.py` 创建（预校验+单用户单任务+惰性清理过期产物）/我的任务/取消（归属校验）/下载；`util` 新增 build_count_sql/build_first_batch_sql/build_paged_batch_sql、normalize_export_cell 转公开；server.py 启动钩子把遗留任务标 FAILED；4 个路由（创建/我的/取消/下载 ZIP FileResponse）。产物目录 `{server}/data/unidata_export/`（对齐 data 目录惯例）。
- 前端：「导出」收敛为下拉（已加载结果 Excel/CSV 即时导出 + 大批量导出 + 导出任务）；`BatchExportDialog.vue` 发起表单（SQL 预填/格式/目标行数/截断勾选/双警告）+ 我的任务（进度条 5s 轮询、完成/失败 ElNotification、下载/取消/回填）。
- 验证：新增 `tests/test_unidata_batch_export_service.py` 12 用例（分批 SQL 构建、创建约束/预校验/单任务约束、取消归属与状态、下载校验）全过；unidata 域 53 用例全过；ruff 通过；`npm run build:prod` 成功；整应用导入冒烟确认 4 条新路由注册。探针期间本地补装并行会话新增的 pyotp/aiosmtplib 依赖。
- 风险：每批重算基础查询（批次数=计算成本，深分页递增）；跨批无快照可能重复/缺失（文档+对话框双提示）；wide 表全列排序慢（优先 _unidata_id）；服务重启中断任务；双击复制/下载依赖 clipboard/https。
- 文档：用户说明 `web/public/docs/unidata_query.md`（结果导出/大批量导出节）、更新记录 `2026-09-30-unidata-batch-export.md`。

## [2026-09-30] FIX | 批量导出首跑失败：执行协程未传引擎落到 StarRocks

- 现象：首个批量导出任务立即失败，错误为 Unidata 502「当前公司未配置可用的StarRocks资源」。
- 根因：执行协程三处 `execute_query` 的 `engine` 参数传了 `None`——在线查询路径会回退 `source.default_engine`（UAT=kyuubi），runner 漏了这一步；Unidata 收到无 engine 请求落到自身默认 StarRocks。M0 探针当时显式传了 kyuubi 所以没暴露。
- 修复：任务表新增 `engine` 列记录页面选择的引擎（get_db 增加 `_ensure_unidata_export_task_engine_column`，mysql information_schema/sqlite PRAGMA 双后端幂等补列——create_all 不会为已建表加列）；执行协程统一用「task.engine or source.default_engine」；创建模型/对话框带 engine（页面顶部选择随任务传递，对话框展示当前引擎）。
- 验证：批量导出 12 用例通过（新增 engine 落库断言）；ruff 通过；前端构建成功。修复顺带修了 get_db 一处被误拼接的 docstring 语法错误。
- 风险：用户在页面选了 StarRocks 而环境未配置时任务仍会失败（错误信息已明确）。
- 文档：更新记录 `2026-09-30-unidata-batch-export.md`（补充修复段）。

## [2026-09-30] REFACTOR | 大数据查询按钮布局重构（按操作对象三组分离）

- 背景：用户提供第二轮 UI 建议——三类操作（编辑器/查询管理/结果）挤在编辑器下方同一条工具栏，导出混在编辑操作里。
- 调整：①编辑器标题栏右侧承载格式化/保存常用/编辑器全屏（SqlAceEditor 新增 header + fixed 全屏，emit format/save）；②编辑器下方只留「执行查询（主按钮+tooltip）」「清空（垃圾桶图标）」「查询记录 ▾（执行历史+常用 SQL 合并）」+ 行尾快捷键提示；③结果区右上角（QueryResultTable）新增「复制全部（TSV）」「导出 ▾（Excel/CSV/大批量导出/导出任务合并）」「结果区全屏」，can-export 属性 + export 事件回传；④顶部最大行数/超时收进「查询设置」Popover；⑤树标题新增「折叠全部」。
- 验证：`npm run build:prod` 构建成功（exit 0）。
- 风险：全屏用 fixed 定位（依赖祖先无 transform，当前卡片无）；结果导出入口移到结果区后，无结果时入口不可见（大批量导出有 SQL 即可用，可从结果区导出下拉进入，属预期）。
- 文档：用户说明 `web/public/docs/unidata_query.md`（操作分组节+各入口更新）、更新记录 `2026-09-30-unidata-button-layout.md`。

## [2026-09-30] FEATURE | 大数据查询错误面板结构化（结论+建议，堆栈折叠滚动）

- 背景：用户执行无 dt 过滤的 SQL 报 `MaxPartitionExceedException`（扫描 1089 分区 > 上限 500），整面红色堆栈糊屏且不可滚动，不知道下一步。
- 实现：`utils/unidataErrorTips.js` 纯函数把原始报错转译为 {summary, advice}——识别 6 类已知模式（分区超限提取扫描数/上限/表名/分区列、StarRocks 未配置、超时、权限、ParseException/AnalysisException、网络），未命中取首行；查询错误面板 = 结论+建议置顶 + 「查看原始错误」折叠（pre max-height 180px 可滚动）+ 复制错误；批量导出失败通知复用同一转译。
- 验证：`npm run build:prod` 构建成功（exit 0）。纯前端变更。
- 风险：转译为前端正则匹配上游报错文案，上游改文案会退化为「首行摘要」展示（不误导）；未做「自动插入 dt 条件」（顶层 WHERE 注入对复杂 SQL 不可靠，仅给建议）。
- 文档：用户说明 `web/public/docs/unidata_query.md` 错误面板节、更新记录 `2026-09-30-unidata-error-panel.md`。

## [2026-09-30] FEATURE | 大数据查询 SQL 编辑器关键字高亮

- 背景：编辑器是 el-input textarea 纯文本，SQL 无高亮。选型：复用项目既有 `vue3-ace-editor`+`ace-builds`（零新依赖），放弃 CodeMirror（第二套编辑器体系）与 textarea 高亮叠加（性能差）。
- 实现：页内轻量封装 `SqlAceEditor.vue`（VAceEditor + 静态引入 `ace/mode-sql`/`theme-github`，`useWorker:false`——SQL 模式无独立 worker，避免加载报错；高亮不依赖 worker），**不改公共 `ace-editor.vue`**（其语言列表/通用 UI 与十几个使用方耦合）。`Ctrl+Enter` 经 `editor.commands.addCommand` 绑定并 emit；2 万字符上限在组件内 watch 截断+提示一次（等价原 maxlength）；placeholder 用空内容 overlay 实现（不赌 ace 版本的 placeholder 选项）。index.vue 替换编辑器并移除无用途的 `sqlInputRef` 与死样式。
- 验证：`npm run build:prod` 构建成功（exit 0）。纯前端变更，后端零改动。
- 风险：ace 编辑器与 textarea 交互差异（如双击选中词、自动缩进）属编辑器增强而非回归；超限截断会触发编辑器重设值导致光标到行尾，仅在粘贴超长内容时出现。
- 文档：用户说明 `web/public/docs/unidata_query.md` SQL 查询节、更新记录 `2026-09-30-unidata-sql-editor-highlight.md`。

## [2026-09-30] FIX | 登录密码校验告警修复：移除 passlib 改用 bcrypt 直连

- 背景：登录/改密等首次触发密码校验时持续打印 passlib "(trapped) error reading bcrypt version" 告警堆栈（登录功能正常，属噪音日志）。根因：passlib 1.7.4（2020 年后停更）读取 `bcrypt.__about__.__version__`，该属性在 bcrypt 4.1+ 已移除，项目固定 bcrypt==4.1.2 必然触发；passlib 捕获后按回退逻辑继续工作，故结果正确。
- 实现：pwd_util.py 弃用 CryptContext，直接用 bcrypt.checkpw/hashpw，PwdUtil 两公开方法签名语义不变，6 处调用方零改动；pyproject 移除 passlib[bcrypt]==1.7.4，uv sync 剪除依赖。存量 $2a$ 与新生成 $2b$ 哈希互认，存量密码无需迁移；默认轮次同为 12，超 72 字节截断语义不变（实测确认）。
- 验证：存量 $2a$ 哈希 admin123 校验 True/错误密码 False；新哈希 $2b$ 轮次 12 闭环 True；passlib 已卸载（ImportError）；ruff 通过。
- 风险：无功能风险；后续若升级 bcrypt>=5.0，超长密码由截断改为报错（上游更严语义）。
- 文档：changelog/2026-09-30-passlib-bcrypt-compat-fix.md。

## [2026-09-30] FEATURE | 大数据查询结果导出 xlsx/csv

- 背景：大数据查询页查出的结果只能在线看，用户需要留存/离线分析。方案选择：不重复执行 SQL（结果会漂移且翻倍查询成本），前端把当前已加载的 columns+rows（≤10000 行，与查询 maxRows 上限对齐）POST 到 `POST /unidata/export`，后端只做格式转换。
- 分层：`util/unidata_export_util.py` 纯函数字节构建（无 DB/网络副作用）；`service/unidata_export_service.py` 格式路由 + 空列校验；controller 组装 RFC 5987 下载头（沿用 ticket 域 `filename*=UTF-8''` + `download-filename` 惯例）。unidata 域已被 async 迁移覆盖，导出转换是同步 CPU 逻辑，async 端点内用 `run_in_threadpool` 包装避免阻塞事件循环。
- 格式细节：xlsx 复用既有依赖 openpyxl，数值保留数字单元格、字符串剥离 ILLEGAL_CHARACTERS_RE 非法控制字符（防 Hive 数据含 \x00 抛 IllegalCharacterError）、列宽按表头+前 200 行采样估算；CSV 用 utf-8-sig（带 BOM，Excel 双开中文不乱码）+ \r\n；None→空串、dict/list→JSON 字符串与页面 formatCell 口径一致。`format` 在服务层校验而非 Pydantic Literal：body 模型校验失败在依赖解析阶段以未处理 500 暴露，用户可切换枚举应返回业务提示。
- 验证：新增 `tests/test_unidata_export_service.py` 8 用例（文件名/非法格式、CSV BOM+转义+空值、xlsx 回读+类型保留+控制字符剥离、服务路由+空列拒绝、rows 上限契约）与既有 unidata 13 用例共 21 个全部通过；ruff 通过；`npm run build:prod` 构建成功。期间合并 panda26 fork 带来的 async 迁移引入 aiomysql/pytest-asyncio 新依赖，本地 venv 已补装。
- 风险：导出为页面已加载数据，截断结果只导出已加载部分（文档已说明）；CSV 未做公式注入（=、+、- 开头单元格）转义，数据源为用户自查结果，风险低。
- 文档：用户说明 `web/public/docs/unidata_query.md`（导出功能/步骤/FAQ）、更新记录 `2026-09-30-unidata-result-export.md`、设计决策 `wiki/features/unidata-result-export.md`。

## [2026-09-30] FEATURE | 大数据查询常用 SQL 片段（个人收藏库）

- 背景：用户反复手写同类查询，希望保存常用 SQL（自定义名称/备注），默认只看自己、可切换查看所有。方案：平台自建个人片段库表 `unidata_sql_snippet`（Unidata 无对应能力），归属按登录账号，编辑/删除后端强校验创建人。
- 分层：`entity/do/unidata_do.py`（BigIntPK sqlite variant 沿用 credential 模式，del_flag 软删，启动 create_all 自动建表）；`dao/unidata_snippet_dao.py` 异步 ORM；`service/unidata_snippet_service.py` scope 归一（非法值按 mine）+ 归属校验 + commit；controller 4 路由（GET 列表 / POST / PUT / DELETE）。`snippet_id` 按 BIGINT 规范序列化为字符串。前端独立组件 `SqlSnippetDialog.vue`（列表+内层表单），页面挂载，「保存常用」经 `openCreate(prefillSql)` 预填编辑器 SQL，「使用」只回填不执行。
- 验证：新增 `tests/test_unidata_snippet_service.py` 12 用例（mine/all 过滤与 owner 标记、scope 非法归一、空 owner、create/update/remove 越权与缺失路径）与既有 20 用例共 32 个全过；ruff 通过；`npm run build:prod` 构建成功。
- 风险：列表未做关键字过滤与分页（人均片段量小，后续有需要再加）；scope=all 时全员互相可见片段内容，属需求明确要求；片段不绑定数据源，切换环境后 SQL 可能因库表不存在而执行失败（文档已提示）。
- 文档：用户说明 `web/public/docs/unidata_query.md`（功能/步骤/常用 SQL 说明节）、更新记录 `2026-09-30-unidata-sql-snippets.md`、设计决策 `wiki/features/unidata-sql-snippets.md`。

## [2026-09-30] FEATURE | 大数据查询执行前 SQL 格式预校验

- 背景：非法 SQL（多语句/非只读）此前要打到 Unidata 才返回报错（慢、信息是上游风格）。需求：点击执行时先本地校验，不对直接报错。约束与上游一致：单条语句 + 白名单首关键字 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE。
- 实现：纯工具 `util/unidata_sql_guard.py`——先扫描掩码（`--` 行注释、`/* */` 块注释、单/双引号字符串含 `''` 转义、反引号标识符）再判断：掩码后内部出现分号=多语句（允许一个收尾分号）；首关键字按白名单（SHOW 仅允许跟随 CREATE）。掩码解决两个误报源：字符串里的分号（`SELECT ';'`、`split(name,';')`）与字符串里的 `--`。前端 `utils/unidataSqlGuard.js` 同规则镜像用于即时反馈，后端 `execute_query` 在 build_source_client 之前调用（fail-fast，不解析凭证不发请求），API 直调同样受保护；原始 SQL 不改写透传上游。
- 验证：新增 `tests/test_unidata_sql_guard.py` 6 用例（白名单放行含 hint/转义/反引号、空与仅注释、多语句、九类非只读关键字、SHOW TABLES、掩码不误伤合法语句）与既有 32 用例共 38 个全过；ruff 通过；`npm run build:prod` 构建成功。
- 风险：预校验比上游可能的真实约束更严格（若上游实际放行其他 SHOW 变体，需放宽 `_ALLOWED_SHOW_FOLLOWERS`）；`(SELECT 1)` 括号开头会被拒（报错信息可见首关键字），实际使用罕见。
- 文档：用户说明 `web/public/docs/unidata_query.md` SQL 约束节、更新记录 `2026-09-30-unidata-sql-precheck.md`。

## [2026-09-22] FEATURE | 配置任务阶段三：失败策略 + 登录失效检测 + 历史记录重跑

- 背景：失败后只能整体重来的语义过严；凭证失效导致失败时用户不知道原因、也不知道失败后该怎么办。阶段三确认方向：重试用关联凭证（更新靠回写）；失败继续/停止由用户自担依赖判断；"执行中人工介入"因 Agent 为单次平铺执行（run_case）且无阶段级命令消费端而暂不具备条件，当前闭环为失败（带失效提示）→ 手动登录/更新凭证映射 → 重跑（最新登录态生效）。
- 实现：①TaskRunCreateModel.failureStrategy(stop|continue)→run_params→continue 时注入 runtime_options.continueOnFailure（Agent 既有能力零改动）；②模块常量 _LOGIN_PAGE_URL_FLAGS/_LOGIN_PAGE_MESSAGE_FLAGS + _looks_like_login_failure/_annotate_login_failure_hint 启发式检测（失败页 URL 或错误信息命中 login/sso/登录/401 等特征即在错误信息前缀"疑似登录失效，请手动登录或更新凭证后重跑"），在阶段 STEP_FAILED 与运行 EXECUTION_FAILED 两处收敛点接线；③RunRecordTab SUCCESS/FAILED 行新增"重跑"按钮（双确认+loading），按原 versionNo 调 createRun，凭证/映射/登录态取当前最新配置——重跑定位是"以最新环境重新执行"而非重放快照，正是凭证失效场景所需。
- 中断恢复：会话中断于 RunRecordTab 重跑函数引用 createRun 未导入，补齐后构建通过。
- 验证：回归 16 用例通过；ruff 通过；build:prod 通过；后端已重启。浏览器实测：运行弹窗失败策略区渲染确认；运行记录按任务 ID 查询后 4 条 FAILED 运行全部显示重跑按钮；点击后确认框文案正确（"将使用当前最新的凭证映射与登录态，并真实执行外站操作"），取消无副作用。失效检测真实命中场景待下次真实调试运行观察。
- 文档：configuration-task.md 运行行补失败策略/强制刷新说明；更新记录 2026-09-22-configuration-task-stage3-failure-strategy.md。
- 备注：阶段三接线后阶段化执行三阶段（运行级参数/多凭证合并/失败策略与重跑）全部落地；"执行中人工介入+阶段级暂停恢复"需 Agent 新增命令消费端，列为后续演进。

## [2026-09-22] FEATURE | 配置任务阶段二：阶段目标系统声明 + 多凭证合并初始化

- 背景：阶段一落了任务级系统凭证映射台账但运行未消费；阶段二补全"阶段声明目标系统 → 运行合并各系统凭证登录态"的主链路。**排查发现配置任务链路此前版本凭证绑定只透传绑定 ID 作调试信息，persistContextSeedState 从未下发**（登录态一直依赖本地状态文件/手动登录）——本阶段补齐该主链路，多系统以"按域合并 seed"方式一次初始化。
- 实现：①阶段 DO/运行阶段快照 DO/建表加 system_key（ALTER SQL 20260922，dev 库已执行）；阶段保存链（StageSplitRuleModel.systemKey→stage_rows）、定义响应 to_stage_def_model、snapshot_run_stages 快照透传；②task_run_service._prepare_run 收集阶段 system_key→查映射→缺失/未绑定阻断（列出阶段与系统）→resolve_playwright_storage_state 逐绑定取登录态→按 cookie 域/origin 合并（不同绑定同域即冲突阻断，同绑定多阶段去重不冲突；版本默认绑定一并参与）→合并 seed 进 run_params.persistContextSeedState；③_build_run_case_message 下发 runtimeOptions.runtimeOverrides.persistContextSeedState（与 web_case 链路语义对齐，Agent 端 _resolve_runtime_settings 展开合并）+ forceRefreshSeedState；④Agent _seed_context_state_file_if_needed 支持 forceRefreshSeedState 强制覆写本地状态文件；⑤前端 StageEditor 阶段行"目标系统"下拉（选项取任务凭证映射）、RunConfirmDialog"强制刷新登录态"开关。
- 验证：回归 16 用例通过；ruff 通过；build:prod 通过；dev 库加列完成。浏览器/脚本端到端：阶段 system_key 保存/回读一致（v13 三阶段=erp，阶段弹窗下拉回显 erp）；映射缺失时合并阻断并正确列出"阶段[基础信息1] 的系统[erp] 未配置凭证映射"；erp 绑定真实凭证（生产数据更新专用）后合并产出 22 cookies/6 域/2 origins；测试草稿 v13 已删除清理。
- 风险：同域多账号（两个绑定同域）被设计性阻断（浏览器同域 cookie 唯一）；forceRefreshSeedState 覆写会清掉本地文件中未包含在 seed 内的其它站点登录态（合并 seed 已含全部所需系统时无影响）；真实运行的多系统登录态行为建议下次真实调试运行确认。
- 文档：configuration-task.md 阶段章节补"目标系统"与合并规则；更新记录 2026-09-22-configuration-task-stage-credential-seed.md。

## [2026-09-22] FEATURE | 配置任务阶段一：运行级步骤参数覆盖 + 回写凭证开关 + 任务级系统凭证映射

- 背景：发布后改凭证/超时需复制重发布、所有步骤默认 10s 超时要逐个改、单任务多系统无法配多凭证、运行无回写凭证开关。分析确认 Agent 执行器已有运行级覆盖解析链（runtimeOptions.stepTimeoutMs/stepThinkTimeMs 在步骤值之后作为默认值）与结束事件最终 storageState 上报（persistContextFinalState），统一凭证域已有回写服务（writeback_enabled 约束），故第一批全部走"参数通道"，Agent 端仅加 force 覆盖优先级。
- 实现：①TaskRunCreateModel 新增 defaultStepTimeoutMs/defaultStepWaitMs/stepParamApplyMode(default|force)/writebackCredentialEnabled；task_run_service 写入 run_params 并按模式组装 runtimeOptions（default→stepTimeoutMs/stepThinkTimeMs 走既有默认值链；force→stepTimeoutOverride/stepThinkTimeOverride）；②web_run_finished 终态后 _writeback_credential_after_finish 消费事件 runtimeDebug.persistContextFinalState 调 CredentialWritebackService（约束保留：writeback_enabled/非 shared_read/本地缓存启用，失败仅日志不影响终态）；③新表 configuration_task_credential_mapping（task_id+system_key 唯一）+ credential_mapping_service 批量替换式保存 + GET/PUT credential-mappings 路由 + 前端 CredentialMappingDialog（任务行「凭证映射」入口）；④Agent web_test_service 两个解析函数 candidates 头部加 Override 键（force 模式优先于步骤值）。
- 设计决策：运行参数定位为"运行级覆盖"不写回版本快照——调试（改凭证/超时）直接改参数运行，长期生效走复制发布；凭证映射独立于版本快照（环境配置不冻结），发布后可改；凭证放任务级映射表而非阶段表（阶段经 system_key 引用，映射表即多系统清单），版本快照零解冻。
- 验证：回归 16 用例通过；ruff 通过；build:prod 通过；建表 SQL 已在 dev 库执行；浏览器端到端：凭证映射弹窗添加 erp→保存→落库查询一致；运行弹窗四参数区渲染截图确认。运行参数真实执行链路建议下次真实调试运行时确认（避免 dev 环境真实外站执行）。
- 文档：configuration-task.md 运行/凭证映射操作说明；更新记录 2026-09-22-configuration-task-run-params-credential-mapping.md。
- 待办（阶段二/三已确认方向）：多凭证合并初始化（seed 按域合并+同域校验+强制使用 seed 开关，注意 Agent 本地状态文件存在时跳过 seed 的交互）；失败策略（终止/继续，用户自担依赖）；登录失效检测提示+重试凭证刷新（重试用关联凭证，更新靠回写）。
- 附：单数据模型方向分析（用户提议"任务一条数据+执行记录快照"替代多版本）——run 已冻结输入/阶段快照但步骤实时读版本，改造需运行详情/重试/审批/迁移多处联动且丢失发布基线语义，暂按"版本=发布基线+运行级覆盖"演进，列为远期评估。

## [2026-09-21] FEATURE | 配置任务版本生命周期：复制为新草稿/草稿删除/废弃/撤销发布

- 背景：门店配置版本发布后不可编辑（update_version 锁定 DRAFT），且缺少配套出口——新建版本是空草稿（无复制能力）、无删除/废弃接口，改一个步骤超时时间都要重建整个版本。经分析确认"快照不可变"本身合理（运行消息下发时步骤实时读版本 steps_json，编辑/物理删除已发布版本会破坏运行可追溯），缺口在变更路径而非锁定本身。
- 实现：新增 version_lifecycle_service.py（ConfigurationTaskVersionLifecycleService）四个方法——copy_version（任意状态可复制；steps/inputBindings/variables/浏览器参数原样保留 stepId，阶段切分经 replace_version_stages 一并复制）、delete_version（仅 DRAFT 且校验 task_run 无引用，阶段定义一并清理）、deprecate_version（PUBLISHED→DEPRECATED）、unpublish_version（PUBLISHED→DRAFT，仅限 count_runs_by_version==0，否则拒绝并提示废弃+复制）；废弃/撤销后任务 current_version_id/no 指针自动回退到最近一个未废弃的已发布版本（无则置空）。DAO 补 delete_version/count_runs_by_version；controller 四路由（copy/delete 用 task:edit 权限，deprecate/unpublish 用 task:publish）。运行入口 create_run 现有 status==PUBLISHED 校验天然拦截 DEPRECATED，无需改动。前端 VersionDrawer 操作列按状态渲染四按钮，非草稿版本编辑弹窗显示只读提示条并禁用保存。
- 踩坑记录：①复制阶段时 replace_version_stages 构造的 dict 必须显式携带 version_id（Stage DO 无默认值，漏掉 INSERT 报 1048 cannot be null）；②新增 DAO 方法漏写 @classmethod 导致类调用时 cls 吃掉 db 参数（TypeError missing 'version_id'，签名 inspect 正确但行为错误，靠字节码+装饰器检查定位）；③dev 环境曾并存两个 vite/后端进程与 HMR 污染导致页面空白假象，验证一律在干净进程+全新标签页进行。
- 验证：配置任务回归测试 20 用例通过；ruff 通过；build:prod 通过；浏览器端到端（admin/.env.dev，全程只操作复制出的版本）：复制 v6→v9（阶段一并复制）、v9 发布→撤销发布→回草稿（无运行校验通过）、再发布→废弃→已废弃且任务当前版本指针自动回退 v8、复制 v6→v10→删除成功、已发布版本编辑弹窗只读提示条+保存禁用（截图确认）。
- 文档：web/public/docs/configuration-task.md 新增"版本生命周期"章节（状态×操作矩阵）；更新记录 2026-09-21-configuration-task-version-lifecycle.md。

## [2026-09-21] UX | 步骤区域交互优化：单滚动条/移除冗余按钮/表格单行省略

- 诉求：版本编辑弹窗可视化步骤区域出现两个竖向滚动条；"编辑当前步骤"按钮与行内"编辑"重复；表格长文本换行撑高行。
- 修复：①WebStepEditor 新增 tableMaxHeight 属性（默认 560 保持用例管理行为），门店配置传空值取消表格内部限高；②VersionDrawer 弹窗 body 作为唯一竖向滚动容器（.version-editor-dialog .el-dialog__body max-height calc(100vh-180px) + overflow-y auto，footer 固定在外，内容滚动可达），删除此前加在 tabs content 上的 480px 限高（双滚动条来源）；注意 append-to-body 后 scoped :deep 无法命中 teleport DOM，需用全局 class 选择器；③工具栏移除"编辑当前步骤"按钮（两侧统一，行内"编辑"已覆盖）；④步骤名称/定位信息/输入参数列加 show-overflow-tooltip，step-cell-text 改单行省略（完整内容走编辑态/详情/tooltip）。
- 验证：浏览器实测弹窗 body 唯一竖向滚动（clientH 529/scrollH 890 可滚动）、表格无内滚、滚动到底输入绑定/版本变量完整可见、省略号与悬浮 tooltip 正常（截图确认）、"编辑当前步骤"两侧均移除；用例管理侧表格保持 560 内滚不变。dev server 在 HMR 大量变更后模块图易污染（页面空白假象），重启实例 + 全新标签页即恢复，与业务代码无关。

## [2026-09-21] FIX | 版本管理抽屉内弹窗全窗口覆盖：编辑版本与阶段切分补 append-to-body

- 背景：版本编辑与阶段切分弹窗嵌在版本管理 el-drawer 的 DOM 内，抽屉滑入动画的 transform 祖先使弹窗 fixed 遮罩的包含块变成抽屉，弹窗与遮罩被限制在抽屉区域而非覆盖整个视口。
- 修复：VersionDrawer 的编辑版本 el-dialog 与 StageEditor 根 el-dialog 补 append-to-body，挂载到 body；抽屉内的步骤详情弹窗（WebStepDetailDialog）此前已是 append-to-body。任务页直开的定时/录制转模板/运行配置弹窗在页面级无 transform 祖先，不需要调整。
- 验证：浏览器实测两弹窗均全窗口居中覆盖（遮罩盖住侧边菜单与背景抽屉），getBoundingClientRect 宽度约 71% 视口、closest('body') 为真；截图确认视觉。
- 文档：updates/2026-09-21-configuration-task-web-step-editor.md 补充"弹窗层级修复"一节。

## [2026-09-21] FIX | WebStepEditor 统一后两处回归修复：domain 层 describeLocator 缺失与 index.vue 三函数引用丢失

- 背景：统一改造后在浏览器实测发现两类问题。①门店配置 v6 版本步骤表格从第 3 步（首个带定位器的步骤）起渲染中断（行内列缺失、后续空行），多次开关详情弹窗出现叠加，控制台报 Uncaught TypeError: Cannot read properties of null (reading 'emitsOptions')；②Web 测试管理页面整页空白（404 或 app-main 空）。
- 根因一：stepDomain.js 的 describeStepTarget 调用 describeLocator，但该函数既未定义也未导入——与 locatorDomain 头注释记录的历史拆分遗留同款；manager 本地副本掩盖了问题，新组件是 domain 版首个真实使用方，渲染含定位快照的行时 ReferenceError 中断 Vue patch（emitsOptions 报错即渲染中断的表象）。
- 根因二：index.vue 的 useRecordingManager 依赖注入引用 getActionLabel/describeStepTarget/summarizeStepParams，三者原本来自 caseEditorManager 解构，精简 manager 返回值后漏改该处，setup 抛 ReferenceError 导致页面渲染空。二分验证（stash 后正常、pop 后必现，均在干净 dev server + 全新标签页操作）确认因果，此前一度误判为 HMR/keep-alive 污染。
- 修复：locatorDomain.js 新增并导出 describeLocator（移植 manager 原实现，含 nth 后缀与 role/text/testId/id/name/css 分支），stepDomain.js 导入使用；stepDomain.js 补导出 getActionLabel；index.vue 从 domain 层导入三函数；同时删除 stepDomain 中引用未定义符号的死导出 addStep/insertStep/copyStep/removeStep/moveStep。
- 排查副产品：本机曾并存两个 vite dev server（80 与 127.0.0.1:81），HMR 大量文件变更后模块图被污染，页面渲染忽好忽坏；已统一为单实例，回归验证均在干净实例 + 全新标签页进行。
- 验证（浏览器实测，admin 登录 .env.dev）：门店配置 v6 步骤表格 9 行完整渲染、证据列按需显隐、详情弹窗 #3/#5/#8 连续开关标题正确、指纹字段按 showFingerprint=false 正确隐藏、页面错误收集器零报错；用例管理新增弹窗 3 步新增/前插/名称列内联编辑生效、详情 #3 到 #1 切换正确、指纹字段正确显示、高级 JSON 为提交格式；npm run build:prod 通过。
- 文档：web/public/docs/updates/2026-09-21-configuration-task-web-step-editor.md 已补充"回归修复（同日补充）"一节。

## [2026-09-21] REFACTOR | 步骤编辑公共组件 WebStepEditor：统一用例管理与门店配置版本编辑

- 背景：对比 7bb5f7d0（门店配置前端产生之前）确认，用例编辑的步骤表格支持内联编辑/前插/选中行高亮/JSON 双向同步，而门店配置 VersionStepTable 是独立简化实现（无内联编辑、纯文本 JSON 框、样式不一致），详情弹窗"指纹"永远为空（录制 buildSnapshot 不生成 fingerprint，用例指纹是保存时服务端 _build_fingerprint 计算入库，版本 steps_json 链路从不计算）。另发现共享层存在死代码：webcase/components/CaseEditor.vue（495 行，模板引用未定义变量、零引用）与 composables/useCaseEditor.js（594 行，零引用），真正逻辑在视图级 useCaseEditorManager（1360 行，内含与 domain 层重复的 normalizeStep 等副本）；stepDomain.js 中 addStep/insertStep/copyStep 等 5 个导出引用未定义变量属死代码。
- 方案：抽取公共组件 WebStepEditor + WebStepDetailDialog + useStepEditorTable 组合函数（components/hrm/case/webcase/），表格/详情逻辑平移自 useCaseEditorManager 并改为调用既有 domain 层；JSON 序列化经 serializeSteps prop 注入（用例侧保持 prepareStepForSubmit 提交格式预览，配置侧默认原始序列化）；保存前由父组件调用 expose 的 flush() 应用 JSON Tab 编辑；详情弹窗合并截图证据与上传文件区块（取自 StepDetail.vue），指纹字段经 showFingerprint prop 显隐——用例显示（服务端落库），配置隐藏（不落指纹，避免误导）。
- 改造：CaseEditorDialogs 变薄壳（用例表单 + WebStepEditor），useCaseEditorManager 删除 41 个已平移函数及相关状态/watch，return 缩减为表单/校验/提交链路（1360→787 行）；VersionDrawer 用 WebStepEditor 替换 VersionStepTable + 纯文本 JSON 框，保存前 flush；删除死代码 CaseEditor.vue、useCaseEditor.js、StepDetail.vue、空 index.js、VersionStepTable.vue。
- 文档：web/public/docs/configuration-task.md 版本编辑章节、web_case_use.md 4.2/4.3 章节更新；更新记录 2026-09-21-configuration-task-web-step-editor.md。
- 验证：npm run build:prod 通过；被删文件全仓库零引用（grep 校验）；manager node --check 语法通过。建议回归：用例管理编辑/JSON 应用/保存，门店配置版本草稿编辑/阶段切分/发布，录制转模板。
- 风险：dialogs.scss 与 web-step-editor.scss 存在同名类需同步维护（录制/运行对话框仍引用前者）；版本步骤指纹按设计不显示，若未来需要元素库匹配需在版本保存链路补服务端计算。

## [2026-09-21] FIX | 配置任务版本步骤详情弹窗空指针修复 + 阶段证据预校验

- 背景：门店配置版本发布报"阶段 门店信息 要求证据，但未配置 capture_screenshot 步骤"，且版本编辑弹窗新增步骤后点详情无响应（控制台 Uncaught TypeError: Cannot read properties of null (reading elementText)）。分析确认两点：阶段证据模式是对步骤的约束声明而非阶段结束自动截图（设计见 wiki/features/configuration-task-evidence-collection-plan.md 两层模型）；详情弹窗崩溃点在共享组件 StepDetail.vue 定位卡片直接绑定 targetSnapshot.elementText。
- 根因：VersionStepTable.addStep 手工构造步骤把 targetSnapshot 写死 null，默认动作 fill 属于需要定位动作（stepNeedsTarget=true），弹窗渲染时 null.elementText 抛错中断；正常链路 normalizeStep 会自动补默认快照，但配置任务侧 addStep/openEditor 均未走标准化。崩溃与证据配置连锁——弹窗打不开导致无法把新增步骤改成截图动作，发布校验必然失败。
- 前端：VersionStepTable.vue addStep 改用 webcase 域层 createDefaultStep 工厂（需要定位的动作自动带默认 targetSnapshot），openDetail 打开前对需要定位但缺快照的步骤补 createDefaultTargetSnapshot 兜底历史数据；StepDetail.vue 定位卡片 v-if 增加 targetSnapshot 存在性守卫，并新增"当前步骤缺少定位快照数据"空态；StageEditor.vue 保存时按后端 stage_service.validate_version_stages_for_publish 同口径预校验证据模式（REQUIRED 无截图步骤 / BEFORE_AFTER 缺 before 或 after / NONE 声明必需类型 / requiredTypes 在阶段截图步骤中缺失），错误提前到保存阶段时提示。
- 文档：web/public/docs/configuration-task.md 新增"证据模式与截图步骤的关系"章节（含各模式校验规则表和发布报错处理路径）；更新记录 2026-09-21-configuration-task-step-detail-fix.md。
- 验证：npm run build:prod 通过；修复路径核验——新增步骤自动弹详情可正常渲染，历史缺快照步骤点详情不再抛 elementText 空指针。后端无改动，发布校验语义不变。

## [2026-09-16] PERF | 工单编辑弹窗打开慢治理：新增轻量编辑详情接口，切断编辑链路与相似检索/消息/快照的耦合

- 背景：工单列表点"编辑"后弹窗迟迟不打开。根因是 `handleUpdate`（web/src/views/ticket/index.vue）复用旧全量详情接口 `GET /ticket/{ticket_id}`，且等响应返回后才 `open.value = true`。该接口（TicketService.get_ticket_detail_services）除工单本体外同步组装：相似工单检索（TicketSimilarityQueryService——向量 missing/stale 时同步外呼 Embedding API 并可能同步写 Qdrant，超时配置 15-120s；MySQL 向量全量分页扫描逐条算余弦（2664 条×1024 维约 85MB）；混合重排对每个候选逐条查画像/信号/案例，候选池 10-100 时最多约 300 条小 SQL 的 N+1）、全量消息流（list_messages 无 limit）、全量 ACR 快照（list_snapshots 无 limit）——而编辑表单对这些数据零引用。
- 方案（方案A）：编辑链路专用轻量接口，不复用也不扩展 summary（summary 带 6 项编辑用不到的附加查询且缺 3 个表单字段，契约混用）。
- 后端：新增 `GET /ticket/{ticket_id:int}/edit-detail`（ticket_crud_controller，权限 ticket:ticket:query，run_in_threadpool 包装）；TicketReadService.get_edit_detail（ticket_read_service.py）只做 get_ticket_by_id + 版本标签 attach + 项目/模块业务码 attach + 最近日志拉取摘要（供 logPullRecord 预填兜底）+ originalDescription/aiTranslation 装饰（口径与全量详情 _decorate_ticket_item 对齐但不引入对主服务反向依赖）；新增白名单 VO TicketEditModel（ticket_read_vo.py），补齐编辑表单需要而 TicketSummaryModel 缺失的 tags/categoryName/problemPatternVerified；全部 BIGINT 主键与关联 ID 字符串化（_stringify_id），更新链路由 TicketUpdateModel 按 Pydantic 宽松模式解析回整数（已验证 str→int 强制转换）。
- 前端：api/ticket/ticket.js 新增 getTicketEditDetail；index.vue handleUpdate 切换新接口，编辑弹窗"所属项目"option value 统一 String()（模块下拉原本 String(item.moduleId)、版本下拉 version_id 后端本就是 str，处理人下拉靠 UserSelect initialOption upsert 机制按字符串回显，均已核对）；logPullRecord/index.vue 预填同步切换。旧 getTicket 的两个调用点全部切换，无残留。
- 验证：ruff 改动文件通过；按应用导入顺序（先 module_admin controller）验证模块导入/路由注册/TicketEditModel 校验/TicketUpdateModel 字符串 ID 解析正常（直接导 controller 触发的 login_service 循环导入为既有现象，与本次无关）；npm run build:prod 通过；handleUpdate 全部回填字段与 resolveTicketSyncSource 预填来源链逐项核对新接口覆盖。
- 风险：建议对带标签/问题分类/细分问题类型勾选的工单做一次编辑保存回归；相似检索子系统自身性能问题（同步外呼、全量扫描、N+1）仍在，属 /similar-tickets 独立接口与重建功能范畴，另行治理；旧全量详情接口前端已无调用方，后续可评估精简或废弃。
- 文档：server/docs/ticket_read_api.md、web/public/docs/updates/2026-09-16-ticket-edit-detail-lightweight.md 已更新。

## [2026-09-14] FIX | Agent 静默断连治理：AI 下发快速失败 + 心跳判离线 + 客户端看门狗 + 断连自动恢复

- 背景：生产工单 INC00001967826 停留"AI 分析中"近一小时且 Agent 日志无任务记录。排查确认：Agent 与服务端连接静默死亡（半开 TCP，机器睡眠/网络中断类场景），客户端状态机与界面仍显示"运行中"，服务端 AI 下发循环对"Agent 不在连接表"只空转轮询到总超时（默认 3600 秒），期间任务一直显示"分析中"；用例执行链路直查内存连接表所以能立刻报"Agent 未连接"。三个根因：AI 下发不快速失败、心跳离线判定被"存在未完成请求则跳过"且 heart_time 在发 ping 前被无条件刷新（判定实为死代码）、客户端对静默死链无感知不重连。
- 修复1（下发快速失败）：`AgentDispatchService.send_ai_analysis_message` 提交时与排队期间检测 Agent 离线立即返回明确失败（"当前离线"/"排队期间连接断开"）；连续 3 次 `WEBSOCKET_NOT_CONNECTED` 转发失败（新增常量 `AGENT_AI_ANALYSIS_DISCONNECT_REQUEUE_LIMIT=3`）判定连接不可用直接失败，堵住"入队-失败-再入队"空转。
- 修复3（心跳判离线）：`agent_controller` 心跳重构——离线判定只依赖"最后一次收到该 Agent 消息的时间"（端点 receive 循环刷新，连接建立时初始化），发 ping 前不再无条件刷新；删除"存在未完成请求跳过判定"（AI Worker 在客户端后台线程执行不影响 pong）；阈值 `HEARTBEAT_OFFLINE_SECONDS=120`（2 分钟）；判定离线或 ping 发送失败统一走新增 `_remove_agent_connection`：清理 `agents/agent_loops/agent_status` 注册表 + DB 置离线 + 主动关闭 WebSocket 让阻塞的端点循环退出走 finally 取消等待 Future。
- 修复4（客户端看门狗）：`client_new/server/agent_server.py` WebSocketClient 新增 `_watchdog_loop`——超过 90 秒（`HEARTBEAT_WATCHDOG_SILENCE_SECONDS`，3 个 ping 周期）未收到服务端任何消息即调用新增 `_abort_connection`（只关 socket 不置 manual_stop）触发既有重连链路；连接建立时启动、退出/重连时重建，recv 收到任何消息刷新计时。
- 自动恢复（pending_recovery）：新增枚举值 `TicketAiAnalysisStatus.PENDING_RECOVERY`；网关断连取消返回专用错误码 `AgentResponseEnum.AGENT_CONNECTION_LOST(5009)`；`_process_task` 收到该错误码调用新增 `_enter_pending_recovery` 置任务为"连接中断，等待Agent补交结果"（非终态、不发失败通知，恢复期限=任务超时+15 分钟存任务上下文 `pendingRecoveryDeadline`）；恢复等待中且无补交结果的任务不派发新尝试（防与客户端仍在跑的 Worker 并发）；取消允许 pending_recovery、重试拒绝；自动 AI 前置条件将其视为活动任务；`resume_pending_tasks` 不置败交由扫描兜底。新增 `modules/ticket/service/ai/ticket_ai_recovery_service.py`：扫描 pending_recovery 任务，Redis 迟到结果缓存命中即 `queue_task` 重新排队走 `_load_recovered_agent_response` 写回成功（不重复消耗 token），超期置败 `AI_RECOVERY_DEADLINE_EXCEEDED` 并发失败通知；定时任务注册 `module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks`（种子 SQL `server/sql/20260914_ticket_ai_recovery_scan_task.sql`，默认 60 秒间隔）。
- 前端：工单列表处理状态新增"AI恢复中"（`ai_pending_recovery`）；工单详情 AI 任务标签新增"恢复中（等待Agent补交）"（warning）；恢复中任务允许取消、隐藏重试按钮。
- 验证：`tests/test_agent_dispatch_service.py` 10 用例全过（含新增提交时离线快速失败、排队期间掉线快速失败 2 例）；AI/Agent 相关 7 个测试文件 37 用例全过；全量套件中 `test_ticket_read_summary_includes_ai_token_summary` 等 20 个失败经二分定位确认为工作区并行改动（非本次文件）与 HEAD 预存在问题（test_python_assert_ast 5 例）所致，还原本次全部改动后仍失败；ruff 本次改动文件无新增问题（scheduler_maintenance.py 的 I001/E501 为预存在）；client_new agent_server.py 语法与 ruff 通过。
- 风险：恢复扫描任务需在部署时执行种子 SQL 或在任务调度页手动创建（60 秒间隔），未创建时 pending_recovery 任务不会被自动写回/置败；客户端看门狗阈值 90 秒与服务端判定 120 秒需保持"客户端先于服务端"关系，调整时注意联动；服务端心跳跳过判定移除后，若客户端实现改为阻塞事件循环将误判离线（当前 Worker 均在后台线程，无此风险）。
- 文档：wiki flows/ticket-automation-flow.md（步骤 10/13、新增 13.2、错误处理表）、entities/services/ticket-domain.md（文件清单）已更新；用户说明 web/public/docs/ticket_ai_analysis.md 与更新记录已同步。

## [2026-09-13] FEATURE | 桌面录制覆盖层补齐（pywebview 透明窗口）

- 背景：client_new 界面迁移 pywebview 后，desktop_test_service 依赖的屏幕高亮/框选/批注覆盖层（原 ui/utils/desktop_record_overlay，Qt 透明窗口）暂缺并按 None 降级；本次补齐并恢复接入。
- 实现：新增 ui_web/desktop_overlay.py，公开六函数与原 Qt 版签名一致（show/hide_recording_viewport、suspend/resume_recording_overlays_for_capture、request/cancel_recording_annotation）。三个懒创建 pywebview 窗口：透明描边窗（WS_EX_TRANSPARENT|LAYERED|NOACTIVATE 整窗点击穿透，WindowFromPoint 实测穿透）、交互选择窗（拖拽选区/几何 clamp/Esc 取消，js_api 回传）、标注工具条（六按钮，位置贴视口候选策略同原版）。物理像素定位（SetWindowPos + pywebview SetProcessDPIAware，与 pyautogui 同空间），CSS↔屏幕坐标按物理宽度/innerWidth 动态换算兼容缩放。
- 语义对齐：全屏视口不描边、标注结果结构与 skipped 语义、suspend/resume 可见性恢复、<4x4 选择视为取消、新请求跳过未决请求，均与原版一致。
- 验证：150% 缩放描边位置正确；穿透命中下层；标注流程 Future 解析正确；suspend/resume 正确；取消标注 skipped。desktop_test_service 导入链恢复（try-import ui_web.desktop_overlay）。
- 风险：混合 DPI 多屏的副屏框选场景建议实测；覆盖层常驻懒创建带来少量 WebView2 内存开销；app 退出经 Bridge.shutdown→shutdown_overlays 销毁并放行未决标注。
- 文档：用户说明 pywebview-ui.md 覆盖层条目更新；更新记录 pywebview-migration 追加补齐段。

## [2026-09-13] REVERT | 移除插件 Pip 安装模式（内置 Python 运行时）

- 背景：早前加入的插件「Pip 安装」需在客户端内捆绑独立嵌入式 Python 运行时（runtime/python，几十 MB），用户确认体积代价过高，要求移除；对应的改动作为独立提交。
- 移除：plugins/manager.py 的 install_from_pip / read_pip_index_url / save_pip_index_url / _locate_pip_python / _runtime_python_version / _check_modules_in_dir / _write_pip_manifest 与默认 Pip 源常量（_replace_plugin_dir 为 zip 路径共用，保留）；plugins/pip_pins.py 与 build_plugins.py 的清单生成；scripts/setup_pip_runtime.py 与本地 runtime/ 目录；PluginConfigModel.pip_index_url 字段；两个 spec 的 runtime/python 打包块；插件管理弹窗的 Pip 源行与 Pip安装按钮（ui_web api/plugins.js）。
- 保留：manifest python_version/app_version 兼容校验（zip 安装强校验）、Gitee 按版本回退下载、sha256 校验、安装失败回滚，均与 pip 模式无关。
- 验证：ruff F/E9 通过；plugin_manager 导入与三插件状态读取正常、pip 入口确认不存在、install_from_zip/download_and_install 保留；PluginConfigModel 无 pip_index_url；Bridge get_plugin_settings 无 pip 字段；plugins.js 语法通过。
- 影响：pip 模式装过的插件目录无需处理（manifest 结构一致，可被在线/本地安装覆盖重装）；打包体积回退数十 MB。
- 文档：用户说明 web/public/docs/client/plugins.md 移除 Pip 相关章节与 FAQ；更新记录 updates/2026-09-13-client-new-remove-plugin-pip-install.md；history.md 已更新。

## [2026-09-13] FEATURE | 新版客户端界面由 PySide6 迁移到 pywebview

- 背景：用户要求将 client_new 界面从 PySide6 迁移到 pywebview（基于 master_params 拉出 client_pywebview 分支实施）。调研确认 Qt 耦合面集中在 ui/controller/workers/emitter/QTableModel 与 agent_client_service 的 Signal 外衣，services/server/managers/utils/plugins 全部纯 Python 可复用。
- 方案：新增 client_new/ui_web/ 界面桥接层——app.py 装配 pywebview 窗口（必须 http_server=True，ES module 在 file:// 下被 WebView 拦截）；event_bus 用 evaluate_js 向前端推送事件（事件名与原 Qt Signal 一一对应）；dialog_bridge 把业务确认弹窗桥接为前端模态框（threading.Event 等待 + resolve_dialog 回传，超时按取消）；api/ 以 Bridge 门面聚合 app/agent/pos/sqlite/mitm/log/about 七个子 API（Qt QThread/QTimer/Worker 换 threading/ThreadPoolExecutor，mitm helper 子进程协议与状态机完整保留）。前端 static/ 为无构建原生 SPA（CSS 变量双主题、Modal/Toast、6 页面 + 插件弹窗），前端错误经 app.log_js_error 写后端日志。
- 改造与删除：agent_client_service 剥离 QObject/Signal 改回调注册（事件名不变）；mock_handle._emit_flow 移除 Qt emitter 兜底；desktop_test_service 覆盖层能力置 None 降级（依赖 Qt 透明窗口，后续用 pywebview 补齐）；删除 ui/、controller/、workers/、emitter/、QTableModel、qt_slim.py 与 Qt 版测试；依赖去 pyside6 加 pywebview>=5.4；spec 移除裁剪脚本并打入 ui_web_static。
- 验证：uv sync 通过；Bridge 各子 API 冒烟通过；仪器化 GUI 冒烟——页面加载、6 页面切换渲染、插件弹窗、get_global_status 轮询均正常，无 js_error/js_rejection；ruff F/E9 无新增。
- 风险：exe 未重新打包验证（spec 已同步）；桌面录制覆盖层暂缺；断点编辑/POS 启动确认/自更新等深链路建议日常回归。
- 文档：wiki 新增 entities/components/new-client-webview-ui.md（旧壳层文档加退役注记）、log.md 记录；用户说明 web/public/docs/client/pywebview-ui.md、更新记录 updates/2026-09-13-client-new-pywebview-migration.md、history.md 已更新。

## [2026-09-13] FEATURE | 插件在线下载 Gitee 按版本回退

- 背景：插件化后「在线下载」依赖手动配置 `download_base_url`，留空即不可用；而主程序更新检查早已走 Gitee releases API，插件包（含与主程序 Python 版本绑定的 .pyd）本就应与主程序同版本发布。
- 方案：`plugins/manager.py` 的 `download_and_install` 改为两级下载源——配置了 `download_base_url` 优先用配置源（内网/私有托管兼容不变）；未配置时从 Gitee releases 中按 tag 与 `version.py` 版本归一化精确匹配 release，下载其中 `{插件名}.zip` 附件（`{插件名}.zip.sha256` 存在则强校验）。找不到版本 release 或缺附件时给出明确提示（等待发版/配置下载源/本地安装）。
- 结构：新增 `utils/gitee_release.py` 共享 util（API 地址常量、`normalize_release_version`、`fetch_release_list`/`fetch_release_list_sync`、`find_release_by_version`、`find_release_asset`）；`utils/common.py` 删除 `_RELEASES_API_URL`/`_fetch_release_list`/`_normalize_version_tuple`，更新检查与 `download_new_app` 调用方同步切换，无旧入口残留。
- UI：`plugin_manager_dialog.py` 移除「在线下载」的"先配下载源"前置拦截，占位文案更新。
- 发版约定：release tag 与 version.py 版本号一致（v 前缀可选），同一 release 上传三个插件 zip 及可选 .sha256（`scripts/build_plugins.py` 产出）。
- 验证：新增 `client_new/tests/test_gitee_release.py`（归一化/release 匹配/附件定位含异常分支）通过；真实 Gitee 实测——当前 1.1.1.0 无对应 release（最新 v1.1.0.0）时提示正确，v1.1.0.0 的 release 定位与附件读取正常；ruff（I001/ISC004/F）通过；`plugins.manager`/`utils.common`/`plugin_manager_dialog` 导入链正常。
- 风险：manifest 未记录构建时应用/Python 版本，版本配对依赖同 release 发布约定；Gitee 附件单文件上限需关注（desktop-test.zip 已 64MB）；releases 接口 per_page=20，积压超 20 个 release 且目标版本不在其中会匹配不到。
- 文档：用户说明 `web/public/docs/client/plugins.md` 已同步，更新记录 `web/public/docs/updates/2026-09-13-client-new-plugin-gitee-release-download.md`，history.md 已加 2026-09-13 段。

## [2026-09-13] FEATURE | 插件包 manifest 版本兼容信息与跨版本回退下载

- 背景：上一轮 Gitee 按版本下载落地后，版本配对完全依赖"同 release 发布"约定，manifest 未记录构建时 Python/应用版本，客户端无法自行判断插件包可否安装。技术分层：Python 版本是硬约束（.pyd 只兼容构建时 CPython 大.小版本）；应用版本是软约定（插件包是第三方依赖，同 release 发版的价值是"一起测试过"的组合背书）。
- 方案：`build_plugins.py` manifest 新增 `python_version`（如 3.11）与 `app_version`（读 version.py）；`plugins/manager.py` 新增 `_manifest_compatibility_error`，`install_from_zip` 在解压/替换前强校验 Python 版本，不兼容拒绝（在线/配置源/本地三路径统一生效，字段缺失跳过以兼容旧包）；manifest `app_version` 与当前不同时仅在成功消息中软提示。Gitee 下载策略放宽：`_resolve_gitee_plugin_urls` 改为同版本 release 优先、缺附件时按最新在前回退其他 release，回退来源在安装结果中注明，Python 兼容由安装前校验兜底。
- 验证：新增 `tests/test_plugin_manifest_compat.py`（匹配/不匹配/字段缺失与异常跳过）通过；端到端构造 python_version=3.8 的 zip 被 install_from_zip 正确拒绝且不动插件目录；本地构建 web-test 产物 manifest 含 python_version=3.14/app_version=1.1.1.0；真实 Gitee 冒烟（当前版本无 release 且各 release 均无附件）回退扫描与失败提示正确；ruff（I001/ISC004/F/E9）通过。
- 风险：跨版本回退安装的组合未经一起测试，主程序对库的调用方式可能与旧插件包库版本不兼容（业务功能会明确报错，可重装配套版本）；build_plugins.py 必须用与打包主程序相同的虚拟环境（client_new/.venv）执行，否则产物 python_version 与 exe 运行时不一致会被强校验拦下。
- 文档：用户说明 `web/public/docs/client/plugins.md` 已同步（在线下载策略/Python 兼容校验/跨版本安装 FAQ），更新记录 `web/public/docs/updates/2026-09-13-client-new-plugin-manifest-compat.md`，history.md 2026-09-13 段已更新。

## [2026-09-13] FEATURE | 插件安装新增 Pip 模式（内置 Python 运行时）

- 背景：插件内容本质是三方依赖库，用户希望支持从 PyPI 源直接 pip 安装（可自定义源、默认国内源）。关键前提：PyInstaller 打包不带 pip 模块，冻结进程无法直接 pip——需先给客户端配 Python 执行环境。与用户确认采用方案 A（内置嵌入式 Python，约 +10~15MB 体积，开箱即用；备选的按需下载/仅源码态方案因体验或价值不足未选）。
- 运行时：新增 `scripts/setup_pip_runtime.py`（华为云镜像下载 embeddable Python 3.14.6 → `client_new/runtime/python/`，启用 ._pth 的 import site，get-pip.py 清华源引导 pip，幂等支持 --force）；两个 spec 在 runtime/python 存在时自动打入 datas（rglob 手工展开，Tree 的目标路径不符合 datas 二元组约定），缺失时跳过并提示。
- 安装链路：`PluginConfigModel.pip_index_url`（默认清华源）+ 界面「Pip 源」行 + 每行「Pip安装」按钮；`_locate_pip_python`（exe 目录 → _MEIPASS → 当前解释器自带 pip 兜底）；`install_from_pip` 执行 `pip install --target <暂存目录> -i <源> <锁版本清单>`，成功后 `_check_modules_in_dir`（find_spec 不导入）校验模块、补写 manifest（install_mode=pip）、复用新抽取的 `_replace_plugin_dir` 原子替换（zip/pip 两路共用，含备份回滚）。超时 15 分钟。
- 锁版本：新增 `plugins/pip_pins.py`，由 `build_plugins.py` 每次构建自动从 venv 实际版本生成（PLUGIN_PIP_REQUIREMENTS，随代码提交），保证 pip 安装与插件 zip 同一组测试过的版本；传递依赖由 pip 解析（未逐个锁定）。
- 验证：运行时准备实跑通过（pip 26.2.1）；真实冒烟——内置运行时经清华源 --target 安装 playwright==1.62.0（cp314 wheel 含传递依赖），模块校验无缺失；单测与 ruff 通过；QTRClientNewPortable 全量打包通过，确认 `_internal/runtime/python/python.exe` 打入。`.gitignore` 新增 `client_new/runtime/`（脚本可重建）。
- 风险：单文件版 onefile 解压时间略增；传递依赖小版本未逐个锁定；杀毒软件拦截 runtime/python 时 Pip 安装失败（可回退其他安装方式）。
- 文档：`web/public/docs/client/plugins.md`（新增方式二 Pip 安装 + FAQ）、更新记录 `2026-09-13-client-new-plugin-pip-install.md`、history.md 已更新。

## [2026-09-12] FEATURE | client_new Qt 运行时二次瘦身（目录版 122MB→76MB）

- 背景：插件化拆分后目录版 `_internal` 仍 122MB，用户预期不应有此体量；逐层 du 定位 PySide6 独占 92MB，插件重依赖（cv2/numpy/playwright/mitmproxy 等）确认已不在，剩余全是 Qt 运行时被 PyInstaller 官方 PySide6 hook 按"包目录"级别连带收集。
- 根因（pefile 解析产物全部 DLL/PYD 导入表证实，均与项目代码无关）：①hook 因 import QtGui 收集 `platforminputcontexts/qtvirtualkeyboardplugin.dll`（<1MB）→ 依赖 Qt6VirtualKeyboard → 依赖 Qt6Quick → 拖入 Qt6Qml 全家（约 17MB，纯 Widgets 应用零 QML 使用）；②imageformats 全目录中的 `qpdf.dll` 拖入 Qt6Pdf（约 5MB）；③默认携带软件 OpenGL 回退 `opengl32sw.dll`（约 20MB）；④96 个 Qt 翻译文件全量收集（约 7MB，实际只需 zh_CN）。单文件版 55MB 即同一套内容 zlib 压缩结果，不是内容更少。
- 实现：新增 `client_new/scripts/qt_slim.py`（`apply_qt_slim(a)` 原位过滤 Analysis 的 binaries/datas，两个 spec 共用），`QTRClientNew.spec` 与 `QTRClientNewPortable.spec` 在 Analysis 后调用；剔除上述 7 个 DLL + platforminputcontexts 整目录 + qpdf.dll + 非中文翻译，共 103 个条目；qwindows/qdirect2d 平台插件、Qt6Network/Qt6OpenGL/Qt6Svg、其余 imageformats 全部保留。
- 效果：目录版 `_internal` 122MB→76MB（-46MB/-38%）；单文件版 55MB→37.6MB。
- 文档：更新记录 `web/public/docs/updates/2026-09-12-client-new-qt-runtime-slim.md`（history.md 已加条目）。
- 验证：portable 与 onefile 构建均 exit=0；pefile 依赖一致性检查无新断链（Qt6Core 对 icuuc.dll 为延迟加载可选项，与瘦身前一致）；便携版启动冒烟通过（进程存活、fatal_error.log 无异常）。注意：构建前 dist 被运行中的旧实例锁定报 WinError 5，结束 QTRClientNew.exe 进程后重试成功。
- 遗留：无 GPU 驱动的远程桌面环境可能缺软件渲染回退（删 qt_slim.py 中 opengl32sw 规则重打即可）；非 zh_CN 系统 Qt 标准对话框文案回退英文；再往下瘦身需换 Qt 模块裁剪/静态构建方案。

## [2026-09-12] FEATURE | client_new Agent 页面信息精简（连接设置弹窗/去掉冗余地址行）

- 背景：mitmproxy 页信息栏精简后用户指出其他页面有同类初始显示冗余；离屏截图逐页核查 6 页，问题集中在 Agent 页——①地址下拉框下方整行重复展示 MAC/连接地址/状态信息；②地址后平铺最大发送/自动重试/重试次数/重试间隔/断线重连/低频间隔 6 个控件，1200px 宽度下顶栏溢出。
- 实现：①agent_page 移除 mac_value_label/ws_url_value_label/_build_ws_url，MAC 改内部字段 `_local_mac`（set_local_mac 接口不变），状态信息保留独立一行；②新增 ui/dialogs/agent_connection_setting_dialog.py（QFormLayout 两组：发送/断线重连，主开关未勾选时子项禁用联动），页面操作栏加「连接设置」按钮，保存后回写页面值副本并走既有 _save_quick_settings 链路；③配置行仅留 状态/地址/别名/显示日志；apply_config 与 _collect_data 输出键完全一致（无配置契约变化）；弹窗打开期间 apply_config 经 _sync_connection_setting_dialog_state 同步值（与浏览器设置弹窗同模式）；默认发送上限兜底 5KB 与配置模型对齐。
- 文档：新增用户说明 `web/public/docs/client/agent.md`（此前 Agent 页无用户文档）、更新记录 `2026-09-12-client-new-agent-page-declutter.md`（history.md 已加条目）。
- 验证：离屏截图顶栏单行无溢出、弹窗渲染正常；联动与保存回读断言通过；apply_config→_collect_data 回环一致；已移除控件无残留引用；py_compile 通过；ruff 与基线一致（4 处存量，新文件零新增）；tests/test_agent_start_nonblocking.py 通过（FakeWidget 接口未变）。
- 遗留：重连参数下次连接/重连时生效（与改动前一致，文档已注明）；其余 5 页核查无同类问题，未做改动。

## [2026-09-12] FEATURE | client_new 插件安装目录支持用户自定义（默认程序目录）

- 背景：上一版把插件运行数据固定到 %LOCALAPPDATA% 规避构建产物污染；用户希望恢复"绿色便携"默认（exe 所在目录），同时支持自定义安装路径并在修改时给出影响提示。
- 实现：①PluginConfigModel 新增 install_dir（空=默认）；PluginsConfig 配置文件路径 frozen 感知（打包态固定 exe 目录，helper 子进程 cwd 异常也能读到）；②manager.get_plugin_root() 动态解析（自定义 > 默认 exe/项目目录），plugin_dir 改动态；新增 set_install_dir(new_dir, migrate)（绝对路径校验/保存/按需迁移当前根目录已装插件）；_legacy_plugin_roots 迁移链（LOCALAPPDATA + 旧 exe 目录 → 当前根，启动时执行，覆盖升级与改回默认两个场景）；③插件对话框新增"安装目录"行（输入+浏览+保存），路径变化时三选影响提示（迁移已装插件/仅保存/取消），文案说明默认目录随程序目录、自定义目录可用性、dist 内需停 WinDivert 驱动。
- 文档：plugins.md"安装目录"章节重写、更新记录 `web/public/docs/updates/2026-09-12-client-new-plugin-install-dir-config.md`（history.md 已加条目）。
- 验证：离屏自测 10 项全过（默认根目录/切换并迁移/相对路径拒绝/恢复默认迁回/对话框一致）；py_compile 通过；ruff 较基线 +3 为防御性盲捕获。
- 遗留：默认目录回到程序目录后，"构建输出目录内装插件 + 重打包"的驱动锁定场景会重现（提示与文档已给出 sc stop WinDivert 处理办法）；修改目录需重启生效；仅保存不迁移时旧目录插件不再生效（文案已说明）。

## [2026-09-12] FIX | 插件运行数据与构建产物解耦（修复重打包 PermissionError: WinDivert64.sys）

- 现象：插件化后 `pyinstaller QTRClientNewPortable.spec --noconfirm` 报 WinError 5，指向 `dist/QTRClientNew_portable/storage/plugins/proxy/mitmproxy_windows/WinDivert64.sys`；插件化之前正常。
- 根因（叠加）：①frozen 态插件根目录原为 exe 所在目录 = COLLECT 输出目录，在构建产物里运行客户端并装插件后输出目录被运行数据污染；②local 模式加载的 WinDivert 内核驱动保持 RUNNING（sc query WinDivert 可见），.sys 被内核锁定，PyInstaller 清理输出目录删除失败。
- 修复（plugins/manager.py）：frozen 态插件根目录改 `%LOCALAPPDATA%/QTRClientNew/storage/plugins`（无 LOCALAPPDATA 回退 exe 目录，开发态仍 client_new）；activate_installed 启动时自动把 exe 目录旧 storage/plugins/<name> 迁到新位置（shutil.move，目标已存在跳过，异常仅记日志）。
- 现场处置：杀 QTRClientNew/redirector 进程 → 删被污染的 dist/QTRClientNew_portable/storage（此时 .sys 可删）→ 重跑 portable 构建 → 成功，输出目录仅 exe+_internal（128MB）。
- 文档：plugins.md 增加"安装后目录说明 + 重新打包注意事项"、更新记录 `web/public/docs/updates/2026-09-12-client-new-plugin-dir-decouple.md`（history.md 已加条目）。
- 验证：manager py_compile 通过、ruff 较基线 +1（迁移函数防御性盲捕获）；portable 与 onefile 构建均成功。
- 遗留：sc stop WinDivert 需管理员权限（本次环境无）；其他 storage 运行数据（config/logs）仍 cwd 相对路径，双击启动会写进输出目录但普通文件可清理，后续可一并迁 LOCALAPPDATA；升级用户若迁移因占用失败需手动处理。

## [2026-09-12] FIX | client_new mitmproxy 页面体验优化（证书引导/信息栏精简/窗口最大化）

- 背景：用户反馈四点——首次使用提示"找不到证书"无引导、顶部端口展示与设置重复、模式说明独占一行且运行方式不直观、启动窗口 1200x800 笔记本显示不全。
- 实现（ui/pages/mitmproxy_page.py + main.py）：①set_cert_status 在消息含"未找到"时追加"先点击「启动」运行一次代理，证书首次启动时自动生成"引导；②信息栏移除代理端口/Web 端口展示（apply_config 同步清理）；③删除独立模式说明 label，新增「?」按钮（信息栏右侧，tooltip 提示），点击 QMessageBox 展示 `_mode_hint_text`（_update_mode_hint 文案组装保留、去掉"当前模式说明："冗余前缀）；④main.py window.show() → showMaximized()。
- 文档：用户说明 `web/public/docs/client/mitm-proxy.md`（入口/首次使用/窗口显示/FAQ 更新）、更新记录 `web/public/docs/updates/2026-09-12-client-new-mitm-page-ux.md`（history.md 已加条目）。
- 验证：离屏自测 10 项全过（端口移除/问号按钮/启动方式保留/弹窗文案两要素/说明标签移除/证书缺失提示与按钮禁用/已信任不受影响）；py_compile 通过；ruff 与基线一致零新增。
- 遗留：启动最大化对全员生效，未做"记住上次窗口状态"；证书提示依赖上游"未找到"文案关键字；最大化观感需带屏环境肉眼确认。

## [2026-09-12] FEATURE | client_new 拆分「抓包代理」插件 + 菜单按插件显隐（阶段 2.5）

- 背景：插件化阶段 2 后继续把 mitmproxy（压缩态约 15MB）拆为第三个插件 `proxy`，并实现菜单按插件显隐。
- 实现：①plugins/manager 新增 proxy 定义（36 发行包：mitmproxy/mitmproxy_rs/mitmproxy_windows/tornado/aioquic/cryptography/pyOpenSSL/flask 全家/h2/hpack/wsproto/ldap3/argon2/attr(s)/pyparsing/sortedcontainers 等），构建脚本支持 entry_globs 通配收集带 Python 版本标签的顶层 pyd（_brotli/_cffi_backend）；②两份 spec 排除清单扩充 33 项、移除 mitmproxy/mitmproxy_windows 数据收集、hiddenimports 补 6 个主程序不可达 stdlib（struct/http.cookies/logging.handlers/wsgiref.validate/types/xml.dom.minidom——xml.dom 缺失在冒烟中实际暴露）；③main.py --mitm-helper 分支先激活插件，插件根目录改 frozen 感知（exe 目录，原 cwd 相对路径在 helper 下指向临时解压目录）；④helper_process 顶层 tornado 导入移入 ManagedWebMaster.running()（仅 mitmweb 模式）；⑤主窗口 _PLUGIN_GATED_NAV_ITEMS + _resolve_nav_items：未装 proxy 隐藏「mitmproxy」菜单，异常兜底保持完整菜单，Agent 页为连接核心常驻。
- 甄别原则：certifi/h11（httpx 共享）、Cryptodome（py7zr 使用）保留主程序。
- 文档：`web/public/docs/client/plugins.md` 更新（三插件+菜单显隐）、更新记录 `web/public/docs/updates/2026-09-12-client-new-proxy-plugin.md`（history.md 已加条目）、方案文档补阶段 2.5。
- 验证：开发态自测 12 项全过；冻结态冒烟——无插件 helper 报 ModuleNotFoundError mitmproxy 干净退出（预期）、有插件输出激活日志+ready 且 exit=0；缺口定位方法论：python -S + 白名单模拟冻结环境逐模块探针 + import 钩子记录导入链 80 个 stdlib + 与 PYZ/base_library.zip/builtins/PKG 扩展求差；exe 55MB（插件化累计 -45%）；PKG 中 mitmproxy/tornado/cryptography/WinDivert 残留 0；web-test 回归构建无影响。
- 遗留：升级插件内 mitmproxy 大版本时需重跑 stdlib/三方依赖缺口分析；菜单显隐与插件一致需重启刷新；Portable spec 未单独构建；冻结态真实抓包链路（local 模式+目标应用）未端到端回归；dist 残留 2 个无法终止的冒烟幽灵进程（无害，重启消失）。

## [2026-09-12] FEATURE | client_new 插件化瘦身（阶段 2）：重依赖拆插件、按需安装、异常隔离

- 背景：主程序 100+MB 中 cv2/numpy/pytesseract（仅桌面测试用）与 playwright（仅 Web 测试用）合计约 220MB（解压后），按分阶段方案阶段 2 拆为插件。
- 实现：①新增 `plugins/manager.py`（目录约定 storage/plugins/<name>/ 即 site-packages 内容，激活=插入 sys.path 前端；状态机 active/installed/missing；install_from_zip 校验 manifest+路径安全+备份原子替换+失败回滚；download_and_install 支持 {base}/{name}.zip + 可选 sha256 强校验；所有公开方法只返回 (ok,message) 不抛异常，异常一律记日志）；②main.py 在业务模块导入前 activate_installed()，激活失败仅 warning；③desktop_test_service.handle_request 入口守卫（cv2/np/pyautogui/pytesseract 缺失时返回结构化失败引导安装）、playwright_browser_runtime 错误文案指向插件管理、agent_server 既有 try/except 边界保持；④新增插件管理对话框（下载源配置+表格+在线下载/本地安装，后台线程+信号回 UI）与主窗口「插件」按钮入口；⑤两份 spec 新增 PLUGIN_EXCLUDES（cv2/numpy/playwright/PIL/pyautogui/pyscreeze/pymsgbox/pytweening/mouseinfo/pygetwindow/pynput/pytesseract）并移除 playwright 数据与 hiddenimports；⑥新增 scripts/build_plugins.py 从 .venv 打 zip（含 pyautogui 传递依赖与 dist-info，manifest.json+sha256）。
- 文档：用户说明 `web/public/docs/client/plugins.md`（新增）、更新记录 `web/public/docs/updates/2026-09-12-client-new-plugin-architecture.md`（history.md 已加条目）、方案文档阶段 2 状态同步。
- 验证：一次性自测 15 项全过（状态机/激活 no-op/zip 校验 7 项含越级路径拒绝与覆盖安装回滚/下载源缺省提示/桌面守卫/对话框实例化，跑完已删除）；py_compile 全过；主程序 PyInstaller 构建结果见更新记录补充。
- 遗留：插件首次安装需重启生效（后续可改调用期动态导入）；下载源待维护方部署托管地址；打包排除后需完整回归 Agent 桌面/Web 链路；Portable spec 未单独构建验证；OCR 仍需系统装 Tesseract。后续修复：build_plugins.py 的 dist-info 硬编码版本改为按发行包名动态解析，并修复 rsplit('-') 切在 dist-info 连字符上的匹配缺陷；desktop-test.zip 实构建 63.4MB（numpy 2.5.2/pillow 12.3.0）且回环安装验证通过。

## [2026-09-12] FEATURE | client_new mitmproxy 抓包性能优化三项 + 分阶段优化/迁移方案落地

- 背景：系统代理模式下全机器流量过代理出现请求排队慢；定位三个瓶颈——每条流量全量构造 FlowItem 上报 UI、mock 探测每请求新建 httpx.AsyncClient（每条重建 TLS 握手）、UI 每条流量逐条触发表格插入+统计+选中恢复致 UI 线程饱和。
- 实现：①入口过滤 `flow_filter_enabled/flow_filter_pattern`（mock_handle 请求钩子最前判断，命中完全放行不记录不 mock 不延迟；`.` 开头后缀匹配忽略大小写剔除 query，否则子串匹配；设置弹窗接入，update 命令热生效）；②MockHandle 实例级 AsyncClient 复用（连接池 50/keepalive 20/30s 过期，探测前清 cookie，跨 loop 自动重建，helper/proxy_core 会话结束 aclose）；③新增 `ui/widgets/flow_event_buffer.py` 缓冲层（250ms 定时器制批量 flush，超 500 条立即落盘，断点流量旁路先 flush 存量再立即写入保证顺序与放行即时性；模型新增 add_flows/update_flows 整块操作单次 changed 信号；修复批量插入裁剪超限缺陷——原 _trim_before_add 只裁现有行；移除逐条 debug 日志）。
- 文档：用户说明 `web/public/docs/client/mitm-proxy.md`（新增）、更新记录 `web/public/docs/updates/2026-09-12-client-new-mitm-performance-optimization.md`（history.md 已加条目）、分阶段方案 `wiki/features/client-new-optimization-and-go-migration-plan.md`（代理优化→插件化瘦身→pywebview UI→Go 迁移 POC 四阶段及评估结论）。
- 验证：一次性自测脚本 25 项全过（过滤 11 + 批量写入 6 + 缓冲层 8，跑完已删除）；改动文件 py_compile 与 helper/proxy_core 导入通过；uvx ruff 53 处告警中 48 处为存量基线（项目无 ruff 强制配置），新增 5 处为周边一致的 BLE001。
- 遗留：过滤默认开启，存量用户升级后静态资源不再出现在列表（可关闭）；刷新间隔 250ms 固定值未做成配置；真实抓包链路（local/系统代理连真实应用）未手工回归。

## [2026-09-11] FEATURE | AI 结果回帖消息形态开关与卡片字段白名单

- 需求：卡片化落地后补充两项配置——①显式开关控制回帖用文本还是卡片（模板留空时不再固定卡片）；②卡片模式下按配置字段裁剪区块。
- 实现：`aiResultFollowUp` 新增 `messageStyle`（card 默认 / text，仅 `template` 留空时生效；配置自定义模板始终纯文本，非法值回退 card）与 `cardFields`（白名单取值对齐 `TicketAiResultReplyCardService.CARD_FIELD_KEYS` 九项，留空全量展示、无效字段剔除、全无效回退全量、字段已配置但载荷为空不渲染、失败卡片「失败原因」始终保留）。归一化在 `TicketSyncConfigService._normalize_ai_result_follow_up_config`，白名单校验复用卡片服务 `normalize_card_fields`（该服务为纯格式化，无循环依赖）。`send_ai_result_thread_reply` 按形态判定并透传白名单，回帖日志增加 message_style 便于排查。
- 前端：`syncAutomation` 配置页「AI 分析结果话题回帖」组新增「消息形态」单选与「卡片展示字段」多选；字段多选仅形态为卡片时显示（v-if 隐藏不清空，符合配置页联动显示规范）；push_config 模式随组禁用；`useSyncConfig.js` 默认值/加载/保存三处同步。
- 文档：`web/public/docs/ticket-sync-automation.md` 配置表新增两行并重写消息形态说明、更新记录 `web/public/docs/updates/2026-09-11-ai-reply-style-switch.md`（history.md 已加条目）、wiki flows 11.2 行同步。
- 验证：新增 10 测试（形态判定 4 + 卡片白名单 6），`tests/test_ticket_ai_result_follow_up.py` 42 用例 + 12 子测试全过；`scripts/test_ai_result_card_push.py` 新增 trimmed 场景并经 `.env.dev` 群机器人 webhook 真实发送字段裁剪卡片（仅结论/根因/建议），飞书 `code=0`；改动文件 ruff 通过（config_service 11 处 E501 为存量基线）。
- 遗留：卡片字段白名单与卡片新区块（如后续新增展示字段）需保持 `CARD_FIELD_KEYS` 与前端选项同步，暂无单一事实源联动机制。

## [2026-09-11] FEATURE | AI 分析结果回帖卡片化（结论/根因/修复建议分区块展示）

- 需求：AI 结果话题回帖（`groupPush.aiResultFollowUp`）原为一条纯文本，工单号/标题/结论/根因/修复建议/置信度/链接挤在一块，群内阅读不友好，要求改为卡片式区分展示。
- 实现：新增纯格式化子服务 `modules/ticket/service/sync/ticket_ai_result_reply_card_service.py`（`TicketAiResultReplyCardService`，无 DB/无网络副作用）——成功卡片绿头：工单信息（两列字段、工单号带链接）+「结论/根因分析/修复建议」独立区块 + 可选「依据/风险项/后续动作」（载荷中存在才渲染，空字段不出 `-` 占位）+ 置信度备注（小数转百分比）+「查看工单」按钮；失败卡片红头：工单信息 +「失败原因」；单区块超 3000 字符截断防撑爆 30k 卡片上限。`TicketSyncNotifyService.send_feishu_thread_reply` 新增可选 `card` 参数（interactive 回帖），评论同步等既有调用方不传、行为不变。
- 形态判定：`aiResultFollowUp.template` 留空（内置默认）→ 卡片；配置自定义模板 → 保持纯文本（自定义模板依赖文本变量拼装，卡片无法表达，零兼容性破坏）。sendOn/幂等占坑/锚点/无锚点策略/replyInThread 全部不变。
- 文档：`web/public/docs/ticket-sync-automation.md`（消息形态说明段落）、更新记录 `web/public/docs/updates/2026-09-11-ai-reply-card-message.md`（history.md 已加条目）、wiki flows 11.2 行补消息形态语义。
- 验证：新增 `scripts/test_ai_result_card_push.py` 经 `.env.dev` 群机器人 webhook 真实发送成功/失败样例卡片，飞书返回 `code=0` 渲染正常（webhook 关键词校验需命中 `TRunner`，脚本已内置；正式链路走应用身份回帖无该限制）；`tests/test_ticket_ai_result_follow_up.py` 32 用例 + 12 子测试全过；改动文件 ruff 通过。webhook 渠道验证卡片结构渲染，正式回帖卡片 JSON 与其完全一致（reply 接口对 interactive 为飞书标准能力）。
- 遗留：卡片形态无配置项开关（模板留空即卡片）；如需"默认也走文本"的回退，配置任意自定义模板即可。

## [2026-09-11] FIX | 机台编号提取正则修复与唯一候选覆盖策略取消（INC00001952225 提示词修正不生效）

- 触发：用户修正 `aiSyncExtract` 提示词后模型已正确返回 `posNo=2`，但重新提取落库仍为 56，告警"模型POS=2与原文唯一机台候选POS=56不一致，已采用原文值"，`identify`/`log_pull_hints`/自动拉日志全部使用错误机台。生产库直查工单 `extra_data.ai_sync_extract`（cacheHit=False 证明提示词已生效）+ 本机复现正则定位。
- 根因（两点叠加）：① `_extract_all_explicit_machine_nos` 的"数字在前 POS 在后"分支匹配到标题 `[08/09 23:56 POS#2 ]` 中时间 23:56 的分钟（`:56 POS`），且消耗掉 POS token 使 finditer 无法再匹配紧随其后的 `POS#2`，唯一候选变成 56；② `_reconcile_machine_no_with_source` 的"原文唯一候选与模型冲突时硬覆盖模型值"分支把正则候选当真值，而正则每次提取重新执行，提示词修正的结果到不了落库层。
- 修复（配套两项）：① 正则三处调整——编号数字排除时间语境（后跟 `数字+冒号+数字` 含回溯绕过防护、前置紧邻冒号）、前置分支 POS 后加负向前瞻不吞后跟编号的 POS token、顺带修复 `N号POS` 分支数字组未捕获的存量缺陷；② 策略改为模型优先、正则仅兜底——模型值有效但不在候选中（不论数量）统一保留模型值并告警，仅模型值无效/未填写时用候选兜底，两个冲突分支合并。
- 文档：`web/public/docs/ticket-sync-automation.md`（归一化策略段落重写）、更新记录 `web/public/docs/updates/2026-09-11-ticket-ai-extract-machine-regex-and-priority-fix.md`（history.md 已加条目）。
- 验证：`tests/test_ticket_sync_ai_extract_safety.py` 16 用例全过（新增 INC00001952225 时间劫持回归、纯时间语境、`N号POS` 捕获 3 用例，原"唯一候选纠正"用例改写）；正则 11 场景脚本验证全符合预期；ruff 通过；全量 25 failed + 11 errors 经 stash 对比确认为分支存量问题。
- 遗留：存量已写错 posNo 的工单（如 INC00001952225 的 56）需等下次外部同步事件重提取或人工修正；提示词变更会使提取缓存（sourceHash+promptHash）自然失效。"手动设置不覆盖自动提取"的字段级 provenance/manual_overrides 机制未在本次实施，为后续独立需求。

## [2026-09-09] FIX | 自动AI分析复用记录开关语义修复（INC00001939452 未自动分析）

- 触发：用户反馈 INC00001939452（ticket_id=2048348852915200）日志已拉取成功但未自动执行 AI 分析，分析为手动触发。用 `incident_capture.py --skip-vm` 拉取服务端日志 + 生产库直查 `ticket_event`/`ticket_log_pull_record`/`sys_config`/工单 `extra_data.sync_state.automation.steps` 定位。
- 时间线还原：10:18/10:21 jiqing.shi 手工提交日志拉取（记录快照 `autoAiEnabled=false`）成功；10:22:03 bitable_pull 自动化执行，场景开关 `autoAiAnalysisOnBitablePull=true`、`logPullDefaults.autoAiEnabled=true`、条件 `not_successful+processing_two` 全部满足，但 log_pull 步骤命中"已存在相同拉取参数且成功的日志记录，跳过自动拉取并复用记录[2048350213553152]"，复用分支调用 `trigger_auto_ai_analysis` 时按被复用记录自身快照判断开关（false）→ 返回"未启用自动AI"跳过。`.env.prod` 与本问题无关（无自动 AI 开关，开关全部在 `sys_config` `ticket.sync.automation`）。
- 根因：场景级配置（自动化是否自动分析）与记录级快照（该记录创建时是否勾选自动AI）在"复用他人手工成功记录"场景下语义冲突，复用分支以记录快照为准导致场景配置失效。
- 修复：`TicketLogPullService.trigger_auto_ai_analysis/_trigger_auto_ai_analysis` 新增可选覆盖参数 `force_enabled/condition_override/agent_code_override/provider_code_override`（不传时行为不变，日志拉取自身链路仍按记录快照）；`ticket_sync_automation_service` 两处复用分支（命中相同参数成功记录 `:876`、仅自动AI复用最近成功记录 `:949`）传入本次自动化的场景配置覆盖值；`TicketAutoAiAnalysisConditionService` 抽出 `normalize_condition` 供覆盖条件归一化。
- 文档：`web/public/docs/ticket-sync-automation.md`（自动AI条件段落补复用记录语义说明）、更新记录 `web/public/docs/updates/2026-09-09-auto-ai-reuse-record-switch-override.md`（history.md 已加条目）。
- 验证：新增 2 个回归测试（复用分支透传覆盖参数、触发服务按覆盖开关对未勾选自动AI的手工记录正常提交），连同既有同步自动化复用/日志拉取守卫/AI finalize 场景测试共 33 用例全通过；改动文件 ruff 通过。测试公共打桩补 `get_similarity_config`/`build_ticket_text`（前日新增的相似检索链路使旧测试缺桩，属配套修复）。
- 遗留：本次改动涉及 `ticket_sync_automation_service.py:673` 附近的相似检索调用为工作区既有未提交改动，测试失败经确认与本次无关后仅在测试桩层修复，该未提交改动需随本分支一并交付。

## [2026-09-08] FIX | Agent 孤儿租约启动清理 + AI 回传协议瘦身（第三次 OOM 与"一直分析中"修复）

- 触发：2026-09-08 10:35 生产 fastapi 第三次被 cgroup OOM Kill（前日修复的 cgroup v1 oom_kill 采集首次实录 =1）。同日用户反馈 INC00001934853 / INC00001933577 "已分析完成，重试一直显示 AI 分析中"。
- 排查：① 自动取证脚本（`incident_capture.py`，部署平台 API + xterm WebSocket 终端 + VM，已随排查产物一并提交 `master_params_oom` 分支）5 分钟拿到 supervisord SIGKILL 记录与 oom_kill=1；② 容器内 python 直查 Redis 发现 `agent:ai_analysis:active` 残留被杀请求的租约（expires_at=10:59:36，lease 3900s），占满 max_concurrent=1 的槽位，10:38 的重试请求排队等到租约过期才自愈（阻塞 24 分钟）；③ 量化 Redis 结果缓存：回传体 8086KB 中 `result.raw_output`（完整 worker stdout）占 8068KB（99.7%），`analysis_result` 仅 17KB——OOM 直接诱因。
- 修复①（孤儿租约）：`AgentDispatchService.cleanup_orphan_active_leases(redis)` 清空全部 Agent 的 active 租约并标记 `status=failed, reason=orphan-lease-cleanup-on-restart`（SCAN 游标循环兼容 MemoryRedis；`_serialize_state` 新增 `message.extra` 透传）；启动钩子 `startup_handler(app)` → `cleanup_orphan_agent_leases(app)` 在 `app.state.redis` 就绪后调用，异常不阻塞启动。重启后重试从"等租约过期（最长 65 分钟）"变为秒级准入。
- 修复②（回传瘦身）：Agent 客户端（`client_new/services/ticket_ai_analysis_service.py`）两处回传点（真实执行 + 缓存命中）的 `raw_output` 截断为头部 `RAW_OUTPUT_SUMMARY_CHARS=8000` 字符，完整内容留在本地 `worker.stdout.txt`（`stdout_path` 已回传路径），回传体 4-8MB → 约 30KB；服务端（`ticket_ai_analysis_service.py`）新增 `_truncate_response_raw_output` 在响应接收入口就地截断（`RESPONSE_RAW_OUTPUT_MAX_CHARS=8000`），兜底旧版 Agent。失败诊断不受影响（结构化 error_message 优先 + 8KB 摘要足够 `_summarize_worker_error`）。
- 文档：更新记录 `web/public/docs/updates/2026-09-08-agent-lease-cleanup-and-response-slim.md`（history.md 已加条目）。
- 验证：新增 7 测试（孤儿租约清理/空场景/OOM 重启队列立即恢复回归、dict/模型截断/短文本保留/容错），`test_agent_dispatch_service.py` 8 用例 + 相关套件共 87 用例全通过；ruff 通过（client_new 17 个存量告警经 stash 基线对比非本次引入）。未做真实 OOM 演练（需部署后观察下一次重启恢复日志）。
- 遗留：容器内存 1.4GB→2GB 运维操作仍未落地（第三次 OOM 后最紧迫）；双端需同时发版完整生效（仅发服务端也有兜底）。

## [2026-09-07] FIX | 相似工单检索内存优化与监控缺陷修复（生产 OOM 重启排查落地）

- 触发：2026-09-07 12:31 生产 fastapi 进程被 cgroup 内存上限（1400MB）内核 OOM Kill，supervisor 自动拉起。VM 指标 + 日志 + 数据库交叉排查确认：直接诱因为 12:31:49 Agent 返回工单 AI 分析结果（raw_output 约 7.5MB）处理时瞬时越限；内存放大点包括相似工单检索全量加载向量（2664 条 × 1024 维 JSON，yield_per 迭代下 session 身份映射累积、GC 后单次 +31MB 不回落）、fastapi 09:51 一次 +309MB 未归因阶跃；排查过程还暴露三个观测缺陷（详见下）。
- P1 修复（相似检索内存）：`ticket_embedding_service` 三处向量扫描入口（`_search_embedding`、`search_embedding_records_by_vector`、`_search_local_hash`）统一收敛到新方法 `_score_embedding_pages`——按 `EMBEDDING_SCAN_PAGE_SIZE=500` 分页（`TicketDao.iter_ticket_embedding_pages`，独立 LIMIT/OFFSET 查询 + `object_ids` 白名单），每页处理完 `expire_all` 释放 session 实体；新增信号预筛 `_resolve_signal_prescreen_ids`：检索文本提取到错误码/Trace ID/Request ID（复用画像服务新增的 `TicketSimilarityProfileService.extract_signal_values`）时按 `ticket_similarity_signal` 索引筛候选，仅对候选做向量比对，可通过相似度配置 `signalPrescreenEnabled: false` 关闭（默认开启），无信号自动退回全量分页扫描。生产库只读实测：结果与旧逻辑完全一致；全量分页 11.45s / GC 后 +11MB（旧 yield_per 10.82s / +17MB，历史多次累积至 +31MB）；带错误码预筛 0.14s / +1MB。
- P2 修复（观测缺陷）：① `utils/metrics/process.py` cgroup v1 分支 `oom/oom_kill` 事件计数此前硬编码 0（本次排查无法用指标证明 OOM 的原因），现从 `memory.oom_control` 读真实 `oom_kill`（新增 `_read_v1_oom_kill`）；② `ticket_ai_analysis_service`/`ticket_log_pull_service`/`runner_service` 三处 `get_task_memory_observer("api")` 硬编码把 Worker 进程任务观测器改成 role=api，导致 `qtr_task_*` 指标与 fastapi 进程混在同一序列、`event=task_memory_*` 日志 pid 与 role 不符，全部改为无参调用按 `QTR_METRICS_ROLE` 环境变量判定（`task_memory.get_task_memory_observer` 文档注明业务代码不得传值）；③ `_peek_agent_result_cache` 在 lifespan 事件循环内调用 `asyncio.run` 必然报错（after 日志 12:31:59 可见），重启后 Agent 已回传结果的 AI 任务被误标失败——改为检测到运行中循环时借独立线程驱动协程。
- 新增（诊断能力）：`utils/metrics/memory_snapshot.py` RSS 阈值诊断快照——采集线程每 10 秒检查自身 RSS，超过阈值时临时开启 tracemalloc 追踪 5 秒、top 分配源写入 `logs/<日期>/memory_snapshot_<role>_<时间戳>` 后自动关闭。挂在 `collect.PushDataToServer` 主循环节拍上，不新增线程。用于归因 09:51 那类未解释的内存阶跃。
- 追加（同日，可视化配置）：诊断快照配置从纯环境变量升级为页面可视化——`sys_config` 键 `monitor.memory_snapshot.config`（JSON），新增 `modules/metrics/service/memory_snapshot_config_service.py` 与 `GET/PUT /monitor/metrics-collectors/memory-snapshot/config`（权限复用 `monitor:metrics_collector:list/edit`，路由注册在 `/{profile_id}` 之前避免误匹配）；`load_active_profiles` 轮询顺带经 `MemorySnapshotWatcher.apply_config` 热注入（配置改加锁 property），保存后约 5 秒全进程生效；环境变量 `QTR_MEMORY_SNAPSHOT_*` 保留为数据库行缺失时的回退来源。前端 `views/monitor/metrics/index.vue` 底部新增配置表单 + 说明告警条。
- 文档：`web/public/docs/ticket_similarity.md`（性能章节补两项优化）、`web/public/docs/memory-monitoring.md`（新增 2026-09-07 治理小节 + 诊断快照配置表 + v1 oom 计数/role 历史数据不可信提示）、更新记录 `web/public/docs/updates/2026-09-07-ticket-similarity-scan-memory-optimization.md`（history.md 已加条目）、wiki 本流程文档同步。
- 验证：新增测试 8 个（分页扫描/会话释放/预筛启用关闭/信号提取/cgroup v1 oom 读取/快照开关与冷却），更新 1 个旧 mock（`list_ticket_embedding_records` → `iter_ticket_embedding_pages`）；相关 6 个测试文件 66 用例全通过，`test_ticket_processing_metrics.py` 3 失败经 git stash 基线对比确认为存量问题；改动文件 ruff 通过；生产库只读端到端验证见上。可视化配置追加 3 个测试（payload 钳制/watcher 热更新/配置服务读写），`test_memory_metrics.py` 16 用例全通过；前端 `npm run build:prod` 通过。
- 遗留：fastapi 09:51 +309MB 阶跃未归因（建议部署后在「资源采集服务」页面开启诊断快照观察）；容器内存 1.4GB→2GB 与 Grafana `memory_pressure>0.85` 告警为运维操作未落地；分页 OFFSET 深翻页在向量数万条后退化，届时接入 Qdrant（代码已支持）。

## [2026-09-07] FEAT | 日志版本号提取正则收紧并支持可视化配置

- 触发：用户反馈日志中 `launcher_version:1.0.6.8`（启动器版本）被误提取为工单版本，正确版本应为 `ms_h:1, ms_l:1, ls_h:6, ls_l:8, version:1.1.6.8` 行的 `1.1.6.8`；`OpenGL parsed version: 4, 6` 也存在误提取风险。
- 根因：原正则 `(?:版本号|版本|version|...)\s*[:：=]\s*(...)` 对 `version` 无左边界（`launcher_version` 子串命中）、版本值无形态约束（单数字 `4` 命中），且"首个命中即返回"，误报行先出现即抢占结果；该正则在 3 个服务文件中重复硬编码，不可配置。
- 修复：新增 `modules/ticket/util/ticket_log_version_extract_util.py` 收敛全部版本提取逻辑——日志链路默认正则锚定 `ms_h/ms_l/ls_h/ls_l` 特征行并要求 `x.y.z` 起步版本形态；工单标题/描述文本链路用独立兜底正则（`version` 前禁止字母/下划线 + 同样版本形态约束）。正则列表接入日志拉取存储配置 `versionExtractPatterns`（`TicketLogPullStorageConfigModel`/`TicketLogPullPostProcessConfigModel` 新增字段，归一化时非法项过滤、全空回退默认），两条日志链路（正文回填 `ensure_ticket_version_id_from_log`、下载后处理 `extract_and_update_version_key`）均按配置读取；3 处旧 `VERSION_PATTERN` 类属性全部删除，调用方改走 util 公开函数。
- 前端：同步自动化页「来源与拉取」→「存储与资源限制」卡片「下载完成后处理」区块下方新增「版本提取正则」JSON 数组 textarea，随存储配置一起保存；`useLogPullStorageConfig.js` 负责 JSON 校验（非法时阻断保存并提示）。
- 效果：三行混合日志（OpenGL 行、launcher 行在前，ms_h 行在后）整段与逐行提取均只返回 `1.1.6.8`；自定义正则（如改提取 launcher 版本）与回退默认正则路径均验证可用。
- 文档：`web/public/docs/ticket_log_pull.md` 存储配置表新增 `versionExtractPatterns` 行及专节说明；更新记录 `web/public/docs/updates/2026-09-07-log-version-extract-pattern-config.md`；wiki `flows/ticket-automation-flow.md` 第 8 步已更新。
- 验证：新增 `tests/test_ticket_log_version_extract.py` 7 个用例 + 更新 `tests/test_ticket_version_key_normalization.py` 1 个用例，9 个全通过；改动文件 ruff 通过；`test_ticket_sync_mapping_boundary.py` 13 个失败经 git stash 基线对比确认为存量问题（`detected_version_key` 属性缺失，与本次无关）；前端 `vite build` 通过。

## [2026-09-06] FEATURE | 资源采集服务可视化配置

- 背景：资源指标推送配置原本写死在 `.env.*`（VM_URL/VM_USER/VM_PASSWORD/VM_JOB/VM_INSTANCE/VM_MERCHANT/QTR_METRICS_EXTENDED_ENABLED），修改或启停需要改配置文件并重启 API/Worker/Beat 三个进程。
- 方案：新增数据表 `metrics_collector_profile`，每行一个采集服务实例（推送地址、认证密文、标签、间隔、批次、超时、扩展开关、启用状态、revision）；新增后端模块 `server/modules/metrics/`（controller/service×2/dao/entity/util 分层），菜单与权限注册在 `modules/metrics/perms.py`，挂在「系统监控」目录下，权限码 `monitor:metrics_collector:*`。
- 热生效机制：`MetricsCollectorRuntimeService` 由 API lifespan、Celery `worker_ready` 信号、Beat `setup_schedule` 三处接入；采集线程（`utils/metrics/collect.py` 重构为多通道模型）不访问数据库，运行时服务每 5 秒加载启用配置转换为 `CollectorProfileSnapshot` 注入线程，按 `revision` 比对热生效；推送结果经 `result_listener` 回调回写配置行供页面展示。
- 兼容处理：env 兜底逻辑按要求移除，`MetricsSettings`/`MetricsConfig` 已删除；`QTR_METRICS_ROLE` 保留用于角色标签。升级后无启用采集服务则指标停止推送，需在页面新建。
- 前端：新增 `web/src/views/monitor/metrics/`（列表 + 启停开关 + 弹窗表单）与 `web/src/api/system/metricsCollector.js`，接口前缀 `/monitor/metrics-collectors`。
- 异常隔离：采集器构建失败跳过采集、扩展指标失败不影响基础指标、数据库不可用保留现有通道、推送结果回写失败仅记 debug 日志，任何采集/推送异常不冒泡到主业务。
- 验证：新模块导入与 `server.py` 全量导入链通过；`uv run ruff check` 无新增问题类别（B008/B019/E501 为项目既有基线）；`npm run build:prod` 构建通过；现有 `tests/test_memory_metrics.py` 语义已对齐（多通道模型）。

## [2026-09-06] FIX | 资源指标 role 标签分层（分组混乱修复）

- 现象：VM 中 blue 组的 `cpu_usage_percent`、`memory_used_mb`、`qtr_cgroup_*` 等 6+ 项机器/容器级指标被拆成 api/celery_beat/celery_worker 三条序列（三进程读到的是同一份数据，值几乎相同），面板按机器聚合时 sum 会三倍虚高；2026-08-27 扩展指标上线前的进程序列则缺失 `role`，三个进程互相覆盖同一条 `qtr_process_*` 序列，RSS/CPU 曲线呈锯齿跳变无法归因。
- 根因：`collect.py` 对所有指标统一附加标签，未区分指标归属层级——机器级数据不该带 `role`，进程级数据必须带 `role`。
- 修复：`_format_samples`/`_labels`/`_append_metric` 增加 `with_role` 维度：machine 与 cgroup 指标强制剥离 `role`；`qtr_process_*` 与 `qtr_task_*` 强制携带 `role`。`role` 引入时间经 VM 数据回溯确认约为 2026-08-27（扩展指标上线），该日期前的历史序列存在覆盖问题。
- 附带发现：VM 中存在 `machine=home`（instance=TEST，无 role）的旧环境数据，已于 2026-09-03 左右停止推送；`machine=dev` 仅存在于 30 天前，均为历史遗留非当前链路。
- 验证：新增 `test_machine_level_metrics_do_not_carry_role_label` 与 `test_legacy_mode_samples_exclude_extended_metrics` 两个回归用例，tests/test_memory_metrics.py 7 个用例全部通过；ruff 无新增问题。

## [2026-09-06] FIX | 资源采集服务配置轮询未生效（Grafana 无指标）修复

- 触发：用户反馈 `.env.dev` 环境部署最新代码、已在「资源采集服务」页面配置启用采集服务后，Grafana 仍搜不到 `memory_pressure{instance="TEST_ENV", machine="home", job="QTR"}` 等任何当前链路指标。
- 根因：采集线程 `PushDataToServer` 启动时 `_profiles` 为空，`_collect_tick` 无通道直接 return；而本应周期注入配置的 `replace_profiles` 全仓库无任何调用方——`PROFILE_POLL_SECONDS = 5` 只有定义无使用，`poll_and_apply()` 无调用方，三个进程（server.py role=api、celery_app.py role=celery_worker、celery_scheduler.py role=celery_beat）启动后无人喂配置。数据库配置行本身正确（machine=home），只是从未进入线程；wiki 此前描述"周期加载"与实际代码不符。
- 修复：`collect.py` 新增 `PROFILE_REFRESH_SECONDS = 5` 与 `profile_provider` 回调（保持线程不直接访问数据库边界），主循环每秒节拍先执行 `_refresh_profiles_if_due()`：首轮立即加载、之后每 5 秒刷新，回调异常记日志并保留现有通道；`MetricsCollectorRuntimeService.start(role)` 启动时注入 `profile_provider = lambda: load_active_profiles(role)`；`load_active_profiles` 数据库异常语义从"返回空列表"改为"向上抛出"（空列表会令线程误清空通道，抛出由线程捕获保留通道）。
- 效果：api/celery_worker/celery_beat 三进程统一自驱动轮询，页面启用采集服务后最迟 5 秒开始推送，配置增删改/启停 5 秒热生效（与既有文档描述一致，此前实际不生效）；观察点：状态接口 `activeProfileIds` 从空数组变为已加载配置 ID，日志出现"采集通道启动: profileId=…"。
- 文档：更新记录 `web/public/docs/updates/2026-09-06-metrics-collector-profile-polling-fix.md`（history.md 已加条目）、wiki 流程文档 `flows/memory-growth-monitoring.md` 采集链路描述已修正。
- 验证：`tests/test_memory_metrics.py` 新增 3 个回归用例（轮询回调热生效+异常保留通道、无 provider 保持空通道、运行时服务必须注入回调），10 用例全通过；改动文件 ruff 通过；全量 pytest 27 失败/11 错误经 git stash 基线对比确认为存量问题（ticket/ast 模块），与本次无关。未做真实推送端到端验证（需 dev 环境重启进程后看 VM 数据）。

## [2026-09-06] FIX | 凭证编辑占位符回填与自动刷新可见性修复

- 触发：用户反馈①新增/编辑凭证不填登录账号会报错，登录接口 JSON 请求体默认填入账号密码占位符，手动清除后下次编辑又自动填回，每次都要手动删；②`.env.prod` 环境 UAT 凭证能登录、定时刷新任务也开着，但凭证仍会过期。
- 根因①：`CredentialDialog.vue` 的 `ensureLoginRequestDefaults()` 无法区分"未初始化"和"用户显式清空"，每次打开编辑框/切换认证方式都把 `{}` 请求体改写为账号密码模板，保存时 `validateRequestTemplateVariables()` 因 secret 缺 username/password 报错；且后端 `update_credential` 对 secret 做合并式更新（只增不删），编辑页明文回填机制下清空账号保存后旧值仍留在密文里，下次编辑又被回填。
- 根因②（生产库只读核实）：定时任务 `refresh_credentials` 正常（interval 30min、run_count=1102、每 30 分钟成功刷新 erp-prod）；UAT 三凭证（erp-uat-gray02/06/08，http_login 模式）`auto_refresh_enabled=0`，8-17 起再无刷新记录且无任何跳过提示；`expire_time` 全为 NULL（前端无到期时间入口），临期刷新路径不可达。
- 修复：默认模板仅新增注入（编辑不再改写）、登录接口加"恢复默认模板"按钮、编辑保存时已回填主字段清空即从密文删除（`_drop_empty_secret_fields`，替代"留空保留原值"）、变量校验报错文案指引化。可见性：凭证列表加"自动刷新"+"最近刷新"列；`refresh_due_credentials` 跳过原因细分（auto_refresh_off/not_due/invalid_config/lease_conflict）并写任务日志，未开启自动刷新的 HTTP 凭证每天最多一条 `auto_refresh_off` 审计日志；编辑页补"到期时间"字段（`expire_time` 后端本已支持）。
- 数据操作：UAT 三凭证 2026-09-06 00:09 用户已自行在页面开启自动刷新（7200 秒，留有 update 审计日志）；本次幂等脚本检测到后跳过，未重复写入。
- 清理：`credential_refresh_service.py` 删除 4d3a4794 引入的重复方法（`_execute_http_auth_step`/`_execute_http_refresh_with_login_fallback` 各定义两次）与死代码 `_apply_response_mapping`。
- 文档：`web/public/docs/credential_management.md`（清空即删除、默认模板、跳过原因、到期时间）、更新记录 `2026-09-06-credential-edit-semantics-and-auto-refresh-visibility.md`、本 wiki 流程文档同步。
- 验证：见当日会话验证记录（pytest/ruff/前端构建）。

## [2026-09-05] FIX | 工单页面表格横向滚动条拖拽不灵敏修复

- 触发：用户反馈工单相关页面凡有表格处，底部横向滚动条鼠标拖动不灵敏（鼠标移动很远表格只动一点），shift+滚轮正常，要求分析原因并按方案 A（升级依赖）处理。
- 根因：Element Plus 2.10.0 官方缺陷。el-table 滚动由 el-scrollbar 接管且原生滚动条被 CSS 隐藏（`scrollbar-width:none` + `::-webkit-scrollbar{display:none}`），拖动的是自绘 thumb，坐标换算在 `scrollbar/src/thumb2.js`：`startDrag` 只记录 `baseScrollHeight`（漏了水平方向应有的 `baseScrollWidth`），`mouseMoveDocumentHandler` 横向也误用 `scrollLeft = 百分比 × baseScrollHeight / 100`，横向拖动灵敏度被压缩为约 scrollHeight/scrollWidth 倍（日志表格内容极宽，600/4000≈0.15，即移 100px 动 15px）。纵向恰好用 scrollHeight 误打误撞正常；shift+滚轮走 wrap 层原生滚动（1:1 像素）不经换算所以正常。官方 changelog 2.10.2（2025-06-13）"Components [scrollbar] horizontal scroll drag invalid"（PR #20953，关联 issue #20951 及 #20957/#20960/#20969/#20984 等一串 el-table 反馈）。项目在 c4f80eac（2025-12-16）恰好升到 2.10.0 落入坏区间。此 bug 影响全站所有 el-scrollbar 横向拖拽（含下拉框），工单页感受最明显。
- 修复：`web/package.json` element-plus 2.10.0 → 2.10.7（同 minor 最新补丁，含 2.10.2 拖拽修复 + 2.10.5/2.10.6 滚动条 resize 修复；核对 2.10.3~2.10.7 changelog 无破坏性变更，2.10.5 另修表格隐藏时宽度计算错误、dropdown hover 异常滚动）。零业务代码改动。
- 验证：安装后检查 `node_modules/element-plus/lib|es/components/scrollbar/src/thumb2.js` 已含 `baseScrollWidth` 且横向分支改用它；`npm run build:prod` 两次通过（36.9s 无 error）。未验证：真实浏览器手动拖拽（需连库环境登录后抽查工单列表/日志拉取记录/详情页，注意确认 `:deep(.el-scrollbar__bar)` 加高、thumb `min-width:48px` 覆盖仍生效）。
- 文档：新增 `web/public/docs/updates/2026-09-05-table-horizontal-scrollbar-drag-fix.md`（重建后 docs-index.json 已收录）；本 wiki 记录。
- 追加（同日晚）：Jenkins docker 构建报 `npm ci` 50 条 Missing rollup@4.63.1。根因：当日 `npm install element-plus` 时 npm 顺带删除 lockfile 中 unimport/unplugin-auto-import 下两条嵌套 rollup@4.63.0 条目且未正确写回（顶层 rollup 被 0.25.8 古老传递依赖占位，4.x 只剩 vite/node_modules/rollup），`npm ci` 校验对缺失位置重解析出 4.63.1 与残留 4.63.0 全对不上；本地 build 正常是 node_modules 已就位不依赖 lockfile 重建。本地 `npm ci --dry-run` 完整重现 50 条 Missing。修复：重跑 `npm install` 生成一致 lockfile（850 插入/263 删除），补齐 rollup 4.63.1 全平台二进制 50 条；再用 `--registry=https://registry.npmmirror.com` 重装并把 51 条 `resolved`（element-plus 本体 + rollup 系列）从 npmjs.org 统一 sed 改写为 npmmirror（仓库 HEAD 约定全量镜像源），避免依赖 npm ci 的域名回退行为。验证：`npm ci --dry-run` Missing 0 条、JSON 解析合法、`npm run build:prod` 通过（36.96s）。教训：npm install 的"顺带去重"会产生 lockfile 与实际依赖树不同步的状态，改动依赖后交付前应跑一次 `npm ci --dry-run` 验证 CI 兼容性。
- 追加二轮（同日 22 时）：Jenkins 复跑仍报 `npm ci` Missing，但收敛为 2 条 `Missing: rollup@4.63.1` 主包条目（平台二进制已齐）。真正根因：本机 node v25/npm 11.6.2 生成的 lockfile 自家 `ci` 校验通过，但 Jenkins node:22-alpine 自带 **npm 10.9.8** 校验不认——npm 11 写 lockfile 时把 `unimport/node_modules/rollup`、`unplugin-auto-import/node_modules/rollup` 两条嵌套主包条目省略（仅保留 53 条 `@rollup/rollup-*` 平台二进制），npm 10 的校验逻辑要求主包条目必须存在。教训：**lockfile 必须用与 CI 相同的 npm 大版本生成**（Dockerfile 基镜像 node:22-alpine → npm 10.x；本机 node 25/npm 11 不行）。修复：`npx --yes npm@10.9.8 install --registry=https://registry.npmmirror.com` 重新生成，两条嵌套主包条目（rollup 4.63.1，resolved 均为 npmmirror）恢复，全文件 0 条 npmjs.org URL；再用 `npx npm@10.9.8 ci --dry-run` 验证 Missing 0 条（与 Jenkins 同版本校验，非本机 npm 11 自验）；`npm run build:prod` 通过（38.19s）。另：用户在二轮前已自行提交 d1264a4f（lockfile 850 行版）与 c5d0eea2（审计依赖），本轮修复基于 d1264a4f 之上。
- 备查：当时考虑过 patch-package 修补（方案 B，锁版本维护负担）和运行时拦截 thumb 自实现拖拽（方案 C，侵入大），均不如升级；后续若升 2.11.x，2.11.1 还会优化 thumb 尺寸计算。

## [2026-09-04] REFACTOR | 工单同步配置页面按入库执行顺序重组

- 三轮（同日）：用户反馈底部"保存配置"按钮悬在半空。根因是二轮为治横向滚动给页面根加的 `overflow-x: hidden`——CSS 规定 overflow-x:hidden 会把 overflow-y 连带从 visible 变 auto，页面根自己变成滚动容器，`position:sticky` 的吸附参照从外层主内容区变成这个不滚动的根元素，吸底失效、按钮退回文档流末尾。修复：改为 `overflow-x: clip`（只裁剪、不产生滚动容器），横向滚动防护与 sticky 吸底兼容。浏览器验证：滚动到内容中部时按钮 bottom 恒等于视口高（900/900），页面无横向溢出。此坑已写入 wiki 流程文档的自适应约束（新增裁剪需求一律用 clip 不用 hidden）。

- 二轮（同日）：按用户反馈做自适应与弹窗收敛。① `el-container` 换块级 `config-tabs-wrap` + 全链路 `min-width:0` + 表格 `width:100%!important`（超宽列在表格内部滚动）+ 页面根 `overflow-x:hidden`，根治横向滚动；② ①字段识别与映射卡片改摘要+「设置」弹窗（6 组映射+3 正则，跟随主保存）；③ 删除"日志拉取配置"页签，三块配置移入"⑦ 同步后自动化"卡片「日志拉取设置」弹窗——拉日志默认值跟随主保存（弹窗底部按钮直调 `handleSave`），存储与资源限制、日志拉取外部接口配置保留各自独立保存按钮立即生效，弹窗顶部 alert 说明保存方式，回应"独立保存按钮弄成弹窗不友好"的顾虑；④ 紧凑化（卡片 padding 14/16、表单 margin 12、mt16→12、卡片头 wrap）；⑤ 弹窗内 el-col 在 ≤768px 降单列——坑点：Element Plus 百分比列宽是 `width:50%` 而非 flex，媒体查询只覆盖 flex 不生效，必须同时覆盖 `width:100%`（浏览器实测 700px 视口两列堆叠后才修正）；⑥ 页签加 `lazy`。
- 验证：`npm run build:prod` 通过；浏览器静态渲染验证三项全过（页面 scrollWidth==clientWidth 无横向滚动、5×400px 列只在表格内部出现滚动条、窄屏弹窗单列堆叠）。dev 后端 MySQL（192.168.100.12）网络不可达无法登录真实系统，视觉走查待用户在可连库环境确认。
- 文档：用户说明页签表改 6 个并补两个弹窗入口说明，changelog 补二轮记录，wiki 流程文档同步。
- 一轮改动见下方原始记录。

### 一轮原始记录

- 触发：用户反馈工单同步配置页面配置太多太乱，要求按实际执行顺序调整和聚合，且同一配置不要出现在多个地方。
- 分析：延后后处理 `execute_deferred_sync_post_process` 真实执行顺序为 自动化范围闸门 → AI 提取 → 标题 → 翻译 → AI 分类 → 自动化（识别/拉日志/AI）→ 向量 → 发布收敛+群推送；旧页面按存储结构分组，场景开关在 5 张卡片重复出现（4 种命名风格 ×4 场景共 31 个），连接凭据在 6 处平铺。
- 改动（仅 `web/src/views/ticket/syncAutomation/index.vue`，零后端改动）：页签重组为 入库流程/来源与拉取/日志拉取配置/评论同步/通知任务/统计与分类/操作 7 个；入库流程卡片按执行顺序编号 ⓪~⑧；新增"场景 × 步骤 开关总表"聚合全部 31 个场景开关（动态绑定 `form[section][field]`，路径与原静态绑定逐一核对一致；翻译/AI分类/群推送行带与后端语义一致的总开关）；移除卡片内重复的 31 个静态开关列；识别规则+映射配置合并为"① 字段识别与映射"卡；主动拉取/邮箱补全/汇总统计/按人催办的连接字段收入"连接与凭证覆盖"折叠区（留空继承 bitableCommon/feishuAuth，隐藏不清空）；"来源与拉取"新增只读"连接解析预览"（模拟 `resolve_bitable_runtime_config` 继承顺序）；远端同步 `credentialBindingId/origin` 从飞书凭证卡迁回远端同步卡；"指定工单手动自动化"从主动拉取卡拆出为独立卡移入"操作"页签。
- 坑点：① 折叠区把 `el-col` 直接搬进 `el-collapse-item` 违反 el-row/el-col 嵌套结构，4 处均补包 `el-row`；② 飞书凭证卡里原本混放了 remoteSync 的两个字段（视觉分组错误，非存储错误），迁移时严格保持 v-model 路径不变；③ Windows 下无独立 python，用 `server` 的 `uv run python` 执行重排脚本，脚本执行后删除。
- 验证：`npm run build:prod` 通过（35.8s 无 error）；新旧 v-model 绑定 diff 确认零字段丢失（31 个开关由静态转总表动态绑定）；后端未改动，ruff 805 存量告警与本次无关。
- 文档：重写 `web/public/docs/ticket-sync-automation.md`（按新页签结构、补执行顺序章节与开关总表键位对照）；新增 `web/public/docs/changelog/2026-09-04-sync-automation-page-reorg.md`；wiki `flows/ticket-external-sync-flow.md` 补"配置页面分组"章节。
- 明确不做（P5 备选）：不改配置键命名、不抽独立 `sceneMatrix` 存储结构——需要迁移与兼容读取，待展示层稳定后评估。

## [2026-09-04] FIX+PERF | 新版客户端 Agent 连接服务器点击卡死修复

- 触发：用户反馈新版客户端 Agent 菜单点击"连接服务器"后页面卡住直到连接成功或失败。
- 根因：点击在 UI 线程同步执行两类阻塞操作——① `AgentClientService.start()` 在启动连接线程前首次导入 `server.agent_server`（级联 playwright.async_api、pyautogui、cv2、py7zr 等，`-X importtime` 实测 1458ms：httpx 754ms、ticket_ai_analysis_service 674ms、pyautogui 415ms、cv2 209ms）；② `AgentController.start()` 同步调用 `get_active_mac()`（UDP socket 连 8.8.8.8 探测出口 IP + psutil 枚举网卡，网络不佳秒级阻塞）与 `AgentConfig.read_config()` 磁盘 IO。事件循环被占死导致界面假死。
- 修复（`client_new/services/agent_client_service.py`）：`start()` 不再在调用线程导入重模块，首次导入与 `MAX_MESSAGE_SIZE` 设置全部移入 `_thread_main` 后台线程；`_agent_server_module()` 双重检查锁（`_AGENT_SERVER_LOCK`）保证只导入一次且仅在后台线程；新增 `is_running()` 区分"准备中/已启动"；`update_runtime_config()` 增加模块已加载守卫，避免保存配置在 UI 线程误触发导入。
- 修复（`client_new/controller/agent_controller.py`）：新增 `_ConnectPrepareThread` 把 `get_active_mac()` 与配置读取移出 UI 线程；`start()` 两段式——UI 线程仅状态校验+置灰（同步 0.4ms，实测），`starting` 即时生效，准备完成后主线程回调 `_on_connect_prepared` 再发起连接；`stop()` 补连接准备阶段取消分支；`shutdown()` 等待准备线程退出。
- 坑点：重写 `_agent_server_module()` 时丢失 `global` 声明触发 ruff F823（函数内既有读取又有赋值），运行即 UnboundLocalError，靠 ruff 对照基线发现修复。
- 验证：新增 `client_new/tests/test_agent_start_nonblocking.py`（FakeWidget+QCoreApplication 事件循环模拟 UI 线程，卡顿监控 >200ms 零记录；update_runtime_config 不触发导入；连接被拒后正确落回 stopped）；ruff 改动文件 4 告警与基线完全一致零新增；既有 test_ticket_ai_task_cancel 3 用例通过。未验证：真实 GUI 手写连点场景（需人工确认），逻辑上状态机已防重入。
- 文档：新增 `web/public/docs/updates/2026-09-04-client-agent-connect-nonblocking.md`，history.md 同步，wiki `entities/services/new-client-services.md` 补线程边界约束。

## [2026-09-03] FIX | 工单AI分析结果schema清洗与失败分支崩溃修复

- 触发：INC00001920244（task_2046322511408128，prod，Provider shuidi / ai-router / deepseek-v4-flash-0731）AI 分析失败。Worker 正常退出且 result.json 内容完整，但 Agent 报 `AI_WORKER_RESULT_INVALID`（`ticket_no`/`merchant_name`/`version`/`root_cause_type` 为 schema 外额外字段、`$.evidence[0..5]` 期望 string 实际 object），随后又抛 `UnboundLocalError: invalid_result_token_usage` 把真实失败原因覆盖为 `AI_WORKER_EXECUTION_ERROR`。
- 根因一（schema 违规）：deepseek-v4-flash 经 ai-router 中转时 codex `--output-schema` 未真正约束模型输出，模型自行附加 schema 外字段并把 evidence 写成 `{source, content}` 对象数组；结果内容质量完好仅结构不符。根因二（崩溃）：`client_new/services/ticket_ai_analysis_service.py` 结果无效分支中 `invalid_result_token_usage` 在 `report_task_span` 使用之后才赋值，任何走该分支的任务必然二次崩溃。
- 清洗修复：新增两端同规则的纯函数清洗（schema 校验前的保守归一化）：①剔除 `additionalProperties=False` 时的 schema 外字段；②evidence 元素为 `{source, content}` 对象时拼接为 `"source: content"` 字符串；③其他非字符串元素 JSON 序列化保留信息。清洗动作写日志可审计；清洗后仍走完整 schema 校验，防线未绕过；明显非法结果依旧按原逻辑失败上报。服务端 `server/modules/ticket/util/ticket_ai_result_schema_util.py`（`TicketAiResultSchemaUtil`），Agent 端 `client_new/services/ticket_ai_result_schema_service.py`（`TicketAiResultSchemaService`）。
- 接入点：服务端在 Agent 回传解析后、`_normalize_analysis_result` 与 `_validate_analysis_result_schema` 之前清洗；Agent 端在 `_parse_worker_output.accept_candidate` 与 `_load_cached_result`（缓存复用路径）清洗后再校验。清洗只影响内存结果，不回写工作区 `result.json` 原始文件。
- 崩溃修复：结果无效分支改为先提取 `invalid_result_token_usage` 再上报 span 再返回。
- 提示词加固（两端）：第 6 条明确"禁止输出 schema 外字段（点名 ticket_no/merchant_name/version/root_cause_type）；evidence 必须字符串数组、格式 `来源文件路径:行号: 证据内容摘要`，禁止 `{source, content}` 对象"。注意 f-string 内 `{source, content}` 必须写成 `{{source, content}}`，否则 ruff F821。
- 变更传播链：`server/modules/ticket/service/ai/ticket_ai_analysis_service.py` / `server/modules/ticket/util/ticket_ai_result_schema_util.py` / `client_new/services/ticket_ai_analysis_service.py` / `client_new/services/ticket_ai_result_schema_service.py` -> 工单域知识页。
- 验证：用真实失败 result.json 验证清洗前 12 条违规（与线上日志一致）、清洗后 0 条，`_parse_worker_output` 完整链路解析成功；边界用例（仅 content、数字/None 元素、合规结果零动作、schema 要求对象时不误清洗）通过。client_new 新增 6 回归用例（`tests/test_ticket_ai_result_schema_sanitize.py`）+ 既有 AI 测试（引号修复/失败契约/鉴权诊断/token 用量/可观测/Codex 配置/取消/锁心跳）全部通过；server ruff + 提示词测试 5 用例通过。未验证项：真实 Agent 重跑该工单（需重启 Agent 后重新提交分析）。
- 文档：新增 `web/public/docs/updates/2026-09-03-ticket-ai-schema-sanitize-and-unbound-fix.md`，history.md 同步。

## [2026-09-03] FIX+PERF | 相似召回精确信号缺陷修复与相似结果 Redis 缓存

- 触发：量化分析（生产库只读查询：2109 工单、1647 条 bge-m3 symptom 向量、覆盖率 85.5%、外部同步/导入/远端拉取场景开关为 false 为缺口主因——用户确认为故意配置）后确认后台任务化在当前量级不必要，改为修召回缺陷 + 结果缓存。
- 缺陷修复：`ticket_hybrid_similarity_service.search_by_vector` 精确信号候选扩展的 `for ticket_id in signal_hits` 缩进在 `for signal_type` 循环外，`signal_hits` 逐轮覆盖导致只消费最后一种信号（error_code）命中，Trace ID/Request ID 命中候选全部丢失；修复后三类信号命中均进入候选池（`setdefault(0.0)` 进重排加分：trace 0.55/request 0.45/error_code 0.35）。
- 结果缓存：新增 `ticket_similar_result_cache_service.py`。缓存对象为 `TicketReadService.get_similar_tickets` 最终结果（symptom+case 两路，非向量）；键 `ticket:similar-result:{ticketId}:{limit}:{配置指纹}`（指纹=sys_config `ticket.similarity.config` 原文 SHA-256 前 16 位，配置变更自然换键）；TTL 5 分钟；后端跟随 `CACHE_BACKEND`（dev/prod 均 redis）：redis 时用**同步客户端**独立建池（相似链路在 run_in_threadpool 同步线程内，不能复用 app.state asyncio 客户端；key 前缀隔离共用实例），memory 时降级进程内 TTL 字典（上限 500 条）；连接失败自动降级直查不抛异常；error 状态结果不缓存。
- 失效点：① `vectorize_ticket_for_scene` 向量刷新成功后（覆盖 manualCreate/manualUpdate/bitablePull/closeKnowledge 全部自动场景）；② `POST /ticket/{id}/similarity-case/status` 案例状态变更提交后。
- 坑点记录：`_build_similar_cache_key` 指纹构建用 `str(config_value)` 时，Mock/非字符串对象会生成含内存地址的不稳定指纹（pytest 下预写键与读取键不一致导致缓存测试失败）；已改为仅接受字符串类型原文，否则回退 default。
- 验证：ruff（5 个改动文件）通过；pytest 相关 3 套件 36 passed（新增 6 用例：三类信号查询/候选集进入/memory 读写失效过期/缓存命中不触发完整链路/error 不缓存）。本机到 dev(192.168.100.12:6633)/prod(10.56.130.136:7218) Redis 均超时不可达（网络隔离），降级路径已验证，**真实 Redis 读写待部署环境验证**。
- 文档：`server/docs/ticket_read_api.md` 补缓存契约说明，新增 `web/public/docs/updates/2026-09-03-ticket-similarity-signal-fix-and-result-cache.md`，history.md 同步。

## [2026-09-02] PERF | 独立工单详情页改用轻量读取链路，相似工单懒加载

- 触发：用户反馈独立工单详情页 `/ticket/detail/{ticketId}` 打开慢，怀疑被相似工单查询拖住；经分析确认主因是独立页仍调用旧完整详情接口 `GET /ticket/{id}`（`TicketService.get_ticket_detail_services` 串行组装主单+消息+全部快照+相似+提示词层，消息/快照 DAO 无 limit），相似查询（可能触发同步向量生成、外部 Embedding、MySQL 分批扫描与重排）也被串在其中。列表弹窗此前已走 `summary + similar-tickets` 并行轻量链路。
- 前端 `TicketDetailView.vue`：`loadDetail` 从 `getTicket` 切换为 `getTicketSummary`（首屏只含基础信息/描述/翻译/版本/Issue/最新AI摘要/提示词层）；相似工单拆为独立 `loadSimilarTickets`（`GET /ticket/{id}/similar-tickets`），首次切换"相似工单"标签时懒加载（`ensureSimilarLoaded` + `similarLoadedTicketId` 去重），重复切换不重查；新增 `requestGeneration` 代次校验 + `isCurrentRequest`，快速切单/刷新丢弃旧响应，切单时清空相似状态；顶部"刷新"改为 `refreshDetailData`（summary+similar 并行强制重查），CollabTab changed 事件同样联动；概览"最新AI结论"取值去掉 `latestSnapshot.summary` 兜底（summary 契约不含快照），保留 `latestAiAnalysis.analysisSummary/summary`；相似区域 alert/列表按 `similarError/similarLoading` 独立展示，样式新增 `.similar-loading-wrap` 最小高度。
- 后端无改动；轻量接口（summary/similar-tickets/messages/page/snapshots/page）与 Pydantic 契约此前已存在（`server/docs/ticket_read_api.md`），权限不变（summary/similar 均 `ticket:ticket:query`）。
- 验证：`npm run build:prod` 构建通过（36.98s）。未做浏览器端实际打开耗时对比（需运行环境），剩余风险：概览卡片不再展示最新快照摘要（以最新 AI 分析结论为准，快照仍在 AI 标签按需加载）。
- 遗留（后续单独处理）：完整详情接口 `/ticket/{id}` 仍被其他调用方使用、契约保持不变；`TicketHybridSimilarityService.search_by_vector` 精确信号循环缩进疑似缺陷（只消费最后一种信号命中，影响召回质量非首屏耗时）；相似服务与 controller/read service 重复查询源工单；相似 missing/stale 向量后台化（第二阶段）未启动。
- 文档：更新 `web/public/docs/ticket_detail.md`（独立详情页加载规则、FAQ），新增 `web/public/docs/updates/2026-09-02-ticket-standalone-detail-light-load.md`，history.md 同步。

## [2026-09-02] FEAT | 问题实例绑定工单操作列新增外部地址按钮

- 触发：用户要求问题实例详情中已绑定工单列表右侧操作按钮增加外部地址按钮，点击打开外部链接。
- 后端 `ticket_issue_service.get_issue_detail_services`：绑定工单行查询后逐行调用 `TicketService._decorate_ticket_item` 补同步摘要装饰——此前该列表未装饰，`ticketUrl` 为空的工单无法按 extraData 同步摘要兜底出链接（已验证 `ticket_service.py` 不反向依赖 issue 服务，无循环导入）。
- 前端：链接解析函数 `resolveTicketDetailUrl` 从 `useTicketList.js` 下沉到 `views/ticket/constants.js` 共享（useTicketList 改为导入并原样返回，对外契约不变；`TicketDetailView.vue`/`TicketDetailWithList.vue` 内部另有同逻辑实现，本次不动以控制改动范围）；`issue/index.vue` 绑定工单操作列新增"外部地址"按钮（v-if 有链接才显示，与工单列表"跳转"交互一致）+ `openExternalTicketLink` 处理函数，操作列宽 200→260。
- 文档：更新 `web/public/docs/ticket_issue.md`（操作列说明），新增 `web/public/docs/updates/2026-09-02-issue-bound-ticket-external-link.md`，history.md 同步。

## [2026-09-02] FEAT | 工单导出与问题实例导出新增 URL 列（ticket_url）

- 触发：用户要求问题实例管理和工单列表的导出列增加 URL 选项，用于导出 ticket_url。
- 后端 `ticket_export_service.py`：`TICKET_EXPORT_COLUMNS` 与 `ISSUE_TICKET_EXPORT_COLUMNS` 在"标题"后新增 `ExportColumn(key="ticketUrl", label="URL")`；`_format_ticket_field` 新增 ticketUrl 分支（camelCase `ticketUrl` → snake_case `ticket_url` 兜底 → 空值输出空字符串，避免落入通用兜底产生 "None"）。数据无需额外查询：两条导出路径均已调用 `TicketService._decorate_ticket_item`，行内已有装饰后的 ticketUrl（含 extraData 同步摘要 ticketUrl/sourceRecordUrl 兜底，与详情页展示一致）。
- 前端：`useTicketList.js` 新增 `ticketExportColumnOptions`（复制显示列配置后在 title 后插入 URL 项），与表格显示列 `ticketColumnOptions` 拆分——此前工单导出对话框直接复用 `ticketColumnOptions`，若直接加 URL 会混入表格"列设置"；`index.vue` 导出对话框复选框改用导出列配置并从 hook 解构（修复了原先未被模板使用的死代码 computed）；`issue/index.vue` 的 `issueTicketExportColumnOptions` 插入 URL 项。
- 测试：`test_ticket_export_service.py` 新增 2 用例（两处列定义含 ticketUrl/URL；格式化 camelCase/snake_case/空值分支），3 用例全部通过；ruff 通过。
- 文档：新增 `web/public/docs/updates/2026-09-02-ticket-export-url-column.md`，更新 `web/public/docs/ticket/ticket-list-export.md`、`issue-ticket-export.md` 导出列说明表，history.md 同步。

## [2026-09-02] FEAT | AI分析任务协作式取消、outcome 提交类型与锁冲突标识（第三阶段）

- 触发：按确认方案完成第三阶段——取消端点、attached 等待语义（outcome 标识）、锁冲突携带任务标识。
- 取消链路：新增 `POST /ticket/{ticketId}/ai-analysis/tasks/{taskId}/cancel`（权限同 retry）→ `cancel_analysis_task_services`：仅 created/running 可取消（终态幂等返回），先 `_mark_task_status(canceled)`（活跃锁随终态自动释放）+ 审计 canceled + 工单事件 + commit，再 `_notify_agent_task_canceled` fire-and-forget（直发 `cancel_task` request_chunk 分片、`cancel-{task_id}` 作为 request_id、不建 Future 等待；Agent 离线仅告警）。
- Agent 端：`AI_TASK_CANCEL_FLAGS` 取消标记表（asyncio.Lock 保护）；`handle_message_chunk` 攒齐请求后识别 `requestType=cancel_task` 注册标记并 return（不进 forward_by_rules，避免未知类型误入业务链路）；`TicketAiAnalysisService` Worker 执行前/后双检查点 `_check_task_canceled`（执行前取消→结构化 canceled 返回零消耗；执行后取消→丢弃结果不回传、`_parse_failure_token_usage` 提取已耗 token 随 canceled 返回）；handle_request finally 清理标记；`AI_TASK_ALREADY_RUNNING` 返回携带 `running_task_id`/`running_ticket_id`（锁 payload 中的 taskId）。
- 服务端回传后重读状态：`_process_task` 拿到 Agent 响应后重新 `get_task_by_id`，status=canceled 时 rollback 后仅把迟到结果中的 token 补进审计（不覆盖取消态、不写回工单）、走 canceled 同步收尾后 return。
- outcome：`CrudResponseModel` 加可选 `outcome` 字段；创建/retry 的 created、retried、attached（含 IntegrityError 并发分支）、reused（含重试自身已成功分支）全部标注；前端 `showOutcomeMessage` 按 outcome 提示（"已为您关联原任务"/"已返回历史结果"等），任务历史新增"取消"按钮（created/running 可见，二次确认，取消后刷新）。
- 验证：服务端新增 `test_ticket_ai_task_cancel_service.py` 4 用例（不存在/终态幂等/running 取消带通知/created 取消无通知）+ 相关 47 测试全通过、ruff 通过；客户端新增 `test_ticket_ai_task_cancel.py` 3 用例（注册查询清除/无效taskId/清除缺失标记）+ 全量 39 测试通过；`npm run build:prod` 通过。取消通知的 WebSocket 实际投递与 Worker 中断为协作式设计，需部署环境联调验证。
- 边界：旧版 Agent 不识别 cancel_task（服务端取消仍生效，Worker 跑完由回传后重读状态丢弃）；检查点之间无法立即打断（协作式）；两端需同版本部署才完整。
- 文档：新增 `web/public/docs/updates/2026-09-02-ticket-ai-cancel-and-outcome.md`，history.md 同步。

## [2026-09-02] FEAT | AI分析并发防重、重试独立审计与Agent锁心跳续租（第二阶段）

- 触发：第一阶段完成后按确认方案继续第二阶段——并发竞态防重、审计尝试拆分、心跳锁。
- 活跃锁：`ticket_ai_analysis_task` 新增 `active_lock`（VARCHAR 64，created/running 时等于请求指纹，终态置 NULL）+ 唯一索引 `uk_ticket_ai_task_active_lock`（NULL 可重复实现"活跃指纹唯一"）；`_mark_task_status` 增加 `active_lock_fingerprint` 参数统一维护；创建任务直接占锁，`IntegrityError` 翻译为幂等返回原活跃任务；启动迁移 `_ensure_ticket_ai_analysis_active_lock` 补列+清存量+建索引（MySQL information_schema / sqlite PRAGMA 双后端）。force_refresh 指纹混入 task_id，天然不命中活跃锁，强制刷新行为不变。
- 执行白名单：`_process_task` 从"仅跳过 SUCCESS"改为仅允许 created/running 进入执行，堵住 canceled 败者任务被误 queue 后重复消耗模型调用的通道。
- 重试独立审计：`retry_analysis_task_services` 为 failed/canceled 任务新建审计记录（payload 带 `attempt_of_task_id`/`attempt_no`/`attempt_source=retry`/`prior_audit_execution_id`），任务切换到新 audit_execution_id，原审计终态不可变；新增 `_resolve_task_attempt_no`（按审计链回溯序号）/`_resolve_task_provider_code`/`_resolve_task_model_name`；重试入口补 ticket 查询（复用事件需要 ticket_no）。
- 复用事件：`_record_reuse_event` 独立事务写 `status=reused`、`usage_state=not_called` 审计（创建幂等命中、重试成功指纹命中、重试任务自身已成功三处接入），失败仅告警；token 聚合 DAO 按 SUM 天然忽略 reused 行（其 token 列为 NULL/0），不重复计费。
- 心跳锁：Agent 端 `_acquire_task_lock` 锁内容增加 `lastHeartbeatAt`；新增 `_run_lock_heartbeat`（asyncio 后台任务 15s 间隔 `asyncio.to_thread` 刷新）；`_is_stale_lock` 心跳优先（停止 >60s 过期）旧锁回退时间窗兼容；Worker 执行段 try/finally 启动并取消心跳任务（先停心跳再释放锁）。
- 前端：AI 执行审计页 statusOptions 补 `canceled`（已取消（重复请求））/`reused`（复用历史结果），statusTagType 同步。
- 验证：服务端新增 `test_ticket_ai_active_lock.py` 3 用例（终态释放/占锁/无指纹释放）+ 相关 43 测试全部通过；ruff 通过；客户端新增 `test_ticket_ai_lock_heartbeat.py` 4 用例（心跳判活/停止过期/旧锁回退/心跳刷新）+ 全量 36 测试通过；`npm run build:prod` 通过。未做真实并发双请求联调（唯一索引冲突路径为代码推演+IntegrityError 兜底）。
- 文档：新增 `web/public/docs/updates/2026-09-02-ticket-ai-concurrency-guard-and-audit-attempts.md`，history.md 同步。

## [2026-09-02] FEAT | AI分析断链恢复链路与失败路径Token真实消耗

- 触发：用户确认方案——失败但已发生的模型调用必须记录真实 token；服务重启不应导致 Agent 已完成的执行结果丢失；Agent 重连配置增加永续重连开关。
- Agent 端（client_new）：`WebSocketClient` 新增 `retry_forever`/`retry_forever_interval` 永续重连（窗口高频用尽后降级低频重连直到手动停止，config/UI/agent_client_service 全链路接线，默认关闭不改变现网行为）；新增断连待补交清单 `storage/data/pending_response_deliveries.json`——响应回传失败自动入清单（按 request_id 去重、上限 200 条），连接建立成功后自动补交（单批 10 条），`handle_message_chunk` 的回传改走 `_send_response_with_recovery`；token 补齐：新增 `_parse_failure_token_usage`（失败路径统一提取，Claude 解析新增 `accept_error_result` 参数仅失败路径接受 is_error 报文）、`_recover_token_usage_from_workspace`（超时/异常分支从工作区落盘 stdout/stderr/result.json 恢复），缓存命中路径恢复 token（此前固定 None）。
- 服务端：`agent_controller` 孤儿响应分片不再丢弃——新注册表 `orphan_response_chunks` 内存攒齐后经 `HandleResponse.validate_transport_payload` 校验写入 Redis 结果缓存（key 与调度侧 `_result_key` 一致、TTL 同为 24h），等待方存在时路径不变；`resume_pending_tasks` 启动恢复前按审计 payload 中的 requestId `_peek_agent_result_cache` 检测迟到结果，命中任务重新排队（不再标 AI_TASK_INTERRUPTED），`_process_task` 开头 `_load_recovered_agent_response` 读缓存、`_process_recovered_success` 走成功写回（任务描述"恢复服务重启前的执行结果"，command_line=agent:recovered）；业务失败/结果不可解析路径补 token 提取计入审计；request_id 写入审计 request_payload；`_persist_success_result` 改传 `_submission_user_placeholder(task)`（SimpleNamespace 占位），成功消息/RCA/快照创建者归属提交人。
- 边界：只有传输成功且业务成功的迟到响应才恢复写回；存量任务（审计无 requestId）无法自动恢复仍按中断；缓存命中/失败提取均为"尽力而为"，无凭据返回 None（语义为未知，非 0）；attempt 拆分审计、心跳锁、任务接管等待为后续阶段，本次未做。
- 验证：服务端相关 40 测试（token/dispatch/chunk_registry/transport/task_status）全部通过，ruff 通过；客户端 32 测试（含新增 `test_ticket_ai_failure_token_usage.py` 失败提取/工作区恢复/缓存提取 7 组）全部通过；全部存量失败项经 git stash 对照确认为与本改动无关的既有问题。两端均未做真实 WebSocket 链路联调（需部署环境）。
- 文档：新增更新记录 `web/public/docs/updates/2026-09-02-ticket-ai-reconnect-recovery-and-token-usage.md`，history.md 同步。

## [2026-09-02] REFACTOR | 工单详情弹窗与独立页组件共享化（独立页转只读）

- 触发：用户确认第二阶段方案——将列表详情弹窗与独立详情页内部组件合逻辑复用，仅去掉独立页可编辑功能。
- 新增共享组件 `web/src/views/ticket/components/detail-shared/`：`TicketSimilarPanel.vue`（工单内容相似+处理案例相似统一面板，含向量状态提示、系统/飞书详情跳转；"归入同一问题"由 `allowBindIssue` 控制并经 `bind-issue` 事件回传宿主）、`TicketDescriptionBlock.vue`（描述+AI翻译展示块，独立折叠；"翻译"按钮由 `allowTranslate` 控制并经 `translate` 事件回传，权限仍走 `v-hasPermi`）。跳转/链接解析逻辑收敛进共享面板，删除 OverviewTab 与独立页各自重复的 `resolveTicketDetailUrl/openSystemTicketDetail` 等实现。
- 共享 Tab 只读能力：`TicketDetailCollabTab`、`TicketDetailCommentsTab` 新增 `readOnly` prop（默认 false，弹窗侧不传行为不变），为 true 时分别隐藏追问编辑区+分析结果操作、评论提交区。
- 独立详情页 `TicketDetailView.vue` 重写为纯只读：移除问题实例关联按钮与整个绑定弹窗（含搜索/归因表单逻辑）、移除相似案例确认（`updateTicketSimilarityCaseStatus` 不再被引用）、相似/描述区接入共享组件、Collab/Comments 标签传 `read-only`；顶部仅保留"刷新"。保留阶段一的轻量链路（summary+相似懒加载+generation 保护）。
- 弹窗侧 `TicketDetailWithList.vue`：描述/翻译区替换为 `TicketDescriptionBlock`（allow-translate: true），删除旧网格布局样式与 `descriptionExpanded/translationExpanded` 死状态；`TicketDetailOverviewTab.vue` 相似两卡片替换为 `TicketSimilarPanel`（allow-bind-issue: true，归因仍走原 `bindTicketIssueFromSimilar`），相似度统一为一位小数百分比展示。
- 后端无改动；接口、权限码、写操作全部保留在列表弹窗。
- 验证：`npm run build:prod` 通过（37.15s，仅 chunk 体积常规提示）。残留检查：独立页无写 API 引用、弹窗/概览 Tab 无死样式死状态。未做浏览器端双入口回归（需运行环境），剩余风险：弹窗描述区视觉布局变化（网格改上下结构）与概览相似按钮样式变化，用户可感知但行为一致。
- 文档：更新 `web/public/docs/ticket_detail.md`（独立页只读边界、评论只读说明、独立页关联问题实例章节改写为跳转指引），新增 `web/public/docs/updates/2026-09-02-ticket-detail-shared-components-readonly.md`，history.md 同步。

## [2026-09-01] FIX | 内存分析图表联动与闪烁修复（时间轴/zr 点击/contextLoading）

- 触发：用户反馈两个问题——图表只有点到极小的数据点符号才跳日志（`showSymbol:false`+lttb 下几乎点不到，点时间轴/空白无效）；点击搜索结果行时页面闪烁（分栏布局后全局 v-loading 遮罩 + 结果面板高度类 `log-view-panel-fill` 依赖 context 是否存在，加载期间来回切换 + 虚拟表格高度级联重算）。
- 图表修复：横轴从 category（降采样后点间距不均导致时间失真）改为 time 真实时间轴（数据用 epoch 毫秒）；点击改用 `chart.getZr().on('click')` + `convertFromPixel` 换算时间 + 二分 `findNearestIndex` 就近匹配数据点，点曲线/时间轴/空白均可跳日志，命中 legend/dataZoom 组件元素时忽略；反向联动 markLine 同步改为毫秒定位；数据点毫秒缓存渲染时构建一次复用。
- 闪烁修复：`loadContext` 拆出独立 `contextLoading`，loading 遮罩就地显示在日志明细块内，不再触发全局遮罩与面板高度类切换；高亮刷新 watch 去 `deep:true`（context 整体替换、highlightKeywords 整体赋值，引用监听即可）。
- 体验补强：`loadContext` 成功后调用新增 `scrollToContextLine()`，按行号文本就近 `scrollIntoView` 定位目标行。
- 解析兼容：`MEMORY_LOG_PATTERN` 毫秒分隔符 `[,.]` 兼容（此前点号格式行被静默跳过），time 捕获组改秒级、strptime 同步 `"%Y-%m-%d %H:%M:%S"`。
- 资源优化：内存分析逐文件扫描时仅首个文件向 `LogService.search` 传 db 读取保护配置，后续文件传 `db=None` 走默认值——实测单次配置读取约 100ms（含 ensure 两次 SELECT + JSON 解析 + 线程池校准），200 文件累计省 20s+ 查库。
- 验证：ruff 通过；parse_hit_line 六组用例（逗号/点号毫秒、无小数、无时间戳、非法日期、非法数值）全部通过；`npm run build:prod` 通过。
- 文档：更新 `web/public/docs/ticket_log_viewer.md` 图表交互与注意事项，更新记录追加至 `2026-09-01-ticket-log-resource-curve-linkage.md`。

## [2026-09-01] UI | 日志拉取列表操作按钮常显与操作列溢出修复

- 触发：工单详情页日志拉取列表的重新拉取按钮依赖行悬浮；日志拉取管理列表的资源曲线、重新拉取按钮也依赖悬浮，且固定右侧操作列宽度不足导致按钮显示不全、部分按钮跑出页面。
- 实现：移除两处 `.hover-only-action` 的显隐样式和模板类名，详情页重新拉取、管理页资源曲线与重新拉取均常显；管理页操作列宽度从 170px 调整为 270px，详情页调整为 220px，保留 fixed right 与原有权限、禁用态和操作逻辑。
- 文档：同步更新 `web/public/docs/ticket_log_viewer.md`、两份操作列更新记录及更新历史。

## [2026-09-01] FIX | 内存分析图表空白修复（成功态引入的挂载时序问题）

- 触发：完成态改动上线后，分析完成只显示汇总标签、三张曲线图空白。
- 根因：onResult 设置 metrics 时图表组件因成功态停留尚未挂载，watch 触发时 refs 为空渲染被跳过；1.5 秒后组件挂载不再触发 watch。
- 修复：`LogMemoryChartPanel` 增加 `onMounted` 时数据已就绪则主动 `renderCharts()`，覆盖"数据先到、组件后挂载"场景。
- 验证：`npm run build:prod` 构建通过。

## [2026-09-01] UX | 日志查看器图表-日志分栏联动布局

- 触发：点曲线点后自动最小化图表的交互不佳，联动时看不到曲线，需手动反复展开。
- 实现：`LogViewerDialog` 布局重构为 CSS Grid 分栏——`memoryPanelVisible` 时进入分栏：宽屏左右（图表列默认 40%，min 300px）、窄屏（<1280px）上下；分隔条 mousedown 拖拽改 `--split-ratio`（0.15~0.7，会话内记忆），拖拽结束 resize 曲线；点曲线点/日志行不再折叠图表，双方同屏联动；面板 header"收起图表"回单栏，工具栏"内存分析"按钮随时重开；结果表格宽度改按内容区实测宽度（ResizeObserver，弹窗打开后补挂监听适配 destroy-on-close）计算。
- 验证：`npm run build:prod` 通过。

## [2026-09-01] FEAT | 日志内存分析搜索管道引擎升级与图表日志双向联动

- 触发：内存分析展开后日志详情被顶出可视区看不到；用户要求曲线点与日志联动跳转，并确认按"完全版"实施（复用 rg 搜索管道 + 双向联动 + 列表页独立入口）。
- 后端：`TicketLogMemoryMetricsService` 扫描层切换为逐文件调用 `LogService.search`（关键字 `Process cpu:`、with_context=False、rg 优先/Python 降级、并发与字节保护复用）；Util 数据点新增 line/epoch 与 `parse_hit_line`；VO 新增 total_hits/parsed_count/skipped_line_count；解析失败跳过计数，2 万点硬上限截断；NDJSON 流式进度保留（文件粒度）。
- 前端：弹窗内容区可滚动 + 工具栏吸顶；内存面板最小化/展开、点日志行自动最小化；`LogMemoryChartPanel` 曲线点 click 回抛 file/line、暴露 highlightTime 画 markLine、lttb 采样；点曲线跳日志上下文、点日志行画标记线；内存分析透传当前文件范围过滤；新增 `LogResourceCurveDialog.vue`（曲线+数据点分页列表，点击打开完整日志查看器 jumpToContext 跳行）；列表页操作列新增"曲线"入口。
- 验证：后端 ruff 通过 + 打桩冒烟（多文件命中、解析失败跳过、统计与行号正确）；前端 `npm run build:prod` 通过。
- 文档：更新 `web/public/docs/ticket_log_viewer.md`，新增更新记录 `web/public/docs/updates/2026-09-01-ticket-log-resource-curve-linkage.md`。

## [2026-09-01] FIX | 日志查看器内存分析完成态图标与扫描性能优化

- 触发：内存分析进度条到 100% 后不展示成功图标（完成瞬间进度区直接隐藏）；用户询问是否应改用 rg/grep 外部进程过滤日志。
- 实现：前端 `LogViewerDialog.vue` 新增完成态——onResult 后进度条定格 100%、`el-progress` 切 `success` 状态显示对勾图标，并提示总耗时与提取点数，1.5 秒后自动切换图表；进行中仍封顶 99% 避免中间文件提前出图标。后端 `TicketLogMemoryMetricsUtil.iter_parse_file` 新增 `Process cpu` ASCII 字节锚点预过滤，无关行跳过解码与正则匹配，解析语义不变。
- 决策：未引入 rg/grep 子进程过滤。当前瓶颈是逐行解码+正则，锚点预过滤已消除主要开销；外部进程会引入二进制部署依赖、丢失行内进度粒度，且违背 util 无副作用边界（若未来引入只允许在 service 层做并带降级）。
- 文档：更新 `web/public/docs/ticket_log_viewer.md` 2.5 节进度描述，新增更新记录 `web/public/docs/updates/2026-09-01-ticket-log-viewer-memory-progress-and-scan-perf.md`。

## [2026-09-01] UI | 日志拉取记录管理页操作列主次分离

- 触发：操作列 6 个彩色圆形按钮平铺（270px 宽）视觉散乱，不符合中后台主流的主次分离规范。
- 实现：`logPullRecord/index.vue` 操作列改为「查看、资源曲线、重新拉取常显 + 更多下拉常显收纳（复制/停止/重新拉取/重新下载/删除）」；删除在下拉内红字置底并用分隔线隔离；保留禁用态语义与下载进度环替换逻辑；列宽固定 270px 并 fixed right。原单行操作函数全部复用，新增 `handleRowCommand` 统一分发。
- 边界：仅改动日志拉取记录管理页；工单详情日志拉取 Tab 的重新拉取按钮同步改为常显，列宽固定 220px。
- 文档：更新 `web/public/docs/ticket_log_viewer.md` 管理页操作说明与准备进度章节，新增更新记录 `2026-09-01-ticket-log-pull-action-column.md`。

## [2026-09-01] FEAT | 日志查看器内置内存分析图表

- 触发：排查工单内存问题时需要先拉取日志，再在本地用 plot_memory.py 脚本生成内存曲线图片，链路割裂且结果不便留存。
- 实现：后端新增 `POST /ticket/logs/memory-metrics`（权限 `ticket:logpull:query`），由新子服务 `TicketLogMemoryMetricsService` 定位解压目录、筛选日志文件并调用新工具 `TicketLogMemoryMetricsUtil` 解析 `Process cpu/mem/threads` 监控行，返回数据点与汇总；前端在 `LogViewerDialog` 工具栏新增"内存分析"按钮，展开新组件 `LogMemoryChartPanel` 用 ECharts 绘制内存（Mb/%）、CPU、线程三张曲线，支持降采样（默认上限 2000 点）与汇总展示。
- 边界：不改变既有日志准备/搜索链路；文件数量超过 `maxSearchFileCount` 保护阈值时要求指定文件范围；无监控行时返回明确提示而不是兜底伪造数据。
- 追加流式进度（同日）：新增 `GET /ticket/logs/memory-metrics/stream` NDJSON 事件流（start/progress/result/error），解析工具改为生成器逐块产出数据点与进度，前端展示进度条、当前文件、已提取点数、已耗时与 ETA 线性估算；关闭面板/刷新中止请求；POST 接口保留并复用同一套解析逻辑。
- 文档：更新 `web/public/docs/ticket_log_viewer.md`（新增 2.5 内存分析、FAQ），新增更新记录 `web/public/docs/updates/2026-09-01-ticket-log-viewer-memory-chart.md`。
- 验证：后端 `ruff check` 通过，解析/合并/降采样/文件筛选冒烟测试通过，控制器路由注册检查通过；前端 `npm run build:prod` 构建通过。

## [2026-09-01] FIX | 工单概览AI结论换行保留与AI分析追问记录补全

- 触发：用户反馈工单详情页概览tab的摘要/根因/解决方案/预防建议/风险说明挤成一行；AI分析tab记录只显示AI结果看不到用户追问（如prod工单INC00001904725，任务2045329100889088的 analysis_context.extraInstruction 中明确有追问文本，但 ticket_message 无对应 question 记录）。
- 架构层：工单域 / 工单详情前端 + AI分析任务创建服务。
- 根因1（格式）：`TicketDetailOverviewTab.vue` 五个结论字段直接 `{{ }}` 插值渲染，HTML 折叠换行；AI分析tab的 `.record-content` 有 `white-space: pre-wrap` 所以正常。
- 根因2（追问丢失）：两条链路行为不一致——AI分析tab追问框先写 question 消息再触发分析（ticket_service.add_message），而“发起AI分析”弹窗走 `create_analysis_task_services` 只把 extraInstruction 放进提示词和 analysis_context，从不写 question 消息。
- 实现：概览tab五个字段改用 `.pre-wrap-text`（pre-wrap + break-word + line-height 1.65）容器；`create_analysis_task_services` 在 `TicketAiDao.add_task` 同一事务内补写 `role=user, message_type=question` 消息（content=extraInstruction，reference_type=ai_analysis，reference_id=task_id）；请求模型新增 `skipQuestionMessage` 字段，协同消息链路（已提前写 question）传 True 防重复；幂等命中/执行中分支在写消息前 return、重试只更新状态、日志拉取自动分析无 extraInstruction，均不产生重复或空消息。
- 验证：ruff 通过；`test_ticket_ai_token_usage.py` + `test_ticket_log_pull_retry_guard.py` 21 用例通过；`vite build --mode production` 构建成功；prod 库确认 INC00001904725 的 extraInstruction 完整保留在任务上下文。
- 文档：更新 `web/public/docs/ticket_detail.md`（主概览格式说明、AI分析记录追问说明），新增 `web/public/docs/updates/2026-09-01-ticket-overview-prewrap-and-ai-question-message.md`。
- 后续：存量任务的追问仍只在任务详情 analysis_context 中，不补写消息；需重启后端并发布前端生效。

## [2026-09-01] FIX | AI执行审计类型中文显示与详情按钮权限

- 触发：AI执行审计页面任务类型下拉只有两个中文选项、列表显示英文编码；来源类型同样显示英文（如 `external_sync_sync_extract`）；操作列看不到任何按钮。
- 架构层：系统管理域 / AI执行审计 / 前端页面 + 权限注册。
- 根因1（英文编码）：前端 `aitaskexecution/index.vue` 枚举写死且过时——任务类型只有 `ticket_translate`/`ticket_knowledge_extract` 两项，来源类型 4 项与实际写入值完全对不上；`formatTaskType`/`formatSourceType` 匹配不到时回显英文原值。数据库实际分布：task_type 有 `ticket_sync_extract`(1688)/`ticket_translate`(603)/`ticket_stat_classify`(366)/`ticket_category_classify`(16)/`ticket_embedding`(2)；source_type 以 `{同步场景}_{动作}` 拼接为主（external_sync_sync_extract、bitable_pull_sync_extract、*_auto_category 等）。
- 根因2（无按钮）：详情按钮绑定 `system:aitaskexecution:query`，但 `perms.py` 只注册了 `...:list`，query 权限字符不存在；`v-hasPermi` 对无权限用户直接移除按钮节点。后端详情接口本就校验 query 权限，故正确修法是补权限定义而非改权限字符。
- 实现：前端补全 9 种任务类型 + 固定/拼接两类来源类型枚举，并新增 `{场景}_{动作}` 规则翻译（SOURCE_SCENE_LABELS/SOURCE_ACTION_LABELS，场景含 external_sync/bitable_pull/remote_pull，动作含 sync_extract/auto_category/status_change_auto_category）；后端 `perms.py` 新增 `admin.system.aitaskexecution.query` F 按钮定义（挂在 aitaskexecution 菜单下，order=1），启动时 sync_registered_menus 自动落库。
- 数据操作：已通过最小 app 执行 sync_registered_menus 落库新按钮（menu_id=295，parent=245）；参照 `system:aiprompt:query` 授权惯例，将 menu_id=295 INSERT 授权给管理员角色（role_id=3）；超管角色（role_id=1）走 `*:*:*` 通配无需授权。
- 验证：`uv run ruff check module_admin/perms.py` 通过；MENU_DEFS 无重复 key；`vite build --mode production` 构建成功；数据库确认按钮菜单与角色授权生效。
- 文档：更新 `web/public/docs/ai_ticket_light_ai.md` 第七章（新增 7.2 任务类型与来源类型说明表、7.4 权限说明），新增 `web/public/docs/updates/2026-09-01-aitask-execution-type-labels-and-detail-permission.md`。
- 后续：普通角色如需看详情按钮，需在角色管理勾选“AI执行审计详情”；后续新增任务类型/来源类型时前端枚举需同步维护，拼接来源可依赖规则翻译兜底。

## [2026-08-31] FIX | 工单AI分析结果未转义引号修复

- 触发：工单 INC00001904725 第二次分析失败（task_2045268316707840，prod，Provider=openai_com/deepseek-v4-flash，与 08-28 失败的 shuidi 不同）：Worker 正常退出且 result.json 内容完整，但报 `AI_WORKER_RESULT_UNPARSEABLE`，文本预览以 ```json 开头。
- 架构层：工单域 / 深度AI分析 / Agent 端结果解析。
- 根因：result.json 带 ```json 围栏（已有剥离兜底），但剥离后仍非法——`root_cause` 字符串值内部输出未转义英文双引号（`停留在"恢复中"（Pending）状态`），json.loads 在 line 7 column 113 报 `Expecting ',' delimiter`。deepseek-v4-flash 即使有 --output-schema 约束也不遵守字符串转义规则。
- 链路确认：执行/解析/Schema 校验都在 Agent 侧（client_new `ticket_ai_analysis_service.py`），服务端只下发任务、记录转发错误和写回结果；错误日志出现在 Agent 日志属正常架构。服务端 `_read_json_file` 只读自产 context.json，无需同步修复。
- 实现：client_new 新增 `_repair_unescaped_quotes`（结构化扫描：字符串内部后跟非 `, } ] :` 结构符的引号补 `\"` 转义，修复结果必须能通过 json.loads 且为 dict 才采纳）；`_extract_json_from_text` 在常规解析全部失败后调用该兜底；两端 prompt 第 5 条新增转义约束（英文双引号必须 `\"`，引用中文术语用中文引号）从源头减少非法输出。Agent 端修复后的结果仍经 accept_candidate Schema 校验，防线未绕过。
- 测试：client_new 新增 `tests/test_ticket_ai_json_quote_repair.py` 5 用例（围栏内修复、纯文本修复、合法 JSON 不改写、真实结束引号不误转义、无法修复返回 None）全部通过；既有 27 个 AI 测试通过；server prompt 套件 5 用例通过；ruff/py_compile 通过。
- 端到端：用真实失败 result.json 走 `_parse_worker_output` 完整链路（含真实 Schema）解析成功，14 字段完整、引号内容正确保留。
- 文档：新增 `web/public/docs/changelog/2026-08-31-ticket-ai-analysis-unescaped-quote-fix.md`，更新 `web/public/docs/ticket_ai_analysis.md` 解析兼容说明。
- 后续：需更新并重启本机 Agent 生效；该工单修复后在页面重新发起 AI 分析即可。

## [2026-08-31] INGEST-CODE | 工单轻量AI手动测试工作台

- 触发：需要按工单/Provider/模型/提示词组合试运行轻量 AI（信息提取、分类、翻译、标题总结、知识提炼），验证不同模型与提示词改法的效果，不影响线上工单。
- 架构层：工单域 / 轻量AI / 测试工作台。
- 新增：`TicketLightAiTestService`（测试编排，复用生产提示词渲染与归一化方法；不读场景开关/不读写提取缓存/不回写工单；审计 task_type 追加 `_test`）、`ticket_ai_test_vo.py`（Pydantic 契约）、`ticket_ai_test_controller.py`（options/tickets/context/prompt-content/run 五接口，均 run_in_threadpool，权限 `ticket:ai:test:run`）、前端 `web/src/api/ticket/aiTest.js` 与 `web/src/views/ticket/aiTest/index.vue`（任务类型/工单远程搜索/Provider-模型联动/提示词模板回填+临时编辑/结果面板含告警与Token）。
- 菜单：`perms.py` 新增 `ticket.ai.test`（工单管理 → 轻量AI测试），启动时 sync_registered_menus 自动同步，角色需勾选后可见。
- 生产同构点：机台编号归一化（含 machineNumberWarnings）、提示词变量渲染、分类结构化归一化与生产完全一致，测试结论可直接参考。
- 验证：新增文件 ruff 全部通过；server 模块与服务导入验证通过；前端 `vite build --mode production` 构建成功。
- 文档：新增 `web/public/docs/ticket_ai_test.md`（用户说明）、`web/public/docs/updates/2026-08-31-ticket-ai-test-workbench.md`，更新 `web/public/docs/updates/history.md`。

## [2026-08-31] FIX | 相似工单向量刷新 quality_status 非空约束报错

- 触发：详情页相似工单报 `Column 'quality_status' cannot be null`（MySQL 1048），SQL 为 `embedding_record` 的 UPDATE；分析确认影响所有"已有向量记录刷新"场景。
- 架构层：工单域 / AI 向量服务 / 向量记录持久化。
- 根因：提交 5b2fc713 为 `embedding_record` 新增非空列 `quality_status`（DDL 带 DEFAULT 'ready'，存量行无损）；但 `vectorize_ticket` 构造新 `EmbeddingRecord` 未显式赋值该字段，`TicketDao.upsert_embedding_record` 更新分支直接用新对象属性覆盖旧行，ORM Python 侧 default 只对 INSERT 生效，UPDATE 写入 NULL 报 1048。因同提交修改了向量字段方案（哈希含字段列表），存量向量哈希全部失配被判 stale，详情页自动刷新高频命中该路径。
- 影响面：详情页相似工单、消息面板 `get_messages_services`、相似案例索引（标 last_index_status=failed）、manualCreate/manualUpdate/closeKnowledge/外部同步场景触发刷新（被 try/except 吞掉、向量静默过期）、`/ticket/similarity/rebuild`。AI 分析主链路（`search_tickets` 关键词检索）只读不写、不报错，但其 similarTickets 是新旧方案错配匹配，相关性劣化。
- 实现：方案 A——`ticket_embedding_service.py` 构造记录处显式 `quality_status="ready"`，不依赖隐式默认值；未加防御性兜底（唯一写入点已保证）。数据无需修复（DDL 默认值已回填存量行）。
- 测试：新增回归用例 `test_vectorize_ticket_builds_record_with_quality_status`（捕获构造对象断言字段非空），验证移除修复时失败、恢复后通过；套件 25 用例全部通过；ruff 通过。
- 文档：新增 `web/public/docs/updates/2026-08-31-ticket-similarity-quality-status-fix.md`，更新 `web/public/docs/updates/history.md` 与本文档（ticket-domain.md 向量服务段落）。
- 后续：修复上线后建议执行一次全量向量重建，把存量向量统一到新文本方案，消除新旧方案错配；外部 Embedding 配置注意 Token 消耗。

## [2026-08-31] INGEST-CODE | 工单AI提取参数回填日志拉取提示快照

- 触发：工单 INC00001904725 AI 提取出 logDate=2026-08-29，但详情页手动拉日志弹窗不回填日期；确认延后处理链路从不重建 `log_pull_hints`。
- 架构层：工单域 / 同步延后处理 / 日志拉取提示快照。
- 原因：bitable_pull 走"快速入库+延后处理"两段式，主入库阶段 AI 未执行，`build_upsert_payload` 构建的 hints 缺 modifyTime/posNo（飞书中文时间键不匹配标准键）；延后处理阶段 AI 提取回填后只更新 `ai_sync_extract`/标题/翻译，不回写 hints，弹窗读不到。
- 实现：`TicketSyncPayloadService` 新增公开方法 `refresh_log_pull_hints`（原内联逻辑抽取 + posNo 兜底补充 log_pull_config 来源，与自动化取值顺序一致）；主路径改为调用该方法（行为不变）；延后处理在 AI 回填并重新 detect 后调用并持久化。
- 回显语义：手动拉取参数保存在 `ticket_log_pull_record`，详情页弹窗经 `latestLogPull` 回显最近一次记录参数（用户实际操作优先于 AI 提取值）；`log_pull_hints` 修复后承载 AI 提取值。
- 测试：新增 `tests/test_ticket_sync_log_pull_hints.py` 4 用例（AI 值进 hints、scoNo 回退、AI 空值保留已有 hints、主路径 payload 写入）全部通过；相关套件 29 用例通过；boundary 套件失败集合 md5 与基线一致（存量问题）。
- 文档：新增 `web/public/docs/updates/2026-08-31-ticket-ai-extract-hints-backfill.md`，更新 `web/public/docs/ticket_log_pull.md` 回填来源说明与 `web/public/docs/updates/history.md`。

## [2026-08-31] INGEST-CODE | 工单AI提取机台编号覆盖逻辑修复

- 触发：工单 INC00001899231 模型正确返回 posNo=24，但后处理用正则从全文取第一个 `POS+数字` 匹配（POS#05，门店排查时检查的机台）无条件覆盖，导致自动化按 5 号机拉日志。
- 架构层：工单域 / 轻量AI统一提取 / 机台编号归一化。
- 实现：`TicketLightAiService._normalize_sync_extract_machine_numbers` 重写为模型结果优先策略；新增 `_extract_all_explicit_machine_nos`（全部候选去重）与 `_reconcile_machine_no_with_source`（单字段对齐：模型有效且命中候选直接采信；原文唯一候选冲突才纠正；多候选冲突保留模型值并告警；模型无效/遗漏时原文候选兜底）。金额拦截仍在 `_normalize_pos_or_sco_no`，防金额误判能力不回退。
- 契约：`machineNumberWarnings` 告警文案更新（新增"已保留模型值，请人工复核"等），仅在审计与日志中使用，接口结构不变。
- 缓存边界：本次不改缓存机制；`extra_data.ai_sync_extract` 以 `sourceHash + promptHash` 命中，代码变更不使旧缓存失效，存量错误结果需清缓存或等源数据/提示词变更后自然重提。
- 测试：`tests/test_ticket_sync_ai_extract_safety.py` 更新金额纠正用例文案，新增多候选保留模型值（INC00001899231 回归）、命中候选无告警、单候选纠正、候选兜底、原文无候选 5 个用例，13 个用例全部通过；`test_ticket_sync_mapping_boundary.py` 的 13 个失败经 stash 对比确认为存量问题。
- 文档：新增 `web/public/docs/updates/2026-08-31-ticket-ai-extract-machine-no-override-fix.md`，更新 `web/public/docs/ticket-sync-automation.md` 归一化策略说明与 `web/public/docs/updates/history.md`。

## [2026-08-30] INGEST-CODE | 相似工单症状/案例索引与混合召回

- 触发：确认生产无 Qdrant 时按 MySQL + 外部 Embedding 落地相似工单准确性改造。
- 架构层：工单域 / 相似检索 / 案例生命周期 / 详情页。
- 新增：`TicketSimilarityProfile`、`TicketSimilaritySignal`、`TicketSimilarityCase`，以及 `EmbeddingRecord.embedding_scope`。
- 变更传播链：工单入库/更新 -> 画像和精确信号 -> symptom 向量；AI/RCA 结论 -> draft 案例 -> 人工确认 verified -> 独立案例向量；详情 -> 精确候选 + MySQL 分批向量扫描 + 可解释重排。
- 生产边界：Embedding 继续为生产 Provider，local_hash 保留测试，Qdrant 不作为生产依赖；不整体拆分 `ticket.extra_data`。
- 文档：新增 `web/public/docs/ticket_similarity.md`、`web/public/docs/updates/2026-08-30-ticket-similarity-case-index.md`、`wiki/flows/ticket-similarity-case-flow.md`。

## [2026-08-30] UX | 工单详情 AI 分析 Tab 收敛（紧凑配置条+气泡消息+固定结果操作区）

- 触发：AI分析追问区同时暴露角色、类型、发起AI开关，配置项和操作按钮占用空间较大，普通评论与 AI 分析职责边界不够清晰。
- 实现：详情页 Tab 更名为“AI分析”，固定追问消息为用户提问并自动触发 AI；保留版本、Agent、Provider、模型和附件 JSON 配置，收纳为紧凑配置条与分析上下文入口；消息记录采用 AI/用户区分的气泡布局；生成快照、生成知识库、任务历史统一为结果操作区，顺序固定为快照、知识库、任务历史。
- 评论：保留原评论接口、内部评论、权限、时间线和外部同步语义，仅优化评论 composer、消息块、发送中禁用与空状态；独立详情页复用 `TicketDetailCommentsTab`，与列表详情弹窗行为一致。评论提交不触发 AI。
- 契约：后端接口和数据模型不变，前端仅收敛字段展示和交互布局；AI 结果附件详情继续保留。

## [2026-08-29] UX | 协同/AI Tab 交互精简（移除冗余按钮+消息流过滤+附件弹窗化）

- 触发：用户指出协同/AI tab 中“发起AI分析”按钮与“提交消息”（runAi=true）后端等价（均走 `TicketAiAnalysisService.create_analysis_task_services`），按钮冗余；表单字段平铺过长；消息流混入同步导入、快照等系统消息；AI 结果 JSON 直接平铺撑开页面。
- 实现：`TicketDetailCollabTab.vue` 移除顶部“发起AI分析”按钮和 `run-ai` 事件，`任务历史` 按钮移入角色/类型所在行；内容列 span 16→24 铺满整行（原右侧 8 栅格为相似工单卡片）；版本+Agent、Provider+模型 同行两列布局；附件 JSON 放入默认收起的 `el-collapse` 高级选项；消息流按 `messageType in (question/analysis/conclusion)` 过滤（快照 snapshot、同步导入 sync_import、事件动作、系统建单不再展示）；消息附件不再平铺，改为“详情”按钮 + `el-dialog` 弹窗查看格式化 JSON。
- 修正：初版误删了第一行“发起AI”开关（`runAi` 控件，控制提交消息是否触发AI追问，默认开启）；开关不是与“发起AI分析”按钮等价的冗余项而是独立功能，已恢复到第一行，提交提示逻辑同步恢复按开关状态判断。
- 调用方同步：`TicketDetailWithList.vue` 协同 tab 不再监听 `run-ai`；概览 tab 的发起弹窗入口保留（用于日志时间窗等高级参数场景）。
- 契约：后端零改动，`POST /ticket/{ticket_id}/messages` 与页面接口契约不变，过滤纯前端完成。
- 验证：`npx vite build --mode production` 构建通过；更新 `web/public/docs/ticket_detail.md` 协同/AI 章节、新增更新记录 `2026-08-29-collab-tab-simplify.md`。

## [2026-08-28] FIX | 工单日志查看准备进度复用

- 触发：日志查看弹窗关闭后再次打开会重复发起准备/下载请求；离开工单详情页后重新进入也无法恢复下载进度，日志拉取记录管理页存在相同体验。
- 修复：前端按“工单 ID + 日志拉取记录 ID”在模块级复用准备请求和进度状态；已处于 `preparing/downloading` 时只等待原任务，列表显示环形进度；重新加载列表时通过 `/ticket/logs/prepare-progress` 恢复后端 Redis 中的进度。
- 影响范围：`web/src/views/ticket/hooks/useLogPrepareProgress.js`、`web/src/views/ticket/hooks/useLogViewer.js`、工单详情日志拉取 Tab、日志拉取记录管理页、日志查看器用户说明。
- 验证：待执行前端生产构建和静态检查。

## [2026-08-28] INGEST-CODE | 工单 AI Worker 失败错误码透传

- 客户端对 Worker 输出进行结构化错误分类，避免工单正文中的 `Error:` 污染 Provider 异常。
- Agent 网关保留内层 `success/errorCode/errorMessage`，服务端失败分支不再从响应文本或分析结果反向匹配异常。
- 工单 AI 任务表和 AI 审计表增加 `error_code`，失败响应不再返回工单信息或工作区结果元数据。
- `PermissionDenied` 作为本地诊断告警保留；与 Provider 致命错误同时出现时不覆盖主错误。
- 本次未调整 hybrid 日志读取策略和模型上下文限制。

## [2026-08-28] FEAT | 日志拉取记录列表关联工单跳转

- 触发：日志拉取管理列表展示了工单编号/标题，但无法直接进入工单明细，排查链路需要手动搜索工单。
- 实现：`web/src/views/ticket/logPullRecord/index.vue` 的「关联工单」列增加点击事件，通过命名路由 `TicketDetail` 解析站内地址并新标签页打开；工单 ID 使用字符串传参，避免大整数精度问题。
- 边界：无 `ticketId` 的记录不渲染跳转行为；未改动后端接口、路由定义和工单详情页。
- 验证：`npm install` 后执行 `npm run build:prod` 构建通过。

## [2026-08-27] FEAT | 工单 AI Token 用量记录与汇总展示

- 触发：工单 AI 分析历史、工单概览和 AI 执行审计之前都无法直接看到每次分析消耗了多少 Token，排查成本和模型费用复盘成本较高。
- 方案：`ticket_ai_analysis_task` 新增 `audit_execution_id`、`input_token_count`、`output_token_count`、`total_token_count` 四个字段；`sys_ai_task_execution` 继续保留原始 `token_usage` JSON，不新增重复列。
- 展示：工单 AI 历史列表和详情弹窗显示输入/输出/总 Token，工单概览通过 `GET /ticket/{ticket_id}/summary` 返回 `aiTokenSummary` 显示整单聚合值，AI 执行审计列表新增“总 Token”列，详情页保留原始 `tokenUsage` JSON。
- 性能取舍：只在单工单概览接口内按 `ticket_id` 做一次 SQL 聚合，不把 Token 汇总扩散到工单列表、分页摘要或批量接口，因此不会对列表性能造成明显影响。
- 验证计划：补充服务层与 Token 归一化测试，并执行定向 `ruff` / `pytest` 校验。

## [2026-08-27] FIX | 工单导出 tuple 与 Blob 响应异常

- 根因：工单导出服务将分页 Pydantic 结果直接执行 `list(result)`，得到 `('rows', [...])` 字段元组；前端 request 封装对 Blob 直接返回数据，却仍读取 `response.headers`。
- 修复：统一提取 DAO 分页/非分页结果中的 `rows`；导出请求模型支持 camelCase 和当前筛选条件；前端直接保存 Blob 并使用固定文件名。
- 验证：定向 `ruff` 检查通过；Pydantic 导出请求别名解析和分页结果提取回归检查通过；前端生产构建待完成。

## [2026-08-27] FIX | 工单与问题实例导出范围

- 触发：工单列表勾选一条记录导出却返回默认 10 条；问题实例管理勾选后点击“导出工单”没有可见响应。
- 根因：`TicketQueryModel` 只按 camelCase 别名接收输入，服务内部使用 snake_case 构造导致 `ticketIds`、`pageSize` 和 `isPage` 被静默忽略；问题实例页面维护了导出状态和请求逻辑，但遗漏了绑定状态的列选择对话框模板。
- 修复：选中工单导出使用 `TicketQueryModel.model_validate` 按 `ticketIds/pageNum/pageSize/isPage` 构造查询；问题实例页面补齐导出列选择对话框；两处导出 ID 均保持字符串传输，交由 Pydantic 在接口边界校验并解析，避免 BIGINT 精度丢失。
- 验证范围：新增服务回归测试，确认选中 ID、分页大小和分页标记会完整传入 DAO 查询；前端构建验证导出对话框模板与脚本可编译。

## [2026-08-26] FIX | 工单 AI Agent 队列陈旧请求自动恢复

- 触发：Agent 实际没有执行任务时，工单手动/自动 AI 仍持续打印“等待 Agent 槽位”，`queue_head` 长时间停留在历史请求，`active_count=0`；排队协程同时会持有完整 AI 请求，积压后放大 API 进程内存。
- 根因：旧实现主要在请求缓存缺失或总超时后才清理队列头；若请求在 FastAPI/Celery 断连、重启或 WebSocket 断开前已入队，但请求缓存仍保留 24 小时，就会被历史 `queue_head` 长时间卡住；排队阶段也会持续持有完整 prompt/context。
- 修复：`AgentDispatchService` 新增排队心跳租约与队列头自愈逻辑，抢占槽位前会自动清理已终态、排队租约过期、请求缓存缺失或总超时且无运行租约的队列头；排队阶段仅保留轻量状态，真正发给 Agent 时再从 Redis 恢复完整请求，并对等待日志做固定间隔节流。
- 验证：执行 `uv run pytest tests/test_agent_dispatch_service.py` 与 `uv run ruff check module_qtr/service/agent_dispatch_service.py module_qtr/util/agent_dispatch_config.py tests/test_agent_dispatch_service.py` 通过；补充回归测试覆盖陈旧队列头、排队租约过期和缓存消息恢复场景。
- 排查：只读查询工单 `INC00001882932` 的 AI 任务发现 `queue_head=ticket-ai-analysis:2043457233009664` 对应任务已于 2026-08-26 15:26:13 失败，但 2026-08-26 18:06:22 的后续请求仍被它阻塞。

## [2026-08-26] 工单自动日志去重、自动 AI 复用成功日志、任务日志补齐 TID

- 触发原因：工单修改后会反复自动拉取同一份日志；已有成功日志时自动 AI 有时因为未新建日志记录或缺少版本回填入口而被跳过；任务日志缺少可查询的 TID/trace_id，链路排查困难。
- 影响范围：`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/service/sync/ticket_sync_automation_service.py`、`server/modules/ticket/dao/ticket_log_pull_dao.py`、`server/module_task/*`、`web/src/views/*/job/log.vue`、`web/public/docs/*`。
- 关键改动：
  - 新增“相同拉取参数成功记录”匹配逻辑，自动化命中后直接跳过重复拉取；
  - 自动 AI 统一改为可复用成功日志记录触发，并继续走版本回填、条件检查和通知链路；
  - Celery 任务执行日志表新增 `trace_id` 持久化与查询展示，系统/QTR 任务日志页支持按 TID 检索。
- 验证：新增自动日志去重、自动 AI 复用、任务日志 trace_id 的定向测试，并执行 `uv run pytest tests/test_ticket_sync_automation_reuse.py tests/test_ticket_log_pull_retry_guard.py tests/test_celery_job_trace_id.py` 通过。

## [2026-08-26] INGEST-CODE | 自动 AI 历史与内部状态条件过滤

- 触发：同步入库的工单可能已处理或已完成 AI 分析，继续自动分析会浪费 Token。
- 方案：在日志拉取默认配置中增加 `autoAiAnalysisCondition`，支持历史成功条件和内部工单状态多选；自动触发按 AND 关系检查，手动分析不受影响。
- 关键约束：状态使用工单内部 `status` 编码，不使用外部状态文案；状态未映射或不在允许列表时跳过自动 AI 并记录 `auto-ai` 原因。
- 变更范围：同步配置服务、日志拉取请求模型、自动化运行时快照、自动 AI 触发护栏、同步自动化页面、用户说明。

## [2026-08-26] FIX | 工单AI分析 Agent 响应 JSON 校验误报失败

- 现象：工单 AI 分析实际已由本机 Agent 执行并回传结果，但服务端任务记录被写成 `Cannot check isinstance when validating from json, use a JsonOrPython validator instead.`，页面无法看到真实的 Worker 失败摘要。
- 根因：`HandleResponse.response` 联合类型包含依赖 Python `isinstance` 判定的对象，服务端在工单网关调用和 Redis 缓存回读时误用 `model_validate_json` 直接校验原始 JSON 字符串，Pydantic 在 JSON 校验阶段抛出框架异常。
- 修复：为 `HandleResponse` 增加统一传输负载解析入口，先把 JSON 字符串/字节反序列化为 Python 字典，再执行 `model_validate`；工单 AI 网关与分发缓存统一复用该入口。
- 验证：新增 3 个回归测试，覆盖 `HandleResponse` 传输负载恢复、工单 AI 网关结果解析、Agent 分发缓存读取。
- 影响：修复后页面会优先展示 Agent/Worker 的真实失败原因，例如 PowerShell heredoc 语法不兼容、鉴权失败等，便于继续定位真正的执行问题。

## [2026-08-26] FIX | 工单AI分析提示词约束 Worker 直接输出 JSON

- 现象：Windows Agent 上的 Codex Worker 在部分任务中没有直接返回最终 JSON，而是尝试调用 PowerShell 用 heredoc 写入结果文件，触发 `PowerShell doesn't support heredoc with <<`。
- 根因：当前提示词只要求“输出严格 JSON”，但没有明确禁止 Worker 自行用 shell/python/PowerShell 写结果文件；在 `workspace-write` 沙箱下，模型可能把“产出结构化结果”误解为“需要落盘 JSON 文件”。
- 修复：服务端主提示词与 Agent 本地 fallback 提示词同步增加约束，明确禁止用 shell/heredoc 写结果文件，要求直接把最终 JSON 作为最后一条回复输出，由 CLI/服务自动保存。
- 验证：新增提示词回归测试，校验禁止 shell 文件写入、禁止 heredoc、声明系统自动保存结果文件。
- 影响：优先降低 Windows PowerShell 下 heredoc 误触发概率；若后续仍有个别模型不遵守提示词，再考虑进一步收紧工具权限。

## [2026-08-25] FEAT | 工单 AI Agent 跨进程派发与并发队列

- 触发：`start.sh` 以 Supervisor 分进程启动 FastAPI、Celery Worker 和 Celery Beat，自动 AI 需要在 Worker 侧安全投递到 FastAPI 内的 Agent WebSocket 连接。
- 实现：新增系统参数 `ticket.ai.agent.maxConcurrentTasks`，默认值 1；Celery Worker 通过内部网关 `/qtr/agent/ai-analysis/send/{agent_code}` 提交请求，QTR 域用 Redis 共享队列、运行中租约和短锁控制单 Agent 并发，超过上限的请求只排队等待。
- 语义：队列等待和 Agent 执行共用同一个总超时边界，发给 Agent 的等待预算按剩余时间计算，避免并发队列把任务总超时拉长。
- 验证：补充并发队列与剩余超时回归测试；未修改生产数据库。

## [2026-08-25] FIX | 自动 AI 内部网关错误拼接生产代理前缀导致 404

- 触发：生产 `.env.prod` 使用 `APP_ROOT_PATH=/prod-api` 时，Celery Worker 通过 `127.0.0.1:8080` 访问内部 Agent 网关仍携带 `/prod-api`，自动 AI 连续收到 404。
- 根因：本机直连不经过反向代理，内部路由实际为 `/qtr/agent/ai-analysis/send/{agent_code}`；外部代理前缀不应拼接到本机 URL。
- 排查：只读查询 `ticket_ai_analysis_task`、`ticket`、`ticket_event`、`ticket_log_pull_record`；任务 `2043210025327616` 于数据库记录为失败，错误为内部网关 404；同一工单后续自动任务仍复现相同 URL。未修改数据库数据。
- 修复：`TicketAiAnalysisService._build_agent_gateway_url` 仅拼接本机端口和业务路径，并新增 URL 回归测试；同时补充生产发布后统一重启 FastAPI/Celery 进程的运维说明。
- 验证：定向 pytest 通过（3 passed）；当前工作区静态路由包含 `POST /qtr/agent/ai-analysis/send/{agent_code}`。

## [2026-08-25] FIX | 自动 AI 提交失败原因写入通知与工单事件

- 触发：日志拉取成功后自动 AI 提交被拒绝时，原通知只显示 `record_id/version_id`，无法判断是 Agent 未连接、版本映射还是其他前置校验失败。
- 修复：读取 `result.message` 作为统一失败原因，同时写入通知详情（模板 `${reason}`）和 `auto-ai:failed` 工单事件；事件详情保留版本、Agent、Provider 及失败阶段，并单独提交数据库会话。
- 架构诊断：`start.sh` 的 Supervisor 将 FastAPI、Celery Worker、Celery Beat 分进程启动；Agent WebSocket 连接表仅在 FastAPI 进程内，Celery 自动任务无法直接读取。跨进程派发尚未实现，后续需选择 Redis 消息网关或受保护的 FastAPI 内部中转接口。
- 验证：新增自动 AI 提交失败原因写入事件和通知的定向测试；未修改生产数据库。

## [2026-08-25] INGEST-CODE | 工单自动化结果通知

- 触发：自动拉日志到自动 AI 分析需要按既有推送配置通知成功、失败和跳过结果，并支持业务字段模板变量。
- 架构层：工单同步业务层、日志拉取服务、AI 分析服务、通用通知服务与 Web 同步自动化配置页。
- 创建的页面：无。
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`log.md`。
- 创建的双向链接：0 对（沿用工单域与自动化流程既有双向关联）。
- 变更传播链：`automationNotification` 配置 -> 自动化启动快照 -> 日志拉取记录/工单 extra_data -> `TicketNotifyService` 模板渲染 -> 既有推送配置投递。
- 总共涉及页面：3。

## [2026-08-25] FIX | 工单 AI 分析结果回写事务

- 触发：Agent 已在 2026-08-25 17:48:45 返回成功结果，但任务仍显示执行中，日志报 `Data too long for column 'owner'`。
- 根因：AI 的 `owner_suggestion` 为长文本，写入 `ticket_snapshot.owner`（`String(100)`）时 flush 失败；异常分支未先回滚，导致后续失败状态更新继续命中已失效事务。
- 修复：快照 owner 展示字段按 100 字符截断，完整结果保留在 `ticket.ai_analysis` 与快照结构化数据；异常处理先回滚数据库会话，再写入失败终态。
- 更新页面：`flows/ticket-automation-flow.md`、`web/public/docs/ticket_detail.md`、`web/public/docs/updates/2026-08-25-ticket-ai-result-writeback.md`。

## [2026-08-25] INGEST-CODE | 指定工单手动自动化补跑

- 触发：需要在飞书多维表格主动拉取定时任务关闭时，按指定工单号模拟拉取并重放既有自动化。
- 架构层：工单同步控制器、`TicketManualAutomationService`、Pydantic 请求模型与 Web 同步配置页。
- 创建的页面：无。
- 更新的页面：`flows/ticket-automation-flow.md`、`flows/ticket-external-sync-flow.md`、`log.md`、`web/public/docs/ticket-sync-automation.md`。
- 创建的双向链接：0 对（沿用工单域、外部同步流程和自动化流程既有双向关联）。
- 变更传播链：同步配置页 -> `POST /ticket/sync/automation/manual-run` -> 手动自动化服务 -> 飞书单工单同步入库或本地 `Ticket` ORM 快照 -> `bitable_pull` 后处理。
- 关键约束：飞书模式忽略定时开关、常规筛选和时间窗口，但仍要求连接与字段映射完整且精确匹配唯一记录；数据库模式不重新入库、不覆盖工单字段；两种模式均服从自动化范围与现有场景开关。
- 总共涉及页面：4。

## [2026-08-25] FIX | 工单 AI 分析 Provider 下发优先级

- 触发：工单分析选择 Claude Code/Codex Provider 后，Agent 仍可能读取旧 `workerEnv` 或任务工作区配置。
- 根因：服务端扩展环境变量覆盖了 Provider 核心变量；Codex `config.toml` 的缩进 `base_url` 未被替换；Claude 工作区 `.env` 只追加、不覆盖旧值。
- 修复：Provider 核心连接配置优先于 `workerEnv`，Codex 支持缩进配置覆盖，Claude `.env` 对同名变量执行覆盖。
- 并发配置：`ticket.ai.agent.maxConcurrentTasks`，默认值 `1`，入口为“系统管理 → AI 配置中心 → Agent 并发数”。

## [2026-08-23] FEAT | 工单模块通用提示词按编码复用

- 触发：多个项目存在相同 `module_code` 的模块，需要复用共同 AI 分析说明，同时保留项目模块的特殊说明。
- 架构层：工单域 / HRM 模块管理 / AI 提示词编排 / Web 控制台。
- 变更传播链：`hrm_module_common_prompt` 管理资源 -> `TicketPromptService.resolve_prompt_layers` 按模块编码解析 -> AI 任务 `prompt_text/analysis_context` 快照 -> 工单 summary 与详情层级展示。
- 数据规则：跨项目相同编码保留；不合并 `module_id`，不改写历史工单、统计快照或历史 AI 任务；项目内重复编码先只读盘点，确认清理后再加联合唯一索引。
- 更新页面：`web/public/docs/module_common_prompt.md`、`web/public/docs/updates/2026-08-23-module-common-prompt.md`、`server/docs/ticket_read_api.md`、`web/public/docs/ticket_detail.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`。
- 更新代码：HRM 模块通用提示词 ORM/VO/DAO/Service/Controller、菜单权限、工单 AI 提示词解析与任务快照、summary 契约、前端管理页和详情展示。

## [2026-08-21] FIX | 问题实例详情 DAO 查询回归

- 触发：进入问题详情、编辑页或绑定工单区域时，`TicketIssueDao` 缺少 `list_tickets_by_issue_id`，请求报属性不存在。
- 根因：新增工单搜索 DAO 时误替换了原有按 Issue 查询绑定工单的方法。
- 修复：恢复 `list_tickets_by_issue_id`，保留 `search_tickets_for_issue`；Issue 详情重新按 `ticket.issue_id` 查询有效工单。
- 更新的页面：`server/modules/ticket/dao/ticket_issue_dao.py`、`web/public/docs/updates/2026-08-21-ticket-issue-dao-regression.md`、`web/public/docs/updates/history.md`。
- 验证：补丁已完成静态结构核对；环境中的 Python/npm 命令执行受到运行器限流和解释器 PATH 差异影响。

## [2026-08-21] FIX | 问题实例新增可选字段校验

- 触发：问题实例新增表单未选择负责人时提交 `ownerId: ""`，Pydantic 整数校验失败并返回“参数或数据异常: ownerId”。
- 修复：`TicketIssueBaseModel` 将可选整数空字符串归一化为 `None`；前端新增提交过滤空可选字段。
- 更新的页面：`server/modules/ticket/entity/vo/ticket_issue_vo.py`、`web/src/views/ticket/issue/index.vue`、`server/tests/test_ticket_issue_service.py`、`web/public/docs/ticket_issue.md`、`web/public/docs/updates/2026-08-21-ticket-issue-create-optional-fields.md`。
- 验证：补充空负责人/项目/模块模型归一化测试；构建命令受当前执行器限流影响，待环境恢复后执行。

## [2026-08-21] INGEST-CODE | 工单问题实例关联增强

- 触发：问题管理页面绑定工单使用内部 ID，工单详情无法直接搜索已有 Issue，工单列表缺少批量归因入口。
- 架构层：工单域 / 问题实例归因 / 工单列表 / 工单详情 / 版本展示。
- 更新的页面：`server/modules/ticket/entity/vo/ticket_issue_vo.py`、`server/modules/ticket/dao/ticket_issue_dao.py`、`server/modules/ticket/service/issue/ticket_issue_service.py`、`server/modules/ticket/controller/ticket_issue_controller.py`、`server/modules/ticket/enums/ticket_enums.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/issue/index.vue`、`web/src/views/ticket/components/TicketDetailWithList.vue`、`web/src/views/ticket/index.vue`、`web/public/docs/2026-08-21-ticket-issue-association-plan.md`、`web/public/docs/ticket_detail.md`、`web/public/docs/updates/2026-08-21-ticket-issue-association.md`、`wiki/flows/ticket-issue-attribution-flow.md`。
- 变更传播链：`ticketNo` 远程搜索 -> Issue 单张业务号绑定 -> `ticket.issue_id` 主归因 -> Issue 影响工单数刷新；工单列表当前页多选 -> 全量预校验 -> 批量事务绑定 -> 目标/旧 Issue 计数刷新 -> `ISSUE_ATTRIBUTED` 事件。
- 关键结论：内部 `ticket_id/first_ticket_id` 保留为稳定关联，用户界面改用工单号；批量归因默认不覆盖其他 Issue；相似度和工单分类仍不自动强绑定；Issue 版本先从绑定工单四类版本实时聚合。
- 验证：已补充问题实例服务定向测试、后端编译和前端构建待环境限流恢复后执行。

## [2026-08-21] FIX | 修复工单日志上下文横向滚动

- 触发：用户反馈工单日志上下文查看窗口在关闭换行时无法左右滑动，影响较长日志内容查看。
- 根因：日志行默认样式使用 `overflow: hidden`，在子元素层截断了单行内容，父级滚动容器无法形成横向溢出范围；该规则来自此前日志大文件显示优化。
- 变更传播链：`LogViewerDialog.vue` 日志上下文行样式 -> `.log-content-block` 横向滚动 -> 工单详情日志拉取和日志拉取记录查看入口；服务端上下文行长度保护及完整行按需读取逻辑保持不变。
- 更新文件：`web/src/components/ticket/LogViewerDialog.vue`、`web/public/docs/ticket_log_viewer.md`、`web/public/docs/updates/2026-08-21-ticket-log-viewer-horizontal-scroll-fix.md`、`web/public/docs/updates/history.md`、`wiki/flows/ticket-log-record-isolated-view.md`。

## [2026-08-21] INGEST-CODE | 修复工单日志拉取门店回填

- 触发：工单详情日志拉取弹窗未回填门店，且工单门店值可能不完整或无法匹配门店配置时仍需要原样显示。
- 根因：详情页切换到轻量 summary 后，`TicketSummaryModel` 未声明 `extraData`，导致 `log_pull_hints`、`external_sync.source` 和自动日志配置在响应模型校验时被过滤；同时历史同步字段可能只保存顶层 `external_field_mapping.ticketStore`。
- 变更传播链：`Ticket.extra_data` -> `TicketSummaryModel.extra_data` -> `useLogViewer` 多来源回填 -> `LogPullConfigFields` 按 `org_no/storeCode/sap_org_no` 匹配；命中后提交 `org_no` 并显示门店名称、`org_no`、`sap_org_no`，未命中保留原始值。
- 更新文件：`server/modules/ticket/entity/vo/ticket_read_vo.py`、`server/tests/test_ticket_summary_log_pull_hints.py`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/components/ticket/LogPullConfigFields.vue`、`web/public/docs/ticket_log_pull.md`、`web/public/docs/updates/2026-08-21-ticket-log-pull-store-prefill.md`、`web/public/docs/updates/history.md`、`wiki/entities/services/ticket-domain.md`。

## [2026-08-21] FEAT | 工单轻量概览与按需读取接口

- 功能：新增工单轻量概览、独立相似工单和消息/快照按需读取接口；旧工单详情与消息接口保持兼容。
- 后端新增：`GET /ticket/{ticket_id}/summary`、`GET /ticket/{ticket_id}/similar-tickets`、`GET /ticket/{ticket_id}/messages/page`、`GET /ticket/{ticket_id}/snapshots/page`。
- 契约：相似工单 `data` 返回 `status/message/items`，消息和快照返回 `items/limit/hasMore`；数量参数默认分别为 5、20、10，最大 100。
- 安全：相似工单使用摘要白名单投影，工单、Issue、消息和快照的 BIGINT 主键按字符串返回。
- 关键日志：概览记录未加载消息、快照、相似度和提示词；相似度与按需读取记录 ticket_id、limit、返回数量和 has_more。
- 用户说明：`server/docs/ticket_read_api.md`。
- 验证：新增文件 compileall 与 Ruff 通过；本环境虚拟环境未安装 pytest，相关测试未能执行。

## [2026-08-21] FIX | 工单提交时间口径统一为 submit_time（列表筛选/排序/索引）

- 结论：生产有效工单的 `submit_time` 已全部回填，工单列表、详情响应和实时统计不再从 `extra_data.external_sync` JSON 或 `create_time` 回退提交时间。
- 列表语义：`/ticket/list` 的提交时间范围筛选、默认排序、`submitTime`/`submit_time` 排序和页面展示统一以 `ticket.submit_time` 为准，默认顺序为 `submit_time DESC, ticket_id DESC`；详情与实时统计沿用相同主表时间口径。
- 性能：移除 JSON `COALESCE` 时间表达式后，默认列表可使用既有 `idx_ticket_del_submit_time (del_flag, submit_time, ticket_id)` 反向扫描，避免全表扫描与 Top-N 排序。
- 索引：ORM 同步声明 `idx_ticket_del_module_code_submit_time`、`idx_ticket_log_pull_ticket_created_status`、`idx_ticket_ai_task_ticket_created_status`；物理 `CREATE INDEX` 由运维按同名、同列顺序手工执行，本次未执行 DDL。
- 边界：`externalCreateTime` 继续保留为外部同步来源和审计元数据；同步、导入和手工创建链路仍负责将业务提交时间写入 `submit_time`。
- 验证：新增列表 SQL 编译、列表响应装饰和 ORM 索引元数据回归测试；生产索引创建后需执行只读 `EXPLAIN` 确认模块筛选和最新日志/AI 状态查询命中新索引。

## [2026-08-20] FIX | Provider模型下拉预览字段和工单分析初始化加载

- 现象：Provider弹窗点击“更新模型”后模型选项数量有返回但文案为空；工单AI分析/协同消息弹窗自动回填Provider后模型下拉为空，切换Provider后才出现。
- 根因：模型发现协议服务返回 `model_id/display_name` 普通字典，预览接口未按 Web camelCase 契约转换；工单页面只在 Provider `change` 事件中请求模型，初始化回填未触发请求。
- 修复：预览接口统一输出 `modelId/displayName`；新增工单模型选项加载 hook，初始化和切换均按当前 Provider 加载并忽略过期响应；分析和协同请求透传 `aiModelName`，服务端校验模型属于当前 Provider 启用目录后复用 `selectedWorkerModel` 执行链，空值回退 Provider 默认模型。
- 关键日志：Provider预览成功记录模型数量；任务创建阶段保留 Provider、模型和执行器快照，非法模型直接返回明确错误，不创建任务。
- 验证：后端变更文件 `compileall` 通过；前端 hook 语法检查通过；完整前端构建和真实 Provider/Agent 联调待环境可用后执行。

## [2026-08-20] PERF | 模型目录接口线程池化避免阻塞事件循环

- 原因：模型目录新增接口为异步 FastAPI 路由，但底层 Service、DAO 和远端模型发现仍是同步实现，直接调用会阻塞事件循环。
- 修复：保留既有同步 Service/DAO 接口，模型目录查询、刷新、手动添加、启用/禁用、删除和模型选项接口统一通过 `await run_in_threadpool(...)` 执行。
- 兼容性：不改造共享 Service/DAO 方法，不切换 `AsyncSessionProxy`，降低对其他调用方的影响。
- 验证：模型目录相关控制器、DAO、Service 的 ruff 检查通过。

## [2026-08-20] FEAT | Provider 多模型管理与按场景选模型

- 功能：支持一个 Provider 配置多个可用模型，使用方可按场景选择不同模型，实现"同一 API Key 不同模型"的灵活配置。
- 后端新增：6 个模型管理接口（全局模型列表、刷新并持久化、手动添加、启用/禁用、删除、按编码查询可用模型）。
- 后端修改：`AiProviderProtocolService.generate_text()` 新增 `model_name` 可选参数；`TicketSyncAiConfigService` 各 AI 配置段增加 `modelName` 字段；`TicketLightAiService` 所有调用点透传模型名称。
- 前端新增：Provider 管理页增加"可用模型"管理表格，支持添加/刷新/启用/禁用/删除模型；工单 AI 分析、同步自动化各配置段、协同消息均增加模型选择器。
- 权限：查看模型列表 `system:aiprovider:query`，管理模型 `system:aiprovider:edit`。
- 向后兼容：所有新增字段均为可选，空值时 fallback 到 Provider 的 `default_model`。

## [2026-08-18] FIX | 工单日志搜索内存峰值保护与并发限制

- 触发：生产 Supervisor 记录 FastAPI 在日志搜索开始后多次被 `SIGKILL`，随后由 `autorestart=true` 拉起；搜索实现通过 `communicate()` 和 `splitlines()` 暂存整批 rg 输出，且没有应用层搜索并发上限。
- 根因判断：应用日志只能确认外部 `SIGKILL`，OOM 需由 Pod 状态或 cgroup `memory.events` 最终确认；本次改造针对搜索峰值、超长行和并发叠加增加保护。
- 修复：新增 `maxConcurrentSearches`（默认 2，范围 1-8）和 `maxSearchLineBytes`（默认 524288，范围 1 KiB-4 MiB）配置；rg 最终输出层使用 `--max-columns --max-columns-preview`，Python 降级路径复用同一单行字节限制。
- 修复：rg 管道改为有界队列逐行消费，达到用户动态 `limit`、超时或异常时关闭并 wait 回收子进程；搜索接口不再额外复制固定 500 字符预览。
- 更新的页面：`server/modules/ticket/service/log_pull/ticket_log_service.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`server/modules/ticket/util/ticket_log_search_limiter.py`、`server/modules/ticket/controller/ticket_log_pull_controller.py`、`web/src/views/ticket/syncAutomation/hooks/useLogPullStorageConfig.js`、`web/src/views/ticket/syncAutomation/index.vue`、`wiki/flows/ticket-log-record-isolated-view.md`、`wiki/entities/data-models/ticket-core-models.md`。
- 验证：新增并发限制、配置归一化、UTF-8 单行截断、动态 limit、native rg any/all 和进程流式清理测试；ruff 与日志相关 unittest 全部通过。

## [2026-08-17] FIX | 工单 AI 历史任务恢复写入 NULL 导致生产启动失败

- 触发：生产服务启动时清理 `created` / `running` 状态的工单 AI 历史任务，`ticket_ai_analysis_task.command_line` 被批量更新为 `NULL`，触发 MySQL 非空约束错误并导致 FastAPI 被 Supervisor 反复重启。
- 根因：`TicketAiAnalysisService._mark_task_status` 的 `command_line` 参数允许缺省，但更新数据时直接写入 `None`；数据库实体字段 `command_line` 为非空字段。
- 修复：状态更新时将 `command_line is None` 规范化为空字符串；已有命令内容保持不变。
- 验证：新增任务状态更新单元测试，覆盖缺省命令和已提供命令两种场景。
- 影响：仅影响工单 AI 任务状态更新；服务启动恢复流程不再因缺省执行命令触发数据库非空约束异常。

## [2026-08-17] FIX | Codex Worker 旧 bearer token 导致工单 AI 分析 401

- 触发：本地 Agent 使用 Provider `openai_com`（Provider ID 1）执行 Codex Worker 时，`auth.json.OPENAI_API_KEY` 指纹与 Provider 密钥一致且直接访问 `https://ai-router.dmall.com/v1/models` 返回 200，但 Worker `/responses` 返回 `401 Unauthorized: Invalid token`。
- 根因：任务级 Codex Home 从本机配置复制了 `[model_providers.custom]` 下旧的 `experimental_bearer_token`（例如本地代理令牌 `PROXY_MANAGED`）。Codex CLI 对该字段的使用优先级高于 `auth.json`，因此实际请求没有使用 Provider 下发的 API Key。
- 修复：`client_new/services/ticket_ai_analysis_service.py` 在准备任务级 Codex 配置时同步覆盖当前 `model_provider` 对应区段的 `experimental_bearer_token`；鉴权诊断也按该字段、`auth.json`、环境变量的实际回退顺序取值。
- 验证：新增任务级 bearer token 诊断与配置覆盖测试；`client_new` 定向测试 9 项全部通过。
- 影响：仅影响 `codex` Worker 的任务级配置准备和鉴权诊断，不修改本机全局 Codex 配置，不记录 API Key 明文。

## [2026-08-12] FIX | rg 日志搜索文件数过多导致 execve 参数过长应用重启

- 触发：日志搜索 `_search_by_rg_keywords` 将所有 193 个文件路径拼接为 rg 命令行参数，导致 `subprocess.Popen` 底层 `execve` 参数列表超长抛 `OSError`，未被现有异常处理器捕获，uvicorn worker 崩溃重启。
- 修复：
  - 新增 `RG_MAX_FILE_ARGS = 50` 常量，控制 rg 单次命令行文件数上限。
  - `_search_by_rg_keywords` 拆分为入口方法 + `_search_by_rg_keywords_single`（单批搜索）+ `_search_by_rg_keywords_batched`（分批搜索）。
  - 文件数 > 50 时自动按 50 个一批拆分，每批独立执行 rg 管道、合并去重，命中数达上限后跳过剩余批次。
  - 新增 `OSError` 异常捕获，兜底降级为 Python 搜索。
- 更新的页面：`server/modules/ticket/service/log_pull/ticket_log_service.py`。
- 验证：ruff 静态检查通过。

## [2026-08-11] INGEST-CODE | 日志拉取轮询改后台任务查询 + 停止功能落地

- 触发：日志拉取原实现中 `_poll_external_result` 在后台线程池（`max_workers=2`）内同步阻塞轮询外部平台，单条任务最长占用线程 1800s，批量提交时任务排队受并发限制；前端已有「停止」按钮但后端无 `/stop` 路由（404），`CANCELLED` 枚举无消费。
- 架构层：工单日志拉取服务（提交/探测/下载三阶段拆分）、Celery 周期任务、数据模型、控制器、前端日志拉取 Tab。
- 更新的页面：`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/dao/ticket_log_pull_dao.py`、`server/modules/ticket/controller/ticket_log_pull_controller.py`、`server/modules/ticket/entity/do/ticket_log_pull_do.py`（新增 `poll_deadline_at`）、`server/config/get_db.py`（兼容列升级）、`server/module_task/scheduler_maintenance.py`（新增 `scan_log_pull_records` 周期任务）、`web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/views/ticket/logPullRecord/index.vue`、`web/public/docs/ticket_log_pull.md`。
- 变更传播链：创建记录投递线程池快速提交申请（写 `poll_deadline_at`）→ Celery 周期任务每 30 秒批量扫描（created 兜底提交 / submitting\polling 超时失败 / 单次探测命中则投递下载）→ 下载解析阶段含协作式取消检查点 → 停止接口置 `CANCELLED`。
- 关键规则：任务提交与轮询探测不再受并发数限制；周期任务 `scan_log_pull_records` 只做 `@register_job` 注册，**不在启动时自动写入 `celery_periodic_task`**，需在「系统监控-定时任务」手动配置（与项目其他定时任务一致）；`CANCELLED` 记录被周期任务跳过；下载/解析中断（线程丢失）重启清理为失败，轮询中记录由周期任务接管。
- 验证：`py_compile` 语法检查通过；ruff 静态检查确认本次改动未引入新错误（剩余 12 个均为原有代码问题）；本地起服务全链路验证待 uv/依赖环境与外部平台可达后执行。

## [2026-08-11] INGEST-CODE | 旧日志拉取记录重拉环境与凭证错误显式提示

- 旧的工单日志拉取记录重新拉取时，如果原记录没有保存环境信息，系统现在会直接报错，不再自动回退到第一个环境。
- 外部请求头解析时保留统一凭证解析失败的具体原因，并包装为“日志拉取外部接口凭证不可用：...”的明确错误。
- 日志拉取配置页仍然可以一次性查看全部环境，不影响现有配置展示。

## [2026-08-10] INGEST-CODE | 统一凭证绑定新增模式修复

- 修复统一凭证管理中，从“编辑绑定”切换到“新增绑定”时，表单残留旧 `bindingId` 导致保存误走更新的问题。
- 现在“新增绑定”会强制清空主键，避免同一业务、同一投影类型的后续新增记录覆盖旧记录。
- 同步补充了 `web/public/docs/credential_management.md` 与 `web/public/docs/updates/history.md` 的用户说明和更新记录。

## [2026-08-09] INGEST-CODE | 统一凭证 HTTP 刷新失败自动登录兜底（补充前端配置入口）

- 触发：统一凭证的 `http_refresh` 场景在刷新失败后，需要自动切换到登录接口重新获取凭证，再用登录得到的新凭证继续刷新。
- 架构层：统一凭证 / HTTP 刷新服务 / 刷新流程文档 / 用户说明文档 / 凭证编辑表单。
- 更新的页面：`server/modules/credential/service/credential_refresh_service.py`、`server/tests/test_credential_refresh_service.py`、`web/src/views/system/credential/components/CredentialDialog.vue`、`wiki/flows/credential-refresh.md`、`web/public/docs/credential_management.md`、`web/public/docs/updates/2026-08-09-credential-refresh-login-fallback.md`、`web/public/docs/updates/history.md`。
- 变更传播链：`http_refresh` 请求失败 -> 读取同配置的 `login_url` -> 执行登录请求并提取新密文 -> 用登录后的新凭证重试刷新 -> 乐观锁写回。
- 关键规则：只影响 `http_refresh` 且已配置登录地址的场景；`http_login` 仍保持单次登录语义不变；登录、刷新和重试请求都继续携带当前凭证中的附加 Header、附加 Cookie 和模板变量；前端在 `http_refresh` 模式下同时提供刷新接口和兜底登录接口配置入口。
- 验证：补充了刷新失败后登录兜底和 `refresh_credential()` 分支调用的定向测试，确保最终写回成功。

## [2026-08-09] INGEST-CODE | 统一凭证 HTTP 刷新失败自动登录兜底

- 触发：统一凭证的 `http_refresh` 场景在刷新失败后，需要自动切换到登录接口重新获取凭证，再用登录得到的新凭证继续刷新。
- 架构层：统一凭证 / HTTP 刷新服务 / 刷新流程文档 / 用户说明文档。
- 更新的页面：`server/modules/credential/service/credential_refresh_service.py`、`server/tests/test_credential_refresh_service.py`、`wiki/flows/credential-refresh.md`、`web/public/docs/credential_management.md`、`web/public/docs/updates/2026-08-09-credential-refresh-login-fallback.md`、`web/public/docs/updates/history.md`。
- 变更传播链：`http_refresh` 请求失败 -> 读取同配置的 `login_url` -> 执行登录请求并提取新密文 -> 用登录后的新凭证重试刷新 -> 乐观锁写回。
- 关键规则：只影响 `http_refresh` 且已配置登录地址的场景；`http_login` 仍保持单次登录语义不变；登录、刷新和重试请求都继续携带当前凭证中的附加 Header、附加 Cookie 和模板变量。
- 验证：补充了刷新失败后登录兜底和 `refresh_credential()` 分支调用的定向测试，确保最终写回成功。

## [2026-08-09] INGEST-CODE | 凭证模板变量校验与 Cookie 写回边界

- 触发：主 Header 为 `Cookie` 的凭证在刷新后被响应映射写入结构化 `cookies`，页面因 Cookie Header 与结构化 Cookie 冲突而无法保存；同时请求模板缺少可发现的变量插入和保存前校验。
- 架构层：统一凭证 / 凭证编辑表单 / HTTP 刷新响应提取。
- 更新的页面：`web/src/views/system/credential/components/CredentialDialog.vue`、`server/modules/credential/service/credential_refresh_service.py`、`server/tests/test_credential_refresh_service.py`、`web/public/docs/credential_management.md`、`web/public/docs/updates/2026-08-09-credential-template-variables-and-cookie-writeback.md`。
- 变更传播链：表单变量下拉 -> 光标位置插入 `${secret.xxx}` -> 保存前字段可用性与映射目标校验 -> 后端刷新写回保护 -> 加密凭证快照。
- 关键规则：保留 `${secret.cookie}` 的语义兼容；新增直接读取主 Header 值的高级 `${secret.headerValue}`（兼容历史 `header_value`）；主 Header 为 Cookie 时拒绝 `cookies` / `cookies.名称` 写回并提示改用 `header.cookie`，非 Cookie Header 保持 Header + Cookie 联合认证。
- 验证：新增后端定向测试覆盖 Cookie Header 写回拒绝、Authorization + 结构化 Cookie 允许、`${secret.headerValue}` 渲染和历史字段兼容；刷新日志对全部请求 Header 脱敏；前端构建验证见本次交付记录。

## [2026-08-09] INGEST-CODE | 凭证刷新 Cookie 模板变量修复

- 触发：开发环境凭证 ID `4` 使用 `http_header` 保存 `Cookie`（`headerName=cookie`、`headerValue` 存放完整 Cookie）时，2026-08-09 09:28:11 的刷新请求日志仍显示 `headers.cookie=${secret.cookie}`。
- 架构层：统一凭证 / HTTP 刷新服务 / 请求模板变量与安全日志。
- 创建的页面：无。
- 更新的页面：`flows/credential-refresh.md`、`contracts/credential-api.md`、`web/public/docs/credential_management.md`、`web/public/docs/updates/2026-08-09-credential-refresh-cookie-template.md`、`web/public/docs/updates/history.md`。
- 创建的双向链接：0 对（既有凭证流程、数据模型与接口契约的链接保持不变）。
- 变更传播链：加密凭证快照（`headerName` / `headerValue`） -> `CredentialRefreshService._build_template_secret` -> `${secret.cookie}` 渲染 -> HTTP 刷新请求；请求参数 -> `_mask_request_for_log` -> 脱敏刷新日志。
- 根因与修复：模板渲染只读取密文原始字段，而该类型没有 `cookie` 字段。现在当 Header 名称为 `Cookie` 时，将 Header 值映射为 `${secret.cookie}`；已有 `cookie` 和 `cookieHeader` 字段保持优先级。
- 验证：针对 ID `4` 的已脱敏配置执行模板渲染，确认结果不再含 `${secret.cookie}` 且值与已保存 Header 值一致；未发起真实刷新请求，避免非必要调用外部系统。请求日志会脱敏 Cookie、Token、Authorization、密码等敏感值。
- 总共涉及页面：5。

## [2026-08-08] INGEST-CODE | 工单日志查看器列宽拖拽手柄修复

- 触发：用户反馈日志查看弹窗搜索结果列表没有列宽分隔线，鼠标也不会显示左右拖动状态，导致列宽拖拽无法使用。
- 架构层：Web 前端 / 工单日志查看器 / Element Plus 虚拟表格。
- 更新的页面：`web/src/components/ticket/LogViewerDialog.vue`、`web/public/docs/updates/2026-08-08-ticket-log-viewer-column-resize-handle-fix.md`、`web/public/docs/updates/history.md`、`wiki/flows/ticket-log-record-isolated-view.md`。
- 变更传播链：`el-table-v2.headerCellRenderer` 回调 VNode -> 全局且受 `.ticket-log-viewer-dialog` 限定的手柄样式 -> 16px 可命中分隔线 -> `pointerdown/pointermove/pointerup` 更新列宽状态 -> 虚拟表格列配置重新计算。
- 关键结论：表格回调生成的 VNode 不能稳定匹配组件 `scoped` 样式；拖拽手柄样式改为弹窗范围内的全局样式，并使用 Pointer Events 和指针捕获避免快速拖动时丢失事件。
- 视觉调整：初版 16px 宽、32px 最小高度的手柄虽然恢复可用性，但会显得过大并可能撑高表头；现改为绝对定位的 12px 热区和 1px/16px 细分隔线，不参与 Flex 布局，保持表头默认 44px 高度。

## [2026-08-07] INGEST-CODE | 工单日志搜索结果列宽拖拽与关键字上限调整

- 触发：用户要求日志搜索结果去掉独立时间列，在日志内容列表头保留时间排序箭头，并评估后直接实现结果列宽拖拽；同时把搜索关键字上限从 10 提升到 20，其他限制保持不变。
- 关键结论：`LogViewerDialog.vue` 继续使用 `el-table-v2` 虚拟表格，但时间排序入口已移动到“日志内容”表头；独立时间列已移除，结果表新增轻量自定义列宽拖拽，拖拽期间只更新列配置，对当前结果量级性能影响可控。
- 变更传播链：`LogViewerDialog.vue` 搜索关键字归一化 -> 后端 `TicketLogSearchRequestModel` 请求校验 -> 旧版 `useLogViewer.js` 兼容 Hook -> 更新记录与知识库说明。
- 限制结论：搜索关键字上限已改为最多 20 个、每个最多 200 字符；高亮关键字也同步改为最多 20 个，并按关键字轮换不同颜色，性能影响仍可接受。

## [2026-08-06] FIX | 凭证绑定选项查询参数契约

- `/system/credentials/binding-options` 改用 Pydantic 查询模型接收 `businessType`，修复统一凭证管理和 Web 测试页面进入时的 `business_type` 缺失校验错误。

## [2026-08-06] INGEST-CODE | 凭证与绑定 Tab 及浏览器状态回写边界

- 触发：统一凭证页面上下堆叠凭证、绑定和日志环境配置，用户要求改为两个 Tab，并保留日志外部环境的系统参数配置方式。
- 架构层：统一凭证 Web 控制台、凭证绑定服务、浏览器状态回写、日志拉取系统参数。
- 更新的页面：`contracts/credential-api.md`、`entities/data-models/credential-management.md`、`flows/credential-refresh.md`、`index.md`、`web/public/docs/credential_management.md`。
- 变更传播链：凭证绑定 `writebackEnabled` -> storageState 回写接口 -> 版本乐观锁与操作审计；日志环境配置 -> `ticket.logPull.external` 系统参数 -> `credentialBindingId` -> HTTP 投影。
- 关键约束：统一凭证页面仅保留“凭证 / 业务绑定”两个 Tab；普通 Web 执行只读；回写必须显式开启、本地缓存已启用且版本一致。

## [2026-08-06] FIX | 凭证接口鉴权日志数据库会话

- 现象：凭证新增、更新、删除接口返回 500，日志装饰器在鉴权查询时收到 `query_db=None`。
- 根因：凭证控制器使用 `db` 参数名，而系统日志装饰器按约定读取 `query_db`。
- 修复：统一凭证控制器各接口数据库依赖参数为 `query_db`，保证鉴权和操作日志写入使用同一会话。

## [2026-08-05] INGEST-CODE | 工单日志搜索结果时间排序修复

- 触发：用户反馈工单日志查看器搜索结果的“日志时间”表头点击无响应。
- 架构层：Web 前端 / 工单日志查看器 / 虚拟结果表格。
- 更新的页面：`web/src/components/ticket/LogViewerDialog.vue`、`web/public/docs/updates/2026-08-03-ticket-log-viewer-search-result-virtual-table.md`、`web/public/docs/updates/history.md`、`wiki/flows/ticket-log-record-isolated-view.md`。
- 变更传播链：日志时间表头点击 -> `toggleLogTimeSort` 切换升降序 -> 替换 `hits` 数组引用 -> `el-table-v2` 重渲染排序结果。

## [2026-08-05] FEAT | 统一凭证管理模块

- 触发：将 Web Session、日志拉取 Header 和远端同步 API Key 集中管理。
- 架构层：数据模型、服务、接口、定时任务、工单同步。
- 创建的页面：credential-management、credential-refresh、credential-api。
- 更新的页面：log.md。
- 创建的双向链接：3 对（新增）。
- 变更传播链：凭证绑定 → HTTP/浏览器投影 → 工单与 Web 业务。
- 总共涉及页面：4

## [2026-08-05] INGEST-CODE | 统一凭证管理旧状态链路清理

- 触发：凭证管理改造后继续移除 Web 用例和新版客户端遗留的 Browser Session / Runtime Profile 选择、缓存和自动回写。
- 架构层：Web 用例控制台、Web 用例服务、PySide6 Agent 浏览器运行时、统一凭证绑定。
- 更新的页面：`entities/data-models/credential-management.md`、`flows/credential-refresh.md`、`web/public/docs/credential_management.md`、`web/public/docs/updates/2026-08-05-credential-management.md`。
- 变更传播链：Web 用例执行/录制/回放 -> `credentialBindingId` -> `CredentialResolveService` 生成 Playwright storageState -> Agent 浏览器上下文；录制完成 -> 显式创建浏览器凭证与 Web 绑定。
- 关键约束：旧 Session/Profile 不再作为状态来源、缓存键或自动写回目标；普通运行只读凭证快照。

## [2026-08-04] INGEST-CODE | 当前系统工单自定义实时统计通知

- 触发：用户要求将专题统计能力扩展为当前系统内可配置的定时统计，结果不落统计快照，并支持配置范围、规则、通知渠道和消息格式。
- 架构层：工单域 / 实时统计服务 / 通知投递 / 调度任务 / Web 配置页。
- 创建的页面：`entities/services/ticket-custom-statistics.md`、`flows/ticket-custom-statistics-notification.md`、`contracts/ticket-custom-statistics.md`、`web/public/docs/updates/2026-08-04-ticket-custom-statistics-notification.md`。
- 更新的页面：`index.md`、`entities/services/ticket-domain.md`、`entities/services/task-scheduler-domain.md`、`web/public/docs/ticket-sync-automation.md`。
- 创建的双向链接：6 对（统计服务、流程、契约、工单域和任务调度域）。
- 变更传播链：`ticket.sync.automation.customStatisticsProfiles` -> `TicketCustomStatisticsDefinitionService` -> `TicketCustomStatisticsDao` -> `TicketCustomStatisticsService` -> `TicketStatisticsNotificationService` -> `TicketSyncNotifyService`；手动入口 `POST /ticket/sync/custom-statistics/run` 与定时任务 `ticket_custom_statistics_report` 复用同一编排服务。
- 总共涉及页面：8。

## [2026-08-03] INGEST-CODE | 工单日志查看器搜索结果内容列不换行

- 触发：用户反馈 `web/src/components/ticket/LogViewerDialog.vue` 中虚拟表格的日志内容列会换行，期望保持单行显示。
- 关键结论：`el-table-v2` 的内容单元格需要显式维持单行省略样式，避免长文本在虚拟表格里自动折行并抬高行高。
- 变更传播链：`LogViewerDialog.vue` 搜索结果内容列 `cellRenderer` -> 单行省略样式 -> 更新说明文档和更新历史。
- 文档结论：`web/public/docs/updates/2026-08-03-ticket-log-viewer-search-result-virtual-table.md` 与 `web/public/docs/updates/history.md` 已同步补充这次样式修复。

## [2026-08-03] INGEST-CODE | 帮助文档用户说明与更新记录分层

- 触发：用户希望 `web/public/docs` 主要承载面向最终用户的详细使用说明，同时把变更记录单独放入独立目录并保持自动发现展示。
- 关键结论：帮助中心仍通过 `docs-index.json` 自动发现文档，但索引和菜单规则已按“用户说明 / 更新记录”分层，更新记录统一走 `web/public/docs/updates/`。
- 变更传播链：`web/vite/plugins/docs-index.js` -> `web/src/views/about/about.vue` -> `web/public/docs` 用户说明文档和 `web/public/docs/updates/` 更新记录。
- 文档结论：用户说明需要补齐功能用途、入口、配置项、参数示例、注意事项和常见问题；修改业务逻辑时若无对应说明文档，必须先补齐再交付。

## [2026-07-31] INGEST-CODE | 自动化关注范围模块 Code 与历史统计匹配

- 触发：开发环境配置模块名称关键字 `POS` 后，统计 2026-07-23 至 2026-07-30 无数据；同时需要模块 Code 配置和空条件放行语义。
- 关键结论：开发库历史 POS 工单的 `module_id` 全部为空，原实现只按 HRM 模块 ID 统计导致 0 条；现在实时/快照统计均可直接按工单或快照 `module_name` 关键字匹配，模块 Code 先解析为系统模块 ID。
- 变更传播链：`TicketAutomationScopeService` -> `TicketDao`/统计 DAO -> 处理统计服务 -> 统计页面；同步配置前端新增 `moduleCodes`，范围开启但三类条件均为空时不限制。
- 权限结论：自动化关注范围不单独限制 admin，页面共用 `ticket:sync:config:list/edit`；开发库当前仅 `manager` 角色拥有对应菜单权限。

## [2026-07-31] INGEST-CODE | 工单统计自定义趋势图默认展示

- 触发：已配置且启用的自定义趋势指标在工单统计页面没有显示。
- 关键结论：后端 `/ticket/statistics/trend` 已正常返回 `customMetrics`，但前端加载定义后清空选中项，且趋势容器没有将自定义图纳入可见条件。
- 变更传播链：已启用指标定义 -> 默认选中 `metricCodes` -> 趋势接口 -> 自定义图表容器与 ECharts 渲染。

## [2026-07-31] INGEST-CODE | 自定义趋势空值条件与工单类型候选

- 触发：自定义趋势的工单类型条件需要统计空字符串或 `null`，并希望直接选择系统工单类型。
- 关键结论：新增 `is_empty`/`is_not_empty` 条件，不复用文本 `null`；配置归一化允许这两个运算符没有匹配值，运行时统一处理 `None`、空字符串和空白。
- 变更传播链：趋势指标编辑器 -> 同步配置规范化 -> 条件匹配工具 -> 实时统计和快照指标计算；`issueTypeId` 匹配值候选来自当前 `statClassification.issueTypes`。

## [2026-07-31] FEAT | 工单可配置分类与趋势指标

- 移除硬编码的 Bug、非Bug、支持类和问题性质趋势；固定趋势改为按工单类型字段聚合。
- `is_problem` 保持既有 AI、工单类型和关闭结果回退入库逻辑；仅从固定趋势统计中移除。
- 增加外部接口字段映射工单类型、人工/外部/AI 分类来源审计和映射规则 ID。
- 既有批量重归类接口新增 `external_mapping` 策略，可依据已保存外部元数据重跑映射。
- 增加受字段白名单保护的自定义趋势指标及日/业务周通用快照表；统计页仅按用户选择的指标查询数据。
- 对应迁移脚本：`server/sql/20260731_ticket_configurable_classification_metrics.sql`；详细操作文档：`web/public/docs/2026-07-31-ticket-configurable-classification-metrics.md`。

## [2026-07-31] INGEST-CODE | 工单批量映射归类前端入口

- 触发：用户确认采用明确的“映射归类”选项，不以正则规则为空作为映射或 AI 的隐式兜底。
- 架构层：工单域 / 同步自动化 Web 控制台 / 批量重归类接口。
- 创建的页面：`web/public/docs/2026-07-31-ticket-external-mapping-reclassification-ui.md`。
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`。
- 创建的双向链接：0 对（沿用工单域与同步自动化既有链接）。
- 变更传播链：同步自动化策略选择 -> `POST /ticket/sync/auto-category/reclassify` 的 `strategy=external_mapping` -> `TicketBatchReclassificationService` -> `TicketExternalClassificationMappingService` -> 工单类型与分类来源审计字段。
- 总共涉及页面：5。

## [2026-07-31] INGEST-CODE | 工单自动化关注范围

- 触发：放开飞书模块过滤后仍需避免范围外模块消耗 AI Token 或发送自动群消息。
- 架构层：工单同步业务层、统计服务层、同步配置与前端统计展示层。
- 创建的页面：无。
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`log.md`。
- 创建的双向链接：0 对（沿用工单域与自动化流程既有双向关联）。
- 变更传播链：外部字段映射 -> 自动化范围判定 -> AI/日志/向量/自动群推送门禁 -> 默认统计模块过滤。
- 总共涉及页面：3。

## [2026-07-29] INGEST-CODE | 工单项目版本中心与发布事实

- 触发：用户确认版本必须统一维护，工单自动发现版本时不能阻断业务，并要求开始实施。
- 架构层：工单域 / 版本主数据 / 发布管理 / AI 仓库映射。
- 创建的页面：`concepts/ticket-version-center.md`、`web/public/docs/2026-07-29-ticket-version-center.md`。
- 更新的页面：`index.md`、`entities/data-models/ticket-core-models.md`、`entities/services/ticket-domain.md`、`web/public/docs/update_history.md`。
- 变更传播链：工单手工创建、同步、导入、日志提取和批量版本维护 -> `TicketVersionService.assign_detected_ticket_version` / `validate_ticket_version_ids` -> `ticket_version` 候选/确认版本 -> `ticket.*_version_id`；版本中心 -> `ticket_version_release` 发布事实；版本中心 -> `ticket_ai_repo_mapping.version_id`。
- 关键约束：发布事实不自动关闭工单；验证通过后才由既有工作流处理关闭。未知版本创建 `discovered` 候选版本，不自动创建 AI 仓库映射。
- 总共涉及页面：5。

## [2026-07-29] INGEST-CODE | 工单版本中心仅 ID 关联

- 触发：用户明确不保留旧版本文本和旧数据兼容，要求工单、AI 映射和 AI 任务统一只关联版本中心 ID。
- 架构层：工单域 / 版本中心 / 外部同步 / Excel 导入 / 日志提取 / AI 分析 / Web 控制台。
- 创建的页面：`web/public/docs/2026-07-29-ticket-version-id-only.md`。
- 更新的页面：`concepts/ticket-version-center.md`、`entities/data-models/ticket-core-models.md`、`entities/services/ticket-domain.md`、`web/public/docs/update_history.md`。
- 变更传播链：外部版本文本 -> `TicketVersionService.assign_detected_ticket_version` -> `ticket_version` 候选记录 -> 工单或 AI 链路 `version_id`；版本展示 -> 版本中心反查。
- 关键约束：`ticket`、`ticket_ai_repo_mapping` 和 `ticket_ai_analysis_task` 删除版本文本列；迁移必须先回填 ID 并通过预检，再删列。
- 2026-07-29 补充：历史版本文本回填比较显式统一为 `utf8mb4_unicode_ci`，兼容既有 `utf8mb4_0900_ai_ci` 与 `utf8mb4_unicode_ci` 列的排序规则差异。
- 2026-07-29 修复：版本 DAO 不再通过通用分页工具提前转为字典，服务层以 `TicketVersion` ORM 实体和 `TicketVersionListItem` dataclass 完成发布摘要编排；版本选项接口改为 Pydantic 查询模型，统一接收 `projectId`。
- 2026-07-29 修复：AI 仓库映射列表同样移除通用分页字典转换，服务层以 `TicketAiRepoMapping` ORM 实体和 `TicketAiRepoMappingListItem` dataclass 反查版本中心并输出 Pydantic 响应模型。
- 2026-07-29 修复：`TicketVersionOptionResponseModel` 启用 `populate_by_name`，服务层以 snake_case 构造版本选项时不再触发 camelCase 别名字段缺失校验；工单详情、编辑和仓库映射共用该接口。
- 2026-07-29 修复：迁移生成的版本 ID 超过 JavaScript 安全整数范围时，版本列表、选项、发布记录、AI 映射、AI 任务和工单版本关联响应统一转为字符串；后端请求模型继续按整数校验。

## [2026-07-28] INGEST-CODE | AI Provider 能力模型重构

- 触发：用户要求 Provider 明确区分平台、协议和业务用途，模型可远端拉取，密钥查看需密码二次验证，且不保留旧数据兼容代码。
- 架构层：系统管理 / AI Provider；工单轻量 AI；工单 AI 分析 Worker。
- 新增文件：`module_admin/service/ai_provider_capability_service.py`（能力契约）、`module_admin/service/ai_provider_protocol_service.py`（协议调用和模型发现）、`module_admin/service/ai_provider_model_catalog_service.py` 与 `dao/ai_provider_model_dao.py`（模型目录）、`server/sql/20260728_ai_provider_capability_model.sql`（数据库重构脚本）。
- 变更传播链：Provider 平台/协议/用途/执行器 -> `/system/aiprovider/options` 场景过滤 -> 工单配置下拉 -> 轻量直连或 Codex Worker 的服务端强校验。
- 关键结论：`provider_type` 已不再作为兼容入口；执行 SQL 后旧 Provider 必须逐条重新确认用途、执行器与协议，未配置的 Provider 不会出现在工单候选列表。

## [2026-07-28] INGEST-CODE | AI Provider 草稿模型刷新与连通性测试

- 触发：新增或编辑 Provider 时，用户要求“更新模型”和模型测试必须使用弹窗当前填写的地址、协议、模型和扩展配置，不能回退到尚未保存的旧数据库配置。
- 架构层：系统管理 / AI Provider / 表单草稿连接服务。
- 新增文件：`module_admin/service/ai_provider_connection_service.py`。
- 变更传播链：Provider 弹窗草稿 -> `/system/aiprovider/model-catalog/preview` 或 `/system/aiprovider/connection/test` -> 临时 Provider 连接对象 -> 协议服务；新增使用页面密钥，编辑未填写新密钥时仅在服务端读取同一 Provider 的密文密钥。
- 关键结论：模型目录和测试请求均不写数据库、不回显密钥；旧的“按已保存 Provider 配置刷新模型目录”接口已移除，避免临时修改配置时测试错目标。

## [2026-07-28] INGEST-CODE | 工单日志查看器文件范围与 Esc 交互

- 触发：日志查看弹窗的文件范围下拉需要始终展示当前日志拉取记录全部文件；子区域全屏时按 Esc 不应关闭弹窗。
- 架构层：工单模块 / 日志查看器前端交互。
- 更新的页面：`web/src/components/ticket/LogViewerDialog.vue`（准备完成后调用文件列表接口并按后端顺序维护下拉项；全屏子区域优先拦截 Esc 并还原）、`web/public/docs/2026-07-04-ticket-log-viewer-file-scope-highlight.md`、`web/public/docs/2026-07-28-ticket-log-viewer-file-list-and-escape.md`、`web/public/docs/update_history.md`、`wiki/flows/ticket-log-record-isolated-view.md`。
- 变更传播链：`GET /ticket/logs/files` -> `LogViewerDialog.availableFiles` -> 文件范围下拉；文档捕获阶段的 `Escape` 事件 -> 子区域全屏状态还原 -> `el-dialog` 默认关闭行为。
- 关键结论：搜索结果只控制结果表，不再控制可选文件集合；任一子区域全屏时 Esc 被消费并恢复普通视图，非全屏状态下弹窗仍可由 Esc 关闭。

## [2026-07-28] INGEST-CODE | 工单 AI Codex 鉴权故障诊断

- 触发：历史任务返回 `401 Unauthorized: Invalid token`，需要区分任务级配置复制、当前 key 有效性与 Provider Responses 链路故障。
- 架构层：工单域 / 新版 PySide6 Agent / Codex Worker / OpenAI 兼容 Provider。
- 创建的页面：`web/public/docs/2026-07-28-ticket-ai-codex-auth-diagnostic.md`。
- 更新的页面：`flows/ticket-automation-flow.md`、`entities/services/ticket-domain.md`、`web/public/docs/update_history.md`。
- 变更传播链：任务级 `.codex_home/auth.json` 与 `config.toml` -> Worker 失败诊断 -> 命中 401 时 `GET /models` 探测 -> `ai_analysis_step` / `ai_analysis_error` 事件 -> 服务端系统日志。
- 关键约束：只记录密钥长度与 SHA-256 前 16 位；探测不调用模型、不重试原任务；`/models` 返回 200 时仍需结合 Worker request ID 排查 Provider 的 Responses 链路。

## [2026-07-27] INGEST-CODE | 工单 AI 任务级 Codex 模型目录复制

- 触发：Agent 执行工单 AI 分析时，Codex Worker 启动后立即返回“系统找不到指定的文件。 (os error 2)”。
- 架构层：新版 PySide6 客户端 / 工单 AI Worker / Codex 配置隔离。
- 创建的页面：`web/public/docs/2026-07-27-ticket-ai-codex-model-catalog-copy-fix.md`。
- 更新的页面：`flows/ticket-automation-flow.md`、`entities/services/ticket-domain.md`。
- 创建的双向链接：0 对（沿用工单自动化流程与工单域既有双向链接）。
- 变更传播链：用户级 `config.toml.model_catalog_json` -> `TicketAiCodexConfigService.copy_model_catalog` -> 任务级 `.codex_home` -> `codex exec` 启动。
- 总共涉及页面：3。

## [2026-07-27] INGEST-CODE | 工单轻量 AI 配置统一收敛

- 触发：用户要求清理 AI 配置中心与工单同步配置之间的重复配置，不保留旧配置兼容，并让群推送按工作流状态显示名判断。
- 架构层：工单域 / 同步配置 / 轻量 AI / 定时任务 / 群推送 / Web 控制台。
- 创建的页面：`web/public/docs/2026-07-27-ticket-sync-light-ai-config-consolidation.md`。
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`flows/ticket-external-sync-flow.md`、`web/public/docs/update_history.md`。
- 创建的双向链接：0 对（沿用工单域与同步流程既有双向链接）。
- 变更传播链：`ticket.sync.automation` -> `TicketSyncAiConfigService` -> 翻译/标题总结/分类/参数提取/知识提炼；定时任务显式 `automation` -> 主动拉取任务级覆盖；工作流状态编码 -> `status_name` -> 群推送条件表达式。
- 总共涉及页面：5。

## [2026-07-27] INGEST-CODE | 工单 AI 整包日志缓存与手工选择

- 触发：同一工单重复执行 AI 分析时，Agent 每次重复下载整包日志；用户要求默认使用最新日志，并可手动选择历史日志记录。
- 架构层：工单域 / AI 分析 / 新版 PySide6 Agent / Web 控制台。
- 创建的页面：`web/public/docs/2026-07-27-ticket-ai-log-cache-and-selection.md`。
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`web/public/docs/update_history.md`。
- 变更传播链：`TicketAiAnalysisRequestModel.log_pull_record_id` -> 成功日志归属校验 -> Agent `log_cache/ticket_<id>/log_pull_<id>/<sourceHash>` -> Worker 提示词实际日志目录；工单详情 AI 弹窗 -> 成功日志选择列表 -> 指定 `logPullRecordId`。
- 关键日志：首次下载记录“下载并解压整包日志”，命中缓存记录“复用本地整包日志缓存”，本地归档可访问时记录“使用本地归档并解压整包日志”。

## [2026-07-26] INGEST-CODE | 群推送人员邮箱解析新增 raw_payload.fields 兜底

- **群推送人员邮箱解析新增 raw_payload.fields 兜底**：`ticket_sync_notify_service.py` 的 `_resolve_ticket_person_email` 邮箱解析链路新增第四级回退，从 `raw_payload.fields`（多维表格原始字段）中按姓名匹配飞书人员对象直接提取邮箱。解决 bitable_pull 场景下当 email 类字段未映射到 external_field_mapping 且系统无对应用户时，@mention 始终为空的问题。同时将 bitable_pull 场景也纳入 `TicketExternalBitableEmailService.enrich_person_emails` 的反查补齐范围。
- **wiki/flows/ticket-external-sync-flow.md**：更新 5.1.13 步描述，记录新增的邮箱兜底解析逻辑。

## [2026-07-25] INGEST-CODE | 工单群推送条件表达式引擎（v2: 移除旧条件）

- 触发：用户要求完全移除旧的 `autoPushStatuses` 和 `autoSendAfterTime`，以及帮助提示缺少可用字段列表。
- 架构层：工单模块 / 同步服务 / 群推送配置。
- 更新的页面：`server/modules/ticket/service/sync/ticket_sync_group_push_service.py`（删除 `resolve_ticket_submit_time`、`resolve_group_push_auto_send_after_time`、`normalize_group_push_auto_statuses`、`should_skip_auto_group_push_by_status`、`_evaluate_auto_push_condition`、`should_skip_auto_group_push_by_submit_time`；新增 `should_skip_auto_group_push_by_condition`）、`server/modules/ticket/service/sync/ticket_sync_config_service.py`（删除 `DEFAULT_GROUP_PUSH_AUTO_STATUSES`、`normalize_group_push_auto_statuses`、`autoPushStatuses`/`autoSendAfterTime` 配置项）、`web/src/views/ticket/syncAutomation/index.vue`（删除两个旧表单项，更新帮助 popover 加入完整字段列表和更多示例）、`web/src/views/ticket/syncAutomation/hooks/useSyncConfig.js`（删除 `groupPushAutoStatusOptions`、`autoPushStatuses`/`autoSendAfterTime` 所有引用）
- 更新的页面：`wiki/flows/ticket-external-sync-flow.md`（步骤 11.1 描述更新）
- 变更传播链：仅影响自动群推送过滤配置；旧配置 `autoPushStatuses` 和 `autoSendAfterTime` 不再可用，需用 `autoPushCondition` 表达式重写。
- 关键结论：`autoPushCondition` 是唯一过滤条件，留空表示全部推送。语法错误会安全跳过并记录日志。前端帮助 tooltip 已包含完整语法说明、6 个常用示例和按分类列出的所有可用字段。

## [2026-07-25] INGEST-CODE | 工单群推送条件表达式引擎

- 触发：用户要求支持自定义流推送过滤条件，不再仅按工单状态判断。
- 架构层：工单模块 / 同步服务 / 群推送配置。
- 创建的页面：`web/public/docs/2026-07-25-ticket-group-push-custom-condition.md`
- 新增的文件：`server/modules/ticket/service/sync/ticket_sync_condition_evaluator.py`（条件表达式引擎）
- 更新的页面：`server/modules/ticket/service/sync/ticket_sync_group_push_service.py`（`should_skip_auto_group_push_by_status` 优先使用 `autoPushCondition` 表达式）、`server/modules/ticket/service/sync/ticket_sync_config_service.py`（`default_group_push_config` 新增 `autoPushCondition: ""`）、`web/src/views/ticket/syncAutomation/index.vue`（新增自定义推送条件输入框与帮助 tooltip）、`web/src/views/ticket/syncAutomation/hooks/useSyncConfig.js`（默认值与序列化适配）
- 更新的页面：`wiki/flows/ticket-external-sync-flow.md`（步骤 11.1 新增）
- 变更传播链：仅影响自动群推送过滤判断，不影响其他链路；留空时完全向后兼容。
- 关键结论：实现了安全受限的布尔表达式求值器，支持字段比较、列表成员、空值判断和逻辑运算。优先使用自定义表达式，否则回退到原有状态白名单。

## [2026-07-24] INGEST-CODE | 版本号统一管理

- 触发：用户要求统一 server/web/client_new 三端版本号，每端只需修改一处。
- 架构层：基础设施 / 配置管理。
- 创建的页面：`web/public/docs/2026-07-24-version-unified.md`
- 新增的文件：`server/version.py`、`client_new/version.py`
- 更新的页面：`server/config/env.py`（`app_version` 默认值从 `version.py` 导入）、`server/.env.base` / `.env.dev` / `.env.prod` / `.env.test`（删除 `APP_VERSION`）、`server/pyproject.toml`（注释指向 `version.py`）、`client_new/utils/__init__.py`（`VERSION` 从 `version.py` 导入）、`client_new/pyproject.toml`（版本号从 `0.1.0` 同步为 `1.0.4.4`）、`client_new/QTRClientNew.spec` / `QTRClientNewPortable.spec`（从 `version.py` 读取版本设置 exe 文件属性）
- 变更传播链：无传播影响，纯配置变更。
- 关键结论：三端版本独立演进。发版时只需修改 `server/version.py`、`client_new/version.py`、`web/package.json`。`pyproject.toml` 中的 `version` 字段仍需手动同步（Python 包元数据无法动态读取）。

## [2026-07-22] INGEST-CODE | 工单日志查看下载进度迁移至 Redis

- 触发：用户要求将日志准备下载进度从进程内存迁移到 Redis，解决多实例部署时的请求粘性问题。
- 架构层：工单域 / 日志拉取准备进度。
- 创建的页面：`web/public/docs/2026-07-21-ticket-log-view-download-progress.md`
- 新增的文件：`server/modules/ticket/service/log_pull/ticket_log_prepare_progress_service.py`、`web/src/views/ticket/hooks/useLogPrepareProgress.js`
- 更新的页面：`server/modules/ticket/controller/ticket_log_pull_controller.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/service/log_pull/ticket_log_service.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue`、`web/src/views/ticket/logPullRecord/index.vue`、`wiki/flows/ticket-log-record-isolated-view.md`
- 变更传播链：`TicketLogPrepareProgressService`（新）使用 `app.state.redis` 存储进度快照（key 前缀 `ticket:log-prepare-progress`，TTL 30 分钟）-> Controller 在线程池下载回调中用 `asyncio.run_coroutine_threadsafe` 安全跨线程写入 -> `TicketLogPullService._download_archive` / `_download_file_from_ftp_to_temp` 上报 HTTP/FTP 下载字节 -> 前端 `useLogPrepareProgress` 每 400ms 轮询 `GET /ticket/logs/prepare-progress`，`downloading=true` 时替换列表行"查看日志"按钮为圆形进度条。
- 关键结论：进度状态不持久化，TTL 到期自动清除；若 `CACHE_BACKEND=memory` 则退化为单进程内存存储，行为等价于迁移前。

## [2026-07-22] INGEST-CODE | 日志拉取商家参数配置与门店按需加载

- 触发：商家规模较小，要求不新增商家维护模块或商家表；商家由参数配置维护，选择商家后才按 `vender_no` 查询门店。
- 架构层：工单域 / 日志拉取配置 / 系统参数配置 / 门店选项查询。
- 创建的页面：`web/public/docs/2026-07-22-ticket-log-pull-vendor-config-lazy-store-options.md`。
- 更新的代码：`server/modules/ticket/controller/ticket_log_pull_controller.py`、`server/modules/ticket/dao/ticket_log_pull_dao.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`server/sql/20260722_ticket_log_pull_vendor_config.sql`、`web/src/components/ticket/LogPullConfigFields.vue`、`web/src/views/ticket/logPullRecord/index.vue`。
- 变更传播链：`sys_config.ticket.logPull.vendors` -> 日志拉取商家选项接口 -> 商家下拉 -> 携带 `vender_no` 查询 `ticket_log_pull_store_config` -> 门店下拉。
- 关键结论：`vender_no` 是商家参数配置和门店配置的唯一关联键；首次加载不读取门店表，日志拉取记录和外部接口现有的整数 `vendorId` 字段保持兼容。
- 补充交互：商家和门店选择器均保留 `filterable + allow-create + default-first-option`，用户输入并确认的文本可直接作为日志拉取参数，不会被配置选项限制。

## [2026-07-21] INGEST-CODE | 工单日志选区高亮回归修复

- 触发：用户反馈工单详情页日志搜索详情中，选中文本无法高亮也无法作为候选词复制，要求修复选中即高亮、取消选区移除临时高亮、保留其他高亮词，并分析是否改用编辑器展示日志详情。
- 架构层：Web 前端 / 工单详情日志拉取 tab / 日志上下文高亮。
- 创建的页面：`web/public/docs/2026-07-21-ticket-log-selection-highlight-regression-fix.md`
- 更新的代码：`web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue`
- 变更传播链：日志上下文浏览器选区 -> `captureLogViewerHighlight` 写入临时高亮词 -> `TicketDetailLogPullTab.vue` 使用 CSS Highlight API 注册文本节点 `Range` -> 浏览器原生选区保持可复制；不支持 CSS Highlight API 时继续使用 `<mark>` 分片回退。
- 关键结论：当前日志详情只展示上下文窗口，短期继续使用 `<pre>` 更轻；若未来展示整份大日志再考虑 CodeMirror/Monaco，并需要自定义 gutter 才能保留原始日志行号。

## [2026-07-21] INGEST-CODE | 工单优先级双向补齐与群模板处理人兜底

- 触发：用户要求外部推送、内网拉取和飞书多维表格主动拉取入库时，外部优先级和内部优先级缺一侧也要同时入库，并要求群消息模板当前处理人为空时可用内部负责人替换。
- 架构层：工单域 / 外部同步入库 / 飞书主动拉取 / 远端拉取 / 群消息通知模板。
- 创建的页面：`web/public/docs/2026-07-21-ticket-priority-pair-and-assignee-template-fallback.md`
- 更新的页面：`server/modules/ticket/util/ticket_priority_util.py`、`server/modules/ticket/service/sync/ticket_external_sync_request_service.py`、`server/modules/ticket/service/sync/ticket_bitable_pull_service.py`、`server/modules/ticket/service/sync/ticket_remote_sync_service.py`、`server/modules/ticket/service/sync/ticket_sync_payload_service.py`、`server/modules/ticket/service/sync/ticket_sync_notify_service.py`、`web/src/views/ticket/syncAutomation/hooks/useSyncConfig.js`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`ticket_priority_util.complete_ticket_priority_pair` -> 外部推送请求归一化 / 主动拉取记录转换 / 远端拉取模型转换 / 入库 payload 兜底 -> `customer_priority/internal_priority` 同时入库；群消息变量构造 -> 当前处理人展示和 @ 变量为空时回退内部负责人。
- 关键结论：本次不改变“双方都有值时各自入库”的语义，只在缺一侧时按 `Level 0/A/B/C/D <-> P0/P1/P2/P3/P4` 补齐；未安装 `pytest`，本地仅完成 ruff 检查，新增单测待环境补齐后执行。

## [2026-07-21] INGEST-CODE | 工单群推送一线人员邮箱错配排查日志

- 触发：用户反馈主动拉取工单群推送中 reporter name 正确但 email 错误，导致飞书 @ 到错误人员；部分工单 email 为空导致无法 @ 一线人员。
- 架构层：工单域 / 主动拉取 / 群消息推送
- 创建的页面：`web/public/docs/2026-07-21-ticket-group-mention-email-diagnostic.md`
- 更新的页面：`flows/ticket-external-sync-flow.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketBitablePullService.build_bitable_pull_sync_object` -> 主动拉取人员字段映射日志；`TicketSyncNotifyService._resolve_ticket_person_email` -> 群推送邮箱来源日志；`TicketSyncNotifyService._resolve_group_mention_open_ids` -> 飞书用户名错配告警。
- 总共涉及页面：2

## [2026-07-21] INGEST-CODE | 新版客户端 POS 启动日志与任务生命周期保护

- 触发：启动 POS 后客户端 Python 进程在 `Qt6Core.dll` 发生访问违规，但独立启动的 POS 继续运行。
- 架构层：新版 PySide6 客户端 / POS 启动 / 本地日志查看
- 创建的页面：`web/public/docs/2026-07-21-client-pos-start-qt-crash-guard.md`
- 更新的页面：无
- 创建的双向链接：0 对
- 变更传播链：`pos_init` 响应 -> 安全日志摘要；`_FileTailThread` -> 超长单行截断 -> `QTextEdit`；`PosController.start_pos` -> Worker 强引用 -> 成功或失败信号后释放。
- 总共涉及页面：1

## [2026-07-21] INGEST-CODE | 查看日志远程下载进度

- 触发：用户要求工单详情和日志拉取管理列表在查看日志需要后端下载时，显示禁用的圆形下载进度。
- 架构层：工单域 / 日志查看 / 日志拉取 / Web 控制台。
- 创建的页面：`web/public/docs/2026-07-21-ticket-log-view-download-progress.md`
- 更新的页面：`wiki/flows/ticket-log-record-isolated-view.md`
- 创建的双向链接：1 对（新增/修改）。
- 变更传播链：详情或管理列表查看日志 -> `/ticket/logs/prepare` -> `TicketLogPrepareProgressService` -> HTTP/FTP 分块下载回调 -> `/ticket/logs/prepare-progress` -> `useLogPrepareProgress` -> 当前行圆形进度条；管理页实时查看复用准备后的 source 源包。
- 总共涉及页面：2。

## [2026-07-17] INGEST-CODE | 工单编辑页 tagText 缺失修复

- 触发：用户点击工单列表的编辑按钮时，编辑弹窗打开阶段报 `Unhandled error during execution of native event handler`，根因是 `reset()` 里访问了未定义的 `tagText`。
- 架构层：Web 控制台 / 工单编辑弹窗 / 表单状态修复。
- 创建的页面：`web/public/docs/2026-07-17-ticket-edit-tagtext-missing-fix.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：编辑弹窗 `reset()` -> `tagText.value = ''` -> 补回 `const tagText = ref('')` -> 编辑按钮恢复正常打开。
- 关键结论：这是一个纯状态缺失问题，补回缺失响应式变量即可，不需要改编辑弹窗的提交或回填流程。

## [2026-07-17] INGEST-CODE | 工单列表更多菜单权限指令告警修复

- 触发：用户进入工单列表页时，控制台持续告警 `Runtime directive used on component with non-element root node`。
- 架构层：Web 控制台 / 工单列表 / 更多菜单权限判断。
- 创建的页面：`web/public/docs/2026-07-17-ticket-list-dropdown-directive-warning-fix.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：`el-dropdown-item` 上的 `v-hasPermi` -> 页面内 `canDeleteTicket` 布尔值 -> 删除项 `v-if` 控制显示 -> Vue 不再对非元素根组件执行运行时指令。
- 关键结论：这次修复只改权限判断挂载位置，不改删除权限语义和删除行为。

## [2026-07-17] INGEST-CODE | 工单列表操作列更多菜单收口

- 触发：用户要求工单列表操作列默认只显示详情、编辑、指派、流转和更多，前四个只显示图标，其他操作收进更多下拉菜单，且更多菜单需要图标和文案同时展示。
- 架构层：Web 控制台 / 工单列表操作列 / 更多动作下拉。
- 创建的页面：`web/public/docs/2026-07-17-ticket-list-more-actions-dropdown.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/public/docs/update_history.md`
- 变更传播链：操作列从平铺文本按钮改为图标按钮 + 更多下拉 -> 日志、跳转和删除动作进入更多菜单 -> 更多菜单复用既有日志查看、外链跳转和删除逻辑。
- 关键结论：这次调整只收口展示形态，不新增业务能力；详情、编辑、指派、流转仍保留原权限判断，更多菜单只是承载原本已有的补充动作。

## [2026-07-17] INGEST-CODE | 工单列表与详情默认折叠优化

- 触发：用户要求工单列表默认隐藏大部分筛选项，详情页顶部默认只显示前九项并把更多信息折叠到标题后的按钮里，同时协同 tab 有版本号时自动回填默认版本。
- 架构层：Web 控制台 / 工单列表筛选 / 工单详情展示 / 协同版本默认值。
- 创建的页面：`web/public/docs/2026-07-17-ticket-list-detail-collapse-and-collab-version-default.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/hooks/useTicketList.js`、`web/src/views/ticket/components/TicketDetailWithList.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailCollabTab.vue`、`web/public/docs/update_history.md`
- 变更传播链：列表页搜索区折叠状态下只保留核心筛选字段 -> 重置后提供展开/收起按钮切换更多筛选 -> 详情页标题行提供更多信息展开/收起按钮，默认只展示前九项和描述/翻译 -> 协同 tab 等待项目版本选项加载完成后回填工单版本或首个可用版本。
- 关键结论：这次调整只改变默认展示和回填时序，不清空任何被隐藏的筛选值；详情页隐藏区只是展示折叠，不影响 tabs、描述或翻译；协同版本默认值优先取工单版本，缺失时才用当前项目首个版本。

## [2026-07-17] INGEST-CODE | 工单发生版本权威字段与日志提取修复

- 触发：用户反馈编辑页保存发生版本后再次打开显示 `version`，要求统一版本字段语义，并避免日志下载后重复或错误提取版本号。
- 架构层：工单域 / 版本治理 / 日志拉取后处理 / 外部同步入库 / AI 仓库映射。
- 创建的页面：`web/public/docs/2026-07-17-ticket-version-authority-and-log-extract-fix.md`
- 更新的页面：`server/modules/ticket/util/ticket_common_util.py`、`server/modules/ticket/service/log_pull/ticket_log_post_process_service.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/service/sync/ticket_sync_payload_service.py`、`server/modules/ticket/service/sync/ticket_sync_automation_service.py`、`server/modules/ticket/service/ai/ticket_ai_analysis_service.py`、`server/modules/ticket/service/ai/ticket_light_ai_service.py`、`server/modules/ticket/service/core/ticket_processing_metric_service.py`、`server/modules/ticket/service/core/ticket_service.py`、`web/src/views/ticket/index.vue`、`server/tests/test_ticket_version_key_normalization.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 变更传播链：版本号归一化工具 -> 详情返回与统计字段解析过滤无效版本 -> 编辑页保存以当前发生版本覆盖旧值 -> 同步入库/自动化/轻量 AI 统一过滤 -> 日志下载后处理先检查 `affected_version` 再提取 -> 提取成功写入 `affected_version` 并保留 `extra_data.version_key` 兼容。
- 关键结论：`affected_version` 是 bug 首发/提单版本的权威字段；`versionKey` 和 `extra_data.version_key` 不删除，但只作为历史接口、旧数据和 AI 仓库映射兜底。日志中出现的字段名 `version` 不再被当作有效版本号。

## [2026-07-17] INGEST-CODE | 工单详情弹窗组件化

- 触发：用户要求按最终方案拆分工单详情组件，不保留 `ticketDetailContext` 过渡依赖，父页删除不再使用的详情状态和函数。
- 架构层：Web 控制台 / 工单详情组件
- 创建的页面：`web/public/docs/2026-07-17-ticket-detail-dialog-component.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/components/TicketDetailWithList.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailOverviewTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailCollabTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailHistoryTab.vue`、`web/src/views/ticket/logPull.shared.js`、`web/src/views/ticket/hooks/useLogViewer.js`、`entities/services/ticket-domain.md`、`entities/services/web-feature-domains.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/views/ticket/index.vue` 只保留 `ticketId/open` 入口 -> `web/src/views/ticket/components/TicketDetailWithList.vue` 自行拉取详情和管理 AI/日志/归因弹窗 -> 恢复描述/AI 翻译和详情 tabs -> tabs 拆分为概览、日志拉取、协同、评论、历史 5 个内部子组件 -> `web/src/views/ticket/logPull.shared.js` 下沉日志拉取表单默认值与清洗逻辑。
- 关键结论：详情弹窗对工单列表页的契约收敛为 `ticketId/open`，详情页主体、描述和 tabs 都由详情组件内部闭环，不再依赖父页 `ticketDetailContext`。拆出的 tab 子组件若使用局部组件，必须在子组件内自行注册，例如日志拉取 tab 的 `LogPullConfigFields` 和 `LogPullNotifyConfigFields`。
- 总共涉及页面：12

## [2026-07-17] INGEST-CODE | 工单详情 tab 自闭环收口

- 触发：用户要求已拆分的工单详情 tab 不再依赖详情页上下文，并删除列表页和详情页中无用数据。
- 架构层：Web 控制台 / 工单详情 tab 组件
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/components/TicketDetailWithList.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailOverviewTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailCollabTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue`、`web/src/views/ticket/components/detail-tabs/TicketDetailHistoryTab.vue`、`web/public/docs/2026-07-17-ticket-detail-dialog-component.md`、`web/public/docs/update_history.md`、`wiki/entities/services/web-feature-domains.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：详情父组件传参收敛为 tab `ticketId/active` -> 概览/日志拉取/协同/评论/历史 tab 内部自行拉取数据和维护表单/弹窗/样式 -> tab 变更后通过 `changed` 通知详情父组件刷新顶部详情和列表 -> 列表页删除旧详情同步函数和详情 tab 样式残留。
- 关键结论：tab 组件不是临时模板拆分，而是不接收父级上下文对象；为减少重复 `getTicket`，概览、日志拉取、协同支持 `ticketId/detail` 双入口，父详情已有详情时复用，未传详情时仍可围绕工单 ID 自行闭环。

## [2026-07-16] INGEST-CODE | 工单日志选区候选词与非侵入高亮

- 触发：用户要求工单详情页日志搜索结果详情中，选中文本同时作为高亮候选词并立即高亮，取消选中时对应高亮也取消，并评估 CSS Highlight API。
- 架构层：Web 前端 / 工单日志查看器 / 日志上下文高亮。
- 创建的页面：`web/public/docs/2026-07-16-ticket-log-selection-native-highlight.md`
- 更新的页面：`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/web-feature-domains.md`、`wiki/flows/ticket-log-record-isolated-view.md`
- 变更传播链：日志上下文浏览器选区 -> `captureLogViewerHighlight` 记录临时选区高亮词 -> `logViewerHighlightKeywords`/文本框候选词 -> 支持 CSS Highlight API 时注册 `Range` 到 `CSS.highlights`，否则回退 `<mark>` 片段渲染；`selectionchange` 折叠或移出上下文 -> `clearLogViewerSelectionHighlight` 移除本次临时高亮。
- 关键结论：非侵入高亮不改写日志文本 DOM，正常路径减少 Vue 节点拆分和选区干扰；不支持该 API 的浏览器仍按原方案只高亮当前上下文块。

## [2026-07-16] INGEST-CODE | 工单日志搜索耗时观测补充

- 触发：用户反馈工单详情日志搜索感觉较慢，要求准备接口记录压缩包位置和解压目录，搜索接口记录工具、参数、目录和耗时。
- 架构层：工单域 / 日志查看服务 / 日志搜索观测 / 日志拉取后处理。
- 创建的页面：`web/public/docs/2026-07-16-ticket-log-search-observability.md`、`web/public/docs/2026-07-16-ticket-log-post-download-processing.md`
- 更新的页面：`server/modules/ticket/service/log_pull/ticket_log_service.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/service/log_pull/ticket_log_post_process_service.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`server/modules/ticket/controller/ticket_log_pull_controller.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/src/views/ticket/syncAutomation/hooks/useSyncConfig.js`、`web/public/docs/update_history.md`
- 变更传播链：`/ticket/logs/prepare` -> `LogService.prepare` 记录 `archive_path/source_path/extract_path/elapsed_ms`；`/ticket/logs/search` -> `LogService.search_keywords/search` 记录 `tool/extract_dir/file/target_file_count/args/hit_count/elapsed_ms`；`all` 多关键字 -> `rg` 管道链流式过滤；`/ticket/log-pull/post-process-config` -> `ticket.logPull.storage.postDownload*` -> `TicketLogPostProcessService` -> 下载完成后按配置解压、版本提取、行索引。
- 关键结论：2026-07-15 的按文件 `rg` 会在文件数多时放大进程启动成本；当前改为 `maxSearchFileCount` 限制内一次性交给 `rg`，中文和 `all` 不再默认走 Python。日志下载完成后的版本提取和索引生成均建立在自动解压开关之上，关闭解压时不会执行。

## [2026-07-16] INGEST-CODE | 工单列表统计枚举筛选编码标签兼容

- 触发：用户反馈工单列表中能看到对应根因分类和解决方式，但按条件搜索查不到数据。
- 架构层：工单域 / 列表筛选 / AI 自动分类归一化
- 创建的页面：`web/public/docs/2026-07-16-ticket-list-stat-filter-code-label-fix.md`
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketLightAiService._normalize_structured_classification_result` -> `ticket.root_cause_type/solution_type` 新数据写编码；`TicketService._build_ticket_list_filter_query` -> `TicketDao.get_ticket_list` 根因分类和解决方式筛选同时匹配编码与历史中文标签。
- 总共涉及页面：3

## [2026-07-15] INGEST-CODE | 工单大数据量内存水位优化

- 触发：用户反馈部署后执行飞书主动拉取、日志拉取/查看和工单统计后内存水位持续升高，要求按有限改动改成分批、yield 和流式处理。
- 架构层：工单域 / 统计服务 / 日志拉取服务 / 飞书多维表格主动拉取。
- 创建的页面：`web/public/docs/2026-07-15-ticket-memory-watermark-optimization.md`
- 更新的页面：`server/modules/ticket/dao/ticket_processing_stats_dao.py`、`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`、`server/modules/ticket/service/sync/ticket_sync_notify_service.py`、`server/modules/ticket/service/sync/ticket_sync_config_service.py`、`server/modules/ticket/service/sync/ticket_bitable_pull_service.py`、`web/public/docs/update_history.md`
- 变更传播链：统计接口 -> 轻量字段行和单次遍历计算；飞书主动拉取 -> records/search 分页迭代 -> 主动拉取循环逐条处理；日志实时查看 -> 归档截取 `StringIO` 顺序写入 -> 直接返回文本。
- 关键结论：本次不改变接口响应契约；RSS 不立即回落仍可能来自 Python 内存池高水位，但大对象峰值和全量 ORM/飞书记录列表已收敛。

## [2026-07-15] INGEST-CODE | 工单日志查看与搜索资源保护

- 触发：用户要求优先解决日志拉取解压和搜索可能导致卡顿甚至重启的问题，并且不在页面额外展示文件数量。
- 架构层：工单域 / 日志拉取 / 日志搜索配置
- 创建的页面：`web/public/docs/2026-07-15-ticket-log-resource-guard.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`ticket.logPull.storage` 运行保护阈值 -> `TicketLogPullService.get_storage_config_dict` -> `LogService.prepare/search/errors` -> `/ticket/logs/prepare`、`/ticket/logs/search`、`/ticket/logs/errors`。
- 总共涉及页面：4

## [2026-07-15] INGEST-CODE | 工单日志搜索面板与多关键字高亮

- 触发：用户要求继续处理日志搜索面板布局、多关键字搜索、多高亮和日志拉取记录表格横向滚动问题。
- 架构层：工单域 / 日志搜索契约 / Web 控制台
- 创建的页面：`web/public/docs/2026-07-15-ticket-log-search-ui-multikeyword.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/services/web-feature-domains.md`、`entities/data-models/ticket-core-models.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketLogSearchRequestModel.keywords/searchMode` -> `LogService.search_keywords` -> `/ticket/logs/search` -> `useLogViewer` 多关键字表单和多高亮状态 -> `web/src/views/ticket/index.vue` 日志查看器布局与表格滚动；`web/src/views/ticket/logPullRecord/index.vue` 日志拉取记录横向滚动。
- 总共涉及页面：5

## [2026-07-15] INGEST-CODE | 工单日志搜索文本框化与详情区配置

- 触发：用户要求工单详情页日志搜索关键字和高亮文本输入不要使用下拉列表，改为文本框；多个文本用英文逗号或换行分隔；高亮词输入和上下文数量配置移动到日志详情显示区域顶部；顶部高亮摘要过长时省略。
- 架构层：Web 控制台 / 工单日志查看器
- 创建的页面：`web/public/docs/2026-07-15-ticket-log-search-text-input-layout.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`entities/services/web-feature-domains.md`
- 创建的双向链接：0 对
- 变更传播链：日志搜索文本框输入 -> `normalizeLogViewerKeywords` 归一化 -> `/ticket/logs/search` 多关键字契约；详情区高亮文本框 -> `logViewerHighlightKeywords` -> 上下文行高亮渲染。
- 总共涉及页面：5

## [2026-07-15] INGEST-CODE | 工单日志内容流式读取与统计回收

- 触发：用户反馈飞书主动拉取、日志拉取/查看和工单统计后进程内存水位持续升高，要求按有限改动把大数据量链路改为分批、yield 和流式处理，并尽量主动释放内存。
- 架构层：工单域 / 日志拉取 / 统计服务 / Web 控制台
- 创建的页面：无
- 更新的页面：`web/public/docs/2026-07-15-ticket-memory-watermark-optimization.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketLogPullService.iter_log_pull_content_stream` -> `/ticket/log-pulls/{record_id}/content/stream` -> `streamTicketLogPullContent` -> `web/src/views/ticket/logPullRecord/index.vue` 边接收边显示；`TicketProcessingStatsService` overview/trend 计算结束后删除临时对象并触发 GC。
- 总共涉及页面：2

## [2026-07-12] INGEST-CODE | 相似工单系统详情纯净页面

- 触发：用户要求相似工单跳转本地服务详情页后不显示左侧菜单和顶部多余内容，并保留工单描述收起能力。
- 架构层：Web 壳层 / 工单独立详情页
- 创建的页面：无
- 更新的页面：`entities/components/web-shell.md`、`entities/services/ticket-domain.md`、`web/public/docs/2026-07-11-ticket-statistics-similarity-phase1-2.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/router/index.js` 顶层 `TicketDetail` 路由 -> `web/src/views/ticket/detail/index.vue` 纯页面容器 -> `TicketDetailView.vue` 描述/翻译展开状态。
- 总共涉及页面：4

## [2026-07-11] INGEST-CODE | 工单业务周周期快照与精确统计

- 触发：用户要求实现业务周快照新表和快照业务周精确统计。
- 架构层：工单域 / 统计服务 / 数据模型 / 定时任务 / Web 统计页。
- 创建的页面：`server/modules/ticket/dao/ticket_statistics_period_snapshot_dao.py`、`server/sql/20260711_ticket_statistics_period_snapshot.sql`、`web/public/docs/2026-07-11-ticket-business-week-period-snapshot.md`
- 更新的页面：`server/modules/ticket/entity/do/ticket_do.py`、`server/modules/ticket/service/stats/ticket_statistics_snapshot_service.py`、`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`server/modules/ticket/util/ticket_statistics_time_util.py`、`server/module_task/scheduler_maintenance.py`、`server/tests/test_ticket_processing_metrics.py`、`web/src/views/ticket/statistics/index.vue`、`web/public/docs/2026-07-10-ticket-statistics-usage-guide.md`、`web/public/docs/2026-07-11-ticket-statistics-similarity-phase1-2.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 变更传播链：`ticket_statistics_period_snapshot` -> `TicketStatisticsPeriodSnapshotDao` -> `TicketStatisticsSnapshotService.build_business_week_snapshot` -> `ticket_business_week_statistics_snapshot` -> `TicketProcessingStatsService.get_business_week_snapshot_statistics/get_business_week_snapshot_trend` -> 统计页快照业务周读取精确周期快照。
- 关键结论：自然日、自然周和自然月快照继续读取 `ticket_statistics_daily`；快照口径业务周读取周期表，不再返回 `snapshot_business_week_not_supported`。

## [2026-07-11] INGEST-CODE | 工单统计默认时间、业务周趋势与相似查询缓存化

- 触发：用户要求按既定计划实现工单统计与相似工单第一、二阶段，并同步文档和 wiki。
- 架构层：工单域 / 统计服务 / 相似度服务 / 独立详情页
- 创建的页面：`web/public/docs/2026-07-11-ticket-statistics-similarity-phase1-2.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`flows/ticket-automation-flow.md`、`web/public/docs/2026-07-10-ticket-statistics-usage-guide.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`ticket_statistics_time_util.py` -> `/ticket/statistics/time-config` -> 统计页默认范围；`TicketProcessingStatsService/TicketDao.get_statistics_trend` -> 业务周分桶；`TicketEmbeddingService.get_ticket_embedding_context/vectorize_ticket/search_tickets_by_vector` -> `TicketSimilarityQueryService.search_similar_tickets_by_ticket` -> `TicketService.get_messages_services` -> 详情相似推荐优先复用缓存向量，缺失或过期时刷新向量；`TicketDetailView.vue` -> `ticket/detail/index.vue` -> 独立详情路由不加载列表。
- 总共涉及页面：5

## [2026-07-11] INGEST-CODE | 工单版本治理批量维护与版本统计

- 触发：用户要求按计划继续处理剩余项，当前剩余为版本批量维护和版本统计。
- 架构层：工单域 / 版本治理 / 实时统计聚合
- 创建的页面：`web/public/docs/2026-07-11-ticket-version-governance.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`web/public/docs/2026-07-10-ticket-statistics-usage-guide.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketReleaseBatchUpdateModel/TicketVersionStatisticsQueryModel` -> `TicketReleaseService` -> `ticket_release_controller.py` -> `/ticket/release/batch` 与 `/ticket/release/statistics` -> 工单列表页版本批量维护和版本统计弹窗。
- 总共涉及页面：5

## [2026-07-10] INGEST-CODE | 工单统计第三阶段维度快照补齐

- 触发：用户要求继续实现方案第三阶段未实现部分，并按项目、模块、问题类型分维度冻结快照。
- 架构层：工单域 / 统计服务 / 数据模型 / Web 统计页。
- 创建的页面：`server/sql/20260710_ticket_statistics_dimensional_snapshot.sql`
- 更新的页面：`server/modules/ticket/entity/do/ticket_do.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_statistics_daily_dao.py`、`server/modules/ticket/dao/ticket_processing_stats_dao.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/service/stats/ticket_statistics_snapshot_service.py`、`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`web/src/views/ticket/statistics/index.vue`、`web/public/docs/2026-07-10-ticket-statistics-snapshot-phase3.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 变更传播链：`ticket_statistics_daily.snapshot_scope` 与维度字段 -> 每日快照任务生成全局行和叶子维度行 -> 快照统计服务按筛选聚合叶子行 -> 统计页新增工单类型筛选并修正快照提示。
- 关键结论：本次默认“问题类型”为 `issue_type_id/issue_type_name`；`problem_pattern_code` 细分问题暂不冻结，仍只参与实时口径筛选。

## [2026-07-10] INGEST-CODE | 工单统计第三阶段快照口径落地

- 触发：用户要求继续根据方案文档实现第三阶段，补齐统计快照和周报稳定口径。
- 架构层：工单域 / 统计服务 / 定时任务 / Web 统计页。
- 创建的页面：`web/public/docs/2026-07-10-ticket-statistics-snapshot-phase3.md`
- 更新的页面：`server/modules/ticket/entity/do/ticket_do.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_statistics_daily_dao.py`、`server/modules/ticket/service/stats/ticket_statistics_snapshot_service.py`、`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`server/module_task/scheduler_maintenance.py`、`server/modules/ticket/service/sync/ticket_sync_config_service.py`、`server/modules/ticket/service/sync/ticket_sync_notification_job_service.py`、`web/src/views/ticket/statistics/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：`ticket_statistics_daily` 扩表 -> 每日快照任务 -> `TicketStatisticsSnapshotService` 冻结自然日统计 -> `TicketProcessingStatsService` 按 `statisticsMode` 切换实时/快照 -> 统计页口径切换 -> 汇总通知默认快照。
- 关键结论：当前快照先按自然日整体冻结，不做项目/模块维度拆分；快照模式下统计页提示筛选维度暂不参与快照聚合，避免误读。

## [2026-07-10] INGEST-CODE | 工单第二阶段 Issue 前端入口补齐

- 触发：用户要求继续实现第二阶段未完成部分，补齐工单真实问题实例归因层的可用入口。
- 架构层：工单域 / Web 控制台 / 问题实例归因页面入口。
- 创建的页面：`web/public/docs/2026-07-10-ticket-issue-ui-entry-completion.md`
- 更新的页面：`web/src/views/ticket/issue/index.vue`、`web/src/views/ticket/index.vue`、`web/src/router/index.js`、`web/public/docs/update_history.md`
- 变更传播链：`ticket_issue` / `ticket_relation` 后端能力 -> 独立 Issue 管理页 -> 工单列表入口 -> 工单详情内嵌归因入口保持不变。
- 关键结论：第二阶段后端能力已经具备，这次补齐的是“独立管理视图 + 统一跳转入口”，不新增 Issue 统计看板。

## [2026-07-08] INGEST-CODE | 工单统计汇总块同名行合并修复

- 触发：用户反馈工单统计汇总块中“解决方式”“关闭结果”“细分问题”存在重复展示行，例如两个“未填写”和两个“POS客户端支付”。
- 架构层：Web 工单统计页 / 汇总统计块展示规则。
- 创建的页面：`web/public/docs/2026-07-08-ticket-statistics-summary-row-dedup.md`
- 更新的页面：`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/tests/test_ticket_processing_metrics.py`、`web/src/views/ticket/statistics/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`overview[*Counts]` 原始统计数组 -> 后端按空值归一和稳定 code 合并 -> 前端统计块 `block.format(row)` 生成最终展示标签 -> 前端按展示标签兜底合并 `count` -> 表格只显示一行。
- 关键结论：重复行来自同一业务含义在历史数据中以空值、占位值或 code/name 混用保存；统计口径应以后端稳定 key 汇总为主，前端合并只作为展示兜底。

## [2026-07-08] INGEST-CODE | 工单统计嵌套字段小驼峰转换修复

- 触发：用户反馈认证检查工单统计中所有趋势数据为 0，工单类型、是否真实问题、根因分类都显示未填写，但实际数据有不同值。
- 架构层：工单域 / 统计响应契约 / Web 统计页字段读取。
- 更新的页面：`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/tests/test_ticket_processing_metrics.py`、`web/public/docs/2026-07-08-ticket-submit-processed-stats-implementation.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`TicketDao.get_ticket_statistics/get_statistics_trend` 返回 snake_case 嵌套字段 -> `TicketProcessingStatsService` 递归小驼峰转换 -> 前端统计页读取 `newCount/problemCount/moduleCounts/issueTypeName/isProblem/rootCauseType`。
- 关键结论：根因不是统计 SQL 聚合为 0，而是新统计服务只转换了响应最外层字段，嵌套数组字段仍是下划线命名，前端按小驼峰读取时全部落入 0 或“未填写”兜底。

## [2026-07-08] INGEST-CODE | 工单问题实例归因层第二阶段落地

- 触发：用户要求按第二阶段计划实现真实问题实例归因层，并提供前端人工确认入口。
- 架构层：工单域 / 工单核心数据模型 / Web 控制台 / 问题实例归因。
- 创建的页面：`web/public/docs/2026-07-08-ticket-issue-attribution-implementation.md`
- 更新的页面：`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 变更传播链：`ticket_issue` / `ticket.issue_id` / `ticket_relation` -> `TicketIssueDao` -> `TicketIssueService` / `TicketRelationService` -> `ticket_issue_controller` API -> 工单详情相似工单人工确认入口和列表 Issue 列。
- 关键结论：`ticket.issue_id` 是主归因，`ticket_relation` 只保存补充关系；相似工单不会自动强绑定，只在用户点击“归入同一问题”后确认。

## [2026-07-08] INGEST-CODE | 工单提交时间、处理结论和版本治理第一阶段落地

- 触发：用户要求按方案文件实现第一阶段内容，并强调项目分层、不要揉大文件。
- 架构层：工单域 / 工单核心数据模型 / 处理统计 / 外部同步 / Web 控制台。
- 创建的页面：`web/public/docs/2026-07-08-ticket-submit-processed-stats-implementation.md`
- 更新的页面：`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 变更传播链：`Ticket` 主表字段 -> `TicketProcessingMetricService` 写入提交/处理/发布验证时间 -> 手动创建/编辑、状态流转、事件、RCA、Excel 导入、外部同步 payload -> `TicketProcessingStatsService` 统计处理率和存量 -> 工单列表与统计页展示。
- 关键结论：`first_response_at` 继续只表示首次响应/接手，`processed_at` 才表示首次形成有效排查结论；`resolved_at` 保留终态处置完成口径；Issue 归因层仍是第二阶段。
- 2026-07-08 补充：统计页必须保留旧的整体趋势、问题性质趋势、Top模块趋势和Top细分问题趋势；处理率与未处理存量只作为新增独立趋势图，趋势明细也同时保留旧列和新增处理列。历史用户显示配置缺少 `processingTrend` 时，前端按配置版本自动补齐一次，保存后尊重用户手动勾选结果。

## [2026-07-08] INGEST-CODE | 工单统计趋势合并归零修复

- 触发：用户反馈昨晚修改后工单统计中趋势曲线和趋势明细数据都变成 0，而昨天正常。
- 架构层：工单域 / 统计趋势 / 处理口径合并
- 更新的页面：`server/modules/ticket/service/stats/ticket_processing_stats_service.py`、`server/tests/test_ticket_processing_metrics.py`、`web/public/docs/2026-07-08-ticket-submit-processed-stats-implementation.md`、`web/public/docs/update_history.md`
- 变更传播链：`TicketDao.get_statistics_trend` 原趋势字段 + `TicketProcessingStatsService.build_trend_metrics` 新处理字段 -> `merge_trend_series` 白名单合并 -> 趋势曲线和趋势明细继续保留旧字段真实数据。
- 关键结论：处理趋势桶也包含 `newCount/closedCount/resolvedCount/openBacklog/netIncrease` 等同名字段，不能整行覆盖原趋势桶；只允许覆盖新增处理字段。

## [2026-07-08] INGEST-CODE | 工单 Issue 归因迁移脚本 OceanBase 兼容修正

- 触发：用户反馈执行 `server/sql/20260708_ticket_issue_relation_tables.sql` 时 OceanBase 报 `(1149) SQL syntax`，并连带出现 `(1243) Unknown prepared statement handle`。
- 架构层：工单域 / 数据库迁移 / Issue 归因层
- 更新的页面：`server/sql/20260708_ticket_issue_relation_tables.sql`、`web/public/docs/2026-07-08-ticket-issue-attribution-implementation.md`、`web/public/docs/update_history.md`
- 变更传播链：迁移脚本 `PREPARE/EXECUTE` 动态 DDL -> OceanBase 一次性直写 DDL -> 已部分执行场景通过 `information_schema` 检查后跳过重复字段或索引。

## [2026-07-07] QUERY | 工单处理口径、统计与相似问题治理方案

- 触发：用户要求结合当前项目情况，分析 `D:\xj\Documents\工单状态和统计相关.txt` 中需求和实现建议，并整理完整方案供后续实现。
- 检索路径：`wiki/purpose.md`、`wiki/index.md`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`、`wiki/entities/enums/ticket-enums.md`、`wiki/flows/ticket-workflow-routing.md`、需求原文、`server/modules/ticket/entity/do/ticket_do.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_dao.py`、`web/src/views/ticket/statistics/index.vue`。
- 创建的页面：`web/public/docs/2026-07-07-ticket-status-statistics-and-issue-plan.md`
- 更新的页面：`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`
- 关键结论：不新增“已处理”主流程状态；计划以 `processed_at` 承接首次形成排查结论时间；版本治理字段从 `extra_data.version_key` 中拆出；相似/重复工单后续以 `ticket_issue + ticket.issue_id` 承接真实问题归因，`ticket_relation` 只做补充关系。
- 2026-07-08 讨论后修订：第一阶段新增 `submit_time` 作为统计主时间；`first_response_at` 保留首次响应/接手语义，不替代 `processed_at`；`resolved_at` 保留终态写入逻辑并定义为“工单处置完成时间”；Issue 归因层降为第二阶段增强，现有根因/根因分类/细分问题字段继续承担分类统计。

## [2026-07-07] INGEST-CODE | 工单 AI hybrid 日志模式强制检索原始目录

- 触发：用户反馈选择“摘要 + 完整目录”后 Agent 仍主要读取摘要，遗漏完整日志目录中的异常，怀疑与 Provider 生效和上下文长度限制有关。
- 架构层：工单域 / AI 分析 / Agent 日志目录读取 / Provider 执行上下文
- 创建的页面：`web/public/docs/2026-07-07-ticket-ai-hybrid-log-source-search.md`
- 更新的页面：`server/modules/ticket/service/ai/ticket_ai_analysis_service.py`、`client_new/services/ticket_ai_analysis_service.py`、`server/tests/test_ticket_ai_analysis_prompt.py`、`web/public/docs/update_history.md`
- 变更传播链：前端 `logAnalysisMode=hybrid` -> 服务端任务上下文 `logAnalysisMode` -> Agent 工作区 `logs_ai_digest.txt/source_logs_manifest.json/source_logs/` -> prompt 要求摘要仅作索引并必须 `rg` 检索原始目录。
- 关键结论：Provider 生效会影响实际模型和上游上下文窗口，但项目代码没有 200K 的 AI 日志目录限制；当前日志正文快照上限是 800000 字符，摘要上限是 300000 字符，`source_logs/` 原始目录仍应解压保留。hybrid 漏日志的直接风险来自指令允许模型停在摘要层，已改为必须检索原始目录。

## [2026-07-06] INGEST-CODE | 相似工单主动拉取场景与 Embedding 自定义参数

- 触发：用户反馈关闭自动刷新场景开关后，飞书多维表格主动拉取仍会向量化；同时部分 Embedding 模型不支持默认 `dimensions` 参数。
- 架构层：工单域 / 相似工单 / 自动向量刷新 / Embedding 请求参数
- 更新的页面：`server/modules/ticket/service/ai/ticket_embedding_service.py`、`server/modules/ticket/service/sync/ticket_bitable_pull_service.py`、`server/modules/ticket/service/sync/ticket_sync_post_process_service.py`、`server/tests/test_ticket_embedding_service.py`、`web/src/views/ticket/similarityConfig/index.vue`、`web/public/docs/2026-07-06-ticket-similarity-bitable-pull-embedding-params.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：相似工单配置 `sceneTriggers.bitablePull` -> 主动拉取 `sync_scene=bitable_pull` -> 延后后处理映射 `bitablePull` -> `vectorize_ticket_for_scene` 独立判断；旧配置缺少 `bitablePull` 时继承 `externalSync`；Embedding 配置 `requestParams` -> `_embed_text_openai_compatible` 合并请求体 -> `embedding.dimension` 只校验返回维度。
- 关键结论：`enabled` 是相似检索总开关，不是某个入库入口开关；多维主动拉取入库现在有独立自动向量化开关。外部 Embedding 默认不再传 `dimensions`，需要时在自定义 JSON 中显式添加。

## [2026-07-06] INGEST-CODE | 工单同步项目映射拆分前逻辑对齐

- 触发：用户要求对照备份分支 `master_params_ticket_back` 梳理入库项目映射逻辑，实际行为必须和拆分前提交 `a69c82a259f3105c90526c097255c8e1cdcbf47a` 一致。
- 架构层：工单域 / 外部同步入库 / 同步字段映射
- 创建的页面：`web/public/docs/2026-07-06-ticket-sync-project-mapping-backup-parity.md`
- 更新的页面：`server/modules/ticket/service/sync/ticket_sync_field_mapping_service.py`、`server/modules/ticket/service/sync/ticket_sync_automation_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`、`web/public/docs/update_history.md`
- 变更传播链：`TicketSyncAutomationService.detect_fields` -> `ticketVender/ticketModle` 映射优先 -> `projectCode/moduleCode` 业务码兜底 -> `TicketSyncPayloadService.build_upsert_payload` -> 工单 `project_id/module_id` 入库。

## [2026-07-05] INGEST-CODE | 相似工单严格 Provider 与 Collection 维度预览

- 触发：用户要求重新处理向量化和相似查询逻辑，不要兜底；配置 hash 就用 hash，配置 embedding 就只用 embedding，配置 qdrant 就只用 qdrant；配置页需要显示 Qdrant collection 列表和维度。
- 架构层：工单域 / 相似工单 / 严格 Provider / Qdrant 配置页
- 更新的页面：`server/modules/ticket/service/ai/ticket_embedding_service.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`server/tests/test_ticket_embedding_service.py`、`web/src/api/ticket/ticket.js`、`web/src/api/ticket/config.js`、`web/src/views/ticket/similarityConfig/index.vue`、`web/public/docs/2026-06-17-ticket-similarity-qdrant-provider.md`、`web/public/docs/2026-07-05-ticket-qdrant-rebuild-400-diagnosis.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-automation-flow.md`
- 变更传播链：相似工单配置页 Provider -> `TicketEmbeddingService._normalize_provider` -> `vectorize_ticket/search_tickets` -> `local_hash` 只生成/查询数据库 `embedding_record` 本地 hash，`embedding` 只调用外部 Embedding 并查询数据库向量，`qdrant` 只调用外部 Embedding 和 Qdrant；失败不再回退。配置页刷新 collection -> `POST /ticket/similarity/qdrant/collections` -> `list_qdrant_collections` -> Qdrant `/collections` 与 `/collections/{name}` -> 返回维度并和配置维度比较。
- 关键结论：不使用 Qdrant 时，向量数据存储在数据库 `embedding_record.embedding` JSON 字段，不是本地文件。Qdrant collection 维度与配置维度不一致时页面会提示并阻止保存。
- 2026-07-05 补充：配置页改为按检索 Provider 联动展示，`local_hash` 隐藏外部接口和 Qdrant 配置，`embedding` 只显示外部 Embedding 配置，`qdrant` 才显示 Qdrant 配置；隐藏字段保留原值，手动重建 Provider 下拉只允许跟随配置或当前 Provider。

## [2026-07-05] INGEST-CODE | 工单向量重建幂等与强制重建

- 触发：用户询问本地 hash 是否适合写入 Qdrant、与真实 Embedding 相似度差异、搜索是否一定使用 Qdrant，并要求手动重建、入库和更新时已生成过的 Embedding 不要重复调用外部接口。
- 架构层：工单域 / 相似工单 / Embedding 幂等 / Qdrant 同步
- 更新的页面：`server/modules/ticket/service/ai/ticket_embedding_service.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`web/src/views/ticket/similarityConfig/index.vue`、`server/tests/test_ticket_embedding_service.py`、`web/public/docs/2026-06-17-ticket-similarity-qdrant-provider.md`、`web/public/docs/2026-07-05-ticket-qdrant-rebuild-400-diagnosis.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-automation-flow.md`
- 变更传播链：相似工单配置页“强制重建” -> `TicketEmbeddingRebuildRequestModel.force_rebuild` -> `TicketEmbeddingService.rebuild_ticket_embeddings(force_rebuild)` -> `vectorize_ticket` -> `TicketDao.get_embedding_record` -> 比较模型、版本、配置维度、向量长度和包含 `fields + text` 的 `content_hash` -> 命中时跳过外部 Embedding；若本次要求同步 Qdrant，则复用本地向量写入 Qdrant。
- 关键结论：当前严格 Provider 模式下本地 hash 不写 Qdrant；`local_hash` 只用数据库 `embedding_record`，`embedding` 只用外部 Embedding + 数据库 `embedding_record`，`qdrant` 只用外部 Embedding + Qdrant，失败不回退其他 Provider。手动重建默认幂等跳过，`forceRebuild=true` 才强制重新消耗外部 token。

## [2026-07-05] INGEST-CODE | 工单向量重建 Qdrant 400 诊断增强

- 触发：用户反馈手动重建工单 `INC00001699695` 时 Qdrant `/collections/ticket_similarity/points` 返回 400，日志只显示 `400 Client Error`，无法判断根因。
- 架构层：工单域 / 相似工单 / Qdrant Provider / 后端诊断
- 创建的页面：`web/public/docs/2026-07-05-ticket-qdrant-rebuild-400-diagnosis.md`
- 更新的页面：`server/modules/ticket/service/ai/ticket_embedding_service.py`、`server/tests/test_ticket_embedding_service.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-automation-flow.md`
- 变更传播链：`TicketEmbeddingService.rebuild_ticket_embeddings` -> 批次日志/熔断状态 -> `vectorize_ticket` -> 判断是否同步 Qdrant -> `embed_text(allow_local_fallback=False)` -> `_embed_text_openai_compatible(dimensions=配置维度)` -> `_upsert_qdrant_ticket` -> `_ensure_qdrant_collection(expected_dimension, allow_recreate=True)`；配置允许覆盖时删除并重建 collection；Qdrant 4xx/5xx -> `_raise_for_qdrant_status` -> 异常信息保留响应体。
- 关键结论：既有 `ticket_similarity` collection 维度与当前 Embedding 实际返回维度不一致会导致 400；外部 Embedding 521 时不允许回退 hash 写 Qdrant，否则会在 2560 和 1024 等维度之间反复删建。重建是一条工单一次 Embedding 请求，批量只是在服务端循环；外部异常会熔断后续请求并返回 `abortReason/skipped`。若确认旧 Qdrant 向量可丢弃，可开启 `recreateCollectionOnDimensionMismatch` 后全量重建。

## [2026-07-05] INGEST-CODE | 相似工单手动重建改用 ticketNo

- 触发：用户要求相似工单配置中的手动重建功能使用工单 `ticketNo`，并询问本地 hash 与 Embedding 的差异。
- 架构层：工单域 / 相似工单 / Web 配置页 / API 契约
- 创建的页面：`web/public/docs/2026-07-05-ticket-similarity-rebuild-ticket-no.md`
- 更新的页面：`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/service/ai/ticket_embedding_service.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`web/src/views/ticket/similarityConfig/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-automation-flow.md`
- 变更传播链：相似工单配置页手动输入 `ticketNosText` -> `POST /ticket/similarity/rebuild.ticketNos` -> `TicketEmbeddingService.resolve_ticket_ids_for_rebuild` -> `TicketDao.list_tickets_by_nos` -> 现有向量重建流程按系统 `ticket_id` 执行。
- 关键结论：页面不再要求用户输入内部 `ticketId`；后端保留 `ticketIds` 兼容但优先按 `ticketNos` 解析。指定工单号全部不存在时返回 0 条，不误触发全量重建。本地 hash 适合兜底和开发，真实 Embedding + Qdrant 的语义召回能力明显更强但有服务稳定性和配置成本。

## [2026-07-04] INGEST-CODE | 工单日志查看器文件范围搜索与高亮

- 触发：用户要求日志查看页换行开关放到日志详细信息块标题上，日志搜索支持先全局再按文件搜索，并评估选中文案相同内容高亮是否可实现。
- 架构层：工单域 / 日志查看 / Web 控制台
- 创建的页面：`web/public/docs/2026-07-04-ticket-log-viewer-file-scope-highlight.md`
- 更新的页面：`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`server/modules/ticket/controller/ticket_log_pull_controller.py`、`server/modules/ticket/service/log_pull/ticket_log_service.py`、`server/tests/test_ticket_log_service.py`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`、`wiki/flows/ticket-log-record-isolated-view.md`、`wiki/entities/services/web-feature-domains.md`
- 变更传播链：前端全局关键字搜索结果 `file` -> 文件范围下拉/在此文件搜索 -> `/ticket/logs/search.file` -> `LogService.search` 限定单文件扫描；日志详细信息块选中文案 -> `logViewerHighlightText` -> 当前上下文行片段高亮并在翻页后复用。
- 关键结论：按文件搜索复用原搜索接口和日志相对路径校验；高亮只处理当前上下文块，不扫描整份日志，默认性能风险可控。打开查看器时必须先重置旧状态再写入当前记录，避免 `recordId` 被清空后搜索回落到工单级目录。

## [2026-07-04] INGEST-CODE | 工单日志链接与 AI 前端偏好

- 触发：用户反馈工单日志拉取列表缺少时间/路径参数，归档地址和压缩包需要像外部链接一样左键打开、右键复制；发起 AI 分析和协同/AI 的 Agent、Provider、追加提示词默认选择和手动记忆失效。
- 架构层：Web 前端 / 工单详情 / 日志拉取管理 / AI 表单偏好
- 创建的页面：`web/public/docs/2026-07-04-ticket-log-link-and-ai-preference.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/logPullRecord/index.vue`、`web/src/views/ticket/logPull.shared.js`、`web/src/views/ticket/hooks/useLogViewer.js`、`web/src/views/ticket/hooks/useTicketAiPreference.js`、`web/public/docs/update_history.md`、`wiki/entities/services/web-feature-domains.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：日志拉取记录行数据 `commandDataType/modifyTime/path/storagePath/commandResultUrl` -> 共享链接解析与参数格式化工具 -> 工单详情页日志拉取列表和独立日志拉取管理页统一展示；AI 表单配置、最近任务和用户手动选择 -> `useTicketAiPreference` -> 发起 AI 分析弹窗与协同/AI 消息表单默认值。
- 关键结论：日志拉取列表现在可直接看出本次拉取用的是时间还是路径，归档/原始包链接左键执行原下载策略、右键复制目标链接；AI 表单默认值优先使用用户手动记忆，其次才使用工单配置和最近任务。

## [2026-07-04] INGEST-CODE | 清理 TicketSyncService 已迁移常量副本

- 触发：用户要求清理 `TicketSyncService` 未使用常量。
- 架构层：工单域 / 同步服务 / 常量归属 / 主编排瘦身
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/sync/ticket_sync_service.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`TicketSyncService` 中配置默认值、外部字段模型、统计枚举、Celery 分发模式、消费者交付、群推送锁和 AI 任务状态常量副本 -> 对应子服务 `TicketSyncConfigService`、`TicketSyncPayloadService`、`TicketSyncPostProcessService`、`TicketSyncGroupPushService`、`TicketSyncDeliveryService` 已维护权威常量 -> 主同步服务仅保留当前入库延后发布需要的 `PUBLISH_STATUS_PROCESSING_AI`。
- 关键结论：`TicketSyncService` 不再携带已迁移职责的默认配置和状态常量副本；后续新增常量应放入对应职责子服务，不应为了调用方便复制到主编排服务。

## [2026-07-04] INGEST-CODE | 拆分 TicketSyncService 外部请求归一化边界

- 触发：用户要求继续拆分；批量重归类已迁移后，本次继续迁移剩余的外部请求归一化边界。
- 架构层：工单域 / 外部同步接口 / 请求体读取 / 字段归一化 / 同步入库前置契约
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/sync/ticket_external_sync_request_service.py`、`server/modules/ticket/service/sync/ticket_sync_service.py`、`server/modules/ticket/controller/ticket_sync_controller.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`TicketSyncService.load_external_sync_payload/normalize_external_sync_payload` -> `TicketExternalSyncRequestService.load_external_sync_payload/normalize_external_sync_payload` -> `/ticket/sync/external` 控制器直接调用新服务并继续使用 `TicketExternalSyncUpsertModel` 校验。
- 关键结论：JSON/表单请求读取、外部字段必填校验、人员字段拆分、`extraData.external_field_mapping` 和 `raw_payload` 构造不再属于 `TicketSyncService`；后续调整外部请求契约应优先修改 `TicketExternalSyncRequestService`。

## [2026-07-04] INGEST-CODE | 拆分 TicketSyncService 批量重归类边界

- 触发：用户建议继续拆批量重归类或外部请求归一化，并优先选择不影响入库事务主路径的部分；本次选择手动批量重归类边界。
- 架构层：工单域 / 同步服务 / 批量重归类 / 未归类统计 / 手动管理接口
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/sync/ticket_batch_reclassification_service.py`、`server/modules/ticket/service/sync/ticket_sync_service.py`、`server/modules/ticket/controller/ticket_sync_controller.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`TicketSyncService._run_auto_ticket_category_classification/batch_reclassify_ticket_categories_services/get_uncategorized_ticket_statistics_services` -> `TicketBatchReclassificationService.run_auto_ticket_category_classification/batch_reclassify_ticket_categories_services/get_uncategorized_ticket_statistics_services` -> `/ticket/sync/auto-category/reclassify` 与 `/ticket/sync/auto-category/stats` 控制器直接调用新服务。
- 关键结论：批量重归类、正则批量分类和未归类统计不再属于外部同步入库主服务；后续手动重归类规则应优先修改 `TicketBatchReclassificationService`，外部入库主路径仍留在 `TicketSyncService`。

## [2026-07-04] INGEST-CODE | 拆分 TicketSyncService 同步交付边界

- 触发：用户要求继续拆分工单同步服务，当前优先迁移边界清晰的 pending/ack 交付状态能力。
- 架构层：工单域 / 外部同步 / 内网 pending 拉取 / 同步 ack 回执 / 同步元数据摘要
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/sync/ticket_sync_delivery_service.py`、`server/modules/ticket/service/sync/ticket_sync_service.py`、`server/modules/ticket/controller/ticket_sync_controller.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`TicketSyncService.extract_sync_summary/_update_consumer_state/pull_pending_tickets/ack_sync_delivery` -> `TicketSyncDeliveryService.extract_sync_summary/update_consumer_state/pull_pending_tickets/ack_sync_delivery` -> `/ticket/sync/pending` 与 `/ticket/sync/ack` 控制器直接调用新服务；主同步入库链路仅通过新服务读取 `syncSummary`。
- 关键结论：消费者交付状态、`delivered_revision` 推进、pending 租约和 `syncSummary` 构造不再属于 `TicketSyncService`；后续修改内网同步交付规则应优先改 `TicketSyncDeliveryService`。

## [2026-07-04] INGEST-CODE | 工单服务按依赖关系组织为子包

- 触发：用户要求将已经拆出的工单服务按照依赖关系组织成独立模块或子包，不要全部放在同一个 service 包中，后续再继续细拆。
- 架构层：工单域 / 服务包结构 / 同步服务 / AI 服务 / 日志拉取 / 协作 / 通知 / 统计
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/sync/*`、`server/modules/ticket/service/ai/*`、`server/modules/ticket/service/log_pull/*`、`server/modules/ticket/service/core/*`、`server/modules/ticket/service/collaboration/*`、`server/modules/ticket/service/notification/*`、`server/modules/ticket/service/stats/*`、`server/modules/ticket/controller/*`、`server/module_task/celery_tasks.py`、`server/module_task/scheduler_maintenance.py`、`server/server.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`server/tests/test_ticket_topic_stats_service.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：旧 `modules.ticket.service.ticket_*` 顶层服务文件 -> 按职责移动到 `service/sync`、`service/ai`、`service/log_pull`、`service/core`、`service/collaboration`、`service/notification`、`service/stats` -> 控制器、定时任务、应用启动、测试和运行时 `patch()` 字符串同步改为新路径 -> 删除旧顶层服务入口且不保留 re-export shim。
- 关键结论：本次只做包结构收敛，不继续扩大业务拆分；工单同步主服务仍在 `service/sync` 内，后续可继续拆分该子包内部职责。新增调用方必须直接引用新子包路径，禁止恢复 `modules.ticket.service.ticket_*` 旧入口。

## [2026-07-04] INGEST-CODE | 拆分 TicketSyncService 延后后处理与同步自动化

- 触发：用户确认继续拆分，要求继续处理 `TicketSyncService` 的延后后处理边界。
- 架构层：工单域 / 外部同步入库 / 延后后处理 / 字段识别 / 同步自动化 / Celery 后台任务
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/ticket_sync_post_process_service.py`、`server/modules/ticket/service/ticket_sync_automation_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/controller/ticket_sync_controller.py`、`server/modules/ticket/service/ticket_bitable_pull_service.py`、`server/module_task/celery_tasks.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`TicketSyncService.dispatch_deferred_sync_post_process_task/run_deferred_sync_post_process/_execute_deferred_sync_post_process` -> `TicketSyncPostProcessService` -> 控制器、主动拉取和 Celery 任务直接调用新服务；`TicketSyncService._detect_fields/run_sync_automation/_mark_automation_step/_collect_text/_extract_pattern` -> `TicketSyncAutomationService` -> 主入库链路与延后后处理共用同一字段识别和自动化执行服务。
- 关键结论：延后后处理不再挂在 `TicketSyncService` 上；Celery 分发、本地后台回退、系统用户 payload 归一化、AI 提取/翻译/分类、向量刷新和发布状态收敛由 `TicketSyncPostProcessService` 编排。字段识别、相似工单、自动拉日志和自动 AI 提交由 `TicketSyncAutomationService` 承接，避免后处理服务反向依赖主同步服务。

## [2026-07-04] INGEST-CODE | 拆分 TicketSyncService 外部入库 payload 构造

- 触发：用户要求继续拆 `TicketSyncService` 的延后后处理或外部入库 payload 构造；本次优先迁移边界更清晰的外部入库 payload 构造。
- 架构层：工单域 / 外部同步入库 / 同步元数据 / 自动拉日志参数提示
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/ticket_sync_payload_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`TicketSyncService._build_upsert_payload/_build_meta/_attach_meta/_resolve_external_create_time/_merge_external_text_fields/_resolve_auto_log_pull_modify_time` -> `TicketSyncPayloadService.build_upsert_payload/build_meta/attach_meta/resolve_external_create_time/merge_external_text_fields/resolve_auto_log_pull_modify_time` -> 外部同步入库、延后后处理、pending 拉取、ack 和自动化链路直接调用新服务公开方法。
- 关键结论：`TicketSyncService` 不再负责拼装 Ticket 持久化 payload 和同步 meta；项目/模块兜底、来源快照、外部创建时间、revision、`log_pull_hints` 与自动拉日志日期解析集中在 `TicketSyncPayloadService`，且没有保留旧私有入口转发 shim。

## [2026-07-04] INGEST-CODE | 清理 TicketSyncService 兼容门面并评估继续拆包

- 触发：用户指出 `TicketSyncService` 历史兼容门面仍属于为了兼容拆分而存在的内容，也需要清理；同时要求分析当前拆分是否合理、是否可以继续拆成独立包或子包。
- 架构层：工单域 / 同步服务 / 配置服务 / 评论同步 / AI 分类统计 / 群推送
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`TicketSyncService` 兼容门面 -> 调用方直接依赖 `TicketSyncConfigService`、`TicketSyncCommentService`、`TicketSyncGroupPushService`、`TicketAutoClassificationService` -> 删除旧门面方法和源码目录 `.bak/.bak2` 备份文件 -> 文档记录后续子包拆分边界。
- 关键结论：`TicketSyncService` 不再保留仅转发到子服务的拆分兼容入口；当前拆分方向正确但同步主服务仍偏大，后续应按 `sync/config/comment/notification/ai/log_pull/core` 子包边界渐进迁移，迁移时不要留下只 re-export 或只转发的旧文件。

## [2026-07-04] INGEST-CODE | 工单拆分依赖方向重构

- 触发：用户指出函数内导入和延迟代理不是合理优雅的解法，要求把相关能力抽成子模块，不要相互依赖，并与拆分前逻辑保持一致。
- 架构层：工单域 / 服务拆分 / 评论同步 / AI 分类统计 / 公共工具
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/service/ticket_message_sync_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_sync_comment_service.py`、`server/modules/ticket/service/ticket_sync_group_push_service.py`、`server/modules/ticket/service/ticket_auto_classification_service.py`、`server/modules/ticket/service/ticket_comment_core_service.py`、`server/modules/ticket/util/ticket_common_util.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`TicketService` 本地导入同步服务 / `TicketMessageSyncService` 延迟代理主服务 / 同步评论反向依赖主服务 -> 下沉为 `TicketAutoClassificationService`、`TicketCommentCoreService`、`ticket_common_util` -> 高层服务不再通过函数内导入或代理互相调用。
- 关键结论：保留拆分结构时，共享能力必须处在更低层；不能继续把旧大服务作为跨模块共享实现。

## [2026-07-04] INGEST-CODE | 工单拆分循环引用与功能兼容修复

- 触发：用户反馈工单系统大文件拆分重构后出现功能问题和回环引用，要求参考 `master_params_ticket_new` 分支，在保留拆分的前提下恢复功能。
- 架构层：工单域 / 拆分控制器 / 同步服务兼容门面 / 消息同步 / 飞书多维表格主动拉取
- 创建的页面：`web/public/docs/2026-07-04-ticket-split-compat-fix.md`
- 更新的页面：`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/service/ticket_message_sync_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_sync_config_service.py`、`server/modules/ticket/service/ticket_sync_field_mapping_service.py`、`server/modules/ticket/controller/ticket_crud_controller.py`、`server/modules/ticket/controller/ticket_config_controller.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：拆分后顶层互相 import -> 启动期循环引用 -> 改为延迟导入/代理；拆分后旧私有入口缺失 -> 测试与历史调用失败 -> 曾短期由 `TicketSyncService` 兼容门面委托子服务；控制器拆分遗漏 RCA 路由 -> `PUT /ticket/{ticket_id:int}/rca` 补回。
- 关键结论：保留拆分结构时，主同步服务曾短期承接历史调用；后续已清理兼容门面，新增代码应直接调用拆出的 `TicketSyncConfigService`、`TicketSyncCommentService`、`TicketSyncGroupPushService`、`TicketAutoClassificationService`，且不要在服务模块顶层形成反向依赖。

## [2026-07-04] INGEST-CODE | 工单主动拉取服务拆分

- 触发：继续进行工单系统拆分，要求对照 `master_params_ticket_new` 原始逻辑并避免破坏业务逻辑。
- 架构层：工单域 / 飞书多维表格主动拉取 / 同步编排拆分
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_bitable_pull_service.py` -> `server/modules/ticket/controller/ticket_sync_controller.py` / `server/module_task/scheduler_maintenance.py` -> 工单外部同步与内网拉取流程。
- 总共涉及页面：3

## [2026-07-04] INGEST-CODE | 工单通知任务拆分与实现规则固化

- 触发：用户要求继续拆分，并将项目实现规则固化，避免后续新增内容再次导致文件过大或不按作用域拆分。
- 架构层：工单域 / 通知任务编排 / 项目工程规范
- 创建的页面：`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`、`AGENTS.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_notification_job_service.py` -> `server/modules/ticket/controller/ticket_sync_controller.py` / `server/module_task/scheduler_maintenance.py` -> 工单外部同步与内网拉取流程；`AGENTS.md` -> 后续 AI 实现边界规则。
- 总共涉及页面：6

## [2026-07-04] INGEST-CODE | 工单外部多维邮箱补齐拆分与公开方法命名

- 触发：用户要求继续拆分，并要求拆分后的子服务对外方法不要以 `_` 开头。
- 架构层：工单域 / 外部推送多维表格邮箱补齐 / 子服务 API 命名规范
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/2026-07-04-project-implementation-boundary-rules.md`、`web/public/docs/update_history.md`、`AGENTS.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_external_bitable_email_service.py` -> `server/modules/ticket/service/ticket_sync_service.py` -> 工单外部同步与内网拉取流程；`TicketBitablePullService` 公开方法改名 -> 主动拉取测试和定时任务边界。
- 总共涉及页面：6

## [2026-07-04] INGEST-CODE | 工单远端拉取服务拆分

- 触发：用户要求继续拆分工单系统，并保持拆分后子服务公开方法不使用 `_` 前缀。
- 架构层：工单域 / 内网远端拉取 / 同步编排拆分
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_remote_sync_service.py` -> `server/module_task/scheduler_maintenance.py` -> 工单外部同步与内网拉取流程；`TicketSyncService` 删除远端拉取方法，继续保留外部同步入库主链路。
- 总共涉及页面：4

## [2026-07-04] INGEST-CODE | 工单拆分后备份分支逻辑审计

- 触发：用户要求检查拆分后后端逻辑是否与备份分支 `master_params_ticket_new` 一致。
- 架构层：工单域 / 同步拆分兼容 / 路由边界
- 创建的页面：`web/public/docs/2026-07-04-ticket-split-backup-branch-logic-audit.md`
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/2026-07-04-ticket-split-compat-fix.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketBitablePullService.run_bitable_pull_services` / `TicketSyncConfigService.build_bitable_pull_time_filters` / 拆分 controller 路由集合 -> 工单域知识页。
- 总共涉及页面：4

## [2026-07-04] INGEST-CODE | 工单前端拆分后备份分支逻辑审计

- 触发：用户要求检查工单管理下面拆分后的前端逻辑是否与备份分支 `master_params_ticket_new` 一致。
- 架构层：工单域 / 工单管理前端拆分 / 同步自动化配置页
- 创建的页面：`web/public/docs/2026-07-04-ticket-frontend-split-backup-branch-logic-audit.md`
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/views/ticket/hooks/useLogViewer.js` / `useTicketList.js` / `useOptions.js` / `syncAutomation/hooks/useSyncConfig.js` -> 工单详情日志拉取、列表查询、AI 分析 Provider 联动、同步自动化保存校验。
- 总共涉及页面：3

## [2026-07-02] INGEST-CODE | 修复工单列表多选查询类型导致查不到数据和报错

- 触发：用户反馈多选单个选项正常，选多个就查不到数据，人员多选直接报 Pydantic 验证错误 `Input should be a valid string` / `unable to parse string as an integer`，input 为 `['3,2']`。
- 架构层：Web 控制台 / 工单列表 / VO 查询模型 / DAO 归一化
- 更新的页面：`server/modules/ticket/entity/vo/ticket_vo.py`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：`TicketQueryModel` / `TicketStatisticsQueryModel` 多选字段类型 `str | list[X] | None` → `str | None`；FastAPI `Query()` 检测到类型含 `list[...]` 会自动包装标量值 → Pydantic 收到 `["3,2"]` 而非 `"3,2"` → DAO 的 `_normalize_*_list` 判断已是 list 不拆分 → `.in_(["open,closed"])` 查不到数据 / `.in_([int("3,2")])` 报错。
- 关键结论：DAO 的三类归一化函数（`_normalize_text_list` / `_normalize_int_list` / `_normalize_bool_list`）已支持逗号分隔字符串拆分，VO 层只需声明 `str | None` 接收逗号分隔字符串即可，不需要联合 `list[...]` 类型。
- 总共涉及页面：2

## [2026-07-02] INGEST-CODE | 工单列表多选筛选与索引模型同步

- 触发：用户要求工单列表页面各种下拉筛选项改为多选，并结合数据库结构和索引评估性能；数据库索引已手动创建，要求同步落到数据库模型。
- 架构层：Web 控制台 / 工单列表 / Ticket 查询 DAO / Ticket 数据模型
- 创建的页面：`web/public/docs/2026-07-02-ticket-list-multi-filter.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/components/UserSelect.vue`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/entity/do/ticket_do.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：列表多选控件 -> 逗号分隔查询参数 -> `TicketQueryModel` 多值字段 -> DAO 归一化 -> `IN` / OR 过滤 -> `Ticket.__table_args__` 索引声明。
- 关键结论：多选使用单次分页查询，不拆分多次请求；主要性能风险仍在关键字模糊查询、JSON 提交时间表达式和最新状态子查询。后续如数据量继续增长，应考虑将提交时间落为实体列并建立 `(del_flag, submit_time, ticket_id)` 索引。
- 总共涉及页面：8

## [2026-07-02] INGEST-CODE | 工单同步项目模块变更覆盖修复

- 触发：用户反馈工单系统中外部推送、内部拉取、多维表格自动拉取入库或更新时，外部项目变化会导致映射项目和商家变化，但内部数据没有同步更新；要求外部给的数据任何变化都要同步到内部数据。
- 架构层：工单域 / 外部同步 / 飞书多维表格主动拉取 / 内网拉取
- 创建的页面：`web/public/docs/2026-07-02-ticket-sync-project-module-overwrite.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：外部字段 `ticketVender/projectName/merchantName/ticketModle/moduleName` -> `_detect_fields` -> `_build_upsert_payload` -> `ticket.project_id/merchant_name/module_id/module_name` 与 `extra_data.log_pull_hints.vendorId`。
- 总共涉及页面：5

## [2026-07-01] INGEST-CODE | 修正工单AI分类提示词优先级：DB模板优先于旧版内联提示词

- 触发：生产环境手动强制重新归类始终使用旧提示词，DB 模板表 `SysAiPromptTemplate` 中的新版提示词不生效。
- 架构层：工单域 / 轻量 AI 分类统计 / 提示词解析
- 创建的页面：无
- 更新的页面：`server/modules/ticket/service/ticket_light_ai_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`wiki/entities/services/ticket-domain.md`、`wiki/log.md`
- 创建的双向链接：0 对（本次仅更新已有页面内容）
- 变更传播链：`classify_ticket_statistics` 提示词优先级（override > DB模板 > 默认）→ 改为（DB模板 > override兜底 > 默认）→ 生产环境旧 `promptContent` 不再覆盖新版模板；`_merge_legacy_ai_classification_prompt_content` 保存时改为检查字段是否显式提交，前端提交空字符串时不再强制恢复旧值。
- 关键结论：根因不是缓存，而是同步配置 JSON 中残留的旧版 `promptContent` 优先级高于 DB 模板表；修正后 DB 模板始终优先，旧版仅作兜底。
- 总共涉及页面：4

## [2026-07-01] INGEST-CODE | 工单统计页趋势明细滚动截断修复

- 触发：用户反馈工单统计页只能滚动到趋势图，趋势明细表虽然存在但无法继续滚动显示。
- 架构层：Web 控制台 / 工单统计页 / 页面布局滚动容器
- 创建的页面：无
- 更新的页面：`web/src/views/ticket/statistics/index.vue`、`web/public/docs/update_history.md`、`wiki/log.md`
- 变更传播链：`AppMain` 滚动容器 + 统计页根节点继承全局 `app-container flex: 1` -> 页面内容被压缩为一屏高度 -> 趋势明细表不可达；本次改为统计页局部按内容自然撑高。
- 关键结论：问题是页面布局样式冲突，不是趋势接口或表格数据异常；统计页作为长内容页面不应继续继承全局 `flex: 1` 高度占位。

## [2026-07-01] INGEST-CODE | 工单统计时间口径改为提交时间

- 触发：用户确认工单统计应关注用户提交时间，外部同步工单的提交时间可能早于本地入库时间。
- 架构层：Ticket 统计 DAO / 统计服务接口 / Web 统计页
- 创建的页面：`web/public/docs/2026-07-01-ticket-statistics-submit-time.md`
- 更新的页面：`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/controller/ticket_controller.py`、`web/src/views/ticket/statistics/index.vue`、`web/public/docs/update_history.md`、`wiki/log.md`
- 变更传播链：统计概览时间过滤和趋势新增/存量分桶统一使用工单提交时间，优先 `extra_data.external_sync.externalCreateTime`，其次 `extra_data.external_sync.source.externalCreateTime`，最后回退 `ticket.create_time`；关闭/解决趋势仍使用 `closed_at`、`resolved_at`。
- 关键结论：当前统计页原口径确实使用本地 `Ticket.create_time`；本次改为用户提交时间后，外部同步历史工单会归属到真实提交日期。

## [2026-07-01] INGEST-CODE | 工单细分问题类型与趋势统计

- 触发：用户希望固定枚举化“内存泄露”“280开头券为纸质券规则说明”等细分原因，并按时间趋势展示支持类、Bug、非 Bug、模块和具体问题变化。
- 架构层：工单域 / 分类统计 / 轻量 AI 自动分类 / Web 统计页
- 创建的页面：`web/public/docs/2026-07-01-ticket-problem-pattern-trend-statistics.md`、`server/sql/20260701_ticket_problem_pattern_columns.sql`
- 更新的页面：`server/modules/ticket/entity/do/ticket_do.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_light_ai_service.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/config/get_db.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/index.vue`、`web/src/views/ticket/statistics/index.vue`、`web/src/views/ticket/syncAutomation/index.vue`、`wiki/entities/services/ticket-domain.md`、`wiki/entities/data-models/ticket-core-models.md`、`wiki/entities/enums/ticket-enums.md`
- 变更传播链：`ticket.sync.automation.statClassification.problemPatterns` -> AI 分类候选枚举 -> `ticket.problem_pattern_*` 主表字段 -> 工单列表/编辑/状态流转 -> 汇总统计与趋势统计。
- 关键结论：细分原因不再使用自由标签作为主统计口径；AI 只允许从启用的固定 `problemPatterns` 候选中选择。人工确认的细分问题不被后续 AI 覆盖。趋势接口按事件时间实时计算当前分类和周期末未关闭存量，正式周报如需历史不变更，应后续增加统计快照。

## [2026-07-01] INGEST-CODE | 工单列表表头排序

- 触发：用户要求工单列表从创建时间排序改为默认按提交时间倒序，并在表头增加按字段排序能力，同时确认当前可排序字段范围。
- 架构层：工单域 / Web 控制台 / 列表分页查询
- 创建的页面：`web/public/docs/2026-07-01-ticket-list-header-sort.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/dao/ticket_dao.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：工单列表表头 `sort-change` -> `sortField/sortOrder` 查询参数 -> DAO 排序白名单 -> 服务端分页排序。
- 热修：排序表达式选择改为显式 `None` 判断，避免 SQLAlchemy 表达式进入 Python 布尔判断时报 `Boolean value of this clause is not defined`。
- 总共涉及页面：6

- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-07-01] INGEST-CODE | 飞书多维表格主动拉取分页循环修复

- 触发：用户反馈主动拉取实际 4K 多记录但分页日志超过 100 页，且 `page_token` 固定不变，存在无限循环风险。
- 架构层：工单域 / 飞书多维表格集成 / 同步自动化配置
- 创建的页面：`web/public/docs/2026-07-01-ticket-bitable-pagination-loop-fix.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketSyncNotifyService.query_bitable_records` -> 飞书 `records/search` 分页参数位置 -> 主动拉取 / 按人催办 / 汇总统计多维表格数据源。
- 总共涉及页面：6

## [2026-06-30] INGEST-CODE | 后台任务与定时任务日志 tid 补齐

- 触发：用户反馈 HTTP 请求已有日志 tid，但定时任务触发执行、工单同步延后后台过程仍显示 `[-]`，无法串联一次执行。
- 架构层：日志上下文 / Celery 调度 / 工单同步自动化
- 创建的页面：`web/public/docs/2026-06-30-background-task-trace-id.md`
- 更新的页面：`server/context/request_context.py`、`server/middlewares/cors_middleware.py`、`server/module_task/celery_tasks.py`、`server/module_task/celery_job_service.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/modules/ticket/service/ticket_sync_service.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：HTTP `X-Request-Id` / Celery Worker 自动生成 `job-xxxxxxxx` -> `context.request_context` -> loguru patcher -> 定时任务、工单延后后处理、本地后台任务日志统一输出 tid。
- 关键结论：非 HTTP 入口必须显式设置 contextvars；定时任务在 Worker 执行时生成 tid，避免 Beat 同步时生成后被周期复用。工单外部同步延后任务投递 Celery 或回退本地后台时都传递当前 tid，发布后需重启 Celery Worker 以加载新任务签名。

## [2026-06-28] INGEST-CODE | 帮助中心文档自动索引

- 触发：用户反馈 `web/src/views/about/about.vue` 只能查看手写菜单中的少量帮助文档，后续自动增加的业务说明和配置说明无法方便查看。
- 架构层：Web 控制台 / 帮助文档 / 前端构建插件
- 创建的页面：`web/public/docs/2026-06-28-help-docs-auto-index.md`
- 更新的页面：`web/src/views/about/about.vue`、`web/vite/plugins/docs-index.js`、`web/vite/plugins/index.js`、`web/public/docs/update_history.md`、`wiki/entities/components/frontend-bootstrap.md`、`wiki/entities/services/web-feature-domains.md`
- 变更传播链：`web/public/docs/*.md` -> Vite 启动/构建扫描 -> `docs-index.json` -> 帮助中心搜索与分类菜单 -> Markdown 渲染组件展示。
- 关键结论：浏览器不能直接枚举 `public/docs` 目录，因此自动发现必须放在构建期或后端接口；本次选择前端 Vite 插件，避免增加后端接口。后续新增 Markdown 文档只需放入 `web/public/docs`，重新启动开发服务或执行生产构建后即可在帮助中心查看。

## [2026-06-27] INGEST-CODE | 工单排查过程消息同步用户名解析

- 触发：用户反馈最近实现的工单排查过程消息同步中，飞书会话跟帖消息同步到当前系统和飞书多维表格时，用户记录成飞书内部 ID，希望通过飞书接口查询用户名。
- 架构层：工单域 / 飞书话题评论入站 / 工单评论 / 多维表格排查过程
- 创建的页面：`web/public/docs/2026-06-27-ticket-message-sync-user-name.md`
- 更新的页面：`server/modules/ticket/service/ticket_message_sync_service.py`、`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-06-26-ticket-message-sync.md`、`web/public/docs/2026-06-27-ticket-message-sync-user-name.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：飞书消息事件 `sender.open_id` -> 飞书通讯录用户详情查询 -> `sender_display_name` -> `ticket_comment.user_name` 与多维表格 `stepReason` 追加 `{user}`。
- 关键结论：评论同步不是工单主体同步；入站跟帖消息需要在落库和写回多维前统一解析发送人展示名。凭证优先使用 `feishuAuth`，群推送和多维配置只作为兜底；查询失败不阻断同步，只回退事件自带名称或 ID。飞书正文 `@_user_1` 必须结合 `mentions` 解析，系统显示 `@用户名`，附件保留人员 ID；多维 Text 富文本片段中的 `mention_user_id` 也要带入评论附件，才能在系统、飞书群和多维表格之间恢复真实 @ 样式。

## [2026-06-26] INGEST-CODE | 多维表格主动拉取富文本换行保留

- 触发：用户反馈主动拉取多维表格数据时，换行符被处理成 `{"text": "\n", "type": "text"}` 或空文本片段，导致内容格式丢失、描述挤在一起、排查过程评论分割不正确。
- 架构层：工单域 / 飞书多维表格主动拉取 / 字段映射 / 同步评论
- 创建的页面：`web/public/docs/2026-06-26-ticket-bitable-pull-rich-text-newline.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：飞书富文本片段数组 -> `_normalize_bitable_record_scalar` 富文本识别 -> 描述/排查过程保留真实换行 -> `parse_step_reason_segments` 按日期行拆分评论。
- 关键结论：富文本片段数组必须按片段顺序拼接，换行片段保留为真实 `\n`，空文本片段不落为 JSON 文本；普通多选和人员数组继续走原分隔符拼接逻辑。

## [2026-06-25] INGEST-CODE | 日志拉取下载链接复制

- 触发：用户反馈工单详情页日志拉取列表“下载原始包”和日志拉取管理页“下载日志”无法复制原始日志下载链接，需要能粘贴到邮件。
- 架构层：工单域 / 日志拉取 / Web 控制台 / 下载链接
- 创建的页面：`web/public/docs/2026-06-25-ticket-log-pull-copy-download-link.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/src/views/ticket/logPullRecord/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`
- 变更传播链：日志拉取记录 `commandResultUrl/storagePath` -> 前端下载策略解析 -> “复制链接”入口 -> 邮件或 IM 粘贴。
- 关键结论：原始压缩包优先复制外部 `commandResultUrl`；管理页按“下载日志”实际策略复制 HTTP 归档、原始地址或系统下载接口。本地/FTP 归档复制的是鉴权接口地址，访问者需要系统登录态。

## [2026-06-25] INGEST-CODE | 多维表格主动拉取群消息人员解析与日志

- 触发：用户反馈 `module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync` 同步后推送消息有概率获取不到人员信息，并要求发送消息日志记录消息内容。
- 架构层：工单域 / 飞书多维表格主动拉取 / 群消息通知 / 飞书人员 @ 解析
- 创建的页面：`web/public/docs/2026-06-25-ticket-bitable-pull-mention-log-fix.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`
- 变更传播链：`bitablePull.fieldMappings` 人员字段 -> `_build_bitable_pull_field_mapping_from_record` 提取姓名/邮箱 -> `extraData.external_field_mapping` -> `_resolve_ticket_person_email` -> 飞书邮箱查 `open_id` -> 群消息渲染与发送日志。
- 关键结论：人员信息应优先来自拉取到的数据中的人员字段邮箱；本地系统用户只作为姓名兜底。若飞书人员字段没有邮箱且本地也无用户邮箱，则无法解析 `open_id`，但现在日志会记录最终正文和解析明细。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取必填字段模型校验

- 触发：用户确认主动拉取多维表格数据是否按“外部工单字段模型”做必填字段校验，并要求字段不全时不要入库或发群消息。
- 架构层：工单域 / 飞书多维表格主动拉取 / 外部字段模型 / 群消息后处理
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-pull-required-field-model.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`externalFieldModel.fields[].required` -> `run_bitable_pull_services` 必填字段推导 -> `_build_bitable_pull_sync_object` 记录级校验 -> 失败记录不调用 `sync_external_ticket` / `dispatch_deferred_sync_post_process_task`。
- 关键结论：主动拉取现在直接以外部工单字段模型为必填校验口径；字段不全只计入 `failedCount` 和 warning 日志，不入库、不触发自动群消息。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取优先级与人员字段兜底

- 触发：用户反馈多维表格主动拉取中对方优先级和内部优先级反了，且部分内部负责人、当前处理人为空；要求内部优先级无值时使用外部优先级，不影响外部推送逻辑。
- 架构层：工单域 / 飞书多维表格主动拉取 / 外部同步入库字段映射
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-pull-priority-person-fallback.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`bitablePull.fieldMappings` -> `_build_bitable_pull_sync_object` 主动拉取专用归一化 -> `TicketExternalSyncUpsertModel` 顶层字段与 `extraData.external_field_mapping` -> `_detect_fields/_build_upsert_payload` 入库。
- 关键结论：问题位置不在外部推送 controller，而在主动拉取绕过 controller 归一化后直接构造同步模型；本次只补主动拉取转换层，外部推送逻辑不变。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取强制同步与字段保留

- 触发：用户要求主动拉取多维表格数据支持强制同步，并反馈入库项目、模块、内部负责人为空，执行完成后未翻译。
- 架构层：工单域 / 飞书多维表格主动拉取 / 外部同步入库 / 翻译自动化
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-pull-force-sync-field-translate.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/module_task/scheduler_maintenance.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`forceSync/force_sync` -> 主动拉取运行配置 -> 绕过 `snapshotHash` 跳过 -> 重新入库与延后后处理；字段映射 -> `extraData.external_field_mapping` + 顶层 `projectName/moduleName/internalOwnerName` -> 项目/模块/人员识别；`automation.autoTranslate` -> 外部同步翻译决策 -> 主链路与延后后处理一致执行。
- 关键结论：强制同步只绕过去重，不扩大飞书查询范围；历史数据重拉仍需配合 `createdAfter/filterFormula/viewId`。主动拉取来源字段为空时不会凭空补出项目、模块或负责人。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取 Celery 用户上下文修复

- 触发：用户反馈多维表格主动拉取任务入库后，延后后处理 Celery 报 `CurrentUserModel.permissions/roles Field required`，随后记录转换又提示缺少 `ticketModle`。
- 架构层：工单域 / 飞书多维表格主动拉取 / Celery 延后后处理 / 用户上下文
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-pull-celery-user-context.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`run_bitable_pull_services` 定时任务系统用户 -> 完整 `CurrentUserModel` payload -> Celery `run_deferred_sync_post_process` -> 自动 AI、自动化识别、相似工单向量化、群推送等延后动作继续执行；字段映射目标别名 -> `ticketModle` 规范字段 -> 必填校验。
- 关键结论：系统用户 payload 必须包含 `permissions=[]`、`roles=[]`，且用户字段要使用 Pydantic alias `userId/userName/nickName`；历史只包含 `user_id/user_name/nick_name` 的队列任务在入口处转换兼容。`moduleName/module_name/ticketModel/ticket_model` 目标字段会归一为 `ticketModle`，但来源字段为空仍会跳过记录。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取字段预览元数据化

- 触发：用户反馈飞书多维表格主动拉取中“读取表格字段”失败，日志显示 `records=0`；昨天可读，当前因运行时默认时间窗口/过滤条件下无记录导致样例记录字段推断为空。
- 架构层：工单域 / 飞书多维表格集成 / 同步自动化配置
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-field-preview-metadata.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`fields-preview` -> `TicketSyncNotifyService.query_bitable_fields` -> 飞书字段元数据接口；元数据失败 -> 清空 `filterFormula/createdAfter` 后样例记录兜底；主动拉取定时任务过滤逻辑不变。

## [2026-06-24] INGEST-DOC | 多维表格过滤条件 JSON 文案修正

- 触发：用户确认多维表格查询条件配置已经改为 JSON，但页面和文档仍提示填写公式文本；随后要求主动拉取默认按更新时间或创建时间最近 1 小时在飞书请求参数中过滤，不能先全量拉取后本地过滤。
- 架构层：工单域 / 飞书多维表格集成 / 同步自动化配置
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-filter-json-doc-fix.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/public/docs/2026-06-21-ticket-bitable-pull-and-config-unify.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`
- 变更传播链：`ticket.sync.automation.*.filterFormula` 文案 -> 飞书 `records/search` filter JSON 配置提示 -> 后端错误提示；`createdAfter/updatedAtField/fieldMappings.createTime` -> 主动拉取云端时间窗口 filter；`externalSyncRequiredFields` -> 多维主动拉取记录级必填校验。

## [2026-06-24] INGEST-CODE | 工单 AI 分析弹窗默认值与提交体验修正

- 触发：用户要求发起 AI 分析时自动填入 Provider、Agent、追加提示词，日志模式默认摘要 + 完整目录，并排查 2026-06-23 改动导致提交后弹窗不关闭且继续 loading 的等待点。
- 架构层：工单域 / AI 分析 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-24-ticket-ai-analysis-dialog-defaults.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：AI 分析弹窗默认值 -> Provider 绑定 Agent 前端联动 -> 提交成功立即关闭弹窗 -> 后台短轮询保留快速失败提示。

## [2026-06-24] INGEST-CODE | 多维表格主动拉取嵌套时间过滤修复

- 触发：用户反馈 `TicketSyncService._build_bitable_pull_time_filters` 支持嵌套 filter 后，内部时间字段值无法替换；期望嵌套模式在最外层 `children` 追加时间范围，同时递归补齐内部时间字段值，扁平模式只补齐已有字段。
- 架构层：工单域 / 飞书多维表格集成 / 同步自动化配置
- 创建的页面：`web/public/docs/2026-06-24-ticket-bitable-nested-time-filter.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-06-22-ticket-bitable-pull-created-after.md`、`web/public/docs/update_history.md`、`wiki/entities/services/ticket-domain.md`、`wiki/flows/ticket-external-sync-flow.md`
- 变更传播链：`bitablePull.filterFormula` 嵌套 filter -> `_fill_dynamic_time_filter_values` 递归补值 -> `_build_bitable_pull_time_filters` 顶层 children 追加默认时间窗口 -> 飞书 `records/search` 请求过滤。

## [2026-06-24] INGEST-CODE | 工单用户配置、列表列与统计块显示

- 更新页面：web/src/views/ticket/index.vue, web/src/views/ticket/statistics/index.vue
- 新增后端：module_admin 用户配置模型、DAO、Service、Controller
- 文档：web/public/docs/2026-06-24-ticket-user-config-columns-stat-blocks.md

## [2026-06-23] INGEST-CODE | 日志拉取参数示例与日期预填

- 触发：用户要求日志拉取弹窗支持从参数示例下拉填入当前参数，并在工单提取门店、POS 编号时同步提取日期预填到 modifyTime。
- 架构层：工单域 / 日志拉取 / 参数配置 / 工单同步 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-23-ticket-log-pull-parameter-examples.md`
- 更新的页面：`server/modules/ticket/dao/ticket_log_pull_dao.py`、`server/modules/ticket/service/ticket_log_pull_service.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`web/src/components/ticket/LogPullConfigFields.vue`、`web/src/views/ticket/index.vue`、`web/src/views/ticket/logPullRecord/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：`ticket.logPull.parameterExamples` -> `/ticket/log-pull/vendor-store-options.parameterExamples` -> `LogPullConfigFields` 参数示例下拉 -> 当前参数写入 `modifyTime/path`；`extra_data.log_pull_hints.modifyTime` -> 添加日志拉取弹窗预填。
- 关键结论：参数示例配置为 `[{name,value}]` 列表；日志类型填入日期参数，数据库类型填入路径参数，工单日期只在存在有效值时覆盖预填。

## [2026-06-23] INGEST-CODE | 工单日志拉取记录独立查看

- 触发：用户反馈同一工单有多条日志拉取记录时，点击某条记录查看日志会显示之前查看过的记录；同时要求明确日志拉取成功后的下载/解压行为，以及 AI 分析使用哪条日志记录。
- 架构层：工单域 / 日志拉取 / 日志查看 / AI 分析任务提交
- 创建的页面：`web/public/docs/2026-06-23-ticket-log-record-isolated-view.md`、`wiki/flows/ticket-log-record-isolated-view.md`
- 更新的页面：`server/modules/ticket/service/ticket_log_service.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`
- 变更传播链：日志拉取记录行 -> `recordId` 传入日志准备 -> `data/logs/ticket_{ticketId}/record_{recordId}` 独立目录 -> 搜索/上下文/异常摘要继续携带 `recordId`；从记录查看器发起 AI 分析 -> 请求携带 `logPullRecordId`
- 关键结论：日志拉取成功会下载压缩包并按记录归档；有时间范围时截取正文入库，无时间范围时只归档整包。AI 分析请求未指定记录时取工单最新日志记录，版本号缺失时再用最近成功记录兜底。

## [2026-06-23] INGEST-CODE | 工单多维表格配置保存态与运行态拆分

- 触发：用户反馈填写“多维表格公共配置”后，“飞书多维表格主动拉取”的对应配置项也会被自动填上，要求多维主动拉取有独立配置时用独立配置，没有才用表格公共配置，并梳理外部推送、内部拉取、主动拉取、手动新增/编辑的配置边界和翻译配置关系。
- 架构层：工单域 / 同步自动化配置 / 飞书多维表格集成 / 翻译自动化
- 创建的页面：`web/public/docs/2026-06-23-ticket-bitable-config-scope.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/2026-06-23-ticket-bitable-config-scope.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`ticket.sync.automation.bitableCommon` -> 运行时多维查询配置解析 -> 外部推送邮箱补齐 / 飞书多维表格主动拉取 / 按人催办 / 汇总统计；页面回显不再被公共配置污染。
- 追加：翻译配置边界已写入文档；外部推送、内部拉取、主动拉取、手动新增/编辑分别有自己的场景开关，但共用 AI 配置中心的翻译总开关、Provider 和 Prompt。
- 风险：历史库中已经被旧逻辑写入独立配置段的公共值不会自动清理，避免误删用户真实独立配置；需在页面手动清空一次后保存。

## [2026-06-23] INGEST-CODE | 工单 AI Agent 异常反馈修复

- 触发：用户反馈发起工单 AI 分析时 Agent 未连接或连接异常，服务端已有报错但 Web 页面只显示 `{}` 或没有真实失败原因。
- 架构层：工单域 / AI 分析任务 / Agent 连接校验 / Web 错误提示
- 创建的页面：`web/public/docs/2026-06-23-ticket-ai-agent-error-feedback.md`
- 更新的页面：`server/modules/ticket/service/ticket_ai_analysis_service.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/index.vue`、`web/src/utils/request.js`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：AI 分析提交 -> 服务端 Agent 在线校验 -> 前端响应错误归一化 -> 提交/重试短轮询任务终态 -> 失败原因弹窗展示
- 验证：`uv run ruff check modules/ticket/service/ticket_ai_analysis_service.py`、`npm run build:prod` 均通过；前端构建仍有既有 `config.js`、`eval` 和 chunk 体积警告。
- 总共涉及页面：8

## [2026-06-22] INGEST-CODE | 工单日志查看器交互与编码兼容优化

- 触发：用户要求工单日志搜索结果和上下文窗口支持全屏/最小化，修复上下文翻页重复、搜索结果数量受限、中文乱码和上下文滚动查看问题。
- 架构层：工单域 / 日志查看 / Web 控制台 / 日志服务
- 创建的页面：`web/public/docs/2026-06-22-ticket-log-viewer-usability.md`
- 更新的页面：`web/src/views/ticket/index.vue`、`server/modules/ticket/service/ticket_log_service.py`、`server/modules/ticket/entity/vo/ticket_log_pull_vo.py`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：日志查看弹窗 -> 搜索结果上限与面板状态 -> 点击命中按需加载上下文 -> 后端非重叠翻页指针 -> 编码兼容读取与中文关键字搜索
- 验证：`uv run ruff check modules/ticket/service/ticket_log_service.py modules/ticket/entity/vo/ticket_log_pull_vo.py`、GB18030 中文日志上下文/搜索小样本、`npm run build:prod` 均通过。
- 总共涉及页面：7

## [2026-06-22] INGEST-CODE | 工单入库原文保留与 AI 分析版本号兜底

- 触发：用户要求项目、模块匹配失败时保留原文；后续数据无版本号时不清空已有版本；手动发起 AI 分析可选版本号，未选时从日志提取并回写后发起分析。
- 架构层：工单域 / 外部同步入库 / 工单编辑 / 日志拉取 / AI 分析任务提交
- 创建的页面：`web/public/docs/2026-06-22-ticket-ingest-version-ai-fallback.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/service/ticket_ai_analysis_service.py`、`server/modules/ticket/service/ticket_log_pull_service.py`、`server/modules/ticket/dao/ticket_log_pull_dao.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`web/src/views/ticket/index.vue`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：外部同步识别 -> `_build_upsert_payload` 原文保留 -> 工单编辑版本保护 -> `TicketAiAnalysisService._ensure_version_key_for_analysis` 日志提取回填 -> AI 分析任务提交
- 验证：通过本次相关 6 个边界测试；整文件测试仍有既有 `bitableCommon.pageSize` 断言失败，未纳入本次改动范围。
- 总共涉及页面：13

## [2026-06-22] INGEST-CODE | 相似工单支持详情跳转

- 触发：用户要求工单详情页中的相似工单可跳转查看，支持原飞书详情 URL 和当前系统详情页；当前系统详情原为弹窗，需要通过 URL 拼接工单号独立打开。
- 架构层：工单域 / Web 控制台 / 工单详情弹窗 / 相似工单
- 创建的页面：`web/public/docs/2026-06-22-ticket-similar-detail-links.md`
- 更新的页面：`web/src/router/index.js`、`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：相似工单卡片 -> `openSystemTicketDetail` 生成 `#/ticket/detail/:ticketId` -> 隐藏路由复用工单页并自动打开详情弹窗；外部链接继续走 `resolveTicketDetailUrl` -> `openTicketLink`
- 总共涉及页面：5

## [2026-06-22] INGEST-CODE | 多维表格主动拉取创建时间窗口

- 触发：用户要求定时任务 `module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync` 默认查询当前时间前 1 小时之后的数据，指定时间时按指定时间之后的数据查询。
- 架构层：工单域 / 飞书多维表格主动拉取 / 任务调度
- 创建的页面：`web/public/docs/2026-06-22-ticket-bitable-pull-created-after.md`
- 更新的页面：`server/module_task/scheduler_maintenance.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`pull_feishu_bitable_ticket_sync` 补齐 `createdAfter` -> `TicketSyncService.run_bitable_pull_services` 按飞书记录创建时间过滤 -> 外部同步入库链路
- 总共涉及页面：5

## [2026-06-22] INGEST-CODE | 修复飞书多维表格记录详情链接

- 触发：用户反馈 `TicketSyncService._build_bitable_record_url` 使用多维表格搜索结果中的 `record_id` 拼接 URL 无法访问，真实可访问地址需要飞书记录详情 URL。
- 架构层：工单域 / 飞书多维表格集成 / 按人催办通知
- 创建的页面：`web/public/docs/2026-06-22-ticket-bitable-record-url-fix.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_sync_notify_service.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketSyncNotifyService.query_bitable_records` 搜索记录 -> `records/batch_get(with_shared_url=true)` 批量补齐 `shared_url` -> `TicketSyncService._build_bitable_pull_sync_object` / `TicketSyncNotifyService._collect_person_overdue_data` -> 工单 `ticket_url` / 来源 `recordUrl` / 催办 `detailUrl`
- 追加：已用 dev 环境真实参数只读实测，`records/search` 未返回链接，但 `records/batch_get` 可稳定返回 `https://duodian.feishu.cn/record/...` 形式的 `shared_url`；补查后 31 条记录全部成功补齐。
- 总共涉及页面：7

## [2026-06-21] INGEST-CODE | 工单主动拉取与多维配置统一

- 触发：用户要求根据桌面需求文档实现“工单主动拉取与配置优化”，包括外部字段模型、飞书多维表格主动拉取、字段映射和公共多维配置继承。
- 架构层：工单域 / 飞书多维表格集成 / 任务调度 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-21-ticket-bitable-pull-and-config-unify.md`
- 更新的页面：`server/modules/ticket/service/ticket_sync_service.py`、`server/module_task/scheduler_maintenance.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/tests/test_ticket_sync_mapping_boundary.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`bitableCommon/externalFieldModel/bitablePull` 配置 -> `TicketSyncService.run_bitable_pull_services` -> `TicketSyncNotifyService.query_bitable_records` -> `TicketSyncService.sync_external_ticket`
- 追加：主动拉取复用外部同步主链路，但会按 `recordId + snapshotHash` 判断记录是否变化；未变化时跳过，避免周期任务反复递增同步 revision。
- 总共涉及页面：9

## [2026-06-21] INGEST-CODE | 工单模块 code 筛选与项目内唯一

- 触发：用户要求工单列表和工单统计增加按模块 code 搜索，模块 code 改为项目下唯一，并且筛选下拉枚举动态从后端获取。
- 架构层：工单域 / HRM 模块管理 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-21-ticket-module-code-filter-and-project-unique.md`
- 更新的页面：`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/dao/ticket_dao.py`、`server/module_hrm/service/module_service.py`、`web/src/views/ticket/index.vue`、`web/src/views/ticket/statistics/index.vue`、`web/src/views/hrm/module/index.vue`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`/ticket/modules/options` 返回 `moduleCode` -> 工单列表/统计页动态生成模块 code 下拉 -> `/ticket/list` 与 `/ticket/statistics/overview` 增加 `moduleCode/moduleCodes` 过滤；`module_service.py` -> HRM 模块 code 唯一性改为项目内校验

## [2026-06-18] INGEST-CODE | 工单统计项目模块多选筛选

- 触发：用户要求工单统计页面顶部增加按项目、模块筛选，并支持多选。
- 架构层：工单域 / Web 控制台 / 统计接口
- 创建的页面：`web/public/docs/2026-06-18-ticket-statistics-project-module-multiselect.md`
- 更新的页面：`web/src/views/ticket/statistics/index.vue`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/controller/ticket_controller.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/dao/ticket_dao.py`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：统计页多选筛选 -> `TicketStatisticsQueryModel.projectIds/moduleIds` -> `TicketService.get_statistics_services` -> `TicketDao.get_ticket_statistics`
- 追加：模块筛选改为未选择项目时展示全部有效模块，选择项目后展示所选项目下模块；工单列表页同步使用该筛选规则。
- 总共涉及页面：8

## [2026-06-18] INGEST-CODE | 工单 AI Agent 已登记 worktree 分支复用

- 触发：用户反馈工单 AI 分析创建 `wemn_vender_master_1.3.8.41` 分支 worktree 时，目标目录不存在但 Git 提示该分支已被旧工作区路径占用。
- 架构层：工单域 / client_new Agent / Git worktree
- 创建的页面：`web/public/docs/2026-06-18-ticket-ai-worktree-registered-branch-reuse.md`
- 更新的页面：`client_new/services/ticket_ai_analysis_service.py`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`_ensure_local_worktree_repo` / `_ensure_worktree_repo` -> `_find_registered_worktree_by_branch` -> 复用 Git 已登记且分支校验通过的 worktree
- 总共涉及页面：4

## [2026-06-18] INGEST-CODE | 工单列表处理状态与评论按需加载

- 触发：用户要求工单列表“日志拉取”列改为“处理状态”并补充日志拉取中状态，详情页描述/翻译可收起，评论从历史页移到同级且点击后再异步请求。
- 架构层：工单域 / Web 控制台 / 评论接口 / 日志拉取状态筛选
- 创建的页面：`web/public/docs/2026-06-18-ticket-list-process-status-and-comments-lazy.md`
- 更新的页面：`server/modules/ticket/controller/ticket_controller.py`、`server/modules/ticket/service/ticket_service.py`、`server/modules/ticket/dao/ticket_dao.py`、`web/src/api/ticket/ticket.js`、`web/src/views/ticket/constants.js`、`web/src/views/ticket/index.vue`、`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`entities/enums/ticket-enums.md`、`flows/ticket-automation-flow.md`
- 创建的双向链接：0 对
- 变更传播链：`TicketDao.list_comments` -> `GET /ticket/{ticket_id}/comments` -> 工单详情评论 tab 按需加载；`ticketProcessStatusOptions` -> `_build_ticket_process_status_filter` -> 工单列表处理状态筛选
- 总共涉及页面：10

## [2026-06-17] INGEST-CODE | 按人催办定时任务支持飞书参数覆盖

- 触发：用户要求按人催办通知的飞书筛选条件、人员字段名、时间字段名、视图、tableId、appToken 可在定时任务中配置；任务未配置时回退原参数配置。
- 架构层：工单域 / 飞书通知 / 任务调度
- 创建的页面：`web/public/docs/2026-06-17-ticket-person-reminder-task-override.md`
- 更新的页面：`server/module_task/scheduler_maintenance.py`、`server/modules/ticket/service/ticket_sync_service.py`、`server/modules/ticket/service/ticket_sync_notify_service.py`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`scheduler_maintenance.ticket_person_overdue_reminder` -> `TicketSyncService.run_person_reminder_services` -> `TicketSyncNotifyService.query_bitable_records`
- 总共涉及页面：6

## [2026-06-17] INGEST-CODE | 工单分类 AI 配置统一

- 触发：用户反馈工单分类统计配置分散在工单同步配置和 AI 配置中心，要求统一 Provider/提示词管理，并避免修改配置影响现有业务。
- 架构层：工单域 / 同步自动化 / AI Provider / AI 提示词模板 / 分类统计
- 创建的页面：`web/public/docs/2026-06-17-ticket-classification-config-unification.md`
- 更新的页面：`server/module_admin/service/ai_prompt_template_service.py`、`server/modules/ticket/service/ticket_sync_service.py`、`web/src/views/ticket/syncAutomation/index.vue`、`web/src/views/system/aiconfig/index.vue`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：AI 提示词默认模板 -> `ticket.sync.automation.aiClassification` 场景开关与选择项 -> `TicketLightAiService.classify_ticket_statistics` -> 工单分类统计字段回填
- 兼容策略：历史 `aiClassification.promptContent` 保存时保留，只作为旧配置兜底；新页面不再提供正文编辑入口。

## [2026-06-17] INGEST-CODE | 摄入工单自动归类排障日志增强

- 触发：用户反馈工单同步配置中点击统计未归类调用 `/sync/auto-category/stats` 没有自动归类，需要知道为什么没执行、正在执行什么、正在处理什么数据
- 架构层：工单域 / 同步自动化 / 轻量 AI 分类统计
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/2026-06-17-ticket-auto-category-debug-logs.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/service/ticket_light_ai_service.py` / `web/src/views/ticket/syncAutomation/index.vue` -> 工单同步自动归类排障
- 总共涉及页面：4

## [2026-06-17] INGEST-CODE | 工单相似度检索 Qdrant Provider

- 触发：用户反馈相似工单统计不准确，要求按标题和描述智能判断，并将向量库接入做成可配置方式。
- 架构层：工单域 / 相似工单检索 / Embedding / Qdrant / 批量重建任务
- 创建的页面：`web/public/docs/2026-06-17-ticket-similarity-qdrant-provider.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`flows/ticket-automation-flow.md`、`log.md`
- 变更传播链：`TicketEmbeddingService` -> `ticket.similarity.config` Provider 配置 -> `GET /ticket/similarity/config` / `POST /ticket/similarity/rebuild` -> 工单详情、协同追问、AI 分析上下文复用相似工单结果
- 追加：新增 `PUT /ticket/similarity/config`、菜单 `ticket.similarity.config` 和页面 `ticket/similarityConfig/index`；`sceneTriggers` 控制外部同步、远端拉取、手动新增、手动编辑、Excel 导入、关闭知识沉淀六类自动向量刷新场景。

## [2026-06-17] INGEST-CODE | 工单 AI Agent 分支 worktree 隔离

- 触发：用户反馈同一 Agent 并发分析不同工单时可能需要不同分支，并要求不影响原代码；未配置 localRepoPath 时自动创建目录并 checkout。
- 架构层：工单域 / client_new Agent / Codex Worker / Git worktree
- 创建的页面：`web/public/docs/2026-06-17-ticket-ai-agent-worktree-branch-isolation.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`client_new/services/ticket_ai_analysis_service.py` -> 仓库映射 localRepoPath 分支校验、缺省 worktree 创建、Worker 提示词和阶段事件记录实际代码目录
- 追加：当历史映射携带 `localRepoPath` 但该目录当前分支与 `branchName` 不一致时，Agent 会记录原因并优先基于该本地仓库创建分支固定 worktree，复用原项目 Git 配置和凭据；只有无法自动创建 worktree 时才失败。

## [2026-06-16] INGEST-CODE | 工单保存接口非阻塞与按钮防重复提交

- 触发：用户反馈工单编辑弹窗保存响应慢，接口响应前保存按钮仍可重复点击，并要求接口异步化避免阻塞其他接口。
- 架构层：工单域 / Web 控制台 / FastAPI 事件循环 / 工单新增编辑保存链路
- 创建的页面：`web/public/docs/2026-06-16-ticket-save-nonblocking-submit-lock.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `web/src/views/ticket/index.vue` -> 新增编辑保存线程池调度与弹窗提交态说明

## [2026-06-16] INGEST-CODE | 工单多维表格邮箱同步幂等优化

- 触发：用户要求外部推单入库时，如果多维表格邮箱之前已经成功同步过则不要每次重复同步，并确认推送和拉取是否都由配置控制。
- 架构层：工单域 / 外部同步链路 / 多维表格邮箱补齐 / 内网远端拉取
- 创建的页面：`web/public/docs/2026-06-16-ticket-bitable-email-sync-idempotent.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` / `server/tests/test_ticket_sync_mapping_boundary.py` -> 多维邮箱同步成功标记与推拉配置边界说明

## [2026-06-16] INGEST-CODE | 日志下载与工单同步接口非阻塞修复

- 触发：用户反馈日志拉取列表点击归档地址、原始压缩包和重新下载会导致 FastAPI 服务卡住，并要求检查外部推送、内网拉取等高频工单接口。
- 架构层：工单域 / 日志拉取 / 外部同步链路 / FastAPI 事件循环
- 创建的页面：`web/public/docs/2026-06-16-ticket-log-pull-download-nonblocking.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `web/src/views/ticket/index.vue` / `web/src/views/ticket/logPullRecord/index.vue` -> 浏览器直链下载与同步服务线程池边界说明

## [2026-06-16] INGEST-CODE | 工单详情顶部描述布局优化

- 触发：用户反馈工单详情弹窗顶部详情表格中描述过长会撑变形，灰色关键字列换行会抬高短信息行；随后要求描述自动展示全部内容，并将原文和翻译分开展示、支持手动翻译。
- 架构层：工单域 / Web 控制台 / 工单详情弹窗 / 轻量 AI 翻译
- 创建的页面：`web/public/docs/2026-06-16-ticket-detail-summary-description-layout.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`ticket_controller.py` / `ticket_service.py` / `ticket.js` / `ticket/index.vue` -> 详情顶部基础信息表格、描述独立行和手动翻译入口

## [2026-06-16] INGEST-CODE | 工单 stepReason 排查过程评论同步

- 触发：用户要求将飞书 webhook 的 `stepReason` 大文本拆分为工单评论，并支持幂等、内网同步、本地评论不被覆盖和评论附件预留。
- 架构层：工单域 / 外部同步链路 / 评论模型 / 内网远端拉取
- 创建的页面：`web/public/docs/2026-06-16-ticket-step-reason-comment-sync.md`
- 创建的 SQL：`server/sql/20260616_ticket_comment_sync_source.sql`
- 更新的页面：`web/public/docs/update_history.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 变更传播链：`ticket_controller.py` / `ticket_sync_service.py` / `ticket_service.py` / `ticket_dao.py` / `ticket_do.py` / `ticket_vo.py` -> stepReason 评论幂等同步说明

## [2026-06-16] INGEST-CODE | 工单同步重启恢复与远端拉取重试修复

- 触发：用户反馈服务重新部署/异常重启后同步状态可能不对，远端推送可更新但内部拉取后内部数据未更新。
- 架构层：工单域 / 外部同步链路 / 内网远端拉取 / 发布状态恢复
- 创建的页面：`web/public/docs/2026-06-16-ticket-sync-restart-retry-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`web/public/docs/ticket-sync-automation.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/dao/ticket_dao.py` -> 工单同步发布状态、pending 租约与远端拉取重试说明

## [2026-06-16] INGEST-CODE | 日志拉取下载来源与 POS 列表区分

- 触发：用户要求日志拉取管理页下载优先本服务文件、缺失再走原始路径；工单详情页归档地址与原始压缩包分别下载；详情列表增加商家、门店、POSID。
- 架构层：工单域 / 日志拉取 / 下载来源 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-16-ticket-log-pull-download-source-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`ticket_log_pull_service.py` / `ticket_controller.py` / `ticket.js` / `ticket/index.vue` / `logPullRecord/index.vue` -> 下载来源参数与详情页日志拉取列表展示

## [2026-06-16] INGEST-CODE | 日志拉取弹窗布局与通知修复

- 触发：用户要求日志拉取弹窗商家/门店/POSID 自动铺满整行，按数据类型切换 `modifyTime/path`，时间方式仅切割日志时显示，默认本地保存，并修复通知配置不生效。
- 架构层：工单域 / 日志拉取 / Web 控制台 / 推送通知
- 创建的页面：`web/public/docs/2026-06-16-ticket-log-pull-dialog-layout-notify-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 变更传播链：`LogPullConfigFields.vue` / `LogPullNotifyConfigFields.vue` / `ticket_log_pull_service.py` -> 日志拉取提交参数清洗与结果通知

## [2026-06-16] INGEST-CODE | 工单编辑历史模块与人员名称保留

- 触发：用户反馈编辑页所属模块与当前项目模块不匹配时应原样显示/保存；1线人员和内部负责人不应重复显示 ID 选择与名称输入，无法匹配用户时应保留原始名称。
- 架构层：工单列表 / 工单编辑表单 / 工单关系字段解析
- 更新的页面：`web/public/docs/update_history.md`、`web/public/docs/2026-06-16-ticket-classification-statistics-fields.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`web/src/views/ticket/index.vue` / `UserSelect.vue` / `ticket_service.py` -> 历史模块文本保留 / 人员名称单控件回显与保存

## [2026-06-16] INGEST-CODE | 工单编辑模块回填与工单类型展示修复

- 触发：用户反馈工单列表中编辑保存后模块显示为空，且工单类型编辑前显示像所属模块、编辑后才正确。
- 架构层：工单列表 / 工单编辑表单 / 分类统计字段展示
- 更新的页面：`web/public/docs/update_history.md`、`web/public/docs/2026-06-16-ticket-classification-statistics-fields.md`、`entities/services/ticket-domain.md`、`log.md`
- 变更传播链：`web/src/views/ticket/index.vue` -> 编辑回填模块保护 / 提交前模块名称补齐 / 工单类型不回退旧分类

## [2026-06-16] INGEST-CODE | 工单分类统计独立字段与可视化枚举配置

- 触发：用户要求按 `D:\xj\Documents\工单分类统计设计.txt` 实现工单分类统计拆维，并将统计状态/枚举设计为可配置且可视化配置。
- 架构层：工单域 / 工单统计 / 同步自动化配置 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-16-ticket-classification-statistics-fields.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`entities/enums/ticket-enums.md`、`log.md`
- 变更传播链：`ticket.sync.automation.statClassification` -> 工单表独立统计字段 -> 工单列表/流转/RCA/统计页展示

## [2026-06-16] INGEST-CODE | 修复工单 pending 候选窗口导致内网拉取为空

- 触发：用户反馈 2026-06-16 上午 10 点后公网能接收推送，但内网拉不到新增数据
- 架构层：工单域 / 外部同步 / 内网远端拉取
- 创建的页面：无
- 更新的页面：`docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/dao/ticket_dao.py` -> 工单外部同步与内网拉取流程
- 总共涉及页面：2

## [2026-06-15] INGEST-CODE | 远端拉取状态与内部负责人映射修复

- 触发：用户反馈内网拉取公网工单后状态仍显示公网原始文案，且公网有内部负责人但内网缺失。
- 架构层：工单域 / 外部同步链路 / 远端拉取入库
- 创建的页面：`web/public/docs/2026-06-15-ticket-remote-pull-status-owner-mapping.md`
- 更新的页面：`web/public/docs/update_history.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` -> 远端拉取状态与内部负责人映射说明
- 总共涉及页面：4

## [2026-06-15] INGEST-CODE | 工单协同追问触发 AI 修复

- 触发：用户反馈工单详情页 `协同/AI` 中追问有保存输入内容，但没有发起 AI 分析
- 架构层：工单域 / AI Worker 编排 / 前端详情页
- 创建的页面：`web/public/docs/2026-06-15-ticket-message-run-ai-trigger-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_service.py` / `web/src/views/ticket/index.vue` -> 工单协同追问触发 AI 说明
- 总共涉及页面：4

## [2026-06-15] INGEST-CODE | 工单 AI 整包日志摘要优化

- 触发：用户询问几十 MB 日志是否完整给 AI 分析，担心 token 消耗过高。
- 架构层：client_new Agent / 工单 AI 分析 / 日志整包处理
- 创建的页面：`web/public/docs/2026-06-15-ticket-ai-log-digest-optimization.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`client_new/services/ticket_ai_analysis_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单 AI 日志整包摘要说明
- 总共涉及页面：4

## [2026-06-15] INGEST-CODE | Agent Codex CLI 执行链路修复

- 触发：用户反馈 Windows Agent 安装 Codex 桌面应用后，工单 AI 分析误用桌面应用 `codex.exe`、弹出 cmd 窗口，且账号并发限制错误被业务日志污染。
- 架构层：client_new Agent / 工单 AI 分析 / Codex CLI 执行
- 创建的页面：`web/public/docs/2026-06-15-agent-codex-cli-runtime-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`client_new/services/ticket_ai_analysis_service.py` / `client_new/model/config.py` -> Agent Codex CLI 执行修复说明
- 总共涉及页面：4

## [2026-06-15] INGEST-CODE | 日志拉取重新拉取参数恢复兼容

- 触发：用户反馈工单详情页日志拉取记录点击“重新拉取”时报“当前记录缺少可重新拉取的原始参数”。
- 架构层：工单域 / 日志拉取 / 历史记录兼容
- 创建的页面：`web/public/docs/2026-06-15-ticket-log-pull-retry-payload-fallback.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` -> 重新拉取参数恢复说明
- 总共涉及页面：4

## [2026-06-15] INGEST-CODE | API Key 使用审计非阻断处理

- 触发：用户反馈远端推单偶发 MySQL 2013，堆栈显示失败点为 API Key 鉴权阶段更新 `sys_api_key.last_used_ip/last_used_time`。
- 架构层：认证鉴权 / API Key / 工单外部同步入口
- 创建的页面：`web/public/docs/2026-06-15-api-key-usage-audit-nonblocking.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_admin/service/api_key_service.py` -> API Key 使用审计非阻断说明
- 总共涉及页面：3

## [2026-06-15] INGEST-CODE | 工单动态工作流状态与远端模块同步修复

- 触发：用户反馈远端推送 `ticketModle` 变化未正确更新，以及工作流新增/修改状态后工单流转无法选择新增状态。
- 架构层：工单域 / 外部同步链路 / 工作流流转 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-15-ticket-workflow-dynamic-status-and-remote-module.md`
- 更新的页面：`web/public/docs/update_history.md`、`entities/services/ticket-domain.md`、`flows/ticket-workflow-routing.md`、`flows/ticket-external-sync-flow.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_sync_service.py` / `web/src/views/ticket/index.vue` -> 工单动态状态与远端模块同步文档
- 总共涉及页面：6

## [2026-06-15] INGEST-CODE | 新增专题工单会话状态统计定时任务

- 触发：用户要求根据 `D:\xj\Downloads\topic_ticket_stats.py` 将内部逻辑实现在当前项目的定时任务中，并通过任务参数配置所需信息。
- 架构层：工单域 / 任务调度 / 飞书群消息统计
- 创建的页面：`web/public/docs/2026-06-15-ticket-topic-stats-scheduler.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_topic_stats_service.py` / `server/module_task/scheduler_maintenance.py` -> 专题统计定时任务文档
- 总共涉及页面：3

## [2026-06-12] INGEST-CODE | 工单群消息@人补强（模板别名 + 人员对象邮箱解析）

- 触发：用户要求外部推单/远端拉取发群时，按模板决定是否 @ 报告人与当前责任人，并通过邮箱查询飞书 `open_id` 稳定 @ 人。
- 架构层：工单域 / 外部同步链路 / 飞书通知
- 创建的页面：`web/public/docs/2026-06-12-ticket-group-mention-template-and-person-email-compat.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_sync_notify_service.py` -> 工单通知链路文档
- 总共涉及页面：3

## [2026-06-12] INGEST-CODE | 自动群推送状态条件改为可视化配置

- 触发：用户要求将自动群推送的状态判断从后端写死逻辑改为可视化配置，并确认外部推单/远端拉取都生效且不影响手动推送。
- 架构层：工单域 / 同步自动化配置 / 群消息通知
- 创建的页面：`web/public/docs/2026-06-12-ticket-group-auto-push-status-condition-config.md`
- 更新的页面：`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` / `web/src/views/ticket/syncAutomation/index.vue` -> 工单同步配置文档
- 总共涉及页面：4

## [2026-06-11] INGEST-CODE | 修复外部推单秒级重复导致群消息重复发送

- 触发：用户反馈外部同工单短时间重复推送时，群消息仍会重复发送，要求“收到后立即判重”。
- 架构层：工单域 / 外部同步链路 / 群消息通知
- 创建的页面：`web/public/docs/2026-06-11-ticket-external-rapid-duplicate-dedup-lock.md`
- 更新的页面：`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` -> 工单同步与群推送幂等文档
- 总共涉及页面：4

## [2026-06-11] INGEST-CODE | 修复按人催办过滤公式导致飞书参数异常

- 触发：用户反馈“按人催办通知”一旦填写过滤公式，调用飞书接口即报参数异常。
- 架构层：工单域 / 飞书通知 / 多维表格查询
- 创建的页面：`web/public/docs/2026-06-11-person-reminder-filter-formula-fix.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_notify_service.py` -> 工单通知链路文档
- 总共涉及页面：3

## [2026-06-10] INGEST-CODE | AI配置中心默认提示词补齐（自动分类/日志参数提取）

- 触发：用户反馈 AI 配置中心“自动分类提示词、日志参数提取提示词”默认无法选择，要求系统默认插入可选模板，内容可为空以便后续填写。
- 架构层：系统管理 / AI配置中心 / 提示词模板
- 创建的页面：`web/public/docs/2026-06-10-ai-config-default-common-prompts.md`
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_admin/service/ai_prompt_template_service.py` / `server/module_admin/service/ai_config_service.py` -> AI配置中心文档
- 总共涉及页面：3

## [2026-06-10] INGEST-CODE | 工单通知补强（优先级分流 + 汇总统计 + 统一飞书凭证）

- 触发：用户提供“工单通知相关”需求，要求补齐优先级分流发群、按人催办、定时汇总统计、统一 app_id/app_secret 与配置可视化。
- 架构层：工单域 / 飞书通知 / 任务调度 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-10-ticket-notify-routing-and-summary.md`
- 更新的页面：`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_notify_service.py` / `server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/entity/vo/ticket_vo.py` / `server/module_task/scheduler_maintenance.py` / `web/src/views/ticket/syncAutomation/index.vue` / `web/src/api/ticket/ticket.js` -> 工单域知识页
- 总共涉及页面：4

## [2026-06-10] INGEST-CODE | 修复日志拉取列表 modify_time 字段异常

- 触发：用户反馈工单列表页报错 `'TicketLogPullRecord' object has no attribute 'modify_time'`
- 架构层：工单域 / 日志拉取
- 创建的页面：无
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-06-10] INGEST-CODE | 修复日志拉取弹窗关联工单回填缺失

- 触发：用户反馈日志拉取弹窗中关联工单后，商家ID/门店/POS未自动回填。
- 架构层：工单域 / 日志拉取 / Web 控制台
- 创建的页面：无
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/views/ticket/index.vue` / `web/src/views/ticket/logPullRecord/index.vue` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `server/modules/ticket/service/ticket_log_pull_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-06-10] INGEST-CODE | 工单自动拉日志门槛 + 自动分类 + 日志弹窗回填

- 触发：用户要求自动拉日志必须参数齐全才执行，并新增工单自动分类能力（含批量重跑），同时增强日志拉取弹窗回填与“日志成功后版本号自动回填”。
- 架构层：工单域 / 外部同步链路 / 轻量 AI 配置中心 / Web 控制台
- 创建的页面：`web/public/docs/2026-06-10-ticket-auto-logpull-and-auto-category.md`
- 更新的页面：`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_light_ai_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/entity/vo/ticket_vo.py` / `server/module_admin/service/ai_config_service.py` / `server/module_admin/entity/vo/ai_config_vo.py` / `web/src/views/system/aiconfig/index.vue` / `web/src/views/ticket/index.vue` / `web/src/views/ticket/logPullRecord/index.vue` / `web/src/components/ticket/LogPullConfigFields.vue` / `web/src/api/ticket/ticket.js` -> 工单域知识页
- 总共涉及页面：4

## [2026-06-10] INGEST-CODE | 工单通知系统（群消息推送 + 按人催办）落地

- 触发：用户要求基于飞书多维表格按人催办、支持工单群消息推送、并将同步链路翻译开关收敛到清晰配置。
- 架构层：工单域 / 外部同步链路 / 飞书通知 / 任务调度 / Web 控制台
- 创建的页面：无
- 更新的页面：`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_sync_notify_service.py` / `server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `server/module_task/scheduler_maintenance.py` / `web/src/views/ticket/syncAutomation/index.vue` / `web/src/views/system/aiconfig/index.vue` -> 工单域知识页
- 总共涉及页面：3

## [2026-06-10] INGEST-CODE | 摄入工单同步“统一提取 + 半合并AI调用”链路

- 触发：用户要求将工单同步中的标题总结、分类整理、日志参数提取尽量合并为一次轻量 AI 调用，翻译保留独立调用；并新增日志参数提取配置能力
- 架构层：工单域 / 轻量AI配置中心 / 同步自动化
- 创建的页面：无
- 更新的页面：`docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_light_ai_service.py` / `server/modules/ticket/service/ticket_sync_service.py` / `server/module_admin/service/ai_config_service.py` / `server/module_admin/entity/vo/ai_config_vo.py` / `web/src/views/system/aiconfig/index.vue` -> 工单域知识页
- 总共涉及页面：5

## [2026-06-09] INGEST-CODE | 修复日志拉取弹窗门店联动不重新查询

- 触发：用户反馈在日志拉取弹窗中输入或选择商家后，门店下拉没有只显示对应商家的门店。
- 架构层：工单域 / 日志拉取 / Web 控制台
- 创建的页面：无
- 更新的页面：`web/public/docs/ticket-log-pull-design.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `web/src/api/ticket/ticket.js` / `web/src/components/ticket/LogPullConfigFields.vue` -> 工单域知识页
- 总共涉及页面：3

## [2026-06-09] INGEST-CODE | 修复门店配置列表分页数据读取层级错误

- 触发：用户反馈门店配置页面查询后后端已返回数据，但前端列表不显示。
- 架构层：工单域 / 日志拉取 / Web 控制台
- 创建的页面：无
- 更新的页面：`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/views/ticket/logPullRecord/index.vue` -> 工单域知识页
- 总共涉及页面：2

## [2026-06-09] INGEST-CODE | 修复门店配置导入误去重与大文件导入卡顿

- 触发：用户反馈 `/ticket/log-pull/store-configs/import` 上传 3K 门店配置后只剩少量记录，同时导入期间影响其他服务可用性。
- 架构层：工单域 / 日志拉取 / 门店配置导入 / 知识库同步
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/ticket-log-pull-design.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/dao/ticket_log_pull_dao.py` -> 工单域知识页
- 总共涉及页面：4

## [2026-06-09] INGEST-CODE | 摄入日志拉取门店下拉的 org_no 语义

- 触发：用户反馈日志拉取弹窗里的门店下拉不友好，需要支持按 `org_no`、`sap_org_no` 和门店名称搜索，并且实际提交值应使用 `org_no`
- 架构层：工单域 / 日志拉取 / 前端联动选择
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/ticket-log-pull-design.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `server/modules/ticket/entity/do/ticket_log_pull_do.py` / `web/src/components/ticket/LogPullConfigFields.vue` / `web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：5

## [2026-06-05] INGEST-CODE | 日志拉取新增门店配置导入与项目商家映射

- 触发：用户要求给日志拉取页面增加门店信息导入入口，支持增量/覆盖导入，并补充项目到商户编号的映射和链路日志。
- 架构层：工单域 / 日志拉取 / Web 控制台 / 知识库同步
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/ticket-log-pull-design.md`、`web/public/docs/update_history.md`、`log.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/entity/do/ticket_log_pull_do.py` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/dao/ticket_log_pull_dao.py` / `web/src/views/ticket/logPullRecord/index.vue` / `web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-31] INGEST-CODE | 工单外部同步与内网拉取链路落地

- 触发：用户需要双环境部署下的工单同步能力，要求知道哪些数据已被某个内网系统拉取过，并在同步后自动识别归属信息、匹配类似工单、按条件串联日志拉取与 AI 分析，同时记录执行失败步骤。
- 架构层：工单域 / 外部系统集成 / 自动化链路 / 系统参数配置
- 创建的页面：`flows/ticket-external-sync-flow.md`
- 更新的页面：`entities/services/ticket-domain.md`、`index.md`、`log.md`、`web/public/docs/ticket-sync-automation.md`、`web/public/docs/update_history.md`
- 创建的双向链接：2 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_sync_service.py` / `server/modules/ticket/dao/ticket_dao.py` / `server/modules/ticket/entity/vo/ticket_vo.py` / `server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/perms.py` -> `wiki/flows/ticket-external-sync-flow.md` -> `wiki/entities/services/ticket-domain.md`
- 总共涉及页面：6

## [2026-05-31] INGEST-CODE | 日志拉取页面商家门店改为参数配置联动下拉

- 触发：用户要求日志拉取页面的商家、门店改为可配置并沿用现有服务端参数配置，且商家与门店联动。
- 架构层：工单域 / 日志拉取 / 系统参数配置 / Web 控制台
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`web/public/docs/ticket-log-pull-design.md`、`web/public/docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `web/src/api/ticket/ticket.js` / `web/src/views/ticket/logPullRecord/index.vue` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-29] INGEST-CODE | 定时任务新增线程/进程执行方式并拆分 Worker

- 触发：用户要求按任务配置选择线程或进程执行，并落地长期稳定方案，去掉业务层二级 spawn 子进程
- 架构层：任务调度域 / Celery Worker / 任务执行模型
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_job_models.py` / `server/module_task/celery_job_service.py` / `server/config/get_db.py` / `server/supervisord.conf` / `web/src/views/monitor/job/index.vue` / `web/src/views/qtr/job/index.vue` -> 任务调度域知识页
- 总共涉及页面：3

## [2026-05-29] INGEST-CODE | 临时统一 Celery 任务为线程内直执行

- 触发：用户要求先排除 Linux 下业务子进程 `spawn` 与 IPC 干扰，确认任务逻辑在线程直执行模式下是否正常
- 架构层：任务调度域 / Celery Worker / 任务执行模型
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_tasks.py` -> 任务调度域知识页
- 总共涉及页面：3

## [2026-05-29] INGEST-CODE | 修复 Windows 下 Celery 业务子进程导入失败

- 触发：用户在 Windows 开发环境执行定时任务时，Worker 已收到任务，但二级 `spawn` 子进程启动阶段报 `ModuleNotFoundError: No module named 'module_task'`
- 架构层：任务调度域 / Celery Worker / Windows 多进程导入路径
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_tasks.py` -> 任务调度域知识页
- 总共涉及页面：3

## [2026-05-29] INGEST-CODE | 修复定时任务子进程结果回传竞态

- 触发：用户反馈定时任务执行记录显示“子进程未返回结果”，但应用日志里没有异常堆栈
- 架构层：任务调度域 / Celery Worker / 子进程 IPC
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_tasks.py` -> 任务调度域知识页
- 总共涉及页面：2

## [2026-05-29] INGEST-CODE | 落地 AI 分析提示词分层设计

- 触发：用户要求直接落地“AI 分析提示词分层设计方案”，希望项目/模块拥有默认提示词，且提交分析时允许额外说明
- 架构层：工单域 / AI 提示词组装 / 前端提交弹窗
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_prompt_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` / `server/modules/ticket/service/ticket_service.py` / `web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：3

## [2026-05-28] INGEST-CODE | 调整工单 AI 仓库映射优先级到 Agent 本地配置

- 触发：用户指出工单 AI 仓库映射里的工作区根目录和本地仓库路径更像 Agent 本地配置，要求服务端改为非必填，并在 Agent 本地配置存在时始终以本地配置为准
- 架构层：工单域 / Agent 编排 / 新版客户端
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`client_new/services/ticket_ai_analysis_service.py` / `client_new/ui/pages/agent_page.py` / `web/src/views/ticket/aiRepoMapping/index.vue` -> 工单域知识页
- 总共涉及页面：3

## [2026-05-27] INGEST-CODE | 修复 Celery 任务长执行锁过期与失联状态恢复

- 触发：用户反馈 Celery Worker 异常后任务状态会一直停留在 running，且无法再次手动执行；另有 2 小时任务在 `lock_ttl_seconds=3600` 下执行到 1 小时后又被自动重复派发
- 架构层：任务调度域 / Redis 锁 / 运行态心跳 / 手动终止
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_tasks.py` / `server/module_task/celery_job_service.py` -> 任务调度域知识页
- 总共涉及页面：3

## [2026-05-27] INGEST-CODE | 调整 Celery 执行日志为启动写入、结束回填

- 触发：用户怀疑存在其他触发途径，希望能在任务执行中直接看到是谁触发、何时进入 running；现有执行日志只在任务完成后写入，导致运行中缺少数据库记录
- 架构层：任务调度域 / 执行日志生命周期
- 创建的页面：无
- 更新的页面：`entities/services/task-scheduler-domain.md`、`entities/data-models/task-core-models.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_task/celery_tasks.py` / `server/module_task/celery_job_service.py` -> 任务调度域知识页
- 总共涉及页面：3

## [2026-05-26] INGEST-CODE | 修复工单 AI 分析 WebSocket loop 归属错误

- 触发：用户先反馈工单 AI 分析失败后重试时任务长期停留在“进行中”，修复后又暴露出发起分析时报 `got Future attached to a different loop`
- 架构层：工单域 / Agent 编排 / 异步事件循环
- 创建的页面：`docs/2026-05-26-ticket-ai-analysis-future-threadsafe-result.md`
- 更新的页面：`entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：`server/module_qtr/service/agent_service.py` / `server/module_qtr/controller/agent_controller.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-26] INGEST-CODE | 修复 AI 分析期间 Agent 事件循环被阻塞导致断连

- 触发：用户反馈启动 AI 分析时 Agent 经常断开，怀疑是大文件占用连接过久，要求在不改数据流前提下定位根因并采用稳定方案处理
- 架构层：工单域 / Agent 编排 / 新版客户端
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`flows/ticket-automation-flow.md`、`docs/ticket_system_phase1.md`、`docs/update_history.md`
- 创建的双向链接：0 对
- 变更传播链：`client_new/services/ticket_ai_analysis_service.py` / `client_new/server/agent_server.py` / `server/module_qtr/controller/agent_controller.py` / `server/module_qtr/service/agent_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-22] INGEST-CODE | 摄入工单AI分析任务与仓库映射能力

- 触发：用户要求根据最终方案实现工单自动分析、调用 Codex Worker 回写结果，并增加版本/仓库/分支映射管理
- 架构层：工单域 / AI Worker 编排 / Web 控制台
- 创建的页面：`docs/2026-05-22-ticket-ai-analysis-final-solution.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`entities/enums/ticket-enums.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` / `server/modules/ticket/dao/ticket_ai_dao.py` / `server/modules/ticket/controller/ticket_controller.py` / `web/src/views/ticket/index.vue` / `web/src/api/ticket/ticket.js` -> 工单域知识页
- 总共涉及页面：5

## [2026-05-22] INGEST-CODE | 摄入工单表单与 AI 流程联动调整

- 触发：用户要求修复 TicketStatusHistory 序列化报错，并将工单号、版本号、仓库映射菜单和项目/模块联动纳入最终业务流程
- 架构层：工单域 / AI Worker 编排 / Web 控制台
- 创建的页面：`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/dao/ticket_dao.py` / `server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` / `web/src/views/ticket/index.vue` / `web/src/views/ticket/ai-repo-mapping/index.vue` -> 工单域知识页
- 总共涉及页面：5

## [2026-05-22] INGEST-CODE | 修复工单分析序列化与模块/路由联动兜底

- 触发：用户反馈提交分析仍报 `TicketStatusHistory` 序列化错误，且模块列表为空、AI 仓库映射路由需要改为驼峰路径
- 架构层：工单域 / HRM 测试管理域 / Web 控制台
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/dao/ticket_dao.py` / `server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` / `server/modules/ticket/perms.py` / `web/src/router/index.js` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI分析阶段日志与失败原因回写

- 触发：用户要求 AI 分析失败时能在系统日志里看到具体执行到哪一步、哪一步失败以及异常堆栈，数据库仅保留最后失败原因
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对

## [2026-05-22] INGEST-CODE | 修复 Windows 下 codex Worker 路径解析问题

- 触发：用户在 Windows 开发环境提交 AI 分析时，日志显示 `WinError 2`，服务进程找不到 `codex` 可执行文件
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI Worker 独立 CODEX_HOME 兜底

- 触发：用户继续反馈 AI 分析在 Windows 下因 Codex app-server 初始化和临时目录状态导致失败
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI Worker .env 优先加载规则

- 触发：用户要求 AI 分析优先读取 Codex 配置目录中的 `.env`，再回退到系统环境变量
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI Worker 排障日志增强

- 触发：用户继续排查 Windows 下 AI Worker 返回 `invalid_request_error`，需要对比终端与后台线程的运行差异
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI Worker 输出 schema 约束修复

- 触发：用户提供最新 stderr，确认 Codex 返回 `Invalid schema for response_format 'codex_output_schema'`
- 架构层：工单域 / AI Worker 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-22] INGEST-CODE | 摄入工单AI Agent 远程执行链路

- 触发：用户确认短期方案改为本地启动 agent，由服务端通过 WebSocket 调 agent 调用 Codex 并回传结果
- 架构层：工单域 / Agent 编排
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_ai_analysis_service.py` / `server/module_qtr/service/agent_service.py` / `server/module_qtr/controller/agent_controller.py` / `client_new/services/ticket_ai_analysis_service.py` / `client_new/server/agent_server.py` -> 工单域知识页
- 总共涉及页面：3

## [2026-05-22] INGEST-CODE | 摄入工单自动拉日志与自动AI联动

- 触发：用户要求新增工单时可同时配置是否拉日志、日志成功后是否自动AI，以及在日志拉取页补充自动AI Agent 选择
- 架构层：工单域 / 日志拉取 / Agent 编排 / 前端按需加载
- 创建的页面：`flows/ticket-automation-flow.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`docs/2026-05-22-ticket-form-and-ai-flow-update.md`、`wiki/index.md`
- 创建的双向链接：1 对
- 变更传播链：`server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/service/ticket_ai_analysis_service.py` / `web/src/views/ticket/index.vue` -> 工单自动化链路流程
- 总共涉及页面：5

## [2026-05-21] INGEST-CODE | 摄入工单日志实时重截查看改造

- 触发：用户要求在日志弹窗里默认查看入库内容，仅在查看原始文档时联动显示本次截取范围并支持按调整后的时间实时重截查看
- 架构层：工单域 / Web 控制台
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/controller/ticket_controller.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：1

## [2026-05-21] INGEST-CODE | 摄入工单日志提交弹窗与提示按钮改造

- 触发：用户要求把日志拉取提交区域改为弹窗，参数配置入口改为通用提示按钮，日志页只保留记录列表
- 架构层：工单域 / Web 控制台 / 通用组件
- 创建的页面：`docs/2026-05-21-ticket-log-submit-dialog-prompt-button.md`
- 更新的页面：`entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/components/PromptButton/index.vue` / `web/src/views/ticket/index.vue` / `web/src/main.js` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-21] INGEST-CODE | 摄入工单项目选项状态修复与公共项目管理说明

- 触发：用户反馈新增工单时项目/模块下拉为空，需要确认是否复用公共项目管理
- 架构层：工单域 / HRM 测试管理域
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-20-ticket-param-config-workflow-change.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_import_service.py` -> 工单域知识页
- 总共涉及页面：3

## [2026-05-21] INGEST-CODE | 摄入工单事件JSON安全序列化修复

- 触发：用户在按时间点提交日志时，工单事件写入因包含 datetime 导致 JSON 序列化失败
- 架构层：工单域
- 创建的页面：`docs/2026-05-21-ticket-event-data-json-safe.md`
- 更新的页面：`entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/dao/ticket_dao.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-21] INGEST-CODE | 修复日志拉取事件写入绕过 JSON 安全转换的问题

- 触发：用户反馈提交日志拉取任务仍然因 datetime 进入 event_data 而报错
- 架构层：工单域
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`、`docs/2026-05-21-ticket-event-data-json-safe.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` -> 工单域知识页
- 总共涉及页面：2

## [2026-05-21] INGEST-CODE | 摄入日志按时间范围完整入库与换行开关改造

- 触发：用户要求日志按时间范围完整入库，不要静默截断，并支持默认不换行查看
- 架构层：工单域 / Web 控制台
- 创建的页面：`docs/2026-05-21-ticket-event-data-json-safe.md`
- 更新的页面：`entities/services/ticket-domain.md`、`docs/ticket-log-pull-design.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` / `web/src/views/ticket/index.vue` / `server/modules/ticket/entity/vo/ticket_log_pull_vo.py` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-21] INGEST-CODE | 摄入工单日志前端解压展示改造

- 触发：用户说明后端仅返回压缩结果，要求前端在显示时自行解压
- 架构层：工单域 / Web 控制台
- 创建的页面：`docs/2026-05-21-ticket-log-content-decompress.md`
- 更新的页面：`entities/services/ticket-domain.md`、`docs/ticket-log-pull-design.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-21] INGEST-CODE | 摄入工单日志记录级重拉重下重截改造

- 触发：用户要求在日志拉取列表和详情页增加重新拉取、重新下载、重新截取功能
- 架构层：工单域 / Web 控制台
- 创建的页面：`docs/2026-05-21-ticket-log-retry-redownload-reextract.md`
- 更新的页面：`entities/services/ticket-domain.md`、`docs/ticket-log-pull-design.md`、`web/public/docs/ticket_system_phase1.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `web/src/views/ticket/index.vue` / `web/src/api/ticket/ticket.js` -> 工单域知识页
- 总共涉及页面：4

## [2026-05-20] INIT-CODE | 初始化 Wiki 基础结构

- 触发：用户执行 `$llm-wiki init`
- 架构层：知识库初始化
- 创建的页面：`overview.md`、`purpose.md`、`concepts/architecture-overview.md`、`entities/services/backend-application.md`、`entities/components/frontend-bootstrap.md`、`flows/http-api-entrypoint.md`、`schema.md`、`index.md`
- 更新的页面：无
- 创建的双向链接：13 对
- 变更传播链：`README.md`/`server/server.py`/`server/config/env.py`/`web/src/main.js` -> Wiki 总览与入口页
- 总共涉及页面：8

## [2026-05-20] INGEST-CODE | 摄入 client 与 client_new 模块

- 触发：用户要求摄入 `client/` 与 `client_new/` 模块
- 架构层：桌面客户端层
- 创建的页面：`concepts/desktop-client-architecture.md`、`entities/services/legacy-flet-client.md`、`entities/services/new-pyside-client.md`、`entities/components/legacy-client-bootstrap.md`、`entities/components/new-client-bootstrap.md`
- 更新的页面：`index.md`
- 创建的双向链接：10 对
- 变更传播链：`client/src/main.py`/`client/src/navigationMenu.py`/`client_new/main.py`/`client_new/ui/main_window.py` -> 客户端知识页
- 总共涉及页面：6

## [2026-05-20] INGEST-CODE | 摄入项目其余模块知识库

- 触发：用户要求完成项目中所有模块知识库创建
- 架构层：后端平台 / Web 控制台 / 旧版客户端 / 新版客户端
- 创建的页面：`concepts/module-landscape.md`、`entities/components/server-infrastructure.md`、`entities/services/admin-domain.md`、`entities/services/hrm-domain.md`、`entities/services/qtr-domain.md`、`entities/services/task-scheduler-domain.md`、`entities/services/ticket-domain.md`、`entities/components/web-shell.md`、`entities/services/web-feature-domains.md`、`entities/components/legacy-client-shell.md`、`entities/components/legacy-client-runtime.md`、`entities/services/legacy-client-features.md`、`entities/components/new-client-shell.md`、`entities/components/new-client-runtime.md`、`entities/services/new-client-services.md`、`entities/data-models/admin-core-models.md`、`entities/data-models/hrm-core-models.md`、`entities/data-models/task-core-models.md`、`entities/data-models/ticket-core-models.md`、`entities/enums/hrm-enums.md`、`entities/enums/ticket-enums.md`
- 更新的页面：`index.md`、`overview.md`、`purpose.md`
- 创建的双向链接：28 对
- 变更传播链：`server/` / `web/src/` / `client/src/` / `client_new/` -> 模块全景图与各域页面
- 总共涉及页面：24

## [2026-05-20] INGEST-CODE | 摄入工单项目/参数配置/流转路由改造

- 触发：用户要求将日志拉取地址与 Cookie 迁移到参数配置、工单归属改为测试项目/模块、状态流转支持默认处理人与通知预留
- 架构层：工单域 / HRM 测试管理域 / 系统参数配置
- 创建的页面：`flows/ticket-workflow-routing.md`
- 更新的页面：`entities/services/ticket-domain.md`、`entities/data-models/ticket-core-models.md`、`entities/enums/ticket-enums.md`、`index.md`
- 创建的双向链接：7 对
- 变更传播链：`server/modules/ticket/service/ticket_service.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `server/modules/ticket/controller/ticket_controller.py` / `web/src/views/ticket/index.vue` / `web/src/views/ticket/workflow/index.vue` -> 工单域知识页与流转流程页
- 总共涉及页面：5

## [2026-05-20] INGEST-CODE | 摄入工单日志弹窗与时间范围收紧改造

- 触发：用户要求将日志展示改为弹窗，日志时间范围必填，并且只读取 `*_pos.log*` 日志
- 架构层：工单域 / Web 控制台
- 创建的页面：无
- 更新的页面：`entities/services/ticket-domain.md`
- 创建的双向链接：0 对
- 变更传播链：`server/modules/ticket/entity/vo/ticket_log_pull_vo.py` / `server/modules/ticket/service/ticket_log_pull_service.py` / `web/src/views/ticket/index.vue` -> 工单域知识页
- 总共涉及页面：1

## [2026-10-08] FIX | App 运行日志串服泄漏 + 评论 @ 人弹窗化 + H5 开发跨域

- 问题一（运行日志串服）：内存环形缓冲全局共享不分服务，`readLoggerText` 在当前服务日志文件不存在/读取超时时降级返回全文——新加服务尚无日志文件时必然读到上一服务遗留的日志行。修复：内存行带归属（{file, line}，resolveLogFileName 纯逻辑化 H5 也可用），降级路径按当前服务过滤（readMemoryLinesOf），getLoggerStats 内存条数同口径；清空语义不变（全删）。注意：两个服务条目指向同一后端的不同地址时日志内容本就相同，属数据一致非串服。
- 问题二（@ 人残留+交互）：旧 pickMention 只删 `@` 单字符，`@` 与光标间搜索词残留（`@熊杰 xj`）。按用户要求弹窗化：输入 `@` 唤起独立弹窗（顶部搜索框+候选列表），搜索只在弹窗内进行，选中把 {@下标, 触发时光标} 整段替换为 `@姓名 ` 并关闭；取消后同位置 `@` 不再自动唤起（防输邮箱场景反复打扰），删除重输或重开评论弹层复位。
- 问题三（H5 跨域）：.env.dev 的 APP_ORIGINS 白名单不含任何 localhost 来源（wiki 记载的 5173 已不在），HBuilderX 运行 H5 端口不固定（8080/随机）无法枚举。修复：AppSettings 新增 app_origin_regex（默认空），CORS 中间件非空时传 allow_origin_regex；.env.dev 配 `^https?://(localhost|127\.0\.0\.1)(:\d+)?$` 并补回 5173 白名单；生产不配置仅走枚举。
- 验证：CORS 配置注入 + TestClient 预检端到端（localhost 任意端口 200 放行、外部来源 400 拒绝）；ruff 改动文件 6 错误经 stash 基线对比确认为存量 B019 零新增；app build:h5 通过。真机回归待做（日志串服复现、@ 弹窗软键盘层级、HBuilderX H5 登录）。
- 文档：用户说明 web/public/docs/mobile_app.md（评论 @ 人/运行日志服务隔离 + FAQ 两条）、更新记录 web/public/docs/updates/2026-10-08-app-log-scope-mention-popup-cors.md。

## [2026-10-24] FIX+FEATURE | App 日志清空"复活"根治 + 全局系统配置可视化（动态 CORS 热生效）

- 问题一（清空慢+复活）：clearLogger 先 flushLogger 等待在途落盘链（plus.io 回调丢失时卡满 5 秒单次 IO 超时）；等待超时后批次仍在后台且写入实际可能成功，把清空前旧日志写回文件（"清空了还能看到 2026-10-14 旧日志"的根因）。修复：引入清空代数 clearGeneration（doFlush 写入前后核对，批次中清空即丢弃剩余/补删刚写文件）、clearLogger 不再等待（代数自增作废在途批次+重置链）、删除失败重试一次并返回 {removed, failed}；页面清空按钮 loading/置灰，完成后自动 loadLogs 校验。
- 问题二（系统配置可视化）：新增「系统管理-系统配置」（system:globalConfig:list/edit，菜单经 perms.py 代码注册零 SQL；sys.global.* 种子键 ensure_param_config_rows 启动幂等补齐，未配置回退 env）。首批：跨域白名单/来源正则、验证码、注册、同时登录、IP 归属地。跨域重写为 DynamicCorsMiddleware（Redis 优先 > env 快照；进程内 30s 缓存；预检 204/拒绝 400 回显 Allow-Headers；Redis 故障/非法正则回退 env；行为对齐 CORSMiddleware）；同时登录三处读取点（login_controller/login_service.get_current_user 热路径/verify_2fa_controller）与 log_annotation IP 归属地改动态读取。
- 验证：动态 CORS 九场景端到端（TestClient+模拟 Redis）全符合预期；GlobalConfigService 纯逻辑（布尔解析/来源与正则校验/camelCase 契约/缓存优先回退）；ruff 零新增（存量 6 个 stash 基线确认，server.py I001 已 fix）；import server 通过；app build:h5 通过；web build:prod 被存量问题阻塞（unidata 引用未安装的 sql-formatter，建议补 package.json），新增 web 文件 node --check 语法通过。
- 风险：跨域 30s 收敛窗口多 worker 短暂不一致；同时登录切换期间部分端需重登；清空防复活未真机回归。
- 文档：用户说明 web/public/docs/global_config.md（新增）、home.md 导航、mobile_app.md（清空交互）；更新记录 web/public/docs/updates/2026-10-24-app-log-clear-global-config.md。

## [2026-10-24] FIX | App 运行日志存储底座重写（plus.io 文件 → uni storage 键值存储）

- 真机复测仍复现：清空卡 5 秒、旧日志清理不掉、其他服务历史数据可见且混在一起。根因定位为存储底座：plus.io 文件 API 在真机三类系统性缺陷（回调丢失→卡满 5 秒超时；写入句柄锁死→remove 持续占用失败；remove 不可靠+失败静默→文件残留照常读取），前两轮（清空代数/删除重试/内存归属过滤）只解决竞态与归属，底座不稳无法根治；另有"按服务名分文件"的重名混写盲区。
- 方案（用户确认：清空全部 + 保留历史服务回看）：存储层重写为 uni 键值存储（同步原子）——applog_data_<scopeId>（服务日志文本，20 万字符上限环形减半）+ applog_meta_<scopeId>（name/host/updatedAt 供切换下拉）；服务隔离改按地址哈希 scopeIdOf（与 storage.js 作用域同算法，已导出），修正重名混写；删除全部 plus.io 异步设施（超时包装/落盘链/清空代数），flush/读取/清空全同步——清空毫秒级必成功、读取永不挂起；行归属快照（scopeId/name/host）保证切服后旧批次写对归属；旧 _doc/logs/ 目录启动一次性 removeRecursively 迁移清理；H5 端顺带获得真实落盘。
- 页面：app-log.vue 文件切换改服务切换（服务名（域名）标签）、统计改字符占用、清空语义=全部服务（确认弹窗明确）、loading/置灰与完成自动刷新保留。
- 验证：build:h5 通过；旧标识符残留 grep 自查为零（plus.io 仅存于迁移函数/注释）；循环依赖自查无环（logger→storage→server-event）；语义走查确认清空/隔离/归属路径。真机回归项：清空毫秒级、清后列表即空、服务重名隔离、H5 落盘。
- 文档：web/public/docs/mobile_app.md（运行日志章节）、updates/2026-10-24-app-log-clear-global-config.md（追加二）已同步。

## [2026-10-24] FIX+FEATURE | 系统配置页回显空白修复 + B 类 5 键迁入（注册默认值/黑名单/初始密码）

- 回显空白根因：ResponseUtil.success(model_content=...) 把 Pydantic 字段平铺到响应顶层（无 data 包裹），web 拦截器 Promise.resolve(res.data)、页面读 res.data.xxx 恒 null。修复：GET 改 success(data=result.model_dump(by_alias=True))。教训：本项目 ResponseUtil 的 model_content 语义是"顶层平铺"，结构化数据要用 data 传。
- B 类 5 键迁入系统配置页（用户确认）：registerDefaultDeptId/RoleIds/PostIds、sys.login.blackIPList、sys.user.initPassword 加入 GlobalConfigKey/Model/GET 组装/保存 upsert/启动种子（此前仅在 apitest.sql 全量初始化落库，dev 运行库不补齐——"dev 库配置不全"的实例）；页面新增「注册与账号初始化」分组。读取方（注册流程/黑名单校验）本就走 Redis 缓存，保存后热生效。
- 盘点发现：blackIPList 代码实际为逗号分隔精确匹配（SQL 备注的";分隔、*通配/网段"未实现，页面说明按实际口径）；sys.user.initPassword 后端无消费方（用户管理新增页 initPassword ref 恒 undefined，历史断链），配置值待接回后生效。
- 验证：model_dump(by_alias) 序列化与回显实测（全新库回退种子口径/已保存值回显正确）；ruff 通过；import server 通过；前端语法与模板引用一致性通过。
- 文档：web/public/docs/global_config.md（新增 5 项说明 + 注意事项 + 更新记录）、updates 同文件追加、wiki log 同步。

## [2026-10-24] FEATURE | 桌面设置入口（存储+比对双 Tab）与统计时间口径可视化

- 背景：hrm.desktop.compare.default（12 字段比对管线 JSON）只能参数页手编，记不住字段用途；ticket.statistics.time.config（统计默认时间口径）只有 GET 读取无保存入口。用户确认两键就近可视化：比对默认进桌面用例页、统计口径进统计页，均不进系统配置页、不建独立测试配置页。
- 桌面：storage-config 与新 compare-config（GET/PUT，service get/save_compare_config_services 对齐 storage 模式）统一新权限 hrm:desktopCase:config（独立于用例编辑），工具栏「截图存储」升级「桌面设置」弹窗双 Tab（截图存储原内容 + 比对配置 12 字段表单带 tooltip 与三层覆盖说明）；perms.py 注册。
- 统计：PUT /ticket/statistics/time-config（新权限 ticket:statistics:timeConfig，TicketStatisticsTimeConfigModel 接口校验 + TicketStatisticsTimeUtil.save_config normalize 兜底 upsert，DAO 直查库保存即生效），统计页「时间口径」弹窗（模式联动 + 保存后重拉口径刷新统计）。
- 验证：权限注册自检、camelCase 序列化、模型校验拦截与 normalize 兜底实测；ruff 零新增（stash 基线对比，注意行号偏移导致 comm 误报需按行内容复核）；import server 通过；前端 4 文件语法检查通过。
- 遗留：动态键治理（browser.session/runtime.profile 迁独立表+过期）另行排期；桌面用例模块整体文档缺失。
- 文档：web/public/docs/desktop_case_settings.md（新增）、ticket_statistics.md 3.2 节、home.md 导航、updates 同文件追加。

## [2026-10-24] FEATURE | App 登录失效/退出统一落服务选择页（不再被困登录页）

- 问题：401 兜底 reLaunch 登录页清空页面栈 → 登录页栈深 1、返回按钮不显示、物理返回键退应用，用户被强制登录失效的服务。用户期望回到服务选择页（最基础页面）切换其他服务。
- 方案（用户确认：401 清条目快照 + 冷启动落设置面板）：统一"服务选择是最基础页面"模型——① request.js redirectToLogin：clearAuth 后新增 markServerLoggedOut（清当前服务条目凭证快照，设置面板即时显示"未登录"，失效 token 不残留误导切换），reLaunch 落 /pages/index/index?panel=settings，toast 改"可重新登录或切换服务"；② App.vue onLaunch 未登录落设置面板；③ mine.vue 退出登录同落点+快照清理；④ index.vue：onLoad 解析 ?panel=（HOME_PANELS 白名单校验，bootstrap 时优先于云端默认页面）、未登录锁定——菜单收敛仅"设置"+激活面板锁定 settings+不做 bootstrap（默认页面逻辑未登录会 401 循环），登录成功 reLaunch 页面重建走正常初始化；⑤ verify-2fa 取消无 token 分支 reLaunch 登录页（重建栈深 1 死胡同）改 navigateBack。
- 既有能力零改动复用：panel-settings 条目"未登录"文案兜底、切换实测/未登录询问去登录/可取消链路、登录页返回按钮与"取消恢复原服务"（登录页现在只从设置面板 navigateTo 进入，栈深>1 天然可返回）。
- 验证：build:h5 通过；grep 终检三处落点全部 ROUTE_HOME_PANEL_SETTINGS；未登录锁定分支不做 bootstrap 防 401 循环；真机回归项：401 后面板显示未登录/切服务免登录/2FA 取消返回链/冷启动落面板。
- 文档：web/public/docs/mobile_app.md（登录失效/切换账号/退出登录/版本范围）、updates/2026-10-24-app-session-expired-to-settings.md。

## [2026-10-24] FIX | 未登录锁定设置面板服务列表空白的时序 bug（上一条 FEATURE 的当日复测修复）

- 现象：初始进入是"没有服务的服务切换页"，点菜单再选设置后原有多服务才出现；登录页返回后也可能空白。用户怀疑新增了空页面——实为同一 panel-settings 实例，数据初始化被跳过。
- 根因：设置面板无 onMounted 自加载（serverList 初始空数组，完全依赖宿主激活时调 reload）；未登录锁定分支先赋值 activePanel='settings' 再调 switchPanel('settings')，后者因目标 key 已是当前面板走早退分支（跳过 await nextTick）；而 onShow 早于页面首次渲染——面板未挂载、ref 为 null，reload 被跳过 → 列表空白。点菜单再选设置时面板已挂载，同一早退分支的 reload 才真正执行。
- 修复：锁定分支不调 switchPanel，改为 nextTick 后显式 notifyPanelShow('settings')（reload 纯读本地存储幂等）+ 延迟 80ms 二次兜底个别端渲染批次更晚。build:h5 通过。
- 教训：宿主"先赋值 activePanel 再 switchPanel 同 key"是早退陷阱——早退分支隐含"面板已挂载"假设，onShow（早于首次渲染）场景不成立；必须发生的面板数据初始化应显式等渲染完成后再调用，不依赖 switchPanel 分支语义。

## [2026-10-24] FIX | 未登录锁定态两处交互缺陷（菜单残留/失效服务点击无反应）

- 问题1：锁定态下在设置面板免登录切换到其他服务（凭证有效）→ onServerSwitched 未重建菜单 → 左上角只剩"设置"。修复：onServerSwitched 开头补 buildVisiblePanels()（登录成功路径走 reLaunch 重建+onShow 重建故不受影响，仅面板内免登录切换路径漏）。
- 问题2：handleSwitch 首行"点击当前服务直接 return"——401 后当前服务快照已清（显示未登录）但仍是激活服务，点击无任何反应。修复：当前服务+无凭证也弹"去登录"询问（取消留面板）；当前服务+有凭证仍直接返回。
- 连带：锁定态点无凭证服务取消后 restoreServer emit switched → 宿主切工单面板 → 未登录 401 又被踢回设置面板绕圈。修复：恢复目标无有效凭证时只 refreshList 不通知宿主。
- 教训：加"状态锁定"分支时要遍历该状态下所有可达交互路径（切换成功/取消/点击当前项），确认每条路径出口状态（菜单/面板/会话）自洽。
- 验证：build:h5 通过。文档：updates/2026-10-24-app-session-expired-to-settings.md 修复记录二。

## [2026-10-24] FIX+FEATURE | App 头部头像响应式化与图片头像支持

- 问号根因：page-header 的 avatarChar 是无响应式依赖的 computed（内部读 uni storage），挂载时求值一次永久缓存；宿主单容器化后 page-header 常驻（登录/切服不重建），用户信息变化不触发重算——冷启动未登录是新增常态，历史问题显性化。
- 修复+增强：用户名/头像改 props 传入（page-header 移除 storage 依赖），宿主 index.vue 维护 userDisplay 并在 onShow 两分支 + onServerSwitched 刷新；支持图片头像（/getInfo user.avatar 为 /profile 静态相对路径，FastAPI StaticFiles 匿名可访问，拼当前服务基址；<image> aspectFill 圆形，@error 回退首字符，URL 变化重置失败标记）；header-right 加 padding-right: 20rpx 不贴右缘。
- 验证：build:h5 通过；grep 自查 props/宿主传参匹配、无 storage 残留。真机回归：登录后首字符/头像、切服头像跟随、头像 404 回退。
- 文档：updates/2026-10-24-app-header-user-avatar.md。

## [2026-10-25] FEATURE | 日志拉取商家清单与参数示例可视化（ticket.logPull.vendors / parameterExamples）

- 背景：两键（发起拉取的商家下拉来源 / 参数示例选择器数据源）只有启动种子与 options 读取，无保存入口；用户确认入口放日志拉取记录页。
- 实现：GET/PUT /ticket/log-pull/vendor-config（一次读/存两键，复用 ticket:logpull:config 权限零新增；TicketLogPullVendorConfigSaveModel 契约；service get/save_vendor_config_services_async 复用 options normalize 清洗；DAO save_config_row_async upsert；直查库保存即生效）；logPullRecord 页「拉取配置」弹窗双块行式编辑，保存后回显清洗结果并刷新 options。
- 验证：模型序列化/清洗逻辑（去重剔空）实测；ruff 改动文件清零；前端语法通过。
- 文档：web/public/docs/ticket_log_pull.md 配置项章节、updates 同文件追加。

## [2026-10-28] FIX+ANALYSIS | 配置任务产物 stageKey=all 宽松路由与步骤断言"疑似跳过"排查

- 产物宽松路由：录制后追加、未入阶段的步骤证据计划下发 stageKey="all"，register_agent_screenshot 按 key 查不到阶段直接拒登（截图执行了却无产物）。修复=stage_key=="all" 查不到时列运行阶段快照归入第一个阶段（info 日志留痕），其他未知 key 仍拒绝；测试新增 2 例（all 路由成功 / 未知 key 仍拒），文件 16 例全过。仅服务端改动重启即生效。
- 断言"被跳过"排查（无代码改动，纯结论）：14:35+ 运行 step2/step6 断言 passed 几十毫秒，疑似未执行。静态排查（payload/快照/exe 代码/执行链/13:37 对照）全排除后，经生产网关 /qtr/agent/send 下发三组裁剪诊断运行（webCaseRunId 990001-990003，只读到 Query 避免重复 Do Init）实锤：① 必败断言 failed 300s actual=Tools——执行链正常且 test 环境页面是英文；② 原版"Not Found Data"断言 passed——断言在点击 Query 后 101ms 内完成检查，异步查询结果未渲染，读到的是点击前默认空态文本；③ Agent 本地留存截图证实英文界面+S001 有 1 条数据。结论=断言全部真实执行并通过，属检查时机/界面语言语义问题；13:37 那次失败（actual=工具集）只是当时页面中文。
- 用户文档：configuration-task.md 新增「步骤断言的执行语义与常见误区」（界面语言/检查时机/耗时判别三点）+ 产物登记节补宽松路由说明。
- 方法论沉淀：跨网关直接下发 run_case 消息是配置任务执行链的最强诊断手段——绕开服务端运行记录落库，Agent 返回 result 即原始执行结果；裁剪步骤可安全规避写操作重放。

## [2026-10-28] FIX+FEATURE | 大数据查询结果区双层横向滚动条 + 宽表显示优化

- 现象：`SELECT *` 出十几列后，表格内部一条横向滚动条之外，窗口底部又多一条几乎占满整宽、只能拖十几像素的横向滚动条；长文本 tooltip 横穿整屏盖住结果行。
- 根因一（页面）：`unidata/index.vue` 根节点写死 `height: calc(100vh - 120px)` 猜顶栏高度，与真实可用高度差十几像素即让 `.app-main`（overflow: auto）出现整页滚动条。改法=删 calc，靠 `.app-main`（grid 1fr + display:flex）的 `align-items: stretch` 拉伸 `.app-container`（flex:1 1 auto），配 `min-height/min-width: 0` + `overflow-x: clip`（clip 不产生滚动容器），并把 `min-width: 0` 沿高度链下沉到 `.main-layout` / `.sql-card__body` / `.result-container`。
- 根因二（表格）：`QueryResultTable.vue` 同时用 `height="100%"` 与 `.result-table{flex:1}`，EP 把 height 写成行内 `height:100%`，解析基准是整个 `.query-result`（未扣 `.result-meta` 那一行），表格比可用区高出一行 → 自带横向滚动条被卡片 `overflow:hidden` 裁到边缘。改法=新增 `.result-table-wrap`（flex:1 / min-height:0 / overflow:hidden），表格高度改为 `ResizeObserver` 实测容器像素下发。
- 宽表体验：列数 > 12 默认只展开前 12 列 +「已折叠 N 列」提示 + 右上角「列设置」Popover（逐列勾选 / 全部 / 前 12 列；隐藏列只影响展示，复制与导出仍用完整列）；表头上方常显镜像横向滚动条并与表身双向同步（scrollLeft + rAF syncing 锁）；横向滚动条 12px、thumb min-width 48px；列宽分档（长文本 220 / 短列 120 / 其余 130~180，替代原「字符数×12+50、上限 280」）；`el-table` 的 `tooltip-options` 注入 `unidata-cell-tooltip` 全局类，限制 max-width 420px + pre-wrap + break-all。
- 边界：`.list-page` 的 `calc(100vh - 120px)` 约定未动，`wiki/features/list-page-pagination-layout.md` 补「例外」章节说明 unidata 查询页为何不适用，并给出 `--app-main-height` 运行时变量的后续方案。
- 验证：`cd web && npx vite build --logLevel info` 通过（exit 0，dist 为构建产物、未被 git 跟踪）；代码走查（结果变化重置可见列、同步锁、RO 卸载 disconnect、tooltip 类全局生效）。未做浏览器实操回归（本地无 headless 浏览器，页面需登录态与真实数据源）。
- 风险：若个别浏览器把 flex 拉伸退化为内容高度，页面会回到纵向滚动（不会再出现第二条横向滚动条）；「列设置」选择不跨查询记忆（每次新结果按列数规则重置）。
- 文档：`web/public/docs/unidata_query.md`（结果表格 / 宽表浏览 / 高度自适应 + 3 条 FAQ）、`web/public/docs/updates/2026-10-28-unidata-result-table-scrollbar.md`。

## [2026-10-29] FIX | 全屏弹窗右侧多出一条竖向滚动条（DB 在线查看 / 日志查看器）

- 现象：`DB 在线查看`全屏弹窗右侧有一条竖向滚动条，滑块几乎占满整列、只能拖十几像素；`LogViewerDialog` 同构同问题。
- 根因：两个组件都写 `.xxx-dialog .el-dialog__body { height: calc(100vh - 56px) }`。EP 全屏弹窗（`.el-dialog.is-fullscreen`）是 `height:100%` + `padding:16px` + `overflow:auto`，内容盒为 `100vh-32`，头部约 40px（标题行高 24 + padding-bottom 16），真实可用高度是 `100vh - 72px`：56px 少了 16px → 内容撑出 16px → 弹窗自带 `overflow:auto` 生效，画出一条只能滚 16px 的整列滚动条。与 10-28「大数据查询」外层 calc 属同类（magic number 猜视口高度）。
- 修复：`.el-dialog.is-fullscreen.ticket-db-viewer-dialog` / `.ticket-log-viewer-dialog` 改 `display:flex; flex-direction:column; overflow:hidden`，`.el-dialog__header{flex:none}`，`.el-dialog__body{flex:1 1 auto; min-height:0; overflow:hidden}`；选择器带 `.el-dialog.is-fullscreen` 是为了压过 EP 同属性规则，不依赖打包顺序。`DbViewerDialog` 的 `.db-viewer-content` 由 `height: calc(100vh - 140px); min-height:420px` 改 `height:100%; min-height:0`。
- 连带清理：`views/ticket/index.vue`、`views/ticket/components/TicketDetailWithList.vue` 里 `.ticket-page :deep(.ticket-log-viewer-dialog .el-dialog__body) { height: calc(100vh - 56px) }` 是特异性更高的重复覆盖，会把修好的规则压回去，已删 height 只留 `overflow: hidden`。
- 验证：`npx vite build --logLevel warn` 通过（首次跑出现一次 worker 崩溃非零退出，重跑 exit 0）；EP 2.10.7 主题变量推导 16px 差值与截图"滑块占满轨道"现象吻合。未做浏览器实操回归（无 headless 浏览器 + 需登录态/真实拉取记录）。
- 文档：`web/public/docs/ticket_log_viewer.md`（2.1、6.2、Q8）、`web/public/docs/updates/2026-10-29-log-dialog-height-scrollbar.md`。

## [2026-10-29] FIX | 大数据查询「列设置」默认改为勾选全部列

- 调整：`QueryResultTable.resetVisibleColumns` 不再按「列数 > 12 默认只展开前 12 列」折叠，改为**默认勾选全部列**；`KEY_COLUMN_LIMIT=12` 仅保留为「前 12 列」快捷操作。「已折叠 N 列」提示只在用户确实隐藏了列时出现。
- 原因：默认折叠宽表列会被误读为"查询结果缺字段"（用户反馈），折叠应是用户主动选择而非默认行为。
- 文档同步：`unidata_query.md`（宽表浏览 + FAQ）、`updates/2026-10-28-unidata-result-table-scrollbar.md` 顶部补后续调整说明。
- 验证：`npx vite build` exit 0；逻辑走查（新结果仍会重置为全选、勾选状态仅影响展示不影响复制/导出）。

## [2026-10-29] FIX | 大数据查询移除顶部镜像横向滚动条（只留底部原生条）

- 现象：上线顶部镜像滚动条后用户截图反馈"怎么 2 个滚动条"——顶部一条（表头上方常显的镜像条）+ 底部一条（表格原生横向条），同一滚动行为两个入口，视觉重复。
- 处理：经确认用户选择**只保留底部原生条**。删除 `.table-top-scrollbar` 镜像条及配套的 scrollLeft 双向同步逻辑（resolveScrollWrap/bindScrollWrap/syncTopScroll/onTopScroll/onBodyScroll、syncing 锁、scrollWidth 探测），`measure()` 收敛为纯高度实测（`tableHeight = wrap.clientHeight`）；表格仍由 `ResizeObserver` 实测像素高度下发，高度链修复不受影响。
- 保留：横向滚动条加粗（12px、thumb 最小 48px）、列设置默认全选、单元格浮层限宽。
- 文档：`unidata_query.md` 宽表浏览措辞、`updates/2026-10-28-unidata-result-table-scrollbar.md` 后续调整补第 2 条。
- 验证：`npx vite build` exit 0。教训：镜像滚动条属于"加东西"型优化，双入口虽功能增强但违背用户对滚动条数量的直觉，同类增强先确认交互偏好再上。

## [2026-10-29] FEATURE | 生产查询执行节点池（client_new 代执行接入生产大数据）

- 背景：测试服务器到生产网关 `open-d.rta-os.com` 被网络政策禁止（代理/hosts 均不允许），浏览器直连被生产网关 CORS 白名单拦截（实测预检 403、无 ACAO 头）；用户电脑与生产网关网络可达（curl 实测 401/接口路径存在）。方案定案：client_new 升级为「生产查询执行节点」，网关请求经在线客户端代执行（设计：`wiki/features/unidata-grid-worker.md`，备选排查：`unidata-local-bridge.md`）。
- 实现：`module_qtr/service/agent_service.py` 新增 `UNIDATA_GRID_REQUEST_TYPE=10` 响应类型映射；`modules/unidata/` 新增 `unidata_grid_agent_service.py`（随机选在线节点、派发、5008 换节点重试一次、网关响应校验与网关链路同语义、`unidata_grid_job` 审计表惰性清理 24h）与 `unidata_grid_dao.py`；查询编排/引擎探测按 `unidata_grid` 类型分流（`is_gateway_request_type` 家族判定，映射代码与网关链路共享）；数据源类型契约新增 `unidata_grid`（validate 与网关同构、get_enabled_unidata_source 给专属指引拦截服务端网关操作）；新端点 `GET /unidata/grid/online-count`。client_new：`services/unidata_grid_service.py`（仅允许 `/api/v1/` 前缀、鉴权头仅内存、日志脱敏）+ `agent_server.py` 分发接入。Web：数据源类型/表单（执行节点无默认引擎、无测试按钮、编辑锁类型）/列表，查询页「执行节点在线 N」徽标（30s 轮询）与大批量导出禁用。
- 关键决策：节点资格不再按权限码门控（Agent 通道无用户绑定，任何在线 client_new 均为节点，密钥经 TLS 下发节点内存、不落盘不写日志已在用户文档明示）；Key 下发方式从"注册时拉取"改为"随派发载荷下发"（无状态、免缓存失效）；HandleResponse 契约必须用 `handle_response()` 构造（直接 kwargs 传 snake 字段会被别名静默忽略，测试踩坑已沉淀）。
- 验证：新增 `test_unidata_grid_agent_service.py` 14 用例（类型归一/节点选择/派发重试/HTTP 与业务错误转译/分页/引擎探测/编排分流）+ `client_new/tests/test_unidata_grid_service.py` 5 用例（action 分发/路径白名单/MockTransport 转发/网络错误/非 JSON 回退）全过；unidata 域回归 91 passed、门店同步 52 passed；ruff 通过；`npm run build:prod` 通过；整应用导入冒烟确认 `GET /unidata/grid/online-count` 注册。未验证：真实生产网关端到端（需用户在环境内选执行节点数据源实测）。
- 文档：用户说明 `web/public/docs/unidata_query.md`（执行节点章节 + FAQ）、`web/public/docs/unidata_datasource.md`（类型说明/能力差异表）、更新记录 `web/public/docs/updates/2026-10-29-unidata-grid-worker.md`。

## [2026-10-29] FIX | 执行节点派发增加能力注册，旧版本 client_new 不再被选中

- 背景：执行节点池按「所有在线 client_new」随机派发，但旧版本客户端没有 `requestType=10` 处理分支，被选中只会回"请求类型错误"（用户反馈）。
- 修复：新版 client_new 连接建立后自动上报 `{"type":"grid_register","version":...}`，服务端在 `agent_service.grid_capable_agents` 集合登记（Agent WS 端点处理，断开/被接管时移除，`owns_connection` 守卫防误删新会话注册）；派发与 `GET /unidata/grid/online-count` 徽标只统计「在线 ∩ 已注册」；无节点错误文案区分「未启动客户端」与「在线但需升级」。
- 验证：新增 2 用例（在线未注册不派发并审计 FAILED / 混合在线只选已注册）；grid+query+agent 会话回归 43 passed；ruff 通过；client 编译检查通过。
- 文档：`unidata_query.md`（执行节点章节 + FAQ 升级指引）、`updates/2026-10-29-unidata-grid-worker.md`（后续调整节）、`wiki/features/unidata-grid-worker.md` §11.9。

## [2026-10-29] FEATURE | 执行节点查询结果显示「本次由哪台节点执行」

- 背景：用户提问 PROD 查询由哪个 agent 代理执行、界面是否可见——此前节点编码仅落服务端审计表（无查询入口），界面只有在线数徽标。
- 实现：客户端 `grid_register` 同步上报主机名，服务端 `grid_capable_agents` 升级为 code→hostname 映射；派发元信息（agent_code/attempts）从 `request_gateway`→`execute_query` 透出，查询结果 VO 新增 `executorAgent` 字段（网关/直连类型为空串不显示）；前端结果摘要区新增「执行节点：主机名（编码）」绿色标签（tooltip 说明代执行语义）；审计表 DONE 行补记 agent_code。
- 验证：grid+query 单测 34 passed（含执行节点描述「PC-ZHANG（agent-a）」断言）；ruff 通过；`npm run build:prod` 通过；client 编译检查通过。
- 文档：`unidata_query.md` 执行节点章节第 6 点、`updates/2026-10-29-unidata-grid-worker.md` 后续调整、`wiki/features/unidata-grid-worker.md` §11.10。

## [2026-10-29] FEATURE | 数据源「走代理」开关 + 查询页手动选择执行节点

- 需求：① 数据查询配置新增「是否走代理」，UAT/PROD 各自决定（UAT 不走、PROD 走）；② 查询界面可手动选择用哪台 client_new 代执行，仅开代理的数据源才展示选择器。
- 后端：`unidata_datasource` 新增 `use_agent_proxy` 列（`get_db.py` 幂等补列，存量 unidata_grid 类型零迁移）；`unidata_dialect_util.uses_agent_proxy()` 双条件判定（类型或开关）；查询/引擎/库/表/字段编排全部改用该判定；`UnidataGridAgentService._resolve_agent` 支持指定节点（必须在「在线 ∩ 已注册」内，否则明确报错、**不静默改派**；手动指定只尝试一次不转派）；指定节点时引擎探测不读不写缓存；5 个查询接口新增可选 `agentCode`；新增 `GET /unidata/grid/nodes`。
- 前端：数据源表单新增「走代理」开关（网关家族展示、unidata_grid 固定开启）、列表新增「走代理」列；查询页对开代理数据源展示「执行节点」下拉（自动选择/具体节点，切换后重建库树并强制重探引擎），api 层 5 个方法透传 agentCode。
- 验证：新增 6 用例（双条件判定/开关校验/指定节点透传/指定节点探测不入缓存/在线未注册不派发等）；unidata 域 97 passed；全量 1097 passed（存量 test_post_async 6 errors + 飞书 1 failed 与本次无关，已基线确认）；ruff 通过；`npm run build:prod` 通过；路由冒烟确认 `/unidata/grid/nodes` 注册。
- 文档：`unidata_datasource.md`（走代理参数+两类类型关系）、`unidata_query.md`（执行节点下拉与手动选择 FAQ）、`updates/2026-10-29-unidata-grid-worker.md`、`wiki/features/unidata-grid-worker.md` §11.11。

## [2026-10-29] FIX | 客户端断开时报 AttributeError: 'dict' object has no attribute 'discard'

- 现象：线上日志 `agent_controller.py:1035 grid_capable_agents.discard(agent_code)` 抛 AttributeError，Android/ASGI 报 `Exception in ASGI application`；同时用户反馈"客户端在线但网站没有可用执行节点"。
- 根因：改「结果显示执行节点」时把 `grid_capable_agents` 从 set 升级为 dict（code→主机名），注册侧改成下标赋值，但**断开清理侧漏改为 pop**，仍在调 set 的 `discard`。更严重的是该行位于 WebSocket 端点 `finally` 的 `owns_connection` 分支**最前面**，抛错后其后的 `manager.disconnect(...)` 与在线状态回写全部被跳过 → `agents` 残留死连接、DB 状态停在在线，节点清单不可信。
- 修复：`agent_service` 新增 `register_grid_capability(agent_code, hostname)` / `unregister_grid_capability(agent_code)` 两个公开服务函数（后者用 `pop(..., None)` 且 try/except 兜底、幂等、绝不抛异常），controller 改为调用服务函数，清理链不再是裸字典操作。
- 验证：新增 2 用例（注册/移除幂等、空编码不产脏数据；单节点断开不影响其他节点可见性），agent+unidata 域 163 passed；ruff 通过；整应用导入冒烟通过。
- 教训：共享可变注册表的结构变更（set→dict）必须同时改**所有**读写点；`finally` 清理链上的每条语句都必须异常安全，否则一条失败会连带跳过后续清理，产生"在线状态与真实连接不一致"的次生故障。
- 文档：`updates/2026-10-29-unidata-grid-worker.md`、`wiki/features/unidata-grid-worker.md` §11.12。

## [2026-10-29] FEATURE | 执行节点空列表原因可视化（在线但未注册 / 完全没连）

- 背景：用户截图显示「执行节点在线 0 + 暂无可用节点」，无法判断是客户端没连上还是客户端版本不支持执行节点。
- 实现：`GET /unidata/grid/nodes` 返回体由数组改为 `{nodes, onlineCount, registeredCount, unregisteredCount}`；查询页执行节点下拉占位与旁边标签直接给出结论——「暂无在线客户端」/「有 N 台客户端在线但未注册执行节点能力（请升级客户端）」，前者提示启动客户端、后者提示升级。
- 验证：更新诊断字段断言用例；agent+unidata 域 163 passed；ruff 通过；`npm run build:prod` 通过。
- 文档：`updates/2026-10-29-unidata-grid-worker.md`、`unidata_query.md` FAQ。

## [2026-10-29] FIX | 执行节点改为服务端主动探测能力，兼容未主动上报的客户端构建

- 现场：日志 `在线客户端均未注册执行节点能力（需升级 client_new）: ['e454e8b37ff9']` —— 机器确实升级了客户端，但该构建只有 `requestType=10` 代执行分支、没有 `grid_register` 主动上报（我第一版 grid 提交打的包），于是"在线却无可用节点"。
- 修复：`UnidataGridAgentService.sync_capabilities()` 对「在线但未登记」的客户端发一条最轻量 `ping`（requestType=10）主动确认能力，成功则自动登记；三代客户端判定口径——新版回 pong / 中间版本回「未知 action」= 支持，老版本回「请求类型错误」= 不支持；不支持结果缓存 5 分钟避免重复探测。调用点：`/unidata/grid/nodes`（打开查询页）与每次 `request_gateway`（惰性兜底）。
- 客户端：`unidata_grid_service` 增加 `action=ping` 分支（只回 pong，不访问网关），供新版构建直接应答。
- 验证：新增 3 用例（三代客户端探测判定 + 缓存不重复探测 / 查询前自动登记 / ping 不发网关请求）；agent+unidata 域 165 passed、client 6 passed；ruff 通过；导入冒烟通过。
- 意义：**不需要再发客户端版本**即可让已升级的机器立即可用；客户端后续发版还能补上主机名展示。
- 文档：`updates/2026-10-29-unidata-grid-worker.md`、`wiki/features/unidata-grid-worker.md` §11.13、`unidata_query.md` FAQ。

## [2026-10-29] FIX | 生产网关 401 根因：API Key 已被吊销（并补鉴权错误转译）

- 现场：执行节点链路已完全打通（客户端收到 requestType=10 并真实请求 open-d.rta-os.com），但网关返回 401。用日志中的 Key 直连对比验证：
  - PROD + Key → `{"code":"UNAUTHORIZED","message":"api key has been revoked"}`（密钥已吊销）
  - PROD 无 Key → `missing api key`（对照组，证明 Key 确实带上了）
  - UAT + 同一把 Key → `invalid api key`（证明该 Key 是生产签发，UAT/生产互不通用）
- 结论：平台代码无需改动，需在大数据平台重新生成/启用 API Key，并更新统一凭证的 Authorization 值。
- 同时补齐错误转译：`unidataErrorTips.js`（web + app 两份镜像）新增鉴权错误优先分支——revoked → 提示重新生成 Key 并更新凭证；missing → 提示检查凭证绑定；invalid → 提示 UAT/生产 Key 互不通用。放在所有其它模式之前判断，避免 401 被误判成权限不足。
- 验证：`npm run build:prod` 通过；转译规则走查（三种 message 分支）。

## [2026-10-29] FIX | 点开库节点 500：_fetch_table_rows 传错关键字参数名

- 现象：线上 `unidata_query_service.py:236` → `UnidataGridAgentService.list_tables_by_database() got an unexpected keyword argument 'agent_code'`，点开库节点即 500。
- 根因：加「手动选择执行节点」时，`_fetch_table_rows` 用 `agent_code=agent_code` 调用，而 grid 服务的形参名是 `prefer_agent`（`_fetch_table_detail` 当时写对了，两条路径不一致）。单测只 mock 了 `list_database_permissions`，没覆盖 list_tables 路径，故未拦住。
- 修复：改为 `prefer_agent=agent_code`；并逐条核对全部 5 个 grid 服务调用的形参（list_database_permissions/list_tables_by_database/get_table_detail/execute_query/probe_engine）现已一致。
- 验证：新增用例 `test_query_service_grid_list_tables_and_columns_real_signature`——**不 mock grid 服务**，只桩 `send_message`，真实走 list_tables + list_columns 两条链路（参数名不匹配会立即 TypeError），并断言派发到指定节点；agent+unidata 域 166 passed；ruff 通过；签名断言冒烟通过。
- 教训：跨服务调用宁可**多写一条走真实签名的集成型单测**，也不要全量 mock——mock 掉被调方法等于把参数错误从测试网里漏出去。

## [2026-11-03] FIX | AI分析恢复链路：孤儿补交空壳缓存 + 缓存复用Token永久丢失

- 现场：服务端重启期间 AI 分析任务的真实调用已由 Agent 完成，任务却一直「恢复中（等待Agent补交）」；手动跑恢复扫描后置败，日志「恢复的迟到结果无法解析（响应键: []）」。手动重试成功但 Token=0。
- 根因一（空壳缓存）：Agent 补交的是业务裸响应，正常链路缓存的是 handle_response 信封（statusCode/response/message）。孤儿补交路径 `_stash_orphan_response_chunk` 把裸响应直接塞给 `HandleResponse.validate_transport_payload`，业务字段被 Pydantic 当 extra 静默丢弃 → 缓存实存 `response:null` 空壳 → 恢复必然置败。测试按 `_store_result` 信封链构造，恰好没覆盖这条写入口径不同的路径。
- 根因二（Token 永久丢失）：重试命中 Agent 本地缓存（cache_hit=true，响应内含恢复出的 token_usage）时服务端无条件丢弃 Token。防翻倍只在「原始审计已记过」时成立；补交超期置败后重试的场景原始消耗从未入库 → 丢弃即永久缺失。
- 修复：① 孤儿路径按 request_type 装配 AgentResponseWebUI 后包装同构信封再落缓存；② `_load_recovered_agent_response` 对 response 缺失的脏缓存按无缓存处理；③ 新增 `_audit_chain_has_token_recorded` 沿 `prior_audit_execution_id` 回溯（200 层护栏防成环），两处缓存命中点统一为「链上已记→丢弃，从未记→计入」。
- 验证：`test_agent_chunk_registry.py` 信封口径回归、新增 `test_ticket_ai_recovery_dirty_cache_and_token.py`（脏缓存/链回溯/成环/双分支）、既有 recovery_parse 与 token_usage 全过，ruff 通过。
- 教训：同一数据两条写路径（正常 `_store_result` vs 孤儿补交）时，序列化口径必须同构或抽公共函数；「防重复计入」类丢弃逻辑必须先确认原始记录真的存在，否则从防翻倍变成防 recovery 的反向缺陷。

## [2026-11-09] FIX | mitmproxy 启动 Unknown options：addon 动态选项误入 Options 构造

- 现场：mitmproxy 启动秒退，helper 日志 `'Unknown options: anticache, anticomp, modify_headers, modify_body, map_local, scripts'`。
- 根因：这六个选项不是核心选项，由默认插件集 addon 在 `addons.add()` 时动态注册；周末四连提交（a125691d→e670d9eb）把它们挪进 `_build_master` 的 `Options(...)` 构造参数，而构造发生在 DumpMaster/WebMaster 构造之前（插件集未装载、选项表为空），optmanager 直接抛 Unknown options。与 mitmproxy 版本无关（11.x/12.x 均如此，12.2.3 本机实证）；报错列表恰好不含构造期可用的核心选项（ignore_hosts/allow_hosts/tcp_hosts 等），即为佐证。
- 修复：`_build_master` 中 Options 构造只传核心选项；六个 addon 选项收敛为 addon_options，Master 构造完成后 `master.options.update(**addon_options)` 写入（web 分支并入既有 web_host update 调用）；热更新 `_apply_runtime_options` 语义不变。
- 验证：真实 12.2.3 DumpMaster 全链路复演通过；mitm 四个测试文件 30 passed；全量 334 passed + 1 failed（ticket_ai_result_retry 基线同样失败，与本次无关）。
- 教训：mitmproxy 选项分核心选项（构造期可用）与 addon 动态注册选项（Master 构造后可用）；「构建与热更新共用口径」统一时不能把 addon 选项提前到构造期。判别手法：报错选项名是否全部是某次提交新加入 Options 构造的参数且报错在 Master 构造前。

## [2026-11-10] FEATURE | mitmproxy 流量重放一期（Client Replay 行内重放）

- 背景：11-07 mitm 能力盘点时规划"录制回放三件套单独立项"；用户确认一期先做"列表点重放=再次运行该请求"（对齐 mitmproxy 自带 web 页面行为），二期再做文件录制回放。
- 方案核实：ClientPlayback/ServerPlayback/Save 三个 addon 均已在 DumpMaster 默认插件集（12.2.3 实证），无需自研回放引擎；helper 内存 MockHandle._live_flows 本就持有完整 HTTPFlow（LRU 按字节/条数淘汰），一期"未淘汰即可重放"零额外存储。
- 实现：helper `HelperRuntime.replay_flow`（flow.copy + 新 id replay-前缀 + is_replay="request" + 清 response/error 与原生 start_replay 同构 → playback.start_replay，call_soon_threadsafe 切回事件循环与 continue_flow 同模式）+ main() 分派 replay_flow 分支；mitm_api `replay_flow` 复用 decode_flow_body 的 request_seq 等待机制（result 配对分支扩为 {decode_flow_body, replay_flow}）；前端行内状态列重放按钮（canReplayFlow=非ws/非TCP/非流式才显示）+ replayFlow toast 反馈。
- 语义要点：回放流量重新走完整钩子链（净化→改写→Mock→断点→记录），当前断点/Mock 规则对重放生效；重放产生新 id 新记录与原条目并存；带副作用请求会真实再次执行（文档已提示）。
- 验证：新增 test_replay_flow.py 7 用例（校验分支/复制契约/插件缺失/命令接线）；node --check 通过。
- 遗留：二期=save_stream_file 录制开关 + io.read_flows_from_paths 文件回放；三期=server_replay 整会话离线回放（与现有 Mock 重叠按需后置）。

## [2026-11-10] FEATURE | mitmproxy 流量文件录制 + 从文件回放（Client Replay 二期）

- 背景：一期行内重放交付后用户确认继续二期；录制=save_stream_file（Save addon 默认插件集内、选项热更新），回放=read_flows_from_paths + 逐条置标记后 start_replay（与一期 replay_flow 同构）。
- 实现：config 加 record_to_file_enabled/record_to_file_path；_runtime_options_updates 加 save_stream_file（None 触发 Save addon done() 收尾落盘；开但路径空=不录制，前端另拦保存）；helper replay_file（路径/运行态校验 → 事件循环内读文件 → MitmHTTPFlow 非 ws 过滤 → copy+is_replay+清 response/error → start_replay，30s 等待）；mitm_api replay_file 复用 request_seq 等待（配对分支扩为三命令）；前端工具栏「从文件回放」+ 设置弹窗录制组（开关联动置灰/空路径拦截）。
- 坑一：HTTPFlow 在 mitmproxy.http 而非 mitmproxy.flow（模块无该属性，AttributeError 实证）。
- 坑二：Flow.copy() 12.x 生成新 id——回放=新记录语义的基础，测试断言「id 保留」错误已修正为按 request.url 匹配。
- 验证：test_record_and_replay_file.py 11 用例（三态契约/校验/正常路径写读回放/空文件提示/接线）+ 一期 7 用例全过；FlowWriter→FlowReader id 保真、copy 新 id 均实证；全量 352 passed（1 failed 基线）；node --check 通过。
- 遗留：三期 server_replay（离线应答）与现有 Mock 重叠按需后置；录制文件管理（历史列表）待需求。

## [2026-11-10] FEATURE | mitmproxy 存为 Mock + 列表/内存条数联动修正

- 背景：用户问离线应答与现有 Mock 差异 + 三层限制（内存 200 条/256MB LRU、列表 flow_record_limit 默认 500、Body 展示截断 100k）关系；分析结论=server_replay 消耗型指纹匹配与规则制 Mock 语义不同不接入，「抓包转 Mock」走本地规则形态；列表 500 > 内存 200 存在"页面有数据、重放/完整 Body 取不到"的错位（方向与直觉相反：是页面多于内存）。
- 存为 Mock：helper `save_flow_as_mock`（response.content 自动解压存明文——与本地 Mock 回放 Response.make 无压缩声明语义对齐；落盘 mock_captured/{method}_{sha1[:16]}_{ts}；附加头剔除 content-length/content-encoding/transfer-encoding 回放冲突头）→ 规则 JSON 经 request_seq 返回 → mitm_api 追加 local_mock_rules + 自动开总开关 + 复用 save_config 热生效；前端详情区按钮（响应未到/ws/TCP/流式置灰）。
- 联动修正：config 默认 500→200；保存侧 Math.min 钳制 1~200；前端消费侧再兜底 min(limit, LIVE_FLOW_MAX_COUNT)；列表重放按钮按行绝对位置判定（absIndex >= flows.length - 200，近似 LRU 口径，_touch 续命偏差由点击报错兜底）。
- 验证：test_save_flow_as_mock.py 10 用例（校验分支/规则契约/gzip 存明文/query 剔除/接线）全过；全量 362 passed（1 failed 基线）；node --check 通过。
- 教训：跨进程数据保留上限（helper LRU）与展示上限（前端列表）是两套独立淘汰，新加"基于原始数据的操作"时必须先对齐两者口径，否则必然出现展示可点但数据已淘汰的必败操作。

## [2026-11-10] FEATURE | mitmproxy 内存保留上限配置化（实时生效）+ 清空按钮联动清理内存

- 背景：用户确认内存上限做成配置项（默认 200 条/256MB 不变）+ 实时生效（保存时说明即可）+ 清空列表同时清内存。
- 实现：config 加 live_flow_max_count/live_flow_max_bytes_mb；MockHandle 构造参数注入上限（非法值回退常量）+ update_live_flow_limits（锁内更新、调小立即淘汰）+ clear_live_flows（返回条数）；helper _build_master 传参 + update_config 走 _apply_live_flow_limits（call_soon_threadsafe 与 _apply_runtime_options 同模式）+ clear_flows 命令；mitm_api clear_flows（未运行=成功语义）；前端 LIVE_FLOW_MAX_COUNT 常量改 getLiveFlowMaxCount() 动态读配置（列表钳制/重放显隐/记录上限钳制三处联动）+ 设置项两输入框（范围 50~2000/64~2048MB 前端钳制）+ 清空按钮接线。
- 决策：实时生效语义=调大只影响新建流量（已淘汰不复活）、调小立即淘汰——文档与设置文案说明，避免"调大后旧流量没回来"困惑。
- 测试坑：test_live_flows_lru.py 原 monkeypatch 模块常量控制上限，实例属性在构造时快照后 patch 失效（3 用例破）——改构造参数注入 MockHandle(max_count=N)，恰为配置化后正式路径。
- 验证：新增 test_live_flow_limits_config.py 11 用例 + LRU 8 用例全过；全量 373 passed（1 failed 基线）；node --check 通过。

## [2026-11-10] FEATURE | mitmproxy 复制导出收敛 + 列表过滤表达式 + 粘性 Cookie

- 背景：mitmproxy 能力盘点后用户拍板三项——复制收敛到下拉（含新增导出格式）、列表搜索框升级 flowfilter、粘性 Cookie 接入；HAR 导出用户表示"没太明白用途"暂不做。
- 实现：helper export_flow（curl/httpie 必须经 master.addons.get("export") 走 addon 命令——直调模块函数 ctx.options AttributeError 实证；raw 系列纯函数直调）+ stickycookie 选项接入 _runtime_options_updates（开关开+表达式非空才下发，or None 归一空串——mitmproxy None=关闭/空串=OptionsError）；mitm_api export_flow 复用 request_seq 等待（配对分支扩为五命令）；前端复制下拉（openModal 菜单与 pos.js 更多操作同模式，删死代码 buildCurl）+ compileFlowFilter（JS 递归下降实现 flowfilter 子集 ~d/~u/~m/~c/~s + & | ! 括号，& 优先级高于 |，编译失败 null 按不过滤）+ 粘性 Cookie 设置组（开关联动置灰）。
- 教训：mitmproxy addon 的导出函数分两类——依赖 ctx.options 的（curl/httpie）必须经 addon 实例在 Master 上下文内调用；纯函数（raw 系列）可直调。前端自研 DSL 子集必须 stub 环境真跑（node --check 查不出逻辑错，20 用例含 4 种无效表达式）。
- 验证：test_export_and_sticky_cookie.py 12 用例；前端过滤表达式 stub 真跑 20 用例；全量回归过；node --check 过。
- 未接（用户确认）：HAR 导出（用途不明确，后置）、blocklist/proxyauth/DNS/MapRemote/流量备注（等真实需求）。

## [2026-11-24] BUGFIX | 图片识别同步桥接跨事件循环冲突 + 飞书 receive_id 发送前校验

- 背景：prod worker 日志 11-24 16:25 起必现 "Task got Future attached to a different loop"（图片识别 16:25/16:55 + 飞书对账补录 17:00/18:00 双向中招）；另见飞书 230001 invalid receive_id: 0（batch_get_id 500 后解析失败仍以回退值 "0" 外呼发消息）。
- 根因：celery `_run_with_fresh_pool`（任务前 dispose 全局池）的隐含前提是"每任务单循环、任务中途无 asyncio.run"；图片识别一期三处同步注入点经 `resolve_ticket_image_info_sync` 在任务运行中途再开 asyncio.run 临时循环且复用全局 AsyncSessionLocal/async_engine——任务主循环与桥接临时循环交替向同一 aiomysql 池写入/取出连接，必然跨循环取到绑定已销毁循环的连接（pool_pre_ping ping 时抛错）。识别审计写入（_write_recognition_audit 内 AsyncSessionLocal 开会话）是桥接循环向全局池投毒的另一半。
- 修复一（引擎隔离）：config/database.py `build_async_engine` 增加 `poolclass` 参数（NullPool 时跳过 pool_size 等不兼容参数）；新增模块级 `bridge_async_engine`（NullPool）+ `BridgeAsyncSessionLocal`，sqlite 内存库保持 StaticPool、sqlite 兼容监听器（collation+外键）同步挂到桥接引擎；图片识别服务的桥接会话与审计会话全部切到 BridgeAsyncSessionLocal。NullPool 不保留连接（取用新建、归还即关闭），从根本上杜绝跨循环复用，任何循环上使用均安全。
- 修复二（receive_id 校验）：ticket_sync_notify_service 新增 `_filter_valid_receive_ids`（chat_id 须 oc_ 前缀/open_id 须 ou_/union_id 须 on_/email 须含 @，未知类型不拦），应用到同步/异步文本批量发送与同步/异步卡片发送四个收口；无效值记 warning 剔除不出网。receive_id "0" 的确切数据来源未定位到具体配置项（排查过 _normalize_chat_ids/_normalize_push_ids 等均过滤空值，疑为路由条件或上游解析产物），收口校验保证无论来源都不再外呼且日志可直接定位。
- 排查过无需改动的同类桥接：audit 落库已用临时 NullPool 引擎、websocket/redis 桥接不触碰 DB 引擎、exception_capture 传同步会话（pymysql 连接不绑循环）、worker 启动钩子单次循环无并发——本次最小范围只有图片识别桥接踩全局池。
- 验证：ruff 三文件通过；冒烟脚本实证过滤器行为（0/空值/无前缀/去重/email 无@/未知类型放行）、桥接引擎为 NullPool 且与全局实例分离、NullPool 语义下两个独立事件循环串行查询正常（临时脚本用完即删）；pytest 相关子集 62 passed，1 failed（test_ticket_feishu_event_dispatch_engine MySQL 环境用例连 192.168.100.12 超时，本机不可达的预存环境限制，失败点在未改动的全局会话路径，与本次无关）。
- 部署：仅服务端重启，无需 dist/Agent/SQL。
- 教训：`asyncio.run` 临时循环 + 全局带池异步引擎的组合在"任务中途出现第二个循环"时必然爆雷，dispose 兜底只防任务启动瞬间；任何新增同步桥接必须自带独立 NullPool 引擎（project memory: ticket-image-sync-bridge-event-loop-conflict）。


## [2026-11-25] BUGFIX | 工单诊断 MCP 子进程打包缺 cryptography 启动即崩弹异常窗

- 背景：AI 分析任务启动瞬间 Agent（QTRClientNew.exe）弹出独立异常窗，正文为 main.py 的 traceback，未及看清即消失；`logs/control_error.log` 只有 loguru 轮转 PermissionError 噪音，未记录该崩溃。
- 定位：三个 AI 任务（12:56/15:30:55/15:34:58）时间线与弹窗吻合；任务级 `config.toml` 的 `[mcp_servers.ticket_diag]` command = QTRClientNew.exe --ticket-diag-mcp，即 codex 启动时拉起的 MCP 子进程就是弹窗来源。本机直接运行该 exe 复现，stderr 抓到完整链路：`main.py:128 → services/ticket_diag_mcp/server.py:27 → mcp → mcp/server/request_state.py:22 → ModuleNotFoundError: No module named 'cryptography'`。
- 根因：新版 mcp SDK 的 `mcp/server/request_state.py`（requestState 完整性保护）顶层导入 cryptography（AESGCM/HKDF），而两个打包 spec 的 PLUGIN_EXCLUDES 第 62 行均排除 `"cryptography"`（历史原因是它当年只是 mitmproxy 独占依赖，为瘦主包排除）；11-24 11:45 构建的部署包经解内嵌 PYZ 逐项核对确认 mcp/mcp_types/opentelemetry/httpx2 均在、唯独 cryptography 缺失。client_new venv 中 cryptography 44.0.3 实际已装（源码态导入链验证 OK），纯打包排除问题。
- 修复：QTRClientNew.spec 与 QTRClientNewPortable.spec 的 PLUGIN_EXCLUDES 删除 `"cryptography"` 并注释原因；proxy 插件运行期复用主包同版本库，兼容无需改插件。
- 验证：本机复现运行确认崩溃点；venv 导入链与源码态 MCP 模块导入验证通过；PYZ 清单核对确认其余依赖链完整，无需额外 hiddenimports。
- 排查手法沉淀：PyInstaller onedir 的 PYZ 内嵌在 exe 中，`CArchiveReader.extract('PYZ.pyz')` 落盘后用 `ZlibArchiveReader` 可离线核对模块收录清单，不依赖运行复现；窗口态 exe 的崩溃用管道重定向 stderr 即可抓到 traceback，无需依赖弹窗截图。
- 部署：Agent（client_new）重打包 + 替换 QTRClient_webview 目录（exe + _internal）+ 重启 Agent；服务端/Web 无需动。影响面仅 MCP 自助取证工具（pull_pos_logs 等 6 个），此前任务在 MCP 不可用状态下照常完成分析。


## [2026-11-28] FEATURE | 站点品牌特征信息可视化配置（logo/文案/标签页/favicon/加载文案）

- 背景：站点品牌元素（登录页 logo/标题/背景、侧边栏两态 logo、标签页标题、favicon、加载页文案）全部硬编码在前端，用户希望像上一轮备案信息一样做成可配置，带一套默认初始值（未配置回退内置资源，外观与现状一致）。盘点结果共 8 项硬编码点，版权/备案号上一轮已配置化。
- 实现：完全复用 global_config 链路（sys_config 键值 + Redis 缓存 + 配置页 + 双下发点）。后端 GlobalConfigKey 新增 8 个 sys.global.brand* 键、GlobalConfigModel/SiteFooterModel 同步扩字段，get_site_footer_services 统一组装，/captchaImage（免登录，下发登录页 6 项）与 /getInfo（下发侧边栏 2 项 + 标签页 3 项）挂载；保存侧 8 个 upsert 分支，_validate_config_model 校验图片地址（空串 或 / 开头 或 http(s) 外链）；ensure_param_config_rows 补 8 条空串种子。图片复用 POST /common/upload（fileName 为 /profile/... 相对路径），上传白名单补 ico（favicon 需要）。前端新增 utils/brand.js（默认值常量 + resolveBrand 合并回退 + resolveBrandUrl 补 BASE_API + applyBrand 写 title/favicon/localStorage）；login.vue/register.vue 从 captchaImage 读品牌字段（背景走 :style 内联覆盖，空串走 SCSS 默认）；Logo.vue 改 computed 从 user store 读；user store getInfo 回填并 applyBrand；globalconfig 页新增「站点品牌展示」卡片（ImageUpload limit=1 复用 + 3 个文案输入）。
- 决策：加载页文案/标签页标题/favicon 属 index.html 静态内容，采用 localStorage 缓存方案——applyBrand 写 localStorage 'site-brand'，index.html 头部内联脚本（config.js 之后）在应用加载前读取并应用，键名/节点 id（brand-favicon/brand-loading-text）与 brand.js 常量约定同步；代价是首次访问（无缓存）显示默认值，第二次访问起生效，文档已写明。dynamicTitle 保持关闭，document.title 统一归 brand.js 管理，避免双写冲突。
- 验证：ruff 新增代码通过（env.py B019、captcha_controller E501 为存量问题不动）；启动前后端浏览器实测：/captchaImage 与 /getInfo 品牌字段下发、GET/PUT globalConfig 保存热生效、非法图片地址被拒（javascript: 伪协议）、png/ico 上传通过（ico 白名单生效）；浏览器端登录页标题/logo/favicon/localStorage 缓存、内页侧边栏两态 logo 与标签页标题、配置页「站点品牌展示」卡片回显均正常；清空配置后回退内置默认（logo 打包路径/favicon.ico/默认文案）。过程中修复两处实测暴露的问题：①登录页 logo src 未补 BASE_API 前缀（配置 /profile/... 图片 404）；②内置默认打包资源被误补前缀（dev 下 /dev-api/src/assets/... 404）——resolveBrandUrl 增加 defaultValue 参数，默认资源原样返回仅对配置值补前缀；③路由守卫每次 setTitle 经 useDynamicTitle 把 document.title 重置回构建默认值——dynamicTitle.js 改从品牌缓存读标题作为基准。
- 部署：服务端重启（新种子键自动补齐）+ Web 重建 dist。
- 追加修复（用户反馈品牌卡片只显示第一行三个上传项）：配置页 .app-container 是全局 display:flex/ flex-direction:column 容器，品牌 el-card 是其直接 flex 子项，el-card 默认 overflow:hidden 使 flex 的 content-based min-height 保护失效（min-height:auto→0），内容超高时卡片被 flex-shrink 压瘪到 2px，body 被裁剪——滚动范围内只能看到溢出的部分内容。修复：卡片 style 加 flex-shrink:0。实测卡片高度 2px→782px，app-main scrollHeight 1861px 全量可滚，8 个配置项全部可见。
- 教训：index.html 静态品牌内容做运行时可配置，只能靠"应用拉到配置后写本地缓存 + 内联脚本提前读缓存"的两段式； Side-effect 是首次访问必显示默认值，此类限制必须写进用户文档而不是事后解释。另一教训：接管已有标题写入点（document.title）时必须全链路排查既有写入方（路由守卫 useDynamicTitle 会在每次路由跳转重置标题），否则新机制必然被旧写入方冲掉；同理"默认值 vs 配置值"共用一个 URL 处理函数时，内置打包资源与站内上传路径的前缀语义必须区分。第三条：本项目 .app-container 是 flex 纵向容器，overflow:hidden 的元素（el-card 等）直接作为其子项时必须显式 flex-shrink:0，否则内容超高即被无声压瘪（DOM 存在、rect 有值但父级裁剪，表现为"看得见第一屏、滚不到后面"）。


## [2026-11-29] BUGFIX | 工单评论列表 AI 分析结果显示"请升级至最新版本客户端"

- 背景：用户反馈工单详情页评论列表中 AI 分析结果始终显示"请升级"，全库代码搜索无该文案（前后端均无），拿 prod 工单 INC00002331103 验证。
- 根因（prod 数据实锤）：ticket_comment 2076656554298368 等评论内容为"🤖 AI 分析成功\n请升级至最新版本客户端，以查看内容"，source_type=feishu_thread。链路=AI 结果经 ticket_ai_result_reply_card_service 以 schema 2.0 卡片回帖群话题（2026-11-09 升级）→ ticket_message_sync_service 拉取话题消息入库 → 飞书消息接口对 2.0 卡片不返回真实 body，而是返回**降级兼容骨架**（attachments.media_content 备查的原始 JSON 实锤：`{"title":"🤖 AI 分析成功","elements":[[img, text"请升级至最新版本客户端，以查看内容"], text""]]}`）——该文案是飞书服务端给旧端兼容生成的占位内容，`_parse_interactive_text` 把它当真实正文解析入库。2026-11-10（2.0 上线次日）起 prod 共 79 条中招，全部 feishu_thread 来源。
- 修复（最小改动，同步侧识别）：ticket_message_sync_service 新增类常量 CARD_V2_DOWNGRADE_PLACEHOLDER 与 `_is_card_v2_downgrade_text`（提取文本的全部非空行均为该占位文案即判定降级，混有真实正文不误判）；`_parse_interactive_text` 命中降级时正文替换为 [卡片消息] 占位符，仍走标题拼接保留真实标题（如"🤖 AI 分析成功"），完整内容引导用户看 AI分析标签或飞书群话题；原始 JSON 照旧存 attachments.media_content 备查。
- 验证：pytest test_ticket_comment_and_attachment_sync.py 33 passed（新增 3 用例：降级骨架带标题/无标题/真实正文混占位文案不误判）；ruff 通过；临时查询脚本用完即删。
- 部署：仅服务端重启。
- 遗留：存量 79 条已入库评论仍是旧文案（同步按 source_segment_key 幂等不会重跑），待用户拍板是否一次性 SQL 清理为占位文案或保留历史原样。
- 教训：外部平台 API 返回的"结构化内容"可能带平台侧生成的兼容降级内容，解析入库前不能只看"解析出了非空文本"，还要校验文本语义是否为平台占位文案；定位此类"文案代码里搜不到"的问题，先查数据（评论/消息表原始 JSON 备查字段）再怀疑代码。

## 2026-11-29 工单AI分析追问链路输出契约漂移修复（INC00002334448）

- 现象：prod 工单 INC00002334448 第二次（协同追问发起的）AI 分析失败，`AI_WORKER_RESULT_INVALID`，schema 违规为 `$.final_summary 额外字段 + $.suspected_systems[0..4] 期望 object 实际 string + $.diagnostic_plan 期望 array 实际 string`；Agent 端 resume 纠错重试一轮后输出违规清单与首轮**逐条完全一致**（复读），任务判死。
- 根因一（契约缺失）：服务端 `_build_prompt` 只说"输出严格按 schema 返回"，但从不给 schema 内容也不让模型读工作区 `result.schema.json`；`suspected_systems`/`diagnostic_plan` 仅在散文里提及名字，对象结构从未交代；`final_summary` 是模型自创字段（schema 无此字段，全代码库无定义）。同模型第一次手动分析成功纯属概率，触发器是追问文案"给出详细完整的操作流程"的叙事压力。
- 根因二（链路漏模板，用户直觉命中）：diff 两次任务 prompt 实锤——成功那次有「【选择提示词：工单分析追加默认提示词】」整段配置规则（prod 库 1809 字 POS 排查规则+“不破坏输出 schema”守卫语），追问那次整段缺失。原因：模板靠请求参数 `prompt_template_codes` 显式选择（ticket_vo.py），主弹窗带用户偏好传参；**协同追问链路（ticket_service.py 同步/异步两处）和日志拉取自动链路（ticket_log_pull_service.py:3426）构造 `TicketAiAnalysisRequestModel` 时都不传**。prod 数据验证：by=system 的自动任务 tplCodes 全为 []，"自动链路能带上"是错觉，自动成功只是模型没漂。
- 根因三（清洗层盲区+误报口径）：双侧镜像清洗层（TicketAiResultSchemaUtil / client_new TicketAiResultSchemaService）不覆盖"元素应为 object 收到 string"形态——端到端验证清洗后仅剩该形态阻塞；而失败诊断和纠错指令都在**未清洗的原始 payload** 上收集违规，把清洗层本可自动修复的 final_summary/diagnostic_plan 也列成"必须修正项"，误导纠错方向。
- 修复：
  1) 服务端 `_build_prompt` 第 9 条后注入动态结构契约段（`TicketAiResultSchemaUtil.build_object_array_contract_text` 从 schema 生成对象数组字段示例）+ 静态 final_summary 禁令 + 指读 result.schema.json；三个 `_build_prompt` 调用点（同步/异步/重试 fallback）传 `result_schema`；client_new fallback prompt 同口径同步。
  2) 清洗层双侧镜像新增规则 4：元素应为 object 的数组收到 string 时包进第一个**纯 string** 属性（suspected_systems→system、diagnostic_plan→objective；双类型属性如 step/priority 不承载，意图不明不动）。
  3) client_new 纠错指令（_build_worker_repair_prompt）与失败诊断改为**先清洗再收集违规**，纠错指令附正确结构示例。
  4) `TicketMessageCreateModel` 新增 `prompt_template_codes`（None=默认模板兜底、[]=显式不追加，保留用户清空语义）；ticket_service 两处追问构造透传+默认兜底（`AiPromptTemplateService.ANALYSIS_DEFAULT_TEMPLATE_CODE` 常量）；log_pull 自动链路默认追加该模板（模板停用自然跳过）。
  5) 前端协同追问编辑器「本次追问使用」区新增追加提示词多选（useOptions 的 analysisPromptOptions），默认取偏好 `promptTemplateCodes`，切换即存偏好与主弹窗共享。
- 验证：server pytest 80 passed（新增对象数组清洗 4 用例+prompt 契约 2 用例）；client_new pytest 13 passed（新增 4 用例）；ruff 通过；前端 build:prod 通过；**用本次 prod 失败现场（task_2077128203062272 两轮 result.json）端到端验证：新清洗规则后校验全部通过**（若当时已具备该能力本次任务可救回）。
- 部署：服务端重启 + 前端 dist + Agent（client_new）重打包。
- 教训：①"输出严格按 schema"不等于模型知道 schema——契约必须把结构写进 prompt 或指读 schema 文件，且要覆盖全部链路（模板选择是可选增强不是契约本体）；②同链路多入口（弹窗/追问/自动化）共享约束时，新增请求参数必须逐入口核对透传，漏一处就是静默行为分叉；③失败诊断/纠错指令的违规收集必须与正式解析链同口径（先清洗再收集），否则把可自愈偏差列为阻塞项，误导人工排查方向（本次排查初期就被错误信息带偏，以为是三类漂移全阻塞）。

## 2026-11-30 阿里云工单模块映射L1+AI分类模块白名单L2（仅部署阿里云，prod代码随分支但未部署）
- 背景：SN拉取工单的模块归属无规律可循导致未归类。三轮数据分析结论：①SN子分类（u_dfi_subcategory→ticketModle）与prod模块间存在高纯度映射（≥75%纯度11对、覆盖627子分类票的34%、期望准确86%）；②AI分类链路 moduleName 是自由文本、载荷候选无模块字典，是prod模块名变体（POS-客户端/POS - 客户端并存）的根因之一。
- L1（纯配置）：阿里云 moduleMappings 21→30条，新增9对高纯度子分类→模块 + 修正 Shelf-Label 落名（新数据9/12推翻此前1:1拍板）。标准名口径=有字典编码用字典名、非字典用prod主导字面量，每对只落一个名。
- L2（代码+配置）：AI分类模块白名单闭环。改动：ticket_auto_classification_service 注入 moduleOptions 候选（hrm_module字典名∪aiClassification.moduleOptions扩展名单）+ 回填白名单校验（resolve_ai_module：归一化大小写/空格比较→字典命中解析 module_id/module_code（优先同项目），扩展名只落快照不空写id，候选外丢弃，无候选保持旧行为）+ 已有模块值不被AI覆盖（force_reclassify除外）；ticket_light_ai_service 默认提示词补模块约束行；ticket_sync_config_service aiClassification 归一化白名单收编 moduleOptions。阿里云配置：runOnSnowPull=true + moduleOptions 15条扩展名单 + DB提示词 moduleName 行改为候选选择。
- 验证：新增逻辑单测9/9（fake session）、既有门控+契约测试28 passed、ruff通过（config_service 14个E501为存量）；部署后三服务RUNNING、startup complete、当日日志零ERROR（fastapi.err里sqlglot缺失与pull_source缺列为11-28/29历史遗留，DDL补列后已不复现）。
- 部署：scp三个py文件到阿里云 ~/qtr/api/... + supervisor重启fastapi/celery-worker/celery-beat + 两段SQL（提示词/配置）；直写库即时生效（load_sync_config每次直查DB无缓存）。回滚备份 ~/sys_config_automation_backup_20261130.txt。
- 教训：①先写测试再收尾——单测立刻抓到大小写抖动漏归一和"候选外任意名放行"两个真bug，fake session需区分实体查询与列查询；②改共享配置段前先查归一化白名单，未知键会被静默丢弃（moduleOptions首版就被normalize吞掉）；③生产库直查列差异比看报错日志可靠——pull_source"缺列"报错实为DDL补列前的历史日志，误判会白跑一趟。

## 2026-11-30 阿里云AI分类跑通三件套：密钥换绑+存量补跑+存量return缺失修复
- 密钥根因与修复：阿里云 sys_ai_provider 的 api_key/observability 密文是从 prod 复制的，用 prod JWT_SECRET_KEY 加密（Fernet按环境JWT密钥派生），阿里云解不开导致AI分类161条尝试全败。修复=脚本内存中 prod密钥解密→阿里云密钥重加密→仅回写密文（9个Provider+1条observability，明文不落盘），复核9/9用阿里云密钥可解。
- 存量补跑：nohup 后台脚本串行调 run_auto_ticket_ai_classification（占坑+成功门控内建），进程存活；⚠️日志路径基于 cwd（log_dir=os.getcwd()/logs），须在可写目录运行（sudo缓存期过期无法root跑）。
- 存量缺陷修复：_execute_classification 成功路径缺 return（HEAD 即缺失），同步主链路不消费返回值故未暴露，但批量重归类/补跑等解包调用方拿到 None 直接 TypeError（本次补跑全量 FAIL 假象即此）。补 return (ticket, {skipped:False,...})。教训：①"补跑全FAIL"别急着怀疑AI链路——loguru 日志显示分类成功回填完成，False 是调用方解包；②排查时 str(exc) 无堆栈误导定位，首次跑批必须带 traceback。
- 附带收获：B1 收编2对低门槛子分类规则（moduleMappings 32条）；顺带发现并修复了批量重归类功能的同一炸点。

## 2026-11-30 工单字段归属规则①.6项目/模块ID输入改下拉选择

- 背景：①.6 规则行的 projectId/moduleId 原为手工填数字（el-input-number），不便查看与设置。页面已有项目/模块选项接口（listTicketProjectOptions/listTicketModuleOptions，趋势指标条件枚举 ensureCustomTrendEnumOptions 在 onMounted 已加载一次），直接复用。
- 改动：仅前端 syncAutomation/index.vue——两列改 el-select（filterable+allow-create+clearable），新增 fieldRuleProjectOptions/fieldRuleModuleOptions 计算属性复用 customTrendEnumOptions 字典（值转 Number 对齐规则行数字模型，label="名称 (ID)"，首项 {value:0,label:'不写'} 兜存量 0 回显）；保存链路 useSyncConfig.js 的 Number()||0 归一化未动，allow-create 手工输 ID/清空/存量数据均兼容。
- 教训：同页已有字典数据时优先复用懒加载缓存（customTrendEnumOptionsLoaded），不要为下拉再发一次请求；数字模型与字符串字典值必须显式转 Number 对齐，否则回显匹配不上显示裸数字。
- 部署：仅 Web 重建 dist。

## 2026-11-30 ⑥卡片补 moduleOptions 可视化控件（前端+部署阿里云）
- 背景：AI分类模块白名单的扩展名单（aiClassification.moduleOptions）此前只能改库，无页面控件。
- 改动：useSyncConfig.js 三处（defaults/load/保存payload 重建段收编 moduleOptions 数组，去重去空）+ index.vue ⑥卡片新增「模块候选扩展名单」多选标签输入（el-select multiple allow-create，输入回车添加，带口径说明文案）。⚠️保存payload是白名单重建式——不收编该键则任何一次页面保存都会把已配的15条清空，这是本次改动的必要性所在。
- 验证：npm build:prod 通过；dist 不含 config.js（远端保留校验通过，BASE_API=/prod-api 原样）；新控件字符串在本地与远端 bundle 均可检索到；线上 index.html 已更新（10:48）。后端无需改（保存链路整dict+normalize已收编该键）。
- 部署：本地构建→tar→scp→解压覆盖 /home/xj/qtr/web/vueapp（静态文件无需重启服务）；部署前备份 config.js 到 /tmp/vueapp_config.js.bak。
- 教训：改这类"配置段落重建式"前端表单时，必须同时核对 load/defaults/save 三处，漏一处就是静默丢配置；dist 是否包含环境文件要先 ls 确认再覆盖。

## 2026-11-30 临时脚本目录治理：server/scripts整目录退git跟踪+根scripts删除
- 背景：git status 长期被散落在 server/ 根目录的 _tmp_* 临时脚本污染；server/scripts 下 17 个文件（含 4.2MB 工单 PII 备份 JSON 和含 ServiceNow 账密的 sn_ticket.py 险些入库的姊妹文件）跟踪口径混乱——pycache/output 忽略、脚本入库、凭证文件靠逐条 gitignore 拦截。
- 改动：①server/_tmp_aliyun_reclassify.py/_tmp_snow_config.py/_tmp_aliyun_mapping_draft.json 及 scripts/configure_snow.py、scripts/sn_ticket.py 全部移入 server/scripts/；②.gitignore 以 `server/scripts/` 整目录规则替换原 `server/scripts/output` 与 scripts/ 三条凭证白名单规则；③git rm --cached 移除 17 个已跟踪文件（工作区保留）；④根目录 scripts/ 删除。规则同步进 AGENTS.md「工作原则」。
- 核查结论：已提交内容中无真实账密（configure_snow.py 仅 111/222 占位）；唯一隐私是 backup_description_concat_20261003.json（164条工单，客户姓名/电话）——工作区已退出跟踪，但 git 历史仍有一份，历史清洗与更早的 appSecret/DB密码历史泄露旧账一并悬置。
- 兼容性：configure_snow.py 项目根定位候选含 HERE/.. 与 HERE/../server 两级，移动后已确认无需改代码。
- 教训：临时脚本先斩后奏散落根目录是 git status 污染与凭证误入库风险的双重来源；整目录忽略比逐文件白名单可靠，但代价是"正式代码绝不能放进被忽略目录"这条反向约束必须写进 AGENTS.md 防呆。
- 待用户提交：git rm --cached 的删除暂存 + .gitignore/AGENTS.md 修改。

## 2026-11-30 SN无项目工单报障人组合归属规则写入阿里云

- 背景：84 条 SN 无项目工单按 prod 同工单号实际归属对照，location+报障人组合可唯一确定 37 条（Guest 3 条剔除、Tengku/George Zipagan 歧义 12 条不配）；报障人单独判断全部不需要（组合已够），符合"现有字段优先、不唯一才叠加报障人"原则。
- 改动：阿里云 `ticket.sync.automation` 的 ticketFieldRules.rules 由 6 条追加 34 条 location+reporterName 组合规则（contains+and 写法与既有规则一致，moduleId=0），目标 projectId 全部对齐现有 projectMappings；纯配置无代码改动。
- 验证：40 条 condition 本地真实求值器语法全通过；样例命中/不命中行为正确；落库读回 40 条 enabled=true。
- 备份：原配置 /tmp/ticket_sync_automation_backup_fieldrules.json（阿里云端）；脚本 server/temp/prod_sync/apply_field_rules_aliyun.py（幂等按名去重）。
- 教训：组合唯一性是历史统计（部分 n=1），无自动失效提醒，需定期用 prod 对照模拟脚本复检；analyze/simulate 系列脚本含 prod 凭证仅存 server/temp 不入库。

## 2026-11-30 阿里云工单原数据清理（重拉验证归属规则前清库）

- 操作（用户确认）：删除 SN 工单 1405 条及关联 ticket_event/ticket_message/ticket_status_history 各 1405 行、sys_ai_task_execution 关联工单记录 433 行（source_type in ticket/snow_pull_auto_category）；复核全部清零。
- 不动项：sys_config（70 行，projectMappings/ticketFieldRules 40 条规则/凭证等全保留）、ticket_version 82 条（版本字典，first_ticket_id 与现存工单零关联）、embedding_record（来源不明不碰）。
- 备份：/tmp/ticket_repull_backup_20261130.sql.gz（5.3MB gzip，mysqldump 5 表，Dump completed 校验通过）。可恢复：gzip -dc | mysql apitest。
- 教训：①脚本文件名带 .sql.gz 但实际是纯文本（mysqldump stdout 直写文件未接 gzip 管道），校验逻辑按 gzip 走导致误判"备份不完整"；②gzip -f 压缩已含 .gz 后缀的文件会生成 .gz.gz，rename 时注意；③旧版 mysqldump 不支持 --set-gtid-purged 参数。
- 目的：重跑 SN 同步验证新增 34 条 location+报障人组合归属规则的匹配效果。

## 2026-11-30 模块映射配置更新后本地重放回填工单模块

- 背景：用户更新阿里云 moduleMappings（新增 POS-管理端/客户端/销售回传/促销等 moduleCode）时同步已完成，41 条单的 ticketModle 快照在旧配置下未解析出模块。
- 方案：本地重放——导出工单 efm.ticketModle 快照+现值、moduleMappings、hrm_module 全表（1328 单），本地 sqlite 内存库灌模块表，用真实 resolve_module_by_ticket_modle 按 detect_fields 同口径（resolved>mapped>空）重算；41 条全部为"无模块→设新模块"，0 改值 0 清空；带现值校验回写 41 条成功 0 跳过。
- 关键坑：①本地重放必须 import 前设 DB_TYPE=sqlite（BaseModel 的 sqlite 兼容分支把显式主键降级+自增 id，否则 create_all 组合主键 autoincrement 编译失败）；②hrm_module 表无 del_flag 列；③cur_module_name 有值但 module_id=None 是拉取时 ticketModle 文本直写 module_name、解析未命中所致，非异常。
- 口径保证：重放与同步共用同一解析器代码，未来模块映射变更可复用此三脚本（export_module_replay_input / replay_module_resolution / apply_module_replay_updates）。

## 2026-11-30 ①.5 工单→人员映射条件变量口径分析+表头小问号说明
- 背景与结论（只读分析后实施）：条件字段字典三层叠加——①`ticket_to_condition_fields(sync_object)` 载荷模型字段为基底（映射前原值）；②`external_field_mapping` 快照键（fieldMappings 的 targetField 名，如 ticketVender/ticketStore/location）仅在模型无同名键且值非空时补充（映射前原值）；③overrides 仅覆盖 4 组键：module_id/module_name/module_code/project_name/project_code/merchant_name/status（映射后识别值，识别失败不覆盖回退原值）。
- 关键口径坑：`merchant_name`（映射后商家显示名）与 `ticketVender`（外部原始商家字段）不是一回事；①.6 字段归属规则在模块映射**之前**求值（无 overrides，供其短路映射链），①.5 在映射**之后**求值，两处 `module_name` 语义不同属既有设计非缺陷，本次不动。
- 实施：①①.5 卡片「工单条件」列表头加 el-tooltip+QuestionFilled 小问号（复用本页 category-expand-help 既有形态，tooltip 内容限宽 360px 分段速查）；②ticket-sync-automation.md 二点五小节补"条件变量分层与映射口径"细则（含 ①.6/①.5 求值时机差异）；③updates/history.md 一句话摘要。
- 验证：web `npm run build:prod` 构建通过、dist 已生成。纯前端+文档改动，无后端/契约变化。
- 部署：Web 重建 dist（已构建），服务端无需重启。

## 2026-12-01 飞书话题交互能力方案定稿（未实施）
- 背景：用户提出话题卡片加操作按钮（改状态/处理人）、@机器人续析、@机器人统计并回发文件、用户原话对应常用 SQL 四项需求。
- 探查结论：卡片回调（card.action.trigger）后端零链路，是全部交互的前置基建；改状态/改处理人、AI 追问（extraInstruction+resume）、unidata 只读执行/批量导出 ZIP、飞书文件上传+话题文件回帖均已有现成能力可拼装。
- 平台机制定案：同一 app_id 多条 ws 长连接时事件只随机投一条连接（多实例共用应用会漏收，须单连接）；HTTP 回调需公网 HTTPS（已有 ticket.tinkerlab.top+caddy 可复用）；飞书平台同类型订阅二选一，故"双通道"=配置键切换（ws 默认）+同一处理 service+幂等去重，非并存。
- 用户拍板：按钮权限一期不限用户（群白名单即放行，群内全员可操作），后续再做按工单状态限定角色；LLM 意图识别走轻量 AI 路；不做自由 NL→SQL，做常用 SQL 白名单+LLM 选择+卡片确认。
- 文档：wiki/features/ticket-feishu-interactive-plan.md（分期：一期卡片回调基建+低风险按钮→二期@续析→三期统计发文件→四期常用 SQL 意图识别）。

## 2026-12-01 飞书话题交互一期+二期实施（卡片快捷操作+@机器人AI指令）

- 实施（设计方案见 wiki/features/ticket-feishu-interactive-plan.md，本期完成一期+二期）：①一期=卡片回调基建+快捷按钮：新增 `ticket_feishu_card_action_service`（幂等按 event_id TTL去重/群白名单=groupPush路由chatIds并集/两段确认90s意图窗/合成操作人 user_name=feishu:{open_id}/toast反馈不替换卡片），ws listener 注册 `register_p2_card_action_trigger`（SDK响应可直接返回toast），HTTP 回调分支 `POST /ticket/webhook/feishu/card`（challenge+AES-256-CBC key=sha256(encrypt_key) 解密+可选token校验，用 cryptography 不引新依赖）；AI 结果卡 enable_card_actions 开关渲染 ✅标记已解决/🗂关闭工单 callback 按钮；②二期=新增 `ticket_feishu_command_service`：@机器人+关键词前缀（继续分析=resume复用会话>重新分析>分析）触发 create_analysis_task_services_async（extra_instruction=剔除@占位符正文，skip_question_message=True 防双份输入，指令消息不落评论），bot open_id 经 /bot/v3/info 按 appId 缓存1h（解析失败降级任意@触发），message_id 幂等+话题30s限频，异步回帖确认。
- 配置：messageSync 新增 cardActionEnabled/aiCommandEnabled（默认False零行为变化），后端默认块+归一化、前端 useSyncConfig.js 三处键清单+index.vue 两个开关同步加（读写两端显式键列表必须同步改的老坑已遵守）。
- 关键坑：①UserInfoModel 开 camelCase 别名且无 populate_by_name，snake_case 入参静默变 None（user_name 丢失），必须传 userName/nickName 别名键；②两段确认初版逻辑写反（新登记返回0.0为falsy直接执行），重构为 _consume_intent 返回"是否存在既有意图"；③pycryptodome 是传递依赖不可直接 import，AES 改用 python-jose[cryptography] 带来的 cryptography；④飞书平台卡片回调"长连接/回调地址"二选一由控制台决定，双通道处理器收敛同一 service，无需代码配置切通道。
- 验证：新单测 24 passed（card_action 13 + command 11），群推送存量 51 passed，ruff 改动文件全净（37个存量E501不在改动区间），前端 build:prod 通过。
- 部署欠账：服务端重启 + Web 重建 dist（已构建）+ **用户在飞书开放平台后台把卡片回调切到长连接接收**（不切则按钮无反应）+ 同步配置开启两个开关。
- 后续迭代：改处理人按钮（2.0卡片选人组件）、按工单状态限定可操作角色、统计文件发话题（三期）、常用SQL意图识别（四期）。

## 2026-12-01 Agent侧Codex任务级config.toml重复ticket_diag段头修复

- 现象：Agent 任务启动即抛 `tomllib.TOMLDecodeError: Cannot declare ('mcp_servers', 'ticket_diag') twice`，卡死在 `copy_model_catalog` 解析任务级 config.toml（ticket_ai_codex_config_service.copy_task_home_files 内）。
- 根因链（三步复合）：①`_trust_codex_workspace` 的段落正则 `(?ms)^header$.*?(?=^\[|\Z)` 段落边界只认 `[` 开头的行，不认注释行；②首次运行时信任段后紧跟 diag 托管块，托管块以 `# --- ticket-diag mcp begin (managed) ---` 注释开头，重试替换信任段时把 begin 标记一并吞掉，留下无标记孤儿段；③diag patch 幂等删除靠 begin 标记定位，找不到标记→跳过删除直接追加新块→重复段头，tomllib 与 Codex CLI 解析都拒绝。
- 修复（三处）：①信任段正则边界补 `|^\s*#`，重试不再吞注释标记（根治）；②新增 `TicketAiCodexConfigService.remove_ticket_diag_sections`（不依赖标记、按段头整段移除，含孤儿段），在 copy_task_home_files 解析模型目录前调用（启动自愈）+ diag patch 追加前调用（写前自愈）；③本地扫描全部任务工作区，确认仅 2 处受损（ticket_2077817903344640 重复段头已炸、ticket_2075588780784640 单孤儿段待炸），已用临时脚本清理（清理后 tomllib 解析验证通过，脚本用完即删）。
- 防腐：新增单测 5 个（清理含孤儿段/清理无改动短路/copy_task_home_files 自愈重复段头/信任段重试保留 begin 标记/既有回归），28 passed。
- 教训：文本级 TOML 托管块 patch 的段落正则，边界必须同时止于段头与注释行；幂等删除不要依赖单个标记行定位，按段头（唯一归属方）整段清理更稳。
- 部署：Agent 重启（client_new 源码态）后重试任务即可；服务端/Web 无改动。

## 2026-12-01 飞书统计指令链路实施（三/四期合并：@机器人统计→意图识别→文件发话题）

- 链路：话题内 @机器人 +「统计」前缀（command service 关键词表加 stats 类型路由）→ 意图识别（轻量AI一次调用，候选白名单=已启用统计方案 customStatisticsProfiles + 全部常用SQL片段 unidata_sql_snippet，输出严格JSON type/code/snippetId/variables/confidence，阈值0.5，未命中回帖候选清单）→ 分支：①统计方案=run_profile_async 直跑（只读聚合）→ 分组结果转 xlsx 发话题；②SQL片段=服务端变量替换（新 util unidata_sql_variables，与前端 unidataSqlVariables.js 同口径）→ 落待确认表 ticket_feishu_stats_pending（snow id，10分钟有效期）→ 回 2.0 确认卡片（按钮只带 pendingId，SQL 不进按钮载荷）→ 卡片回调 stats_execute 确认占坑（pending→confirmed 乐观迁移防并发双执行）→ 后台守护线程 asyncio.run 临时循环执行。
- 关键设计：①执行线程会话全走 BridgeAsyncSessionLocal（NullPool 桥接引擎，镜像 image-sync 模式），数据源 uses_agent_proxy 类型直接拒绝（Agent 代执行依赖主循环 WS 连接，第二循环不可触碰）；②数据源解析：指令尾部「数据源:xxx」显式指定 > 唯一启用数据源兜底 > 多数据源回帖要求指定；③意图 Provider 解析 aiStatsIntent 节 → 回退 aiClassification → translateConfig（零额外配置）；④新增 send_feishu_file_reply_async（notify 服务异步文件回帖，事件循环内禁同步 httpx）。
- 坑：①DAO 占坑初版无条件返回最新记录，重复确认无法区分"已处理"，改为 rowcount>0 才返回记录否则 None；②UnidataDatasourceOptionModel 字段是 code 不是 value；③确认卡片按钮载荷不能放 SQL（尺寸限制），pendingId 中转设计。
- 配置：新增 aiStatsIntent 节（SECTION_DEFAULTS + default_sync_config + 保存归一化三处同步），无独立前端卡（imageRecognizeConfig 先例），启用跟随 messageSync.aiCommandEnabled。
- 验证：新单测 17 passed（变量替换/意图解析/候选构建/分支/DAO占坑/回调分支，DAO 用真实 ORM 内存库），相关存量回归 108 passed，ruff 改动文件全净。前端无改动（无新 UI）。
- 部署欠账：服务端重启（新表由 create_all 自动建）；与一期共用飞书后台卡片回调长连接配置 + aiCommandEnabled 开关。

## 2026-12-02 工单人员角色映射化改造：一线与报告人解耦 + 三槽位复写

- 背景：运营模式从"飞书表格分单（报告人=分单一线）"切到 SN 直拉后，一线人员应表达内部一线归属而非外部提单人。用户纠正确立三层模型：外部原始字段 → 字段映射（内部标准字段）→ 内部列；规则条件可读两层、输出只写内部列、下游全读内部列；外部字段不允许跨角色写死直填。
- 三处写死根因（git 考古至 be2de14c 2026-08-07 初版）：①detect_fields 两分支 reporterName 直写一线（跨角色，不在任何映射配置里）；②一线为空回退 reporter_name 双保险；③payload merge 一线→reporter 联动回写（当时一线=提单人同源语义，SN 场景下已变角色污染）。
- 改造（按用户拍板：三槽位全复写 + 字段映射支持一对多）：①删三处写死；②detect_fields 一线改读映射产出 firstLineAssigneeName/Email（A6 提取字典补两键）；③ticketAssignments 三槽位补位→复写（去掉 not xxx_name 前置判断，与 statusOverride 同语义；规则 firstLine 邮箱键从遗留 reporterEmail 改 firstLineAssigneeEmail，notify 链 candidate_keys 已有该键）；④SN DEFAULT_FIELD_MAPPINGS dict→成对 list（支持同 sourceField 多 target；配置覆盖按 sourceField+targetField 成对匹配替换/追加），默认加 caller_id/requested_for/request_item.requested_for→firstLineAssigneeName 三行（一线默认=报告人保持现状语义平滑兼容）；⑤外部推送入口 firstLineAssigneeName 改条件回退（显式信号优先，快照键只在显式携带时写）；⑥飞书链人员名/邮箱提取白名单加 firstLine 两键；⑦enrich 快照键 PERSON_SNAPSHOT_KEYS/EMAIL_BY_PERSON_KEY 补 firstLine 对；⑧工单列表+导出加"报告人"列（reporter_name 解耦后即真实提单人，筛选/排序链路现成）；⑨前端字段映射目标下拉（externalSyncRequiredFieldOptions=外部字段模型唯一事实源）补 firstLine 两键+reporterEmail 等，存量环境需在②外部字段模型弹窗手动补。
- 行为变化：规则未命中单一线保持现值/映射默认值（新建无映射为空）；存量 SN 单下轮同步规则复写自动收敛无需回刷；SN assigned_to 规则命中时被规则人覆盖（原始值留 currentAssigneeName 快照）；bitable 链同步切换（报告人只落报告人字段）。
- 坑：①默认映射改 list 后测试用 dict.get 断言炸（预期内改 pairs 断言）；②误把 April backup stash pop 出来产生 webcase UU 冲突，checkout HEAD 还原后工作区恢复，教训=stash pop 前必须核对 stash 索引内容；③删直写后 reporter_person/reporter_email 死变量 ruff F841 清理；④快照构建在 data 赋值前执行，条件回退读原始载荷是预期语义。
- 验证：新增 2 用例（一线不联动污染 reporter / 规则复写有值一线+appliedEmails 键名），mapping_boundary 68 passed，ticket 全量 1015 passed，ruff 改动文件全净（sync 目录 18 个 E501 为存量）。文档：ticket-sync-automation.md 二/二点五节同步更新（复写语义+一线映射说明+删除过时的"外部优先保护/改映射名绕过"指引）。
- 部署欠账：服务端重启 + Web 重建 dist；配置动作：ticketAssignments 补配三槽位规则（一线为 SN 场景核心）。

## 2026-12-02 飞书统计指令改走导数任务 + 大数据导数能力配置化（用户拍板落地）

- 背景：用户澄清 SQL 统计要走大数据批量导数任务链路（ZIP 是啥发啥），并拍板：①超上限提示不截断；②上限调到 1000 万且配置化；③agent 留存 TTL 跟配置走（二期实施，本次未做）；④ZIP 超 30MB 回帖缩小范围提示；⑤工单统计改直接回飞书卡片不发文件。
- 现状探查结论（改造依据）：批量导出上限 100 万/保留 24h 均为硬编码常量（service/VO 两处）；数据回流两条路径——未开代理网关=服务端 httpx 直连（不经 agent），执行节点代理=每批 1 次 WS 内存透传（agent 不落盘，5KB 分片、聚合上限 20MB/4096 片）；agent 已有受控资源库（requestType=7 file_publish/manifest/TTL）可承载二期留档。
- 改造：①新增 unidata_batch_export_config_service（sys_config 键 unidata.batchExport：maxTargetRows 默认 1000 万、fileRetainHours 默认 24h，边界钳制 1 万~1 亿 / 1~720h），service 创建校验与惰性清理改读配置，VO 移除 le 上限（服务层校验），前端弹窗 max 放宽；②runner 新增任务终态回调注册表（register_completion_callback，COMPLETED/FAILED/CANCELED/空结果/批边界取消五处终态触发，回调主循环内执行异常互不影响）+ 主循环引用登记（server lifespan set_main_loop）；③飞书统计 SQL 分支重构：确认占坑后 run_coroutine_threadsafe 把 create_task 提交主循环（桥接临时循环里 schedule_task 的 asyncio.create_task 会随循环死亡——这是废弃桥接直跑方案的关键原因），truncate_when_over=False，owner=feishu:{open_id}；终态回调 COMPLETED≤30MB 直接上传 ZIP 发话题 / 超 30MB 回帖提示 / FAILED·CANCELED 发原因，回写待确认记录终态（新增 export_task_id 列）。工单统计分支改回 2.0 卡片（分组计数 markdown 表格，30 组截断）。SQL 意图阶段即校验数据源必须网关类型（直连 DB 提前提示）。
- 坑：①确认提交失败要把待确认记录状态回退 pending 允许重试（占坑后提交失败不回退会永久卡死）；②UnidataBatchExportCreateModel 移除 le 后上限完全靠服务层提示；③python heredoc 里替换 "\n".join 会被解释成真实换行破坏字符串（用 chr(10) 规避）。
- 验证：新增测试 22 passed（配置合并钳制/回调触发隔离/主循环登记/统计分支卡片/提交失败回退），相关回归 133 passed，ruff 改动文件全净，server.py 导入冒烟通过，前端 build:prod 通过。
- 部署欠账：服务端重启（无建表——待确认表上期已建，本次仅加列 export_task_id，⚠️若上期表已在环境建过需手动 ALTER 加列）+ Web 重建 dist（已构建）+ 飞书后台卡片回调长连接 + 开关（同上期）。
- 二期待办：agent 侧留一份（requestType=10 加 persist 参数 + 受控资源库 + TTL 跟 unidata.batchExport.fileRetainHours 同源）。

## 2026-12-02 发起AI分析弹窗提示收敛为小问号 + 版本号归组到分析日志上方

- 需求：弹窗提示信息太多，全部规整到小问号（问号不换行、与表单控件同行）；版本号设置放在分析日志上面（两者同属分析输入），其余为基础执行内容设置。
- 改动（仅前端 TicketDetailWithList.vue，纯 UI 无逻辑变化）：①复用既有 HelpTip 组件（ticket/components/HelpTip.vue，点击弹出富文本气泡）替换 6 处 form-item-tip 长提示（执行器/分析日志/强制刷新/MCP 自助取证/结果回帖工单群）+ 版本下拉 placeholder 说明也进问号；②底部 el-alert（aiPromptHintTitle/aiPromptHintDesc 默认提示词叠加说明）移入「查看本次自动加载的提示词层」折叠标题旁问号（@click.stop 防触发折叠切换），aiPromptHint 两个 computed 保留复用；③版本 form-item 从表单首位移到「分析日志」正上方；④折叠面板内部两处裸 form-item-tip 类改名 ai-prompt-layer-meta 并补样式（全局与本文件原本均无该类定义，属无样式裸类）；⑤弹窗表单加 .ai-analysis-form 类，scoped 深度选择器将 el-form-item__content 改 flex-wrap: nowrap（问号同行不换行的关键），内容行内 el-select/el-date-editor/el-input-number/el-switch 改 flex:1 可收缩给问号留位，radio-group 保持内容宽度；折叠标题 span inline-flex + nowrap。
- 坑：①form-item-tip / ai-prompt-layer-* 全库无样式定义（纯裸类名靠浏览器默认渲染），排查样式来源耗时；②强制刷新/MCP 两段长文案按开启/关闭拆成两个 p 段，气泡内可读性更好。
- 验证：vite build 通过（TicketDetailWithList chunk 正常产出）；未跑浏览器人工回归（纯展示层，无交互逻辑变化）。
- 部署：Web 重建 dist 即可，无服务端/Agent 改动。

## 2026-12-02 Agent worker 子进程 GBK 编码双坑修复 + 响应可靠投递（先落盘后发送+补交窗口）

- 背景：目标机 Windows 默认 ANSI 代码页 GBK，工单 AI 分析链路两类编码崩溃 + 21:03 实锤一次「worker 成功但结果未回传服务端且无自动恢复」事故，三问题一并修。
- 问题1（GBK 编码）：client_new 两类 subprocess.run 只给 text=True 不带 encoding，Windows 默认跟随 ANSI 代码页。写 stdin 崩在主线程（UnicodeEncodeError 提示词含 \xa0）；读 stdout 崩在 subprocess 内部 reader 线程（UnicodeDecodeError 只记 CRITICAL 不拦截但输出全丢）。修复=三处统一加 encoding="utf-8", errors="replace"（_run_worker_process 已修、_run_git_command 与 codex 版本探测本次补齐）。
- 问题2/3（结果不回传+无恢复）方案A（先落盘后发送+补交窗口）：_send_response_with_recovery 重写为 _enqueue_pending_response 先落盘→发送→成功打 sentAt 标记保留（覆盖半关闭竞态：可能实际已到但 ACK 丢失）→重连后 _flush_pending_responses 补发（排序未发送优先、按 sentAt/queuedAt）；未发送成功清除、失败 retryCount++ 保留；已发送补发一次后无论成败清除（防永久滞留）。幂等靠服务端既有重复分片忽略（old_chunk==data_chunk return）。此前唯一兜底=发送抛异常直接丢 + 服务端 5009→pending_recovery 依赖回传成功才有缓存可捞，重连不补发=死路。
- 新增测试 client_new/tests/test_agent_pending_response_delivery.py 7 用例（失败保留/成功打标保留/重复入队不覆盖/排序未发送优先/补发失败也清除/未发送失败保留/成功清除），全部通过。测试手法：WebSocketClient.__new__ 跳过真实连接 + patch PENDING_RESPONSE_FILE 指向临时文件 + 可编程失败注入。
- 坑：①PyInstaller 打包后源码不以 .py 落盘，运行包内无法抽查源码文本，验证靠构建产物时间戳+运行日志；②远程部署脚本 Copy-Item 复制目录时把内容直接放进目标（不嵌套同名子目录），备份 storage 恢复时路径层级要想清楚；③PowerShell ConvertFrom-Json 遇 GBK 乱码中文值直接报错，读远端 JSON 用 findstr/裸输出更稳。
- 部署：目标机 10.12.211.179 已完成热更新（备份 storage→替换目录→恢复 storage→schtasks 重启），agent 已连 test 环境状态[connected] 能力上报 version=1.2.2.0。

## 2026-12-05 相似工单向量化补 SN 场景（snowPull 独立场景键，默认关）

- 现象（阿里云）：SN 工单同步时向量刷新全部被跳过（当日 291 次"跳过工单场景向量刷新 scene=externalSync"实锤），向量数据 1806 条全靠"相似查询补偿"链路（similar_query_compensation，用户打开详情页触发）与既有存量补的，SN 新单无实时向量。
- 根因：①ticket_sync_post_process_service 的 vector_scene_map 漏 snow_pull → SN 工单落入 externalSync 兜底，而阿里云 similarity.config 的 sceneTriggers.externalSync=false → 全跳；②sceneTriggers 配置段/默认配置/前端配置页均无 snowPull 键（与 aiSyncExtract 场景键缺失同款模式）。
- 修复：①vector_scene_map 加 "snow_pull": "snowPull"；②DEFAULT_CONFIG["sceneTriggers"] 加 "snowPull": False（用户拍板默认关，保持存量行为；归一化循环遍历 DEFAULT_CONFIG，3 处循环自动纳入新键无需额外改）；③web similarityConfig/index.vue 场景开关加 SN 选项（sceneOptions+默认值，加载/保存是展开合并自动覆盖无需另改）。
- 与补偿链路的关系：similar_query_compensation 不走场景开关（refresh_ticket_vector 直执），场景键修好只是让"同步时实时刷新"成为可选；未开启时现状（查询时补偿）继续工作。
- 配置数据：阿里云 ticket.similarity.config 的 sceneTriggers 已构造 snowPull=true 的 UPDATE SQL 上传至 /home/xj/sim_cfg_snowpull.sql（转义+JSON 可逆性已校验），按"数据处理由用户执行"规则留用户执行；执行后 SN 工单同步即实时打外部 Embedding API（注意单量与 API 开销，不执行则维持补偿链路）。
- 验证：embedding/similarity/vector 相关 63 passed + ruff 改动文件清零；提交 e490184e。
- 部署欠账：服务端重启 + dist 重建 + （可选）用户在阿里云执行 SQL 或在配置页开 SN 开关。

## 2026-12-04 SN 工单 AI 自动分析断链修复（级联死代码 + snow_pull 提取场景键缺失 + modifyTime 兜底）

- 现象（阿里云环境）：ticket_ai_analysis_task 与 ticket_log_pull_record 均为 0 条，SN 工单自动拉日志 36/36 跳过（reason=参数不完整：storeId 未匹配 org_no + posNo/SCO + modifyTime），自动 AI 分析被联动跳过。prod 正常（770 条 AI 任务），差异根因=prod 成功链路在 bitable_pull 场景（工单门店生来是纯数字 sap 编码精确匹配直过），阿里云在 snow_pull 场景（SN 门店是自由文本如 `1449 Thomson Road (SEHK-1449F)`）。
- 根因1（级联死代码）：12-03 提交 52aea15b 的门店级联提取补位挂在 `if not store_id and ticket_store` 条件下，而 resolve_store_by_external_value 失败契约是"原样透传门店原文"（store_id 恒非空）→ 条件永假，级联从未执行（部署端日志"门店级联提取命中"0 条实锤）。候选提取函数、四级联仲裁、字典数据（SEHK 编码数字段=sap_org_no，1171/0489/0670/0225 等全部在池）三层分别实跑验证全部正常，就卡在接线条件。
- 根因2（场景键缺失）：is_sync_extract_enabled_for_scene 的 scene_field_map 漏登记 snow_pull → aiSyncExtract.snowPullEnabled 是死键，SN 工单 AI 统一提取（posNo/scoNo/logDate/storeName 来源，prod 同款链路）被代码层拦死（当日 289 次"场景 snow_pull 未启用"跳过实锤）。web 开关（syncAutomation index.vue/useSyncConfig.js）读写两端都存在，纯后端缺键。
- 根因3（modifyTime 兜底不认 SN）：resolve_auto_log_pull_modify_time 的 raw_payload 白名单只认顶层键，SN 负载时间嵌套在 record.sys_updated_on/sys_created_on（INC00002304202 实证有值）导致 modifyTime 恒空。
- 修复：①失败契约改为返回 ("", "")（resolve_store_by_external_value + 调用方 automation_service matched 注释/payload_service 防护注释同步收敛）；②scene_field_map 补 "snow_pull": "snowPullEnabled"；③raw_payload 兜底追加 SN record 内层 sys_updated_on（优先）/sys_created_on。原始数据保全口径不变：门店原文经 external_field_mapping.ticketStore 快照 + hints.sourceStoreCode 双落点留痕，手动拉日志弹窗提示消费 sourceStoreCode 不受影响（前端 LogPullConfigFields.vue/useLogViewer.js 链路已核）。
- 测试：test_ticket_sync_store_hints_space 的透传用例改为锁定新契约（storeId="" + sourceStoreCode 保全断言）；test_ticket_store_cascade 新增 ResolveStoreEmptyOnMissTests（失败空串/唯一候选正常映射）。相关 10 个测试文件 123 passed + ruff 清零。
- 关键结论（勿重查）：ticket.source=external_sync 是写死常量（SOURCE_CODE），所有同步管线工单同值，SN 场景在 extra_data.sync_state.sync_scene；sys_job 空不是本次断点（自动链路由同步实时驱动，prod 也只登记了测试/促销任务）；分支兜底不前置（AI 任务创建后 Agent 自带 ls-remote 兜底+repoResolution 回传）。
- 部署欠账：阿里云/服务端重启 + dist 重建（文档改动）；改后预期 SEHK 编码类/前缀数字类门店级联自动命中（字典已验证覆盖），posNo/logDate 由 AI 统一提取产出（需确认阿里云 aiSyncExtract.snowPullEnabled=true 已配置——已确认 true），剩余不可自动化的只有字典真没有的门店与办公室/SSC 单（SSPH/DHHK 形态，设计内过滤）。

## 2026-12-04 关联已有问题搜索 moduleId 过滤误杀修复

- 现象：INC00002357902 工单详情"关联已有问题"弹窗搜"截断"搜不到 ISS202608262043357173623808（标题/摘要均含"截断"）。
- 排查（prod 只读探查，脚本用完即删）：前端 `searchIssuesForBind` 固定携带工单 `projectId`+`moduleId`（TicketDetailWithList.vue），后端 `get_issue_list` 对两者等值过滤；该问题实例 `module_id=NULL`、工单 `module_id=2039163121716224` → 等值比较排除 NULL，带 module 过滤 0 命中、仅 project 过滤 1 命中。项目归属一致非缺口，唯一差异字段就是模块。
- 修复：前端去掉 moduleId 参数，只按项目收敛（问题实例模块经常为空，AI/手工创建都未必填，模块级等值过滤在关联场景过严）。后端语义不动——问题列表页同接口按模块筛选是显式查询意图，保留。
- 文档：ticket-issue.md 常见问题补"关联搜索范围"口径 + updates/history.md 一句话摘要。
- 验证：npm run build:prod 通过；其余调用点核对（工单列表页问题弹窗、问题实例页）均不带 moduleId 或为显式筛选，不受影响。
- 部署欠账：Web 重建 dist（提交 f35f4f51 + fcad500b）。



- 背景：INC00002359181（HKVMS GV 差异日报）话题内统计指令"不智能"——12-04 三次意图均正确命中 snippet 但取消未执行。排查定案三缺口：①snippet 全硬编码无 `${变量}` 占位符，LLM 识别出日期/券号也无槽可填（7 条 pending variables_json 全 `{}`）；②意图提示词看不到工单内容，无法从工单描述提取 voucherNumber（提示词规则只允许"从用户原话"提取）；③阿里云诊断配置两表 0 条，表结构/字段注释知识为空。
- snippet 模板化（纯配置，阿里云已执行并验证）：snippet 15/18 硬编码 vender_no/日期改 `${venderNo}/${startDate}/${endDate}`，snippet 23 单值改 `voucher_number IN (${voucherNumbers})`（单值放 IN 兼容老用法）；sys_config 新增 `unidata.statsCommand` = `{"defaultSource": "prod"}`（数据源五级解析第③级兜底，该键无 UI 入口只能维护库）。备份 `~/snippet_syconfig_backup_20261204.sql.gz`。
- 工单上下文注入（代码）：统一意图层 user_prompt 新增【工单上下文】块（标题+商家/模块快照+描述截断 6000 字符，`_build_ticket_context_block` 工单缺失/空内容返回空串退化原口径）；系统提示词规则改为"变量值优先从用户原话提取；用户说按工单统计时从工单描述表格提取字段值（voucherNumber 列提取为逗号分隔列表、日期提取为 YYYYMMDD）"。
- 值级安全防线（代码）：`unidata_sql_variables` 新增 `split_list_values/sanitize_scalar_value/normalize_list_value` 纯函数；统计执行层 `normalize_intent_variables` 按变量名关键词（numbers/ids/codes/list 等）分流——列表值拆分隔符→逐项白名单校验（数字/字母/下划线/短横线/点）→双引号拼接供 `IN (${变量})` 嵌入；标量值剥成对包裹引号（LLM 常见包装产物）后白名单校验。脏值整体置空串（apply_sql_variables 视为缺失→回帖提示），绝不嵌入、不转义兜底。
- 关键坑（测试抓出真实缺陷）：注入串 `abc" OR "1` 被"先拆分再逐项校验"原子化成 abc/OR/1 三个干净项全部通过——引号在拆分剥引号步骤被吃掉。根因修复=结构字符守卫（引号/括号/分号/--/块注释）必须放在拆分之前对原始值整体拒绝；标量单值则先剥一对成对包裹引号再守卫（非成对引号剥不掉自然落入守卫拒绝）。
- 诊断配置 prod→阿里云导入（纯配置）：prod `ai_diag_config_entry` 17 条（知识 6/资源 11，含 code_repo/playbook）+ `ai_diag_db_column_dict` 549 行（cpos_df 15 表含 voucher_opt_record 25 字段注释 + dmall_order 3 表）幂等导入（INSERT ON DUPLICATE KEY UPDATE，主键原样保留）；4 个 project_id 阿里云字典同 ID 零差异验证后才带 scope 过去；导出前敏感信息扫描（password/secret/内网 IP）为空才上传。
- 验证：42 测试全绿（新增 7：split/sanitize/normalize_list/上下文块/变量归一化/意图提示词注入）+ 改动文件 ruff 全净（全库 165 错误均为未改动文件存量）。
- 部署欠账：阿里云服务端重启（代码三处改动）+ 本地未提交；snippet/defaultSource/诊断配置三项纯配置即时生效无需重启。
- 边界澄清：诊断配置字段字典对"场景 1（按工单券号统计）"非必需（券号提取靠工单描述、WHERE 字段模板已写死），价值在防幻觉与未来"按状态/类型过滤"类语义扩展；AI 仍不做白名单外目标选择与 SQL 结构改写（"= 改 IN"靠模板预置 IN 结构实现，AI 只填值）。

## 2026-12-04 飞书导数任务后台可查（任务可见性扩展：本人 + feishu 前缀）

- 现象：INC00002359181 飞书统计指令执行成功（pending #8 executed、导数任务 #4 COMPLETED），但后台「我的导出任务」查不到记录。
- 根因：飞书链路建任务时 owner 记 `feishu:{open_id}`（ticket_feishu_stats_execute_service._create_task_async），与平台登录名不同源；`/export-tasks/mine` → `list_tasks_by_owner` 按 `create_by == owner` 精确匹配 → 飞书任务永远不在任何登录用户的列表里。取消/下载的 `_get_owned_task` 同口径，飞书任务在后台也不可操作。
- 方案（可见性与操作权分离）：DAO 新增 `list_visible_tasks`（本人任务 OR `create_by LIKE 'feishu:%'`，上限 50→100 条）；`UnidataExportTaskModel` 增 `origin`（web/feishu）与 `owner` 字段；service `list_my_tasks` 换用可见性查询并打来源标。**操作权不动**——取消/下载仍走严格 owner 校验，feishu 任务后台只读（产物 ZIP 已自动发回话题，后台无权下载避免越权）。
- 前端：任务列表任务名前加「飞书」warning 标签；feishu 任务隐藏下载/取消/复制任务/回填按钮（保留查看/复制 SQL 供核对）；列表底部加口径说明行。
- 坑：存量测试桩 SimpleNamespace 缺 `create_by` 属性——service 新读该字段后 AttributeError，打桩实体字段要随消费面同步补。
- 验证：17 导出服务测试全绿（新增 1：feishu 任务进列表且 origin/owner 正确）+ ruff 全净 + SFC 编译通过。
- 部署欠账：服务端重启 + Web 重建 dist（与本日其他提交合并部署）。

## 2026-12-04 统计指令默认数据源 Web 可配置化（作用域拍板=仅会话统计指令链路）

- 背景：`unidata.statsCommand.defaultSource` 此前只能维护库（无 UI）；用户问"是否可以 Web 配置、是否该控制所有 AI 分析"。两问都实证后拍板：可配置，但作用域**只控制会话消息执行链路**（飞书统计指令数据源五级解析第③级兜底）。
- 不扩到 AI 分析的理由：①当前唯一消费方就是统计指令服务（代码实证）；②AI 分析数据源走诊断配置资源卡（按模块显式 db_key），全局默认会引入"模块没配卡静默落默认库"的隐式覆盖，违背"不用大范围兜底掩盖问题"；③域自治范式——键名 statsCommand 已声明作用域，AI 分析未来需要默认库应在诊断配置域加独立键。
- 后端：`UnidataStatsCommandConfigService.save_config_async`（upsert sys_config 键；编码非空先走 `get_enabled_datasource` 校验与读取侧同口径，空串=清空兜底合法；config_type 'Y'——该列 varchar(1)，插入 'YJS' 报 1406 是本次第二坑）；`unidata_datasource_controller` 新增 GET/PUT `/unidata/datasources/stats-command-config`（Pydantic `UnidataStatsCommandConfigModel`，登录鉴权同源）。
- 前端：TabStatsClassify.vue 新增「话题统计指令默认数据源」配置卡（数据源下拉懒加载 options 接口 + 清空说明）；**独立保存独立端点**——绝不混进 useSyncConfig.js 的保存 payload（该页签是整 dict 重建式，历史坑=漏收编键被默认值覆盖清空），卡片右上角「保存」按钮直调 PUT。
- 测试坑两连：①同步 sessionmaker 会话不能 await `db.execute`——save_config_async 是异步接口专用，测试 fixture 换 create_async_engine + AsyncSession；②`Base.metadata.create_all` 把全库 DO 都建出来，SQLite 对复合主键自增表 DDL 编译炸（单跑顺序侥幸、组合运行必炸）——改为只 `SysConfig.__table__.create`。utf8_general_ci collation 注册沿用既有手法。
- 验证：46 测试全绿（新增 4：插入/更新回环、清空兜底、停用源拒绝不落库、归一化链路 roundtrip）+ ruff 全净 + SFC compileScript 编译通过。
- 部署欠账：服务端重启 + Web 重建 dist（与 6c768bc4 一起）；阿里云端 sys_config 已手工配过 `{"defaultSource": "prod"}`，UI 上线后读回即为当前值，无迁移动作。
- 部署后实报修复（d7875504）：保存报 422 `datasource_id sourceCode sourceName sourceType`——PUT /stats-command-config 被 `PUT /{datasource_id}` 动态路由吞掉（FastAPI 不回退匹配静态路由，int 路径参数绑住字符串后 body 按 SaveModel 校验即炸）。修复=静态路由移到动态路由之前（router routes 顺序实证：stats-command-config GET/PUT 排 1/2 位）；与既有"静态路由先于动态"教训同源，新增 controller 时静态路径端点必须写在路径参数端点之前。46 测试回归全绿。


- 现象：阿里云 INC00002356902 / SCTASK000000668162 模块均含 POS，但当前处理人是兜底规则的 andrew.wong（id=None 纯邮箱人特征），POS 规则（userId=3=panda/jie.xiong@dmall.com，199 条已正确命中）未生效。
- 根因（时序竞态）：ticketAssignments 规则在同步入库时求值；SN 原始单不带模块（module_mapping.mappingMatched=false，条件里 module_name 空）→ POS 规则不命中 → 条件为空的兜底规则截走；AI 分类 1~1.5 分钟后补出模块但不重放规则；下一轮 SN 同步（INC 11:30 实锤重跑）SN 侧仍无模块，兜底人复写固化；再后续轮次 snapshotHash 未变化直接跳过（ticket_service_now_pull_service.py:943），规则永远没有第二次带模块求值的机会。
- 全量交叉验证：SN 直连 1482 条中 classification_source='ai' 且模块含 POS 的 19 条 = 12 条被兜底截走 + 7 条因恰逢 SN 快照变化重同步被自然治愈；SN 直连另有 502 条 module_name 为空（AI 补出 POS/店务/主数据即复现），影响面不止本次两单。
- 根治（服务端）：`replay_assignment_after_module_fill` 下沉到 TicketSyncFieldMappingService（解析职责归位），AI 分类模块名实际回填后调用；补位口径=只复写"当前处理人 id 为空"的纯邮箱兜底角色（id 有值的真实外部人员不动）、命中规则 currentAssignee 须解析出系统用户（userId>0）才复写、纯邮箱人槽位不覆盖；复写生效走既有 notify_ticket_assignment 分派通知（changed_roles=[currentAssignee]、notifyOnAssign 开关、digest 防重、锚点复用；sync_scene 从 meta 解析工单真实场景——AI 补模块不是独立同步场景，自造场景码会让 createThreadIfMissing 分支因场景开关表 miss 而 False）；整段异常隔离不影响分类。
- 存量修复（阿里云）：一次性脚本（server/scripts/tmp_aliyun_assign_replay_apply.py，规则快照硬编码+首条命中即停与引擎同口径）dry-run→apply，12 条 POS 单回刷 panda 成功 0 失败，6 条店务单正确跳过（陈娜规则未配 userId 按口径不回刷），备份 /tmp/assign_replay_backup_20261203_155409.json，残留验证 0。
- 坑：①测试桩裸 MagicMock 的 __int__ 返回 1——邮箱反查"命中"假系统用户，userId 槽位测试必须给 db.query...first() 打真实桩；②实现里 person_id == assignee_id 死分支（前置守卫已保证 assignee_id=0），测试暴露后删除；③sys_oper_log 不记自动化配置保存，配置变更时间线只能靠 config update_time 间接推断。
- 验证：test_ticket_assignments.py 26 passed（新增 5 个重放用例）+ 相关面 37 passed + ruff 全净；服务器目标两单回读 current_assignee_id=3。
- 部署欠账：服务端重启 + Web 重建 dist（文档更新）；阿里云端需同步部署本修复后才对新单生效（存量 12 条已修不依赖部署）。

## 2026-12-03 日志查看器超长行交互优化（预览截断+按钮栏 sticky）

- 现象：①工单日志查看器中一行超大（后端上下文单行截断阈值 100KB）时，预展示整段渲染把"展开完整内容"按钮顶到几十屏外，纵向滑多次才见按钮；点开后完整内容窗口又因太长找不到（用户体感"日志突然消失"）。②完整内容阅读区上下滚动查看时，复制/全宽/全屏/收起按钮栏跟着内容一起滚走。
- 根因：①后端 MAX_CONTEXT_LINE_LENGTH=102400（ticket_log_service.py:75）上下文预览仍可能带 10 万字符，前端无二次限制；展开块渲染在视口外，且无自动定位。②展开块 .log-line-expanded-block 自身是 overflow:auto 滚动容器，头部按钮栏是普通 flex 行随内容滚动。
- 改法（纯前端 LogViewerDialog.vue 单文件）：①contextDisplayLines 新增 CONTEXT_LINE_PREVIEW_LIMIT=2000 展示层截断（content 保留原值不影响高亮/复制语义，新字段 lineExpandable=后端截断||前端截断、expandSizeLabel 统一按钮大小标注），预览约一屏高度按钮紧跟尾部；不换行模式下按钮另加 position:sticky left:0，横向滚动时也钉在可视区。②expandLine 成功后 nextTick+scrollIntoView(smooth, start) 自动定位到完整内容窗口顶部（元素引用经 :ref 回调收集到 expandedBlockRefs Map）。③.log-line-expanded-header 改 sticky top:0 + 深色实底 + 负 margin 吸边 + 底部分隔线，滚动查看长内容按钮栏始终钉在阅读区顶部。
- 契约确认：展开接口 read_line_content 后端不做截断返回完整原文（ticket_log_service.py:2609），前端预览截断行（2KB~100KB 区间）走同一展开流程无缺口；loadContext 重置 expandedLineMap 时 Map 引用残留无碍（key 不在 expandedLineMap 不渲染）。
- 验证：npm run build:prod 构建通过；未做浏览器人工回归（预览截断效果/sticky 吸附/自动定位需人工在查看器内验证）。
- 部署欠账：Web 重建 dist。

## 2026-12-03 工单详情描述区改版（固定高度内滚动+双tab+全屏）

- 现象：工单描述很长时整段撑开，概览/评论等入口被顶到几十屏外；原文与译文两个独立折叠块（原文默认展开、译文默认收起）状态不联动，译文展开后区域再翻倍。
- 改法（纯前端 TicketDescriptionBlock.vue 单文件，列表详情弹窗与独立详情页两处使用方同时生效）：①描述与 AI翻译合并为 el-tabs 双 tab（无译文时隐藏 AI翻译 tab）；②内容区固定高度 320px（contentHeight prop 可调）内部滚动，全屏态 fixed 占满视口（inset 16px + z-index 3000 + calc(100vh-120px)）；③翻译完成（译文出现且 loading 结束）自动切到 AI翻译 tab；④切换工单重置回描述 tab 并退出全屏。
- 设计取舍：v-show 而非 v-if 保持原文 DOM（避免全屏切换/翻 tab 丢滚动位置）；watch 用四元组对比 prevTranslation 只在译文真实新增时切 tab（重开详情不误跳）；全屏不锁 body 滚动（fixed 层自身不透传滚动，背景滚动无碍）。
- 坑：①el-tabs 头部自带 margin-bottom 须 :deep 覆盖对齐右侧按钮行；②组件内 --fullscreen class 与 Element 弹窗 z-index 体系共存，3000 低于日志查看器 3500 避免遮盖叠加层级冲突。
- 验证：npm run build:prod 构建通过；未做浏览器人工回归（tab 切换/全屏/翻译自动跳转需人工验证）。
- 部署欠账：Web 重建 dist。

## 2026-12-03 描述区高度改自适应封顶（短描述不留空白）

- 反馈：固定 320px 对一两行的短描述留大片空白。
- 改法：contentStyle 普通态 height 改 maxHeight（内容自适应、封顶 320px 内部滚动），全屏态不变；prop 注释同步为封顶口径。
- 验证：npm run build:prod 构建通过。
- 部署欠账：Web 重建 dist。

## 2026-12-03 抓包代理 TLS 握手失败可见化（tls_failed 钩子旁路记录）

- 现象：证书固定（certificate pinning）/应用不信任代理 CA 的连接，TLS 握手在代理内核失败，不产生 HTTPFlow，流量列表表现为"接口凭空消失"，用户无从得知"为什么抓不到"。分析报告三问题（loopback 抓包/请求 mock/失败原因记录）中的 C1 项。
- 根因：mitmproxy 内部对握手失败会发 TlsFailedClientHook/TlsFailedServerHook（proxy/layers/tls.py on_handshake_error，错误文本写 conn.error），但客户端构建 DumpMaster 时 with_termlog=False 丢弃内部日志，且无 addon 消费这两个钩子。
- 改法：①新增 tls_failure_monitor.py（TlsFailureMonitor addon）：tls_failed_client/tls_failed_server 两钩子旁路记录，目标信息 conn.sni 优先、address 兜底，失败原因取 conn.error（截断 500 字符），生成 method=TLS/status=0/is_tls_failed=True 占位 FlowItem，与 TcpMonitor 同一投递链路（事件类型 update，同 id 重入覆盖防刷屏）；②FlowItem 增 is_tls_failed 字段（asdict 序列化自动透传前端）；③helper_process 注册第四个监控 addon；④前端 mitm.js 四处：列表「TLS」警示徽标、canReplayFlow/btnSaveAsMock 禁用口径、详情总览加"TLS 失败"行。
- 设计取舍：无开关直接记录（握手失败是异常现象，与 MockHandle.error 同口径）；响应体字段承载失败原因（与 TCP 占位行复用字段口径一致）；client/server 两阶段同连接合并为一行。
- 钩子名确认手法：Hook.__init_subclass__ 驼峰转 snake（TlsFailedClientHook→tls_failed_client），勿猜。
- 测试坑：mitmproxy.test.tflow 的 HTTPFlow 无 _context 属性（旧版本 API），Context 须手动 connection.Client(peername, sockname)+Options() 构造；client_new venv 无 pytest，用 uv run --with pytest。
- 验证：test_tls_failure_monitor.py 6 passed（占位行字段/SNI 优先/阶段文案/空文本兜底/超长截断）+ mitm 域回归 41 passed + ruff 清零（helper_process 的 E402/F821/I001 为基线既有错误非本次引入）+ node --check mitm.js OK。
- 关联定案（同会话分析结论，勿重查）：①loopback 抓不到=windows-redirector.exe 内核过滤串 `!loopback && ...` 显式排除（二进制实锤），A3 reverse 模式（占住原端口、默认全转发、mock 叠加可选）是替代路径，后端 mode 字符串原样透传理论可用，仅差前端下拉；②请求 mock 的"指定接口预设参数整体替换"现可用 modify_body 规则 `~u 接口|.*|@文件` 等价实现，功能化（请求侧 local_mock 对称规则）为二期候选。
- 部署欠账：客户端重打包（helper 打包进 dist；纯客户端改动，无服务端/Agent 动作）。

## 2026-12-15 Claude执行器误报Anthropic地区封锁403（OPENAI协议Provider缺ANTHROPIC_BASE_URL）

- 现象：任务2082844362288128改claude执行器后必败，错误文案为Anthropic官方地区封锁页（unsupported region/VPN/proxy，HTTP 403），错误码AI_PROVIDER_ACCESS_DENIED。
- 根因：该任务Provider=shuidi（openai_responses协议，base_url=ai-router.dmall.com/v1）；服务端_build_provider_env_overrides只在anthropic_messages协议才写ANTHROPIC_BASE_URL（ticket_ai_analysis_service.py:1613-1615），openai_*协议Provider走claude执行器时providerEnv快照只有OPENAI_BASE_URL（已从sys_ai_task_execution.request_payload实锤）。Agent侧_prepare_claude_env虽有OPENAI_BASE_URL兜底但只写工作区.env，而Claude Code不读工作区.env（dotenv约定非Claude机制），只认进程环境+settings.json；_load_worker_env进程环境合并无此兜底→进程缺ANTHROPIC_BASE_URL→直连api.anthropic.com被按地区拦截。
- 勘误：错误文案极具迷惑性，"Request blocked...unsupported region"不是网关封了而是根本没走网关；shuidi key直curl ai-router /v1/messages实测200，网关完全支持该key+模型走Anthropic协议。
- 改法：Agent侧_load_worker_env claude分支补兜底——ANTHROPIC_BASE_URL缺失时取OPENAI_BASE_URL（复用既有/v1归一化，Claude自行追加/v1/messages），与_prepare_claude_env同一口径；优先级ANTHROPIC显式>OPENAI兜底>不捏造。
- 前提口径：该兜底生效要求网关同时暴露Anthropic协议/v1/messages接口（ai-router已支持）；若网关只支持openai协议则claude执行器对该Provider本就不可用。
- 测试：新增test_ticket_ai_claude_env_fallback.py 5用例（兜底写入/显式优先/v1剥离/双缺不捏造/CONFIG_DIR不受影响）全过；auth_diagnostic+result_retry回归26 passed。⚠️client_new跑测试须uv run --with pytest --with pytest-asyncio。
- 部署欠账：Agent重打包（纯client_new改动，无服务端/SQL/dist）。

## 2026-12-16 拆分链路汇总0线索结构缺陷修复（取证findings读盘回传+双守卫+fallback）

- 现象：INC00002380675三轮拆分分析，glm轮汇总只输出一句话"暂无法归因"（948字），qwen轮26893字完整结论；slice报findingCount=9/14但汇总prompt注入"各片共0条线索"。
- 根因（结构性，两轮同病）：取证prompt要求模型"发现即落盘、回复只回一行ack（{"status":"ok","findingCount":N}）"，服务端把ack原样存analysis_result；而汇总组装器_build_slice_merge_prompt_from_children只从result["slices"]键取线索——ack无slices键→永远0条线索。findings.json全文留在Agent工作区，无任何回传通道。qwen轮结论好是模型违规重扫工作区（96万input token实锤），不是链路正确。
- 另实锤：07:47轮结论"工单正文仅为占位符截图、无评论"是汇总模型幻觉（42条评论全在prompt时间线里），非数据丢失。
- 方案拍板（用户确认）：否决"提示词让模型回显findings"（耗输出token+截断风险），采纳"Agent代码读盘回传"（零token、字节一致、对齐规划轮manifest先例）；"汇总agent自读各片落盘"评估后不推荐（工作区隔离错位+模型行为方差+服务端库内仍是ack治标不治本）。
- 改法（A'+B+C三层）：
  - A'（client_new）：forensic分支worker成功后由Agent代码_load_forensic_findings_for_result读workspace findings.json替换ack作为analysis_result回传；文件缺失/JSON损坏/无slices结构→按失败回传（error_code=AI_SLICE_FINDINGS_MISSING），不装成功。
  - B（server）：取证写回前守卫——parsed_slice_result无slices列表→AI_SLICE_FINDINGS_INVALID置败走重试，防旧版Agent或其他路径漏传。
  - C①（server）：aggregate_parent_status全成功片findings总数为0→不创建汇总任务，清层级契约标记fallback回落单任务重跑（复用规划轮fallback口径，工作区/日志缓存保留）。
  - C②（server提示词）：build_merge_prompt补第4条——0线索时root_cause如实置"现有取证线索不足"、needs_human_review=true、diagnostic_plan列补证方向，禁止编造结论禁止一句话敷衍终态。
- token口径澄清：模型最终消息（result.json）耗输出token；Agent代码组装payload不耗——"回传不收token限制"仅对后者成立，正是选读盘方案依据。
- 测试：server test_ticket_ai_slice_service.py新增AggregateFallbackTests 3用例+merge_prompt 0线索断言，21 passed；client_new新增test_ticket_ai_forensic_findings.py 4用例全过；client_new全量502 passed/31 failed（stash对比基线35 failed，无新增失败且顺带修复4个）；server三文件ruff清零。⚠️client_new venv此前后无pytest，本次uv pip install pytest（9.2.0）。
- 坑：aggregate_parent_status作用域变量是parent不是parent_task（复制handle_planning_result代码段时残留）；_mark_parent走DAO不回写内存对象，mock测试断言须查update_task调用参数。
- 部署欠账：Agent重打包（client_new）+服务端重启（server），两处需同批生效——旧Agent+新服务端会把全部取证判失败（守卫B拦截ack），新Agent+旧服务端则恢复取证正常但无C①兜底。

## 2026-12-17 SN对账legacy终态回刷首日实况分析 + 定向回写支持单选列修复

- 背景：INC00001579570 19:00 对账直改 wait_user→closed 但位表「(客戶)工單狀態」列空白。根因=对账定向回写 `writeback_existing_field_async` 硬校验目标列必须是文本(type=1)，实际该列是单选(type=3)，静默 skip 无日志。
- 只读数据实况（阿里云）：对账每30分钟一轮但 12-14~12-17 18:36 全程 dryRun=True 演练；19:02:25 用户 panda 改 dryRun=false 后 19:19 首轮真实执行即直改 229 单、19:49 再 185 单（合计 404，日志可解析 360）。核验：360 单 SN state 全部=Closed 零误判；内部停留 p50=168.8 天（老单非误杀）；守卫 0 触发（首轮对账无上次 state 沉淀，守卫无从保护）；179 单 externalGroupInScope=False（SN 已转出范围，SN 侧确实 Closed）。legacy=非 snow_pull 跟踪的历史单共 5992（2838 非终态待继续回刷）；missingStatus="" 空配置=查无此单不兜底关单（skipReasons.missing_status_empty）。
- 修复（用户拍板"先不处理批量关闭、只修回写保持单选"）：①`writeback_existing_field_async` 类型校验改白名单 {1,3}，单选列写入前校验值在选项集合（property.options），不命中 skip+WARNING 留痕（single_select_option_missing），None 清空语义不变；②`_writeback_customer_status` 三个 skip 分支补 INFO 留痕（disabled/customer_status_unavailable/被调方 skip），根治静默无痕。错误码 target_field_not_text 改名 target_field_type_unsupported。
- 测试适配坑：工作树遗留重构（writeback 服务改 locator 架构）已删 `_locate_record_async/_read_record_fields_async`，SLA 测试打桩点迁到 `TicketBitableRecordLocatorService.locate_records` + `BitableRecordService` async context 桩；SimpleNamespace 须带 ticket_id（定位 key）；config 须带 appId/appSecret（BitableTarget.from_config）。新增单选成功/选项不命中两用例。49+122 全过，ruff 清零。
- 部署欠账：服务端重启（阿里云 backend.tar.gz 解压替换）；部署后下一轮对账（≤30分钟）legacy 单的客户状态列自动补写，无需 replay。

## 2026-12-17 工单列表外部工单号搜索改前缀匹配（走唯一索引）

- 背景：工单列表页「外部工单号」条件（queryParams.ticketNo）原为双侧模糊 `ticket_no like %x%`，左侧通配符致 B-tree 索引失效全扫；该列本身是 String(64) unique 唯一索引。
- 用户决策链：先问三种匹配（精确/前缀/后缀）能否用索引→答精确✅前缀✅后缀❌（后缀需反向列或函数索引不值得）→问能否同时支持精确+前缀→答前缀匹配天然包含精确（like 'x%' 命中 x 本身）→拍板只改前缀、不做通配符转义（与原写法同等风险，非新增）。
- 改法：ticket_dao.py 两处（899/1010，异步+同步两个列表查询版本）`like(f"%{ticket_no}%")` → `like(f"{ticket_no}%")`，各一行。关键字搜索（957行 OR 多字段模糊）不动——那里注定全扫，单改一个字段无意义。日志拉取记录的 external_serial_number like（ticket_log_pull_dao.py 349/1403）不动——同理由，且处于多字段 OR 中。
- 行为变化：贴单号中间/尾部片段搜不到了（换来索引 range scan）；占位文案「请输入外部工单号」本身中性无需改。
- 验证：SQLAlchemy 编译确认生成 `LIKE 'INC0000123%'`；test_ticket_list_stat_filter + test_ticket_list_submit_time 5 passed；ruff 清零。
- 部署欠账：仅服务端重启（纯 DAO 一行改动，无 SQL/dist/Agent）。

## 2026-12-17 SN Table API 固定关闭分页头修复超长查询 400

- 现象：手动不限时间拉取 SN 工单，评论段正常（109 单 queried），附件段报 400 "Pagination not supported"（sys_attachment 查询）。
- 根因：SN 构建响应分页 Link 头时要求完整 URL+offset 不超长度上限，查询串过长直接 400。前一条提交 8837c685 已把评论/附件批查按 100 sys_id 分块，但同样块大小下附件段 query 前缀（table_sys_idIN +6 字符）与 fields（8 字段 ~90 字符）比评论段长几十字符，刚好骑在 SN 上限上，附件段超线评论段没超——100 分块仍是边界值踩线。
- 修法（方案 A，根治）：ServiceNowTableApiUtil.request_list（ticket_service_now_table_api_util.py）固定加 sysparm_suppress_pagination_header=true。分页本就由调用方 offset 自管、has_more 按返回条数近似判断，从不消费 SN Link 头，加参数零副作用；且一次性覆盖主拉取/评论/附件三条链路，整类错误消灭。官方报错信息里自己给的指定解法。
- 否决方案 B（分块 100→50）：治标，边界值问题会复发，请求数翻倍。
- 验证：ruff 清零；test_ticket_service_now_attachment_sync/pull/sla 103 passed（测试均 monkeypatch request_list 整体打桩，不断言 params，无需改测试）。
- 部署欠账：仅服务端重启（纯 util 一处改动，无 SQL/dist/Agent）。
- 附注：日志中 "SN分组范围查询返回不完整，保留未知" WARNING 是分组范围确认链路的既有兜底日志，与本次 400 无关。

## 2026-12-17 定时任务跨事件循环崩溃根治（NullPool 专用引擎）+ 飞书 99991663 失效重取重试

- 现象（阿里云 12-17 日志全量分析，764 条 ERROR 六类）：①refresh_credentials 定时任务每小时整点必现 1 次 `RuntimeError: Task got Future attached to a different loop`（崩在 CredentialLeaseService.release 取连接 ping，11 次）；②飞书位表拉取每 2 小时一轮报 99991663 "Invalid access token"（29 条，token 缓存过期临界）；另 1254607×586（瞬态已有重试）、SN 分页 400（46c949eb 已修未部署）、AI max_output_tokens（同 12-14 定案）、凌晨 MySQL 2013（自愈）。
- ①根因：定时任务协程由 celery_tasks._execute_job_function 以 asyncio.run 驱动（每任务一个临时事件循环），历史方案=任务前对全局 async_engine dispose 清池——只保证启动瞬间池空；同一 worker 内多任务循环交替共用同一池，任务运行中途连接失效触发 reconnect 时 checkout 到其他任务循环归还的旧连接，pool_pre_ping 对已销毁旧循环上的 Future 发 ping 即炸。业务影响实测：460 次凭证 HTTP 刷新全成功，崩的只是收尾 release，凭证无损；但任务终态标 failed（噪音）+租约行可能残留。
- ①修法：config/database.py 新增 job_async_engine/JobAsyncSessionLocal（NullPool，与 bridge_async_engine 同款先例：连接即用即建、用完即关，物理消除跨循环复用；定时任务频次低建连开销可接受）；scheduler_maintenance 11 处 + scheduler_configuration 1 处 `async with AsyncSessionLocal()` 全部切 JobAsyncSessionLocal；celery_tasks dispose 保留作兜底（清历史残留旧循环连接）。worker 启动孤儿报告收敛链路核查后不动（走同步 SessionLocal+线程池，无异步池）。
- ②根因：进程内 token 缓存 expire-120s，长任务（翻页）持有旧 token 跨过飞书侧有效期边界，请求层无失效重取逻辑。
- ②修法（两层）：请求层——_request_feishu_json/_once 与异步版对 99991663 显式带码重抛（同 1254607 手法）+ _is_invalid_token_error 识别（msg 文案判定，覆盖 HTTP400 带 body 码与 HTTP200 业务码两形态）+ _invalidate_cached_tenant_token 按 token 值反查清缓存；调用层——报错热点 iter_bitable_records / _batch_get_bitable_record_shared_urls 同步+异步四处在捕获 99991663 后清缓存→_get_tenant_access_token(_async) 重取→重放当前页/当前批一次（仅一次防 token 配置错误时死循环外呼），batch_get 失败仍落既有 warning 兜底。
- 坑：replace_all 修复 _once 时辅助方法定义被复制两份（同步/异步段），已删异步段重复；sync 版 batch_get 首版把解析逻辑复制两遍，重构为 _request_batch_get_record_urls_once 单批辅助方法。
- 存量勘误：ticket_sync_notify_service.py 有 HEAD 既存 F811（get_tenant_access_token 355/651 双定义），非本次引入，不扩大范围。
- 验证：ruff（本次改动文件净，唯一错误为上述存量 F811）；test_credential_refresh_service 25 passed + test_credential_list_query/alert 21 passed + test_job_doc_contracts 17 passed；99991663 识别与清缓存逻辑自测通过；五文件编译冒烟通过。
- 部署欠账：仅服务端重启 fastapi+celery-worker（NullPool 引擎与重试均为纯 server 改动，无 SQL/dist/Agent）。重启前须确认无任务执行中（凭证刷新整点跑，避开 xx:00 前后）。

## 2026-12-18 SG拉取映射未命中求值脱节修复（人员规则按库内定案值求值）

- 现象：某 SG 来源工单（12-16 AI 分类回填含 POS 的定案模块并 replay 命中模块专属规则写对一线）12-18 因工单有更新触发完整同步，一线被空条件兜底规则复写为另一人并发变更通知。业务细节（工单号/模块/商家/规则名/人员）见 server/scripts/wiki_git_rollback_backup_20261218.md。
- 根因（求值输入与入库值脱节）：①本轮模块映射未命中，SG 队列原文透传为识别值非空，`_build_assignment_condition_fields` 的库内定案模块注入仅在"识别值为空"时生效（INC00002409715 修复时的假设"SG 透传场景库内也是透传文本"在 AI 回填定案后不成立）→ 含模块条件的专属规则全不命中；②本轮商家映射同样未命中，resolver 未命中契约返回 (None, 原文) → `merchant_name` 按原文求值 → 商家条件规则全不命中；③专属规则全空 → 空条件兜底命中复写。模块守卫（B1）只拦 DB 写入不拦规则求值，守卫留痕与规则复写同轮发生。
- 修法（方案 A，用户拍板配置不动）：`detect_fields` 记录本轮 module_mapping_hit（口径与守卫审计 mapping_matched 一致：mapping_matched 或 resolved_module_id）与 vendor_mapping_hit（resolve_vendor_by_ticket_vender 关键词命中），人员规则求值调用传入；`_build_assignment_condition_fields` 新增两参数，在 overrides 叠加后追加守卫注入段——sourceSystem∈{snow_pull,sg_pull} 且 hit=False 且库内定案值非空时，模块三键/merchant_name 用库内值替换透传原文。hit=True 维持识别值优先，hit=None（fieldRules 等旧调用方）不介入，非拉取场景不介入。
- 边界：映射命中轮（含 field_rule/direct_code/direct_id）不受影响；库内对应字段为空不注入维持原文求值；新建单（无 existing_ticket）行为不变；replay 服务自建 fields 用回填后模块，不经此链路。
- 验证：test_ticket_assignments 60 passed（新增 4 用例：未命中注入定案模块+商家/命中保持识别值/hit=None 旧口径/库内商家空保持透传）；module_guard/automation_reuse/mapping_boundary/pool/decision 125 passed；ruff 净。⚠️存量失败 test_ticket_sync_module_guard::test_other_fields_still_updated_when_kept 在 HEAD 即失败（stash 验证），系 12-12"只允许规则结果更新 SN/SG 人员"语义收紧后守卫测试未同步（期望 detected.assigneeName 走旧链路写入，现空槽位保留库内值），非本次引入，待另行修正。
- 配置勘误：商家映射无该 SG 队列条目不是配置错误——用户确认配置口径正确，代码侧根治。
- 口径提醒：模块专属规则与商家规则并存时按规则表顺序首条命中即停，若期望某商家单走商家规则需在模块规则条件里排除该商家或调整顺序（配置语义问题，待拍板）。
- 部署欠账：仅服务端重启（纯 server 改动，无 SQL/dist/Agent）。
- 历史清理：本日另将 12-18 凌晨两条含业务数据处理细节的 wiki 提交（930876f0+29374783）rebase 剔除并强推远端，原稿存 server/scripts/wiki_git_rollback_backup_20261218.md。

## 2026-12-18 SN/SG 回写状态列口径修复（闸门防无变化复写 + 值源改最新外部文本映射）

- 现象：某 sc_task 单 SN 侧上午关闭（Complete），下午位表 (RD)工單狀態 被系统复写回旧状态映射文本；完整链路取证（拉取查询/对账/守卫审计/回写留痕/并行脚本痕迹/位表实查）确认三层叠加：①主拉取查询排除 sc_task 终态 → 关闭永不经主拉取进入；②并行会话外部状态脚本在"SN 关闭后、下轮对账同步前"把守卫基准键 external_field_mapping.ticketStatus 提前写成真实状态（脚本口径只动外部快照不动内部 status，本身合法）→ 对账触发的同步被守卫误判"文本未变化"拦截，closed 映射结果作废；③回写链路不消费守卫判定，把库内滞留的旧状态经 valueMap 扩散到位表。业务细节（工单号/时间线/脚本明细）见本地记忆 inc650874-stale-status-restomp-rca-20261218。
- 设计口径（用户两轮拍板）：闸门只防"无变化重复写"，绝不牺牲正确性——守得住→内部状态不写+回写状态列跳过；守不住→内部状态按 statusMappings 写入（现状）+ 回写状态列用最新外部状态文本经 statusMappings→valueMap 换算写入（值源不是内部列）；映射不到跳过留痕，绝不写旧值；快照键不清洗（脚本写基准键合法）；新建行豁免"未变化"闸门但取值同口径。
- 修法：回写 _build_write_fields_async 对 ticketField=="status" 映射（snow_pull/sg_pull）读 external_sync.statusGuard 审计做闸门（kept 且 reason=snow_status_text_unchanged → 跳过留痕），值源 _resolve_external_status_write_context（快照 ticketStatus 优先、审计 incomingStatusText 兜底 → resolve_status_by_external_value 复用同步链路同一映射函数 → 未配置映射=解析结果仍是原文且 valueMap 无该键 → 跳过）；forceStatusSync 任务参数（SN拉取/SN对账）穿透 pull/sync/payload/守卫/对账 legacy 双轨 + 投递去重绕过，守卫强制放行审计 reason=force_status_sync 使回写闸门自然打开（回写无需单独穿参）。
- 边界：非 status 映射不受影响；无审计存量数据维持原口径（读内部列）；客户状态列/transfered 派生不动；SG 场景审计同构同口径；投递去重仅在 force 轮绕过（正常轮幂等保持）。
- 验证：新增回写状态列 8 用例（未变化跳过/变化映射写入/未配置映射跳过/建行豁免/force 联动/无审计旧口径/非状态列不受影响/SG 同口径）+ 守卫 force 3 用例；test_job_doc_contracts 契约通过；相关 5 文件 217 passed，全量 2359 passed（唯一 deselect 为存量失败 test_ticket_sync_module_guard::test_other_fields_still_updated_when_kept，stash 验证 HEAD 即失败非本次引入）；ruff 本次改动文件净（sync 目录其余 E501/F811 为存量）。
- 教训：守卫类"变化判定"的基准键若有多个写入方（同步链路 vs 旁路脚本/探查落库），判定前提会被静默破坏——基准键语义必须单一（谁写=谁负责同步更新关联状态），下游消费判定结果时不能依赖"基准与关联状态一致"的隐含不变量；回写类投影链路的值源要显式对齐事实源，不能借用中间列的巧合一致。
- 部署欠账：仅服务端重启 fastapi+celery-worker（纯 server 改动，无 SQL/dist/Agent）；重启前确认无任务执行中。该单位表状态列人工改一次即可，闸门防再覆写；批量订正可手动执行 SN拉取/对账任务传 {"forceStatusSync": true}。


## 2026-12-20 SN/SG 对账查询与客户状态修复

- 根因：候选全局嵌套 JSON 过滤/排序导致读取超时，表级异常未清理事务，任务结果仅返回摘要；SLA 更新与核验间隔使用同一时间导致候选长期饥饿。SN 页满的近似分页标志误判分组未知，普通客户状态因此陈旧；历史来源的转出回流与 SG 无效时间窗造成漏核验；数字列旧文本映射可令整笔飞书更新失败。
- 改造：以工单号索引 128 条 keyset 页读取必要 JSON，显式保留缺键；活动与降频队列独立轮转；SN 分批远端核验、批量锁定/事务提交、失败回滚和真实任务失败。主拉取与 SLA 保持分工，历史来源仅局部观察状态。客户列通过共享飞书定位及批量更新独立补偿，失败标记优先复查。SG 用实际变更时间参数、缓存游标与无窗 CSV 状态核验。
- 教训：限制返回数量不能消除全局 JSON 筛选排序成本，查询索引和投影必须优先限定记录；模拟分页边界须区分页满与确切未读记录；对账应独立于通用更新时间及其他字段回写。设计见 [同步生命周期](features/ticket-sync-lifecycle.md)。
- 线上只读检验索引分页与 SG 时间搜索参数；本轮本地修改未执行线上数据写入。部署需 API、任务进程及前端文案，无需 SQL。
- 验证：工单域及任务文档契约 1881 passed，格式化后核心回归 203 passed；Ruff 关键错误及未用导入检查、中英文语言包语法及 Git 差异检查通过。读取候选的只读线上试验确认索引分页机制和已知差异单入选，未验证线上写回。

## 2026-12-21 SN 对账附带字段批量优化

- 根因：上轮只消除了候选读取和客户状态回写的逐票开销，解决时间与研发状态仍逐票请求字段元数据、定位记录、更新和留痕；历史解决时间回刷时网络请求量随记录数线性增长。单次反查批量和每张表整轮候选限制是两个参数，多个表叠加后总执行量更大。
- 修法：补充字段批量定位、复用公共字段映射与差异构造、串行分批更新及批量状态决策留痕，客户状态仍独立核验；持久化失败待补偿字段并按现有候选轮转，日志补齐各阶段计时。
- 教训：端到端运行时长应按候选收集、远端核验、数据库事务、目标表定位和回写分别度量；API 批量写入要覆盖同一链路全部高频列，保留冲突保护和授权决策才可安全替换逐票实现。
- 无数据库结构变更；部署需重启 API/任务进程。实测线上只读日志确认旧逐票瓶颈，新实现待部署验证。
- 验证：工单域和任务说明契约共 1891 个测试及 12 个子测试通过，包含附带字段一批定位更新、研发状态授权、解决时间清空、演练、失败再入选及成功解除待补偿；Ruff 与 Git 差异检查通过。既有 AI 测试产生一条未等待协程警告，与本次对账链路无关。

## 2026-12-21 SN 常规对账关注范围缩减

- 根因：历史导入单没有可靠 handlingRequired 时按内部状态筛选，已关闭客户单仍可能进入大量历史候选；降频终态还会耗费定期配额。只基于表格在办状态筛选又会遗漏表格错标为终态/转出、远端已经回流的单。
- 改造：外部状态模式复用配置的客户待处理状态名单，读取 SN 无窗业务范围与表格服务端筛选的在办候选编号并取并集，追加本地在办及失败待补偿，原按号核验及回写规则继续使用；旧映射模式与强制订正保留历史复查。表格过滤按真实单选名称解析、少列投影，不修改编号。配置冲突、范围查询失败不当作空集合。
- 教训：高频核验的业务范围应由当前外部处理事实决定，客户列与内部研发列分别维护。候选集合需要双侧覆盖，增量窗口只负责常规新变更发现，业务范围快照负责补漏。无结构变更，需更新 API、任务进程及前端说明。
- 验证：客户列及单选配置匹配、编号后缀只读匹配、候选双侧并集、关闭单退出、近期回流及失败补偿、按列投影均有回归覆盖；工单域和任务契约 1897 个测试、12 个子测试通过，既有 AI 协程警告未变。Ruff 和中英文语言包语法检查通过。线上范围的只读试验确认可采用业务查询与表格状态筛选，新候选实现待部署核验。


## 2026-12-22 工单号超链回写 + SN 链接切换新版工作台

- 背景：用户要求飞书多维表格的工单号能以超链直达源系统工单详情（SN 单=可编辑页面、SG 单=OTRS 详情页）。两轮实验（12-21，实验表单条验证 SN INC00002401025 与 SG 00012204）定案：飞书超链字段（type=15/ui_type=Url）写入契约是对象 {"link", "text"}，文本列写 URL 字符串不会变超链；"链接只读"是 nav_to.do 旧门户形态的页面属性而非超链字段属性，浏览器 SSO 会话下 sow 新形态可直接编辑。
- 修法：①回写服务 build_write_fields_async 新增 valueType=url 分支（_convert_url：link+text 对象，非 http/https 跳过留痕，linkText 指定显示文本来源内部字段、默认回退链接本身）；②diff 比较 _bitable_value_equal 补 dict 带 "link" 的 link+text 双键比较——存量标量归一化只取 text 键，链接变了文本没变会被误判相等永不更新；③目标列 ui_type=Url 时 text 映射自动升级 url（与数字列自动升级同款）；④配置归一化 value_types 加 url + 映射行新键 linkText（SN/SG 两段共用同一归一化函数）；⑤选项服务 FEISHU_TYPE_TO_VALUE_TYPE 加 "Url": "url" 字段预览自动建议；⑥SN 拉取链接拼接从 nav_to.do 切换 /now/sow/record/{table}/{sys_id}（incident/sc_task 同构，用户 SCTASK000000683604 实锤）；⑦前端 SN/SG 两段写入类型下拉加「超链接」+ 显示文本输入 + i18n 双语，useSyncConfig 行模型/保存 payload/新增行四处补 linkText。
- 数据源零开发：ticket.ticket_url 列已按来源系统存好链接（SN 单=sow 新链接、SG 单=OTRS AgentTicketZoom），一条映射（超链列 ← ticket_url，写入类型=超链接，linkText=ticket_no）SN/SG 双段通用。
- 教训：飞书超链字段回读比写入多带 "type":"url" 键，diff 比较必须按键取值不能整体相等；工单号列是回写反查 lookup 键绝不能改列类型，"工单号变超链"的正确形态=工单号列保持文本+新增独立超链列显示工单号。
- 验证：回写+SN拉取 148 passed（新增 url 转换 3 例+端到端 2 例+类型升级 1 例+diff 比较 1 例+SN 链接断言改 sow 形态）；改动文件 ruff 净新增 0（sync_config_service I001/E501 与测试 954 行 E501 均为 stash 基线验证过的存量）；前端 build:prod 过。
- 部署欠账：服务端重启（fastapi+celery-worker）+ dist 重建部署，无 SQL；上线后配置动作=目标表新建超链接列 + SN/SG 回写段各补一行映射（超链列 ← ticket_url，写入类型=超链接，显示文本来源=ticket_no），存量单随下轮 diff 自然补上；存量工单库内 ticket_url 仍是旧 nav_to 形态，如需刷成 sow 形态由用户自行执行存量 UPDATE（方案已给，不代跑）。

## 2026-12-22 SG 工单提取队列白名单过滤（searchQueues）

- 背景：12-21 16:12 起「SG 工单提取」任务每 10 分钟一轮连续 failed（全天 56 次），根因=单条工单 00011461（CSS SERVICE DESK RD SG 队列，bitable_pull 来源人工登记单）外部状态变 Rejected，客户状态回写校验位表 (客戶)工單狀態 单选 14 选项无 Rejected 被 reason=single_select_option_missing 拦截，failedCount=1 触发任务模板 RuntimeError（设计内告警，12-21 SN 对账 failed=5 同族）。用户决策：该队列整体不再由平台拉取（位表人工维护），按方案 A 做 sgPull 队列白名单过滤 + 存量精确清理。
- 调研实证（阿里云只读实测）：SG 数据入口唯一=run_sg_pull_services（定时任务唯一调用方，无手动旁路）；OTRS AgentTicketSearch 原生支持 Queues 参数正向多值精确过滤（3h 窗 247→136 行、双队列 228、全量分队列 375/2000/1181 全部精确），负向 !队列名 语法实测返回 0 行不可用，只能正向白名单；该队列库内 49 单全部 sg_pull 来源、零 AI 任务、零跨源冲突，位表 49 号 49 行一一对应无重复无缺口，可精确清理。
- 修法（方案 A，全链路一个配置前提）：①sgPull 配置新增 searchQueues（默认空=全部队列行为不变，归一化与 searchStates 同款：逗号分隔文本/数组、去空去重保序）；②_build_search_payload 追加 Queues 多值重复键（现有手动 urlencode 已兼容多值键）——主清单 CSV、tracking 无窗可见性快照（spread pull_config 自动携带）同时生效；③state_by_number 加 search_queues 参数透传（按号反查同受队列前提约束，防 tracking 旧单绕过 CSV 层过滤）；④tracking DAO 三处候选圈定按库内队列快照 external_field_mapping.ticketModle（默认映射即 OTRS Queue）剔除白名单外单：candidates 用 SQL 层 ticketModle IN 白名单 OR 空快照保守放行，external_candidates/visible_candidates 用 Python 层同口径，倒计时刷新 clock=True 圈定同样过滤；⑤任务参数别名 searchQueues/search_queues + docstring 补充（契约测试拦截）；⑥前端 TabSourcePull 状态过滤旁加「队列过滤」逗号分隔输入 + useSyncConfig defaults/回显/保存 payload 三处收编（保存 payload 白名单重建式，漏收编会被页面保存清空——历史三次前科重点防）+ zh/en 语言包 4 键。
- 教训：数据来源前提类过滤必须下沉到唯一数据入口做公共收口，不能只做清单层（会话/按号反查/DB 候选每层都可能是绕过点）；OTRS 负向过滤语法不可用是实测结论，白名单语义虽要求新队列显式追加但确定性更强；空快照保守放行防止误杀历史单，首轮 CSV 命中补齐快照后自然归位。
- 验证：改动文件 ruff 净新增 0（config service 14 处 E501 为 stash 基线验证过的存量）；test_ticket_external_lifecycle+test_ticket_service_now_pull 85 passed（新增队列白名单 2 例：payload 多值键+按号透传、DAO 四分支剔除含 clock）、全部 sg 相关 76 passed、job doc 契约 17 passed；前端 build:prod 过。
- 部署欠账：服务端重启（fastapi+celery-worker 一起）+ dist 重建部署，无 SQL；配置动作=阿里云工单同步配置页 sgPull「队列过滤」填 "CSSVDR Dmall Support,CSS PGLS Dmall"（落库即时生效）；存量清理=该队列 49 单+位表 49 行删除脚本已备（server/scripts，含备份，用户自行执行）；00011461 在 49 单内，随清理闭环，位表补录 Rejected 不再需要。


## 2026-12-22 循环感知会话工厂根治跨事件循环复用（@机器人分析失败）

- 背景：12-22 10:40 阿里云 @机器人「跟進一下A1的分析」回帖"⚠️ 分析发起失败：执行失败（Task <Task pending name='Task-11' coro=<TicketFeishuEventDispatchService._consume_loop()…>> got Future attached to a different loop"。日志堆栈逐帧实锤：飞书消息事件在派发线程专属循环上消费，意图识别成功（intent=analysis conf=0.87 resume=True）后走 create_analysis_task_services_async→_build_context_payload_async→TicketEmbeddingService.search_tickets_async，其"阶段一独立短会话"硬编码全局 AsyncSessionLocal（QueuePool 绑主循环）→ 派发循环 checkout 到主循环归还的空闲连接 → pool_pre_ping 在派发循环 await 主循环 Future 必炸。friendly_error_message 无匹配走兜底文案（error_text[:120] 截断）。偶发根因：全局池空时在当前循环新建连接正常，只有命中主循环热连接才炸；12-16 以来 analysis 意图首次命中（前 4 次全 chat/低置信度）。与 2026-10-13（派发循环复用全局池）、2026-12-17（celery 临时循环交叉复用）同族，本刀是第三次、也是"业务服务嵌套会话"这一漏网层的根治。
- 方案（用户拍板方案A注册制）：config/database.py 新增 register_persistent_loop/unregister_persistent_loop/loop_bound_session_factory 三件套——常驻循环启动时登记专属工厂（主循环=全局工厂、派发循环=start_consumer 自建工厂，零新引擎）；业务嵌套会话统一改用 loop_bound_session_factory()：已登记循环返回专属工厂（保留池化），未登记循环（celery asyncio.run 临时循环/同步桥接）回退 BridgeAsyncSessionLocal（NullPool 即用即建物理免疫）。调用方无需感知自己跑在哪个循环，同一行业务代码被任何链路调用都取到正确的池。同步 SessionLocal（pymysql）不绑循环，纯同步链路零改动。SQLite 测试环境同步给 job_async_engine 补挂 compat 监听器。
- 替换面（async with AsyncSessionLocal 全量清点后 15 处 service/controller 嵌套点）：embedding 相似检索阶段一（本次实锤）+ Embedding 审计 + 向量重建入口×2；AI 分析 attempt 序号读取；调用链审计 write_call_record/update_pos_pull_outcome（MCP 回调）；轻量 AI 审计写入/终态（飞书指令链路）；轻量测试工作台审计×2；配置任务运行后台下发+异常兜底+报告归档（web 主循环与 celery 内联双兼容）；监控异常采集自建会话；登录/操作日志注解；API Key 使用审计；hosts 启动恢复；unidata 批量导出 runner×2/作业 runner×4/产物留档/查询执行器；飞书统计导数 ZIP 链路×3（此前经 run_coroutine_threadsafe 在主循环执行本安全，统一收编后不再依赖人工判定执行循环）；agent_controller 事件分发+心跳监控会话。派发循环 finally 补 unregister 防 id 复用误命中。
- 附带修复（测试序列实锤的存量缺陷）：TicketFeishuEventDispatchService.is_alive 只判 consumer task 未 done，循环 stop 后协程永 pending→is_alive 永真→start_consumer 早退复用死循环；补 loop.is_closed() 校验。同步记录 _consumer_thread 供测试 join 等待旧线程 close。
- 教训：aiomysql 连接（不是"池"）才绑定事件循环，QueuePool 跨循环共享时 B 循环取到 A 循环归还连接即炸；三套手工引擎（全局/Bridge/Job）靠每条链路自觉选对，业务服务内嵌套点写死全局工厂就是漏网点，"按循环选池"必须下沉为唯一事实源；排查此类报错先看 error 文案里的 Task 名——它直接指出真正运行所在循环。
- 验证：派发引擎回归 5 passed（新增 2 例：派发循环上工厂命中专属/未登记回退 NullPool、register/unregister 语义）；受影响 8 个测试文件 73 passed；关联回归（图片识别注入/模块守卫 26 passed）+ 任务 docstring 契约 17 passed；改动文件 ruff 全净；20 个改动文件编译冒烟过。
- 部署欠账：服务端重启 fastapi + celery-worker（一起），无 SQL、无 dist、无 Agent 变更；@机器人分析链路复测需等部署后在阿里云话题里再发一次「继续分析」。
