"""Import rules that keep the harness reusable outside Nexus."""

import ast
import re
import subprocess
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


def test_inference_contract_depends_on_the_tool_contract_only() -> None:
    # Not on the rest of the harness: a provider must not learn about runs or conversations.
    tools = "hic_svnt_nexus.harness.tools.contract"
    for file, allowed in (("inference.py", {tools}), ("tools/contract.py", set[str]())):
        for module in imported_modules(PACKAGE / "harness" / file) - allowed:
            assert module.split(".")[0] in sys.stdlib_module_names, f"{file} imports {module}"


def test_protocol_utilities_depend_on_the_standard_library_only() -> None:
    files = list((PACKAGE / "inference/protocols").rglob("*.py"))
    assert files
    for file in files:
        for module in imported_modules(file):
            assert module.split(".")[0] in sys.stdlib_module_names, f"{file.name} imports {module}"


def nexus_modules(path: str) -> set[str]:
    target = PACKAGE / path
    files = [target] if target.is_file() else list(target.rglob("*.py"))
    assert files
    modules = {module for file in files for module in imported_modules(file)}
    return {module for module in modules if module.startswith("hic_svnt_nexus.")}


def test_texts_of_prompts_depend_on_nothing() -> None:
    assert nexus_modules("prompts") == set()


def test_audio_formats_depend_on_nothing_and_speech_only_on_them() -> None:
    assert nexus_modules("core/audio.py") == set()
    assert nexus_modules("voice/speech.py") == {"hic_svnt_nexus.core.audio"}


def test_speech_adapters_know_neither_devices_nor_the_harness() -> None:
    allowed = (
        "hic_svnt_nexus.voice.speech",
        "hic_svnt_nexus.core.audio",
        "hic_svnt_nexus.core.config",
        "hic_svnt_nexus.inference.",
    )
    for path in ("inference/speech.py", "inference/stt", "inference/tts"):
        assert all(module.startswith(allowed) for module in nexus_modules(path)), path


def test_only_the_activation_knows_the_speech_adapters() -> None:
    adapters = ("hic_svnt_nexus.inference.stt.", "hic_svnt_nexus.inference.tts.")
    for file in PACKAGE.rglob("*.py"):
        if file != PACKAGE / "core/speech.py":
            assert not any(m.startswith(adapters) for m in imported_modules(file)), f"{file}"


def test_listening_knows_neither_detectors_nor_devices() -> None:
    assert nexus_modules("voice/vad.py") == set()
    assert nexus_modules("voice/endpointing.py") == set()
    assert nexus_modules("voice/audio.py") == {"hic_svnt_nexus.core.audio"}
    assert all(
        module.startswith("hic_svnt_nexus.voice.") for module in nexus_modules("voice/listening.py")
    )
    detectors = "hic_svnt_nexus.voice.detectors."
    for file in PACKAGE.rglob("*.py"):
        modules = imported_modules(file)
        if file != PACKAGE / "core/speech.py":
            assert not any(module.startswith(detectors) for module in modules), f"{file}"
        if file != PACKAGE / "voice/detectors/webrtc.py":
            assert "webrtcvad" not in modules, f"{file}"


def test_pipeline_knows_contracts_and_no_adapters() -> None:
    # Only for probabilities of languages, which are codes and numbers, and names of policies.
    assert nexus_modules("voice/models.py") == {
        "hic_svnt_nexus.harness.policies",
        "hic_svnt_nexus.voice.policies",
        "hic_svnt_nexus.voice.endpointing",
        "hic_svnt_nexus.voice.speech",
    }
    allowed = (
        "hic_svnt_nexus.voice.",
        "hic_svnt_nexus.harness.",
        "hic_svnt_nexus.devices.base",
        "hic_svnt_nexus.core.audio",
    )
    modules = nexus_modules("voice/pipeline.py")
    assert all(module.startswith(allowed) for module in modules), modules
    assert not any("detectors" in module for module in modules)


def test_what_was_said_reaches_few_places_only() -> None:
    """The separation of records from content is one of types, and not of filters."""
    content = "hic_svnt_nexus.voice.content"
    trace = "hic_svnt_nexus.voice.trace"
    diagnostics = "hic_svnt_nexus.observability.diagnostics"
    allowed = {
        content: {"voice/pipeline.py", "voice/trace.py", "observability/diagnostics.py"},
        trace: {"core/runtime.py"},
        diagnostics: {
            "core/runtime.py",
            "backend/routes/voice.py",
            "backend/routes/inference.py",
        },
        "hic_svnt_nexus.observability.turn_history": {
            "observability/diagnostics.py",
            "observability/inference_history.py",
            "backend/routes/voice.py",
        },
        # What models are sent and answer. No record, no log and no exporter is among them.
        "hic_svnt_nexus.harness.inspection": {
            "harness/engine.py",
            "harness/loop.py",
            "harness/generation.py",
            "harness/llm_router.py",
            "harness/context.py",
            "observability/diagnostics.py",
        },
        "hic_svnt_nexus.observability.inference_history": {"observability/diagnostics.py"},
    }
    for module, users in allowed.items():
        found = {
            str(file.relative_to(PACKAGE))
            for file in PACKAGE.rglob("*.py")
            if module in imported_modules(file)
        }
        assert found == users, module


