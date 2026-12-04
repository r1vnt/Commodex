"""Contract checks for assay extensions and independent conservation guards."""
from dataclasses import dataclass
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from commodex.core.units import validation as v


@v.validated_assay
@dataclass(frozen=True)
class GuardedModel:
    oil_yield_pct: float = 50
    meal_yield_pct: float = 40
    edible_yield_pct: float = 40
    dressed_yield_pct: float = 50
    recovery_pct: float = 90

    def raw_to_processed_mass(self, quantity, factor=1):
        return quantity * factor

    @staticmethod
    def doubled(value):
        return value * 2


@pytest.mark.parametrize('values,message', [({'recovery_pct': -1}, 'in \\[0, 100\\]'), ({'recovery_pct': 101}, 'in \\[0, 100\\]'), ({'oil_yield_pct': 70, 'meal_yield_pct': 40}, 'Combined mass yields'), ({'edible_yield_pct': 60, 'dressed_yield_pct': 50}, 'cannot exceed')])
def test_invalid_yield_and_hierarchical_mass_fractions_are_rejected(values, message):
    with pytest.raises(ValueError, match=message): GuardedModel(**values)


@pytest.mark.parametrize('factor', [D('-0.1'), D('1.01')])
def test_guard_rejects_model_outputs_that_violate_feedstock_conservation(factor):
    with pytest.raises(ValueError, match='feedstock mass balance'):
        GuardedModel().raw_to_processed_mass(u.Q_(D(2), 'kg'), factor)


def test_valid_closed_mass_balance_and_finite_static_results():
    model = GuardedModel(oil_yield_pct=60, meal_yield_pct=40)
    assert model.raw_to_processed_mass(u.Q_(D(2), 'kg'), D('.9')) == u.Q_(D('1.8'), 'kg')
    assert model.doubled(u.Q_(3, 'kg')) == u.Q_(6, 'kg')
    with pytest.raises(ValueError, match='finite'): model.doubled(float('inf'))


def test_non_dataclass_extensions_still_validate_nested_fields_and_results():
    @v.validated_assay
    class PlainModel:
        def __init__(self, parameters): self.parameters = parameters
        def result(self): return self.parameters
    assert PlainModel({'values': [1, D(2)]}).result()['values'] == [1, D(2)]
    with pytest.raises(ValueError, match='finite'):
        PlainModel({'values': [float('nan')]})


def test_validation_interfaces_resolve_to_the_same_registry_functions():
    for name in v.__all__:
        if hasattr(u, name):
            assert getattr(v, name) is getattr(u, name)
    with pytest.raises(AttributeError): getattr(v, 'missing_validator')


def test_keyword_quantity_arguments_receive_identical_physical_and_basis_guards():
    @v.validated_assay
    @dataclass(frozen=True)
    class KeywordModel:
        def raw_to_processed_mass(self, quantity, factor=D('0.9')):
            return quantity * factor

        def wmt_to_dmt(self, parcel):
            return u.Q_(parcel.magnitude * D('0.9'), 'dmt')

    model = KeywordModel()
    with pytest.raises(ValueError, match='non-negative physical mass'):
        model.raw_to_processed_mass(quantity=u.Q_(D(-1), 'kg'))
    with pytest.raises(ValueError, match='feedstock mass balance'):
        model.raw_to_processed_mass(quantity=u.Q_(D(2), 'kg'), factor=D('1.2'))
    with pytest.raises(ValueError, match='wet-basis input'):
        model.wmt_to_dmt(parcel=u.Q_(D(10), 'dmt'))
    assert model.wmt_to_dmt(parcel=u.Q_(D(10), 'wmt')) == u.Q_(D('9.0'), 'dmt')


def test_finite_tree_validates_nested_quantities_sets_and_arrays():
    from array import array

    @v.validated_assay
    class ContainerModel:
        def __init__(self, payload):
            self.payload = payload

        def compute(self, data):
            return data

    for bad_payload in (
        {'nested': u.Q_(float('nan'), 'kg')},
        [u.Q_(D('sNaN'), 'kg')],
        {float('inf')},
        frozenset([float('-inf')]),
        array('d', [1.0, float('nan')]),
    ):
        with pytest.raises(ValueError, match='finite'):
            ContainerModel(bad_payload)

    good = ContainerModel({'nested': u.Q_(D('2.5'), 'kg'), 'arr': array('d', [1.0, 2.0]), 'tags': frozenset([1, 2])})
    with pytest.raises(ValueError, match='finite'):
        good.compute(data={'bad': array('d', [float('inf')])})
    assert good.compute(data={'ok': array('d', [3.0, 4.0])})['ok'][0] == 3.0


def test_defensive_quantity_snapshot_deep_copies_mutable_array_magnitudes():
    from array import array

    @dataclass(frozen=True)
    class ArrayRecord(v._safety_QuantitySnapshot):
        measurement: object
        bundle: tuple

    raw_arr = array('d', [10.0, 20.0])
    rec = ArrayRecord(
        measurement=u.Q_(raw_arr, 'kg'),
        bundle=(u.Q_([1.0, 2.0], 'm'),),
    )
    view = rec.measurement
    view.magnitude[0] = 999.0
    assert list(rec.measurement.magnitude) == [10.0, 20.0]

    bundle_view = rec.bundle[0]
    bundle_view.magnitude[1] = -55.0
    assert list(rec.bundle[0].magnitude) == [1.0, 2.0]


def test_newly_added_processing_methods_and_decorators_enforce_mass_conservation():
    @v.validated_assay
    @dataclass(frozen=True)
    class ExtendedProcessingModel:
        def paddy_to_milled_mass(self, quantity, factor=D('0.7')):
            return quantity * factor

        def concentrate_yield_mass(self, quantity, factor=D('0.85')):
            return quantity * factor

        @v.mass_conserving
        def custom_beneficiation(self, quantity, factor=D('0.8')):
            return quantity * factor

        @v.mass_unchecked
        def raw_to_stoichiometric_oxide(self, quantity, factor=D('1.4')):
            return quantity * factor

        def processed_to_raw_mass(self, quantity, factor=D('1.25')):
            return quantity * factor

    model = ExtendedProcessingModel()
    for method_name in ('paddy_to_milled_mass', 'concentrate_yield_mass', 'custom_beneficiation'):
        assert getattr(model, method_name)(u.Q_(D(10), 'kg')).magnitude <= 10
        with pytest.raises(ValueError, match='feedstock mass balance'):
            getattr(model, method_name)(quantity=u.Q_(D(10), 'kg'), factor=D('1.05'))

    assert model.raw_to_stoichiometric_oxide(u.Q_(D(10), 'kg')) == u.Q_(D('14.0'), 'kg')
    assert model.processed_to_raw_mass(u.Q_(D(10), 'kg')) == u.Q_(D('12.50'), 'kg')
