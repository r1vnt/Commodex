"""Bare m3 is geometric volume, isolated from named normal/standard gas states."""
from decimal import Decimal
import pint
import pytest

from commodex.core.units import Q_


@pytest.mark.parametrize('spelling',['m3','m^3','m³'])
def test_direct_quantities_share_the_cubic_metre_spelling(spelling):
    assert Q_(Decimal(2),spelling).to('meter**3').magnitude==2
    assert (Q_(Decimal(10),spelling+'/hour')*Q_(Decimal(25),'hour')).to('meter**3').magnitude==250


@pytest.mark.parametrize('state',['Nm3','Sm3'])
def test_geometric_alias_cannot_bypass_gas_reference_conditions(state):
    with pytest.raises(pint.DimensionalityError):Q_(1,'m3').to(state)
