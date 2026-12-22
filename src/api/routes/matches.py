from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from sqlalchemy.orm import Session

from src.core.database import get_db
from src.domain.schemas import MatchSnapshotResponse
from src.domain.models import MatchSnapshot
from src.core.redis_client import get_async_redis_client, snapshot_channel

router = APIRouter(prefix="/matches", tags=["matches"])

@router.get("/{match_id}/snapshot", response_model=MatchSnapshotResponse)
def get_snapshot_by_match_id(
    match_id: int,
    response: Response,
    db: Session = Depends(get_db),
) -> MatchSnapshotResponse:
    snap = db.get(MatchSnapshot, match_id)
    if snap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Match snapshot not found",
        )

    response.status_code = status.HTTP_200_OK
    return snap

@router.get("/{match_id}/stream")
async def stream_match_updates(match_id: int) -> StreamingResponse:
    """Server-Sent Events (SSE): đẩy realtime JSON snapshot mỗi khi trận đấu hoặc VAR cập nhật."""
    async def event_generator() -> AsyncGenerator[str, None]:
        redis_client = get_async_redis_client()
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(snapshot_channel(match_id))
        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    # Chuẩn giao thức SSE bắt buộc có "data: ...\n\n"
                    yield f"data: {message['data']}\n\n"
        finally:
            await pubsub.unsubscribe(snapshot_channel(match_id))
            await pubsub.close()
            await redis_client.close()
    return StreamingResponse(event_generator(), media_type="text/event-stream")