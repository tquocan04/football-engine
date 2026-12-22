from dataclasses import dataclass
from typing import Any

from src.domain.schemas import EventCreate


@dataclass
class ReplayStats:
    """Thống kê kết quả sau khi chạy xong luồng replay (kể cả chaos)."""
    total_sent: int = 0
    accepted: int = 0
    duplicates: int = 0
    retried: int = 0
    failed: int = 0


def replay_events_via_client(
    client: Any,
    events: list[EventCreate],
    *,
    max_rounds: int = 5,
) -> ReplayStats:
    """
    Gửi danh sách EventCreate vào POST /events qua HTTP client (TestClient hoặc httpx.Client).

    Vì bảng match_events có khóa ngoại fk_target_event_id_to_event:
    - Nếu ASSIST / VAR_CANCEL / VAR_UPDATE đến TRƯỚC event gốc (out-of-order),
      API sẽ trả 400.
    - Runner đẩy các event đó vào hàng đợi `pending` để gửi lại ở vòng tiếp theo
      cho đến khi drain sạch queue hoặc hết `max_rounds`.
    """
    stats = ReplayStats()
    pending: list[EventCreate] = list(events)

    for _round in range(max_rounds):
        if not pending:
            break

        next_pending: list[EventCreate] = []

        for event in pending:
            stats.total_sent += 1
            res = client.post("/events", json=event.model_dump(mode="json"))

            if res.status_code == 201:
                stats.accepted += 1
            elif res.status_code == 200:
                stats.duplicates += 1
            elif res.status_code == 400:    # Chưa có event đích (target_event_id) do out-of-order -> giữ lại retry vòng sau
                stats.retried += 1
                next_pending.append(event)
            else:
                stats.failed += 1

        # Nếu vòng này không tiến thêm được chút nào (số lượng pending không giảm) -> dừng tránh lặp vô hạn
        if len(next_pending) == len(pending):
            stats.failed += len(next_pending)
            pending = []
            break

        pending = next_pending

    # Nếu hết max_rounds mà vẫn còn event kẹt -> cộng vào failed
    if pending:
        stats.failed += len(pending)

    return stats
