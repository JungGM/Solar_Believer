# Generator history display units

2026-11-23: User requested all generation displays in kWh after discussing the unconfirmed units. Raw observations and training/settlement inputs remain unchanged.

- EWP dataset 15099650: official portal describes hourly generation as Wh. Display converts Wh / 1,000 to kWh regardless of the interval duration. Missing values stay missing; zero stays zero.
- Existing `generation_kwh` is displayed unchanged.
- Other raw sources are displayed numerically unchanged in kWh, following the user's explicit unit choice. This does not establish official source-unit verification. The earlier W / 1,000 display conversion is removed.
- Generator maps, charts, collected records, dashboard generation totals, energy/error charts and VPP comparisons now display kWh. Capacity remains a power quantity in kW/MW; SMP remains KRW/kWh. No MWh scaling is applied to generation values in the UI.
- Unit and source provenance are shown in Data / Model Management. Date selection lives at the top of Generator History and remains fixed when switching generators.

Official reference: https://www.data.go.kr/data/15099650/fileData.do
