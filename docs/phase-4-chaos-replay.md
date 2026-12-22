# Phase 4 — StatsBomb Open Data Adapter & Chaos Fault-Injection Replay

## 1. Mục tiêu Phase 4
Kiểm chứng toàn bộ đường ống ingestion + VAR projection engine dưới điều kiện lỗi thực tế (duplicate burst, out-of-order, `VAR_CANCEL`, `VAR_UPDATE`), sử dụng cấu trúc dữ liệu chuẩn của **StatsBomb Open Data**.

---

## 2. Cấu trúc module đã triển khai

| File | Trách nhiệm |
| :--- | :--- |
| `src/replay/statsbomb_adapter.py` | Ánh xạ JSON thô từ StatsBomb Open Data sang canonical `EventCreate` (`MATCH_START`, `GOAL`, `ASSIST`, `CARD`, `MATCH_END`). Gắn `"source": "statsbomb"`. |
| `src/replay/fault_injector.py` | Tiêm 4 loại lỗi giả lập: `inject_var_cancel`, `inject_var_update` (gắn `"source": "fault_injector"`), `inject_duplicates`, và `shuffle_out_of_order` (có `seed` cố định). |
| `src/replay/runner.py` | Hàm `replay_events_via_client(...)` gửi luồng event vào `POST /events` kèm hàng đợi retry/drain cho các event phụ thuộc đến sớm (`400` do FK `fk_target_event_id_to_event`). |

---

## 3. Quyết định thiết kế quan trọng

- **Trung thực nguồn dữ liệu:** Mọi event map từ StatsBomb gắn `"source": "statsbomb"`; mọi lệnh VAR giả lập gắn `"source": "fault_injector"`.
- **Deterministic UUID (`uuid.uuid5`):** Chạy adapter/injector lặp lại trên cùng dữ liệu luôn tạo đúng cùng `event_id` và `idempotency_key` để đảm bảo Idempotency.
- **Khoảng đệm sequence (`index * 10`):** Chừa sẵn khe `seq + 1` cho `ASSIST` đi ngay sau `GOAL` mà không đụng `sequence` của event StatsBomb kế tiếp.
- **Chiến lược Out-of-order với FK cứng:** Vì `match_events.target_event_id` có khóa ngoại trỏ về `match_events.event_id`, event `ASSIST` / `VAR_CANCEL` / `VAR_UPDATE` đến trước `GOAL` gốc bị trả `400`. `runner.py` giữ lại trong hàng đợi `pending` và retry ở vòng kế tiếp cho đến khi drain sạch (có chốt chống lặp vô hạn nếu `len(next_pending) == len(pending)`).

---

## 4. Kết quả QA Sign-off (`25/25 PASSED — 2.00s`)

Chạy `uv run pytest -v`:
- `tests/test_statsbomb_adapter.py` *(4/4 PASS)*: Map đúng 1 `MATCH_START`, 1 `MATCH_END`, `GOAL` + `ASSIST` (qua `key_pass_id`), `CARD` (`Foul Committed` / `Bad Behaviour`), deterministic UUID.
- `tests/test_fault_injector.py` *(4/4 PASS)*: `VAR_CANCEL`, `VAR_UPDATE`, duplicate burst, deterministic shuffle.
- `tests/test_chaos_replay.py` *(1/1 PASS)*: Kịch bản tổng hợp (`2-1` gốc + `VAR_CANCEL` bàn 1 + `VAR_UPDATE` bàn 3 + duplicate 3x + out-of-order `seed=42`) → `failed == 0`, không có dòng trùng trong `match_events`, tỷ số hội tụ đúng **`1-1 FINISHED`**, BXH cả 2 đội **`1 điểm, hiệu số 0`**.
- Toàn bộ 16 tests của Phase 2 & Phase 3 vẫn **PASS 100%**.
