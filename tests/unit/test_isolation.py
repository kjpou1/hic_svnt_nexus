"""The guard of ``conftest.py`` that keeps tests away from the files of a real installation."""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from hic_svnt_nexus.core.config import WorkspaceConfig
from hic_svnt_nexus.core.workspace import OwnedWorkspace

PROJECT = Path(__file__).resolve().parents[2]
WORKSPACES = WorkspaceConfig().root.expanduser()


@pytest.mark.parametrize(
    "use",
    [
        lambda: (PROJECT / "data/requests.jsonl").read_bytes(),
        lambda: (PROJECT / "data/new.jsonl").write_bytes(b""),
        lambda: os.open(PROJECT / "data/requests.jsonl", os.O_RDONLY),
        lambda: list((PROJECT / "data/voice-diagnostics").iterdir()),
        lambda: (PROJECT / "data/new.jsonl").unlink(),
        lambda: (PROJECT / ".env").read_text(),
        lambda: (PROJECT / "config/nexus.toml").read_text(),
        lambda: (PROJECT / "config/mcp.toml").read_text(),
        lambda: (PROJECT / ".nexus-workspace.json").read_text(),
        lambda: list(WORKSPACES.iterdir()),
        lambda: (WORKSPACES / "new").mkdir(),
        lambda: Path("link").symlink_to(WORKSPACES),
        lambda: Path("link").hardlink_to(PROJECT / "config/nexus.toml"),
        lambda: os.utime(PROJECT / "data/requests.jsonl"),
        lambda: (PROJECT / "data").chmod(0o700),
    ],
)
def test_private_files_are_refused(use: Callable[[], object], private_accesses: list[str]) -> None:
    with pytest.raises(PermissionError):
        use()
    assert len(private_accesses) == 1
    private_accesses.clear()


def test_default_folders_are_temporary(tmp_path: Path, workspace: OwnedWorkspace) -> None:
    assert workspace.storage.is_relative_to(tmp_path)
    assert not workspace.workspace.path.is_relative_to(WORKSPACES)


def test_a_child_process_has_a_home_of_the_test(tmp_path: Path) -> None:
    """It has no guard, and would create the workspace of a person."""
    program = (
        "from hic_svnt_nexus.core.config import Settings;"
        "print(Settings().workspace.root.expanduser())"
    )
    child = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, check=True
    )
    assert Path(child.stdout.strip()) == tmp_path / "home/.nexus/workspaces"


def test_shared_files_can_be_read(private_accesses: list[str]) -> None:
    assert (PROJECT / "config/nexus.example.toml").read_text()
    assert (PROJECT / "config/mcp.example.toml").read_text()
    assert (PROJECT / "data/.gitignore").read_text()
    assert not private_accesses
