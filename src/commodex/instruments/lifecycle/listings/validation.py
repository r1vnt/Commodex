"""Validation of individual listing records and listed contract series."""

from __future__ import annotations

from dataclasses import dataclass

from .contract_series import ListedContractSeries
from .discontinuation import ProductDiscontinuationRecord
from .types import ListingKind, ListingRecord, ListingStatus

__all__ = (
    "ListingValidationIssue",
    "ListingValidationResult",
    "validate_listing",
    "validate_contract_series",
)


@dataclass(frozen=True, slots=True)
class ListingValidationIssue:
    """Single diagnostic finding on a listing record or series."""

    code: str
    message: str
    listing_id: str | None = None


@dataclass(frozen=True, slots=True)
class ListingValidationResult:
    """Aggregate listing validation outcome."""

    issues: tuple[ListingValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Listing validation failed: {summary}")


def validate_listing(
    record: ListingRecord,
    *,
    discontinuation: ProductDiscontinuationRecord | None = None,
) -> ListingValidationResult:
    """Validate structural, chronological, and confirmation invariants on ``record``."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    issues: list[ListingValidationIssue] = []
    lid = str(record.listing_id)

    if record.is_confirmed and record.confirmed_listing_date is None:
        issues.append(
            ListingValidationIssue(
                code="LC_LIST_MISSING_CONFIRMED_DATE",
                message="Confirmed listing must carry confirmed_listing_date",
                listing_id=lid,
            )
        )
    if not record.is_confirmed and record.projected_listing_date is None:
        issues.append(
            ListingValidationIssue(
                code="LC_LIST_MISSING_PROJECTED_DATE",
                message="Projected listing must carry projected_listing_date",
                listing_id=lid,
            )
        )

    eff = record.effective_listing_date
    if eff is not None and record.first_trade_date is not None and record.first_trade_date < eff:
        issues.append(
            ListingValidationIssue(
                code="LC_LIST_FTD_BEFORE_LISTING",
                message=f"first_trade_date ({record.first_trade_date}) precedes listing date ({eff})",
                listing_id=lid,
            )
        )
    if record.delisting_date is not None:
        if record.first_trade_date is not None and record.delisting_date < record.first_trade_date:
            issues.append(
                ListingValidationIssue(
                    code="LC_LIST_DELIST_BEFORE_FTD",
                    message=f"delisting_date ({record.delisting_date}) precedes first_trade_date ({record.first_trade_date})",
                    listing_id=lid,
                )
            )
        elif eff is not None and record.delisting_date < eff:
            issues.append(
                ListingValidationIssue(
                    code="LC_LIST_DELIST_BEFORE_LISTING",
                    message=f"delisting_date ({record.delisting_date}) precedes listing date ({eff})",
                    listing_id=lid,
                )
            )

    if record.listing_kind is ListingKind.OPTION_STRIKE:
        if record.strike is None:
            issues.append(
                ListingValidationIssue(
                    code="LC_LIST_MISSING_STRIKE",
                    message="OPTION_STRIKE listing requires strike",
                    listing_id=lid,
                )
            )
        if record.underlying_instrument_id is None:
            issues.append(
                ListingValidationIssue(
                    code="LC_LIST_MISSING_UNDERLYING",
                    message="OPTION_STRIKE listing requires underlying_instrument_id",
                    listing_id=lid,
                )
            )

    if record.status is ListingStatus.REPLACED and record.replacement_product_id is None:
        issues.append(
            ListingValidationIssue(
                code="LC_LIST_MISSING_REPLACEMENT",
                message="REPLACED listing must specify replacement_product_id",
                listing_id=lid,
            )
        )

    if discontinuation is not None and eff is not None:
        if not record.is_confirmed and not discontinuation.allows_new_series_on(eff):
            issues.append(
                ListingValidationIssue(
                    code="LC_LIST_DISCONTINUED_PRODUCT",
                    message=(
                        f"Product {record.product_id!r} discontinued on {discontinuation.effective_date}; "
                        f"cannot project new series on {eff}"
                    ),
                    listing_id=lid,
                )
            )

    return ListingValidationResult(issues=tuple(issues))


def validate_contract_series(
    series: ListedContractSeries,
    *,
    discontinuation: ProductDiscontinuationRecord | None = None,
) -> ListingValidationResult:
    """Validate every record in a :class:`ListedContractSeries`."""
    if not isinstance(series, ListedContractSeries):
        raise TypeError("series must be a ListedContractSeries")
    issues: list[ListingValidationIssue] = []
    for rec in series.records:
        issues.extend(validate_listing(rec, discontinuation=discontinuation).issues)
    return ListingValidationResult(issues=tuple(issues))
