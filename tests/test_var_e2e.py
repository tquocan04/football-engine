from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.api.main import app
from src.core.config import settings
from src.core.database import SessionLocal
from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot

client = TestClient(app)

E2E_COMP_ID = 888
E2E_SEASON_ID = 888
E2E_MATCH_ID = 920001
HOME_TEAM_ID = 8001
AWAY_TEAM_ID = 8002


@pytest.fixture
def seed_e2e_match(monkeypatch: pytest.MonkeyPatch) -> Generator[int, None, None]:
    """Tạo 1 trận E2E riêng (giải 888/888) và dọn sạch 4 bảng trước/sau test."""
    # Ép chạy chế độ sync trong test E2E để không phụ thuộc ASYNC_WORKER_ENABLED trong .env
    monkeypatch.setattr(settings, "async_worker_enabled", False)
    db = SessionLocal()

    def cleanup() -> None:
        db.execute(delete(MatchSnapshot).where(MatchSnapshot.match_id == E2E_MATCH_ID))
        db.execute(delete(MatchEvent).where(MatchEvent.match_id == E2E_MATCH_ID))
        db.execute(delete(Match).where(Match.match_id == E2E_MATCH_ID))
        db.execute(
            delete(LiveStanding).where(
                LiveStanding.competition_id == E2E_COMP_ID,
                LiveStanding.season_id == E2E_SEASON_ID,
            )
        )
        db.commit()

    try:
        cleanup()
        db.add(
            Match(
                match_id=E2E_MATCH_ID,
                competition_id=E2E_COMP_ID,
                season_id=E2E_SEASON_ID,
                home_team_id=HOME_TEAM_ID,
                home_team_name="Arsenal",
                away_team_id=AWAY_TEAM_ID,
                away_team_name="Chelsea",
                status="SCHEDULED",
            )
        )
        db.commit()
        yield E2E_MATCH_ID
    finally:
        cleanup()
        db.close()


def test_e2e_goal_then_var_cancel_updates_snapshot_and_standings_via_http(seed_e2e_match: int) -> None:
    """
    Luồng End-to-End qua HTTP API (Phase 3 Acceptance Criteria):
    1. POST MATCH_START -> snapshot 0-0 LIVE, BXH mỗi đội 1 điểm.
    2. POST GOAL (Arsenal) -> snapshot 1-0 LIVE, BXH: Arsenal hạng 1 (3 điểm, GD +1), Chelsea hạng 2 (0 điểm, GD -1).
    3. POST VAR_CANCEL (hủy GOAL) -> snapshot quay về 0-0 LIVE, BXH cả 2 đội quay về 1 điểm, GD 0.
    """
    # 1. Bắt đầu trận
    res_start = client.post(
        "/events",
        json={
            "match_id": seed_e2e_match,
            "idempotency_key": "e2e-920001-start",
            "sequence": 1,
            "period": 1,
            "match_minute": 0,
            "second": 0,
            "event_type": "MATCH_START",
            "payload": {},
        },
    )
    assert res_start.status_code == 201

    # 2. Arsenal ghi bàn -> 1-0
    res_goal = client.post(
        "/events",
        json={
            "match_id": seed_e2e_match,
            "idempotency_key": "e2e-920001-goal-1",
            "sequence": 2,
            "period": 1,
            "match_minute": 23,
            "second": 10,
            "event_type": "GOAL",
            "team_id": HOME_TEAM_ID,
            "player_id": 7,
            "payload": {},
        },
    )
    assert res_goal.status_code == 201
    goal_event_id = res_goal.json()["event_id"]

    # Kiểm tra GET /matches/{match_id}/snapshot -> 1-0 LIVE
    snap_res = client.get(f"/matches/{seed_e2e_match}/snapshot")
    assert snap_res.status_code == 200
    snap = snap_res.json()
    assert snap["home_score"] == 1
    assert snap["away_score"] == 0
    assert snap["status"] == "LIVE"
    assert snap["last_event_id"] == goal_event_id

    # Kiểm tra GET /standings -> Arsenal đầu bảng (3đ, +1), Chelsea nhì (0đ, -1)
    st_res = client.get(f"/standings?competition_id={E2E_COMP_ID}&season_id={E2E_SEASON_ID}")
    assert st_res.status_code == 200
    table = st_res.json()
    assert len(table) == 2
    assert table[0]["team_id"] == HOME_TEAM_ID
    assert table[0]["points"] == 3
    assert table[0]["goals_difference"] == 1
    assert table[1]["team_id"] == AWAY_TEAM_ID
    assert table[1]["points"] == 0
    assert table[1]["goals_difference"] == -1

    # 3. VAR hủy bàn thắng của Arsenal
    res_var = client.post(
        "/events",
        json={
            "match_id": seed_e2e_match,
            "idempotency_key": "e2e-920001-var-cancel-1",
            "sequence": 3,
            "period": 1,
            "match_minute": 25,
            "second": 0,
            "event_type": "VAR_CANCEL",
            "target_event_id": goal_event_id,
            "payload": {"reason": "offside"},
        },
    )
    assert res_var.status_code == 201

    # Kiểm tra lại snapshot -> quay về 0-0
    snap_after = client.get(f"/matches/{seed_e2e_match}/snapshot").json()
    assert snap_after["home_score"] == 0
    assert snap_after["away_score"] == 0
    assert snap_after["status"] == "LIVE"
    assert snap_after["version"] == snap["version"] + 1

    # Kiểm tra lại BXH -> cả 2 đội quay về 1 điểm, hiệu số 0
    table_after = client.get(f"/standings?competition_id={E2E_COMP_ID}&season_id={E2E_SEASON_ID}").json()
    assert len(table_after) == 2
    for row in table_after:
        assert row["played"] == 1
        assert row["drawn"] == 1
        assert row["goals_for"] == 0
        assert row["goals_against"] == 0
        assert row["goals_difference"] == 0
        assert row["points"] == 1


def test_get_snapshot_not_found_returns_404() -> None:
    """Trận chưa có snapshot trả 404 Not Found."""
    res = client.get("/matches/999999/snapshot")
    assert res.status_code == 404
