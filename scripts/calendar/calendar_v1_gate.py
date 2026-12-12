"""Repository entry point for the evidence-based Calendar release gate."""
import importlib.util
from pathlib import Path


def main():
    # Resolve the repository-owned gate even when a third-party package is
    # named "tests" or this file is run directly from another directory.
    path = Path(__file__).resolve().parents[2] / 'tests' / 'calendar_v1_gate.py'
    spec = importlib.util.spec_from_file_location('_commodex_calendar_v1_gate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main()

if __name__ == "__main__":
    raise SystemExit(main())
