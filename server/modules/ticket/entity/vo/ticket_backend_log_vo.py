"""后端日志探查相关 Pydantic 契约模型（对外 HTTP 接口入参）。"""

from pydantic import BaseModel, ConfigDict, Field


class TicketBackendLogProbeRequestModel(BaseModel):
    """后端应用日志探查请求（POST /ticket/backend-log/probe）。

    服务端读取 sys_config 运行时配置并解析凭证后下发 Agent 执行，
    请求体本身不携带任何端点/凭证内容。
    """

    model_config = ConfigDict(populate_by_name=True)

    agent_code: str = Field(alias="agentCode", description="执行探查的 Agent 编码")
    action: str = Field(description="探查动作：locate / fetch / list-apps")
    tid: str | None = Field(default=None, description="三段式 trace 标识（与 keywords 二选一；locate/fetch 需其一）")
    keywords: list[str] | None = Field(
        default=None, alias="keywords",
        description="关键字模式（任意日志内容固定串，最多 5 个 OR 合并，与 tid 二选一且优先）",
    )
    apps: list[str] | None = Field(default=None, description="限定应用编码列表；缺省用 defaultCandidate 全集")
    use_all: bool = Field(default=False, alias="all", description="探测注册表全部应用")
    max_lines: int | None = Field(default=None, alias="maxLines", description="fetch 每应用最大行数（上限 1000）")
    date_filter: str | None = Field(
        default=None, alias="dateFilter",
        description="日期过滤（YYYY-MM-DD）：只扫文件名含该日期的文件"
                    "（2026-11-16/2026_11_16/20261116 三形态）；等于 Agent 本机今天时反向——"
                    "只扫无日期后缀的活跃主文件；不传=全部文件",
    )
    deep_scan: bool = Field(
        default=False, alias="deepScan",
        description="深度探查：文件不限大小、目录不限活性窗口，全量日志文件参与 grep"
                    "（历史 tid 场景；分钟级耗时，前端超时链已联动放宽）",
    )
    pod_ips: list[str] | None = Field(
        default=None, alias="podIps",
        description="实例 IP 白名单：从探测结果行发起拉取时收窄实例范围，只扫已确认参与的实例",
    )
    files: list[str] | None = Field(
        default=None,
        description="圈定的日志文件名列表（裸文件名不含目录，最多 20 个；"
                    "空=默认分级文件集合；list-files 动作返回的可选项）",
    )
    register_content: bool = Field(
        default=False, alias="registerContent",
        description="fetch 是否把产物登记为 Agent 受控资源（回传 resourceId，供页面查看正文）",
    )
    context_lines: int | None = Field(
        default=None, alias="contextLines",
        description="fetch 命中行前后上下文行数（0-50；缺省用探查配置默认值）",
    )
    ticket_id: int | None = Field(
        default=None, alias="ticketId",
        description="工单 ID（工单 tab 发起时传，落拉取记录关联工单）",
    )
    caps_override: dict | None = Field(
        default=None, alias="capsOverride",
        description="执行参数覆盖（执行参数弹窗；白名单键+正数校验，合并进 runtime.caps）",
    )
    stop_token: str | None = Field(
        default=None, alias="stopToken",
        description="用户手动停止令牌（前端生成的 UUID）：locate/fetch 携带用于登记可中断任务，"
                    "action=stop 时按同一令牌真实中断（Agent 端置位停止事件）",
    )

    def normalize(self) -> None:
        """提交前归一化：去空白、校验 action。"""
        self.agent_code = str(self.agent_code or "").strip()
        self.action = str(self.action or "").strip().lower()
        self.tid = str(self.tid or "").strip() or None
        # 关键字逐个去空白、剔空
        self.keywords = [k.strip() for k in (self.keywords or []) if str(k).strip()] or None
        # 文件名逐个去空白、剔空（合法性由执行器统一校验：路径分隔符/引号注入拒绝）
        self.files = [f.strip() for f in (self.files or []) if str(f).strip()] or None
        # IP 白名单归一化（合法性由执行器按 Pod IP 集合过滤兜底）
        self.pod_ips = [ip.strip() for ip in (self.pod_ips or []) if str(ip).strip()] or None
        # 上下文行数限幅 0-50（执行器侧同款护栏双保险）
        if self.context_lines is not None:
            self.context_lines = max(0, min(int(self.context_lines), 50))
        # 日期过滤归一化：去空白剔空；格式校验 YYYY-MM-DD（Agent 端只按文件名匹配，非法日期=扫不到文件）
        date_raw = str(self.date_filter or "").strip()
        if date_raw:
            import re as _re
            if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_raw):
                raise ValueError(f"dateFilter 日期格式不合法（须为 YYYY-MM-DD）: {date_raw}")
            self.date_filter = date_raw
        else:
            self.date_filter = None
        # 停止令牌归一化（前端生成的 UUID，去空白剔空）
        self.stop_token = str(self.stop_token or "").strip() or None
