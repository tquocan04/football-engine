import logging
import redis

from src.core.database import SessionLocal
from src.core.redis_client import (
    RECONCILE_QUEUE_KEY,
    get_redis_client,
    publish_snapshot,
)
from src.engine.reconciler import reconcile_match

logging.basicConfig(level=logging.INFO, format="%(asctime)s [worker] %(message)s")
logger = logging.getLogger(__name__)


def process_one_job(redis_client: redis.Redis, timeout: int = 5) -> bool:
    """Chờ lấy 1 match_id từ Redis Queue (BLPOP), rebuild DB và publish snapshot."""
    item = redis_client.blpop(RECONCILE_QUEUE_KEY, timeout=timeout)
    if item is None:
        return False

    _, raw_match_id = item
    match_id = int(raw_match_id)

    db = SessionLocal()
    try:
        snapshot = reconcile_match(db, match_id)
        publish_snapshot(snapshot)
        logger.info(
            "Reconciled match_id=%s -> %s-%s (%s)",
            match_id,
            snapshot.home_score,
            snapshot.away_score,
            snapshot.status,
        )
    finally:
        db.close()

    return True


def run_worker() -> None:
    logger.info("Worker started, listening on queue '%s'...", RECONCILE_QUEUE_KEY)
    redis_client = get_redis_client()
    try:
        while True:
            try:
                process_one_job(redis_client, timeout=5)
            except Exception:
                logger.exception("Failed to process job")
    except KeyboardInterrupt:
        logger.info("Worker stopped.")
    finally:
        redis_client.close()


if __name__ == "__main__":
    run_worker()