"""Capture externally obtained BENCHMARK.SCHEDULES documents; preserve unknown publication times."""
if __package__:
    from .reference_tools import main
else:
    from reference_tools import main

if __name__ == "__main__":
    raise SystemExit(main("BENCHMARK.SCHEDULES"))
