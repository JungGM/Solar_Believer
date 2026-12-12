"""Durable SDP run state and results, isolated in the ess/prediction domains."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, ForeignKey, JSON, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .models import utcnow


class OptimizationRun(Base):
    __tablename__ = "optimization_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    forecast_id: Mapped[int | None] = mapped_column(ForeignKey("forecast_auto_outputs.id"))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String)
    request: Mapped[dict] = mapped_column(JSON)
    forecast_source: Mapped[dict | None] = mapped_column(JSON)
    price_source: Mapped[dict | None] = mapped_column(JSON)
    algorithm: Mapped[str | None] = mapped_column(String(100))
    expected_ess_net_krw: Mapped[float | None] = mapped_column(Float)


class DispatchStep(Base):
    __tablename__ = "dispatch_steps"
    run_id: Mapped[str] = mapped_column(ForeignKey("optimization_runs.id"), primary_key=True)
    path: Mapped[str] = mapped_column(String(10), primary_key=True)
    hour_index: Mapped[int] = mapped_column(primary_key=True)
    generation_kwh: Mapped[float] = mapped_column(Float)
    price_krw_kwh: Mapped[float] = mapped_column(Float)
    charge_kwh: Mapped[float] = mapped_column(Float)
    discharge_kwh: Mapped[float] = mapped_column(Float)
    soc_pct: Mapped[float] = mapped_column(Float)
    detail: Mapped[dict] = mapped_column(JSON)


class ForecastDistribution(Base):
    __tablename__ = "distributions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ess_run_id: Mapped[str] = mapped_column(ForeignKey("optimization_runs.id"), unique=True)
    forecast_id: Mapped[int | None] = mapped_column(ForeignKey("forecast_auto_outputs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    document: Mapped[dict] = mapped_column(JSON)


class ActualComparison(Base):
    __tablename__ = "actual_comparisons"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ess_run_id: Mapped[str] = mapped_column(ForeignKey("optimization_runs.id"), unique=True)
    forecast_id: Mapped[int | None] = mapped_column(ForeignKey("forecast_auto_outputs.id"))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    document: Mapped[dict] = mapped_column(JSON)


def start_run(session, request, saved, market):
    row = OptimizationRun(
        id=str(uuid4()),
        forecast_id=request.forecast_id,
        status="running",
        created_at=utcnow(),
        request=request.model_dump(mode="json"),
        forecast_source={k: v for k, v in saved.items() if k != "series"} if saved else None,
        price_source=market or {"source": "manual"},
    )
    session.add(row)
    session.commit()
    return row.id


def complete_run(session, identifier, result):
    run = session.get(OptimizationRun, identifier)
    if run.status != "running":
        raise ValueError("Only running ESS calculations may be completed")
    for path in ("forecast", "actual"):
        replay = result.get(path)
        if not replay:
            continue
        for point in replay["series"]:
            session.add(
                DispatchStep(
                    run_id=identifier,
                    path=path,
                    detail=point,
                    **{
                        k: point[k]
                        for k in (
                            "hour_index",
                            "generation_kwh",
                            "price_krw_kwh",
                            "charge_kwh",
                            "discharge_kwh",
                            "soc_pct",
                        )
                    },
                )
            )
    session.add(
        ForecastDistribution(
            id=str(uuid4()),
            ess_run_id=identifier,
            forecast_id=run.forecast_id,
            created_at=utcnow(),
            document=result["distribution"],
        )
    )
    session.add(
        ActualComparison(
            id=str(uuid4()),
            ess_run_id=identifier,
            forecast_id=run.forecast_id,
            evaluated_at=utcnow(),
            document=result["comparison"],
        )
    )
    run.status = "completed"
    run.finished_at = utcnow()
    run.algorithm = result["algorithm"]
    run.expected_ess_net_krw = result["expected_ess_net_krw"]
    # State and all outputs become visible in one transaction.
    session.commit()


def fail_run(session, identifier, error):
    session.rollback()
    row = session.get(OptimizationRun, identifier)
    if row and row.status == "running":
        row.status = "failed"
        row.finished_at = utcnow()
        row.error = type(error).__name__ + ": " + str(error)[:900]
        session.commit()


def run_detail(session, identifier):
    row = session.get(OptimizationRun, identifier)
    if row is None:
        return None
    result = {
        "id": row.id,
        "status": row.status,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
        "forecast_id": row.forecast_id,
        "error": row.error,
        "algorithm": row.algorithm,
    }
    if row.status == "completed":
        result["steps"] = [
            {"path": step.path, **step.detail}
            for step in session.scalars(
                select(DispatchStep)
                .where(DispatchStep.run_id == identifier)
                .order_by(DispatchStep.path, DispatchStep.hour_index)
            )
        ]
        result["distribution"] = session.scalar(
            select(ForecastDistribution.document).where(ForecastDistribution.ess_run_id == identifier)
        )
        result["comparison"] = session.scalar(
            select(ActualComparison.document).where(ActualComparison.ess_run_id == identifier)
        )
    return result
