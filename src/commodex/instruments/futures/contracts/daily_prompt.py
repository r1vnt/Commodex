"""Daily-prompt futures: a separate listed maturity for each prompt date.

On markets such as the LME every eligible business day out to a horizon is its
own contract, with weekly and then monthly prompts further out. Each prompt
date is a one-day maturity; a deliverable contract delivers on that date. The
prompt grid (cash, daily, weekly and monthly bands) comes from the core LME
prompt rules, configured per product; no universal horizon is assumed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import ClassVar

from ....core.calendar.cycles.irregular import (
    LMEPromptConfig,
    get_prompt_bucket,
    is_valid_lme_prompt,
)
from ....core.calendar.prompts.enums import LMEPromptType
from ..base import FuturesProduct
from ..enums import ContractVariant, MaturityType
from ..exceptions import FuturesValidationError, InvalidFuturesContractError
from ..terms import ContractVariantTerms
from ..types import FuturesMaturity

__all__ = ["DailyPromptRules", "daily_prompt_product", "prompt_maturity"]


def prompt_maturity(day: date) -> FuturesMaturity:
    """The one-day maturity of prompt date ``day``."""
    return FuturesMaturity.daily(day, prompt=True)


@dataclass(frozen=True, slots=True, kw_only=True)
class DailyPromptRules(ContractVariantTerms):
    """Rules of a product listing one contract per prompt date.

    ``prompt_config`` is the core LME prompt configuration for the product
    (horizons, cash lag, weekly weekday, calendar). ``deliver_on_prompt``
    makes the delivery window the prompt date itself.
    """

    variant: ClassVar[ContractVariant] = ContractVariant.DAILY_PROMPT
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset({ContractVariant.DELIVERY_PERIOD})

    prompt_config: LMEPromptConfig | None = None
    deliver_on_prompt: bool = True

    def __post_init__(self):
        if self.prompt_config is not None and not isinstance(self.prompt_config, LMEPromptConfig):
            raise FuturesValidationError("prompt_config is a core LMEPromptConfig")

    def check_product(self, product) -> None:
        if product.maturity_type is not MaturityType.DAILY_PROMPT:
            raise InvalidFuturesContractError("A daily-prompt product lists daily-prompt maturities")
        if product.delivery_terms is not None and product.delivery_terms.delivery_start is not None:
            raise InvalidFuturesContractError("Each prompt date delivers on its own date; the product has no window")

    def check(self, instrument) -> None:
        prompt = instrument.maturity
        if prompt.maturity_type is not MaturityType.DAILY_PROMPT:
            raise InvalidFuturesContractError("A daily-prompt contract has a daily-prompt maturity")
        delivery = instrument.delivery_terms
        if self.deliver_on_prompt and delivery is not None and delivery.delivery_start is not None \
                and (delivery.delivery_start, delivery.delivery_end) != (prompt.start, prompt.start):
            raise InvalidFuturesContractError(f"{instrument.instrument_id} delivers on its prompt date {prompt.start}")
        last = instrument.last_trading_date
        if last is not None and last > prompt.start:
            raise InvalidFuturesContractError("Trading in a prompt date ends on or before the prompt date")

    def specialise(self, product, maturity, terms: dict) -> dict:
        delivery = terms.get("delivery_terms")
        if self.deliver_on_prompt and delivery is not None and delivery.delivery_start is None:
            return {**terms, "delivery_terms": delivery.with_window(maturity.start, maturity.start)}
        return terms

    def _config(self, instrument) -> LMEPromptConfig:
        if self.prompt_config is None:
            raise InvalidFuturesContractError(f"{instrument.product_id} has no prompt configuration")
        return self.prompt_config

    def prompt_type(self, instrument, trade_date: date) -> LMEPromptType:
        """The band (daily, weekly, monthly) the prompt date falls in as seen on ``trade_date``."""
        return get_prompt_bucket(instrument.maturity.start, trade_date, config=self._config(instrument))

    def is_tradeable(self, instrument, trade_date: date, *, calendar=None) -> bool:
        """True if the prompt date is on the eligible prompt grid as seen on ``trade_date``."""
        return is_valid_lme_prompt(instrument.maturity.start, trade_date, config=self._config(instrument),
                                   calendar=calendar)


def daily_prompt_product(*, product_id, specification, commodity, market_reference, economics, settlement_terms,
                         prompt_config: LMEPromptConfig | None = None, delivery_terms=None, extra_variants=(),
                         **product_terms) -> FuturesProduct:
    """A product listing one contract per prompt date."""
    rules = DailyPromptRules(prompt_config=prompt_config)
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement_terms,
                          delivery_terms=delivery_terms, maturity_type=MaturityType.DAILY_PROMPT,
                          variants=(rules, *extra_variants), **product_terms)
