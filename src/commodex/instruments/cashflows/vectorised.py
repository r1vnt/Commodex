"""Explicit-axis vectorised scenario and portfolio cashflow tensors preserving missing and conditional masks."""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from .amounts import ConditionalAmount
from .base import CashFlow
from .enums import AmountCertainty
from .identifiers import CurrencyCode
from .references import PartyReference

__all__ = (
    "NumericalPrecisionMode",
    "AxisReductionResult",
    "VectorisedCashFlowTensor",
    "vectorise_scenario_cashflows",
)

_ZERO = Decimal("0")


class NumericalPrecisionMode(StrEnum):
    """Numerical representation for vectorised scenario and portfolio calculations."""

    EXACT_DECIMAL = "exact_decimal"
    FLOAT64 = "float64"


@dataclass(frozen=True, kw_only=True)
class AxisReductionResult:
    """Result of summing a :class:`VectorisedCashFlowTensor` across one explicit named axis."""

    reduced_axis: str
    remaining_axes: tuple[str, ...]
    axis_labels: Mapping[str, tuple[str, ...]]
    currency: CurrencyCode
    precision_mode: NumericalPrecisionMode
    skip_missing: bool
    values: tuple[tuple[Any, ...], ...]
    valid_mask: tuple[tuple[bool, ...], ...]
    missing_mask: tuple[tuple[bool, ...], ...]
    excluded_missing_counts: tuple[tuple[int, ...], ...]


