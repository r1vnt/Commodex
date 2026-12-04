"""Selected authoritative publisher checkpoints; deliberately no full compliance claim."""
from decimal import Decimal as D
from pathlib import Path
import json
import math
import re
import pytest
from commodex.core.units import Q_
from commodex.core.units.thermodynamics import calculate_z_factor
from commodex.core.units.uncertainty import propagate_callable_uncertainty,propagate_uncertainty


FIXTURE=json.loads((Path(__file__).parent/'reference_data/standards/publisher_cases.json').read_text())


@pytest.mark.parametrize('case',FIXTURE['gas_z'],ids=lambda case:case['id'])
def test_nist_publisher_z_checkpoint_uses_exact_named_backend_and_pinned_source(case):
    pytest.importorskip(case['dependency'])
    assert re.fullmatch('[0-9a-f]{40}',case['source_revision'])
    assert re.fullmatch('[0-9a-f]{64}',case['source_sha256'])
    assert case['source_revision'] in case['source_url']
    assert case['source_kind']=='publisher_test_program'
    assert case['compliance_verified'] is False
    composition={name:float(fraction) for name,fraction in case['composition'].items()}
    actual=calculate_z_factor(Q_(D(case['pressure_kpa']),'kPa'),Q_(D(case['temperature_k']),'K'),
                              method=case['method'],molar_composition=composition)
    assert abs(D(str(actual))-D(case['expected_z'])) <= D(case['atol'])


@pytest.mark.parametrize('output',['R','X','Z'])
def test_jcgm_100_annex_h2_published_correlated_uncertainty_example(output):
    case=FIXTURE['uncertainty'][0]
    inputs={key:D(value) for key,value in case['inputs'].items()}
    observations=[[D(row[0]),D(row[1])/1000,D(row[2])] for row in case['observations']]
    count=len(observations)
    means=[sum((row[i] for row in observations),D(0))/count for i in range(3)]
    assert list(inputs.values())==means
    covariance=[[sum(((row[i]-means[i])*(row[j]-means[j]) for row in observations),D(0))/(count*(count-1))
                 for j in range(3)] for i in range(3)]
    sigmas={key:covariance[i][i].sqrt() for i,key in enumerate(inputs)}
    def function(values):
        z=values['V']/values['I']
        if output=='Z': return z
        trigonometric=math.cos if output=='R' else math.sin
        return z*D(str(trigonometric(float(values['phi']))))
    result=propagate_callable_uncertainty(function,inputs,sigmas,covariance=covariance)
    expected=case['expected'][output]
    assert abs(result.value-D(expected['value'])) <= D(case['atol'])
    assert abs(result.standard_uncertainty-D(expected['standard_uncertainty'])) <= D(case['uncertainty_atol'])
    # An independent analytical Jacobian also checks the numerical derivative route.
    voltage,current,phase=(float(inputs[key]) for key in ('V','I','phi'))
    if output=='Z': gradient=(1/current,-voltage/current**2,0)
    elif output=='R': gradient=(math.cos(phase)/current,-voltage*math.cos(phase)/current**2,-voltage*math.sin(phase)/current)
    else: gradient=(math.sin(phase)/current,-voltage*math.sin(phase)/current**2,voltage*math.cos(phase)/current)
    analytical=propagate_uncertainty(dict(zip(inputs,gradient)),sigmas,covariance=covariance,value=function(inputs))
    assert float(result.standard_uncertainty)==pytest.approx(float(analytical.standard_uncertainty),rel=1e-7)
    assert case['compliance_verified'] is False
