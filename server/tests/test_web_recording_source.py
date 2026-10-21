"""录制来源（source）区分功能的回归测试。

背景：门店配置任务与 Web 用例管理共用 hrm_web_recording_session，
此前只能靠 web_case_id 是否为空猜测来源（不可靠）。现增加 source 列
显式区分，列表接口按来源白名单筛选。

覆盖点：
- DO 默认值与自定义来源写入；
- 启动请求模型的 source 默认值；
- DAO 列表按来源筛选与非法值兜底。
"""

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from module_hrm.dao.web_case_dao import WebCaseDao
from module_hrm.entity.do.web_case_do import HrmWebRecordingSession
from module_hrm.entity.vo.web_case_vo import (
    WebRecordingSessionPageQueryModel,
    WebRecordingStartRequestModel,
)


def _memory_db():
    engine = create_engine("sqlite:///:memory:")
    HrmWebRecordingSession.__table__.create(engine)
    return engine


def _seed(db: Session):
    db.add(
        HrmWebRecordingSession(
            recording_id=1, session_name="a", start_url="https://x", source="web_case"
        )
    )
    db.add(
        HrmWebRecordingSession(
            recording_id=2, session_name="b", start_url="https://x", source="config_task"
        )
    )
    db.add(
        HrmWebRecordingSession(
            recording_id=3, session_name="c", start_url="https://x", source="web_case"
        )
    )
    db.commit()


def _row_ids(result):
    rows = result.rows if hasattr(result, "rows") else result
    ids = []
    for row in rows:
        if isinstance(row, dict):
            ids.append(row.get("recordingId") or row.get("recording_id"))
        else:
            ids.append(row.recording_id)
    return sorted(i for i in ids if i is not None)


def test_start_request_source_default():
    """启动请求未传 source 时默认 web_case，兼容既有调用方。"""
    model = WebRecordingStartRequestModel(startUrl="https://example.com")
    assert model.source == "web_case"
    model2 = WebRecordingStartRequestModel(startUrl="https://example.com", source="config_task")
    assert model2.source == "config_task"


def test_session_do_source_default():
    """DO 默认来源为 web_case，可写入 config_task。"""
    engine = _memory_db()
    with Session(engine) as db:
        db.add(HrmWebRecordingSession(session_name="t", start_url="https://x"))
        db.commit()
        row = db.execute(select(HrmWebRecordingSession)).scalars().first()
        assert row.source == "web_case"
    engine.dispose()


def test_list_filter_by_source():
    """列表接口按来源筛选：config_task 只返回配置录制。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_recording_sessions(
            db, WebRecordingSessionPageQueryModel(source="config_task")
        )
        assert _row_ids(result) == [2]
    engine.dispose()


def test_list_no_source_filter_returns_all():
    """来源为空时不过滤（录制记录页可看全部）。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_recording_sessions(
            db, WebRecordingSessionPageQueryModel(source="")
        )
        assert _row_ids(result) == [1, 2, 3]
    engine.dispose()


def test_list_dirty_source_falls_back_to_all():
    """非法来源值忽略过滤而非清空列表（防脏参数）。"""
    engine = _memory_db()
    with Session(engine) as db:
        _seed(db)
        result = WebCaseDao.list_recording_sessions(
            db, WebRecordingSessionPageQueryModel(source="x'; drop")
        )
        assert _row_ids(result) == [1, 2, 3]
    engine.dispose()
