"""诊断配置请求/响应与解析边界回归；内存 SQLite，不访问生产服务。"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.dao.ticket_diag_config_dao import TicketDiagConfigDao, TicketDiagConfigDaoSync
from modules.ticket.entity.do.ticket_diag_config_do import TicketDiagConfigEntry, TicketDiagDbColumnDict
from modules.ticket.entity.vo.ticket_diag_config_vo import (
    TicketDiagConfigEntryCreateModel,
    TicketDiagConfigEntryEditModel,
    TicketDiagConfigEntryResponseModel,
    TicketDiagDbColumnDictCreateModel,
    TicketDiagDbColumnDictEditModel,
    TicketDiagDbColumnDictResponseModel,
    TicketDiagModuleContextModel,
)
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.diag_config.ticket_diag_config_admin_service import TicketDiagConfigAdminService
from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import TicketDiagConfigPromptService
from modules.ticket.service.diag_config.ticket_diag_config_resolve_service import TicketDiagConfigResolveService


@pytest_asyncio.fixture
async def async_db():
    """只创建当前模块两张表，避免其他域 MySQL 专属字段污染 SQLite 测试。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn, tables=[TicketDiagConfigEntry.__table__, TicketDiagDbColumnDict.__table__]
            )
        )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _entry_payload(**overrides):
    """构造资源卡双键回归用请求，调用方覆盖所需字段。"""
    payload = {
        "scopeType": "global",
        "entryType": "resource",
        "resourceType": "backend_app",
        "title": "  支付应用  ",
        "content": {"appCode": "pay", "description": "支付", "businessTag": "自定义"},
    }
    payload.update(overrides)
    return payload


def _dict_payload(**overrides):
    """构造字段字典请求。"""
    payload = {"dbKey": " db ", "tableName": " orders ", "columnName": " status ", "columnDesc": " 状态 "}
    payload.update(overrides)
    return payload


def test_entry_create_edit_share_normalization_and_keep_extensions():
    """创建编辑接受对象/JSON 字符串、蛇形/驼峰字段，未知扩展字段不丢。"""
    content = {"app_code": "pay", "default_log_paths": ["/var/log/pay"], "customHint": {"a": 1}}
    create = TicketDiagConfigEntryCreateModel.model_validate(
        _entry_payload(scopeType="project", projectId="2010907534195712", moduleCode="ignored", content=content)
    )
    edit = TicketDiagConfigEntryEditModel.model_validate(
        _entry_payload(
            entryId="9007199254740993", scopeType="project", projectId="2010907534195712",
            moduleCode="ignored", content=json.dumps(content),
        )
    )
    for model in (create, edit):
        assert model.module_code == ""
        assert model.resource_key == "支付应用"
        assert json.loads(model.content) == {
            "appCode": "pay", "defaultLogPaths": ["/var/log/pay"], "customHint": {"a": 1}
        }
    assert edit.entry_id == 9007199254740993


@pytest.mark.parametrize("model_class", [TicketDiagConfigEntryCreateModel, TicketDiagConfigEntryEditModel])
def test_entry_models_validate_resource_and_legacy_playbook(model_class):
    """旧 code_repo 自由卡与仅有标题的 Playbook 可用，坏步骤和危险 URL 被拒。"""
    extra = {"entryId": "1"} if model_class is TicketDiagConfigEntryEditModel else {}
    old = model_class.model_validate(
        _entry_payload(**extra, resourceType="code_repo", content={"description": "历史卡"})
    )
    assert json.loads(old.content) == {"description": "历史卡"}
    playbook = model_class.model_validate(
        _entry_payload(**extra, resourceType="playbook", content={"steps": [{"title": "先查日志"}]})
    )
    assert json.loads(playbook.content)["steps"] == [{"title": "先查日志"}]
    with pytest.raises(ValidationError, match="title"):
        model_class.model_validate(
            _entry_payload(**extra, resourceType="playbook", content={"steps": [{"title": " "}]})
        )
    with pytest.raises(ValidationError, match="仓库地址"):
        model_class.model_validate(
            _entry_payload(**extra, resourceType="code_repo", content={"repoUrl": "https://u:secret@repo/a.git"})
        )
    model = model_class.model_validate(
        _entry_payload(
            **extra, resourceType="code_repo",
            content={"repoUrl": "git@code.example.com:team/repo.git", "purpose": "支付", "defaultBranch": "main"},
        )
    )
    assert json.loads(model.content)["repoUrl"] == "git@code.example.com:team/repo.git"


