"""Keeps every test away from the network and from the files of a real installation."""

import os
import socket
from collections.abc import Generator
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import pytest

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
