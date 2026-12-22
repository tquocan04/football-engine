import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.api.main import app
from src.core.database import SessionLocal
from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot

client = TestClient(app)
TEST_MATCH_ID = 900001


@pytest.fixture
def seed_match() -> int:
    """Tạo 1 trận mẫu trước khi chạy test và dọn sạch sau khi test xong."""
    db = SessionLocal()

    def cleanup() -> None:
        # Xóa match_snapshots và match_events TRƯỚC matches vì có khóa ngoại FK
        db.execute(delete(MatchSnapshot).where(MatchSnapshot.match_id == TEST_MATCH_ID))
        db.execute(delete(MatchEvent).where(MatchEvent.match_id == TEST_MATCH_ID))
        db.execute(delete(Match).where(Match.match_id == TEST_MATCH_ID))
        db.execute(
            delete(LiveStanding).where(
                LiveStanding.competition_id == 901,
                LiveStanding.season_id == 901,
            )
        )
        db.commit()

    try:
        cleanup()
        db.add(
            Match(
                match_id=TEST_MATCH_ID,
                competition_id=901,
                season_id=901,
                home_team_id=217,
                home_team_name="Barcelona",
                away_team_id=220,
                away_team_name="Real Madrid",
                status="LIVE",
            )
        )
        db.commit()
        yield TEST_MATCH_ID
    finally:
        cleanup()
        db.close()


def test_health_ok() -> None:
    """Kiểm tra cả liveness (/health) và readiness kết nối DB (/health-db)."""
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    res_db = client.get("/health-db")
    assert res_db.status_code == 200
    assert res_db.json() == {"database": "connected"}


def test_ingest_event_idempotent(seed_match: int) -> None:
    body = {
        "match_id": seed_match,
        "idempotency_key": "pytest-match-900001-seq-1",
        "sequence": 1,
        "period": 1,
        "match_minute": 15,
        "second": 20,
        "event_type": "GOAL",
        "team_id": 217,
        "player_id": 5503,
        "payload": {},
    }

    # Lần 1: tạo mới -> 201 accepted
    res1 = client.post("/events", json=body)
    assert res1.status_code == 201
    data1 = res1.json()
    assert data1["status"] == "accepted"

    # Lần 2: trùng idempotency_key -> 200 duplicate và cùng event_id
    res2 = client.post("/events", json=body)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["status"] == "duplicate"
    assert data2["event_id"] == data1["event_id"]


def test_ingest_event_validation_error(seed_match: int) -> None:
    """Kiểm tra Pydantic chặn đúng event VAR_CANCEL khi thiếu target_event_id."""
    bad_var_body = {
        "match_id": seed_match,
        "idempotency_key": "pytest-match-900001-bad-var",
        "sequence": 2,
        "period": 1,
        "match_minute": 16,
        "second": 10,
        "event_type": "VAR_CANCEL",
        # Cố ý bỏ trống target_event_id để kích hoạt @model_validator trong EventCreate
        "payload": {},
    }

    res = client.post("/events", json=bad_var_body)
    # 422 Unprocessable Entity: FastAPI từ chối ngay ở tầng Pydantic, chưa đụng vào DB
    assert res.status_code == 422


def test_ingest_event_invalid_match_id() -> None:
    """Kiểm tra tầng DB + API chặn đúng khi match_id chưa tồn tại trong bảng matches."""
    invalid_match_body = {
        "match_id": 999999,  # Trận này không tồn tại trong DB -> vi phạm FK fk_match_event_to_match
        "idempotency_key": "pytest-invalid-match-999999",
        "sequence": 1,
        "period": 1,
        "match_minute": 5,
        "second": 0,
        "event_type": "GOAL",
        "team_id": 217,
        "player_id": 5503,
        "payload": {},
    }

    res = client.post("/events", json=invalid_match_body)
    # 400 Bad Request: bắt được IntegrityError, gọi db.rollback() và trả lỗi rõ ràng
    assert res.status_code == 400
    assert "Invalid match_id" in res.json()["detail"]