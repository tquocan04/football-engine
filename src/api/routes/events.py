import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.core.config import settings
from src.core.redis_client import enqueue_match_reconcile, publish_snapshot
from src.domain.models import MatchEvent
from src.domain.schemas import EventCreate, EventIngestResponse
from src.engine.reconciler import reconcile_match

router = APIRouter(prefix="/events", tags=["events"])

@router.post("", response_model=EventIngestResponse)
def ingest_event(
    payload: EventCreate,
    response: Response,
    db: Session = Depends(get_db),
) -> EventIngestResponse:
    
    event_id = payload.event_id or uuid.uuid4()

    stmt = (
        pg_insert(MatchEvent)
        .values(
            event_id=event_id,
            match_id=payload.match_id,
            idempotency_key=payload.idempotency_key,
            sequence=payload.sequence,
            period=payload.period,
            match_minute=payload.match_minute,
            second=payload.second,
            event_type=payload.event_type.value,
            team_id=payload.team_id,
            player_id=payload.player_id,
            target_event_id=payload.target_event_id,
            payload=payload.payload,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(MatchEvent)
    )

    try:
        inserted = db.scalar(stmt)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid match_id, target_event_id, or duplicate event_id",
        )

    if inserted is not None:
        response.status_code = status.HTTP_201_CREATED
        result = EventIngestResponse(
            event_id=inserted.event_id,
            match_id=inserted.match_id,
            idempotency_key=inserted.idempotency_key,
            status="accepted",
            ingested_at=inserted.ingested_at,
        )
        if settings.async_worker_enabled:
            enqueue_match_reconcile(inserted.match_id)
        else:
            snapshot = reconcile_match(db, inserted.match_id)
            try:
                publish_snapshot(snapshot)
            except Exception:
                pass  # Không để lỗi Redis làm hỏng giao dịch DB chính
        return result

    else:
        existing = db.scalar(
            select(MatchEvent)
                .where(MatchEvent.idempotency_key == payload.idempotency_key)
        )

        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Event not found after conflict",
            )
        
        response.status_code = status.HTTP_200_OK
        return EventIngestResponse(
            event_id=existing.event_id,
            match_id=existing.match_id,
            idempotency_key=existing.idempotency_key,
            status="duplicate",
            ingested_at=existing.ingested_at,
        )
