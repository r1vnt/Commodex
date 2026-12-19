"""Immutable shared types, vocabularies, and validation helpers for logistics observables (Section 22).

Only externally supplied logistical events and measurements are represented here.
Live vessel tracking, routing, and voyage optimisation are intentionally excluded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "TransportMode",
    "LogisticsEventKind",
    "CargoMeasurementBasis",
    "PortCallPhase",
    "LaytimeBasis",
    "WaitingReason",
    "VoyageDurationBasis",
    "DistanceBasis",
    "TransportCostCategory",
    "BunkerFuelGrade",
    "BunkerConsumptionPhase",
    "BillOfLadingStatus",
    "CustodyTransferBasis",
    "LogisticsObservation",
)

_ZERO = Decimal("0")


class TransportMode(StrEnum):
    """Mode of physical commodity transport."""

    MARITIME = "maritime"
    BARGE = "barge"
    PIPELINE = "pipeline"
    RAIL = "rail"
    TRUCK = "truck"
    MULTIMODAL = "multimodal"
    OTHER = "other"


class LogisticsEventKind(StrEnum):
    """Externally supplied physical logistics lifecycle event categories (Section 22.1)."""

    ARRIVAL = "arrival"
    DEPARTURE = "departure"
    NOR_TENDERED = "nor_tendered"
    NOR_ACCEPTED = "nor_accepted"
    BERTHING = "berthing"
    LOADING_COMMENCEMENT = "loading_commencement"
    LOADING_COMPLETION = "loading_completion"
    DISCHARGE_COMMENCEMENT = "discharge_commencement"
    DISCHARGE_COMPLETION = "discharge_completion"
    BILL_OF_LADING_ISSUED = "bill_of_lading_issued"
    CUSTODY_TRANSFER = "custody_transfer"
    PORT_CALL = "port_call"
    TERMINAL_EVENT = "terminal_event"
    CUSTOM = "custom"


class CargoMeasurementBasis(StrEnum):
    """Physical basis on which cargo quantity was measured."""

    SHORE_TANK = "shore_tank"
    VESSEL_ULLAGE = "vessel_ullage"
    METERED = "metered"
    DRAFT_SURVEY = "draft_survey"
    WEIGHBRIDGE = "weighbridge"
    BILL_OF_LADING = "bill_of_lading"
    OUTTURN = "outturn"
    CUSTOM = "custom"


class PortCallPhase(StrEnum):
    """Observed operational phase of a port call."""

    APPROACH = "approach"
    ANCHORAGE = "anchorage"
    BERTHED = "berthed"
    LOADING = "loading"
    DISCHARGING = "discharging"
    BUNKERING = "bunkering"
    WAITING = "waiting"
    DEPARTED = "departed"


class LaytimeBasis(StrEnum):
    """Charterparty laytime counting convention reference."""

    SHINC = "shinc"  # Sundays and holidays included
    SHEX = "shex"  # Sundays and holidays excluded
    WWD = "wwd"  # Weather working days
    RUNNING_HOURS = "running_hours"
    REVERSIBLE = "reversible"
    NON_REVERSIBLE = "non_reversible"
    CUSTOM = "custom"


class WaitingReason(StrEnum):
    """Externally reported cause of waiting or delay time."""

    BERTH_CONGESTION = "berth_congestion"
    WEATHER = "weather"
    TIDE_OR_DRAFT = "tide_or_draft"
    CANAL_TRANSIT = "canal_transit"
    DOCUMENTATION = "documentation"
    CARGO_AVAILABILITY = "cargo_availability"
    CUSTOMS_OR_INSPECTION = "customs_or_inspection"
    TERMINAL_CONSTRAINT = "terminal_constraint"
    CHARTERER_ORDERS = "charterer_orders"
    OTHER = "other"


class VoyageDurationBasis(StrEnum):
    """Boundary definition for an observed voyage duration."""

    SEA_PASSAGE = "sea_passage"
    PORT_TO_PORT = "port_to_port"
    BERTH_TO_BERTH = "berth_to_berth"
    NOR_TO_DISCHARGE_COMPLETION = "nor_to_discharge_completion"
    CUSTOM = "custom"


class DistanceBasis(StrEnum):
    """Basis of an externally supplied voyage distance measurement."""

    ACTUAL_STEAMED = "actual_steamed"
    CHARTERPARTY_TABLE = "charterparty_table"
    CANAL_ADJUSTED = "canal_adjusted"
    GREAT_CIRCLE_REPORTED = "great_circle_reported"
    PIPELINE_SEGMENT = "pipeline_segment"
    RAIL_CORRIDOR = "rail_corridor"
    CUSTOM = "custom"


class TransportCostCategory(StrEnum):
    """Commercial category of an externally supplied transport cost observation."""

    FREIGHT = "freight"
    WORLD_SCALE = "world_scale"
    DEMURRAGE = "demurrage"
    DESPATCH = "despatch"
    PORT_CHARGES = "port_charges"
    CANAL_TOLLS = "canal_tolls"
    BUNKER_SURCHARGE = "bunker_surcharge"
    WAR_RISK_INSURANCE = "war_risk_insurance"
    PIPELINE_TARIFF = "pipeline_tariff"
    RAIL_TARIFF = "rail_tariff"
    TRUCKING_TARIFF = "trucking_tariff"
    TERMINAL_HANDLING = "terminal_handling"
    LIGHTERING = "lightering"
    OTHER = "other"


class BunkerFuelGrade(StrEnum):
    """Marine/transport fuel grade classification."""

    VLSFO = "vlsfo"
    HSFO = "hsfo"
    ULSFO = "ulsfo"
    MGO = "mgo"
    MDO = "mdo"
    LNG = "lng"
    METHANOL = "methanol"
    BIOFUEL = "biofuel"
    DIESEL = "diesel"
    OTHER = "other"


class BunkerConsumptionPhase(StrEnum):
    """Operational phase during which fuel was consumed."""

    LADEN_STEAMING = "laden_steaming"
    BALLAST_STEAMING = "ballast_steaming"
    IN_PORT_IDLE = "in_port_idle"
    IN_PORT_WORKING = "in_port_working"
    ANCHORAGE_WAITING = "anchorage_waiting"
    TOTAL_VOYAGE = "total_voyage"


class BillOfLadingStatus(StrEnum):
    """Documentary status of a bill of lading."""

    CLEAN = "clean"
    CLAUSED = "claused"
    PROVISIONAL = "provisional"
    SWITCHED = "switched"
    SURRENDERED = "surrendered"
    ACCOMPLISHED = "accomplished"


class CustodyTransferBasis(StrEnum):
    """Contractual point/basis of physical custody, title, or risk transfer."""

    SHIP_FLANGE = "ship_flange"
    SHORE_FLANGE = "shore_flange"
    VESSEL_RAIL = "vessel_rail"
    EX_TANK = "ex_tank"
    IN_TANK = "in_tank"
    FOB = "fob"
    CFR = "cfr"
    CIF = "cif"
    DES = "des"
    DAP = "dap"
    DDP = "ddp"
    PIPELINE_METERING_POINT = "pipeline_metering_point"
    RAIL_TERMINAL = "rail_terminal"
    CUSTOM = "custom"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _req_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    return _req_date(value, name)


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _normalize_currency(code: str, name: str = "currency") -> str:
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


@dataclass(frozen=True, slots=True, kw_only=True)
class LogisticsObservation:
    """Common immutable base payload for externally supplied logistics event records."""

    observation_id: str
    shipment_id: str
    event_kind: LogisticsEventKind | str = LogisticsEventKind.CUSTOM
    transport_mode: TransportMode | str = TransportMode.MARITIME
    event_timestamp: datetime | None = None
    event_date: date | None = None
    location_reference: str | None = None
    vessel_reference: str | None = None
    cargo_reference: str | None = None
    contract_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(
            self,
            "event_kind",
            self.event_kind if isinstance(self.event_kind, LogisticsEventKind) else LogisticsEventKind(str(self.event_kind)),
        )
        object.__setattr__(
            self,
            "transport_mode",
            self.transport_mode if isinstance(self.transport_mode, TransportMode) else TransportMode(str(self.transport_mode)),
        )
        object.__setattr__(self, "event_timestamp", _opt_utc(self.event_timestamp, "event_timestamp"))
        object.__setattr__(self, "event_date", _opt_date(self.event_date, "event_date"))
        object.__setattr__(self, "location_reference", _opt_text(self.location_reference, "location_reference"))
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
        object.__setattr__(self, "cargo_reference", _opt_text(self.cargo_reference, "cargo_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
