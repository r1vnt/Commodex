"""Volatility quotation convention compatibility checks preventing silent convention mixing (Section 14.1)."""

from __future__ import annotations

from .enums import VolatilityModelConvention
from .types import VolatilityObservation, VolatilityQuotationConvention

__all__ = (
    "VolatilityQuotationConvention",
    "ensure_compatible_volatility_conventions",
)


def ensure_compatible_volatility_conventions(
    first: VolatilityObservation,
    second: VolatilityObservation,
    *,
    require_same_scale: bool = True,
    require_same_annualisation: bool = True,
) -> None:
    """Raise ``ValueError`` if two volatility observations use incompatible dimensional conventions.

    Specifically blocks silently mixing NORMAL (price-unit), LOGNORMAL (relative), and
    SHIFTED_LOGNORMAL (or distinct shift displacements).
    """
    if not isinstance(first, VolatilityObservation) or not isinstance(second, VolatilityObservation):
        raise TypeError("first and second must be VolatilityObservation instances")

    if first.model_convention is not second.model_convention:
        raise ValueError(
            f"Cannot combine or convert {first.model_convention.value!r} and "
            f"{second.model_convention.value!r} volatilities without an explicit pricing model and market inputs"
        )
    if (
        first.model_convention is VolatilityModelConvention.SHIFTED_LOGNORMAL
        and first.shift != second.shift
    ):
        raise ValueError(
            f"Incompatible shifted-lognormal displacements ({first.shift} vs {second.shift})"
        )
    if require_same_scale and first.quote_scale is not second.quote_scale:
        raise ValueError(
            f"Incompatible volatility quote scales ({first.quote_scale.value!r} vs {second.quote_scale.value!r})"
        )
    if require_same_annualisation and first.annualisation_basis is not second.annualisation_basis:
        raise ValueError(
            f"Incompatible annualisation bases ({first.annualisation_basis.value!r} vs "
            f"{second.annualisation_basis.value!r})"
        )
    if first.model_convention is VolatilityModelConvention.NORMAL:
        if first.currency != second.currency or first.price_unit != second.price_unit:
            raise ValueError(
                f"Incompatible normal-volatility price units ({first.currency}/{first.price_unit} vs "
                f"{second.currency}/{second.price_unit})"
            )
