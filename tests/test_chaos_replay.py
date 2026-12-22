from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from src.api.main import app
from src.core.config import settings
from src.core.database import SessionLocal
from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot
from src.domain.schemas import EventType
from src.replay.fault_injector import (
    inject_duplicates,
    inject_var_cancel,
    inject_var_update,
    shuffle_out_of_order,
)
from src.replay.runner import replay_events_via_client
from src.replay.statsbomb_adapter import adapt_statsbomb_events

client = TestClient(app)

CHAOS_COMP_ID = 777
CHAOS_SEASON_ID = 777
CHAOS_MATCH_ID = 930001
HOME_TEAM_ID = 217
AWAY_TEAM_ID = 220


@pytest.fixture
def seed_chaos_match(monkeypatch: pytest.MonkeyPatch) -> Generator[int, None, None]:
    """Tạo 1 trận riêng cho kịch bản Chaos Replay (giải 777/777) và dọn sạch trước/sau test."""
    # Ép chạy chế độ sync trong test Chaos Replay để không phụ thuộc ASYNC_WORKER_ENABLED trong .env
    monkeypatch.setattr(settings, "async_worker_enabled", False)
    db = SessionLocal()

    def cleanup() -> None:
        db.execute(delete(MatchSnapshot).where(MatchSnapshot.match_id == CHAOS_MATCH_ID))
        db.execute(delete(MatchEvent).where(MatchEvent.match_id == CHAOS_MATCH_ID))
        db.execute(delete(Match).where(Match.match_id == CHAOS_MATCH_ID))
        db.execute(
            delete(LiveStanding).where(
                LiveStanding.competition_id == CHAOS_COMP_ID,
                LiveStanding.season_id == CHAOS_SEASON_ID,
            )
        )
        db.commit()

    try:
        cleanup()
        db.add(
            Match(
                match_id=CHAOS_MATCH_ID,
                competition_id=CHAOS_COMP_ID,
                season_id=CHAOS_SEASON_ID,
                home_team_id=HOME_TEAM_ID,
                home_team_name="Barcelona",
                away_team_id=AWAY_TEAM_ID,
                away_team_name="Real Madrid",
                status="SCHEDULED",
            )
        )
        db.commit()
        yield CHAOS_MATCH_ID
    finally:
        cleanup()
        db.close()


def _statsbomb_two_goal_match(match_id: int) -> list[dict]:
    """Trận đấu mẫu 2 bàn cho Barcelona và 1 bàn cho Real Madrid (trước VAR: 2-1)."""
    return [
        {
            "id": "sb-hs-1",
            "index": 1,
            "period": 1,
            "minute": 0,
            "second": 0,
            "type": {"id": 18, "name": "Half Start"},
            "team": {"id": HOME_TEAM_ID, "name": "Barcelona"},
        },
        {
            "id": "sb-pass-10",
            "index": 10,
            "period": 1,
            "minute": 12,
            "second": 10,
            "type": {"id": 30, "name": "Pass"},
            "team": {"id": HOME_TEAM_ID, "name": "Barcelona"},
            "player": {"id": 5203, "name": "Busquets"},
        },
        # Bàn 1 (Barcelona) — sẽ bị VAR_CANCEL hủy do việt vị
        {
            "id": "sb-goal-11",
            "index": 11,
            "period": 1,
            "minute": 12,
            "second": 12,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": HOME_TEAM_ID, "name": "Barcelona"},
            "player": {"id": 5503, "name": "Messi"},
            "shot": {"outcome": {"id": 97, "name": "Goal"}, "key_pass_id": "sb-pass-10"},
        },
        # Bàn 2 (Real Madrid) — hợp lệ
        {
            "id": "sb-goal-30",
            "index": 30,
            "period": 1,
            "minute": 40,
            "second": 0,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": AWAY_TEAM_ID, "name": "Real Madrid"},
            "player": {"id": 5207, "name": "Ronaldo"},
            "shot": {"outcome": {"id": 97, "name": "Goal"}},
        },
        # Bàn 3 (Barcelona) — hợp lệ, có VAR_UPDATE đổi người ghi bàn
        {
            "id": "sb-goal-70",
            "index": 70,
            "period": 2,
            "minute": 75,
            "second": 30,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": HOME_TEAM_ID, "name": "Barcelona"},
            "player": {"id": 5503, "name": "Messi"},
            "shot": {"outcome": {"id": 97, "name": "Goal"}},
        },
        {
            "id": "sb-he-90",
            "index": 90,
            "period": 2,
            "minute": 90,
            "second": 0,
            "type": {"id": 34, "name": "Half End"},
            "team": {"id": HOME_TEAM_ID, "name": "Barcelona"},
        },
    ]


def test_chaos_replay_converges_with_zero_duplicates_and_exact_standings(
    seed_chaos_match: int,
) -> None:
    """
    QA Gate Phase 4:
    - Trận gốc: Barcelona 2 - 1 Real Madrid
    - Fault Injection:
      1. VAR_CANCEL hủy bàn 1 của Barcelona -> kỳ vọng còn 1 - 1 (FINISHED)
      2. VAR_UPDATE đổi người ghi bàn 3 của Barcelona sang player_id=9999
      3. Duplicate burst (repeat_count=3)
      4. Out-of-order shuffle (seed=42)
    - Sau khi drain queue:
      + Không có event failed
      + Số dòng match_events == số event duy nhất (không có dòng trùng)
      + Tỷ số == 1-1 FINISHED
      + BXH cả 2 đội đều played=1, drawn=1, goals_for=1, goals_against=1, GD=0, points=1
    """
    base_events = adapt_statsbomb_events(seed_chaos_match, _statsbomb_two_goal_match(seed_chaos_match))
    goals = [e for e in base_events if e.event_type == EventType.GOAL]
    first_home_goal = goals[0]
    second_home_goal = goals[2]

    with_var = inject_var_cancel(base_events, target_event=first_home_goal, reason="offside")
    with_var = inject_var_update(
        with_var,
        target_event=second_home_goal,
        player_id=9999,
        payload_override={"reason": "deflection"},
    )
    unique_expected_count = len(with_var)

    chaos_stream = inject_duplicates(with_var, repeat_count=3)
    chaos_stream = shuffle_out_of_order(chaos_stream, seed=42)

    stats = replay_events_via_client(client, chaos_stream)

    assert stats.failed == 0
    assert stats.accepted == unique_expected_count
    assert stats.duplicates >= unique_expected_count * 2

    # Kiểm tra trong DB không có dòng trùng
    db = SessionLocal()
    try:
        event_count = db.scalar(
            select(func.count()).select_from(MatchEvent).where(MatchEvent.match_id == seed_chaos_match)
        )
        assert event_count == unique_expected_count
    finally:
        db.close()

    # Kiểm tra snapshot sau khi drain queue -> 1-1 FINISHED
    snap = client.get(f"/matches/{seed_chaos_match}/snapshot").json()
    assert snap["home_score"] == 1
    assert snap["away_score"] == 1
    assert snap["status"] == "FINISHED"

    # Kiểm tra BXH -> cả 2 đội đều 1 điểm, hiệu số 0
    standings = client.get(
        f"/standings?competition_id={CHAOS_COMP_ID}&season_id={CHAOS_SEASON_ID}"
    ).json()
    assert len(standings) == 2
    for row in standings:
        assert row["played"] == 1
        assert row["drawn"] == 1
        assert row["goals_for"] == 1
        assert row["goals_against"] == 1
        assert row["goals_difference"] == 0
        assert row["points"] == 1
