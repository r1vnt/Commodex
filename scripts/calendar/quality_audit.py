"""Collect the requested static checks without treating missing tools as passes."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


CHECKS = {
    'lint': ('ruff', 'check', 'src/commodex/core/calendar', 'tests/core/calendar'),
    'format': ('ruff', 'format', '--check', 'src/commodex/core/calendar', 'tests/core/calendar'),
    'types': ('mypy', 'src/commodex/core/calendar', '--strict'),
    'dead_code': ('vulture', 'src/commodex/core/calendar', 'tests/core/calendar', '--min-confidence', '90'),
    'complexity': ('radon', 'cc', 'src/commodex/core/calendar', '-a', '-s'),
    'maintainability': ('radon', 'mi', 'src/commodex/core/calendar', '-s'),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='artifacts/calendar-quality')
    parser.add_argument('--checks', nargs='+', choices=tuple(CHECKS), default=tuple(CHECKS))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = {}
    for name in args.checks:
        command = [sys.executable, '-B', '-m', *CHECKS[name]]
        try:
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=600)
            code, log = result.returncode, result.stdout + result.stderr
        except subprocess.TimeoutExpired:
            code, log = 124, 'Check exceeded the 600-second bound.'
        (output / (name + '.txt')).write_text(log, encoding='utf-8')
        results[name] = {'exit_code': code, 'status': 'passed' if code == 0 else 'failed', 'command': command}
    report = {'schema_version': '1.0', 'checks': results,
        'note': 'Complexity metrics require review; a successful metrics command is not a complexity approval.'}
    (output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return int(any(row['exit_code'] for row in results.values()))


if __name__ == '__main__':
    raise SystemExit(main())
