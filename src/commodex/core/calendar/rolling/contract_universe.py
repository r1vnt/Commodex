"""Reuse the product listing-cycle engine, including irregular maturities and prompts."""

from ..lifecycle.types import instant
from .exceptions import InvalidRollSpecification, RollInformationLeakError
from .types import RollContract


class ContractCycleUniverse:
    def __init__(
        self,
        cycle,
        *,
        timezone,
        reference_factory,
        lifecycle_provider,
        maturity_provider,
        listing_availability_provider,
    ):
        self.cycle, self.timezone = cycle, timezone
        self.reference_factory, self.lifecycle_provider = (
            reference_factory,
            lifecycle_provider,
        )
        self.maturity_provider, self.listing_availability_provider = (
            maturity_provider,
            listing_availability_provider,
        )

    def get_roll_contracts(self, product_id, as_of):
        from ..contract_cycles import get_contract_chain_as_of
        from ..cycles.historical import ListingLedger, get_listed_contracts_as_of

        as_of = instant(as_of)
        reference_date = as_of.to_local(self.timezone).naive.date()
        if isinstance(self.cycle, ListingLedger):
            listings = get_listed_contracts_as_of(
                self.cycle, as_of, reference_date=reference_date, product_id=product_id
            )
        else:
            listings = get_contract_chain_as_of(
                self.cycle, reference_date=reference_date, as_of=as_of, as_listings=True
            )
        result = []
        for listing in listings:
            if listing.product_id != product_id:
                raise InvalidRollSpecification(
                    "Listing cycle belongs to a different product."
                )
            reference = self.reference_factory(listing)
            if reference.product_id != product_id or reference.tenor != listing.tenor:
                raise InvalidRollSpecification(
                    "Listing adapter changed product identity or tenor."
                )
            known_at = instant(self.listing_availability_provider(listing, as_of))
            if known_at > as_of:
                raise RollInformationLeakError(
                    "Listing adapter returned future information."
                )
            result.append(
                RollContract(
                    reference,
                    self.lifecycle_provider(reference, as_of),
                    self.maturity_provider(reference, as_of),
                    listed_at=listing.first_listing_at,
                    listing_known_at=known_at,
                    is_projected=listing.is_projected,
                )
            )
        return tuple(result)
