"""Import rules that keep the harness reusable outside Nexus."""

import ast
import sys
from pathlib import Path

PACKAGE = Path(__file__).parents[2] / "src" / "hic_svnt_nexus"


def imported_modules(file: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{file} uses a relative import"
            modules.add(node.module or "")
    return modules


def test_harness_depends_only_on_itself_and_the_standard_library() -> None:
    files = list((PACKAGE / "harness").rglob("*.py"))
    assert files
    for file in files:
        for module in imported_modules(file):
            allowed = (
                module.startswith("hic_svnt_nexus.harness.")
                or module.split(".")[0] in sys.stdlib_module_names
            )
            assert allowed, f"{file.name} imports {module}"


def test_inference_contract_depends_on_the_standard_library_only() -> None:
    # Not even on the harness: a provider must not learn about runs or conversations.
    for module in imported_modules(PACKAGE / "harness/inference.py"):
        assert module.split(".")[0] in sys.stdlib_module_names, f"imports {module}"


def test_protocol_utilities_depend_on_the_standard_library_only() -> None:
    files = list((PACKAGE / "inference/protocols").rglob("*.py"))
    assert files
    for file in files:
        for module in imported_modules(file):
            assert module.split(".")[0] in sys.stdlib_module_names, f"{file.name} imports {module}"


def test_skill_contract_and_implementation_do_not_depend_on_routing() -> None:
    for file in ("harness/skill.py", "skills/registry.py", "skills/datetime/skill.py"):
        assert "hic_svnt_nexus.harness.router" not in imported_modules(PACKAGE / file)
