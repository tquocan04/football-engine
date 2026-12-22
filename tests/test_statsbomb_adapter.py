from src.domain.schemas import EventType
from src.replay.statsbomb_adapter import adapt_statsbomb_events

MATCH_ID = 3788741


def sample_statsbomb_raw_events() -> list[dict]:
    """Dữ liệu mẫu giữ đúng 100% cấu trúc JSON của StatsBomb Open Data."""
    return [
        # StatsBomb luôn có 2 event Half Start ở period 1 (1 cho mỗi đội) -> chỉ map thành 1 MATCH_START
        {
            "id": "sb-half-start-1a",
            "index": 1,
            "period": 1,
            "minute": 0,
            "second": 0,
            "possession": 1,
            "type": {"id": 18, "name": "Half Start"},
            "team": {"id": 217, "name": "Barcelona"},
        },
        {
            "id": "sb-half-start-1b",
            "index": 2,
            "period": 1,
            "minute": 0,
            "second": 0,
            "possession": 1,
            "type": {"id": 18, "name": "Half Start"},
            "team": {"id": 220, "name": "Real Madrid"},
        },
        # Một đường chuyền kiến tạo (key pass)
        {
            "id": "sb-pass-10",
            "index": 10,
            "period": 1,
            "minute": 14,
            "second": 20,
            "possession": 5,
            "type": {"id": 30, "name": "Pass"},
            "team": {"id": 217, "name": "Barcelona"},
            "player": {"id": 5203, "name": "Sergio Busquets"},
        },
        # Cú sút thành bàn (Shot + outcome Goal) có key_pass_id trỏ tới sb-pass-10
        {
            "id": "sb-shot-11",
            "index": 11,
            "period": 1,
            "minute": 14,
            "second": 22,
            "possession": 5,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": 217, "name": "Barcelona"},
            "player": {"id": 5503, "name": "Lionel Messi"},
            "shot": {
                "outcome": {"id": 97, "name": "Goal"},
                "key_pass_id": "sb-pass-10",
                "body_part": {"id": 38, "name": "Left Foot"},
            },
        },
        # Cú sút KHÔNG vào (Saved) -> phải bỏ qua, không sinh GOAL
        {
            "id": "sb-shot-15",
            "index": 15,
            "period": 1,
            "minute": 20,
            "second": 5,
            "possession": 8,
            "type": {"id": 16, "name": "Shot"},
            "team": {"id": 220, "name": "Real Madrid"},
            "player": {"id": 5207, "name": "Cristiano Ronaldo"},
            "shot": {
                "outcome": {"id": 100, "name": "Saved"},
            },
        },
        # Thẻ vàng từ Foul Committed
        {
            "id": "sb-foul-20",
            "index": 20,
            "period": 1,
            "minute": 32,
            "second": 45,
            "possession": 12,
            "type": {"id": 22, "name": "Foul Committed"},
            "team": {"id": 220, "name": "Real Madrid"},
            "player": {"id": 5201, "name": "Sergio Ramos"},
            "foul_committed": {
                "card": {"id": 7, "name": "Yellow Card"},
            },
        },
        # Thẻ đỏ từ Bad Behaviour
        {
            "id": "sb-bad-30",
            "index": 30,
            "period": 2,
            "minute": 78,
            "second": 10,
            "possession": 40,
            "type": {"id": 24, "name": "Bad Behaviour"},
            "team": {"id": 220, "name": "Real Madrid"},
            "player": {"id": 5201, "name": "Sergio Ramos"},
            "bad_behaviour": {
                "card": {"id": 5, "name": "Red Card"},
            },
        },
        # Half End hiệp 1 (không phải MATCH_END!)
        {
            "id": "sb-half-end-1",
            "index": 25,
            "period": 1,
            "minute": 45,
            "second": 0,
            "possession": 20,
            "type": {"id": 34, "name": "Half End"},
            "team": {"id": 217, "name": "Barcelona"},
        },
        # Half End cuối trận (period 2) -> sinh đúng 1 MATCH_END
        {
            "id": "sb-half-end-2a",
            "index": 90,
            "period": 2,
            "minute": 90,
            "second": 0,
            "possession": 60,
            "type": {"id": 34, "name": "Half End"},
            "team": {"id": 217, "name": "Barcelona"},
        },
        {
            "id": "sb-half-end-2b",
            "index": 91,
            "period": 2,
            "minute": 90,
            "second": 0,
            "possession": 60,
            "type": {"id": 34, "name": "Half End"},
            "team": {"id": 220, "name": "Real Madrid"},
        },
    ]


def test_adapt_statsbomb_maps_match_start_and_match_end_once() -> None:
    """StatsBomb có 2 Half Start / 2 Half End cho 2 đội -> chỉ sinh đúng 1 MATCH_START và 1 MATCH_END."""
    events = adapt_statsbomb_events(MATCH_ID, sample_statsbomb_raw_events())

    starts = [e for e in events if e.event_type == EventType.MATCH_START]
    ends = [e for e in events if e.event_type == EventType.MATCH_END]
    assert len(starts) == 1
    assert len(ends) == 1
    assert starts[0].sequence < ends[0].sequence


def test_adapt_statsbomb_maps_goal_and_linked_assist() -> None:
    """Shot outcome Goal -> GOAL; nếu có key_pass_id -> sinh thêm ASSIST trỏ target_event_id về đúng GOAL."""
    events = adapt_statsbomb_events(MATCH_ID, sample_statsbomb_raw_events())

    goals = [e for e in events if e.event_type == EventType.GOAL]
    assists = [e for e in events if e.event_type == EventType.ASSIST]

    assert len(goals) == 1  # Cú sút Saved bị bỏ qua
    goal = goals[0]
    assert goal.team_id == 217
    assert goal.player_id == 5503
    assert goal.match_minute == 14
    assert goal.second == 22
    assert goal.payload["source"] == "statsbomb"
    assert goal.payload["possession"] == 5

    assert len(assists) == 1
    assist = assists[0]
    assert assist.target_event_id == goal.event_id
    assert assist.player_id == 5203
    assert assist.sequence > goal.sequence
    assert assist.payload["source"] == "statsbomb"


def test_adapt_statsbomb_maps_cards_from_foul_and_bad_behaviour() -> None:
    """Map đúng cả Foul Committed (Yellow Card) và Bad Behaviour (Red Card)."""
    events = adapt_statsbomb_events(MATCH_ID, sample_statsbomb_raw_events())

    cards = [e for e in events if e.event_type == EventType.CARD]
    assert len(cards) == 2
    assert cards[0].payload["card_type"] == "YELLOW"
    assert cards[0].player_id == 5201
    assert cards[1].payload["card_type"] == "RED"
    assert cards[1].player_id == 5201


def test_adapt_statsbomb_is_deterministic_for_event_id_and_idempotency_key() -> None:
    """Chạy adapter 2 lần trên cùng 1 JSON -> phải sinh ra event_id và idempotency_key giống hệt nhau."""
    raw = sample_statsbomb_raw_events()
    run1 = adapt_statsbomb_events(MATCH_ID, raw)
    run2 = adapt_statsbomb_events(MATCH_ID, raw)

    assert [(e.event_id, e.idempotency_key) for e in run1] == [
        (e.event_id, e.idempotency_key) for e in run2
    ]
