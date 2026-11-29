# -*- coding: utf-8 -*-
"""ServiceNow 拉取环境配置脚本（幂等，可重复执行）。

在目标环境执行：凭证（basic_auth 111/222 占位）→ 绑定（ticket_servicenow_pull）→
sys_config 的 ticket.sync.automation 写入 snowPull 段（双表映射+fieldMappings）→
定时任务登记（enabled=0 不启动）。

用法：
    阿里云: cd ~/qtr/api && .venv/bin/python configure_snow.py
    本地dev: cd server && uv run python ../scripts/configure_snow.py
（脚本自动按运行位置定位 .env 与项目根，凭证密钥用当前环境 JWT_SECRET_KEY 加密）
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 定位项目根（含 utils/api_key_util.py 的目录）：远端 ~/qtr/api；本地 scripts 的上级 server
CANDIDATES = [
    os.path.expanduser("~/qtr/api"),
    os.path.abspath(os.path.join(HERE, "..")),
    os.path.abspath(os.path.join(HERE, "..", "server")),
]
PROJECT_ROOT = next((c for c in CANDIDATES if os.path.isfile(os.path.join(c, "utils", "api_key_util.py"))), None)
if not PROJECT_ROOT:
    raise SystemExit("未定位到项目根（需含 utils/api_key_util.py）")
sys.path.insert(0, PROJECT_ROOT)

ENV_PATH = next((p for p in (os.path.join(PROJECT_ROOT, ".env.dev"),
                             os.path.join(PROJECT_ROOT, ".env.prod"),
                             os.path.join(PROJECT_ROOT, ".env")) if os.path.exists(p)), None)
if not ENV_PATH:
    raise SystemExit(f"未找到环境配置文件（{PROJECT_ROOT} 下无 .env.dev/.env.prod/.env）")
import re

env_text = open(ENV_PATH, encoding="utf-8").read()


def env_value(key: str) -> str:
    m = re.search(rf"^{key}\s*=\s*'?(.*?)'?\s*$", env_text, re.M)
    return (m.group(1) or "").strip() if m else ""


DB = dict(host=env_value("DB_HOST") or "localhost", port=int(env_value("DB_PORT") or 3306),
          user=env_value("DB_USERNAME"), password=env_value("DB_PASSWORD"),
          database=env_value("DB_DATABASE"))
print(f"环境: {DB['user']}@{DB['host']}:{DB['port']}/{DB['database']}（env={os.path.basename(ENV_PATH)}）")

import pymysql  # noqa: E402

from utils.api_key_util import ApiKeyUtil  # noqa: E402  # 用目标环境自身代码加密，保证可解密

INSTANCE_URL = "https://dfiretailgroup.service-now.com"
CRED_NAME = "ServiceNow 基础认证凭证"
BINDING_NAME = "ServiceNow 工单拉取绑定"
TASK_KEY = "module_task.scheduler_maintenance.pull_service_now_ticket_sync"

# 默认字段映射模板（与内置默认一致）+ 门店/商家两条来源映射
COMMON_MAPPINGS = [
    {"sourceField": "number", "targetField": "ticketNo"},
    {"sourceField": "short_description", "targetField": "title"},
    {"sourceField": "description", "targetField": "description"},
    {"sourceField": "sys_created_on", "targetField": "createTime"},
    {"sourceField": "caller_id", "targetField": "reporterName"},
    {"sourceField": "caller_id.email", "targetField": "reporterEmail"},
    {"sourceField": "requested_for", "targetField": "reporterName"},
    {"sourceField": "requested_for.email", "targetField": "reporterEmail"},
    {"sourceField": "request_item.requested_for", "targetField": "reporterName"},
    {"sourceField": "request_item.requested_for.email", "targetField": "reporterEmail"},
    {"sourceField": "assigned_to", "targetField": "currentAssigneeName"},
    {"sourceField": "assigned_to.email", "targetField": "currentAssigneeEmail"},
    {"sourceField": "assignment_group", "targetField": "internalOwner"},
    {"sourceField": "u_dfi_subcategory", "targetField": "ticketModle"},
    {"sourceField": "state", "targetField": "ticketStatus"},
]
INCIDENT_EXTRA = [
    {"sourceField": "u_site", "targetField": "ticketStore"},
    {"sourceField": "location", "targetField": "ticketVender"},
]
SC_TASK_EXTRA = [
    {"sourceField": "location", "targetField": "ticketVender"},
]

conn = pymysql.connect(charset="utf8mb4", autocommit=False, **DB)
cur = conn.cursor(pymysql.cursors.DictCursor)

# 1. 凭证（占位账密 111/222，用户后续自行修改）
secret_json = json.dumps({"username": "111", "password": "222"}, ensure_ascii=False, separators=(",", ":"))
cipher = ApiKeyUtil.encrypt_api_key(secret_json)
cur.execute("SELECT credential_id FROM auth_credential WHERE credential_name=%s", (CRED_NAME,))
row = cur.fetchone()
if row:
    cred_id = row["credential_id"]
    cur.execute(
        "UPDATE auth_credential SET credential_type='basic_auth', secret_cipher_text=%s, enabled=1, "
        "update_time=NOW() WHERE credential_id=%s",
        (cipher, cred_id),
    )
    print(f"凭证已存在，更新占位密文: credential_id={cred_id}")
else:
    cur.execute(
        "INSERT INTO auth_credential (credential_name, credential_type, auth_mode, enabled, "
        "auto_refresh_enabled, refresh_interval_sec, sharing_mode, secret_cipher_text, secret_mask, "
        "revision, last_refresh_status, last_refresh_message, del_flag, create_by, update_by, create_time, update_time) "
        "VALUES (%s,'basic_auth','manual',1,0,0,'shared_read',%s,'basic_auth(占位)',1,'never','','0','system','system',NOW(),NOW())",
        (CRED_NAME, cipher),
    )
    cred_id = cur.lastrowid
    print(f"凭证已创建: credential_id={cred_id}")

# 2. 绑定
cur.execute("SELECT binding_id FROM auth_credential_binding WHERE business_type='ticket_servicenow_pull'")
row = cur.fetchone()
if row:
    binding_id = row["binding_id"]
    cur.execute(
        "UPDATE auth_credential_binding SET credential_id=%s, projection_type='basic_auth', "
        "target_url=%s, enabled=1, update_time=NOW() WHERE binding_id=%s",
        (cred_id, INSTANCE_URL, binding_id),
    )
    print(f"绑定已存在，更新指向: binding_id={binding_id}")
else:
    cur.execute(
        "INSERT INTO auth_credential_binding (binding_name, credential_id, business_type, projection_type, "
        "target_url, sharing_mode, writeback_enabled, enabled, del_flag, create_by, update_by, create_time, update_time) "
        "VALUES (%s,%s,'ticket_servicenow_pull','basic_auth',%s,'shared_read',0,1,'0','system','system',NOW(),NOW())",
        (BINDING_NAME, cred_id, INSTANCE_URL),
    )
    binding_id = cur.lastrowid
    print(f"绑定已创建: binding_id={binding_id}")

# 3. sys_config 的 snowPull 段（幂等合并：保留配置其余段）
cur.execute("SELECT config_id, config_value FROM sys_config WHERE config_key='ticket.sync.automation'")
row = cur.fetchone()
config = json.loads(row["config_value"]) if row and row["config_value"] else {}
incident_mappings = COMMON_MAPPINGS + INCIDENT_EXTRA
sctask_mappings = COMMON_MAPPINGS + SC_TASK_EXTRA
config["snowPull"] = {
    "enabled": True,
    "instanceUrl": INSTANCE_URL,
    "credentialBindingId": str(binding_id),
    "windowMinutes": 30,
    "windowOverlapMultiplier": 3,
    "pageSize": 200,
    "conflictPolicy": "skip",
    "priorityMappings": {"1": "P0", "2": "P1", "3": "P2", "4": "P3", "5": "P3"},
    "tables": [
        {"table": "incident", "enabled": True, "queryOverride": "",
         "fieldMappings": incident_mappings, "requiredFields": []},
        {"table": "sc_task", "enabled": True, "queryOverride": "",
         "fieldMappings": sctask_mappings, "requiredFields": []},
    ],
    "forceSync": False,
    "commentSync": {"enabled": False, "includeWorkNotes": False},
}
if row:
    cur.execute("UPDATE sys_config SET config_value=%s, update_by='system', update_time=NOW() WHERE config_id=%s",
                (json.dumps(config, ensure_ascii=False), row["config_id"]))
else:
    cur.execute(
        "INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by, update_by, create_time, update_time) "
        "VALUES ('工单同步自动化','ticket.sync.automation',%s,'Y','system','system',NOW(),NOW())",
        (json.dumps(config, ensure_ascii=False),),
    )
print("snowPull 配置段已写入（双表 enabled，含门店/商家来源映射）")

# 4. 定时任务登记（enabled=0，用户手动启用）
cur.execute("SELECT task_id, enabled FROM celery_periodic_task WHERE task_key=%s", (TASK_KEY,))
row = cur.fetchone()
if row:
    print(f"定时任务已存在: task_id={row['task_id']} enabled={row['enabled']}（未改动，是否启动由你控制）")
    task_id = row["task_id"]
else:
    cur.execute(
        "INSERT INTO celery_periodic_task (owner_type, task_name, task_key, queue_name, execution_mode, "
        "schedule_type, cron_expression, task_args_json, task_kwargs_json, enabled, allow_concurrent, "
        "one_off_consumed, run_count, lock_ttl_seconds, timezone, remark, create_by, update_by, create_time, update_time) "
        "VALUES ('sys','ServiceNow工单拉取',%s,'sys','thread','crontab','0-59/10 * * * *','[]','{}',0,0,"
        "0,0,3600,'Asia/Shanghai','SN 工单拉取，凭证/映射就绪后手动启用','system','system',NOW(),NOW())",
        (TASK_KEY,),
    )
    task_id = cur.lastrowid
    print(f"定时任务已创建（未启动）: task_id={task_id}")

conn.commit()
print("\n=== 配置结果 ===")
print(f"credential_id={cred_id}（占位账密 111/222，请自行修改）")
print(f"binding_id={binding_id}（business_type=ticket_servicenow_pull, target={INSTANCE_URL}）")
print(f"定时任务 task_id={task_id} enabled=0（crontab 0-59/10 * * * *，需要时手动启用）")
conn.close()
