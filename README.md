# Live Football Event Ingestion & Retroactive VAR Correction Engine

Backend Python xử lý luồng sự kiện trận đấu bóng đá trực tiếp với khả năng **chống trùng lặp (Idempotency)**, **chịu sự kiện lệch thứ tự (Out-of-order)**, và **điều chỉnh hồi tố VAR** (`VAR_CANCEL`, `VAR_UPDATE`) mà vẫn giữ nguyên **audit trail bất biến (Append-only)** trong PostgreSQL.

## Kiến trúc hệ thống

```text
Client / Chaos Replay
        │
        ▼
  POST /events (FastAPI)
        │  • Pydantic validation (422)
        │  • Atomic INSERT ... ON CONFLICT (idempotency_key) DO NOTHING (201 / 200)
        ▼
   PostgreSQL 16 (match_events - append-only)
        │
        │  (ASYNC_WORKER_ENABLED=true)
        ▼
   Redis Queue (match:reconcile:queue)
        │  BLPOP
        ▼
   Background Worker (src/worker/main.py)
        │  • Row-level lock (SELECT ... FOR UPDATE) & deadlock-safe team ordering
        │  • 2-pass VAR projector (cancel GOAL -> cascade cancel ASSIST)
        │  • Upsert match_snapshots + self-healing live_standings
        ▼
   Redis Pub/Sub (match:{id}:updates)
        │
        ▼
   GET /matches/{id}/stream (SSE realtime push)
   GET /matches/{id}/snapshot & GET /standings
```

## Công nghệ sử dụng

- **Python 3.12**, **uv**
- **FastAPI**, **Pydantic v2**, **pydantic-settings**
- **SQLAlchemy 2.0**, **psycopg v3**, **PostgreSQL 16**
- **Redis 7** (List Queue + Pub/Sub + Async SSE)
- **Pytest** + **HTTPX TestClient** (27/27 tests)
- **Docker Compose**

## Trung thực về dữ liệu (StatsBomb Open Data)

- Dữ liệu trận đấu gốc được ánh xạ theo định dạng công khai của **StatsBomb Open Data** qua `src/replay/statsbomb_adapter.py` và được đánh dấu `"source": "statsbomb"` trong `payload`.
- Vì StatsBomb Open Data không cung cấp luồng VAR live đầy đủ, các sự kiện `VAR_CANCEL`, `VAR_UPDATE`, duplicate burst và xáo trộn out-of-order được sinh bởi bộ giả lập `src/replay/fault_injector.py` và đánh dấu rõ `"source": "fault_injector"`.

## Chạy nhanh bằng Docker Compose

```powershell
docker compose up --build
```

Sau khi các container sẵn sàng:
- API & Swagger UI: `http://localhost:8000/docs`
- Health / DB Readiness: `http://localhost:8000/health` và `http://localhost:8000/health-db`
- SSE Live Stream: `http://localhost:8000/matches/{match_id}/stream`

## Chạy local (Development & Testing)

1. Tạo file `.env` từ `.env.example` và điền `DATABASE_URL` + `REDIS_URL`.
2. Nạp schema vào database `football_engine`:
   ```powershell
   Get-Content db\schema.sql -Raw | docker exec -i postgres_db psql -U postgres -d football_engine -v ON_ERROR_STOP=1
   ```
3. Cài dependency & chạy API:
   ```powershell
   uv sync
   uv run uvicorn src.api.main:app --reload
   ```
4. Chạy Worker nền (terminal thứ 2, đặt `ASYNC_WORKER_ENABLED=true` trong `.env`):
   ```powershell
   uv run python -m src.worker.main
   ```
5. Chạy toàn bộ test suite (27 tests):
   ```powershell
   uv run pytest -v
   ```

## Tài liệu thiết kế theo Phase

- [Phase 1 — PostgreSQL Schema & Constraints](docs/phase-1-schema.md)
- [Phase 2 — FastAPI Ingestion & Idempotency](docs/phase-2-ingestion.md)
- [Phase 3 — Retroactive VAR Projection Engine](docs/phase-3-var-engine.md)
- [Phase 4 — StatsBomb Adapter & Chaos Replay QA Gate](docs/phase-4-chaos-replay.md)
