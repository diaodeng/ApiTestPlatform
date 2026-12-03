import math
import os.path
from collections import defaultdict
from typing import Optional

from pydantic import BaseModel, Field, field_validator


DEFAULT_AGENT_MAX_SEND_SIZE = 5 * 1024
# 证据资源默认保留天数：与 AgentConfigModel.evidence_ttl_days 的兜底值保持一致。
DEFAULT_EVIDENCE_TTL_DAYS = 30
# AI 分析本机并发上限默认值：与 AgentConfigModel.ticket_ai_max_concurrent_tasks 的兜底值
# 保持一致。默认 1 维持历史行为（同一时间只跑一个 AI 分析 Worker），需要提效时在
# Agent AI 设置里调大，超出上限的任务在本机排队等待。
DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS = 1
# 流式透传体积阈值默认值（MB）：请求/响应体超过该值时不再整包缓冲，边收边转发。
# 1MB 对常规 JSON 接口无感，同时拦住大文件上传/下载的整包内存积压。
DEFAULT_STREAM_THRESHOLD_MB = 1.0
# 流式透传默认按 Content-Type 关键词透传的文件类型清单（逗号/换行分隔，子串匹配、忽略大小写）。
# 覆盖常见二进制下载与 multipart 大文件上传，避免按体积判断时无 Content-Length 的流式响应漏判。
DEFAULT_STREAM_FILE_TYPES = (
    "video/,audio/,application/octet-stream,application/zip,"
    "application/gzip,application/x-tar,application/pdf,"
    "application/vnd.android.package-archive,application/x-msdownload,"
    "multipart/form-data"
)
# WebSocket 监控默认消息条数上限：每条 ws 连接最多保留的帧记录数（UI 展示与 flow 内存占用）。
DEFAULT_WS_MESSAGE_LIMIT = 500


class SearchConfigModel(BaseModel):
    dir: list[str] = ["c:/"]
    file_pattern: str = "cpos-df.exe"
    dir_pattern: str = "*"
    max_depth: str = "1"


class ProxyDelayConfigModel(BaseModel):
    enabled: bool = False
    delay: float = 0.0
    delay_path: list[str] = []


class StreamPassthroughConfigModel(BaseModel):
    """
    流式透传配置：命中的请求/响应体不整包缓冲在代理内存，边收边转发。

    语义约定：
    - 命中透传的流量 Body 在 UI 不可见（只显示头/状态/字节数，标注"已流式"），
      不能改写 Body、不能重放——用查看能力换内存与吞吐；
    - mock / 断点命中的流量自动不透传（需要整包缓冲替换响应），由钩子决策保证；
    - 决策在 requestheaders / responseheaders 钩子完成（mitmproxy 12 约定，
      在 request / response 钩子里设置 stream 已晚，body 已缓冲完）。
    """

    enabled: bool = False  # 总开关：关闭时保持旧行为（全量缓冲、Body 可见）
    size_threshold_mb: float = DEFAULT_STREAM_THRESHOLD_MB  # 体积阈值：超过该 MB 数直接透传
    file_types_enabled: bool = True  # 文件类类型全部透传：命中类型关键词的不分大小直接透传
    file_types: str = DEFAULT_STREAM_FILE_TYPES  # 类型关键词清单，逗号/换行分隔，对 Content-Type 做子串匹配
    stream_request: bool = True  # 请求侧（大文件上传）是否透传
    stream_response: bool = True  # 响应侧（大文件下载）是否透传

    model_config = {"extra": "allow"}

    @field_validator("size_threshold_mb", mode="before")
    @classmethod
    def normalize_size_threshold_mb(cls, value):
        """体积阈值非法值兜底：不可解析回退默认 1MB，允许范围 0.01~10240 MB。"""
        if isinstance(value, bool):
            return DEFAULT_STREAM_THRESHOLD_MB
        try:
            resolved = float(value)
        except Exception:
            return DEFAULT_STREAM_THRESHOLD_MB
        if math.isnan(resolved) or resolved <= 0:
            return DEFAULT_STREAM_THRESHOLD_MB
        return min(resolved, 10_240.0)