def test_list_row_contract_uses_object_string_and_safe_bigint():
    """对外列表：资源对象、知识 Markdown 字符串、entry/dict/project BIGINT 字符串。"""
    huge = 9007199254740993
    resource = TicketDiagConfigEntryResponseModel.model_validate(
        {
            "entryId": huge, "projectId": huge, "scopeType": "project", "moduleCode": "",
            "entryType": "resource", "resourceType": "code_repo", "resourceKey": "repo", "title": "仓库",
            "content": '{"repoUrl":"https://code.example.com/a.git","ext":"x"}',
            "tags": "", "sourceUrl": "", "enabled": True, "sort": 0,
        }
    ).model_dump(by_alias=True)
    assert resource["content"] == {"repoUrl": "https://code.example.com/a.git", "ext": "x"}
    assert resource["entryId"] == resource["projectId"] == str(huge)
    knowledge = dict(resource, entryType="knowledge", resourceType="", content="**说明**")
    assert TicketDiagConfigEntryResponseModel.model_validate(knowledge).content == "**说明**"
    dict_row = TicketDiagDbColumnDictResponseModel.model_validate(
        {"dictId": huge, "dbKey": "db", "tableName": "t", "columnName": "c", "columnType": "varchar",
         "columnDesc": "含义", "relatedModuleCodes": "", "enabled": True}
    )
    assert dict_row.model_dump(by_alias=True)["dictId"] == str(huge)
    assert TicketDiagModuleContextModel(project_id=huge).model_dump(by_alias=True)["projectId"] == str(huge)


@pytest.mark.parametrize("model_class", [TicketDiagDbColumnDictCreateModel, TicketDiagDbColumnDictEditModel])
def test_dict_create_edit_accept_camel_case_without_422(model_class):
    """新建/编辑字段字典统一接受 camelCase 且修剪键；空含义拒绝。"""
    extra = {"dictId": "9007199254740993"} if model_class is TicketDiagDbColumnDictEditModel else {}
    model = model_class.model_validate(_dict_payload(**extra))
    assert (model.db_key, model.table_name, model.column_name, model.column_desc) == ("db", "orders", "status", "状态")
    with pytest.raises(ValidationError, match="columnDesc"):
        model_class.model_validate(_dict_payload(**extra, columnDesc="   "))


@pytest.mark.asyncio
async def test_create_entry_awaits_scope_reference_before_insert(async_db):
    """项目作用域不存在必须在新增前被拒，校验协程不得漏 await。"""
    from exceptions.exception import QTRBaseError

    model = TicketDiagConfigEntryCreateModel.model_validate(
        _entry_payload(scopeType="project", projectId="123", content={"appCode": "pay"})
    )
    with patch.object(
        TicketDiagConfigAdminService, "_project_exists", new_callable=AsyncMock, return_value=False
    ) as exists:
        with pytest.raises(QTRBaseError, match="项目不存在"):
            await TicketDiagConfigAdminService.create_entry(async_db, model, "tester")
    exists.assert_awaited_once()
    assert (await TicketDiagConfigDao.list_enabled_entries_by_scope(
        async_db, project_id=123, module_code="", entry_type="resource"
    )) == []


@pytest.mark.asyncio
async def test_digest_changes_with_content_dictionary_and_same_scope_priority(async_db):
    """同 scope sort 小者生效，修改正文或字典后 digest 变化且异步解析正确。"""
    entries = [
        TicketDiagConfigEntry(entry_id=1, scope_type="global", project_id=0, module_code="", entry_type="resource",
                              resource_type="database", resource_key="db", title="全局库", content='{"dbKey":"db"}',
                              enabled=True, sort=0, del_flag="0"),
        TicketDiagConfigEntry(entry_id=2, scope_type="project", project_id=100, module_code="", entry_type="resource",
                              resource_type="database", resource_key="db", title="同层优先", content='{"dbKey":"db"}',
                              enabled=True, sort=1, del_flag="0"),
        TicketDiagConfigEntry(entry_id=3, scope_type="project", project_id=100, module_code="", entry_type="resource",
                              resource_type="database", resource_key="db", title="同层靠后", content='{"dbKey":"db"}',
                              enabled=True, sort=2, del_flag="0"),
    ]
    async_db.add_all(entries)
    await async_db.flush()
    context = await TicketDiagConfigResolveService.resolve_module_context(async_db, project_id=100, module_code="pos")
    assert [(row["title"], row["overriddenSources"]) for row in context.resolved_entries] == [
        ("同层优先", ["global", "project"])
    ]
    original = context.config_digest
    entries[1].content = '{"dbKey":"db","description":"新版"}'
    await async_db.flush()
    context = await TicketDiagConfigResolveService.resolve_module_context(async_db, project_id=100, module_code="pos")
    assert context.config_digest != original
    before_dict = context.config_digest
    async_db.add(TicketDiagDbColumnDict(dict_id=11, db_key="db", table_name="orders", column_name="status",
                                        column_desc="订单状态", related_module_codes="pos", enabled=True, del_flag="0"))
    await async_db.flush()
    context = await TicketDiagConfigResolveService.attach_db_dict(async_db, context)
    assert context.config_digest != before_dict
    assert [row["columnName"] for row in context.db_dict] == ["status"]


