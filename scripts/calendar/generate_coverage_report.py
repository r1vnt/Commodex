"""Generate deterministic reference-data coverage from bundled evidence."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

if importlib.util.find_spec("commodex") is None:
    _SRC = Path(__file__).resolve().parents[2] / "src"
    if (_SRC / "commodex").is_dir() and str(_SRC) not in sys.path:
        sys.path.insert(0, str(_SRC))

from commodex.core.calendar.exchanges.coverage import reference_coverage_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='artifacts/calendar-reference/coverage.json')
    args = parser.parse_args()
    result = reference_coverage_report()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result['counts'], indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
