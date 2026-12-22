import random
import uuid
from typing import Any

from src.domain.schemas import EventCreate, EventType


def _deterministic_uuid(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, key)


def inject_var_cancel(
    events: list[EventCreate],
    *,
    target_event: EventCreate,
    reason: str = "offside",
    delay_sequence: int = 5,
    delay_minutes: int = 2,
) -> list[EventCreate]:
    """Thêm 1 event VAR_CANCEL trỏ tới target_event (không sửa list gốc)."""
    key = f"fi-{target_event.match_id}-cancel-{target_event.event_id}"
    var_event = EventCreate(
        event_id=_deterministic_uuid(key),
        match_id=target_event.match_id,
        idempotency_key=key,
        sequence=target_event.sequence + delay_sequence,
        period=target_event.period,
        match_minute=min(target_event.match_minute + delay_minutes, 150),
        second=target_event.second,
        event_type=EventType.VAR_CANCEL,
        target_event_id=target_event.event_id,
        payload={
            "source": "fault_injector",
            "reason": reason,
        },
    )
    return [*events, var_event]


def inject_var_update(
    events: list[EventCreate],
    *,
    target_event: EventCreate,
    player_id: int | None = None,
    team_id: int | None = None,
    payload_override: dict[str, Any] | None = None,
    delay_sequence: int = 5,
    delay_minutes: int = 2,
) -> list[EventCreate]:
    """Thêm 1 event VAR_UPDATE trỏ tới target_event (không sửa list gốc)."""
    key = f"fi-{target_event.match_id}-update-{target_event.event_id}"
    payload = {"source": "fault_injector", **(payload_override or {})}
    var_event = EventCreate(
        event_id=_deterministic_uuid(key),
        match_id=target_event.match_id,
        idempotency_key=key,
        sequence=target_event.sequence + delay_sequence,
        period=target_event.period,
        match_minute=min(target_event.match_minute + delay_minutes, 150),
        second=target_event.second,
        event_type=EventType.VAR_UPDATE,
        target_event_id=target_event.event_id,
        team_id=team_id,
        player_id=player_id,
        payload=payload,
    )
    return [*events, var_event]


def inject_duplicates(
    events: list[EventCreate],
    *,
    repeat_count: int = 2,
) -> list[EventCreate]:
    """Nhân bản mỗi event repeat_count lần (giữ nguyên event_id & idempotency_key)."""
    # - dùng vòng lặp lồng nhau :
    #     result = []
    #     for ev in events:
    #         for _ in range(repeat_count):
    #             result.append(ev)
    #     return result
    if repeat_count < 1:
        raise ValueError("repeat_count must be >= 1")
    
    # list comprehension (tương tự lặp lồng nhau)
    return [
        ev
        for ev in events
        for _ in range(repeat_count)
    ]


def shuffle_out_of_order(
    events: list[EventCreate],
    *,
    seed: int = 42,
) -> list[EventCreate]:
    """Xáo trộn thứ tự event theo seed cố định để tái lập được kịch bản out-of-order."""
    shuffled = list(events)  # Copy sang list mới, không sửa list gốc
    rng = random.Random(seed)
    rng.shuffle(shuffled)
    return shuffled