class WebsocketMonitorConfigModel(BaseModel):
    """WebSocket 监控配置：帧级流量在 UI 展示 + 消息条数上限（只影响查看，不影响连接）。"""

    enabled: bool = True  # 是否在 UI 展示 WebSocket 帧级流量（旁路记录，不影响转发）
    message_limit: int = DEFAULT_WS_MESSAGE_LIMIT  # 每条 ws 连接保留的帧记录上限，超限丢弃最早记录

    model_config = {"extra": "allow"}

    @field_validator("message_limit", mode="before")
    @classmethod
    def normalize_message_limit(cls, value):
        """消息条数上限非法值兜底：非整数或非正回退默认 500，上限 100000。"""
        if isinstance(value, bool):
            return DEFAULT_WS_MESSAGE_LIMIT
        try:
            resolved = int(value)
        except Exception:
            return DEFAULT_WS_MESSAGE_LIMIT
        if resolved <= 0:
            return DEFAULT_WS_MESSAGE_LIMIT
        return min(resolved, 100_000)


class MitmProxyConfigModel(BaseModel):
    """mitmproxy 配置"""

    port: int = 9080
    web_port: int = 9081
    startup_mode: str = "dump"
    web_open_browser: bool = False
    web_show_in_app: bool = True
    ssl_insecure: bool = True  # 是否忽略ssl校验
    cert_path: str = ""
    # 自定义脚本列表（mitmproxy scripts 机制，ScriptLoader 热加载）：
    # 每条含路径/备注/启停；启用条目经 options.update(scripts=[...]) 热生效。
    # 历史说明：原 script_path 单文件字段从未被消费（死配置），已由本列表取代。
    script_entries: list[ScriptEntryModel] = []
    is_mock: bool = False
    mitmproxy_config_dir: str = os.path.join(os.path.expanduser("~"), ".mitmproxy")
    proxy_client: str = ""
    proxy_model: str = "local"
    proxy_model_value: str = "CPOS-DF.exe"

    request_delay: ProxyDelayConfigModel = ProxyDelayConfigModel()
    response_delay: ProxyDelayConfigModel = ProxyDelayConfigModel()

    add_headers: str = ""
    add_body: str = ""
    exclude: str = ""
    include: str = ""
    open_include: bool = False
    open_exclude: bool = False
    mock_server: str = "https://testautoapi.rta-os.com/hrm/mock"
    breakpoint_enabled: bool = False
    breakpoint_pattern: str = ""
    # 流量列表条数上限：与 helper 内存原始 flow 保留上限（live_flow_max_count，默认 200）对齐，
    # 超过内存上限的列表行只剩截断展示文本（不可重放/不可查看完整 Body）。
    # 保存侧由前端钳制到内存上限以内；此处约束为模型级上限防手改配置文件绕过
    flow_record_limit: int = 200

    # helper 内存原始 flow 保留上限（可配置，默认 200 条 / 256MB，双约束 LRU 淘汰）：
    # 重放/查看完整 Body/存为 Mock 都依赖这份内存数据；调大按实际抓包内容占用等量内存
    # （客户端常驻进程），请按机器内存量力而行。保存后实时生效（新建流量按新上限保留，
    # 已淘汰流量不复活；调小时立即淘汰超限旧记录）
    live_flow_max_count: int = 200
    live_flow_max_bytes_mb: int = 256

    # 本地文件 Mock：命中规则直接读本地文件构造响应，短路远程 mock 探测；
    # 保存即热生效（不在重启敏感字段内），文件内容按 mtime+size 缓存避免重复读盘
    local_mock_enabled: bool = False
    local_mock_rules: list[LocalMockRuleModel] = []

    # 直通域名（TLS 层）：命中的连接不解密、不缓冲、原样转发，列表不可见；
    # 用于证书固定/mTLS/ECH 等无法解密的应用。规则经 passthrough_domains.build_ignore_hosts
    # 转为 ignore_hosts 正则：master 构建时传入，运行中经 helper 的 _apply_runtime_options
    # 热更新（mitmproxy options 支持，免重启）。
    passthrough_enabled: bool = False
    passthrough_domains: str = ""
    # 直通可见性：开启后直通域名改走 tcp_hosts（TLS 仍不解密透传，但产生 TCP 流量对象，
    # 列表显示域名/字节数的占位行）；关闭走 ignore_hosts（最轻路径，列表不可见）。
    # TCP 消息条数由 TcpMonitor 内置上限清理，防长传输内存累积。
    passthrough_tcp_visible: bool = False

    # TLS 拦截白名单（allow_hosts）：与直通域名同一转换器与热更新路径，判定顺序 allow 优先——
    # 设置后仅命中清单的域名/IP 被解密拦截，其余连接全部直通（不解密不记录）。
    # 用于"机器流量杂、只抓少数域名"的场景；与直通域名组合可实现"白名单内再排除"。
    intercept_allow_enabled: bool = False
    intercept_allow_domains: str = ""

    # 上游 mTLS 客户端证书（client_certs）：mitmproxy 连接上游时出示，用于
    # "服务端校验客户端证书 + 需要解密抓包"的场景（否则用直通域名）。
    # 单文件（pem，含私钥+证书链）或目录（目录下按 <SNI>.pem 自动匹配）。热生效。
    client_certs_path: str = ""

    # 上游校验 CA（ssl_verify_upstream_trusted_ca）：mitmproxy 校验上游服务证书所用 CA
    # （PEM 文件或 OpenSSL hash 目录），需配合关闭"忽略 SSL 校验"使用（ssl_insecure=true 时本项不生效）。
    # 用于内网自签服务多、又要保留上游校验的精细化场景。热生效。
    upstream_verify_ca_path: str = ""

    # 本地目录映射（map_local，mitmproxy 自带 addon，内核层先于 Mock 链路执行、
    # 不受 Mock 开关与包含/排除控制）：命中请求短路返回本地文件内容。
    # 每行一条 spec，首字符为分隔符（与改写规则同约定）：
    #   |~u ^https://cdn\.example\.com/static/|D:\local\static   目录映射（正则捕获路径后缀→本地文件）
    #   /~u \.js$|D:\local\app.js                                单文件映射
    map_local_rules: str = ""

    # 请求净化（mitmproxy 自带 anticache/anticomp addon，选项热更新）：
    # anticache 剥条件缓存头（If-None-Match 等），强制服务器返回完整响应，避免 304 空响应；
    # anticomp 剥 Accept-Encoding，上游返回未压缩明文，Body 查看/搜索/Mock 探测更直接
    anticache_enabled: bool = False
    anticomp_enabled: bool = False

    # 粘性 Cookie（mitmproxy 自带 stickycookie addon，选项热更新）：
    # 命中过滤表达式的请求，服务器下发的 Set-Cookie 自动回填到后续同域请求，
    # 重放/文件回放时自动续上登录态（录制时抓到的 Cookie 过期场景）
    sticky_cookie_enabled: bool = False
    # 过滤表达式：~ 开头走 mitmproxy flowfilter（~d 域名、~u 路径等，可用 & | ! 组合）；
    # 非空字符串即匹配全部请求
    sticky_cookie_filter: str = ""

    # 规则化改写（mitmproxy 自带 modify_headers/modify_body addon，先于断点与 Mock 执行，热生效）。
    # spec 格式（mitmproxy 约定）：分隔符 = 规则的第一个字符，其后按该字符切 2~3 段：
    #   头规则：/头部名/值              （无过滤表达式=全部流量；值留空删除该头；值以 @ 开头从文件读取）
    #           |过滤表达式|头部名|值    （过滤表达式含 / 时换用 | 等分隔符）
    #   体规则：/正则/替换文本          （支持 \1 组引用与 @文件路径）
    # 过滤表达式语法：~d 域名、~m 方法、~u 路径等，可用 & | ! 组合
    modify_headers_rules: str = ""
    modify_body_rules: str = ""

    # 流式透传：大请求/响应体不整包缓冲，边收边转发；命中流量 Body 在 UI 不可见。
    # 决策在 requestheaders/responseheaders 钩子完成，保存即热生效（不在重启敏感字段内）
    stream_passthrough: StreamPassthroughConfigModel = StreamPassthroughConfigModel()

    # WebSocket 监控：帧级流量在 UI 展示 + 消息条数上限；旁路记录不影响连接转发
    websocket_monitor: WebsocketMonitorConfigModel = WebsocketMonitorConfigModel()

    # 流量记录过滤：命中规则的流量完全放行，不写入 UI 列表、不参与 mock 探测与延迟
    # 规则以逗号或换行分隔：以 . 开头按路径后缀匹配，形如域名的按 host 匹配
    # （如 img.rtacdn-os.com），其余按路径子串匹配。
    # 注意：过滤是观察层（命中流量仍正常解密转发）；需要连接级直通（不解密）的
    # 域名请使用独立的 passthrough_domains（TLS 层），两者语义不同不混用
    flow_filter_enabled: bool = True
    flow_filter_pattern: str = (
        ".png,.jpg,.jpeg,.gif,.webp,.bmp,.ico,.css,.js,.map,"
        ".woff,.woff2,.ttf,.otf,.eot,.svg,.mp4,.mp3,.webm,.avi"
    )
    # 过滤命中流量是否记录到列表：关（默认）=完全静音（旧行为）；开=仅记录展示
    # （列表带「滤」徽标），但仍跳过断点/延迟/Mock——记录模式下过滤流量会整包缓冲，
    # 大文件场景注意配合体积阈值
    flow_filter_record: bool = False

    # 流量文件录制（save_stream_file，mitmproxy 自带 Save addon，选项热更新）：
    # 开启后抓到的流量实时流式写入指定文件（mitmproxy 二进制格式），
    # 供后续「从文件回放」使用。文件内容含完整请求+响应，退出前会落盘收尾。
    # 注意：仅记录 HTTP 流量（ws/TCP 直通无 flow 对象不写入）；文件随录制追加增长，
    # 长期开启注意磁盘占用。
    record_to_file_enabled: bool = False
    record_to_file_path: str = ""

    model_config = {
        "extra": "allow"  # 允许未知字段
    }


