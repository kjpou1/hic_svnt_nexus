"""Where the files of a runtime are, and copying them from a checkout into its workspace.

Until 2027, they were in ``data/`` of the checkout, called the *old folder* here. One file in
the workspace decides which folder counts, so that there is never a second history:

- without it, the old folder, if it has files of a runtime;
- ``copying``: still the old folder. A copy was begun, and has not been completed;
- ``ready``: the workspace, whatever the old folder contains.

Whoever calls this must own the workspace. Every function blocks.
"""

import contextlib
import hashlib
import json
import os
import re
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from hic_svnt_nexus.core.config_files import temporary_copy

FORMAT = 1
_STATE = "storage.json"
# What was said, if it is stored. The name is that of ``observability.diagnostics.FOLDER``.
DIAGNOSTICS = "voice-diagnostics"
_FOLDERS = (DIAGNOSTICS, "mcp-fixtures")
# All that a runtime writes. Nothing else is copied or deleted, such as data/captures.
_RUNTIME_FILE = re.compile(
    r"[^/]+\.jsonl(\.\d+)?"
    r"|voice-diagnostics/\d{4}-\d{2}-\d{2}T\d{2}\.jsonl"
    r"|mcp-fixtures/[a-z0-9-]+\.json"
)
_UNIMPORTANT = {".gitignore", ".DS_Store", _STATE}
_CHUNK = 1024 * 1024


class WorkspaceError(Exception):
    """The workspace cannot be used. The message says what to do, and may contain paths."""


@dataclass(frozen=True, slots=True)
class OldFiles:
    """What the old folder contains, by the path below it."""

    files: tuple[str, ...] = ()
    # Not written by a runtime, so nothing here touches them.
    others: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _State:
    state: Literal["copying", "ready"]
    # The checksums of what was copied.
    files: Mapping[str, str]


def find_old_files(folder: Path) -> OldFiles:
    """List the old folder. Raises ``WorkspaceError`` if a link leads to another place."""
    found: list[str] = []
    others: list[str] = []
    with explain_failure(folder):
        check_no_link(folder)
        for entry in _list(folder):
            if entry.name in _FOLDERS:
                check_no_link(entry)
                names = [f"{entry.name}/{file.name}" for file in _list(entry)]
            else:
                names = [entry.name]
            for name in names:
                if _RUNTIME_FILE.fullmatch(name):
                    check_no_link(folder / name)
                    found.append(name)
                elif Path(name).name not in _UNIMPORTANT:
                    others.append(name)
    return OldFiles(tuple(found), tuple(others))


def find_storage(data: Path, old: Path) -> Path:
    """Return the folder that counts. Changes nothing."""
    check_no_link(data)
    if not data.is_dir():
        raise WorkspaceError(
            f"{data} is missing. Restore it, or create an empty folder there to begin anew"
        )
    state = _read_state(data)
    if state is not None and state.state == "ready":
        return data
    if not find_old_files(old).files:
        return data
    if state is None and find_old_files(data).files:
        raise WorkspaceError(f"{data} and {old} both have stored data. Move one of them elsewhere")
    return old


def choose_storage(data: Path, old: Path) -> Path:
    """Return the folder that counts. An empty start is decided once, and for good.

    Otherwise, files that an older Nexus writes later would replace the history.
    """
    storage = find_storage(data, old)
    if storage == data:
        state = _read_state(data)
        if state is None or state.state != "ready":
            with explain_failure(data):
                _write_state(data, _State("ready", {}))
    return storage


def copy_old_files(data: Path, old: Path) -> OldFiles:
    """Copy all files of a runtime into the workspace, and use them there from now on.

    The old ones stay as they are. Until the last step, they also stay the ones that count.
    After an interruption, it begins again. Raises ``WorkspaceError``.
    """
    if find_storage(data, old) == data:
        raise WorkspaceError(f"there is nothing to migrate: {data} is in use already")
    found = find_old_files(old)
    before = _describe_files(old, found)
    with explain_failure(data):
        _write_state(data, _State("copying", {}))
        # Of an earlier attempt: nothing else writes here in this state.
        for name in find_old_files(data).files:
            (data / name).unlink()
        checksums: dict[str, str] = {}
        for name in found.files:
            (data / name).parent.mkdir(mode=0o700, exist_ok=True)
            checksums[name] = _copy(old / name, data / name)
        for folder in {(data / name).parent for name in found.files} | {data}:
            _flush_folder(folder)
        for name, checksum in checksums.items():
            if _checksum(data / name) != checksum:
                raise WorkspaceError(f"the copy of {old / name} is not the same. Try again")
        # An older Nexus knows no lock, so this is the only way to notice it.
        again = find_old_files(old)
        if again.files != found.files or _describe_files(old, again) != before:
            raise WorkspaceError(
                f"{old} has changed meanwhile. Stop the Nexus that uses it, and try again"
            )
        _write_state(data, _State("ready", checksums))
        _flush_folder(data)
    return found


