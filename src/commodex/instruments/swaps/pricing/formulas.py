"""Price formulas built on the shared expression engine.

A formula price is ``P = constant + sum(term_i)``, where each term observes
one reference and applies, in this order:

1. a floor and a ceiling on the observed reference price (stated in the
   reference's own units), if the contract has them;
2. a conversion factor with its contractual basis;
3. the slope, which may change at price thresholds (an S-curve): below the
   first threshold the first slope applies, and each band adds its own slope
   for the part of the price inside it, so the price is continuous;
4. the term's weight.

``weight_total`` states what the weights must add up to (1, 100, or
anything the contract says); nothing assumes they add up to one.

The formula is written out as expression text and evaluated by
:func:`~commodex.instruments.payoffs.expressions.evaluation.evaluate_expression`,
so its arithmetic is exact and the text can be audited.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...payoffs.expressions.builder import build_expression
from ...payoffs.expressions.evaluation import evaluate_expression
from ..exceptions import InvalidSwapPriceRuleError

__all__ = [
    "FormulaEvaluation",
    "SlopeBand",
    "TermShape",
    "check_weight_total",
    "evaluate_terms",
    "formula_text",
]


def _number(value, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise InvalidSwapPriceRuleError(f"{name} must be exact (Decimal, int or str), not {type(value).__name__}")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise InvalidSwapPriceRuleError(f"{name} is not a number: {value!r}") from exc
    if not result.is_finite():
        raise InvalidSwapPriceRuleError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class SlopeBand:
    """From ``threshold`` upwards, the price moves with ``slope``."""

    threshold: Decimal
    slope: Decimal

    def __post_init__(self):
        object.__setattr__(self, "threshold", _number(self.threshold, "threshold"))
        object.__setattr__(self, "slope", _number(self.slope, "slope"))


@dataclass(frozen=True, slots=True, kw_only=True)
class TermShape:
    """How one observed reference becomes one term of a formula price.

    ``slope`` applies below the first band; each :class:`SlopeBand` replaces
    it above its threshold. ``floor`` and ``cap`` bound the observed price
    before conversion.
    """

    weight: Decimal = Decimal(1)
    conversion_factor: Decimal = Decimal(1)
    slope: Decimal = Decimal(1)
    bands: tuple[SlopeBand, ...] = ()
    floor: Decimal | None = None
    cap: Decimal | None = None

    def __post_init__(self):
        for name in ("weight", "conversion_factor", "slope"):
            object.__setattr__(self, name, _number(getattr(self, name), name))
        for name in ("floor", "cap"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _number(getattr(self, name), name))
        if self.floor is not None and self.cap is not None and self.floor > self.cap:
            raise InvalidSwapPriceRuleError(f"The floor {self.floor} is above the ceiling {self.cap}")
        object.__setattr__(self, "bands", tuple(self.bands))
        if not all(isinstance(b, SlopeBand) for b in self.bands):
            raise InvalidSwapPriceRuleError("bands holds SlopeBand records")
        thresholds = [b.threshold for b in self.bands]
        if thresholds != sorted(set(thresholds)):
            raise InvalidSwapPriceRuleError("Slope thresholds rise strictly from one band to the next")

    @property
    def shaped(self) -> bool:
        return bool(self.bands) or self.slope != 1 or self.floor is not None or self.cap is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class FormulaEvaluation:
    """A formula price, the expression that produced it and each term's contribution."""

    value: Decimal
    expression: str
    contributions: tuple[Decimal, ...]
    bounded: tuple[Decimal, ...]  # each observed price after its floor and ceiling


def check_weight_total(weights: Sequence[Decimal], weight_total: Decimal | None) -> None:
    """Refuse weights that do not add up to the stated total."""
    if weight_total is None:
        return
    total = sum(weights, Decimal(0))
    if total != weight_total:
        raise InvalidSwapPriceRuleError(f"The weights add up to {total}, not the stated total {weight_total}")


def _bounded(name: str, shape: TermShape, i: int) -> str:
    text = name
    if shape.cap is not None:
        text = f"min({text}, cap{i})"
    if shape.floor is not None:
        text = f"max({text}, floor{i})"
    return text


def _term(shape: TermShape, i: int) -> tuple[str, dict[str, Decimal]]:
    params: dict[str, Decimal] = {f"w{i}": shape.weight, f"k{i}": shape.conversion_factor,
                                  f"s{i}_0": shape.slope}
    if shape.cap is not None:
        params[f"cap{i}"] = shape.cap
    if shape.floor is not None:
        params[f"floor{i}"] = shape.floor
    x = f"(k{i} * {_bounded(f'x{i}', shape, i)})"
    if not shape.bands:
        return f"w{i} * s{i}_0 * {x}", params
    pieces = [f"s{i}_0 * min({x}, t{i}_1)"]
    for j, band in enumerate(shape.bands, start=1):
        params[f"t{i}_{j}"] = band.threshold
        params[f"s{i}_{j}"] = band.slope
        upper = f"t{i}_{j + 1}" if j < len(shape.bands) else None
        part = f"max({x} - t{i}_{j}, 0)" if upper is None else f"max(min({x}, {upper}) - t{i}_{j}, 0)"
        pieces.append(f"s{i}_{j} * {part}")
    # below the first threshold the base slope applies; a price below it contributes s0 x price
    return f"w{i} * ({' + '.join(pieces)})", params


def formula_text(shapes: Sequence[TermShape]) -> tuple[str, dict[str, Decimal]]:
    """The expression text of ``constant + sum(term_i)`` and its parameters (observations are ``x0``, ``x1``...)."""
    terms, params = [], {}
    for i, shape in enumerate(shapes):
        text, p = _term(shape, i)
        terms.append(text)
        params.update(p)
    return " + ".join(["constant", *terms]), params


def evaluate_terms(shapes: Sequence[TermShape], observed: Sequence[Decimal], *,
                   constant: Decimal = Decimal(0)) -> FormulaEvaluation:
    """Evaluate ``constant + sum(term_i)`` on the observed reference prices, through the expression engine."""
    shapes, observed = tuple(shapes), tuple(observed)
    if len(shapes) != len(observed):
        raise InvalidSwapPriceRuleError("Give one observed price per formula term")
    text, params = formula_text(shapes)
    params["constant"] = _number(constant, "constant")
    names = [f"x{i}" for i in range(len(shapes))]
    observations: Mapping[str, Decimal] = dict(zip(names, observed, strict=True))
    node = build_expression(text, observable_names=names, parameter_names=list(params))
    value = evaluate_expression(node, parameters=params, observations=observations).value
    contributions, bounded = [], []
    for i, (shape, x) in enumerate(zip(shapes, observed, strict=True)):
        one, p = _term(shape, i)
        part = evaluate_expression(build_expression(one, observable_names=[f"x{i}"], parameter_names=list(p)),
                                   parameters=p, observations={f"x{i}": x}).value
        contributions.append(part)
        limited = x if shape.cap is None else min(x, shape.cap)
        bounded.append(limited if shape.floor is None else max(limited, shape.floor))
    return FormulaEvaluation(value=value, expression=text, contributions=tuple(contributions),
                             bounded=tuple(bounded))
