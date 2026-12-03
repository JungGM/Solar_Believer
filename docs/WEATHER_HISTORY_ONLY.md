# Weather history-only collection

## Current policy — 2026-11-26 latest instruction

JMA's local history through 2024-06-30 has finished. This PC now runs
`--models gfs_global --live-models jma_gsm --end 2026-11-23`:
GFS history proceeds oldest first, while JMA checks new published model runs
and stores tomorrow's 24 hourly forecasts for registered locations. A received
JMA cycle is checkpointed even with missing fields, so it is not requested again
to fill nulls. Network errors still retry. The existing rolling daily budget is
shared, with 500 weighted calls reserved from history for latest forecasts.
KMA remains stopped. The sections below record earlier collection policies.

2026-11-24 KST: User requested stopping current forecasts and prioritizing complete past forecast collection.

Updated instruction: stop KMA collection entirely. Only Open-Meteo GFS/JMA historical collection remains enabled. KMA container is stopped with restart policy `no` and a manual-only Compose profile (`kma-manual`). Existing KMA records and checkpoints are preserved. The KMA mode details below describe its last configuration, not an active collector.

Missing-value policy update: valid responses with partial or entirely null fields are saved and never automatically requested again. `partial` / `unavailable` remain quality states, not retry queues. The scheduler claims only `pending` / transport `error` tasks, so existing partial tasks are immediately excluded without deleting raw data. Status exposes `retry_missing_data: false`. HTTP/network failures still use their existing backoff.

Model priority update: JMA GSM now finishes its entire requested historical range before GFS resumes. CLI model order is JMA then GFS; a JMA HTTP-error backoff also keeps GFS waiting. The scheduler filters both requested models and currently registered coordinates. Missing-value partials count as handled under the no-re-request policy. Runtime status exposes `model_priority`.

- Both weather services run with `--no-live --end 2026-11-23`, retaining the existing start date 2022-01-01.
- Open-Meteo runs GFS/JMA fixed 1/2-day lead archives only. Live metadata polling, new forecasts and quota fallback to live are disabled. The 500-call live reserve is released to history within the existing 9,000 weighted calls / rolling 24-hour cap. Existing provider blocks and rate limits are respected.
- KMA remains forecast-only. Queued current/future tasks are retained but skipped; only historical target days in the requested range are claimed, oldest first. Pending tasks outside that range cannot block historical seeding.
- Raw records, immutable snapshots and checkpoints remain preserved. Generation/SMP collectors and website access are unchanged.
- Both mode flags are included in Compose, so container restarts retain history-only behavior. Status reports explicitly expose `live_enabled: false` and `collection_policy: history_only`.

Verification: 22 Open-Meteo/KMA collector tests passed, covering no-live fallback during idle/quota waits, full history budget, and skipping already queued current forecasts. Runtime commands and status files confirm the mode. At transition Open-Meteo had used its 9,000 weighted 24-hour allowance and waited; KMA resumed historical work.
# JMA collection split (2026-11-26)

This PC runs JMA history through 2024-06-30 (`--jma-end 2024-06-30`).
The laptop handles later JMA dates. The model-specific cutoff applies both to
new task creation and selection of existing tasks, without deleting stored data
or limiting GFS. On verification, JMA archive rows for July and August 2024 and
part of September were present in this DB; June 2024 had no archive rows yet.
