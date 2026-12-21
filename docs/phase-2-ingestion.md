# Phase 2 — FastAPI Ingestion & Idempotency

## 1. Mục tiêu Phase 2
Xây dựng lớp API tiếp nhận sự kiện trận đấu (`POST /events`) với FastAPI + SQLAlchemy 2.0 + Pydantic v2, đảm bảo:
- Chặn dữ liệu không hợp lệ ngay tại cổng API (`422 Unprocessable Entity`).
- Chống ghi trùng sự kiện (**Idempotency**) an toàn trước concurrent duplicate burst.
- Kiểm tra sức khỏe ứng dụng và kết nối PostgreSQL (`/health`, `/health-db`).

---

## 2. Cấu trúc module đã triển khai

| File | Trách nhiệm |
| :--- | :--- |
| `src/core/config.py` | Đọc và validate biến môi trường (`.env`) bằng `pydantic-settings` + `@lru_cache` (fail-fast nếu thiếu `DATABASE_URL`). |
| `src/core/database.py` | Khởi tạo SQLAlchemy `engine` (`pool_pre_ping=True`), `SessionLocal`, `Base`, và dependency `get_db()` tự động `db.close()` trong `finally`. |
| `src/domain/models.py` | Ánh xạ 4 bảng SQLAlchemy 2.0 (`Match`, `MatchEvent`, `MatchSnapshot`, `LiveStanding`) khớp 100% với `db/schema.sql`. |
| `src/domain/schemas.py` | Khai báo `EventType` (7 loại MVP), `EventCreate` (kèm `@model_validator` kiểm tra luật nghiệp vụ), và `EventIngestResponse`. |
| `src/api/routes/health.py` | Tách 2 endpoint: `GET /health` (liveness) và `GET /health-db` (readiness, chạy `SELECT 1`, trả `503` nếu DB lỗi). |
| `src/api/routes/events.py` | Endpoint `POST /events` xử lý ingest + idempotency. |
| `src/api/main.py` | Khởi tạo FastAPI app và đăng ký các router (`health`, `events`). |

---

## 3. API Contract — `POST /events`

### Validation nghiệp vụ (Pydantic `EventCreate`)
- `event_type` chỉ chấp nhận 7 giá trị: `MATCH_START`, `GOAL`, `ASSIST`, `CARD`, `MATCH_END`, `VAR_CANCEL`, `VAR_UPDATE`.
- `VAR_CANCEL`, `VAR_UPDATE`, `ASSIST` → bắt buộc có `target_event_id`.
- `target_event_id` không được trùng `event_id`.
- `GOAL` → bắt buộc có `team_id` và `player_id`.
- `CARD` → bắt buộc có `team_id`, `player_id`, và `payload.card_type` thuộc `('YELLOW', 'RED', 'SECOND_YELLOW')`.

### HTTP Status Codes

| Status Code | Trường hợp | Response `status` / `detail` |
| :--- | :--- | :--- |
| `201 Created` | Event mới hợp lệ, đã lưu vào `match_events`. | `status: "accepted"` |
| `200 OK` | `idempotency_key` đã tồn tại trước đó (không ghi dòng mới). | `status: "duplicate"` (trả đúng `event_id` và `ingested_at` gốc) |
| `400 Bad Request` | Vi phạm khóa ngoại (`match_id` hoặc `target_event_id` không tồn tại) hoặc trùng `event_id`. | `detail: "Invalid match_id, target_event_id, or duplicate event_id"` |
| `422 Unprocessable Entity` | Sai kiểu dữ liệu hoặc vi phạm luật nghiệp vụ Pydantic. | Chi tiết lỗi validation từ FastAPI |

---

## 4. Quyết định thiết kế: Idempotency chống Race Condition

- **Không dùng** mô hình kiểm tra trước rồi mới chèn (`SELECT` → `INSERT`) vì khi 2 request trùng `idempotency_key` đến đồng thời, cả 2 đều thấy chưa tồn tại và cùng `INSERT` dẫn tới lỗi `500`.
- **Giải pháp áp dụng:** Dùng câu lệnh nguyên tử của PostgreSQL:
  ```sql
  INSERT INTO match_events (...) VALUES (...)
  ON CONFLICT (idempotency_key) DO NOTHING
  RETURNING *;
  ```
  - Nếu có dòng trả về → commit và trả `201 accepted`.
  - Nếu không có dòng trả về (`None`) → truy vấn lại bản ghi theo `idempotency_key` và trả `200 duplicate`.
  - Nếu gặp `IntegrityError` (sai FK `match_id` / `target_event_id`) → gọi `db.rollback()` để dọn sạch trạng thái lỗi của session trước khi trả `400`.

---

## 5. Kết quả QA Sign-off (`tests/test_events_api.py`)

Chạy `uv run pytest -v` (đã cấu hình `pythonpath = ["."]` trong `pyproject.toml`):
- `test_health_ok`: `GET /health` (`200`) và `GET /health-db` (`200`) — **PASS**.
- `test_ingest_event_idempotent`: Gửi 2 lần cùng `idempotency_key` → lần 1 `201 accepted`, lần 2 `200 duplicate` với cùng `event_id` — **PASS**.
- `test_ingest_event_validation_error`: `VAR_CANCEL` thiếu `target_event_id` → `422` — **PASS**.
- `test_ingest_event_invalid_match_id`: `match_id=999999` không tồn tại → `400` — **PASS**.
