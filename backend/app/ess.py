"""PV-only storage SDP, compared with immediate sale on identical energy paths.

One-hour intervals; current PV is observed before dispatch. Future hourly PV
errors are independent three-point sensitivities, not calibrated probabilities.
The battery starts and finishes at its minimum SOC: no free initial inventory.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_session
from .prediction_lab import experiment_detail
from .models import Observation, Plant, utcnow
from .ess_forecasts import router as forecasts_router, load_forecast

router = APIRouter(prefix="/api/v1/ess", tags=["ESS simulation"])
router.include_router(forecasts_router)
DB = Annotated[Session, Depends(get_session)]
KST = timezone(timedelta(hours=9))


def market_prices(target_date: date, zone: str, session: Session):
    start = datetime.combine(target_date, time.min, KST).astimezone(timezone.utc)
    rows = session.scalars(select(Observation).where(
        Observation.kind == "market", Observation.source == "kpx_smp", ~Observation.is_demo,
        Observation.scope_id == f"market:{zone}", Observation.observed_at >= start,
        Observation.observed_at < start + timedelta(days=1), Observation.available_at <= utcnow(),
    ).order_by(Observation.available_at, Observation.id)).all()
    points = {}
    for row in rows:
        stamp = row.observed_at
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        stamp = stamp.astimezone(KST)
        if stamp.minute or stamp.second or stamp.microsecond:
            continue
        value = row.values.get("smp_krw_kwh")
        valid = isinstance(value, (int, float)) and not isinstance(value, bool) and np.isfinite(value)
        points[stamp.hour] = {"price": float(value) if valid else None, "record_id": row.id,
                              "available_at": row.available_at.isoformat()}
    prices = [points.get(h, {}).get("price") for h in range(24)]
    missing = [f"{h:02d}:00" for h, price in enumerate(prices) if price is None]
    return {"source": "kpx_smp", "target_date": target_date.isoformat(), "zone": zone,
            "unit": "KRW/kWh", "prices_krw_kwh": prices, "hours": 24 - len(missing),
            "complete": not missing, "missing_hours": missing,
            "record_ids": [points.get(h, {}).get("record_id") for h in range(24)],
            "label": f"DB 수집 SMP · {target_date} · {'제주' if zone == 'jeju' else '육지'}"}


@router.get("/prices")
def prices_endpoint(target_date: date, session: DB, zone: Literal["land", "jeju"] = "land"):
    return market_prices(target_date, zone, session)


class Battery(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    capacity_kwh: float = Field(default=200, gt=0, le=1e7)
    charge_kw: float = Field(default=50, gt=0, le=1e7)
    discharge_kw: float = Field(default=50, gt=0, le=1e7)
    charge_efficiency: float = Field(default=0.95, gt=0, le=1)
    discharge_efficiency: float = Field(default=0.95, gt=0, le=1)
    min_soc: float = Field(default=0.1, ge=0, lt=1)
    max_soc: float = Field(default=0.9, gt=0, le=1)
    degradation_krw_per_kwh: float = Field(default=10, ge=0, le=1e6)

    @model_validator(mode="after")
    def soc_order(self):
        if self.max_soc <= self.min_soc:
            raise ValueError("최대 SOC는 최소 SOC보다 커야 합니다.")
        return self


class SimulationRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    battery: Battery = Field(default_factory=Battery)
    forecast_kwh: list[float] = Field(min_length=2, max_length=48)
    prices_krw_kwh: list[float] = Field(min_length=2, max_length=48)
    actual_kwh: list[float] | None = Field(default=None, min_length=2, max_length=48)
    uncertainty_fraction: float = Field(default=0.3, ge=0, le=1)
    soc_steps: int = Field(default=41, ge=11, le=101)
    market_date: date | None = None
    market_zone: Literal["land", "jeju"] = "land"
    forecast_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_series(self):
        n = len(self.forecast_kwh)
        if len(self.prices_krw_kwh) != n or (self.actual_kwh is not None and len(self.actual_kwh) != n):
            raise ValueError("발전량·가격·실측은 같은 시간 수여야 합니다.")
        for series in (self.forecast_kwh, self.prices_krw_kwh, self.actual_kwh):
            if series is not None and any(not np.isfinite(v) or abs(v) > 1e9 for v in series):
                raise ValueError("입력값은 유한한 수여야 하며 절댓값 10억 이하여야 합니다.")
        if any(v < 0 for v in self.forecast_kwh + (self.actual_kwh or [])):
            raise ValueError("발전량은 음수일 수 없습니다.")
        return self


def choose_action(energy, pv, price, next_values, grid, battery, remaining):
    """Optimize continuous end-energy using a piecewise linear value function.

    Include physical bounds and value-function knots: short charge intervals
    remain usable even when smaller than one SOC grid cell.
    """
    b = battery
    low = max(0.0, energy - b.discharge_kw / b.discharge_efficiency)
    high = min(grid[-1], energy + min(pv, b.charge_kw) * b.charge_efficiency,
               remaining * b.discharge_kw / b.discharge_efficiency)
    if high < low - 1e-8:
        return None
    high = max(low, high)
    candidates = np.unique(np.concatenate((grid[(grid >= low) & (grid <= high)],
                                           [low, high, np.clip(energy, low, high)])))
    finite = np.isfinite(next_values)
    if not finite.any():
        return None
    candidates = candidates[(candidates >= grid[finite][0] - 1e-8)
                            & (candidates <= grid[finite][-1] + 1e-8)]
    if not len(candidates):
        return None
    charge = np.maximum(candidates - energy, 0) / b.charge_efficiency
    discharge = np.maximum(energy - candidates, 0) * b.discharge_efficiency
    sales = pv - charge + discharge
    wear = (charge + discharge) * b.degradation_krw_per_kwh
    future = np.interp(candidates, grid[finite], next_values[finite])
    rewards = sales * price - wear + future
    best = int(np.argmax(rewards))
    return {"energy": float(candidates[best]), "charge": float(charge[best]),
            "discharge": float(discharge[best]), "sales": float(sales[best]),
            "wear": float(wear[best]), "value": float(rewards[best])}


def simulate(request: SimulationRequest):
    b = request.battery
    n = len(request.forecast_kwh)
    usable = b.capacity_kwh * (b.max_soc - b.min_soc)
    # Reachability knots prevent a small discharge limit from disappearing
    # between coarse SOC bins near the required terminal inventory.
    grid = np.unique(np.concatenate((np.linspace(0, usable, request.soc_steps),
        np.minimum(usable, np.arange(n + 1) * b.discharge_kw / b.discharge_efficiency))))
    values = np.full((n + 1, len(grid)), -np.inf)
    values[n, 0] = 0.0
    multipliers = (1 - request.uncertainty_fraction, 1.0, 1 + request.uncertainty_fraction)
    weights = (0.25, 0.5, 0.25)
    policy = []
    for t in range(n - 1, -1, -1):
        for i, energy in enumerate(grid):
            actions = [choose_action(energy, request.forecast_kwh[t] * factor,
                       request.prices_krw_kwh[t], values[t + 1], grid, b, n - t - 1)
                       for factor in multipliers]
            if any(a is None for a in actions):
                continue
            values[t, i] = sum(w * a["value"] for w, a in zip(weights, actions))
            for label, action in zip(("낮음", "중앙", "높음"), actions):
                policy.append({"hour_index": t, "soc_pct": round(100 * (b.min_soc + energy / b.capacity_kwh), 3),
                    "pv_scenario": label, "charge_kwh": round(action["charge"], 6),
                    "discharge_kwh": round(action["discharge"], 6),
                    "action": "충전" if action["charge"] > 1e-8 else "방전" if action["discharge"] > 1e-8 else "대기"})

    def replay(generation):
        energy = 0.0
        rows = []
        for t, pv in enumerate(generation):
            action = choose_action(energy, pv, request.prices_krw_kwh[t], values[t + 1], grid, b, n - t - 1)
            if action is None:
                raise RuntimeError("No feasible battery dispatch")
            energy = action["energy"]
            immediate = pv * request.prices_krw_kwh[t]
            revenue = action["sales"] * request.prices_krw_kwh[t]
            rows.append({"hour_index": t, "generation_kwh": pv, "price_krw_kwh": request.prices_krw_kwh[t],
                "charge_kwh": action["charge"], "discharge_kwh": action["discharge"],
                "sold_kwh": action["sales"], "soc_pct": 100 * (b.min_soc + energy / b.capacity_kwh),
                "immediate_revenue_krw": immediate, "ess_revenue_krw": revenue,
                "degradation_krw": action["wear"], "ess_net_krw": revenue - action["wear"]})
        baseline = sum(r["immediate_revenue_krw"] for r in rows)
        revenue = sum(r["ess_revenue_krw"] for r in rows)
        wear = sum(r["degradation_krw"] for r in rows)
        return {"series": rows, "immediate_revenue_krw": baseline, "ess_revenue_krw": revenue,
            "degradation_krw": wear, "ess_net_krw": revenue - wear,
            "incremental_profit_krw": revenue - wear - baseline,
            "incremental_pct": 100 * (revenue - wear - baseline) / baseline if baseline > 0 else None,
            "charge_kwh": sum(r["charge_kwh"] for r in rows),
            "discharge_kwh": sum(r["discharge_kwh"] for r in rows),
            "loss_kwh": sum(r["charge_kwh"] - r["discharge_kwh"] for r in rows),
            "initial_soc_pct": b.min_soc * 100, "final_soc_pct": rows[-1]["soc_pct"]}

    return {"algorithm": "pv_sdp_v1", "is_simulation": True, "interval_hours": 1,
        "battery": b.model_dump(), "uncertainty_fraction": request.uncertainty_fraction,
        "scenario_weights": weights, "soc_steps": request.soc_steps,
        "expected_ess_net_krw": float(values[0, 0]),
        "forecast": replay(request.forecast_kwh),
        "actual": replay(request.actual_kwh) if request.actual_kwh is not None else None,
        "policy": sorted(policy, key=lambda r: (r["hour_index"], r["soc_pct"], r["pv_scenario"])),
        "assumptions": ["태양광으로만 충전 · 계통 구매 충전 없음 · 시간 간격 1시간",
            "각 시간 발전량을 확인한 후 충·방전 결정 · 미래 실측은 정책 계산에 사용하지 않음",
            "시작·종료 SOC는 설정한 최소 SOC로 동일 · 송전 한도 및 출력제한은 미반영",
            "가격은 입력된 확정값 또는 가정값 · SMP 예측 모델은 포함하지 않음",
            "발전량은 시간별 독립 3점 분포(25%/50%/25%)를 가정 · 실측으로 보정한 확률이 아님",
            "열화비용은 AC측 충전량+방전량에 적용 · 설치비·세금·수수료·REC 미포함",
            "예측 경로 수익은 중앙 예측 경로 재현값 · 실제 수익 또는 확률적 기대수익과 다름"]}


@router.post("/simulate")
def simulate_endpoint(request: SimulationRequest, session: DB):
    saved = load_forecast(request.forecast_id, session) if request.forecast_id is not None else None
    if saved is not None:
        request = request.model_copy(update={
            "forecast_kwh": [p["forecast_kwh"] for p in saved["series"]],
            "actual_kwh": [p["actual_kwh"] for p in saved["series"]] if saved["actual_hours"] == 24 else None,
            "market_date": date.fromisoformat(saved["target_date"]), "market_zone": saved["smp_zone"],
        })
    market = None
    if request.market_date is not None:
        market = market_prices(request.market_date, request.market_zone, session)
        if not market["complete"]:
            raise HTTPException(409, f"SMP {market['hours']}/24시간 확보. 누락: {', '.join(market['missing_hours'])}")
        if len(request.forecast_kwh) != 24:
            raise HTTPException(422, "DB SMP 연결 시 발전량은 24시간이어야 합니다.")
        request = request.model_copy(update={"prices_krw_kwh": market["prices_krw_kwh"]})
    result = simulate(request)
    result["price_source"] = market or {"source": "manual", "label": "수동 입력 또는 가상 가격"}
    result["forecast_source"] = {k: v for k, v in saved.items() if k != "series"} if saved else None
    return result


@router.get("/source/{experiment_id}")
def source(experiment_id: str, session: Annotated[Session, Depends(get_session)]):
    # The prediction lab deliberately exposes raw source units. Do not infer kWh.
    run = experiment_detail(experiment_id, session)
    completed = [m for m in run["models"] if m["status"] == "completed" and m["predicted_hours"] == 24]
    if not completed:
        raise HTTPException(409, "24시간 예측이 완료된 모델이 없습니다.")
    plant = session.get(Plant, run["scope_id"])
    zone = plant.smp_zone if plant else run["plant"].get("smp_zone")
    if zone not in ("land", "jeju"):
        lat, lon = run["plant"].get("latitude"), run["plant"].get("longitude")
        zone = "jeju" if lat is not None and lon is not None and 33 <= lat <= 34 and 126 <= lon <= 127 else "land"
    return {"experiment_id": run["id"], "plant": run["plant"], "target_date": run["target_date"],
        "input_mode": run["input_mode"], "unit": run["unit"], "models": completed,
        "series": run["series"], "actual_hours": run["actual_hours"],
        "requires_kwh_conversion": True, "smp_zone": zone}
