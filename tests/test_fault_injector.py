from src.domain.schemas import EventCreate, EventType
from src.replay.fault_injector import (
    inject_duplicates,
    inject_var_cancel,
    inject_var_update,
    shuffle_out_of_order,
)
from src.replay.statsbomb_adapter import adapt_statsbomb_events


def _sample_canonical_events() -> list[EventCreate]:
    raw = [
        {
            "id": "sb-half-start-1",
            "index": 1,
            "period": 1,
            "minute": 0,
            "second": 0,
            "type": {"id": 18, "name": "Half Start"},
            "team": {"id": 217, "name": "Barcelona"},
        },
        {
            "id": "sb-pass-10",
            "index": 10,
            "period": 1,
            "minute": 14,
            "second": 20,
            "type": {"id": 30, "name": "Pass"},
            "team": {"id": 217, "name": "Barcelona"},
            "player": {"id": 5203, "name": "Busquets"},
        },
        {
            "id": "sb-shot-11",
            "index": 11,
            "period": 1,
            "minute": 14,
            "second": 22,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": 217, "name": "Barcelona"},
            "player": {"id": 5503, "name": "Messi"},
            "shot": {"outcome": {"id": 97, "name": "Goal"}, "key_pass_id": "sb-pass-10"},
        },
        {
            "id": "sb-half-end-90",
            "index": 90,
            "period": 2,
            "minute": 90,
            "second": 0,
            "type": {"id": 34, "name": "Half End"},
            "team": {"id": 217, "name": "Barcelona"},
        },
    ]
    return adapt_statsbomb_events(3788741, raw)


def test_inject_var_cancel_targets_goal_and_marks_simulator_source() -> None:
    events = _sample_canonical_events()
    goal = next(e for e in events if e.event_type == EventType.GOAL)

    updated = inject_var_cancel(events, target_event=goal, reason="offside")

    assert len(updated) == len(events) + 1
    var_ev = updated[-1]
    assert var_ev.event_type == EventType.VAR_CANCEL
    assert var_ev.target_event_id == goal.event_id
    assert var_ev.sequence > goal.sequence
    assert var_ev.payload["source"] == "fault_injector"
    assert var_ev.payload["reason"] == "offside"


def test_inject_var_update_targets_event_and_marks_simulator_source() -> None:
    events = _sample_canonical_events()
    assist = next(e for e in events if e.event_type == EventType.ASSIST)

    updated = inject_var_update(
        events,
        target_event=assist,
        player_id=9999,
        payload_override={"reason": "deflection_fix"},
    )

    assert len(updated) == len(events) + 1
    var_ev = updated[-1]
    assert var_ev.event_type == EventType.VAR_UPDATE
    assert var_ev.target_event_id == assist.event_id
    assert var_ev.player_id == 9999
    assert var_ev.sequence > assist.sequence
    assert var_ev.payload["source"] == "fault_injector"
    assert var_ev.payload["reason"] == "deflection_fix"


def test_inject_duplicates_preserves_same_event_id_and_idempotency_key() -> None:
    events = _sample_canonical_events()

    duplicated = inject_duplicates(events, repeat_count=2)

    assert len(duplicated) == len(events) * 2
    assert {e.idempotency_key for e in duplicated} == {e.idempotency_key for e in events}
    assert {e.event_id for e in duplicated} == {e.event_id for e in events}


def test_shuffle_out_of_order_is_deterministic_with_seed() -> None:
    events = _sample_canonical_events()

    run1 = shuffle_out_of_order(events, seed=42)
    run2 = shuffle_out_of_order(events, seed=42)

    assert [e.idempotency_key for e in run1] == [e.idempotency_key for e in run2]
    assert len(run1) == len(events)
    assert {e.event_id for e in run1} == {e.event_id for e in events}
