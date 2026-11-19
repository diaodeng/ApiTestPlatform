"""
诊断配置增强功能测试：MySQL DDL 解析工具与字段字典批量导入模型。

覆盖：
- 真实 sale 表风格 DDL（含生成列/索引/枚举/转义引号 COMMENT）解析；
- 非法输入报错；
- 批量导入模型的 camelCase/蛇形键双键兼容与行数上限校验。
"""

import pytest
from pydantic import ValidationError

from utils.mysql_ddl_parse_util import parse_mysql_create_table

# 模拟真实业务表结构的关键边界：生成列、表级键、含逗号/引号的 COMMENT、ENUM
SALE_DDL = """
CREATE TABLE `sale` (
  `id` bigint(20) unsigned NOT NULL AUTO_INCREMENT COMMENT '主键',
  `group_no` varchar(30) NOT NULL DEFAULT '' COMMENT '集团编号',
  `org_no` varchar(20) NOT NULL DEFAULT '' COMMENT '门店编号,含逗号',
  `total_amt` decimal(12,4) NOT NULL DEFAULT '0.0000' COMMENT '实际收款总额:不含任何折扣',
  `cashier_type` int(11) NOT NULL DEFAULT '0' COMMENT '收银员类型 (''1.正式工 2.小时工'')',
  `business_type` enum('A','B','C') NOT NULL COMMENT '业务类型',
  `upload_flag` int(11) NOT NULL DEFAULT '0' COMMENT '上传标志 0-未上传  1-上传成功',
  `router_index` char(2) GENERATED ALWAYS AS (lpad((crc32(`org_no`) % 100),2,'0')) VIRTUAL,
  `sale_ext_info` json DEFAULT NULL COMMENT '销售扩展信息(秒)',
  `nr_dt` varchar(10) DEFAULT NULL COMMENT '记账日期',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uniq_sale_id_1` (`org_no`,`pos_id`,`sale_dt`,`sale_id`),
  KEY `idx_sale_saledt` (`sale_dt`),
  CONSTRAINT `fk_x` FOREIGN KEY (`id`) REFERENCES `t`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='销售订单';
"""


class TestParseMysqlCreateTable:
    """DDL 解析工具测试。"""

    def test_parse_real_sale_ddl(self):
        """真实 sale 表结构：表名与字段集合正确，表级定义与生成列被跳过。"""
        table_name, columns = parse_mysql_create_table(SALE_DDL)
        assert table_name == "sale"
        names = [c.column_name for c in columns]
        # 字段全部解析（生成列 router_index 不在结果中）
        assert names == [
            "id",
            "group_no",
            "org_no",
            "total_amt",
            "cashier_type",
            "business_type",
            "upload_flag",
            "sale_ext_info",
            "nr_dt",
        ]
        # 类型保留展示宽度与 unsigned
        assert columns[0].column_type == "bigint(20) unsigned"
        assert columns[3].column_type == "decimal(12,4)"
        # COMMENT 含逗号完整保留
        assert columns[2].column_desc == "门店编号,含逗号"
        # COMMENT 含转义引号还原为单引号
        assert columns[4].column_desc == "收银员类型 ('1.正式工 2.小时工')"
        # 含括号 COMMENT 完整保留
        assert columns[7].column_desc == "销售扩展信息(秒)"

    def test_enum_values_parsed(self):
        """ENUM 类型解析出枚举值列表，类型收敛为 ENUM。"""
        _, columns = parse_mysql_create_table(SALE_DDL)
        enum_col = next(c for c in columns if c.column_name == "business_type")
        assert enum_col.column_type == "ENUM"
        assert enum_col.enum_values == [
            {"value": "A", "meaning": "A"},
            {"value": "B", "meaning": "B"},
            {"value": "C", "meaning": "C"},
        ]

    def test_missing_comment_desc_empty(self):
        """无 COMMENT 的字段含义为空，由用户补填。"""
        ddl = "CREATE TABLE t (`a` int NOT NULL, `b` varchar(10) COMMENT 'B含义')"
        _, columns = parse_mysql_create_table(ddl)
        assert columns[0].column_desc == ""
        assert columns[1].column_desc == "B含义"

    def test_if_not_exists_and_no_backtick(self):
        """兼容 IF NOT EXISTS 与无反引号写法。"""
        ddl = "CREATE TABLE IF NOT EXISTS payment_record (id int NOT NULL COMMENT '主键')"
        table_name, columns = parse_mysql_create_table(ddl)
        assert table_name == "payment_record"
        assert columns[0].column_name == "id"

    def test_invalid_ddl_raises(self):
        """非 DDL 文本报错并给可读提示。"""
        with pytest.raises(ValueError, match="CREATE TABLE"):
            parse_mysql_create_table("这不是建表语句")
        with pytest.raises(ValueError, match="为空"):
            parse_mysql_create_table("   ")


