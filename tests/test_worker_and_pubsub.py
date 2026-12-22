from collections.abc import Generator
import json
from uuid import uuid4

import pytest
from sqlalchemy import delete

from src.core.database import SessionLocal
from src.core.redis_client import (
    RECONCILE_QUEUE_KEY,
    enqueue_match_reconcile,
    get_redis_client,
    snapshot_channel,
)
from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot
from src.worker.main import process_one_job

WORKER_COMP_ID = 666
WORKER_SEASON_ID = 666
WORKER_MATCH_ID = 940001
HOME_TEAM_ID = 6001
AWAY_TEAM_ID = 6002


@pytest.fixture
def seed_worker_match() -> Generator[int, None, None]:
    """Seed 1 trận riêng cho test Worker + Redis Pub/Sub và dọn sạch DB + Redis Queue trước/sau test."""
    db = SessionLocal()
    r = get_redis_client()

    def cleanup() -> None:
        r.delete(RECONCILE_QUEUE_KEY)
        db.execute(delete(MatchSnapshot).where(MatchSnapshot.match_id == WORKER_MATCH_ID))
        db.execute(delete(MatchEvent).where(MatchEvent.match_id == WORKER_MATCH_ID))
        db.execute(delete(Match).where(Match.match_id == WORKER_MATCH_ID))
        db.execute(
            delete(LiveStanding).where(
                LiveStanding.competition_id == WORKER_COMP_ID,
                LiveStanding.season_id == WORKER_SEASON_ID,
            )
        )
        db.commit()

    try:
        cleanup()
        db.add(
            Match(
                match_id=WORKER_MATCH_ID,
                competition_id=WORKER_COMP_ID,
                season_id=WORKER_SEASON_ID,
                home_team_id=HOME_TEAM_ID,
                home_team_name="Liverpool",
                away_team_id=AWAY_TEAM_ID,
                away_team_name="Man City",
                status="SCHEDULED",
            )
        )
        db.add(
            MatchEvent(
                event_id=uuid4(),
                match_id=WORKER_MATCH_ID,
                idempotency_key="worker-test-start",
                sequence=1,
                period=1,
                match_minute=0,
                second=0,
                event_type="MATCH_START",
                payload={},
            )
        )
        db.add(
            MatchEvent(
                event_id=uuid4(),
                match_id=WORKER_MATCH_ID,
                idempotency_key="worker-test-goal",
                sequence=2,
                period=1,
                match_minute=18,
                second=45,
                event_type="GOAL",
                team_id=HOME_TEAM_ID,
                player_id=11,
                payload={},
            )
        )
        db.commit()
        yield WORKER_MATCH_ID
    finally:
        cleanup()
        r.close()
        db.close()


def test_worker_consumes_queue_reconciles_and_publishes_to_pubsub(seed_worker_match: int) -> None:
    """
    Luồng Async Worker đầy đủ:
    1. Subscribe kênh Redis Pub/Sub `match:{id}:updates` trước.
    2. Đẩy match_id vào Redis Queue (`enqueue_match_reconcile`).
    3. Worker chạy `process_one_job(...)` -> đọc BLPOP -> gọi `reconcile_match` -> PUBLISH snapshot.
    4. Subscriber nhận được đúng JSON snapshot `1-0 LIVE`!
    """
    r = get_redis_client()
    pubsub = r.pubsub()
    pubsub.subscribe(snapshot_channel(seed_worker_match))
    # Đọc bỏ gói tin xác nhận 'subscribe' đầu tiên của Redis
    pubsub.get_message(timeout=1.0)

    try:
        enqueue_match_reconcile(seed_worker_match)
        processed = process_one_job(r, timeout=2)
        assert processed is True

        msg = pubsub.get_message(ignore_subscribe_messages=True, timeout=2.0)
        assert msg is not None
        assert msg["type"] == "message"

        data = json.loads(msg["data"])
        assert data["match_id"] == seed_worker_match
        assert data["home_score"] == 1
        assert data["away_score"] == 0
        assert data["status"] == "LIVE"
        assert data["version"] == 1
    finally:
        pubsub.close()
        r.close()


def test_worker_returns_false_when_queue_is_empty() -> None:
    """Khi Redis Queue trống, process_one_job trả False sau khi hết timeout."""
    r = get_redis_client()
    r.delete(RECONCILE_QUEUE_KEY)
    try:
        assert process_one_job(r, timeout=1) is False
    finally:
        r.close()
