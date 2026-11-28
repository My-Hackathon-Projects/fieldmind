"""Server and pipeline modules must import without build-only packages.

CI installs only requirements.txt and requirements-dev.txt, so a module that imports a package
from requirements-build.txt at load time passes locally but breaks collection in CI.
"""

import ast
import re
import subprocess
import sys
from importlib.metadata import packages_distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN = re.compile(r"^([A-Za-z0-9_.-]+)==", re.MULTILINE)
CHECKED_PACKAGES = ("server", "pipeline")
IMPORT_TIMEOUT_S = 120

# Runs in a fresh interpreter: block the build-only modules, then import every project module.
CHECK = """
import importlib, sys
blocked = set(sys.argv[1].split(","))

class BlockBuildOnly:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise ImportError(f"{name} is a build-only package")
        return None

sys.meta_path.insert(0, BlockBuildOnly())
failed = []
for module in sys.argv[2:]:
    try:
        importlib.import_module(module)
    except ImportError as err:
        failed.append(f"{module}: {err}")
print("\\n".join(failed))
sys.exit(1 if failed else 0)
"""


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def locked(lock_file: str) -> set[str]:
    return {canonical(n) for n in PIN.findall((ROOT / lock_file).read_text())}


def build_only_distributions() -> set[str]:
    return (locked("requirements-build.txt") - locked("requirements.txt")
            - locked("requirements-dev.txt"))


def build_only_modules() -> set[str]:
    """Import names of the build-only distributions; exact where they are installed."""
    build_only = build_only_distributions()
    modules = {name.replace("-", "_") for name in build_only}
    for module, dists in packages_distributions().items():
        if any(canonical(d) in build_only for d in dists):
            modules.add(module)
    return modules


def project_modules() -> list[str]:
    return sorted(".".join(path.relative_to(ROOT).with_suffix("").parts)
                  for package in CHECKED_PACKAGES for path in (ROOT / package).rglob("*.py")
                  if path.name != "__init__.py")


def test_build_only_set_is_derived_from_the_locks() -> None:
    dists = build_only_distributions()
    assert {"torch", "transformers", "datasets", "tavily-python"} <= dists
    assert not {"pandas", "fastapi", "scikit-learn", "huggingface-hub"} & dists


def test_modules_import_without_build_only_packages() -> None:
    result = subprocess.run(
        [sys.executable, "-c", CHECK, ",".join(sorted(build_only_modules())), *project_modules()],
        capture_output=True, text=True, cwd=ROOT, timeout=IMPORT_TIMEOUT_S, check=False,
    )
    assert result.returncode == 0, (
        "Move the import of a build-only package into the function that needs it:\n"
        + result.stdout + result.stderr
    )


def imported_top_level_modules() -> set[str]:
    names: set[str] = set()
    for package in CHECKED_PACKAGES:
        for path in (ROOT / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names.add(node.module.split(".")[0])
    return names


def test_build_only_imports_have_typed_stubs() -> None:
    # CI type-checks without the build-only packages installed, so mypy must find their types in
    # typings/ rather than in a local site-packages that CI does not have.
    missing = sorted(name for name in imported_top_level_modules() & build_only_modules()
                     if not (ROOT / "typings" / name).is_dir()
                     and not (ROOT / "typings" / f"{name}.pyi").is_file())
    assert not missing, (
        "Add a typed stub under typings/ for each build-only package the code imports "
        f"(only the names it uses): {missing}")
