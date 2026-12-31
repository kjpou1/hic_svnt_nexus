"""Changing a configuration file without losing or mixing anything.

Shared by ``nexus.toml`` and ``mcp.toml``. What a file may contain is decided elsewhere.
"""

import hashlib
import os
import re
import stat
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from hic_svnt_nexus.core.config import ConfigurationError

# For a file that does not exist yet: only its owner may read it.
_NEW_FILE_MODE = 0o600


class SettingsConflictError(Exception):
    """The file is no longer the one that the client has seen."""


class SettingsRefusedError(Exception):
    """The change is not allowed or not valid. Nothing was saved.

    ``problems`` are settings with a reason; without a setting, it is about all of them.
    """

    def __init__(self, *problems: tuple[str, str]) -> None:
        super().__init__(
            "; ".join(f"{name}: {reason}" if name else reason for name, reason in problems)
        )
        self.problems = problems


def read_file(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    except OSError:
        raise ConfigurationError("the configuration file cannot be read") from None
    raise ConfigurationError("the configuration file is missing")


def identify(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def remove_section(text: str, section: str) -> str:
    """Remove the lines of a section, but no comments that follow its last setting.

    They may belong to the next section, and the library would remove them too.
    """
    lines = text.splitlines(keepends=True)
    header = re.compile(rf"\s*\[{re.escape(section)}\]\s*(#.*)?")
    start = next((i for i, line in enumerate(lines) if header.fullmatch(line.rstrip())), None)
    if start is None:
        return text
    end = start + 1
    for position in range(start + 1, len(lines)):
        line = lines[position].strip()
        if line.startswith("["):
            break
        if line and not line.startswith("#"):
            end = position + 1
    return "".join(lines[:start] + lines[end:])


def set_value(document: Any, path: str, value: object, create_table: Any) -> None:
    """Set the value at ``path``, or remove it if it is ``None``."""
    *tables, name = path.split(".")
    for table in tables:
        if table not in document:
            if value is None:
                return
            document[table] = create_table()
        document = document[table]
    if value is not None:
        document[name] = value
    elif name in document:
        del document[name]


@contextmanager
def temporary_copy(path: Path, content: bytes) -> Generator[Path]:
    """Provide ``content`` as a file beside ``path``, which may then replace something."""
    copy = _write_copy(path, content)
    try:
        yield copy
    finally:
        copy.unlink(missing_ok=True)


def _write_copy(path: Path, content: bytes) -> Path:
    """Write ``content`` completely to a new file beside ``path``, with its permissions."""
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".nexus-", suffix=".tmp")
    copy = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            os.fchmod(file.fileno(), _mode(path))
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
    except BaseException:
        copy.unlink(missing_ok=True)
        raise
    return copy


def _mode(path: Path) -> int:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return _NEW_FILE_MODE


def write_backup(path: Path, content: bytes) -> None:
    with temporary_copy(path, content) as copy:
        os.replace(copy, path.with_name(f"{path.name}.bak"))