class TestBatchImportModel:
    """批量导入请求模型校验测试。"""

    def _make_import_model(self):
        from modules.ticket.entity.vo.ticket_diag_config_vo import TicketDiagDbDictBatchImportModel

        return TicketDiagDbDictBatchImportModel

    def test_camel_case_alias_accepted(self):
        """前端 camelCase 请求（dbKey/tableName/skipExisting）正常解析。"""
        model_cls = self._make_import_model()
        model = model_cls.model_validate(
            {
                "dbKey": "cpos_df",
                "tableName": "sale",
                "skipExisting": True,
                "relatedModuleCodes": "pos",
                "rows": [{"columnName": "org_no", "columnDesc": "门店编号"}],
            }
        )
        assert model.db_key == "cpos_df"
        assert model.table_name == "sale"
        assert model.skip_existing is True
        assert model.rows[0].column_name == "org_no"

    def test_empty_key_rejected(self):
        """库标识/表名为空时报错。"""
        model_cls = self._make_import_model()
        with pytest.raises(ValidationError):
            model_cls.model_validate({"dbKey": "", "tableName": "sale", "rows": [{"columnName": "a"}]})

    def test_row_limit_200(self):
        """单次导入超过 200 行拒绝。"""
        model_cls = self._make_import_model()
        rows = [{"columnName": f"c{i}", "columnDesc": "x"} for i in range(201)]
        with pytest.raises(ValidationError, match="200"):
            model_cls.model_validate({"dbKey": "k", "tableName": "t", "rows": rows})


class TestParseDdlService:
    """解析服务方法测试（纯函数，不触库）。"""

    def test_parse_ddl_returns_table_and_rows(self):
        """服务层解析返回 camelCase 结构。"""
        from modules.ticket.entity.vo.ticket_diag_config_vo import TicketDiagDbDictParseDdlModel
        from modules.ticket.service.diag_config.ticket_diag_config_admin_service import TicketDiagConfigAdminService

        parse_model = TicketDiagDbDictParseDdlModel.model_validate({"ddl": SALE_DDL})
        result = TicketDiagConfigAdminService.parse_ddl(parse_model)
        assert result["tableName"] == "sale"
        assert len(result["rows"]) == 9
        assert result["rows"][0]["columnName"] == "id"

    def test_parse_ddl_invalid_raises_qtr_error(self):
        """非法 DDL 转 QTRBaseError（controller 层给用户可读提示）。"""
        from exceptions.exception import QTRBaseError
        from modules.ticket.entity.vo.ticket_diag_config_vo import TicketDiagDbDictParseDdlModel
        from modules.ticket.service.diag_config.ticket_diag_config_admin_service import TicketDiagConfigAdminService

        parse_model = TicketDiagDbDictParseDdlModel.model_validate({"ddl": "garbage"})
        with pytest.raises(QTRBaseError):
            TicketDiagConfigAdminService.parse_ddl(parse_model)
