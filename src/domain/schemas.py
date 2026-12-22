from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventType(StrEnum):
    MATCH_START = "MATCH_START"
    GOAL = "GOAL"
    ASSIST = "ASSIST"
    CARD = "CARD"
    MATCH_END = "MATCH_END"
    VAR_CANCEL = "VAR_CANCEL"
    VAR_UPDATE = "VAR_UPDATE"

VALID_CARD_TYPES = ("YELLOW", "RED", "SECOND_YELLOW")


class EventCreate(BaseModel):
    event_id: UUID | None = None
    match_id: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=100)
    sequence: int = Field(ge=0)
    period: int = Field(ge=1, le=5)
    match_minute: int = Field(ge=0, le=150)
    second: int = Field(ge=0, le=59)
    event_type: EventType
    team_id: int | None = Field(default=None, gt=0)
    player_id: int | None = Field(default=None, gt=0)
    target_event_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_business_rules(self) -> "EventCreate":
        if self.event_type in (EventType.VAR_CANCEL, EventType.VAR_UPDATE, EventType.ASSIST):
            if self.target_event_id is None:
                raise ValueError(f"{self.event_type} requires target_event_id")

        if self.event_id is not None and self.target_event_id == self.event_id:
            raise ValueError("target_event_id cannot equal event_id")

        if self.event_type == EventType.GOAL:
            if self.team_id is None or self.player_id is None:
                raise ValueError("Goal requires team_id and player_id")

        if self.event_type == EventType.CARD:
            if self.team_id is None or self.player_id is None:
                raise ValueError("Card requires team_id and player_id")
            if self.payload.get("card_type") not in VALID_CARD_TYPES:
                raise ValueError(f"CARD requires payload.card_type in {VALID_CARD_TYPES}")

        return self


class EventIngestResponse(BaseModel):
    event_id: UUID
    match_id: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=100)
    status: Literal["accepted", "duplicate"]
    ingested_at: datetime
    model_config = ConfigDict(from_attributes=True)


class MatchSnapshotResponse(BaseModel):
    match_id: int = Field(gt=0)
    home_score: int = Field(ge=0)
    away_score: int = Field(ge=0)
    status: Literal["SCHEDULED", "LIVE", "FINISHED"]
    version: int = Field(ge=0)
    last_event_id: UUID | None
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


class StandingRowResponse(BaseModel):
    competition_id: int = Field(gt=0)
    season_id: int = Field(gt=0)
    team_id: int = Field(gt=0)
    team_name: str =  Field(min_length=1, max_length=100)
    played: int = Field(ge=0)
    won: int = Field(ge=0)
    drawn: int = Field(ge=0)
    lost: int = Field(ge=0)
    goals_for: int = Field(ge=0)
    goals_against: int = Field(ge=0)
    goals_difference: int
    points: int = Field(ge=0)
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)