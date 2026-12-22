from dataclasses import dataclass, field
from typing import Any, Sequence
from uuid import UUID

from src.domain.models import MatchEvent


@dataclass
class EffectiveEvent:
    """Bản sao trong RAM của 1 event sau khi đã áp VAR_UPDATE (không sửa DB)."""
    event_id: UUID
    sequence: int
    event_type: str
    team_id: int | None
    player_id: int | None
    target_event_id: UUID | None
    payload: dict[str, Any]


@dataclass
class MatchProjection:
    """Kết quả trạng thái trận đấu sau khi replay toàn bộ event hợp lệ."""
    home_score: int = 0
    away_score: int = 0
    status: str = "SCHEDULED"
    last_event_id: UUID | None = None
    active_events: list[EffectiveEvent] = field(default_factory=list)


def project_match(
    home_team_id: int,
    away_team_id: int,
    events: Sequence[MatchEvent],
) -> MatchProjection:
    if not events:
        return MatchProjection()

    # Bước 0: Luôn sort theo sequence tăng dần (KHÔNG dùng ingested_at)
    ordered = sorted(events, key=lambda e: e.sequence)

    # --- LƯỢT 1: Gom các lệnh VAR_CANCEL và VAR_UPDATE ---
    cancelled_ids: set[UUID] = set()
    updates_by_target: dict[UUID, list[MatchEvent]] = {}

    for event in ordered:
        if event.event_type == "VAR_CANCEL" and event.target_event_id is not None:
            cancelled_ids.add(event.target_event_id)
        elif event.event_type == "VAR_UPDATE" and event.target_event_id is not None:
            updates_by_target.setdefault(event.target_event_id, []).append(event)

    # Luật: Nếu GOAL bị hủy -> ASSIST gắn với GOAL đó cũng bị hủy theo
    for event in ordered:
        if event.event_type == "ASSIST" and event.target_event_id in cancelled_ids:
            cancelled_ids.add(event.event_id)

    # --- LƯỢT 2: Tính trạng thái trận đấu ---
    home_score = 0
    away_score = 0
    status = "SCHEDULED"
    active_events: list[EffectiveEvent] = []

    for event in ordered:
        if event.event_type in ("VAR_CANCEL", "VAR_UPDATE") or event.event_id in cancelled_ids:
            continue

        effective_event = EffectiveEvent(
            event_id=event.event_id,
            sequence=event.sequence,
            event_type=event.event_type,
            target_event_id=event.target_event_id,
            team_id=event.team_id,
            player_id=event.player_id,
            payload=dict(event.payload),
        )

        for var_update in updates_by_target.get(event.event_id, []):
            if var_update.team_id is not None:
                effective_event.team_id = var_update.team_id
            if var_update.player_id is not None:
                effective_event.player_id = var_update.player_id
            if var_update.payload is not None:
                effective_event.payload.update(var_update.payload)

        active_events.append(effective_event)

        if effective_event.event_type == "MATCH_START":
            status = "LIVE"
        elif effective_event.event_type == "MATCH_END":
            status = "FINISHED"
        elif effective_event.event_type == "GOAL":
            if effective_event.team_id == home_team_id:
                home_score += 1
            elif effective_event.team_id == away_team_id:
                away_score += 1


    return MatchProjection(
        home_score=home_score,
        away_score=away_score,
        status=status,
        last_event_id=ordered[-1].event_id,
        active_events=active_events,
    )