class LocalMockRuleModel(BaseModel):
    """
    本地文件 Mock 规则：命中后直接返回本地文件内容，不探测远程 mock 服务。
    用于大数据量响应模板（如十几 MB 的商品/套餐 JSON），避免超大模板入库。
    """

    id: str = ""  # 规则ID，前端生成（时间戳+随机串），空值时保存链路会补
    name: str = ""  # 规则名，仅用于 UI 展示与辨识
    enabled: bool = True  # 规则启停；停用后跳过该规则继续走原链路
    match_type: str = "contains"  # 路径匹配方式：exact/prefix/contains/regex
    method: str = "ANY"  # 请求方法匹配：ANY 或具体方法（大写比较）
    path: str = ""  # 匹配路径；query 不参与匹配，与流量过滤口径一致
    status_code: int = 200  # 返回的响应状态码
    content_type: str = "application/json"  # 响应 Content-Type（响应格式）
    extra_headers: str = ""  # 附加响应头，每行一条 k=v 或 k: v
    delay_ms: int = 0  # 响应延迟毫秒数，模拟慢接口用
    file_path: str = ""  # 本地文件绝对路径，响应体直接读该文件内容

    model_config = {"extra": "allow"}


class ScriptEntryModel(BaseModel):
    """
    自定义脚本条目：mitmproxy scripts 机制的单条脚本配置。

    备注仅用于 UI 辨识，不传给 mitmproxy；enabled=False 的条目不进入
    scripts 选项（mitmproxy 侧表现为脚本未加载）。
    """

    id: str = ""  # 条目ID，前端生成（时间戳+随机串）
    path: str = ""  # 脚本文件绝对路径
    remark: str = ""  # 备注，仅用于列表辨识
    enabled: bool = True  # 启停；停用后该脚本从 scripts 选项移除（热卸载）

    model_config = {"extra": "allow"}


