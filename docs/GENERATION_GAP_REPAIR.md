# Generation gap repair, 2026-11-27

The user requested a new API request for missing plant generation, excluding
assets in the dashboard's operational exclusion list. This is a finite repair
run, separate from the continuing live collector.

## Scope

- Apply the existing dashboard eligibility rule: at least one numeric generation
  observation in the last three calendar months. This is not a verified physical
  commissioning or closure date.
- Include solar source identities only. Preserve numeric zero as valid data.
- Check hours 06–21 KST. Missing nighttime values are outside this run's scope.
- Start each identity at its first valid stored day; end at the latest valid
  published day for that provider, capped at yesterday. Earlier operating dates
  and later publication dates are not inferred.
- Batch missing resource-days by calendar month (and equipment for KOMIPO).
  Force fresh HTTP requests, bypassing previously cached successes or failures.
- Archive complete raw responses; project only targeted eligible identities and
  dates into service observations. Preserve all previously numeric hourly values.
- Use the existing shared API usage ledger and reserve calls for live polling.
  Quota-deferred work resumes hourly until every request range has been attempted.
  An empty or failed provider response remains unresolved, never a synthetic zero.

## Initial audit

| Source | Eligible identities | Excluded identities | Missing resource-days | Request ranges |
|---|---:|---:|---:|---:|
| KOEN | 23 | 0 | 150 | 6 |
| KOSPO | 30 | 2 | 18,651 | 59 |
| KOMIPO | 15 | 10 | 3,432 | 132 |
| IWest | 25 | 27 | 19,635 | 31 |
| EWP | 0 | 5 | 0 | 0 |

Total: 93 eligible identities, 44 excluded, 41,868 missing resource-days,
669,874 missing daytime hours, 228 API request ranges. Identity counts are not
independently verified counts of physical plants.

## Execution and evidence

- Code: `scripts/repair_generation_gaps.py`
- Container: `solar-believer-generation-gap-repair-20261127`
- Persistent plan: `data/generation_gap_repair_20261127/plan.json`
- Progress: `data/generation_gap_repair_20261127/status.json`
- Raw responses: `data/generation_gap_repair_20261127/raw/`
- Final fresh audit after all requests: `data/generation_gap_repair_20261127/after.json`

The dedicated container mounts the script read-only, shares the existing data
directory and Docker network, and uses the same database environment as the live
collector. It restarts on failure and exits when the finite plan is processed.
No live collector was stopped or replaced.

`requested` means an actual response was received, not that every missing value
was supplied. Inspect the final before/after audit for actual residual gaps.

Four focused checks passed: exclusion and first-receipt boundaries, daytime
missing-value/zero handling and calendar-month boundaries, and preservation of
existing zero and nonzero values during retries, plus pagination resumption
without spending quota on already-saved pages.

First pass, 07:37 KST: 81 ranges received a response, 38 KOMIPO ranges returned
provider error `02`, and 109 ranges remained pending due to reserved API quota
(one IWest range was partially retrieved). A fresh service-table audit confirmed
99 additional IWest resource-days and 1,584 additional daytime hours. The next
quota check is 08:37 KST; the existing live collectors remain running.
