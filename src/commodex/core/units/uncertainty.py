"""Commodex uncertainty implementation and public interfaces."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN
from enum import Enum
from functools import lru_cache
from hashlib import sha256
from types import MappingProxyType
from typing import Any, Final
import json
import math
import pint




# ---------------------------------------------------------------------------
# First-Order Taylor Error Propagation (Independent & Correlated Covariance)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UncertaintyPropagationResult:
    """Detailed first-order Taylor uncertainty breakdown with covariance terms."""

    value: Decimal
    standard_uncertainty: Decimal
    variance: Decimal
    relative_uncertainty: Decimal | None
    sensitivities: Mapping[str, Decimal]
    variance_contributions: Mapping[str, Decimal]
    covariance_contribution: Decimal





def _audit_lookup_pair(
    matrix: Mapping[tuple[str, str], Any] | Sequence[Sequence[Any]] | None,
    names: Sequence[str],
    i: int,
    j: int,
    *,
    label: str,
) -> Decimal | None:
    from commodex.core.units.provenance import _audit_dec
    if matrix is None:
        return None
    if isinstance(matrix, Mapping):
        ni, nj = names[i], names[j]
        has_ij = (ni, nj) in matrix
        has_ji = (nj, ni) in matrix
        if has_ij and has_ji:
            vij = _audit_dec(matrix[(ni, nj)], f"{label}[{ni}, {nj}]")
            vji = _audit_dec(matrix[(nj, ni)], f"{label}[{nj}, {ni}]")
            if abs(vij - vji) > Decimal("1e-15") * max(Decimal(1), abs(vij), abs(vji)):
                raise ValueError(f"Asymmetric {label} entries for ({ni!r}, {nj!r}): {vij} != {vji}.")
            return vij
        if has_ij:
            return _audit_dec(matrix[(ni, nj)], f"{label}[{ni}, {nj}]")
        if has_ji:
            return _audit_dec(matrix[(nj, ni)], f"{label}[{nj}, {ni}]")
        return None
    if len(matrix) != len(names) or any(len(row) != len(names) for row in matrix):
        raise ValueError(f"{label} matrix dimensions must match {len(names)}x{len(names)}.")
    vij = _audit_dec(matrix[i][j], f"{label}[{i}][{j}]")
    vji = _audit_dec(matrix[j][i], f"{label}[{j}][{i}]")
    if abs(vij - vji) > Decimal("1e-15") * max(Decimal(1), abs(vij), abs(vji)):
        raise ValueError(f"Asymmetric {label} matrix at ({i}, {j}): {vij} != {vji}.")
    return vij





def _validate_correlation_psd(matrix):
    """LDL decomposition of the whole dimensionless covariance shape.

    Checking only J*Cov*J.T misses an indefinite matrix when the chosen
    sensitivity vector happens to point in a positive-variance direction.
    Normalisation prevents tiny but valid standard uncertainties being treated
    as absolute zero merely because another input has a much larger scale.
    """
    from decimal import localcontext
    from commodex.core.units.provenance import _audit_HIGH_PREC_CTX
    with localcontext(_audit_HIGH_PREC_CTX):
        size = len(matrix)
        lower = [[Decimal(0) for _ in range(size)] for _ in range(size)]
        diagonal = [Decimal(0) for _ in range(size)]
        tolerance = Decimal("1e-24")
        for i in range(size):
            for j in range(i + 1):
                residual = matrix[i][j] - sum(
                    (lower[i][k] * lower[j][k] * diagonal[k] for k in range(j)), Decimal(0)
                )
                if i == j:
                    if residual < -tolerance:
                        raise ValueError("Covariance matrix must be positive semi-definite.")
                    diagonal[i] = max(Decimal(0), residual)
                    lower[i][i] = Decimal(1)
                elif diagonal[j] > tolerance:
                    lower[i][j] = residual / diagonal[j]
                elif abs(residual) > tolerance:
                    raise ValueError("Covariance matrix must be positive semi-definite.")


def propagate_uncertainty(
    sensitivities: Mapping[str, Decimal | float | int],
    standard_uncertainties: Mapping[str, Decimal | float | int],
    *,
    value: Decimal | float | int = Decimal(0),
    covariance: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    correlations: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
) -> UncertaintyPropagationResult:
    """Propagate standard uncertainties via first-order Taylor expansion with optional covariance.

    Computes ``sigma_y^2 = sum_i (df/dx_i)^2 * sigma_i^2 + 2 * sum_{i<j} (df/dx_i)(df/dx_j) Cov(x_i, x_j)``.
    Supply at most one of ``covariance`` or ``correlations``.
    """
    from commodex.core.units.precision import pad_ieee754_decimal
    from commodex.core.units.provenance import _audit_HIGH_PREC_CTX
    from commodex.core.units.provenance import _audit_dec
    if covariance is not None and correlations is not None:
        raise ValueError("Supply either covariance or correlations, not both.")

    unknown = set(standard_uncertainties) - set(sensitivities)
    if unknown:
        raise ValueError(f"Uncertainties supplied for parameters without sensitivities: {sorted(unknown)}.")

    if isinstance(covariance, Mapping):
        known_names = set(sensitivities)
        bad_cov_keys = {k for pair in covariance for k in pair if k not in known_names}
        if bad_cov_keys:
            raise ValueError(f"Covariance references unknown parameters: {sorted(bad_cov_keys)}.")
    if isinstance(correlations, Mapping):
        known_names = set(sensitivities)
        bad_corr_keys = {k for pair in correlations for k in pair if k not in known_names}
        if bad_corr_keys:
            raise ValueError(f"Correlations reference unknown parameters: {sorted(bad_corr_keys)}.")

    names = tuple(sensitivities.keys())
    jac: dict[str, Decimal] = {}
    sigmas: dict[str, Decimal] = {}
    for name in names:
        jac[name] = _audit_dec(sensitivities[name], f"sensitivity[{name}]")
        raw_sigma = standard_uncertainties.get(name, Decimal(0))
        sig = _audit_dec(raw_sigma, f"standard_uncertainty[{name}]")
        if sig < Decimal(0):
            raise ValueError(f"Standard uncertainty for {name!r} must be non-negative, got {raw_sigma!r}.")
        sigmas[name] = sig

    # Validate diagonal overrides if a full covariance/correlation matrix was passed
    for idx, name in enumerate(names):
        if covariance is not None:
            diag_cov = _audit_lookup_pair(covariance, names, idx, idx, label="covariance")
            if diag_cov is not None:
                if diag_cov < Decimal(0):
                    raise ValueError(f"Diagonal variance for {name!r} must be non-negative, got {diag_cov}.")
                expected_var = _audit_HIGH_PREC_CTX.multiply(sigmas[name], sigmas[name])
                if name in standard_uncertainties and abs(diag_cov - expected_var) > Decimal("1e-12") * max(Decimal(1), expected_var):
                    raise ValueError(
                        f"Diagonal covariance for {name!r} ({diag_cov}) conflicts with sigma^2 ({expected_var})."
                    )
                sigmas[name] = _audit_HIGH_PREC_CTX.sqrt(diag_cov)
        if correlations is not None:
            diag_corr = _audit_lookup_pair(correlations, names, idx, idx, label="correlations")
            if diag_corr is not None and abs(diag_corr - Decimal(1)) > Decimal("1e-12"):
                raise ValueError(f"Diagonal correlation for {name!r} must be 1.0, got {diag_corr}.")

    diag_contribs: dict[str, Decimal] = {}
    diag_sum = Decimal(0)
    for name in names:
        term = _audit_HIGH_PREC_CTX.multiply(
            _audit_HIGH_PREC_CTX.multiply(jac[name], jac[name]),
            _audit_HIGH_PREC_CTX.multiply(sigmas[name], sigmas[name]),
        )
        diag_contribs[name] = pad_ieee754_decimal(term)
        diag_sum = _audit_HIGH_PREC_CTX.add(diag_sum, term)

    correlation_matrix = [[Decimal(0) for _ in names] for _ in names]
    for i, name in enumerate(names):
        correlation_matrix[i][i] = Decimal(0) if sigmas[name].is_zero() else Decimal(1)
    cov_sum = Decimal(0)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            ni, nj = names[i], names[j]
            si, sj = sigmas[ni], sigmas[nj]
            max_cov = _audit_HIGH_PREC_CTX.multiply(si, sj)
            cov_ij = Decimal(0)
            if covariance is not None:
                found_cov = _audit_lookup_pair(covariance, names, i, j, label="covariance")
                if found_cov is not None:
                    if abs(found_cov) > max_cov * Decimal("1.000000000001") + Decimal("1e-30"):
                        raise ValueError(
                            f"|Cov({ni}, {nj})| = {abs(found_cov)} exceeds Cauchy-Schwarz bound sigma_i*sigma_j = {max_cov}."
                        )
                    cov_ij = found_cov
            elif correlations is not None:
                found_rho = _audit_lookup_pair(correlations, names, i, j, label="correlations")
                if found_rho is not None:
                    if abs(found_rho) > Decimal(1):
                        raise ValueError(
                            f"Correlation rho({ni}, {nj}) must lie in [-1, 1], got {found_rho}."
                        )
                    cov_ij = _audit_HIGH_PREC_CTX.multiply(found_rho, max_cov)

            if max_cov.is_zero():
                if not cov_ij.is_zero():
                    raise ValueError("Covariance involving zero standard uncertainty must be zero.")
            else:
                correlation_matrix[i][j] = correlation_matrix[j][i] = _audit_HIGH_PREC_CTX.divide(cov_ij, max_cov)
            if not cov_ij.is_zero():
                cross = _audit_HIGH_PREC_CTX.multiply(
                    Decimal(2),
                    _audit_HIGH_PREC_CTX.multiply(_audit_HIGH_PREC_CTX.multiply(jac[ni], jac[nj]), cov_ij),
                )
                cov_sum = _audit_HIGH_PREC_CTX.add(cov_sum, cross)

    if covariance is not None or correlations is not None:
        _validate_correlation_psd(correlation_matrix)
    total_var = _audit_HIGH_PREC_CTX.add(diag_sum, cov_sum)
    if total_var < Decimal(0):
        # Allow tiny rounding cancellation near perfectly anti-correlated singularities, reject non-PSD matrices
        scale_ref = max(Decimal("1e-30"), abs(diag_sum) * Decimal("1e-12"))
        if abs(total_var) <= scale_ref:
            total_var = Decimal(0)
        else:
            raise ValueError(
                f"Implied covariance matrix is not positive semi-definite (propagated variance = {total_var} < 0)."
            )

    std_u = _audit_HIGH_PREC_CTX.sqrt(total_var)
    val_dec = _audit_dec(value, "value")
    rel_u = (
        pad_ieee754_decimal(_audit_HIGH_PREC_CTX.divide(std_u, abs(val_dec)))
        if not val_dec.is_zero()
        else None
    )
    return UncertaintyPropagationResult(
        value=pad_ieee754_decimal(val_dec),
        standard_uncertainty=pad_ieee754_decimal(std_u),
        variance=pad_ieee754_decimal(total_var),
        relative_uncertainty=rel_u,
        sensitivities=MappingProxyType({k: pad_ieee754_decimal(v) for k, v in jac.items()}),
        variance_contributions=MappingProxyType(diag_contribs),
        covariance_contribution=pad_ieee754_decimal(cov_sum),
    )





def propagate_callable_uncertainty(
    func: Callable[[Mapping[str, Decimal]], Decimal | float | pint.Quantity],
    inputs: Mapping[str, Decimal | float | int],
    standard_uncertainties: Mapping[str, Decimal | float | int],
    *,
    covariance: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    correlations: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    step_fraction: Decimal = Decimal("1e-7"),
) -> UncertaintyPropagationResult:
    """Propagate parameter uncertainties through ``func(params)`` via central finite differences."""
    from commodex.core.units.provenance import _audit_HIGH_PREC_CTX
    from commodex.core.units.provenance import _audit_dec
    base_params = {k: _audit_dec(v, f"inputs[{k}]") for k, v in inputs.items()}
    unknown = set(standard_uncertainties) - set(base_params)
    if unknown:
        raise ValueError(f"standard_uncertainties keys missing from inputs: {sorted(unknown)}.")

    def _eval_scalar(p: Mapping[str, Decimal]) -> Decimal:
        from commodex.core.units.provenance import _audit_dec
        raw = func(p)
        if isinstance(raw, pint.Quantity):
            return _audit_dec(raw.magnitude, "func output")
        return _audit_dec(raw, "func output")

    y0 = _eval_scalar(base_params)
    sensitivities: dict[str, Decimal] = {}
    for name, x0 in base_params.items():
        if name not in standard_uncertainties and covariance is None and correlations is None:
            sensitivities[name] = Decimal(0)
            continue
        sigma = _audit_dec(standard_uncertainties.get(name, Decimal(0)), f"sigma[{name}]")
        step = max(abs(x0) * step_fraction, sigma * Decimal("1e-4"), Decimal("1e-10"))
        plus_p = dict(base_params)
        minus_p = dict(base_params)
        plus_p[name] = _audit_HIGH_PREC_CTX.add(x0, step)
        try:
            y_plus = _eval_scalar(plus_p)
        except Exception:
            y_plus = y0
            plus_p[name] = x0
        minus_cand = _audit_HIGH_PREC_CTX.subtract(x0, step)
        minus_p[name] = minus_cand
        try:
            y_minus = _eval_scalar(minus_p)
            denom = _audit_HIGH_PREC_CTX.subtract(plus_p[name], minus_p[name])
        except Exception:
            # One-sided forward difference at domain boundary (e.g. x0 == 0)
            y_minus = y0
            denom = _audit_HIGH_PREC_CTX.subtract(plus_p[name], x0)
        if denom.is_zero():
            sensitivities[name] = Decimal(0)
        else:
            sensitivities[name] = _audit_HIGH_PREC_CTX.divide(_audit_HIGH_PREC_CTX.subtract(y_plus, y_minus), denom)

    return propagate_uncertainty(
        sensitivities,
        standard_uncertainties,
        value=y0,
        covariance=covariance,
        correlations=correlations,
    )





def uncertain_quantity(nominal, standard_uncertainty, unit, *, tag=None):
    from commodex.core.units.registry import Q_
    from commodex.core.units.registry import parse_unit
    if isinstance(nominal, bool) or isinstance(standard_uncertainty, bool):
        raise TypeError("Uncertainty values must be numbers, not booleans.")
    value, uncertainty = float(nominal), float(standard_uncertainty)
    if not math.isfinite(value) or not math.isfinite(uncertainty) or uncertainty < 0:
        raise ValueError("Supply finite nominal value and nonnegative standard uncertainty.")
    try:
        from uncertainties import ufloat
    except ImportError as error:
        raise ImportError("Install commodex[uncertainty] for uncertain quantities.") from error
    return Q_(ufloat(value, uncertainty, tag=tag), parse_unit(unit))


# ---------------------------------------------------------------------------
# 2. Second-Order Nonlinear Taylor Uncertainty Propagation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NonlinearUncertaintyResult:
    """Second-order Taylor uncertainty result including Hessian curvature bias shift."""

    nominal_value: Decimal
    mean_value: Decimal
    mean_shift: Decimal
    standard_uncertainty: Decimal
    first_order_variance: Decimal
    second_order_variance_term: Decimal
    total_variance: Decimal
    gradient: Mapping[str, Decimal]
    hessian: Mapping[tuple[str, str], Decimal]


def _build_full_covariance_matrix(
    names: Sequence[str],
    standard_uncertainties: Mapping[str, Any],
    covariance: Any,
    correlations: Any,
) -> list[list[Decimal]]:
    from commodex.core.units.provenance import _audit_HIGH_PREC_CTX, _audit_dec

    if covariance is not None and correlations is not None:
        raise ValueError("Supply either covariance or correlations, not both.")
    sigmas = [_audit_dec(standard_uncertainties.get(n, Decimal(0)), f"sigma[{n}]") for n in names]
    if any(s < 0 for s in sigmas):
        raise ValueError("Standard uncertainties must be non-negative.")
    size = len(names)
    cov = [[Decimal(0) for _ in range(size)] for _ in range(size)]
    corr = [[Decimal(0) for _ in range(size)] for _ in range(size)]
    for i in range(size):
        cov[i][i] = _audit_HIGH_PREC_CTX.multiply(sigmas[i], sigmas[i])
        corr[i][i] = Decimal(0) if sigmas[i].is_zero() else Decimal(1)
    for i in range(size):
        for j in range(i + 1, size):
            max_c = _audit_HIGH_PREC_CTX.multiply(sigmas[i], sigmas[j])
            cij = Decimal(0)
            if covariance is not None:
                found = _audit_lookup_pair(covariance, names, i, j, label="covariance")
                if found is not None:
                    cij = found
            elif correlations is not None:
                rho = _audit_lookup_pair(correlations, names, i, j, label="correlations")
                if rho is not None:
                    if abs(rho) > Decimal(1):
                        raise ValueError(f"Correlation rho({names[i]}, {names[j]}) must lie in [-1, 1].")
                    cij = _audit_HIGH_PREC_CTX.multiply(rho, max_c)
            cov[i][j] = cov[j][i] = cij
            if not max_c.is_zero():
                corr[i][j] = corr[j][i] = _audit_HIGH_PREC_CTX.divide(cij, max_c)
            elif not cij.is_zero():
                raise ValueError("Covariance involving zero standard uncertainty must be zero.")
    if covariance is not None or correlations is not None:
        _validate_correlation_psd(corr)
    return cov


def propagate_nonlinear_uncertainty(
    func: Callable[[Mapping[str, Decimal]], Decimal | float | pint.Quantity],
    inputs: Mapping[str, Decimal | float | int],
    standard_uncertainties: Mapping[str, Decimal | float | int],
    *,
    covariance: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    correlations: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    step_fraction: Decimal = Decimal("1e-5"),
) -> NonlinearUncertaintyResult:
    """Second-order Taylor error propagation with Hessian mean-shift and curvature variance.

    Uses ``E[f(X)] ≈ f(x0) + 0.5 * sum_{i,j} H_ij * Cov_ij`` and
    ``Var[f(X)] ≈ J^T Cov J + 0.5 * tr(H Cov H Cov)``.
    """
    from commodex.core.units.precision import pad_ieee754_decimal
    from commodex.core.units.provenance import _audit_HIGH_PREC_CTX, _audit_dec

    base = {k: _audit_dec(v, f"inputs[{k}]") for k, v in inputs.items()}
    unknown = set(standard_uncertainties) - set(base)
    if unknown:
        raise ValueError(f"standard_uncertainties keys missing from inputs: {sorted(unknown)}.")
    names = tuple(base.keys())
    cov = _build_full_covariance_matrix(names, standard_uncertainties, covariance, correlations)

    def eval_f(p: Mapping[str, Decimal]) -> Decimal:
        raw = func(p)
        return _audit_dec(raw.magnitude if isinstance(raw, pint.Quantity) else raw, "func output")

    y0 = eval_f(base)
    steps = [
        max(abs(base[n]) * step_fraction, _audit_dec(standard_uncertainties.get(n, 0)) * Decimal("1e-3"), Decimal("1e-7"))
        for n in names
    ]
    size = len(names)
    grad = [Decimal(0) for _ in range(size)]
    hess = [[Decimal(0) for _ in range(size)] for _ in range(size)]

    for i, ni in enumerate(names):
        hi = steps[i]
        p_plus = {**base, ni: _audit_HIGH_PREC_CTX.add(base[ni], hi)}
        p_minus = {**base, ni: _audit_HIGH_PREC_CTX.subtract(base[ni], hi)}
        f_plus = eval_f(p_plus)
        f_minus = eval_f(p_minus)
        grad[i] = _audit_HIGH_PREC_CTX.divide(_audit_HIGH_PREC_CTX.subtract(f_plus, f_minus), Decimal(2) * hi)
        hess[i][i] = _audit_HIGH_PREC_CTX.divide(
            f_plus - Decimal(2) * y0 + f_minus,
            _audit_HIGH_PREC_CTX.multiply(hi, hi),
        )
        for j in range(i + 1, size):
            nj = names[j]
            hj = steps[j]
            f_pp = eval_f({**base, ni: base[ni] + hi, nj: base[nj] + hj})
            f_pm = eval_f({**base, ni: base[ni] + hi, nj: base[nj] - hj})
            f_mp = eval_f({**base, ni: base[ni] - hi, nj: base[nj] + hj})
            f_mm = eval_f({**base, ni: base[ni] - hi, nj: base[nj] - hj})
            hij = _audit_HIGH_PREC_CTX.divide(f_pp - f_pm - f_mp + f_mm, Decimal(4) * hi * hj)
            hess[i][j] = hess[j][i] = hij

    mean_shift = Decimal(0)
    var1 = Decimal(0)
    for i in range(size):
        for j in range(size):
            mean_shift += Decimal("0.5") * hess[i][j] * cov[i][j]
            var1 += grad[i] * grad[j] * cov[i][j]

    # Compute H @ Cov and 0.5 * tr((H @ Cov) @ (H @ Cov))
    h_cov = [
        [sum((hess[i][k] * cov[k][j] for k in range(size)), Decimal(0)) for j in range(size)]
        for i in range(size)
    ]
    var2 = Decimal("0.5") * sum(
        (h_cov[i][j] * h_cov[j][i] for i in range(size) for j in range(size)),
        Decimal(0),
    )
    var1 = max(Decimal(0), var1)
    var2 = max(Decimal(0), var2)
    total_var = var1 + var2
    std_u = _audit_HIGH_PREC_CTX.sqrt(total_var)

    return NonlinearUncertaintyResult(
        nominal_value=pad_ieee754_decimal(y0),
        mean_value=pad_ieee754_decimal(y0 + mean_shift),
        mean_shift=pad_ieee754_decimal(mean_shift),
        standard_uncertainty=pad_ieee754_decimal(std_u),
        first_order_variance=pad_ieee754_decimal(var1),
        second_order_variance_term=pad_ieee754_decimal(var2),
        total_variance=pad_ieee754_decimal(total_var),
        gradient=MappingProxyType({names[i]: pad_ieee754_decimal(grad[i]) for i in range(size)}),
        hessian=MappingProxyType({
            (names[i], names[j]): pad_ieee754_decimal(hess[i][j])
            for i in range(size)
            for j in range(size)
        }),
    )


# ---------------------------------------------------------------------------
# 3. Interval-Valued Physical Properties & Guaranteed Bounds Propagation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IntervalValue:
    """Closed real interval ``[lower, upper]`` with exact interval arithmetic."""

    lower: Decimal
    upper: Decimal

    def __init__(self, lower: Decimal | float | int, upper: Decimal | float | int) -> None:
        from commodex.core.units.provenance import _audit_dec

        lo = _audit_dec(lower, "lower")
        hi = _audit_dec(upper, "upper")
        if lo > hi:
            raise ValueError(f"Interval lower bound ({lo}) cannot exceed upper bound ({hi}).")
        object.__setattr__(self, "lower", lo)
        object.__setattr__(self, "upper", hi)

    @property
    def midpoint(self) -> Decimal:
        return (self.lower + self.upper) / Decimal(2)

    @property
    def width(self) -> Decimal:
        return self.upper - self.lower

    @property
    def radius(self) -> Decimal:
        return self.width / Decimal(2)

    def contains(self, value: Decimal | float | int) -> bool:
        from commodex.core.units.provenance import _audit_dec

        v = _audit_dec(value, "value")
        return self.lower <= v <= self.upper

    def __add__(self, other: IntervalValue | Decimal | float | int) -> IntervalValue:
        rhs = other if isinstance(other, IntervalValue) else IntervalValue(other, other)
        return IntervalValue(self.lower + rhs.lower, self.upper + rhs.upper)

    def __sub__(self, other: IntervalValue | Decimal | float | int) -> IntervalValue:
        rhs = other if isinstance(other, IntervalValue) else IntervalValue(other, other)
        return IntervalValue(self.lower - rhs.upper, self.upper - rhs.lower)

    def __mul__(self, other: IntervalValue | Decimal | float | int) -> IntervalValue:
        rhs = other if isinstance(other, IntervalValue) else IntervalValue(other, other)
        products = (
            self.lower * rhs.lower,
            self.lower * rhs.upper,
            self.upper * rhs.lower,
            self.upper * rhs.upper,
        )
        return IntervalValue(min(products), max(products))

    def __truediv__(self, other: IntervalValue | Decimal | float | int) -> IntervalValue:
        rhs = other if isinstance(other, IntervalValue) else IntervalValue(other, other)
        if rhs.lower <= Decimal(0) <= rhs.upper:
            raise ZeroDivisionError("Cannot divide by an interval containing zero.")
        inv = IntervalValue(Decimal(1) / rhs.upper, Decimal(1) / rhs.lower)
        return self * inv


@dataclass(frozen=True, slots=True)
class IntervalQuantity:
    """Physical or financial quantity bounded by an interval ``[lower, upper]`` in ``units``."""

    interval: IntervalValue
    units: pint.Unit

    def __init__(
        self,
        lower: Decimal | float | int,
        upper: Decimal | float | int,
        unit: str | pint.Unit,
    ) -> None:
        from commodex.core.units.registry import get_active_registry, parse_unit

        reg = get_active_registry()
        object.__setattr__(self, "interval", IntervalValue(lower, upper))
        object.__setattr__(self, "units", parse_unit(unit, registry=reg))

    @property
    def lower_quantity(self) -> pint.Quantity:
        return self.units._REGISTRY.Quantity(self.interval.lower, self.units)

    @property
    def upper_quantity(self) -> pint.Quantity:
        return self.units._REGISTRY.Quantity(self.interval.upper, self.units)

    @property
    def midpoint_quantity(self) -> pint.Quantity:
        return self.units._REGISTRY.Quantity(self.interval.midpoint, self.units)


def propagate_interval(
    func: Callable[[Mapping[str, Decimal]], Decimal | float | pint.Quantity],
    intervals: Mapping[str, IntervalValue | tuple[Decimal | float | int, Decimal | float | int]],
    *,
    subdivisions: int = 5,
) -> IntervalValue:
    """Propagate parameter intervals ``[a_i, b_i]`` through ``func`` via multi-grid enclosure."""
    from itertools import product
    from commodex.core.units.provenance import _audit_dec

    if subdivisions < 2:
        raise ValueError("subdivisions must be >= 2.")
    if not intervals:
        raise ValueError("intervals must be non-empty.")
    norm_intervals: dict[str, IntervalValue] = {
        k: (v if isinstance(v, IntervalValue) else IntervalValue(v[0], v[1]))
        for k, v in intervals.items()
    }
    grids: list[tuple[Decimal, ...]] = []
    names = tuple(norm_intervals.keys())
    for name in names:
        iv = norm_intervals[name]
        if iv.lower == iv.upper:
            grids.append((iv.lower,))
        else:
            pts = tuple(
                iv.lower + (iv.width * Decimal(k)) / Decimal(subdivisions - 1)
                for k in range(subdivisions)
            )
            grids.append(pts)

    outputs: list[Decimal] = []
    for combo in product(*grids):
        params = dict(zip(names, combo))
        raw = func(params)
        outputs.append(_audit_dec(raw.magnitude if isinstance(raw, pint.Quantity) else raw, "interval output"))
    return IntervalValue(min(outputs), max(outputs))


def convert_interval_assay(
    quantity: pint.Quantity,
    target_unit: str | pint.Unit,
    *,
    assay: Any,
    intervals: Mapping[str, IntervalValue | tuple[Decimal | float | int, Decimal | float | int]],
    subdivisions: int = 5,
    **options: Any,
) -> IntervalQuantity:
    """Convert ``quantity`` when one or more assay properties are interval-valued."""
    from commodex.core.units.conversions import (
        _as_decimal,
        _extract_assay_base_parameters,
        _perturb_assay_for_uncertainty,
        convert,
    )
    from commodex.core.units.registry import get_active_registry, parse_unit

    reg = get_active_registry()
    dst = parse_unit(target_unit, registry=reg)
    base_params = _extract_assay_base_parameters(quantity, assay)

    def _eval(p: Mapping[str, Decimal]) -> Decimal:
        merged = {**base_params, **p}
        q_in = reg.Quantity(merged["quantity"], quantity.units)
        p_assay = _perturb_assay_for_uncertainty(assay, merged, base_params)
        out = convert(q_in, dst, assay=p_assay, **options)
        return _as_decimal(out.magnitude)

    enclosure = propagate_interval(_eval, intervals, subdivisions=subdivisions)
    return IntervalQuantity(enclosure.lower, enclosure.upper, dst)


# ---------------------------------------------------------------------------
# 4. Probability Distributions & Correlated Assay Monte Carlo (Gaussian Copula)
# ---------------------------------------------------------------------------


class ParameterDistribution:
    """Base protocol for uncertain assay parameter probability distributions."""

    __slots__ = ()

    def inverse_cdf(self, u: float) -> float:
        """Transform a standard uniform variate ``u in (0, 1)`` into a parameter sample."""
        raise NotImplementedError


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


@dataclass(frozen=True, slots=True)
class NormalDistribution(ParameterDistribution):
    """Gaussian parameter distribution ``N(mean, std^2)`` with optional truncation bounds."""

    mean: float
    std: float
    lower: float | None = None
    upper: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.mean) or not math.isfinite(self.std) or self.std < 0:
            raise ValueError("NormalDistribution requires finite mean and non-negative std.")
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError("lower cannot exceed upper.")

    def sample_from_standard_normal(self, z: float) -> float:
        x = self.mean + self.std * z
        if self.lower is not None:
            x = max(self.lower, x)
        if self.upper is not None:
            x = min(self.upper, x)
        return x

    def inverse_cdf(self, u: float) -> float:
        from statistics import NormalDist

        return self.sample_from_standard_normal(NormalDist().inv_cdf(min(max(u, 1e-12), 1.0 - 1e-12)))


@dataclass(frozen=True, slots=True)
class LogNormalDistribution(ParameterDistribution):
    """Log-normal distribution parameterized by underlying log-space ``mu`` and ``sigma``."""

    mu: float
    sigma: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.mu) or not math.isfinite(self.sigma) or self.sigma < 0:
            raise ValueError("LogNormalDistribution requires finite mu and non-negative sigma.")

    def inverse_cdf(self, u: float) -> float:
        from statistics import NormalDist

        z = NormalDist().inv_cdf(min(max(u, 1e-12), 1.0 - 1e-12))
        return math.exp(self.mu + self.sigma * z)


@dataclass(frozen=True, slots=True)
class UniformDistribution(ParameterDistribution):
    """Continuous uniform distribution on ``[low, high]``."""

    low: float
    high: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.low) or not math.isfinite(self.high) or self.low > self.high:
            raise ValueError("UniformDistribution requires finite bounds with low <= high.")

    def inverse_cdf(self, u: float) -> float:
        return self.low + u * (self.high - self.low)


@dataclass(frozen=True, slots=True)
class TriangularDistribution(ParameterDistribution):
    """Triangular distribution ``(low, mode, high)`` used in commodity reserve/grade estimates."""

    low: float
    mode: float
    high: float

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in (self.low, self.mode, self.high)):
            raise ValueError("TriangularDistribution bounds must be finite.")
        if not (self.low <= self.mode <= self.high) or self.low == self.high:
            raise ValueError("TriangularDistribution requires low <= mode <= high and low < high.")

    def inverse_cdf(self, u: float) -> float:
        fc = (self.mode - self.low) / (self.high - self.low)
        if u < fc:
            return self.low + math.sqrt(u * (self.high - self.low) * (self.mode - self.low))
        return self.high - math.sqrt((1.0 - u) * (self.high - self.low) * (self.high - self.mode))


@dataclass(frozen=True, slots=True)
class BetaPertDistribution(ParameterDistribution):
    """Smooth Beta-PERT distribution ``(low, mode, high, lambd=4)``."""

    low: float
    mode: float
    high: float
    lambd: float = 4.0

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in (self.low, self.mode, self.high, self.lambd)):
            raise ValueError("BetaPertDistribution parameters must be finite.")
        if not (self.low <= self.mode <= self.high) or self.low == self.high or self.lambd <= 0:
            raise ValueError("BetaPertDistribution requires low <= mode <= high, low < high, and lambd > 0.")

    def sample_beta(self, rng: Any) -> float:
        alpha = 1.0 + self.lambd * (self.mode - self.low) / (self.high - self.low)
        beta = 1.0 + self.lambd * (self.high - self.mode) / (self.high - self.low)
        return self.low + rng.betavariate(alpha, beta) * (self.high - self.low)

    def inverse_cdf(self, u: float) -> float:
        # Bisection on incomplete beta regularized via piecewise quadrature for copula mapping
        alpha = 1.0 + self.lambd * (self.mode - self.low) / (self.high - self.low)
        beta = 1.0 + self.lambd * (self.high - self.mode) / (self.high - self.low)
        norm = math.exp(math.lgamma(alpha + beta) - math.lgamma(alpha) - math.lgamma(beta))

        def cdf(x: float) -> float:
            # Bisection below evaluates only interior midpoints in (0, 1).
            n = 32
            h = x / n
            acc = 0.0
            for k in range(n):
                mid = (k + 0.5) * h
                acc += (mid ** (alpha - 1.0)) * ((1.0 - mid) ** (beta - 1.0))
            return min(1.0, norm * acc * h)

        lo, hi = 0.0, 1.0
        target = min(max(u, 1e-9), 1.0 - 1e-9)
        for _ in range(28):
            mid = 0.5 * (lo + hi)
            if cdf(mid) < target:
                lo = mid
            else:
                hi = mid
        return self.low + 0.5 * (lo + hi) * (self.high - self.low)


@dataclass(frozen=True, slots=True)
class DistributionPropagationResult:
    """Empirical summary statistics for correlated distributional assay conversion."""

    mean: Decimal
    standard_uncertainty: Decimal
    p05: Decimal
    p50: Decimal
    p95: Decimal
    minimum: Decimal
    maximum: Decimal
    units: pint.Unit
    sample_count: int


def _cholesky_factor(corr_matrix: list[list[Decimal]]) -> list[list[float]]:
    _validate_correlation_psd(corr_matrix)
    n = len(corr_matrix)
    lower = [[0.0 for _ in range(n)] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(lower[i][k] * lower[j][k] for k in range(j))
            val = float(corr_matrix[i][j]) - s
            if i == j:
                lower[i][i] = math.sqrt(max(0.0, val))
            elif lower[j][j] > 1e-14:
                lower[i][j] = val / lower[j][j]
    return lower


def propagate_assay_distributions(
    quantity: pint.Quantity,
    target_unit: str | pint.Unit,
    *,
    assay: Any,
    distributions: Mapping[str, ParameterDistribution],
    correlations: Mapping[tuple[str, str], Decimal | float | int] | Sequence[Sequence[Decimal | float | int]] | None = None,
    samples: int = 500,
    seed: int = 42,
    **options: Any,
) -> DistributionPropagationResult:
    """Propagate correlated or independent parameter distributions via Gaussian copula."""
    import random
    from commodex.core.units.conversions import (
        _as_decimal,
        _extract_assay_base_parameters,
        _perturb_assay_for_uncertainty,
        convert,
    )
    from commodex.core.units.precision import pad_ieee754_decimal
    from commodex.core.units.provenance import _audit_dec
    from commodex.core.units.registry import get_active_registry, parse_unit

    if samples < 10:
        raise ValueError("samples must be >= 10.")
    if not distributions:
        raise ValueError("distributions must be non-empty.")

    reg = get_active_registry()
    dst = parse_unit(target_unit, registry=reg)
    base_params = _extract_assay_base_parameters(quantity, assay)
    names = tuple(distributions.keys())
    size = len(names)

    corr_dec = [[Decimal(1 if i == j else 0) for j in range(size)] for i in range(size)]
    if correlations is not None:
        for i in range(size):
            for j in range(i + 1, size):
                rho = _audit_lookup_pair(correlations, names, i, j, label="correlations")
                if rho is not None:
                    if abs(rho) > Decimal(1):
                        raise ValueError(f"Correlation rho({names[i]}, {names[j]}) must lie in [-1, 1].")
                    corr_dec[i][j] = corr_dec[j][i] = _audit_dec(rho)
    chol = _cholesky_factor(corr_dec)

    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(samples):
        indep_z = [rng.gauss(0.0, 1.0) for _ in range(size)]
        corr_z = [sum(chol[i][k] * indep_z[k] for k in range(i + 1)) for i in range(size)]
        perturbed = dict(base_params)
        for i, name in enumerate(names):
            dist = distributions[name]
            if isinstance(dist, NormalDistribution):
                val = dist.sample_from_standard_normal(corr_z[i])
            else:
                val = dist.inverse_cdf(_norm_cdf(corr_z[i]))
            perturbed[name] = Decimal(str(val))
        q_in = reg.Quantity(perturbed["quantity"], quantity.units)
        p_assay = _perturb_assay_for_uncertainty(assay, perturbed, base_params)
        out = convert(q_in, dst, assay=p_assay, **options)
        draws.append(float(_as_decimal(out.magnitude)))

    draws.sort()
    mean_v = sum(draws) / len(draws)
    var_v = sum((x - mean_v) ** 2 for x in draws) / max(1, len(draws) - 1)

    def _pct(q: float) -> Decimal:
        pos = q * (len(draws) - 1)
        lo_i = int(math.floor(pos))
        hi_i = min(len(draws) - 1, lo_i + 1)
        frac = pos - lo_i
        interp = draws[lo_i] + frac * (draws[hi_i] - draws[lo_i])
        return pad_ieee754_decimal(Decimal(str(interp)))

    return DistributionPropagationResult(
        mean=pad_ieee754_decimal(Decimal(str(mean_v))),
        standard_uncertainty=pad_ieee754_decimal(Decimal(str(math.sqrt(var_v)))),
        p05=_pct(0.05),
        p50=_pct(0.50),
        p95=_pct(0.95),
        minimum=pad_ieee754_decimal(Decimal(str(draws[0]))),
        maximum=pad_ieee754_decimal(Decimal(str(draws[-1]))),
        units=dst,
        sample_count=samples,
    )


__all__ = (
    "BetaPertDistribution",
    "DistributionPropagationResult",
    "IntervalQuantity",
    "IntervalValue",
    "LogNormalDistribution",
    "NonlinearUncertaintyResult",
    "NormalDistribution",
    "ParameterDistribution",
    "TriangularDistribution",
    "UncertaintyPropagationResult",
    "UniformDistribution",
    "convert_interval_assay",
    "propagate_assay_distributions",
    "propagate_callable_uncertainty",
    "propagate_interval",
    "propagate_nonlinear_uncertainty",
    "propagate_uncertainty",
    "uncertain_quantity",
)