@dataclass(frozen=True, kw_only=True)
class VectorisedCashFlowTensor:
    """3-D explicit-axis cashflow tensor ``[instrument, cashflow, scenario]`` with strict missing & conditional masks.

    Missing values NEVER become zero:
    - In ``EXACT_DECIMAL`` mode, missing entries store ``None`` with ``missing_mask=True`` and ``valid_mask=False``.
    - In ``FLOAT64`` mode, missing entries store ``math.nan`` with ``missing_mask=True`` and ``valid_mask=False``.
    """

    axes: tuple[str, str, str]
    axis_labels: Mapping[str, tuple[str, ...]]
    currency: CurrencyCode
    precision_mode: NumericalPrecisionMode
    values: tuple[tuple[tuple[Any, ...], ...], ...]
    valid_mask: tuple[tuple[tuple[bool, ...], ...], ...]
    missing_mask: tuple[tuple[tuple[bool, ...], ...], ...]
    conditional_mask: tuple[tuple[tuple[bool, ...], ...], ...]

    @property
    def shape(self) -> tuple[int, int, int]:
        return (
            len(self.axis_labels[self.axes[0]]),
            len(self.axis_labels[self.axes[1]]),
            len(self.axis_labels[self.axes[2]]),
        )

    def value_at(self, instrument_id: str, cashflow_id: str, scenario_id: str) -> Any:
        i = self.axis_labels["instrument"].index(instrument_id)
        c = self.axis_labels["cashflow"].index(cashflow_id)
        s = self.axis_labels["scenario"].index(scenario_id)
        return self.values[i][c][s]

    def is_missing(self, instrument_id: str, cashflow_id: str, scenario_id: str) -> bool:
        i = self.axis_labels["instrument"].index(instrument_id)
        c = self.axis_labels["cashflow"].index(cashflow_id)
        s = self.axis_labels["scenario"].index(scenario_id)
        return self.missing_mask[i][c][s]

    def is_conditional(self, instrument_id: str, cashflow_id: str, scenario_id: str) -> bool:
        i = self.axis_labels["instrument"].index(instrument_id)
        c = self.axis_labels["cashflow"].index(cashflow_id)
        s = self.axis_labels["scenario"].index(scenario_id)
        return self.conditional_mask[i][c][s]

    def sum_over_axis(self, axis: str, *, skip_missing: bool = False) -> AxisReductionResult:
        """Sum over ``instrument``, ``cashflow``, or ``scenario``.

        When ``skip_missing=False`` (default), any missing entry propagates missingness (``None`` or ``NaN``)
        rather than silently turning missing values into zero.
        """
        if axis not in self.axes:
            raise ValueError(f"Unknown axis {axis!r}; expected one of {self.axes}")
        ax_idx = self.axes.index(axis)
        rem_axes = tuple(a for a in self.axes if a != axis)
        dim0 = len(self.axis_labels[rem_axes[0]])
        dim1 = len(self.axis_labels[rem_axes[1]])
        dim_r = len(self.axis_labels[axis])

        out_vals: list[tuple[Any, ...]] = []
        out_valid: list[tuple[bool, ...]] = []
        out_miss: list[tuple[bool, ...]] = []
        out_excl: list[tuple[int, ...]] = []

        for r0 in range(dim0):
            row_v: list[Any] = []
            row_ok: list[bool] = []
            row_m: list[bool] = []
            row_e: list[int] = []
            for r1 in range(dim1):
                acc: Any = _ZERO if self.precision_mode is NumericalPrecisionMode.EXACT_DECIMAL else 0.0
                missing_cnt = 0
                valid_cnt = 0
                for k in range(dim_r):
                    if ax_idx == 0:
                        i, c, s = k, r0, r1
                    elif ax_idx == 1:
                        i, c, s = r0, k, r1
                    else:
                        i, c, s = r0, r1, k
                    if self.missing_mask[i][c][s]:
                        missing_cnt += 1
                    else:
                        acc = acc + self.values[i][c][s]
                        valid_cnt += 1

                if missing_cnt > 0 and not skip_missing:
                    row_v.append(None if self.precision_mode is NumericalPrecisionMode.EXACT_DECIMAL else math.nan)
                    row_ok.append(False)
                    row_m.append(True)
                    row_e.append(missing_cnt)
                elif valid_cnt == 0 and missing_cnt > 0:
                    row_v.append(None if self.precision_mode is NumericalPrecisionMode.EXACT_DECIMAL else math.nan)
                    row_ok.append(False)
                    row_m.append(True)
                    row_e.append(missing_cnt)
                else:
                    row_v.append(acc)
                    row_ok.append(True)
                    row_m.append(False)
                    row_e.append(missing_cnt)
            out_vals.append(tuple(row_v))
            out_valid.append(tuple(row_ok))
            out_miss.append(tuple(row_m))
            out_excl.append(tuple(row_e))

        rem_labels = MappingProxyType({a: self.axis_labels[a] for a in rem_axes})
        return AxisReductionResult(
            reduced_axis=axis,
            remaining_axes=rem_axes,
            axis_labels=rem_labels,
            currency=self.currency,
            precision_mode=self.precision_mode,
            skip_missing=skip_missing,
            values=tuple(out_vals),
            valid_mask=tuple(out_valid),
            missing_mask=tuple(out_miss),
            excluded_missing_counts=tuple(out_excl),
        )

    def to_numpy(self) -> tuple[Any, Any, Any, Any]:
        """Convert to ``(values, valid_mask, missing_mask, conditional_mask)`` NumPy ndarrays (optional ``numpy``)."""
        try:
            np = importlib.import_module("numpy")
        except ImportError as exc:  # pragma: no cover
            raise ImportError("Optional dependency 'numpy' is required for to_numpy()") from exc

        dtype = np.float64 if self.precision_mode is NumericalPrecisionMode.FLOAT64 else object
        return (
            np.array(self.values, dtype=dtype),
            np.array(self.valid_mask, dtype=bool),
            np.array(self.missing_mask, dtype=bool),
            np.array(self.conditional_mask, dtype=bool),
        )


