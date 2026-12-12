"""normalize data using the shared deterministic acquisition pipeline."""
if __package__:
    from .reference_tools import main
else:
    from reference_tools import main

if __name__ == "__main__":
    raise SystemExit(main(action="normalize"))
