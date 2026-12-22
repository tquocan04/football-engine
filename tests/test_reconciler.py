from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.core.database import SessionLocal
from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot
from src.engine.reconciler import reconcile_match

TEST_COMP_ID = 999
TEST_SEASON_ID = 999
MATCH_1_ID = 910001
MATCH_2_ID = 910002
TEAM_A = 9001
TEAM_B = 9002
TEAM_C = 9003


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Mở DB session riêng cho test và dọn sạch dữ liệu giải đấu test (999/999) trước & sau test."""
    db = SessionLocal()

    def cleanup() -> None:
        db.execute(delete(MatchSnapshot).where(MatchSnapshot.match_id.in_([MATCH_1_ID, MATCH_2_ID])))
        db.execute(delete(MatchEvent).where(MatchEvent.match_id.in_([MATCH_1_ID, MATCH_2_ID])))
        db.execute(delete(Match).where(Match.match_id.in_([MATCH_1_ID, MATCH_2_ID])))
        db.execute(
            delete(LiveStanding).where(
                LiveStanding.competition_id == TEST_COMP_ID,
                LiveStanding.season_id == TEST_SEASON_ID,
            )
        )
        db.commit()

    try:
        cleanup()
        yield db
    finally:
        db.rollback()
        cleanup()
        db.close()


def seed_match(db: Session, match_id: int, home_id: int, home_name: str, away_id: int, away_name: str) -> Match:
    match = Match(
        match_id=match_id,
        competition_id=TEST_COMP_ID,
        season_id=TEST_SEASON_ID,
        home_team_id=home_id,
        home_team_name=home_name,
        away_team_id=away_id,
        away_team_name=away_name,
        status="SCHEDULED",
    )
    db.add(match)
    db.commit()
    return match


def add_event(
    db: Session,
    *,
    match_id: int,
    sequence: int,
    event_type: str,
    team_id: int | None = None,
    player_id: int | None = None,
    target_event_id=None,
) -> MatchEvent:
    ev = MatchEvent(
        event_id=uuid4(),
        match_id=match_id,
        idempotency_key=f"reconcile-{match_id}-{sequence}-{uuid4().hex[:6]}",
        sequence=sequence,
        period=1,
        match_minute=sequence,
        second=0,
        event_type=event_type,
        team_id=team_id,
        player_id=player_id,
        target_event_id=target_event_id,
        payload={},
    )
    db.add(ev)
    db.commit()
    return ev


def get_standing(db: Session, team_id: int) -> LiveStanding | None:
    return db.scalar(
        select(LiveStanding).where(
            LiveStanding.competition_id == TEST_COMP_ID,
            LiveStanding.season_id == TEST_SEASON_ID,
            LiveStanding.team_id == team_id,
        )
    )


def test_reconcile_goal_then_var_cancel_reverts_snapshot_and_standings(db_session: Session) -> None:
    """
    Kịch bản cốt lõi Phase 3:
    1. Đội A ghi bàn (1-0) -> snapshot 1-0 (v1), BXH: A = 3 điểm (+1), B = 0 điểm (-1).
    2. VAR_CANCEL hủy bàn -> snapshot 0-0 (v2), BXH: A = 1 điểm (0), B = 1 điểm (0).
    """
    seed_match(db_session, MATCH_1_ID, TEAM_A, "Team A", TEAM_B, "Team B")
    add_event(db_session, match_id=MATCH_1_ID, sequence=1, event_type="MATCH_START")
    goal = add_event(
        db_session,
        match_id=MATCH_1_ID,
        sequence=2,
        event_type="GOAL",
        team_id=TEAM_A,
        player_id=10,
    )

    # Lần 1: Sau khi ghi bàn 1-0
    snap1 = reconcile_match(db_session, MATCH_1_ID)
    assert snap1.home_score == 1
    assert snap1.away_score == 0
    assert snap1.status == "LIVE"
    assert snap1.version == 1

    st_a = get_standing(db_session, TEAM_A)
    st_b = get_standing(db_session, TEAM_B)
    assert st_a is not None and st_b is not None
    assert (st_a.played, st_a.won, st_a.drawn, st_a.lost, st_a.goals_for, st_a.goals_against, st_a.goals_difference, st_a.points) == (1, 1, 0, 0, 1, 0, 1, 3)
    assert (st_b.played, st_b.won, st_b.drawn, st_b.lost, st_b.goals_for, st_b.goals_against, st_b.goals_difference, st_b.points) == (1, 0, 0, 1, 0, 1, -1, 0)

    # Lần 2: VAR hủy bàn thắng -> quay về 0-0 hòa
    add_event(
        db_session,
        match_id=MATCH_1_ID,
        sequence=3,
        event_type="VAR_CANCEL",
        target_event_id=goal.event_id,
    )
    snap2 = reconcile_match(db_session, MATCH_1_ID)
    assert snap2.home_score == 0
    assert snap2.away_score == 0
    assert snap2.status == "LIVE"
    assert snap2.version == 2

    st_a = get_standing(db_session, TEAM_A)
    st_b = get_standing(db_session, TEAM_B)
    assert st_a is not None and st_b is not None
    assert (st_a.played, st_a.won, st_a.drawn, st_a.lost, st_a.goals_for, st_a.goals_against, st_a.goals_difference, st_a.points) == (1, 0, 1, 0, 0, 0, 0, 1)
    assert (st_b.played, st_b.won, st_b.drawn, st_b.lost, st_b.goals_for, st_b.goals_against, st_b.goals_difference, st_b.points) == (1, 0, 1, 0, 0, 0, 0, 1)


def test_reconcile_scheduled_match_not_counted_in_standings(db_session: Session) -> None:
    """Trận chưa bắt đầu (SCHEDULED) không được tính số trận đã đá hay điểm trên BXH."""
    seed_match(db_session, MATCH_1_ID, TEAM_A, "Team A", TEAM_B, "Team B")

    snap = reconcile_match(db_session, MATCH_1_ID)
    assert snap.status == "SCHEDULED"
    assert snap.home_score == 0
    assert snap.away_score == 0

    st_a = get_standing(db_session, TEAM_A)
    assert st_a is not None
    assert (st_a.played, st_a.points) == (0, 0)


def test_reconcile_idempotent_across_multiple_runs(db_session: Session) -> None:
    """Chạy reconcile_match nhiều lần trên cùng 1 tập event KHÔNG được cộng dồn sai điểm/bàn thắng."""
    seed_match(db_session, MATCH_1_ID, TEAM_A, "Team A", TEAM_B, "Team B")
    add_event(db_session, match_id=MATCH_1_ID, sequence=1, event_type="MATCH_START")
    add_event(db_session, match_id=MATCH_1_ID, sequence=2, event_type="GOAL", team_id=TEAM_A, player_id=10)

    reconcile_match(db_session, MATCH_1_ID)
    reconcile_match(db_session, MATCH_1_ID)

    st_a = get_standing(db_session, TEAM_A)
    assert st_a is not None
    assert (st_a.played, st_a.won, st_a.goals_for, st_a.points) == (1, 1, 1, 3)


def test_reconcile_two_matches_same_team_accumulates_correctly(db_session: Session) -> None:
    """Đội A đá 2 trận (thắng B 2-0, hòa C 1-1) -> BXH Đội A phải là played=2, W=1, D=1, GF=3, GA=1, GD=2, pts=4."""
    seed_match(db_session, MATCH_1_ID, TEAM_A, "Team A", TEAM_B, "Team B")
    add_event(db_session, match_id=MATCH_1_ID, sequence=1, event_type="MATCH_START")
    add_event(db_session, match_id=MATCH_1_ID, sequence=2, event_type="GOAL", team_id=TEAM_A, player_id=10)
    add_event(db_session, match_id=MATCH_1_ID, sequence=3, event_type="GOAL", team_id=TEAM_A, player_id=9)
    add_event(db_session, match_id=MATCH_1_ID, sequence=4, event_type="MATCH_END")
    reconcile_match(db_session, MATCH_1_ID)

    seed_match(db_session, MATCH_2_ID, TEAM_C, "Team C", TEAM_A, "Team A")
    add_event(db_session, match_id=MATCH_2_ID, sequence=1, event_type="MATCH_START")
    add_event(db_session, match_id=MATCH_2_ID, sequence=2, event_type="GOAL", team_id=TEAM_C, player_id=11)
    add_event(db_session, match_id=MATCH_2_ID, sequence=3, event_type="GOAL", team_id=TEAM_A, player_id=10)
    reconcile_match(db_session, MATCH_2_ID)

    st_a = get_standing(db_session, TEAM_A)
    assert st_a is not None
    assert (st_a.played, st_a.won, st_a.drawn, st_a.lost, st_a.goals_for, st_a.goals_against, st_a.goals_difference, st_a.points) == (2, 1, 1, 0, 3, 1, 2, 4)