@pytest.mark.asyncio
async def test_dict_filters_fail_closed_and_exact_module(async_db):
    """空授权列表不访问全库，空关联全模块可见，模块编码按完整 token 命中。"""
    async_db.add_all([
        TicketDiagDbColumnDict(dict_id=20 + index, db_key="db", table_name="t", column_name=name,
                               column_desc=name, related_module_codes=codes, enabled=True, del_flag="0")
        for index, (name, codes) in enumerate((
            ("common", ""), ("pos", "pos"), ("other", "pos_sale"), ("multi", "payment,pos"),
        ))
    ])
    await async_db.flush()
    assert await TicketDiagConfigDao.list_enabled_dict_by_db_keys(async_db, [], "pos") == []
    rows = await TicketDiagConfigDao.list_enabled_dict_by_db_keys(async_db, ["db"], "pos")
    assert {row.column_name for row in rows} == {"common", "pos", "multi"}
    rows = await TicketDiagConfigDao.list_enabled_dict_by_db_keys(async_db, ["db"], "")
    assert {row.column_name for row in rows} == {"common"}


def test_sync_dict_filters_fail_closed_and_exact_module():
    """同步 DAO 与异步 DAO 的字段字典授权/模块筛选行为一致。"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[TicketDiagDbColumnDict.__table__])
    with Session(engine) as db:
        db.add_all([
            TicketDiagDbColumnDict(dict_id=31, db_key="db", table_name="t", column_name="common",
                                   column_desc="公共", related_module_codes="", enabled=True, del_flag="0"),
            TicketDiagDbColumnDict(dict_id=32, db_key="db", table_name="t", column_name="not_pos",
                                   column_desc="其他", related_module_codes="pos_sale", enabled=True, del_flag="0"),
        ])
        db.flush()
        assert TicketDiagConfigDaoSync.list_enabled_dict_by_db_keys_sync(db, [], "pos") == []
        rows = TicketDiagConfigDaoSync.list_enabled_dict_by_db_keys_sync(db, ["db"], "pos")
        assert [row.column_name for row in rows] == ["common"]
    engine.dispose()


@pytest.mark.asyncio
async def test_async_analysis_injection_is_awaited():
    """AI 异步任务使用诊断注入时必须 await 返回的模型，不能静默吞 AttributeError。"""
    from modules.ticket.entity.vo.ticket_diag_config_vo import TicketDiagPromptInjectionModel

    injection = TicketDiagPromptInjectionModel(resource_section="- 支付应用", config_digest="version1")
    ticket = SimpleNamespace(ticket_id=1, project_id=100, module_code="pos", title="支付失败", description="", tags="")
    with patch.object(
        TicketDiagConfigPromptService, "build_injection_async", new_callable=AsyncMock, return_value=injection
    ) as build:
        result = await TicketAiAnalysisService._build_diag_injection_safe_async(object(), ticket, {"mcpEnabled": True})
    build.assert_awaited_once()
    # mcpEnabled 从 context_payload 传入构建参数（注入口径在创建时定稿）。
    assert build.call_args.kwargs["mcp_enabled"] is True
    assert result == injection.model_dump(by_alias=True)


@pytest.mark.asyncio
async def test_mcp_schema_empty_authorization_returns_empty_without_dict_query():
    """MCP 无授权数据库资源时响应空列，不得访问字典全库。"""
    from modules.ticket.controller.ticket_ai_mcp_controller import mcp_db_schema

    ticket = SimpleNamespace(project_id=100, module_code="pos")
    context = TicketDiagModuleContextModel(project_id=100, module_code="pos")
    auth = SimpleNamespace(task_id="1")
    audit = SimpleNamespace(task_id="", success=lambda data: None, rejected=lambda msg: None, failed=lambda msg: None)

    class FakeAuditContext:
        """仅验证回调响应与授权边界，不落调用链记录。"""

        async def __aenter__(self):
            """进入模拟审计。"""
            return audit

        async def __aexit__(self, *_args):
            """退出模拟审计。"""
            return None

    with (
        patch(
            "modules.ticket.controller.ticket_ai_mcp_controller._resolve_mcp_auth",
            new_callable=AsyncMock, return_value=auth,
        ),
        patch("modules.ticket.dao.ticket_dao.TicketDao.get_ticket_by_id", new_callable=AsyncMock, return_value=ticket),
        patch.object(
            TicketDiagConfigResolveService, "resolve_module_context", new_callable=AsyncMock, return_value=context,
        ),
        patch(
            "modules.ticket.controller.ticket_ai_mcp_controller.TicketAiCallAuditService.track_call",
            return_value=FakeAuditContext(),
        ),
        patch.object(TicketDiagConfigDao, "list_enabled_dict_by_db_keys", new_callable=AsyncMock) as query,
    ):
        response = await mcp_db_schema(
            SimpleNamespace(), 1, db_key="", table_name="", query_db=object(), authorization="token"
        )
    query.assert_not_awaited()
    assert json.loads(response.body)["data"] == {"total": 0, "columns": []}


def test_mcp_disabled_keeps_playbook_steps_and_only_strips_generated_hints():
    """关闭 MCP 后仅删除平台工具尾注，不因步骤提及工具名删掉人工步骤。"""
    context = SimpleNamespace(
        resolved_entries=[{"resourceType": "playbook", "title": "排查", "content": {
            "steps": [{"title": "搜索 search_knowledge 获取历史经验"}]}, "scopeType": "global"}],
        db_dict=[], knowledge_entries=[{"title": "经验", "content": "**原文**"}], config_digest="abc",
    )
    rendered = TicketDiagConfigPromptService.render_injection(context, mcp_enabled=False)
    disabled = TicketDiagConfigPromptService.join_injection_blocks(
        rendered.model_dump(by_alias=True), mcp_enabled=False
    )
    assert "搜索 search_knowledge 获取历史经验" in disabled
    assert "以上为排查经验标题清单" not in disabled
    # MCP 关闭时知识按相关性注入正文摘要（无工具可按需取正文），不再是仅标题。
    assert "经验" in disabled and "**原文**" in disabled
    assert "Playbook" in disabled


def test_mcp_off_injects_relevant_knowledge_body_and_dict_columns():
    """MCP 关闭时：相关知识正文与命中字段进 prompt，无关知识只列标题。"""
    knowledge = [
        {"title": "礼券核销失败排查", "content": "礼券核销依赖 coupon 服务，先查核销日志的错误码。", "sort": 10},
        {"title": "会员积分迁移", "content": "积分迁移每日凌晨跑批。", "sort": 1},
        {"title": "促销价格计算", "content": "促销价 = 原价 - 优惠，走 price 服务。", "sort": 5},
    ]
    db_dict = [
        {"dbKey": "promo", "tableName": "coupon_order", "columnName": "__table__", "columnDesc": "礼券订单表"},
        {"dbKey": "promo", "tableName": "coupon_order", "columnName": "status", "columnType": "tinyint",
         "columnDesc": "核销状态", "enumValues": [{"value": "1", "meaning": "已核销"}]},
        {"dbKey": "promo", "tableName": "coupon_order", "columnName": "tid", "columnType": "varchar",
         "columnDesc": "交易号"},
        {"dbKey": "promo", "tableName": "member_log", "columnName": "point", "columnType": "int",
         "columnDesc": "积分"},
    ]
    context = SimpleNamespace(
        resolved_entries=[], db_dict=db_dict, knowledge_entries=knowledge, config_digest="abc",
    )
    rendered = TicketDiagConfigPromptService.render_injection(
        context, mcp_enabled=False, ticket_text="礼券核销失败 tid=123 状态不对"
    )
    assert "礼券核销失败排查" in rendered.knowledge_section
    assert "先查核销日志的错误码" in rendered.knowledge_section
    # 三条知识都在上限 3 条内全部注入（无省略提示）；相关性文本注入正文而非仅标题。
    assert "相关性最高" in rendered.knowledge_section
    # 命中的表关键字段注入（含枚举），无关表不展开字段。
    assert "coupon_order" in rendered.db_dict_section
    assert "核销状态" in rendered.db_dict_section and "已核销" in rendered.db_dict_section
    assert "tid" in rendered.db_dict_section
    assert "point" not in rendered.db_dict_section
    # 无 search_knowledge 悬空引用。
    assert "search_knowledge" not in rendered.knowledge_section
    assert "get_database_schema" not in rendered.db_dict_section


def test_mcp_on_keeps_title_list_and_column_hint_unchanged():
    """MCP 开启时保持按需化口径：知识只给标题清单、字典只给统计行。"""
    knowledge = [{"title": "经验一", "content": "正文", "sort": 1}]
    db_dict = [
        {"dbKey": "db", "tableName": "t", "columnName": "__db__", "columnDesc": "库"},
        {"dbKey": "db", "tableName": "t", "columnName": "status", "columnType": "tinyint",
         "columnDesc": "订单状态字段"},
    ]
    context = SimpleNamespace(
        resolved_entries=[], db_dict=db_dict, knowledge_entries=knowledge, config_digest="abc",
    )
    rendered = TicketDiagConfigPromptService.render_injection(context, mcp_enabled=True, ticket_text="经验一")
    # 正文不注入：知识条目的 content 不出现（提示行中的"正文不内嵌"字样除外）。
    assert "正文" not in rendered.knowledge_section.replace("正文不内嵌", "")
    assert "search_knowledge" in rendered.knowledge_section
    assert "get_database_schema" in rendered.db_dict_section
    assert "核销状态" not in rendered.db_dict_section and "订单状态" not in rendered.db_dict_section


def test_shared_budget_omits_whole_items_without_mid_cut():
    """三段共享总预算：超预算的知识条目整条跳过并计数，资源段不被挤掉。"""
    knowledge = [
        {"title": f"经验{i}", "content": "正文内容" * 120, "sort": i} for i in range(20)
    ]
    context = SimpleNamespace(
        resolved_entries=[{"resourceType": "backend_app", "title": "应用", "content": {"appCode": "pay"},
                           "scopeType": "global"}],
        db_dict=[], knowledge_entries=knowledge, config_digest="abc",
    )
    rendered = TicketDiagConfigPromptService.render_injection(
        context, mcp_enabled=False, ticket_text="应用异常"
    )
    total = len(rendered.resource_section) + len(rendered.db_dict_section) + len(rendered.knowledge_section)
    assert "应用" in rendered.resource_section
    # 注入段落总量守共享预算（8100 容忍省略提示行）。
    assert total <= 8100  # PROMPT_BUDGET_CHARS=8000 + 省略提示行容差
    assert "未注入" in rendered.knowledge_section


def test_relevance_ranking_title_beats_body_and_stable_order():
    """相关性排序：标题命中权重高于正文命中，同分按 sort 稳定排序。"""
    knowledge = [
        {"title": "积分迁移", "content": "促销活动的积分规则", "sort": 9},
        {"title": "会员体系", "content": "积分迁移说明", "sort": 1},
        {"title": "促销规则", "content": "促销价格计算", "sort": 5},
    ]
    ranked = TicketDiagConfigPromptService._rank_knowledge_rows(knowledge, "促销")
    # 标题命中"促销"的两个条目并列（sort 5 < 9），正文命中的排最后。
    assert [row["title"] for row in ranked][:2] == ["促销规则", "积分迁移"]
    assert ranked[-1]["title"] == "会员体系"


def test_batch_import_accepts_null_enum_values():
    """批量导入行显式传 enumValues=null 不再 422（缺失/[]/null 三种口径均合法）。"""
    from modules.ticket.entity.vo.ticket_diag_config_vo import TicketDiagDbDictBatchImportModel

    payload = {
        "dbKey": "cpos_df",
        "tableName": "cpos_hang_recover_order_log",
        "skipExisting": True,
        "relatedModuleCodes": "pos-client,POS客户端,取单挂单",
        "rows": [
            {"columnName": "type", "columnType": "int(3)", "columnDesc": "1暂停交易中", "enumValues": None},
            {"columnName": "receipt_sn", "columnType": "varchar(128)", "columnDesc": "小票号"},
            {"columnName": "yn", "columnType": "int(3)", "columnDesc": "yn", "enumValues": []},
        ],
    }
    model = TicketDiagDbDictBatchImportModel.model_validate(payload)
    assert [row.enum_values for row in model.rows] == [None, None, []]
