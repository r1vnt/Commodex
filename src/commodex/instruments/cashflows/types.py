"""Boundary types for the cashflows package and shared aliases for its helpers.

Import record types from here when a module only needs to *name* them, for
example in signatures and annotations, rather than reach into the defining
modules. Every class is re-exported unchanged, so ``types.CashFlow is
base.CashFlow``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal

from .amounts import (
    AnyCashFlowAmount,
    CashFlowAmount,
    ConditionalAmount,
    EstimatedAmount,
    FormulaAmount,
    KnownAmount,
    PartialAmount,
    ProjectedAmount,
    ScenarioAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from .base import CashFlow
from .components import CashFlowComponent
from .enums import (
    AmountCertainty,
    CashFlowCategory,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
)
from .identifiers import (
    AgreementId,
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    ObligationId,
)
from .metadata import CashFlowMetadata, DateWindow, RevisionLink
from .money import Money
from .references import AgreementReference, InvoiceReference, PartyReference, SettlementReference

__all__ = [
    # records
    "AgreementReference", "AnyCashFlowAmount", "CashFlow", "CashFlowAmount", "CashFlowComponent",
    "CashFlowMetadata", "ConditionalAmount", "DateWindow", "EstimatedAmount", "FormulaAmount",
    "InvoiceReference", "KnownAmount", "Money", "PartialAmount", "PartyReference", "ProjectedAmount",
    "RevisionLink", "ScenarioAmount", "SettlementReference", "UnresolvedAmount", "ZeroAmount",
    # vocabularies and identifiers
    "AgreementId", "AmountCertainty", "CashFlowCategory", "CashFlowDirection", "CashFlowId",
    "CashFlowStatus", "CashFlowType", "CurrencyCode", "CustomCashFlowType", "InstrumentId", "ObligationId",
    # aliases
    "CashFlowGroups", "CashFlowKey", "CashFlowPredicate", "CashFlows", "CurrencyAmounts", "GroupKey",
    "PartyLike",
]

CashFlows = Iterable[CashFlow]
"""Any iterable of cashflows. Helpers materialise it once."""

GroupKey = tuple[str, ...]
"""Ordered string components of a grouping key, e.g. ``("ICE", "USD")``."""

CashFlowGroups = Mapping[GroupKey, tuple[CashFlow, ...]]
"""Grouped cashflows in deterministic key order."""

CashFlowKey = Callable[[CashFlow], str]
"""Custom grouping key function."""

CashFlowPredicate = Callable[[CashFlow], bool]

CurrencyAmounts = Mapping[CurrencyCode, Decimal]
"""Per-currency amounts. Currencies are never summed together."""

PartyLike = PartyReference | str
"""A party, given as a reference or as its ``party_id``."""
