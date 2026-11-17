"""log_probe CLI：后端应用日志探查命令行入口。

供两类调用方使用：
- AI 分析 worker（Codex/Claude 沙箱内执行，运行时配置经环境变量注入）；
- 开发/运维本机手工执行（回退读取 services/backend_log_probe/runtime.json）。

用法：
  python -m services.backend_log_probe.log_probe locate --tid <三段tid> [--apps a,b] [--all] --json
  python -m services.backend_log_probe.log_probe fetch  --tid <三段tid> [--app a] [--max-lines N] --json
  python -m services.backend_log_probe.log_probe list-apps --json

退出码：0 成功 / 2 无命中（非错误）/ 3 配置或凭证错误 / 4 网络错误。
"""

from __future__ import annotations

import argparse
import json
import sys

from loguru import logger

from services.backend_log_probe.probe_service import (
    BackendLogProbeConfigError,
    BackendLogProbeNetworkError,
    BackendLogProbeService,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="log_probe", description="后端应用日志探查（locate/fetch/list-apps）")
    sub = parser.add_subparsers(dest="action", required=True)

    p_locate = sub.add_parser("locate", help="按 tid 探测各应用的日志命中（参与图谱）")
    p_locate.add_argument("--tid", required=True, help="三段式 tid（设备标识.span.毫秒）")
    p_locate.add_argument("--apps", default="", help="逗号分隔的应用编码；缺省=defaultCandidate 全集")
    p_locate.add_argument("--all", action="store_true", help="探测注册表全部应用")
    p_locate.add_argument("--json", action="store_true", help="JSON 输出（供程序解析）")

    p_fetch = sub.add_parser("fetch", help="拉取命中应用的日志内容")
    p_fetch.add_argument("--tid", required=True, help="三段式 tid")
    p_fetch.add_argument("--app", default="", help="指定单应用；缺省=defaultCandidate 全集")
    p_fetch.add_argument("--max-lines", type=int, default=None, help="每应用最大行数（上限 1000）")
    p_fetch.add_argument("--deep-scan", action="store_true",
                         help="深度探查：文件不限大小/目录不限活性（历史 tid 场景，分钟级耗时）")
    p_fetch.add_argument("--date", default=None,
                         help="日期过滤：只扫文件名含该日期的文件（YYYY-MM-DD；今天=无日期后缀主文件）")
    p_fetch.add_argument("--evidence-dir", default=None, help="证据落盘目录；缺省不落盘仅返回统计")
    p_fetch.add_argument("--json", action="store_true", help="JSON 输出")

    p_list = sub.add_parser("list-apps", help="列出注册的应用清单")
    p_list.add_argument("--json", action="store_true", help="JSON 输出")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主入口，返回进程退出码。"""
    args = _build_parser().parse_args(argv)
    try:
        service = BackendLogProbeService()
    except BackendLogProbeConfigError as exc:
        logger.error(f"配置错误: {exc}")
        print(json.dumps({"ok": False, "error": str(exc), "errorCode": "CONFIG_ERROR"}, ensure_ascii=False))
        return 3

    try:
        if args.action == "list-apps":
            print(json.dumps({"ok": True, "apps": service.list_apps()}, ensure_ascii=False))
            return 0
        if args.action == "locate":
            app_codes = [c.strip() for c in args.apps.split(",") if c.strip()] or None
            result = service.locate(args.tid, app_codes=app_codes, use_all=args.all)
        elif args.action == "fetch":
            app_codes = [args.app] if args.app else None
            result = service.fetch(args.tid, app_codes=app_codes,
                                   evidence_dir=args.evidence_dir, max_lines=args.max_lines,
                                   deep_scan=args.deep_scan, date_filter=args.date)
        else:  # pragma: no cover - argparse 已拦截
            return 3
    except BackendLogProbeConfigError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "errorCode": "CONFIG_ERROR"}, ensure_ascii=False))
        return 3
    except BackendLogProbeNetworkError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "errorCode": "NETWORK_ERROR"}, ensure_ascii=False))
        return 4
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "errorCode": "INVALID_PARAM"}, ensure_ascii=False))
        return 3

    payload = result.to_dict()
    print(json.dumps(payload, ensure_ascii=False))
    # 无命中是正常业务结果（退出码 2），AI 可据此降级到下一数据源
    has_hit = bool(payload.get("probedApps") and any(a.get("hitFiles") for a in payload["probedApps"])) \
        or payload.get("totalLines", 0) > 0
    return 0 if has_hit or payload.get("probedApps") or payload.get("pods") else 2


if __name__ == "__main__":
    sys.exit(main())
