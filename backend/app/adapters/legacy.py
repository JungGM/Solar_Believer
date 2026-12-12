"""Reuse map for API/. No network calls or legacy imports at service startup."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from ..contracts import CollectedRecord, ConfigurationRequired
from ..models import Plant, VppMembership, VppPortfolio

KST = ZoneInfo("Asia/Seoul")
UTC = timezone.utc


def sync_koen_plants_to_db(session) -> None:
    """Register the 23 KOEN individual solar generators and 20MW VPP portfolios in DB if missing."""
    from API.koen_collector import KOENSolarCollector

    meta_df = KOENSolarCollector().get_plants_metadata()
    portfolio_specs = {
        "VPP_SOUTH_20MW": ("vpp-south-20mw", "남부권 20MW VPP 포트폴리오", Decimal("20000.000")),
        "VPP_CENTRAL_20MW": ("vpp-central-20mw", "중부·서해권 20MW VPP 포트폴리오", Decimal("20000.000")),
        "VPP_GOHEUNG_63MW": ("vpp-goheung-63mw", "고흥만 수상태양광 VPP 포트폴리오", Decimal("63000.000")),
    }
    portfolio_map: dict[str, int] = {}
    for group_key, (slug, name, target_kw) in portfolio_specs.items():
        existing_p = session.scalar(
            select(VppPortfolio).where(VppPortfolio.slug == slug, VppPortfolio.version == "v1")
        )
        if existing_p is None:
            existing_p = VppPortfolio(
                slug=slug,
                name=name,
                version="v1",
                target_capacity_kw=target_kw,
                is_demo=False,
            )
            session.add(existing_p)
            session.flush()
        portfolio_map[group_key] = existing_p.id

    valid_from = datetime(2022, 1, 1, 0, 0, tzinfo=UTC)
    for _, row in meta_df.iterrows():
        pid = str(row["plant_id"])
        plant = session.get(Plant, pid)
        if plant is None:
            plant = Plant(
                id=pid,
                name=str(row["plant_name"]),
                capacity_kw=Decimal(str(row["capacity_kw"])),
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                smp_zone=str(row["smp_zone"]),
                generation_source="koen_solar",
                is_demo=False,
            )
            session.add(plant)
            session.flush()

        p_id = portfolio_map.get(str(row["vpp_group"]))
        if p_id is not None:
            existing_m = session.scalar(
                select(VppMembership).where(
                    VppMembership.portfolio_id == p_id,
                    VppMembership.plant_id == pid,
                    VppMembership.valid_from == valid_from,
                )
            )
            if existing_m is None:
                session.add(
                    VppMembership(
                        portfolio_id=p_id,
                        plant_id=pid,
                        valid_from=valid_from,
                        valid_to=None,
                    )
                )


class LegacyCollector:
    def __init__(self, api_key: str = ""):
        self.api_key = api_key.strip()

    def collect(self, start: datetime, end: datetime) -> list[CollectedRecord]:
        if not self.api_key:
            raise ConfigurationRequired("Legacy API keys are not configured; see docs/INTEGRATIONS.md.")

        start_kst = start.astimezone(KST) if start.tzinfo else start.replace(tzinfo=UTC).astimezone(KST)
        end_kst = end.astimezone(KST) if end.tzinfo else end.replace(tzinfo=UTC).astimezone(KST)
        s_str = start_kst.strftime("%Y-%m-%d")
        e_str = end_kst.strftime("%Y-%m-%d")
        now_utc = datetime.now(UTC)
        records: list[CollectedRecord] = []

        if self.api_key:
            from API.koen_collector import KOENSolarCollector
            from API.kpx_collector import KPXSMPCollector

            koen_df = KOENSolarCollector(api_key=self.api_key).collect(start_date=s_str, end_date=e_str)
            for _, row in koen_df.iterrows():
                ts_kst = row["timestamp"].to_pydatetime().replace(tzinfo=KST)
                ts_utc = ts_kst.astimezone(UTC)
                plant_id = str(row["plant_id"])
                records.append(
                    CollectedRecord(
                        source="koen_solar",
                        record_key=f"{plant_id}:{ts_utc.isoformat()}",
                        kind="generation",
                        scope_id=plant_id,
                        observed_at=ts_utc,
                        available_at=min(now_utc, ts_utc + timedelta(hours=1)),
                        values={
                            "generation_kwh": float(row["pv_generation_kwh"]),
                            "capacity_kw": float(row["capacity_kw"]),
                        },
                        is_demo=False,
                    )
                )

            smp_df = KPXSMPCollector(api_key=self.api_key).collect(start_date=s_str, end_date=e_str)
            for _, row in smp_df.iterrows():
                ts_kst = row["timestamp"].to_pydatetime().replace(tzinfo=KST)
                ts_utc = ts_kst.astimezone(UTC)
                zone = str(row["smp_zone"])
                records.append(
                    CollectedRecord(
                        source="kpx_smp",
                        record_key=f"market:{zone}:{ts_utc.isoformat()}",
                        kind="market",
                        scope_id=f"market:{zone}",
                        observed_at=ts_utc,
                        available_at=ts_utc,
                        values={"smp_krw_kwh": float(row["smp_krw_kwh"])},
                        is_demo=False,
                    )
                )


        return records


class ExistingModelAdapter:
    def predict(self, features, cutoff):
        raise ConfigurationRequired("No model artifact or feature schema exists in the baseline repository.")




class MonthlyTrainer:
    def train(self, snapshot, cutoff, output_dir):
        raise ConfigurationRequired("Training code, data snapshot and validation policy are pending.")

    def validate(self, candidate, holdout_snapshot):
        raise ConfigurationRequired("Chronological validation policy is pending.")


class UnconfiguredSettlementRule:
    version = "unconfigured"

    def calculate(self, prediction, market):
        raise ConfigurationRequired("Settlement rules are pending; no amounts were calculated.")