class PaymentMockConfigModel(BaseModel):
    mock_files: str = ""
    back_dir: str = ""
    back_data: dict = dict()


class PluginConfigModel(BaseModel):
    """插件管理配置"""

    download_base_url: str = ""  # 插件包下载源根地址，留空表示未配置（走 Gitee 按版本回退下载）
    install_dir: str = ""  # 插件安装根目录，留空使用默认目录（exe/项目目录下 storage/plugins）


class StartConfigModel(BaseModel):
    """POS启动配置"""

    backup: bool = False  # 备份支付配置
    replace_mitm_cert: bool = False  # 替换mitm证书
    change_env: bool = False  # 切换POS本地环境
    change_pos: bool = False  # 调用接口切换云端POS
    remove_cache: bool = False  # 清除缓存
    cover_payment_driver: bool = False  # 覆盖支付驱动
    account_logout: bool = False  # 退出登录
    dpi_scale: bool = False  # 启动前写入系统DPI缩放（Windows兼容层，恢复走"更多操作→恢复缩放"）


class PosParamsModel(BaseModel):
    posGroupNo: str = ""
    posType: str = ""
    orgNo: str = ""
    venderNo: str = ""
    sapOrgNo: str = ""
    posId: str = ""
    is_local: bool = True


class PosChangeParamsModel(BaseModel):
    env: str = ""
    orgNo: str = ""  # 门店ID
    pos_group: Optional[str] = ""  # 收银台组
    pos_ip: str = ""
    pos_mac: str = ""
    pos_no: str = ""  # POS编号
    pos_skin: str = ""  # POS皮肤
    pos_type: str = ""  # POS类型:1POS,2SCO,4Combined
    switchMode: str = "1"  # 切换模式，1mac，2posno
    venderId: str = ""  # 厂商ID


