"""The dependency rule: core/ imports only the standard library, pydantic and itself.

This is an allowlist, on purpose. A denylist of vendors would let a new vendor slip in
unnoticed; an allowlist fails on anything not named here. It is what keeps the whole
flow runnable against a fake LLM and a vendor swap down to one file.
"""

import ast
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).parents[2] / "src" / "sazon_screening" / "core"
ALLOWED_THIRD_PARTY = {"pydantic"}


def _imported_modules(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: use absolute imports"
            modules.add(node.module or "")
    return modules


@pytest.mark.parametrize("path", sorted(CORE.glob("*.py")), ids=lambda p: p.name)
def test_core_file_imports_only_allowed_modules(path):
    for module in _imported_modules(path):
        top = module.split(".")[0]
        ok = (
            top in sys.stdlib_module_names
            or top in ALLOWED_THIRD_PARTY
            or module == "sazon_screening.core"
            or module.startswith("sazon_screening.core.")
        )
        assert ok, f"core/{path.name} imports {module!r}"


def test_the_rule_actually_catches_a_forbidden_import(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import psycopg\nfrom sazon_screening.adapters import llm\n")
    assert {"psycopg", "sazon_screening.adapters"} == _imported_modules(bad)
