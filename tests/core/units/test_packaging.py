"""Distribution metadata, src/commodex namespace isolation, and installation acceptance."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
import pytest
from tests.core.units._test_layout import expected_files


def _env_with_src(repository_root: Path) -> dict[str, str]:
    env = dict(os.environ)
    src = str(repository_root / "src")
    env["PYTHONPATH"] = os.pathsep.join([src, env["PYTHONPATH"]]) if env.get("PYTHONPATH") else src
    return env


def test_metadata_and_current_supported_python_pint_versions(repository_root):
    from packaging.specifiers import SpecifierSet

    toml_data = tomllib.loads((repository_root / "pyproject.toml").read_text(encoding="utf-8"))
    metadata = toml_data["project"]
    assert metadata["name"] == "commodex"
    assert toml_data["tool"]["setuptools"]["packages"]["find"]["where"] == ["src"]
    assert toml_data["tool"]["setuptools"]["packages"]["find"]["include"] == ["commodex", "commodex.*"]
    assert sys.version.split()[0] in SpecifierSet(metadata["requires-python"])
    import pint

    assert pint.__version__ in SpecifierSet(metadata["dependencies"][0].removeprefix("pint"))


def test_import_without_optional_backends_and_no_network_side_effects(repository_root):
    program = """
import importlib.abc, sys, socket
blocked = {'numpy','pandas','pyarrow','pint_pandas','yaml','pyaga8','CoolProp','uncertainties'}
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in blocked:
            raise ModuleNotFoundError(fullname)
sys.meta_path.insert(0, Block())
def forbidden(*args, **kwargs):
    raise AssertionError('import attempted networking')
socket.create_connection = forbidden
import commodex.core.units as u
from commodex.core.units.advanced import calculate_z_factor
assert u.convert(u.Q_(1, 'kg'), 'g').magnitude == 1000
assert calculate_z_factor(u.Q_(100, 'kPa'), u.Q_(300, 'K'), method='ideal') == 1
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", program],
        env=_env_with_src(repository_root),
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("order", ["ascending", "descending", "permuted"])
def test_all_module_import_orders_are_cycle_safe(order, repository_root):
    names = sorted(
        "commodex.core.units." + name[:-3].replace("/", ".")
        for name in expected_files()
        if not name.endswith("__init__.py")
    )
    if order == "descending":
        names.reverse()
    elif order == "permuted":
        import random

        random.Random(444).shuffle(names)
    code = (
        "import importlib\n"
        + "".join("importlib.import_module(" + repr(name) + ")\n" for name in names)
        + "import commodex.core.units as u\nassert u.get_registry() is u.ureg\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env=_env_with_src(repository_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.release_install
def test_clean_wheel_and_source_distribution_installation(tmp_path, repository_root):
    import importlib.util

    output = tmp_path / "dist"
    output.mkdir(parents=True, exist_ok=True)
    clean_source = tmp_path / "source"
    clean_source.mkdir()
    for directory in ("src", "tests", "docs", "scripts"):
        shutil.copytree(repository_root / directory, clean_source / directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for filename in ("pyproject.toml", "pylock.toml", "MANIFEST.in", "requirements.txt", "README.md", "LICENSE_STATUS.md", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(repository_root / filename, clean_source / filename)
    if importlib.util.find_spec("build.__main__") is not None:
        build_cmd = [sys.executable, "-B", "-m", "build", "--no-isolation", "--outdir", str(output)]
    else:
        build_cmd = [
            sys.executable,
            "-B",
            "-c",
            "import setuptools.build_meta as bm, sys; out = sys.argv[1]; bm.build_sdist(out); bm.build_wheel(out)",
            str(output),
        ]
    build = subprocess.run(
        build_cmd,
        cwd=clean_source,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    wheel = next(output.glob("*.whl"))
    source = next(output.glob("*.tar.gz"))
    if importlib.util.find_spec('twine') is not None:
        metadata_check = subprocess.run([sys.executable, '-B', '-m', 'twine', 'check', '--strict', str(wheel), str(source)],
            capture_output=True, text=True, timeout=60)
        assert metadata_check.returncode == 0, metadata_check.stdout + metadata_check.stderr
    with zipfile.ZipFile(wheel) as archive:
        assert not any(name.startswith('commodex/units/') for name in archive.namelist())
        assert any(name.endswith('/licenses/LICENSE_STATUS.md') for name in archive.namelist())
        files = {
            name.removeprefix("commodex/core/units/")
            for name in archive.namelist()
            if name.startswith("commodex/core/units/") and name.endswith(".py")
        }
        assert files == expected_files()
        assert not any(name.startswith("core/") for name in archive.namelist())
        assert not any(name.startswith("tests/") or "/test_" in name or "/_test" in name for name in archive.namelist())
        assert not any("python_imports.json" in name for name in archive.namelist())
    with tarfile.open(source) as archive:
        assert any(name.endswith("/tests/core/units/_test_checklist.json") for name in archive.getnames())
        assert any(name.endswith('/scripts/calendar/reference_tools.py') for name in archive.getnames())
        assert any(name.endswith('/docs/calendar/quickstart.md') for name in archive.getnames())
    for artifact, label in ((wheel, "wheel"), (source, "sdist")):
        target = tmp_path / label
        installed = subprocess.run(
            [sys.executable, "-B", "-m", "pip", "install", "--no-cache-dir", "--no-index", "--no-deps", "--no-build-isolation", "--target", str(target), str(artifact)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert installed.returncode == 0, installed.stdout + installed.stderr
        # Reuse installed dependency directories, including user-site packages,
        # while -I excludes PYTHONPATH and the checkout from the smoke process.
        dependency_paths = [path for path in sys.path if Path(path).name == "site-packages"]
        code = (
            "import sys; sys.path.extend(" + repr(dependency_paths) + "); sys.path.insert(0,"
            + repr(str(target))
            + "); from pathlib import Path; import commodex.core.units as u; import commodex.core.units as cu; "
            + "assert Path(cu.__file__).is_relative_to(Path("
            + repr(str(target))
            + ")); from commodex.core.units.advanced import verify_registry_integrity, reference_records; "
            + "verify_registry_integrity(); assert u.CrudeAssay.brent().sulfur_percentage == .4; assert len(reference_records('natural_gas')) == 9"
        )
        smoke = tmp_path / "calendar_installed_smoke.py"
        shutil.copyfile(repository_root / "tests/calendar_installed_smoke.py", smoke)
        code += "; import runpy; runpy.run_path(" + repr(str(smoke)) + ", run_name='__main__')"
        checked = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
        assert checked.returncode == 0, checked.stdout + checked.stderr


@pytest.mark.release_install
def test_editable_installation_resolves_back_to_source(tmp_path, repository_root):
    target = tmp_path / "editable"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pip", "install", "--no-cache-dir", "--no-index", "--no-deps", "--no-build-isolation", "--target", str(target), "-e", str(repository_root)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    metadata = list(target.glob("commodex-*.dist-info/direct_url.json"))
    assert len(metadata) == 1, metadata
    assert json.loads(metadata[0].read_text(encoding="utf-8"))["dir_info"]["editable"] is True

    code = """
import importlib.util
from pathlib import Path
import site
import sys

site.addsitedir(sys.argv[1])
spec = importlib.util.find_spec('commodex.core.units')
assert spec is not None and spec.origin, 'Editable installation did not expose commodex.core.units'
actual = Path(spec.origin).resolve()
expected = Path(sys.argv[2]).resolve()
assert actual == expected, f'Editable installation resolved to {actual}; expected {expected}'
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", code, str(target), str(repository_root / "src/commodex/core/units/__init__.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
