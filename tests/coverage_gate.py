"""Enforce package and critical-area line and branch coverage requirements.

Run after the complete optional-integration suite:
python -m tests.coverage_gate artifacts/unit-coverage.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys


def _counts(summary):
    keys = ('covered_lines', 'num_statements', 'covered_branches', 'num_branches')
    values = tuple(summary[key] for key in keys)
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError('Coverage counts must be non-negative integers')
    if values[0] > values[1] or values[2] > values[3]:
        raise ValueError('Covered counts cannot exceed total counts')
    return values


def _metrics(summaries):
    counts = [0, 0, 0, 0]
    for summary in summaries:
        counts = [left + right for left, right in zip(counts, _counts(summary))]
    if not counts[1]:
        raise ValueError('Coverage area contains no executable statements')
    return {'lines': 100 * counts[0] / counts[1],
            'branches': 100 * counts[2] / counts[3] if counts[3] else 100.}


def _thresholds(value):
    for key in ('lines', 'branches'):
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or not 0 <= number <= 100:
            raise ValueError('Coverage thresholds must be finite percentages in [0, 100]')
    return dict(value)


def evaluate(report, policy):
    if policy['schema_version'] != 1:
        raise ValueError('Unknown coverage-policy schema')
    if report.get('meta', {}).get('branch_coverage') is not True:
        raise ValueError('Branch coverage measurement is required; run pytest with --cov-branch')
    package = policy['package']
    rows = [{'name': 'Entire units package', 'actual': _metrics([report['totals']]),
             'minimum': _thresholds(package['minimum']),
             'target': _thresholds(package['release_target'])}]
    files = {}
    for filename, data in report['files'].items():
        normalized = filename.replace('\\', '/')
        start = normalized.find('commodex/')
        if start >= 0:
            normalized = normalized[start:]
        if normalized in files:
            raise ValueError('Ambiguous coverage file: ' + normalized)
        files[normalized] = data
    for area in policy['areas']:
        data = files[area['file']]
        if 'functions' in area:
            names = area['functions']
            if not names or len(names) != len(set(names)):
                raise ValueError('Function coverage groups must be non-empty and unique')
            summaries = [data['functions'][name]['summary'] for name in names]
        else:
            summaries = [data['summary']]
        rows.append({'name': area['name'], 'actual': _metrics(summaries),
                     'minimum': _thresholds(area['minimum']),
                     'target': _thresholds(area['target'])})
    failures = [f"{row['name']}: {metric} {row['actual'][metric]:.4f}% < {row['minimum'][metric]}% minimum"
                for row in rows for metric in ('lines', 'branches')
                if row['actual'][metric] < row['minimum'][metric]]
    return {'areas': rows, 'failures': failures,
            'next_milestone': _thresholds(package['next_milestone']),
            'release_target': _thresholds(package['release_target'])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--policy', type=Path, default=Path(__file__).with_name('coverage_policy.json'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    try:
        result = evaluate(json.loads(args.report.read_text(encoding='utf-8')),
                          json.loads(args.policy.read_text(encoding='utf-8')))
    except (KeyError, ValueError, OSError) as error:
        print('Invalid coverage evidence/policy: ' + str(error), file=sys.stderr)
        return 2
    print('Measured coverage | enforced minimum | target (reported separately)')
    for row in result['areas']:
        values = ['{lines:.2f}% lines / {branches:.2f}% branches'.format(**row[key])
                  for key in ('actual', 'minimum', 'target')]
        print(row['name'] + ': ' + ' | '.join(values))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    for failure in result['failures']:
        print('FAIL ' + failure, file=sys.stderr)
    return 1 if result['failures'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
