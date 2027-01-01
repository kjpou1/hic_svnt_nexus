"""The guard of ``conftest.py`` that keeps tests away from the files of a real installation."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from hic_svnt_nexus.core.config import JsonlConfig
from hic_svnt_nexus.observability.diagnostics import FOLDER

PROJECT = Path(__file__).resolve().parents[2]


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
    ],
)
def test_private_files_are_refused(use: Callable[[], object], private_accesses: list[str]) -> None:
    with pytest.raises(PermissionError):
        use()
    assert len(private_accesses) == 1
    private_accesses.clear()


def test_default_folders_are_temporary(tmp_path: Path) -> None:
    for path in (JsonlConfig().path, FOLDER):
        assert path.resolve().is_relative_to(tmp_path.resolve())


def test_shared_files_can_be_read(private_accesses: list[str]) -> None:
    assert (PROJECT / "config/nexus.example.toml").read_text()
    assert (PROJECT / "config/mcp.example.toml").read_text()
    assert (PROJECT / "data/.gitignore").read_text()
    assert not private_accesses