def vectorise_scenario_cashflows(
    scenario_cashflows: Mapping[str, Sequence[CashFlow]],
    *,
    currency: CurrencyCode | str,
    precision_mode: NumericalPrecisionMode = NumericalPrecisionMode.FLOAT64,
    perspective_party: PartyReference | str | None = None,
) -> VectorisedCashFlowTensor:
    """Build an explicit ``[instrument, cashflow, scenario]`` tensor preserving missing and conditional masks.

    Rejects mixed currencies so incompatible currencies are never silently aggregated into one array.
    """
    if not scenario_cashflows:
        raise ValueError("scenario_cashflows must contain at least one scenario")
    ccy = currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency))
    pm = (
        precision_mode
        if isinstance(precision_mode, NumericalPrecisionMode)
        else NumericalPrecisionMode(str(precision_mode))
    )

    scenario_ids = tuple(scenario_cashflows.keys())
    inst_set: dict[str, None] = {}
    cf_set: dict[str, None] = {}
    lookup: dict[tuple[str, str, str], CashFlow] = {}

    for sid, cfs in scenario_cashflows.items():
        for cf in cfs:
            if cf.currency != ccy:
                raise ValueError(
                    f"CashFlow {cf.cashflow_id} in scenario {sid!r} has currency {cf.currency} != target {ccy}; "
                    "explicitly convert currencies before vectorising"
                )
            iid = str(cf.instrument_id)
            cid = str(cf.cashflow_id)
            inst_set[iid] = None
            cf_set[cid] = None
            lookup[(iid, cid, sid)] = cf

    instrument_ids = tuple(sorted(inst_set.keys()))
    cashflow_ids = tuple(sorted(cf_set.keys()))

    missing_sentinel: Any = None if pm is NumericalPrecisionMode.EXACT_DECIMAL else math.nan
    values_3d: list[tuple[tuple[Any, ...], ...]] = []
    valid_3d: list[tuple[tuple[bool, ...], ...]] = []
    miss_3d: list[tuple[tuple[bool, ...], ...]] = []
    cond_3d: list[tuple[tuple[bool, ...], ...]] = []

    for iid in instrument_ids:
        vals_2d: list[tuple[Any, ...]] = []
        val_2d: list[tuple[bool, ...]] = []
        mis_2d: list[tuple[bool, ...]] = []
        cnd_2d: list[tuple[bool, ...]] = []
        for cid in cashflow_ids:
            vals_1d: list[Any] = []
            val_1d: list[bool] = []
            mis_1d: list[bool] = []
            cnd_1d: list[bool] = []
            for sid in scenario_ids:
                cf = lookup.get((iid, cid, sid))
                if cf is None:
                    vals_1d.append(missing_sentinel)
                    val_1d.append(False)
                    mis_1d.append(True)
                    cnd_1d.append(False)
                    continue

                is_cond = (
                    isinstance(cf.amount, ConditionalAmount)
                    or cf.amount.certainty in {AmountCertainty.CONDITIONAL, AmountCertainty.CONTINGENT}
                )
                signed = (
                    cf.signed_amount_for_party(perspective_party)
                    if (perspective_party is not None and cf.payer is not None and cf.receiver is not None)
                    else cf.signed_amount
                )
                if signed is None:
                    vals_1d.append(missing_sentinel)
                    val_1d.append(False)
                    mis_1d.append(True)
                    cnd_1d.append(is_cond)
                else:
                    vals_1d.append(signed if pm is NumericalPrecisionMode.EXACT_DECIMAL else float(signed))
                    val_1d.append(True)
                    mis_1d.append(False)
                    cnd_1d.append(is_cond)
            vals_2d.append(tuple(vals_1d))
            val_2d.append(tuple(val_1d))
            mis_2d.append(tuple(mis_1d))
            cnd_2d.append(tuple(cnd_1d))
        values_3d.append(tuple(vals_2d))
        valid_3d.append(tuple(val_2d))
        miss_3d.append(tuple(mis_2d))
        cond_3d.append(tuple(cnd_2d))

    return VectorisedCashFlowTensor(
        axes=("instrument", "cashflow", "scenario"),
        axis_labels=MappingProxyType(
            {
                "instrument": instrument_ids,
                "cashflow": cashflow_ids,
                "scenario": scenario_ids,
            }
        ),
        currency=ccy,
        precision_mode=pm,
        values=tuple(values_3d),
        valid_mask=tuple(valid_3d),
        missing_mask=tuple(miss_3d),
        conditional_mask=tuple(cond_3d),
    )
