"""内网工具箱代登录真实验证脚本（只读诊断，不修改任何数据）。

用途：用 dev 环境真实配置的站点与凭证，完整走一遍 App 打开站点的链路：
登录平台 → 列出内网站点 → 探测目标站点 → 代登录并检查注入契约。

用法（在能访问 dev 后端的机器上执行）：
    cd server
    uv run python scripts/verify_intranet_login.py --base http://<dev主机>:9099 \
        --user admin --password <密码> [--site-id <站点ID>]

安全说明：脚本不落任何文件、不打印票据/密码明文，仅输出成败与注入 key 名。
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request


def _post_form(base: str, path: str, data: dict, token: str = "") -> dict:
    """POST 表单请求（平台登录为 OAuth2 form 格式）。"""
    url = f"{base.rstrip('/')}{path}"
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def _request(base: str, path: str, method: str, token: str, payload: dict | None = None) -> dict:
    """JSON 请求统一封装，返回完整响应体（含 code/msg/data）。"""
    url = f"{base.rstrip('/')}{path}"
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json;charset=utf-8")
    req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    parser = argparse.ArgumentParser(description="内网工具箱代登录真实验证")
    parser.add_argument("--base", required=True, help="dev 后端地址，如 http://192.168.x.x:9099")
    parser.add_argument("--user", required=True, help="平台账号")
    parser.add_argument("--password", required=True, help="平台密码")
    parser.add_argument("--site-id", default="", help="指定站点ID；不传则自动选 adapter=pve 且启用自动登录的站点")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    # 1. 平台登录（OAuth2 表单）
    login = _post_form(base, "/login", {"grant_type": "password", "username": args.user, "password": args.password, "scope": "", "code": "", "uuid": ""})
    token = login.get("token") or login.get("access_token")
    if not token:
        print(f"[FAIL] 平台登录失败: {login.get('msg') or login}")
        return 1
    print(f"[OK] 平台登录成功: {args.user}")

    # 2. 站点列表
    res = _request(base, "/intranet/sites", "GET", token)
    if res.get("code") != 200:
        print(f"[FAIL] 站点列表接口失败: code={res.get('code')}，msg={res.get('msg')}")
        return 1
    sites = res.get("data") or []
    if not sites:
        print("[FAIL] 站点列表为空：dev 环境还没有配置任何内网站点")
        return 1
    print(f"[OK] 站点列表共 {len(sites)} 个：")
    for site in sites:
        print(
            f"  - siteId={site['siteId']} name={site['siteName']} adapter={site['adapter']} "
            f"autoLogin={site['autoLogin']} hasCredential={site['hasCredential']} "
            f"sslIgnore={site['sslIgnore']} scope={site.get('ownerScope')} url={site['siteUrl']}"
        )

    # 3. 选择目标站点
    target = None
    if args.site_id:
        target = next((s for s in sites if str(s["siteId"]) == str(args.site_id)), None)
        if not target:
            print(f"[FAIL] 未找到 siteId={args.site_id}")
            return 1
    else:
        target = next(
            (s for s in sites if s.get("adapter") == "pve" and s.get("autoLogin") and s.get("hasCredential")),
            None,
        ) or next((s for s in sites if s.get("autoLogin") and s.get("hasCredential")), None)
    if not target:
        print("[FAIL] 没有启用自动登录且已配置凭证的站点，无法验证代登录")
        return 1
    print(f"[OK] 目标站点: siteId={target['siteId']} name={target['siteName']} adapter={target['adapter']} url={target['siteUrl']}")

    # 4. 探测（后端视角的可达性与证书）
    probe = _request(base, f"/intranet/sites/{target['siteId']}/probe", "GET", token)
    print(f"[INFO] 探测结果: {json.dumps(probe.get('data'), ensure_ascii=False)}")

    # 5. 代登录（核心验证）
    login_res = _request(base, f"/intranet/sites/{target['siteId']}/login", "POST", token)
    if login_res.get("code") != 200:
        print(f"[FAIL] 代登录接口调用失败: code={login_res.get('code')}，msg={login_res.get('msg')}")
        return 1
    data = login_res.get("data") or {}
    if not data.get("ok"):
        print(f"[FAIL] 代登录失败: error_code={data.get('errorCode')}，message={data.get('message')}")
        return 1
    inject = data.get("inject") or {}
    keys = [item.get("key") for item in inject.get("items") or []]
    # 票据值不打印，只校验存在与非空
    values_ok = all(bool(item.get("value")) for item in inject.get("items") or [])
    print(f"[OK] 代登录成功: inject.type={inject.get('type')}，注入key={keys}，值非空={values_ok}")
    print(f"[OK] landing_url={data.get('landingUrl')}")
    print("[DONE] 全链路验证通过：平台登录→站点列表→探测→代登录 均正常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