def delete_old_files(data: Path, old: Path) -> OldFiles:
    """Delete what was copied from the old folder, and return what is still there.

    Only files that are exactly those that were copied. Their copies may have expired since.
    """
    state = _read_state(data)
    if state is None or state.state != "ready" or not state.files:
        raise WorkspaceError("nothing was migrated from this folder, so nothing is deleted")
    present = find_old_files(old).files
    with explain_failure(old):
        for name, checksum in state.files.items():
            if name in present and _checksum(old / name) == checksum:
                (old / name).unlink()
    return find_old_files(old)


def check_no_link(path: Path) -> None:
    """Two checkouts could lead to the same place by a link, and both would own it."""
    if path.is_symlink():
        raise WorkspaceError(f"{path} is a link. Stored data must be in the folder itself")


# Small files of our own, which are replaced as a whole


def read_record(file: Path) -> dict[str, object] | None:
    """Return the content of one of our files, or ``None`` without it."""
    try:
        content = json.loads(file.read_bytes())
    except FileNotFoundError:
        return None
    except OSError as err:
        raise WorkspaceError(f"{file} cannot be read: {name_failure(err)}") from err
    except ValueError:
        raise damaged(file) from None
    if not isinstance(content, dict) or "format" not in content:
        raise damaged(file)
    if content["format"] != FORMAT:
        raise WorkspaceError(f"{file} was written by another version of Nexus")
    return content


def encode_record(content: Mapping[str, object]) -> bytes:
    return (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode()


def replace_record(file: Path, content: Mapping[str, object]) -> None:
    with temporary_copy(file, encode_record(content)) as copy:
        os.replace(copy, file)


def damaged(file: Path) -> WorkspaceError:
    return WorkspaceError(f"{file} is damaged. Restore it from a backup")


@contextmanager
def explain_failure(folder: Path) -> Generator[None]:
    try:
        yield
    except OSError as err:
        raise WorkspaceError(
            f"{folder} cannot be used: {name_failure(err)}. "
            "Correct the cause, or choose another folder with [workspace] root"
        ) from err


def name_failure(error: OSError) -> str:
    return os.strerror(error.errno) if error.errno else type(error).__name__


def _read_state(data: Path) -> _State | None:
    content = read_record(data / _STATE)
    if content is None:
        return None
    state, files = content.get("state"), content.get("files")
    if state not in ("copying", "ready") or not isinstance(files, dict):
        raise damaged(data / _STATE)
    # The names are used for deleting, so they may lead to no other file.
    if not all(_RUNTIME_FILE.fullmatch(name) for name in files):
        raise damaged(data / _STATE)
    return _State(state, files)


def _write_state(data: Path, state: _State) -> None:
    content = {
        "format": FORMAT,
        "state": state.state,
        "since": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": dict(state.files),
    }
    replace_record(data / _STATE, content)


def _list(folder: Path) -> list[Path]:
    try:
        return sorted(folder.iterdir())
    except FileNotFoundError:
        return []


def _describe_files(folder: Path, found: OldFiles) -> list[tuple[int, int, int]]:
    with explain_failure(folder):
        states = [(folder / name).stat() for name in found.files]
    return [(state.st_ino, state.st_size, state.st_mtime_ns) for state in states]


def _copy(source: Path, target: Path) -> str:
    """Copy one file to the disk with its times, and return the checksum of what was read."""
    checksum = hashlib.sha256()
    reader = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(reader, "rb") as original:
        writer = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(writer, "wb") as copy:
            while piece := original.read(_CHUNK):
                checksum.update(piece)
                copy.write(piece)
            copy.flush()
            state = os.fstat(original.fileno())
            os.utime(copy.fileno(), ns=(state.st_atime_ns, state.st_mtime_ns))
            os.fsync(copy.fileno())
    return checksum.hexdigest()


def _checksum(file: Path) -> str:
    with file.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def _flush_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        # Not every file system can do it for a folder.
        with contextlib.suppress(OSError):
            os.fsync(descriptor)
    finally:
        os.close(descriptor)
