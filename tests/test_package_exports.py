"""Package-level exports stay complete, resolvable and in step with their modules."""

from __future__ import annotations

import importlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "scripts" / "generate_lazy_exports.py"


def _generator():
    spec = importlib.util.spec_from_file_location("generate_lazy_exports", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GENERATED = sorted(_generator().PACKAGES)


def test_generated_files_are_current() -> None:
    result = subprocess.run([sys.executable, "-I", str(GENERATOR), "--check"], capture_output=True, text=True,
                            check=False)
    assert result.returncode == 0, f"rerun scripts/generate_lazy_exports.py:\n{result.stdout}{result.stderr}"


@pytest.mark.parametrize("package", GENERATED)
def test_every_export_resolves_to_its_defining_object(package: str) -> None:
    name = "commodex." + package.replace("/", ".")
    module = importlib.import_module(name)
    assert list(module.__all__) == sorted(set(module.__all__), key=_generator().isort_key)
    for export in module.__all__:
        value = getattr(module, export)
        defining = importlib.import_module(module._EXPORTS[export], name)
        assert getattr(defining, export) is value
    for sub in module._SUBPACKAGES:
        assert getattr(module, sub).__name__ == f"{name}.{sub}"
    with pytest.raises(AttributeError):
        module.not_a_real_name  # noqa: B018 - the lazy loader must refuse unknown names


def test_importing_a_package_loads_no_modules_until_used() -> None:
    code = ("import sys, commodex.core.calendar.rolling as r; "
            "print(any(m.startswith('commodex.core.calendar.rolling.') for m in sys.modules))")
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True,
                            cwd=ROOT / "src")
    assert result.stdout.strip() == "False"


def test_instruments_package_exposes_its_layers_lazily() -> None:
    from commodex import instruments

    assert instruments.LAYERS[0] == "specifications" and set(instruments.FAMILIES) <= set(instruments.LAYERS)
    assert instruments.family("forwards") is importlib.import_module("commodex.instruments.forwards")
    assert instruments.payoffs.__name__ == "commodex.instruments.payoffs"
    assert instruments.futures.FuturesInstrument.__module__ == "commodex.instruments.futures.base"
    with pytest.raises(LookupError, match="Unknown instrument package"):
        instruments.family("options")
    with pytest.raises(AttributeError):
        instruments.options  # noqa: B018
