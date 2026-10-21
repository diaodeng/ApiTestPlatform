"""录制回放异步化（执行记录落库）的回归测试。

背景：录制回放此前是同步长请求（等 Agent 跑完才返回），多步录制必然
触发超时且不留任何执行记录。现改为异步两段式：创建 hrm_web_case_run
记录（recording_id 指向来源录制、trigger_type=recording_replay）后立即
返回，Agent 事件按 webCaseRunId 回流推进状态。

覆盖点：
- DO：web_case_id 可空 + recording_id 列与索引存在；
- VO：执行记录查询模型支持 recording_id / trigger_type 筛选；
- DAO：按 recording_id、trigger_type 筛选执行记录列表。
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from module_hrm.dao.web_case_dao import WebCaseDao
from module_hrm.entity.do.web_case_do import HrmWebCaseRun
from module_hrm.entity.vo.web_case_vo import WebCaseRunRecordPageQueryModel


def _memory_db():
    engine = create_engine("sqlite:///:memory:")
    HrmWebCaseRun.__table__.create(engine)
    return engine


def _seed(db: Session):
    # 用例执行记录（web_case_id 非空、无 recording_id）。
    db.add(
        HrmWebCaseRun(
            web_case_run_id=101,
            web_case_id=9001,
            trigger_type="manual",
            status=1,
        )
    )
    # 录制回放记录（web_case_id 可为空、recording_id 指向来源录制）。
    db.add(
        HrmWebCaseRun(
            web_case_run_id=102,
            web_case_id=None,
            recording_id=5566,
            trigger_type="recording_replay",
            status=9,
        )
    )
    # 关联了用例的录制回放记录（录制时来自某用例）。
    db.add(
        HrmWebCaseRun(
            web_case_run_id=103,
            web_case_id=9001,
            recording_id=5567,
            trigger_type="recording_replay",
            status=1,
        )
    )
    db.commit()


def _row_ids(result):
    rows = result.rows if hasattr(result, "rows") else result
    ids = []
    for row in rows:
        if isinstance(row, dict):
            ids.append(row.get("webCaseRunId") or row.get("web_case_run_id"))
        else:
            ids.append(row.web_case_run_id)
    return sorted(i for i in ids if i is not None)


def test_run_do_allows_null_web_case_id():
    """录制回放记录允许 web_case_id 为空且 recording_id 正常写入。"""
    engine = _memory_db()
    with Session(engine) as db:
        db.add(
            HrmWebCaseRun(
                web_case_run_id=201,
                web_case_id=None,
                recording_id=42,
                trigger_type="recording_replay",
                status=9,
            )
        )
        db.commit()
        record = WebCaseDao.get_run_record(db, 201)
        assert record is not None
        assert record.web_case_id is None
        assert record.recording_id == 42
        assert record.trigger_type == "recording_replay"
    engine.dispose()


def test_list_filter_by_recording_id():
    """执行记录列表支持按 recording_id 筛选（模型按 camelCase 别名入参）。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_run_records(
            db, WebCaseRunRecordPageQueryModel(recordingId="5566")
        )
        assert _row_ids(result) == [102]
    engine.dispose()


def test_list_filter_by_trigger_type():
    """执行记录列表支持按 triggerType 筛选回放记录。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_run_records(
            db, WebCaseRunRecordPageQueryModel(triggerType="recording_replay")
        )
        assert _row_ids(result) == [102, 103]
    engine.dispose()


def test_list_dirty_recording_id_ignored():
    """非法 recording_id 忽略过滤而非报错（防脏参数）。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_run_records(
            db, WebCaseRunRecordPageQueryModel(recording_id="abc")
        )
        assert _row_ids(result) == [101, 102, 103]
    engine.dispose()


def test_list_no_filter_returns_all():
    """无筛选条件时返回全部记录（含回放记录）。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_run_records(db, WebCaseRunRecordPageQueryModel())
        assert _row_ids(result) == [101, 102, 103]
    engine.dispose()
