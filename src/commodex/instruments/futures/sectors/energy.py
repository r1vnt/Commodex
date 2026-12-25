"""Energy futures: crude oil, refined products, coal, LNG and biofuels.

Natural gas and electricity are in :mod:`.power_and_gas`. Every value here
(grades, differentials, densities, seasonal windows, energy bases,
certificate schemes) is configuration supplied by the user.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...base.references import BenchmarkReference
from ..delivery.adjustments import DeliveryAdjustmentTerms
from ..enums import ContractVariant, FinalPriceSource
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..types import exact_decimal
from .common import (
    ConvertedQuantity,
    Measurement,
    PhysicalFactor,
    QualityLimit,
    QualityResult,
    SectorContract,
    check_quality,
    convert_quantity,
    names,
    table,
    text,
    unit_factor,
)

__all__ = [
    "BiofuelFuture",
    "CertificateCheck",
    "CertificateReference",
    "CoalFuture",
    "CrudeOilFuture",
    "DeliveryMode",
    "LngFuture",
    "QuotationBasis",
    "RefinedProductFuture",
    "SeasonalGrade",
    "quotation_basis",
]


def _check_index(contract: SectorContract, index: BenchmarkReference | None, why: str) -> None:
    if index is None:
        contract._fail(f"{why} names its index")
    if not isinstance(index, BenchmarkReference):
        contract._fail("index is a BenchmarkReference")
    observable = contract.contract.settlement_terms.final_price.observable_id
    if observable is not None and observable != index.benchmark_id:
        contract._fail(f"the final price observes {observable}, not the stated index {index.benchmark_id}")


# -- crude oil ------------------------------------------------------------------

class DeliveryMode(StrEnum):
    PIPELINE = "pipeline"
    TERMINAL = "terminal"


@dataclass(frozen=True, slots=True, kw_only=True)
class CrudeOilFuture(SectorContract):
    """Crude oil: pipeline or terminal delivery with grade differentials, or cash-settled against an index.

    ``grade_differentials`` are per-unit premiums or discounts in quoted
    price units for each deliverable grade; they feed the generic delivery
    invoice through :meth:`adjustment_terms`.
    """

    sector: ClassVar[str] = "crude oil"

    delivery_mode: DeliveryMode | None = None
    delivery_points: frozenset[str] = frozenset()  # pipelines or terminals among the contract's locations
    grade_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    differential_source: str = ""
    index: BenchmarkReference | None = None  # the cash-settled variant's index

    def _check(self) -> None:
        object.__setattr__(self, "delivery_points", names(self.delivery_points, "delivery_points"))
        object.__setattr__(self, "grade_differentials", table(self.grade_differentials, "grade differential"))
        if self.deliverable:
            self._require_deliverable("Crude delivery")
            if self.delivery_mode is None:
                self._fail("a deliverable crude contract states pipeline or terminal delivery")
            object.__setattr__(self, "delivery_mode", DeliveryMode(self.delivery_mode))
            self._require_known_locations(self.delivery_points, "delivery_points")
            self._require_known_grades(self.grade_differentials, "grade_differentials")
            if self.grade_differentials and not self.differential_source.strip():
                self._fail("grade differentials name their source")
        else:
            if self.delivery_mode is not None or self.delivery_points or self.grade_differentials:
                self._fail("a cash-settled contract has no delivery mode, points or grade differentials")
            self._require_final_price("A cash-settled crude contract", FinalPriceSource.INDEX_FIXING,
                                      FinalPriceSource.PERIOD_AVERAGE)
            _check_index(self, self.index, "A cash-settled crude contract")

    def grade_differential(self, grade: str) -> Decimal | None:
        """The stated differential for ``grade``; ``None`` when none is stated (not zero)."""
        return self.grade_differentials.get(grade)

    def adjustment_terms(self) -> DeliveryAdjustmentTerms:
        return DeliveryAdjustmentTerms(grade_differentials=self.grade_differentials,
                                       source=self.differential_source or "contract terms")


# -- refined products -------------------------------------------------------

class QuotationBasis(StrEnum):
    VOLUME = "volume"  # per gallon, barrel, cubic metre
    MASS = "mass"  # per tonne


def quotation_basis(unit: str) -> QuotationBasis:
    """Whether ``unit`` measures volume or mass."""
    for reference, basis in (("t", QuotationBasis.MASS), ("m3", QuotationBasis.VOLUME)):
        try:
            unit_factor(unit, reference)
        except InvalidFuturesQuantityError:
            continue
        return basis
    raise FuturesValidationError(f"{unit!r} is neither a volume nor a mass unit")


@dataclass(frozen=True, slots=True, kw_only=True)
class SeasonalGrade:
    """The grade deliverable from ``start`` to ``end`` (month, day), inclusive; may wrap the year end."""

    grade_id: str
    start: tuple[int, int]
    end: tuple[int, int]
    source: str = "contract specification"

    def __post_init__(self):
        object.__setattr__(self, "grade_id", text(self.grade_id, "grade_id"))
        for name in ("start", "end"):
            month, day = getattr(self, name)
            try:
                date(2000, month, day)  # a leap year accepts 29 February
            except (TypeError, ValueError) as error:
                raise FuturesValidationError(f"{name} is a (month, day) pair") from error
            object.__setattr__(self, name, (month, day))

    def applies_on(self, day: date) -> bool:
        key = (day.month, day.day)
        if self.start <= self.end:
            return self.start <= key <= self.end
        return key >= self.start or key <= self.end


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinedProductFuture(SectorContract):
    """Refined products: per-gallon or per-tonne quotation, seasonal grades, stated density.

    A volume-to-mass conversion uses only the stated ``density``; it is
    never assumed.
    """

    sector: ClassVar[str] = "refined products"

    product: str
    seasonal_grades: tuple[SeasonalGrade, ...] = ()
    density: PhysicalFactor | None = None
    quality_limits: tuple[QualityLimit, ...] = ()
    full_year: bool = False  # True: the seasons must cover every day of the year

    def _check(self) -> None:
        object.__setattr__(self, "product", text(self.product, "product"))
        quotation_basis(self.contract.economics.quote_quantity_unit)  # per gallon or per tonne, never other
        grades = tuple(self.seasonal_grades)
        object.__setattr__(self, "seasonal_grades", grades)
        self._require_known_grades((g.grade_id for g in grades), "seasonal_grades")
        for day in (date.fromordinal(date(2000, 1, 1).toordinal() + n) for n in range(366)):  # a leap year
            applying = [g.grade_id for g in grades if g.applies_on(day)]
            if len(applying) > 1:
                self._fail(f"seasonal grades {', '.join(applying)} overlap on {day:%d %B}")
            if self.full_year and not applying:
                self._fail(f"no seasonal grade covers {day:%d %B}")
        if self.density is not None:
            if not isinstance(self.density, PhysicalFactor):
                self._fail("density is a PhysicalFactor")
            kinds = {quotation_basis(self.density.from_unit), quotation_basis(self.density.to_unit)}
            if kinds != {QuotationBasis.MASS, QuotationBasis.VOLUME}:
                self._fail("density converts between a volume and a mass")
        object.__setattr__(self, "quality_limits", tuple(self.quality_limits))

    @property
    def basis(self) -> QuotationBasis:
        return quotation_basis(self.contract.economics.quote_quantity_unit)

    def grade_on(self, day: date) -> str | None:
        """The seasonal grade deliverable on ``day``; ``None`` outside every stated season."""
        for grade in self.seasonal_grades:
            if grade.applies_on(day):
                return grade.grade_id
        return None

    def require_grade_on(self, day: date) -> str:
        """The seasonal grade deliverable on ``day``; an error outside every stated season."""
        grade = self.grade_on(day)
        if grade is None:
            raise FuturesValidationError(f"{self.instrument_id}: no seasonal grade is stated for {day}")
        return grade

    def convert(self, quantity, from_unit: str, to_unit: str) -> ConvertedQuantity:
        """Convert a quantity; across volume and mass only with the stated density."""
        return convert_quantity(quantity, from_unit, to_unit, (self.density,) if self.density else ())

    def check_quality(self, measurements: Iterable[Measurement]) -> QualityResult:
        return check_quality(self.quality_limits, measurements)


# -- coal and LNG ---------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class _IndexAverageEnergy(SectorContract):
    """Index-average final settlement with an optional energy basis."""

    index: BenchmarkReference
    energy_basis: PhysicalFactor | None = None  # e.g. 6000 kcal/kg NAR, or MMBtu per tonne

    def _check(self) -> None:
        self._require_final_price(f"A {self.sector} contract", FinalPriceSource.PERIOD_AVERAGE)
        if self.contract.variant(ContractVariant.AVERAGE_PRICE) is None:
            self._fail("index-average settlement needs averaging rules")
        _check_index(self, self.index, f"A {self.sector} contract")
        if self.energy_basis is not None and not isinstance(self.energy_basis, PhysicalFactor):
            self._fail("energy_basis is a PhysicalFactor")

    def energy_per_contract(self) -> ConvertedQuantity:
        """Energy in one contract, on the stated energy basis."""
        if self.energy_basis is None:
            raise FuturesValidationError(f"{self.instrument_id} states no energy basis")
        economics = self.contract.economics
        return convert_quantity(economics.contract_size, economics.size_unit, self.energy_basis.to_unit,
                                (self.energy_basis,))


@dataclass(frozen=True, slots=True, kw_only=True)
class CoalFuture(_IndexAverageEnergy):
    sector: ClassVar[str] = "coal"


@dataclass(frozen=True, slots=True, kw_only=True)
class LngFuture(_IndexAverageEnergy):
    sector: ClassVar[str] = "LNG"


# -- biofuels -------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateReference:
    """A sustainability or origin certificate covering part of a delivery."""

    scheme: str
    certificate_id: str
    quantity: Decimal
    unit: str

    def __post_init__(self):
        for name in ("scheme", "certificate_id", "unit"):
            object.__setattr__(self, name, text(getattr(self, name), name))
        object.__setattr__(self, "quantity", exact_decimal(self.quantity, "quantity", positive=True,
                                                           allow_zero=False))


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateCheck:
    required: Decimal
    covered: Decimal
    rejected: tuple[tuple[str, str], ...] = ()  # (certificate id, reason)

    @property
    def shortfall(self) -> Decimal:
        return max(self.required - self.covered, Decimal(0))

    @property
    def satisfied(self) -> bool:
        return self.shortfall == 0


@dataclass(frozen=True, slots=True, kw_only=True)
class BiofuelFuture(SectorContract):
    """Biofuels: a product specification and the certificates a delivery must carry."""

    sector: ClassVar[str] = "biofuels"

    product_specification: str  # e.g. a named fuel standard, as configured
    certificate_schemes: frozenset[str] = frozenset()
    requires_certificates: bool = False

    def _check(self) -> None:
        object.__setattr__(self, "product_specification", text(self.product_specification,
                                                               "product_specification"))
        object.__setattr__(self, "certificate_schemes", names(self.certificate_schemes, "certificate_schemes"))
        if self.requires_certificates:
            self._require_deliverable("Certificate-backed delivery")
            if not self.certificate_schemes:
                self._fail("required certificates name the accepted schemes")

    def check_certificates(self, certificates: Iterable[CertificateReference], *, quantity,
                           unit: str) -> CertificateCheck:
        """Whether accepted certificates cover ``quantity``; units are never converted silently."""
        required = exact_decimal(quantity, "quantity", positive=True, allow_zero=False)
        covered, rejected, seen = Decimal(0), [], set()
        for cert in certificates:
            if cert.certificate_id in seen:
                rejected.append((cert.certificate_id, "duplicate certificate"))
                continue
            seen.add(cert.certificate_id)
            if self.certificate_schemes and cert.scheme not in self.certificate_schemes:
                rejected.append((cert.certificate_id, f"scheme {cert.scheme} is not accepted"))
            elif cert.unit != unit:
                rejected.append((cert.certificate_id, f"stated in {cert.unit}, delivery in {unit}"))
            else:
                covered += cert.quantity
        return CertificateCheck(required=required if self.requires_certificates else Decimal(0),
                                covered=covered, rejected=tuple(rejected))
