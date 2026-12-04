"""Standalone scalar price guards remain effective beneath public decorators."""
import inspect
import pytest
from tests.core.units.assays.test_price_properties import scalar_price_methods


@pytest.mark.parametrize('assay,method_name',scalar_price_methods())
@pytest.mark.parametrize('value',[float('nan'),float('inf'),float('-inf')],ids=['nan','positive-infinity','negative-infinity'])
def test_scalar_price_local_validators_reject_nonfinite_amounts(assay,method_name,value):
    method=getattr(assay,method_name)
    raw=method.__wrapped__
    arguments=(assay,value) if inspect.ismethod(method) else (value,)
    with pytest.raises(ValueError): raw(*arguments)
