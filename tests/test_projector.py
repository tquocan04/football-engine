from uuid import uuid4

from src.domain.models import MatchEvent
from src.engine.projector import project_match

HOME_TEAM_ID = 217
AWAY_TEAM_ID = 220


def make_event(
    *,
    sequence: int,
    event_type: str,
    team_id: int | None = None,
    player_id: int | None = None,
    target_event_id=None,
    payload: dict | None = None,
    event_id=None,
) -> MatchEvent:
    """Helper tạo nhanh MatchEvent trong RAM (không đụng PostgreSQL)."""
    return MatchEvent(
        event_id=event_id or uuid4(),
        match_id=1001,
        idempotency_key=f"test-seq-{sequence}-{uuid4().hex[:6]}",
        sequence=sequence,
        period=1,
        match_minute=sequence,
        second=0,
        event_type=event_type,
        team_id=team_id,
        player_id=player_id,
        target_event_id=target_event_id,
        payload={} if payload is None else dict(payload),
    )


def test_empty_events_returns_scheduled_zero_score() -> None:
    """Trận chưa có event nào -> SCHEDULED, 0-0, không có last_event_id."""
    result = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [])

    assert result.home_score == 0
    assert result.away_score == 0
    assert result.status == "SCHEDULED"
    assert result.last_event_id is None
    assert result.active_events == []


def test_normal_match_flow_start_goals_end() -> None:
    """Luồng bình thường không VAR: 2 bàn chủ nhà, 1 bàn khách -> 2-1 FINISHED."""
    e1 = make_event(sequence=1, event_type="MATCH_START")
    e2 = make_event(sequence=2, event_type="GOAL", team_id=HOME_TEAM_ID, player_id=10)
    e3 = make_event(sequence=3, event_type="GOAL", team_id=AWAY_TEAM_ID, player_id=7)
    e4 = make_event(sequence=4, event_type="GOAL", team_id=HOME_TEAM_ID, player_id=9)
    e5 = make_event(sequence=5, event_type="MATCH_END")

    result = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [e1, e2, e3, e4, e5])

    assert result.home_score == 2
    assert result.away_score == 1
    assert result.status == "FINISHED"
    assert result.last_event_id == e5.event_id
    assert len(result.active_events) == 5


def test_var_cancel_goal_reverts_score_and_cancels_linked_assist() -> None:
    """VAR_CANCEL hủy GOAL -> tỷ số quay về 0-0 VÀ ASSIST gắn với GOAL đó cũng bị hủy theo."""
    start = make_event(sequence=1, event_type="MATCH_START")
    goal = make_event(sequence=2, event_type="GOAL", team_id=HOME_TEAM_ID, player_id=10)
    assist = make_event(
        sequence=3,
        event_type="ASSIST",
        team_id=HOME_TEAM_ID,
        player_id=8,
        target_event_id=goal.event_id,
    )
    var_cancel = make_event(
        sequence=4,
        event_type="VAR_CANCEL",
        target_event_id=goal.event_id,
        payload={"reason": "offside"},
    )

    result = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [start, goal, assist, var_cancel])

    assert result.home_score == 0
    assert result.away_score == 0
    assert result.status == "LIVE"
    # last_event_id vẫn ghi nhận event cuối cùng theo sequence (kể cả VAR_CANCEL)
    assert result.last_event_id == var_cancel.event_id

    active_ids = {e.event_id for e in result.active_events}
    assert start.event_id in active_ids
    assert goal.event_id not in active_ids
    assert assist.event_id not in active_ids  # ASSIST phải bị hủy dây chuyền theo GOAL
    assert var_cancel.event_id not in active_ids


def test_var_update_changes_scorer_and_payload_without_mutating_original() -> None:
    """VAR_UPDATE đổi người ghi bàn & merge payload trên bản sao RAM, KHÔNG sửa object gốc."""
    start = make_event(sequence=1, event_type="MATCH_START")
    goal = make_event(
        sequence=2,
        event_type="GOAL",
        team_id=HOME_TEAM_ID,
        player_id=10,
        payload={"body_part": "right_foot"},
    )
    var_update = make_event(
        sequence=3,
        event_type="VAR_UPDATE",
        target_event_id=goal.event_id,
        player_id=9,
        payload={"reason": "deflection"},
    )

    result = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [start, goal, var_update])

    assert result.home_score == 1
    assert result.away_score == 0

    active_goals = [e for e in result.active_events if e.event_type == "GOAL"]
    assert len(active_goals) == 1
    assert active_goals[0].player_id == 9
    assert active_goals[0].payload == {"body_part": "right_foot", "reason": "deflection"}

    # Kiểm tra tính bất biến (Immutability): object goal gốc KHÔNG bị thay đổi
    assert goal.player_id == 10
    assert goal.payload == {"body_part": "right_foot"}


def test_var_update_can_switch_goal_team() -> None:
    """VAR_UPDATE đổi team_id của GOAL -> tỷ số phải chuyển sang đúng đội mới."""
    start = make_event(sequence=1, event_type="MATCH_START")
    goal = make_event(sequence=2, event_type="GOAL", team_id=HOME_TEAM_ID, player_id=10)
    var_update = make_event(
        sequence=3,
        event_type="VAR_UPDATE",
        target_event_id=goal.event_id,
        team_id=AWAY_TEAM_ID,
    )

    result = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [start, goal, var_update])

    assert result.home_score == 0
    assert result.away_score == 1


def test_out_of_order_delivery_converges_to_same_state() -> None:
    """Invariant: Truyền cùng tập event nhưng bị xáo trộn thứ tự -> kết quả phải hội tụ giống hệt 100%."""
    e1 = make_event(sequence=1, event_type="MATCH_START")
    e2 = make_event(sequence=2, event_type="GOAL", team_id=HOME_TEAM_ID, player_id=10)
    e3 = make_event(sequence=3, event_type="VAR_CANCEL", target_event_id=e2.event_id)
    e4 = make_event(sequence=4, event_type="GOAL", team_id=AWAY_TEAM_ID, player_id=7)
    e5 = make_event(sequence=5, event_type="MATCH_END")

    in_order = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [e1, e2, e3, e4, e5])
    shuffled = project_match(HOME_TEAM_ID, AWAY_TEAM_ID, [e5, e3, e1, e4, e2])

    assert shuffled.home_score == in_order.home_score == 0
    assert shuffled.away_score == in_order.away_score == 1
    assert shuffled.status == in_order.status == "FINISHED"
    assert shuffled.last_event_id == in_order.last_event_id == e5.event_id
    assert [e.event_id for e in shuffled.active_events] == [e.event_id for e in in_order.active_events]
