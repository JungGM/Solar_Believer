# Generator History visibility

2026-11-23: At the user's request, Generator History excludes assets without any non-missing generation record in the three calendar months ending on the selected KST date. This is a display eligibility rule, not a verified physical decommissioning event.

The map and available count use the eligible source + resource identity set. The foldable generator list has `조회 대상` and `운영 제외` tabs, with counts. Previous/next follows the chosen list tab. Excluded assets can be selected for details and their final stored date can be opened with `최종 기록 보기`; changing the query date reevaluates map eligibility. Historical dates query actual records within that historical window, rather than comparing against the asset's all-time latest timestamp. Month ends clamp to the last valid day (May 31 → February 28/29). Numeric zero is a valid observation; null, demo, future and unavailable records do not qualify.

The three status KPI cards were removed. Original history remains preserved; no underlying assets or observations are deleted. The separate source/status metadata panel was removed at the user's request; provider API links are now attached to the relevant collection categories and records in `수집 자료 조회`.

The `신규 발전기` card counts resources whose earliest non-missing, non-demo generation observation is within six calendar months ending on the selected KST date. A recent reappearance of an older resource does not count as new. Clicking the card opens its list tab. The global actual-record banner and home auto-refresh notice were removed; polling still runs normally.