class ResolutionModel(BaseModel):
    width: int = 1366
    height: int = 768
    c_width: int = 1366
    c_height: int = 768
    c_x: int = 1366


class PosResolutionModel(BaseModel):
    pos: ResolutionModel = ResolutionModel()
    sco: ResolutionModel = ResolutionModel(width=1080, height=1920, c_x=1080)
    scan: ResolutionModel = ResolutionModel()


class VendorConfigModel(BaseModel):
    vendor_id: int | str = ""
    account: str | int = ""
    resolution: PosResolutionModel = PosResolutionModel()
    custum_headers: dict = {}


class PosConfigModel(BaseModel):
    """POS配置"""

    pos_path: str = ""
    payment_driver_back_up_path: str = ""
    payment_mock_driver_path: str = ""
    pos_tool_test_host: str = ""
    pos_tool_uat_host: str = ""
    pos_test_host: str = ""
    pos_uat_host: str = ""
    pos_pro_host: str = ""
    env_files: list[str] = ["database", "log", "pos_params", "init_config.data", "charge_db"]
    cache_files: list[str] = ["pos_params", "init_config.data", "charge_db"]
    env_group_vendor: dict[str, list] = {
        "rta-uat": [7, 9, 11],
        "rta-uat-gray03": [3, 50],
        "rta-uat-gray06": [12, 58949, 58959, 58984, 58969, 58989, 58964],
        "rta-uat-gray07": [],
        "rta-uat-gray08": [5, 10, 58938],
        "rta-test": [1],
    }
    # DF_MY_HB, DF_ID_HB(BR), DF_SG_7E,DF_SG_HNB(HNB),DF_SG_7E(SG),DF_HK_7E(7E)
    # headers = {"version": pos_version, "Version": pos_version, "Clienttype": "DF_SG_7E"}
    vendor_config: list[VendorConfigModel] = [
        VendorConfigModel(vendor_id=3),
        VendorConfigModel(vendor_id=5),
        VendorConfigModel(vendor_id=7),
        VendorConfigModel(vendor_id=8),
        VendorConfigModel(vendor_id=9),
        VendorConfigModel(vendor_id=10),
        VendorConfigModel(vendor_id=11),
        VendorConfigModel(vendor_id=12),
        VendorConfigModel(vendor_id=13),
        VendorConfigModel(vendor_id=50),
        VendorConfigModel(vendor_id=58949),
        VendorConfigModel(vendor_id=58959),
        VendorConfigModel(vendor_id=58984),
        VendorConfigModel(vendor_id=58969),
        VendorConfigModel(vendor_id=58989),
        VendorConfigModel(vendor_id=58964, custum_headers={"Clienttype": "DF_SG_7E"}),
        VendorConfigModel(vendor_id=58938),
        VendorConfigModel(vendor_id=1),
    ]
    pos_params: PosParamsModel = PosParamsModel()
    pos_start_params: PosParamsModel = PosParamsModel()
    running_pos_path: str = ""
    change_pos_params: PosChangeParamsModel = PosChangeParamsModel()
    account_logout_params: str = ""
    backup_envs: dict[str, list[str]] = defaultdict(list)  # 备份过的环境
    backup_status: int = 3  # 备份状态，1备份现有数据，2恢复原备份数据，3备份完成
    config_sync_url: str = ""
    config_sync_initialized: bool = False
    config_sync_last_sync_at: str = ""


