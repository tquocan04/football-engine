# Phase 1 — PostgreSQL Schema Design (`db/schema.sql`)

## 1. Tổng quan 4 bảng

| Bảng | Vai trò | Khóa chính (PK) | Lý do chọn PK |
| :--- | :--- | :--- | :--- |
| `matches` | Thông tin cố định của trận đấu (giải, mùa, 2 đội, giờ đá). | `match_id (BIGINT)` | Khớp trực tiếp ID trận đấu từ StatsBomb Open Data. |
| `match_events` | **Append-only event log** — nguồn sự thật (Source of Truth) lưu mọi diễn biến và điều chỉnh VAR. | `event_id (UUID)` | Định danh duy nhất toàn cục cho từng event, dùng làm đích tham chiếu cho `ASSIST`, `VAR_CANCEL`, `VAR_UPDATE`. |
| `match_snapshots` | **Read model / Projection** lưu tỷ số và trạng thái hiện tại của từng trận. | `match_id (BIGINT)` | Quan hệ 1–1 với `matches`, cho phép lookup tỷ số nhanh theo `match_id`. |
| `live_standings` | **Read model / Projection** lưu bảng xếp hạng theo giải và mùa. | `(competition_id, season_id, team_id)` | Một đội chỉ xuất hiện đúng 1 dòng trong mỗi `(giải, mùa)`. |

---

## 2. Nguyên tắc bất biến & Ràng buộc (Constraints)

- **Append-only & Audit trail (`match_events`):** Không `UPDATE` hay `DELETE` event gốc. Các sự kiện `VAR_CANCEL` / `VAR_UPDATE` được ghi thành dòng mới và trỏ về event gốc thông qua `target_event_id` (self-referencing FK `fk_target_event_id_to_event`).
- **Idempotency:** Cột `idempotency_key` có ràng buộc `UNIQUE` để chặn trùng lặp ở tầng database khi client/network gửi lại cùng một sự kiện.
- **Toàn vẹn trạng thái & loại sự kiện:**
  - `chk_status_match` & `chk_status_match_snapshots`: chỉ cho phép `'SCHEDULED'`, `'LIVE'`, `'FINISHED'`.
  - `chk_event_type`: giới hạn đúng 7 loại sự kiện MVP (`MATCH_START`, `GOAL`, `ASSIST`, `CARD`, `MATCH_END`, `VAR_CANCEL`, `VAR_UPDATE`).
- **Tự động tính hiệu số (`live_standings`):** `goals_difference` dùng `GENERATED ALWAYS AS (goals_for - goals_against) STORED` để đảm bảo hiệu số luôn khớp với số bàn thắng/bại, không thể ghi lệch thủ công.
- **Optimistic versioning (`match_snapshots.version`):** Theo dõi số lần projection được cập nhật lại khi có event mới hoặc VAR rollback.

---

## 3. Index

- `idx_match_events_match_seq` trên `match_events(match_id, sequence)`:
  - Tăng tốc truy vấn đọc toàn bộ event của 1 trận theo đúng thứ tự diễn biến (`sequence`) khi worker tính lại (rebuild) `match_snapshots` và `live_standings`.
  - Không dùng `ingested_at` để sắp xếp vì event có thể đến lệch thứ tự (out-of-order) do mạng hoặc fault injection.
- Các index mặc định từ PK và `UNIQUE(idempotency_key)` hỗ trợ kiểm tra trùng lặp và join `target_event_id` nhanh.
