"""模块回填的候选筛选、模块字典查询及定向批量更新。"""
from dataclasses import dataclass
from typing import Any

from sqlalchemy import case, func, literal, or_, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from module_hrm.entity.do.module_do import HrmModule
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.entity.do.ticket_do import Ticket


@dataclass(frozen=True)
class ModuleChange:
    """记录本批要写入的模块快照与已合并留痕。"""

    ticket: Ticket
    module_id: int
    module_code: str | None
    module_name: str | None
    extra_data: dict[str, Any]
    overwrite: bool


class TicketModuleBackfillDao:
    """同一来源条件复用于前置检查和加锁查询。"""

    @staticmethod
    def _source(scene: str):
        """按来源隔离两种任务，避免共用表格时跨来源更新。"""
        if scene == "sg_pull":
            return Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "sg_pull"
        return or_(Ticket.ticket_no.like("INC%"), Ticket.ticket_no.like("SCTASK%"))

    @classmethod
    def has_empty(cls, db: Session, *, scene: str) -> bool:
        """只需确认存在一张空模块单，无需统计全部候选。"""
        return db.query(Ticket.ticket_id).filter(
            Ticket.del_flag == "0", Ticket.module_id.is_(None), cls._source(scene)
        ).first() is not None

    @classmethod
    def candidates(
        cls, db: Session, *, ticket_nos: list[str], scene: str, include_existing_modules: bool, lock: bool,
    ) -> list[Ticket]:
        """按本批工单号读最新值。写入时锁定行，防止合并留痕时覆盖并发修改。"""
        query = db.query(Ticket).filter(
            Ticket.del_flag == "0", Ticket.ticket_no.in_(ticket_nos), cls._source(scene)
        )
        if not include_existing_modules:
            query = query.filter(Ticket.module_id.is_(None))
        if lock:
            query = query.populate_existing().with_for_update()
        return query.order_by(Ticket.ticket_id).all()

    @staticmethod
    def modules(db: Session, ids: set[int], codes: set[str], names: set[str]) -> list[HrmModule]:
        """一次读取本批需要的启用字典项，按主键稳定处理同名候选。"""
        return db.query(HrmModule).filter(
            HrmModule.status == QtrDataStatusEnum.normal.value,
            or_(HrmModule.module_id.in_(ids), func.lower(HrmModule.module_code).in_(codes),
                func.lower(HrmModule.module_name).in_(names)),
        ).order_by(HrmModule.module_id).all()

    @staticmethod
    def update_batch(db: Session, changes: list[ModuleChange]) -> None:
        """一批一条 CASE UPDATE。并发守卫失配时由调用方回滚整批，禁止误发通知。"""
        if not changes:
            return
        table = Ticket.__table__
        empty = [row.ticket.ticket_id for row in changes if not row.overwrite]
        existing = [row.ticket.ticket_id for row in changes if row.overwrite]
        values = {}
        for name in ("module_id", "module_code", "module_name", "extra_data"):
            # 显式列类型确保 JSON 交由方言编码，避免字符串二次序列化。
            values[name] = case({
                row.ticket.ticket_id: literal(getattr(row, name), type_=table.c[name].type)
                for row in changes
            }, value=table.c.ticket_id)
        stmt = update(table).where(
            table.c.del_flag == "0",
            or_(table.c.ticket_id.in_(existing),
                table.c.ticket_id.in_(empty) & table.c.module_id.is_(None)),
        ).values(**values)
        if db.execute(stmt).rowcount != len(changes):
            raise RuntimeError("模块回填并发冲突，取消当前批次")
        for row in changes:
            for name in values:
                set_committed_value(row.ticket, name, getattr(row, name))
