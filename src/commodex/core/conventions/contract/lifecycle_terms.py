"""Contract renewal, extension, and lifecycle term conventions."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import ExtensionType, OptionHolder
from .expiry_style import ExpiryTreatmentConvention
from .notice_terms import NoticeRule, NoticeTermsConvention
from .termination import TerminationConvention

__all__ = [
    "ContractExtensionConvention",
    "LifecycleTermsConvention",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class ContractExtensionConvention:
    """Contractual renewal and extension convention (evergreen, auto-renewal, or option)."""

    extension_type: ExtensionType = ExtensionType.NONE
    extension_holder: OptionHolder | None = None
    extension_tenor: str | None = None
    maximum_extensions: int | None = None
    notice_rule: NoticeRule | None = None
    pricing_reset_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        ext_type = ExtensionType(self.extension_type)
        holder = OptionHolder(self.extension_holder) if self.extension_holder is not None else None
        if ext_type is ExtensionType.BUYER_OPTION and holder is None:
            holder = OptionHolder.BUYER
        elif ext_type is ExtensionType.SELLER_OPTION and holder is None:
            holder = OptionHolder.SELLER
        elif ext_type is ExtensionType.MUTUAL_EXTENSION and holder is None:
            holder = OptionHolder.MUTUAL

        if self.maximum_extensions is not None:
            if (
                isinstance(self.maximum_extensions, bool)
                or not isinstance(self.maximum_extensions, int)
            ):
                raise TypeError("maximum_extensions must be an int")
            if self.maximum_extensions <= 0:
                raise ValueError("maximum_extensions must be positive")
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "extension_type", ext_type)
        object.__setattr__(self, "extension_holder", holder)
        object.__setattr__(
            self, "extension_tenor", _opt_text(self.extension_tenor, "extension_tenor")
        )
        object.__setattr__(
            self,
            "pricing_reset_reference",
            _opt_text(self.pricing_reset_reference, "pricing_reset_reference"),
        )


@dataclass(frozen=True, slots=True)
class LifecycleTermsConvention:
    """Reusable bundle of contractual lifecycle conventions (expiry, notices, termination, extension)."""

    expiry: ExpiryTreatmentConvention | None = None
    notice_terms: NoticeTermsConvention | None = None
    termination: TerminationConvention | None = None
    extension: ContractExtensionConvention | None = None
    roll_convention_reference: str | None = None
    calendar_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.expiry is not None and not isinstance(self.expiry, ExpiryTreatmentConvention):
            raise TypeError("expiry must be an ExpiryTreatmentConvention")
        if self.notice_terms is not None and not isinstance(
            self.notice_terms, NoticeTermsConvention
        ):
            raise TypeError("notice_terms must be a NoticeTermsConvention")
        if self.termination is not None and not isinstance(self.termination, TerminationConvention):
            raise TypeError("termination must be a TerminationConvention")
        if self.extension is not None and not isinstance(
            self.extension, ContractExtensionConvention
        ):
            raise TypeError("extension must be a ContractExtensionConvention")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(
            self,
            "roll_convention_reference",
            _opt_text(self.roll_convention_reference, "roll_convention_reference"),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
