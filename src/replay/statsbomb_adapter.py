import uuid
from typing import Any

from src.domain.schemas import EventCreate, EventType

CARD_NAME_MAP: dict[str, str] = {
    "Yellow Card": "YELLOW",
    "Second Yellow": "SECOND_YELLOW",
    "Red Card": "RED",
}


def _deterministic_uuid(key: str) -> uuid.UUID:
    """Sinh UUID cố định từ 1 chuỗi -> chạy lại 10 lần trên cùng 1 JSON vẫn ra đúng 1 event_id."""
    return uuid.uuid5(uuid.NAMESPACE_URL, key)


def adapt_statsbomb_events(match_id: int, raw_events: list[dict[str, Any]]) -> list[EventCreate]:
    """Chuyển đổi danh sách JSON thô của StatsBomb Open Data sang list[EventCreate]."""
    # Sắp xếp theo index gốc của StatsBomb
    ordered = sorted(raw_events, key=lambda e: e.get("index", 0))

    # Lập từ điển tra nhanh Pass theo id (để tìm người kiến tạo từ shot.key_pass_id)
    events_by_raw_id: dict[str, dict[str, Any]] = {
        e["id"]: e for e in ordered if "id" in e
    }

    # Tìm index của Half End cuối cùng trong trận (vì hiệp 1 cũng có Half End)
    half_end_indices = [
        e.get("index", 0)
        for e in ordered
        if e.get("type", {}).get("name") == "Half End"
    ]
    last_half_end_index = max(half_end_indices) if half_end_indices else None

    canonical: list[EventCreate] = []
    has_match_start = False
    has_match_end = False

    for raw in ordered:
        raw_id = str(raw["id"])
        raw_type = raw.get("type", {}).get("name", "")
        period = int(raw.get("period", 1))
        minute = int(raw.get("minute", 0))
        second = min(int(raw.get("second", 0)), 59)  # Chặn phòng trường hợp dữ liệu ghi 60
        seq = int(raw.get("index", 0)) * 10  # Nhân 10 để chừa khe (seq + 1) cho ASSIST đi kèm GOAL
        team_id = raw.get("team", {}).get("id")
        player_id = raw.get("player", {}).get("id")
        base_payload = {
            "source": "statsbomb",
            "statsbomb_id": raw_id,
            "possession": raw.get("possession"),
        }

        # 1. MATCH_START: chỉ lấy Half Start đầu tiên ở period 1
        if raw_type == "Half Start" and period == 1 and not has_match_start:
            has_match_start = True
            key = f"sb-{match_id}-{raw_id}-start"
            canonical.append(
                EventCreate(
                    event_id=_deterministic_uuid(key),
                    match_id=match_id,
                    idempotency_key=key,
                    sequence=seq,
                    period=period,
                    match_minute=minute,
                    second=second,
                    event_type=EventType.MATCH_START,
                    payload=base_payload,
                )
            )
            continue

        # 2. MATCH_END: chỉ lấy Half End cuối cùng của trận (1 lần duy nhất)
        if raw_type == "Half End" and raw.get("index") == last_half_end_index and not has_match_end:
            has_match_end = True
            key = f"sb-{match_id}-{raw_id}-end"
            canonical.append(
                EventCreate(
                    event_id=_deterministic_uuid(key),
                    match_id=match_id,
                    idempotency_key=key,
                    sequence=seq,
                    period=period,
                    match_minute=minute,
                    second=second,
                    event_type=EventType.MATCH_END,
                    payload=base_payload,
                )
            )
            continue


        # 3. GOAL & ASSIST
        if raw_type == "Shot" and raw.get("shot", {}).get("outcome", {}).get("name") == "Goal":
            key = f"sb-{match_id}-{raw_id}-goal"
            goal_event_id = _deterministic_uuid(key)
            canonical.append(
                EventCreate(
                    event_id=goal_event_id,
                    match_id=match_id,
                    idempotency_key=key,
                    sequence=seq,
                    period=period,
                    match_minute=minute,
                    second=second,
                    event_type=EventType.GOAL,
                    team_id=team_id,
                    player_id=player_id,
                    payload=base_payload,
                )
            )

            key_pass_id = raw.get("shot", {}).get("key_pass_id", None)
            if key_pass_id and key_pass_id in events_by_raw_id:
                pass_ev = events_by_raw_id[key_pass_id]
                assist_player_id = pass_ev.get("player", {}).get("id")
                if assist_player_id is not None:
                    assist_key = f"sb-{match_id}-{raw_id}-assist"
                    assist_event_id=_deterministic_uuid(assist_key)
                    canonical.append(
                        EventCreate(
                            event_id=assist_event_id,
                            match_id=match_id,
                            idempotency_key=assist_key,
                            sequence=seq + 1,
                            period=period,
                            match_minute=minute,
                            second=second,
                            event_type=EventType.ASSIST,
                            player_id=assist_player_id,
                            target_event_id=goal_event_id,
                            team_id=team_id,
                            payload=dict(base_payload),
                        )
                    )
            continue
                    

        # 4. CARD
        card_name: str | None = None
        if raw_type == "Foul Committed":
            card_name = raw.get("foul_committed", {}).get("card", {}).get("name")
        elif raw_type == "Bad Behaviour":
            card_name = raw.get("bad_behaviour", {}).get("card", {}).get("name")

        if card_name in CARD_NAME_MAP:
            card_payload = {**base_payload, "card_type": CARD_NAME_MAP[card_name]}
            card_key = f"sb-{match_id}-{raw_id}-card"
            canonical.append(
                EventCreate(
                    event_id=_deterministic_uuid(card_key),
                    match_id=match_id,
                    idempotency_key=card_key,
                    sequence=seq,
                    period=period,
                    match_minute=minute,
                    second=second,
                    event_type=EventType.CARD,
                    player_id=player_id,
                    team_id=team_id,
                    payload=card_payload,
                )
            )


    return canonical