class SetupConfigModel(BaseModel):
    """启动配置"""

    setup_mitmproxy: bool = False
    setup_pos: bool = False


class ThemeConfigModel(BaseModel):
    mode: str = "auto"


class AgentBrowserConfigModel(BaseModel):
    auto_install: bool = True
    install_dir: str = ""
    playwright_download_host: str = ""
    playwright_download_proxy: str = ""
    chromium_executable_path: str = ""
    firefox_executable_path: str = ""
    webkit_executable_path: str = ""
    # 系统浏览器独立路径：配置后 channel=chrome/msedge 直接用该可执行文件，
    # 跳过 Playwright 的系统目录自动发现（机器装在非标准目录时使用）。
    chrome_executable_path: str = ""
    msedge_executable_path: str = ""


class AgentConfigModel(BaseModel):
    current_server: str = ""
    server_list: dict[str, str] = {}
    show_logs: bool = False
    # 应用启动时是否自动发起 Agent 连接：默认关闭保持原有手动点「连接服务器」的行为；
    # 开启后客户端启动（run_app 装配 Bridge 阶段）即自动连接 current_server，
    # 用于无人值守远程机的自愈上线（远程覆盖更新重启后无需有人点页面）。
    auto_connect: bool = False
    max_send_size: int = DEFAULT_AGENT_MAX_SEND_SIZE
    retry_times: int = 0
    retry_interval: float = 5
    retry: bool = False
    # 窗口内重试次数用尽后是否继续低频重连：True 表示永远重试直到手动停止，
    # 重连间隔降级为 retry_forever_interval 秒，保证服务端发布重启时间过长时仍能自愈。
    retry_forever: bool = False
    retry_forever_interval: float = 300
    config_sync_url: str = ""
    config_sync_initialized: bool = False
    config_sync_last_sync_at: str = ""
    ticket_ai_workspace_root: str = ""
    # AI 本地仓库根目录：AI 分析优先在此目录下按仓库地址末段匹配同名仓库目录（或目录本身
    # 即为目标仓库），命中后按映射分支派生 worktree；未命中才按映射配置自动克隆到工作区。
    # 兼容旧存量：历史值若为单个仓库路径，其 remote 末段与映射仓库一致也可命中。
    ticket_ai_local_repo_path: str = ""
    ticket_ai_codex_cli_path: str = ""
    # AI 分析本机并发上限：同一时间本机允许执行的 AI 分析任务数（codex/claude Worker
    # 进程数）。超出上限的任务请求在本机排队等待，等待超过剩余超时预算才报错失败；
    # 服务端并发由「AI 配置中心 → 服务端并发数」统一控制（2026-11-23 起两层闸门），
    # 本机上限建议不低于服务端总并发分派到本机的份额。
    ticket_ai_max_concurrent_tasks: int = DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS
    # 截图等证据资源在 Agent 本机的保留天数：到期由 cleanup_expired 自动删除文件
    # 并清出 manifest；默认 30 天（此前硬编码 24h 导致历史截图次日即不可取回）。
    evidence_ttl_days: int = 30
    browser: AgentBrowserConfigModel = AgentBrowserConfigModel()

    @field_validator("max_send_size", mode="before")
    @classmethod
    def normalize_max_send_size(cls, value):
        try:
            resolved = int(value)
        except Exception:
            resolved = DEFAULT_AGENT_MAX_SEND_SIZE
        if resolved <= 0:
            return DEFAULT_AGENT_MAX_SEND_SIZE
        return resolved

    @field_validator("ticket_ai_max_concurrent_tasks", mode="before")
    @classmethod
    def normalize_ticket_ai_max_concurrent_tasks(cls, value):
        """AI 分析并发上限非法值兜底：非整数、非正或不可解析回退默认 1，上限 10。"""
        if isinstance(value, bool):
            return DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS
        if isinstance(value, float) and not value.is_integer():
            return DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS
        try:
            resolved = int(value)
        except Exception:
            return DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS
        if resolved <= 0:
            return DEFAULT_TICKET_AI_MAX_CONCURRENT_TASKS
        return min(resolved, 10)

    @field_validator("evidence_ttl_days", mode="before")
    @classmethod
    def normalize_evidence_ttl_days(cls, value):
        """证据保留天数非法值兜底：非整数、非正或不可解析回退默认 30，上限 3650（10 年）。"""
        if isinstance(value, bool):
            return DEFAULT_EVIDENCE_TTL_DAYS
        if isinstance(value, float) and not value.is_integer():
            return DEFAULT_EVIDENCE_TTL_DAYS
        try:
            resolved = int(value)
        except Exception:
            return DEFAULT_EVIDENCE_TTL_DAYS
        if resolved <= 0:
            return DEFAULT_EVIDENCE_TTL_DAYS
        return min(resolved, 3650)


