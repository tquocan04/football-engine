import json
from typing import Any

import redis
import redis.asyncio as aioredis

from src.core.config import settings
from src.domain.models import MatchSnapshot

RECONCILE_QUEUE_KEY = "match:reconcile:queue"


def snapshot_channel(match_id: int) -> str:
    """Tên kênh Redis Pub/Sub cho từng trận đấu."""
    return f"match:{match_id}:updates"


def get_redis_client(socket_timeout: float | None = 5) -> redis.Redis:
    """Client Redis đồng bộ (dùng socket_timeout=None cho lệnh blocking như BLPOP)."""
    return redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=socket_timeout,
    )


def get_async_redis_client(socket_timeout: float | None = None) -> aioredis.Redis:
    """Client Redis bất đồng bộ (mặc định socket_timeout=None để giữ kết nối SSE Pub/Sub)."""
    return aioredis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=socket_timeout,
    )


def serialize_snapshot(snapshot: MatchSnapshot) -> dict[str, Any]:
    """Chuyển MatchSnapshot SQLAlchemy sang dict JSON an toàn."""
    return {
        "match_id": snapshot.match_id,
        "home_score": snapshot.home_score,
        "away_score": snapshot.away_score,
        "status": snapshot.status,
        "version": snapshot.version,
        "last_event_id": str(snapshot.last_event_id) if snapshot.last_event_id else None,
        "updated_at": snapshot.updated_at.isoformat(),
    }


def enqueue_match_reconcile(match_id: int) -> None:
    """Đẩy match_id vào cuối hàng đợi để Worker nền lấy ra xử lý (RPUSH)."""
    client = get_redis_client()
    try:
        client.rpush(RECONCILE_QUEUE_KEY, str(match_id))
    finally:
        client.close()


def publish_snapshot(snapshot: MatchSnapshot) -> None:
    """Bắn snapshot mới nhất lên kênh Redis Pub/Sub (PUBLISH)."""
    client = get_redis_client()
    try:
        payload = json.dumps(serialize_snapshot(snapshot))
        client.publish(snapshot_channel(snapshot.match_id), payload)
    finally:
        client.close()