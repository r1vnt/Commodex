from datetime import date
from decimal import Decimal

import pytest

from commodex.core import conventions as cv
from commodex.core.conventions import protocols


class ExternalCatalogue:
    provider_id = "example"

    def __init__(self, *specs: cv.ConventionSpec):
        self.specs = specs

    def get_convention(
        self, convention_id: str, *, context: cv.ConventionContext | None = None
    ) -> cv.ConventionSpec:
        for spec in self.specs:
            if spec.convention_id == convention_id:
                spec.validate_context(context or cv.ConventionContext())
                return spec
        raise KeyError(convention_id)

    def list_conventions(
        self, *, family: cv.ConventionFamily | None = None
    ) -> tuple[cv.ConventionSpec, ...]:
        return tuple(s for s in self.specs if family is None or s.family == family)


class RequireBasis:
    def validate(
        self, spec: cv.ConventionSpec, *, context: cv.ConventionContext | None = None
    ) -> None:
        if "basis" not in spec.parameters:
            raise ValueError("Missing basis")


def test_external_catalogue_snapshot():
    day = cv.ConventionSpec("D", "day_count", "1", {"basis": 360})
    gas = cv.ConventionSpec("G", "settlement", "1", required_context={"market_id"})
    provider = ExternalCatalogue(day, gas)
    assert isinstance(provider, cv.ConventionProvider)
    assert cv.ConventionProviderProtocol is cv.ConventionProvider
    assert provider.list_conventions(family=cv.ConventionFamily.DAY_COUNT) == (day,)
    registry = cv.ConventionRegistry()
    registry.register_provider(provider)
    context = cv.ConventionContext(market_id="GB")
    assert registry.resolve("G", context).spec == provider.get_convention("G", context=context)
    provider.specs = ()
    assert registry.resolve("D").spec == day
    with pytest.raises(ValueError, match="market_id"):
        registry.resolve("G")


def test_failed_import_preserves_existing_versions():
    registry = cv.ConventionRegistry()
    original = cv.ConventionSpec("D", "day_count", "1")
    registry.register(original)
    revision = cv.ConventionSpec("D", "day_count", "2", {"basis": 360})
    provider = ExternalCatalogue(revision, original)
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register_provider(provider)
    assert registry.resolve("D").spec is original
    validator = RequireBasis()
    assert isinstance(validator, cv.ConventionValidatorProtocol)
    with pytest.raises(ValueError, match="Missing basis"):
        registry.register_provider(provider, validator=validator)
    assert registry.resolve("D").spec is original


def test_invalid_provider():
    registry = cv.ConventionRegistry()
    with pytest.raises(TypeError, match="ConventionProvider"):
        registry.register_provider(object())
    provider = ExternalCatalogue()
    provider.provider_id = " "
    with pytest.raises(ValueError, match="provider_id"):
        registry.register_provider(provider)


def test_independent_family_capabilities():
    class Example:
        def year_fraction(
            self, start: date, end: date, *, context: cv.ConventionContext | None = None
        ) -> Decimal:
            return Decimal((end - start).days) / 360

    assert isinstance(Example(), cv.DayCountConventionProtocol)
    assert not isinstance(Example(), cv.SettlementConventionProtocol)
    for name in protocols.__all__:
        protocol = getattr(protocols, name)
        assert getattr(cv, name) is protocol
        assert not isinstance(object(), protocol)