def test_policies_of_skills_stay_outside_the_skills() -> None:
    assert nexus_modules("harness/policies.py") == set()
    assert nexus_modules("voice/policies.py") == {"hic_svnt_nexus.harness.policies"}
    assert not any("policies" in module for module in nexus_modules("skills"))


def test_pipelines_leave_all_answering_to_the_harness() -> None:
    """So a skill or a model exists once, whatever channel a request came from."""
    forbidden = (
        "hic_svnt_nexus.skills",
        "hic_svnt_nexus.inference.llm",
        "hic_svnt_nexus.harness.router",
        "hic_svnt_nexus.harness.skill",
        "hic_svnt_nexus.harness.inference",
        "hic_svnt_nexus.harness.generation",
    )
    for path in ("backend", "devices", "voice"):
        modules = nexus_modules(path)
        assert not any(module.startswith(forbidden) for module in modules), path


def test_only_the_runtime_provides_engines() -> None:
    users = {
        str(file.relative_to(PACKAGE))
        for file in PACKAGE.rglob("*.py")
        if "hic_svnt_nexus.harness.engine" in imported_modules(file)
    }
    # The pipeline is given its engine, and needs only the type.
    assert users == {"core/runtime.py", "voice/pipeline.py"}


def test_the_lifecycle_of_the_runtime_is_written_once() -> None:
    """Whoever creates a runtime uses ``async with``, which also handles a failed start."""
    files = [*PACKAGE.rglob("*.py"), *(PACKAGE.parents[1] / "scripts").glob("*.py")]
    calls = re.compile(r"\bruntime\.(start|stop)\(")
    assert not [file.name for file in files if calls.search(file.read_text(encoding="utf-8"))]


def test_engine_knows_no_kind_of_router() -> None:
    tree = ast.parse((PACKAGE / "harness/engine.py").read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "hic_svnt_nexus.harness.router"
        for alias in node.names
    }
    assert imported == {
        "RouteAttempt",
        "RouteDecision",
        "RouteOutcome",
        "Router",
        "Unrouted",
    }


def test_only_the_runtime_chooses_routers() -> None:
    users = {
        str(file.relative_to(PACKAGE))
        for file in PACKAGE.rglob("*.py")
        if "CompositeRouter" in file.read_text(encoding="utf-8")
    }
    assert users == {"core/runtime.py", "harness/router.py"}


def test_skill_contract_and_implementation_do_not_depend_on_routing() -> None:
    for file in ("harness/skill.py", "skills/registry.py", "skills/datetime/skill.py"):
        assert "hic_svnt_nexus.harness.router" not in imported_modules(PACKAGE / file)


def test_the_tool_contract_depends_on_the_standard_library_only() -> None:
    for module in imported_modules(PACKAGE / "harness/tools/contract.py"):
        assert module.split(".")[0] in sys.stdlib_module_names, f"imports {module}"


def test_there_is_one_way_to_mcp_servers_and_it_needs_no_model() -> None:
    libraries = ("mcp", "mcp_types", "httpx2", "jsonschema", "referencing")
    folder = PACKAGE / "integrations/mcp"
    for file in PACKAGE.rglob("*.py"):
        used = {module.split(".")[0] for module in imported_modules(file)}
        if not file.is_relative_to(folder):
            assert not used.intersection(libraries), f"{file}"
    # Neither engines, routers, conversations, models nor the Lab. So whoever wants a tool, by
    # hand or for a model, comes to it and not the other way round.
    allowed = (
        "hic_svnt_nexus.integrations.mcp.",
        "hic_svnt_nexus.core.config",
        "hic_svnt_nexus.harness.tools.contract",
    )
    modules = nexus_modules("integrations/mcp")
    assert all(module.startswith(allowed) for module in modules), modules


def test_the_mcp_library_is_not_loaded_at_the_start() -> None:
    code = "import sys, hic_svnt_nexus.backend.app; print('mcp' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"


def test_lab_uses_contracts_and_nothing_depends_on_it() -> None:
    for file in PACKAGE.rglob("*.py"):
        modules = imported_modules(file)
        if file.is_relative_to(PACKAGE / "lab"):
            nexus = {module for module in modules if module.startswith("hic_svnt_nexus.")}
            allowed = (
                "hic_svnt_nexus.lab.",
                "hic_svnt_nexus.devices.base",
                "hic_svnt_nexus.voice.speech",
                "hic_svnt_nexus.voice.listening",
                "hic_svnt_nexus.voice.tuning",
                "hic_svnt_nexus.voice.vad",
                "hic_svnt_nexus.core.audio",
                # The only exception to "never the harness"; see ADR 0007.
                "hic_svnt_nexus.harness.tools.contract",
            )
            assert all(module.startswith(allowed) for module in nexus), f"{file} imports {nexus}"
        elif file not in (PACKAGE / "backend/routes/lab.py", PACKAGE / "backend/app.py"):
            assert not any(m.startswith("hic_svnt_nexus.lab") for m in modules), f"{file}"


def test_the_page_is_made_for_no_service() -> None:
    frontend = PACKAGE.parents[1] / "frontend"
    files = [file for file in frontend.rglob("*") if file.suffix in (".js", ".css", ".html")]
    assert len(files) > 20
    assert not [file for file in files if "tavily" in file.read_text().lower()]
