"""Unit contracts presented to future calendar, valuation, portfolio and risk modules."""
import commodex.core.units.processing as _domain_processing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal as D
import pytest
import pint
import commodex.core.units as u


@pytest.mark.parametrize('day,expected',[(datetime(2026,3,29),23),(datetime(2026,10,25),25)])
def test_calendar_delivery_duration_and_daylight_saving_unit_contract(day,expected):
    zone = ZoneInfo('Europe/London')
    start = day.replace(tzinfo=zone)
    end = day.replace(day=day.day+1,tzinfo=zone)
    duration = u.Q_((end.astimezone(timezone.utc)-start.astimezone(timezone.utc)).total_seconds(),'second').to('hour')
    assert duration.magnitude == expected
    assert (u.Q_(1,'MW_e')*duration).to('MWh_e').magnitude == expected


@pytest.mark.parametrize('name,source,target',[
    ('settlement','USD/MWh_e*MWh_e','USD'),('market_data','EUR/mt','EUR/kg'),
    ('forward_curve','USD/bbl','USD/liter'),('volatility','USD/MWh_e','USD/kWh_e'),
    ('fundamentals','kg/hour*hour','kg'),('power_valuation','USD/MWh_e*MW_e*hour','USD'),
    ('emissions_valuation','EUR/EUA*EUA','EUR'),('pricing_input','USD/mt*mt','USD'),
    ('spread','USD/MWh_e','USD/kWh_e'),('physical_asset','MW_e*hour','MWh_e'),
    ('trading','USD/bbl*bbl','USD'),('portfolio','mt','kg'),('greek','USD/(USD/MWh_e)','MWh_e'),
    ('risk_aggregation','USD','USD'),('instrument','contract*bbl/contract','bbl'),
    ('contract_multiplier','item*kg/item','kg')])
def test_future_module_quantity_contracts(name,source,target):
    assert u.Q_(D(1),source).to(target).magnitude > 0


def test_power_spread_contract_applies_generation_process_before_aggregation():
    fuel_cost = _domain_processing.GenerationProcess(efficiency=D('.5')).convert(u.Q_(D(30),'EUR/MWh_th'),'EUR/MWh_e')
    spread = u.Q_(D(100),'EUR/MWh_e')-fuel_cost
    assert spread.magnitude == 40
    with pytest.raises(pint.DimensionalityError):
        u.Q_(100,'EUR/MWh_e')-u.Q_(30,'EUR/MWh_th')


def test_physical_position_and_exposure_quantity_signed_contracts():
    # PhysicalQuantity enforces non-negative physical mass/volume/gas_volume
    phys = u.PhysicalQuantity(D(1000), "bbl", location="Rotterdam", commodity_id="crude_oil_brent")
    assert phys.magnitude == D(1000)
    assert phys.to("liter").magnitude > D(158000)
    with pytest.raises(u.InvalidPhysicalStateError):
        u.PhysicalQuantity(D(-10000), "bbl")
    with pytest.raises(u.InvalidPhysicalStateError):
        u.PhysicalQuantity(u.Q_(D(-5), "Sm3"))
    with pytest.raises(u.InvalidPhysicalStateError):
        phys - u.PhysicalQuantity(D(2000), "bbl")

    # Raw Quantity negative physical conversion remains strictly blocked
    with pytest.raises(u.InvalidPhysicalStateError):
        u.convert(u.Q_(D(-10000), "bbl"), "metric_ton", assay=u.CrudeAssay.brent())

    # Signed PositionQuantity converts short barrels to negative metric tons cleanly
    short_pos = u.PositionQuantity(D(-10000), "bbl", instrument_id="ICE:BRN", book="CRUDE_EU")
    assert short_pos.is_short and not short_pos.is_long and not short_pos.is_flat
    short_mt = u.convert(short_pos, "metric_ton", assay=u.CrudeAssay.brent())
    assert isinstance(short_mt, u.PositionQuantity)
    assert short_mt.instrument_id == "ICE:BRN"
    assert short_mt.magnitude < D(-1300)

    long_mt = (-short_pos).convert("metric_ton", assay=u.CrudeAssay.brent())
    assert long_mt.is_long
    assert (short_mt + long_mt).is_flat
    assert short_pos.abs_physical().magnitude == D(10000)
    assert (2 * short_pos / 2).magnitude == D(-10000)
    assert short_pos.to_dict()["quantity_kind"] == "position"

    # Signed ExposureQuantity converts with return_metadata=True & False
    short_exp = u.ExposureQuantity(u.Q_(D(-5000), "bbl"), risk_factor="BRENT_FRONT", horizon="1M")
    assert short_exp.is_short and not short_exp.is_long
    exp_res = u.convert(short_exp, "metric_ton", assay=u.CrudeAssay.brent(), return_metadata=True)
    assert exp_res.quantity.magnitude < D(-650)
    assert short_exp.to_position(book="RISK").is_short

    # Guard against silent cross-semantic addition & invalid construction
    with pytest.raises(TypeError):
        _ = phys + short_pos
    with pytest.raises(TypeError):
        u.PhysicalQuantity(u.Q_(1, "kg"), "g")
    with pytest.raises(TypeError):
        u.PhysicalQuantity(10)
    with pytest.raises(ZeroDivisionError):
        _ = short_pos / 0