class SqliteScannedDatabaseModel(BaseModel):
    file_name: str = ""
    file_path: str = ""
    size: int = 0


class SqliteScannedDirectoryModel(BaseModel):
    directory_path: str = ""
    database_files: list[SqliteScannedDatabaseModel] = Field(default_factory=list)


class SqliteTableViewConfigModel(BaseModel):
    visible_columns: list[str] = Field(default_factory=list)
    page_size: int = 100
    filter_field: str = ""
    filter_operator: str = "contains"
    filter_value: str = ""


class SqliteFavoriteSqlModel(BaseModel):
    name: str = ""
    sql: str = ""
    scope: str = "global"
    database_path: str = ""
    table_name: str = ""


class SqliteQueryConfigModel(BaseModel):
    entry_type: str = "pos"
    scanned_directories: list[SqliteScannedDirectoryModel] = Field(default_factory=list)
    last_directory_path: str = ""
    last_database_path: str = ""
    last_table_name: str = ""
    last_sql: str = ""
    table_view_configs: dict[str, SqliteTableViewConfigModel] = Field(default_factory=dict)
    favorite_sqls: list[SqliteFavoriteSqlModel] = Field(default_factory=list)


class FtpConfigModel(BaseModel):
    host: str = ""
    port: int = 21
    username: str = ""
    password: str = ""
    ftp_root: str = ""  # 根目录
    max_connections: int = 50
    max_per_ip: int = 20
    enable_anonymous: bool = False  # 启用匿名访问
    upload_speed: int = 1024 * 10  # KB
    download_speed: int = 1024 * 10
