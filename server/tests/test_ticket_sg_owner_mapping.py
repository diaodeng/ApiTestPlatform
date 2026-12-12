"""SG 拉取 Owner/Responsible 处理人映射测试（2026-12-13 补抓）。

验证点：
1. 默认字段映射包含 Owner→currentAssigneeName 与 Responsible→internalOwner 成对项；
2. build_sg_pull_sync_object 组装 payload 时 Owner/Responsible label 值经默认映射
   进入处理人/内部负责人字段与 external_field_mapping 快照。
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DB_TYPE", "sqlite")

from modules.ticket.service.sync.ticket_sg_pull_service import TicketSgPullService


class TestSgOwnerMappingDefaults:
    """SG 默认映射补 Owner/Responsible（处理人信号）测试。"""

    def test_default_mappings_include_owner_pair(self):
        """默认映射含 Owner→currentAssigneeName（处理人）与 Responsible→internalOwner（责任组）。"""
        pairs = set(TicketSgPullService.DEFAULT_FIELD_MAPPINGS)
        assert ("Owner", "currentAssigneeName") in pairs
        assert ("Responsible", "internalOwner") in pairs

    def test_build_payload_maps_owner_to_assignee_fields(self):
        """Ticket Information 含 Owner/Responsible 时进入模型处理人字段与映射快照。"""
        ticket_data = SimpleNamespace(
            ticket_no="00012345",
            ticket_id="12344",
            article_id="999",
            host="sg.example.test",
            title="登录异常",
            title_full="00012345 登录异常",
            queue="L1",
            ticket_information={
                "Queue": "L1",
                "State": "new",
                "Site": "SG Store 001",
                "Owner": "root",
                "Responsible": "L2 Team",
                "Created": "12/12/2026 10:00 (Asia/Hong_Kong)",
            },
            customer_information={"Firstname": "San", "Lastname": "Zhang", "Email": "zhang.san@x.com"},
            email_content="正文",
            images=[],
        )
        config = {"externalSyncRequiredFields": [], "sgPull": {"enabled": True}}
        with patch.object(
            TicketSgPullService,
            "_resolve_ticket_attachments",
            return_value=[],
        ):
            sync_object = TicketSgPullService.build_sg_pull_sync_object(
                ticket_data=ticket_data,
                pull_config={"fieldMappings": []},
                config=config,
                required_fields=["ticketNo", "title", "description", "createTime", "reporterName", "reporterEmail"],
            )
        assert sync_object is not None
        # 处理人字段进入模型顶层
        assert sync_object.current_assignee_name == "root"
        assert sync_object.internal_owner_name == "L2 Team"
        # 映射快照携带 Owner/Responsible 原文，供规则条件/回写读取
        efm = sync_object.extra_data.get("external_field_mapping") or {}
        assert efm.get("currentAssigneeName") == "root"
        assert efm.get("internalOwner") == "L2 Team"
