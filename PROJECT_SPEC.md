# PROJECT_SPEC.md — Live Football Event Ingestion & Retroactive VAR Engine

## 1. Mục tiêu
Xây dựng backend Python xử lý event trận đấu từ **StatsBomb Open Data** (kèm fault injector cho VAR & lỗi mạng), đảm bảo:
- Chống trùng lặp (idempotency) và chịu event lệch thứ tự (out-of-order).
- Điều chỉnh hồi tố (VAR hủy bàn, đổi người kiến tạo, nâng/hủy thẻ) mà vẫn giữ audit trail.
- Tính lại chính xác `match_snapshots` và `live_standings`.

## 2. Phạm vi Event Types (MVP)
- `MATCH_START`
- `GOAL` (gắn `team_id`, `player_id`, `match_minute`, `period`)
- `ASSIST` (gắn `goal_event_id`, `player_id`)
- `CARD` (`YELLOW`, `RED`, `SECOND_YELLOW`)
- `MATCH_END`
- `VAR_CANCEL` (trỏ `target_event_id`)
- `VAR_UPDATE` (trỏ `target_event_id`, payload thay đổi có kiểm soát)

## 3. Data Source & Mapping (StatsBomb Open Data)
- Nguồn: JSON events/matches công khai của StatsBomb.
- Adapter/Importer phải ánh xạ `match_id`, `index`/`sequence`, `minute`, `second`, `type`, `possession`, `team`, `player` sang canonical event schema.
- Vì StatsBomb Open Data không có sẵn luồng VAR live đầy đủ, `src/replay/` phải hỗ trợ inject:
  1. Duplicate burst (gửi lại cùng `event_id` / `idempotency_key`).
  2. Out-of-order delivery (event phút 73 đến trước phút 70).
  3. `VAR_CANCEL` sau bàn thắng N giây/phút giả lập.
  4. `VAR_UPDATE` đổi `player_id` của `ASSIST` hoặc `GOAL`.

## 4. Invariants (Bất biến hệ thống)
- `match_events` là append-only; mọi bản sửa dùng `supersedes_event_id` hoặc bảng liên kết correction.
- Một `idempotency_key` chỉ tạo 1 hiệu ứng nghiệp vụ.
- Cùng `match_id`, projection phải hội tụ về cùng 1 trạng thái bất kể thứ tự nhận ban đầu (sau khi đủ event).
- Worker xử lý theo `match_id` không được làm race condition lên `live_standings`.

## 5. Acceptance Criteria (Tóm tắt)
- Phase 1: Có DDL/migration, constraint chặn trạng thái/tham chiếu sai, giải thích được khóa chính & index.
- Phase 2: `POST /events` trả chuẩn status code, validate Pydantic, test trùng key pass.
- Phase 3: Worker xử lý VAR hủy bàn làm giảm bàn thắng & cập nhật lại BXH/hiệu số khớp 100%.
- Phase 4: Chạy kịch bản chaos (duplicate + out-of-order + VAR) không lệch số liệu sau khi drain queue.