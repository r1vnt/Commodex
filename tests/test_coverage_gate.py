"""Coverage gates must reject dilution, rounded-up results and absent evidence."""
import json
from pathlib import Path
import pytest
from tests.coverage_gate import evaluate, main


def test_release_policy_requires_every_statement_and_branch():
    policy = json.loads(Path(__file__).with_name('coverage_policy.json').read_text(encoding='utf-8'))
    assert policy['package']['minimum'] == policy['package']['release_target'] == {'lines':100,'branches':100}
    assert all(area['minimum'] == area['target'] == {'lines':100,'branches':100} for area in policy['areas'])


def sample():
    high = {'covered_lines': 1000, 'num_statements': 1000, 'covered_branches': 1000, 'num_branches': 1000}
    low = {'covered_lines': 9, 'num_statements': 10, 'covered_branches': 9, 'num_branches': 10}
    report = {'meta': {'branch_coverage': True}, 'totals': {'covered_lines': 1009, 'num_statements': 1010, 'covered_branches': 1009, 'num_branches': 1010},
              'files': {'C:\\checkout\\src\\commodex\\core\\units\\precision.py': {'summary': high, 'functions': {'rounding': {'summary': low}}}}}
    target = {'lines': 100, 'branches': 100}
    policy = {'schema_version': 1, 'package': {'minimum': {'lines': 90, 'branches': 90}, 'next_milestone': target, 'release_target': target},
              'areas': [{'name': 'Rounding', 'file': 'commodex/core/units/precision.py', 'functions': ['rounding'], 'minimum': {'lines': 95, 'branches': 95}, 'target': target}]}
    return report, policy


def test_large_modules_cannot_hide_a_critical_function_gap():
    result = evaluate(*sample())
    assert len(result['failures']) == 2
    assert all('Rounding' in failure for failure in result['failures'])
    assert result['areas'][0]['actual']['lines'] > 99


def test_function_counts_are_weighted_and_missing_evidence_cannot_pass():
    report, policy = sample()
    policy['areas'][0]['functions'] = ['missing_function']
    with pytest.raises(KeyError): evaluate(report, policy)
    policy['areas'][0]['file'] = 'commodex/core/units/missing.py'
    policy['areas'][0]['functions'] = ['rounding']
    with pytest.raises(KeyError): evaluate(report, policy)


def test_function_groups_use_weighted_counts_rather_than_average_percentages():
    report, policy = sample()
    functions = report['files'][next(iter(report['files']))]['functions']
    functions['one_line'] = {'summary': {'covered_lines': 1, 'num_statements': 1, 'covered_branches': 1, 'num_branches': 1}}
    policy['areas'][0]['functions'] = ['rounding', 'one_line']
    result = evaluate(report, policy)
    assert result['areas'][1]['actual']['lines'] == pytest.approx(1000/11)
    assert len(result['failures']) == 2


def test_release_targets_are_separate_from_enforced_minimums():
    report, policy = sample()
    policy['areas'][0]['minimum'] = {'lines': 90, 'branches': 90}
    result = evaluate(report, policy)
    assert not result['failures']
    assert result['areas'][1]['target'] == {'lines': 100, 'branches': 100}


def test_gate_uses_exact_counts_instead_of_display_rounded_percentages():
    report, policy = sample()
    report['files'][next(iter(report['files']))]['functions']['rounding']['summary'] = {
        'covered_lines': 9499, 'num_statements': 10000, 'covered_branches': 9499, 'num_branches': 10000, 'percent_covered': 95}
    assert len(evaluate(report, policy)['failures']) == 2


@pytest.mark.parametrize('invalid', [True, -1, 101, float('nan'), float('inf'), '95'])
def test_invalid_floors_are_rejected(invalid):
    report, policy = sample()
    policy['areas'][0]['minimum']['branches'] = invalid
    with pytest.raises(ValueError): evaluate(report, policy)


def test_no_branch_functions_still_require_complete_statement_coverage():
    report, policy = sample()
    report['files'][next(iter(report['files']))]['functions']['rounding']['summary'].update(covered_lines=9, num_statements=10, covered_branches=0, num_branches=0)
    result = evaluate(report, policy)
    assert len(result['failures']) == 1 and 'lines' in result['failures'][0]


def test_empty_coverage_cannot_be_reported_as_one_hundred_percent():
    report, policy = sample()
    report['totals'] = dict.fromkeys(report['totals'], 0)
    with pytest.raises(ValueError, match='no executable statements'): evaluate(report, policy)


def test_statement_only_measurement_cannot_pass_a_branch_coverage_gate():
    report, policy = sample()
    report['meta']['branch_coverage'] = False
    with pytest.raises(ValueError, match='--cov-branch'): evaluate(report, policy)


def test_cli_outputs_measurements_and_has_distinct_failure_statuses(tmp_path):
    report, policy = sample()
    report_path, policy_path, output = tmp_path/'coverage.json', tmp_path/'policy.json', tmp_path/'gates.json'
    report_path.write_text(json.dumps(report), encoding='utf-8')
    policy_path.write_text(json.dumps(policy), encoding='utf-8')
    arguments = [str(report_path), '--policy', str(policy_path), '--output', str(output)]
    assert main(arguments) == 1
    assert json.loads(output.read_text())['failures']
    policy['areas'][0]['minimum'] = {'lines': 90, 'branches': 90}
    policy_path.write_text(json.dumps(policy), encoding='utf-8')
    assert main(arguments) == 0
    report_path.write_text('{}', encoding='utf-8')
    assert main(arguments) == 2
