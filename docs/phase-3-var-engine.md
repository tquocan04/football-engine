# Phase 3 — Retroactive VAR Projection & Reconciliation Engine

## 1. Mục tiêu Phase 3
Xây dựng bộ xử lý hồi tố VAR (Retroactive VAR Engine) và đồng bộ trạng thái trận đấu + bảng xếp hạng live mà vẫn giữ nguyên tính bất biến (Immutability) của `match_events`:
- Khi có `VAR_CANCEL` hoặc `VAR_UPDATE`, tự động tính lại chính xác `match_snapshots` và `live_standings`.
- Hủy dây chuyền `ASSIST` đi kèm khi `GOAL` bị `VAR_CANCEL`.
- Chống Race Condition và Deadlock khi nhiều request/worker cập nhật đồng thời.
- Cung cấp API đọc kết quả trực tiếp (`GET /matches/{match_id}/snapshot`, `GET /standings`).

---

## 2. Kiến trúc 3 tầng đã triển khai

| File | Trách nhiệm |
| :--- | :--- |
| `src/engine/projector.py` | **Pure Projection Engine (thuần RAM, không đụng DB):** Hàm `project_match(...)` chạy thuật toán 2-pass theo thứ tự `sequence ASC`. |
| `src/engine/reconciler.py` | **DB Reconciler & Locking:** Hàm `reconcile_match(db, match_id)` đồng bộ `matches.status`, `match_snapshots`, và `live_standings` cho đúng 2 đội trong 1 transaction. |
| `src/api/routes/events.py` | Kích hoạt `reconcile_match(db, inserted.match_id)` ngay khi event mới được `accepted` (bỏ qua nếu `duplicate`). |
| `src/api/routes/matches.py` | `GET /matches/{match_id}/snapshot` — trả tỷ số, trạng thái, `version`, `last_event_id` (`404` nếu chưa có snapshot). |
| `src/api/routes/standings.py` | `GET /standings?competition_id=...&season_id=...` — trả BXH sắp xếp theo `points DESC, goals_difference DESC, goals_for DESC, team_name ASC`. |
| `src/domain/schemas.py` | Bổ sung `MatchSnapshotResponse` và `StandingRowResponse` (`from_attributes=True`). |

---

## 3. Thuật toán & Quyết định thiết kế cốt lõi

### A. Thuật toán 2-pass trong `src/engine/projector.py`
1. **Sắp xếp xác định (Deterministic ordering):** Luôn `sorted(events, key=lambda e: e.sequence)` — **không** dùng `ingested_at` để chịu được event đến lệch thứ tự (out-of-order).
2. **Lượt 1 (Resolve VAR):**
   - Thu thập tập `cancelled_ids` từ mọi `VAR_CANCEL`.
   - Gom các lệnh `VAR_UPDATE` theo `target_event_id`.
   - **Cascade cancel:** Nếu một `ASSIST` trỏ vào `target_event_id` nằm trong `cancelled_ids`, tự động thêm `event_id` của `ASSIST` đó vào `cancelled_ids`.
3. **Lượt 2 (Replay trên bản sao RAM):**
   - Bỏ qua `VAR_CANCEL`, `VAR_UPDATE` và các event nằm trong `cancelled_ids`.
   - Tạo bản sao `EffectiveEvent` với `dict(event.payload)` rồi áp lần lượt các `VAR_UPDATE` (`team_id`, `player_id`, `payload.update(...)`) — giữ nguyên **Immutability** của `MatchEvent` gốc.
   - Tính `status` (`SCHEDULED` → `LIVE` → `FINISHED`) và `home_score` / `away_score` theo `effective_event.team_id`.

### B. Locking, Chống Deadlock & Self-healing Standings trong `src/engine/reconciler.py`
- **Row-level lock trận đấu:** `SELECT ... FROM matches WHERE match_id = :id FOR UPDATE` để 2 request/worker không rebuild trùng 1 trận cùng lúc.
- **`db.flush()` trước khi tính BXH:** Đẩy `match_snapshots` mới vào transaction hiện tại để câu `JOIN` tính `live_standings` nhìn thấy tỷ số mới nhất, nhưng vẫn có thể `rollback()` toàn bộ nếu bước sau lỗi.
- **Chống Deadlock trên `live_standings`:** Luôn sắp xếp 2 đội theo `team_id ASC` trước khi chạy `SELECT ... FOR UPDATE` trên `live_standings`.
- **Self-healing Read Model (không cộng/trừ dồn):** Chỉ tính lại `live_standings` cho **đúng 2 đội của trận đó** từ toàn bộ `match_snapshots` (`LIVE`/`FINISHED`) trong cùng `(competition_id, season_id)`, sau đó UPSERT bằng `INSERT ... ON CONFLICT (competition_id, season_id, team_id) DO UPDATE` (không ghi vào cột `goals_difference` vì là `GENERATED ALWAYS`).

---

## 4. Kết quả QA Sign-off (TDD — 16/16 PASSED)

Chạy `uv run pytest -v`:
- `tests/test_events_api.py` *(4/4 PASS)*: `/health`, `/health-db`, idempotency `201 → 200`, `422`, `400`.
- `tests/test_projector.py` *(6/6 PASS)*: trận rỗng, luồng thường, `VAR_CANCEL` hủy bàn + hủy dây chuyền `ASSIST`, `VAR_UPDATE` giữ Immutability, `VAR_UPDATE` đổi đội ghi bàn, out-of-order hội tụ 100%.
- `tests/test_reconciler.py` *(4/4 PASS)*: ghi bàn `1-0` rồi `VAR_CANCEL` rollback về `0-0` & BXH `1 điểm`, bỏ qua trận `SCHEDULED`, chạy lặp idempotent, tích lũy đúng nhiều trận.
- `tests/test_var_e2e.py` *(2/2 PASS)*: E2E qua HTTP (`POST /events` → `GET /matches/{id}/snapshot` → `GET /standings` trước & sau `VAR_CANCEL`, và `404` khi không có snapshot).
