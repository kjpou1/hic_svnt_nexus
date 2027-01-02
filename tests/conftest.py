"""Keeps every test away from the network and from the files of a real installation."""

import inspect
import os
import shutil
import socket
import sys
from collections.abc import Generator
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import pytest
from fixtures.workspace import owning

from hic_svnt_nexus.core.workspace import OwnedWorkspace

_PROJECT = Path(__file__).resolve().parents[1]
_PRIVATE_FILES = tuple(
    str(_PROJECT / name)
    for name in (
        "data",
        ".env",
        ".nexus-workspace.json",
        "config/nexus.toml",
        "config/mcp.toml",
        "config/mcp.toml.bak",
    )
    # The workspaces of all checkouts. So a test that forgets a folder of its own fails.
) + (os.path.expanduser("~/.nexus"),)
# In data/, but a part of the project.
_SHARED_FILE = str(_PROJECT / "data/.gitignore")
_FILE_EVENTS = {
    "open",
    "os.chmod",
    "os.link",
    "os.listdir",
    "os.mkdir",
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.scandir",
    "os.symlink",
    "os.truncate",
    "os.utime",
}
_private_accesses: list[str] = []
_PRIVATE_VARIABLES = ("NEXUS_", "LANGSMITH_", "LANGCHAIN_")


def _is_local(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode()
    if host in (None, "", "localhost"):
        return True
    try:
        return ip_address(str(host)).is_loopback or ip_address(str(host)).is_unspecified
    except ValueError:
        return False


def _guard_private_files(event: str, args: tuple[object, ...]) -> None:
    """Refuse the files of a real installation, for the tests and all code that they run."""
    if event not in _FILE_EVENTS:
        return
    for name in args[:2]:
        if not isinstance(name, str | os.PathLike):
            continue
        path = os.path.abspath(os.fspath(name))
        if path == _SHARED_FILE or not any(
            path == private or path.startswith(private + os.sep) for private in _PRIVATE_FILES
        ):
            continue
        # While it deletes a folder, shutil gives names relative to that one, and not to the
        # current directory. pytest deletes temporary folders in this way.
        frame = inspect.currentframe()
        caller = frame and frame.f_back
        if caller and caller.f_code.co_filename == shutil.__file__ and not os.path.isabs(name):
            continue
        _private_accesses.append(f"{event} {os.path.relpath(path, _PROJECT)}")
        raise PermissionError("tests must not use the files of a real installation")


# It cannot be removed, and also sees what a server does after its test has ended.
sys.addaudithook(_guard_private_files)


@pytest.fixture(autouse=True)
def private_accesses() -> Generator[list[str]]:
    """Fail a test that used private files, because an application may hide the error."""
    yield _private_accesses
    accesses = _private_accesses.copy()
    _private_accesses.clear()
    assert not accesses, f"the test used {accesses}"


@pytest.fixture
def workspace(tmp_path: Path) -> Generator[OwnedWorkspace]:
    """A workspace of this test alone, which a runtime needs to store anything."""
    with owning(tmp_path / "data") as owned:
        yield owned


@pytest.fixture(autouse=True)
def network_attempts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Generator[list[object]]:
    """Refuse other hosts, forget keys and settings, and leave the project's directory.

    Attempts also fail the test at its end, because an exporter hides its errors.
    """
    for name in list(os.environ):
        if name.startswith(_PRIVATE_VARIABLES):
            monkeypatch.delenv(name)
    # Relative paths, such as data/requests.jsonl and .env, now lead here.
    monkeypatch.chdir(tmp_path)
    # Child processes do not have the guard above. So ~/.nexus leads here for them too.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    attempts: list[object] = []

    def guard(target: object, name: str, position: int) -> None:
        original = getattr(target, name)

        def guarded(*args: Any, **kwargs: Any) -> Any:
            address = args[position]
            # Unix sockets have a path instead of a tuple.
            host = address[0] if isinstance(address, tuple) else address
            if (position == 0 or isinstance(address, tuple)) and not _is_local(host):
                attempts.append(host)
                raise OSError("tests must not use the network")
            return original(*args, **kwargs)

        monkeypatch.setattr(target, name, guarded)

    guard(socket, "getaddrinfo", 0)
    guard(socket.socket, "connect", 1)
    guard(socket.socket, "connect_ex", 1)
    yield attempts
    assert not attempts, f"the test tried to reach {attempts}"
