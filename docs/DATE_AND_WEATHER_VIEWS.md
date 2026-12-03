# Date and weather views

2026-11-24: Date inputs use a shared daily navigator with previous/next controls. Query dates are bounded to 2022-01-01 through the current KST date; invalid typed values are not sent to the API, and navigation is disabled at either boundary. Explicit dates remain unchanged when selecting another resource.

Collection Management has one Open-Meteo `기상예보` tab for current and fixed-lead historical snapshots. KMA forecast/grid tabs and the KMA forecast row are removed from this screen; stored KMA records are preserved. Past Open-Meteo snapshots are connected to collection totals and weather raw-record lookup, with paging and exact location identity retained. Date selectors query stored data; they do not imply that all dates/locations are already collected.

Weather model/metric controls include all 20 requested fields. Actual values retain original units; missing values display as missing, never zero. Coverage-explanation tables or banners were not added, following the user's instruction.
