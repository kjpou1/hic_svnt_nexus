"""Workspaces: where the data of a checkout belongs, and which process may change it.

A *checkout* is the folder in which Nexus is started, such as a worktree. Its *workspace* is
a folder outside of it that stays, also when the branch changes or the checkout is removed.
Two files have to agree: the marker in the checkout names the workspace, and the workspace
names its checkout. So a marker that was copied to another checkout is noticed.

A workspace has one owner at a time. The operating system keeps the lock and releases it
however the process ends. This prevents accidents. It stops no code that ignores the rule.
See ADR 0017. Every function here blocks.
"""

import contextlib
import fcntl
import json
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeGuard
from uuid import UUID, uuid4

from hic_svnt_nexus.core.config_files import temporary_copy
from hic_svnt_nexus.core.storage import (
    DIAGNOSTICS,
    FORMAT,
    OldFiles,
    WorkspaceError,
    check_no_link,
    choose_storage,
    copy_old_files,
    damaged,
    delete_old_files,
    encode_record,
    explain_failure,
    find_old_files,
    find_storage,
    name_failure,
    read_record,
    replace_record,
)

_LOGGER = logging.getLogger(__name__)

MARKER = ".nexus-workspace.json"
"""In the checkout, and ignored by Git."""
_DESCRIPTION = "workspace.json"
# Who has the lock, for messages only. It may be left behind, and proves nothing.
_OWNER = "runtime.json"
# For an owner that is just ending, or somebody who only looks whether there is one.
_LOCK_SECONDS = 0.5
# A name may have 255 bytes, and the identifier needs 37 of them.
_MAX_NAME_BYTES = 200
_INSTRUCTIONS = """\
<!--
Instructions for the Nexus that uses this workspace. Nexus does not read this file yet.
It is not the AGENTS.md of the source code, which is for coding agents.
-->
"""


@dataclass(frozen=True, slots=True)
class Workspace:
    """Its identity is ``id``. The name of the folder only helps people."""

    id: str
    path: Path
    checkout: Path

    @property
    def data(self) -> Path:
        return self.path / "data"

    @property
    def old_data(self) -> Path:
        """Where the data was before there were workspaces. See ``core/storage.py``."""
        return self.checkout / "data"

    @property
    def instructions(self) -> Path:
        return self.path / "AGENTS.md"


class OwnedWorkspace:
    """A workspace that this process may change. Only ``claim_workspace`` provides one.

    Whoever writes or deletes stored data holds it meanwhile. The lock is released when the
    block of ``claim_workspace`` has ended *and* nobody holds it any more, so that a disk
    which answers late cannot change what belongs to the next owner.
    """

    def __init__(
        self, workspace: Workspace, start_id: str, storage: Path, lock: contextlib.ExitStack
    ) -> None:
        self.workspace = workspace
        # Of this start of Nexus. The workspace outlives it.
        self.start_id = start_id
        # Where the runtime keeps its files. No component looks for a place by itself.
        self.storage = storage
        self._lock = lock
        # Threads hold it too.
        self._guard = threading.Lock()
        # The first one is the block itself.
        self._holders = 1
        self._has_ended = False
        self._has_runtime = False

    def locate(self, name: str) -> Path:
        """Return the path of ``name`` in the storage, which no link may lead out of."""
        path = self.storage / name
        check_no_link(self.storage)
        check_no_link(path)
        return path

    @contextmanager
    def hold(self) -> Generator[None]:
        """Keep the workspace in this block. Raises ``WorkspaceError`` if it was released."""
        with self._guard:
            if self._has_ended:
                raise WorkspaceError("the workspace is not owned any more")
            self._holders += 1
        try:
            yield
        finally:
            self._release()

    @contextmanager
    def use_for_runtime(self) -> Generator[None]:
        """Like ``hold``, for the one runtime that may use the workspace at a time.

        Whatever an earlier one has left behind, such as a thread that waits for a disk, has to
        end first. It would write to the same files, and delete by its own limits.
        """
        with self.hold():
            with self._guard:
                if self._has_runtime:
                    raise WorkspaceError("another runtime of this process uses the workspace")
                # Besides the block of ``claim_workspace`` and this one.
                if self._holders > 2:
                    raise WorkspaceError(
                        "an earlier runtime of this process is still storing; try again later"
                    )
                self._has_runtime = True
            try:
                yield
            finally:
                with self._guard:
                    self._has_runtime = False

    def _end(self) -> None:
        with self._guard:
            self._has_ended = True
            is_held = self._holders > 1
        if is_held:
            _LOGGER.error(
                "Storing has not ended yet. The workspace stays locked until it has, or until "
                "this process ends"
            )
        self._release()

    def _release(self) -> None:
        with self._guard:
            self._holders -= 1
            is_last = self._holders == 0
        if is_last:
            self._lock.close()


@dataclass(frozen=True, slots=True)
class Owner:
    """What the present owner says about itself. Unknown if that cannot be read."""

    pid: int | None = None
    started_at: str | None = None

    def __str__(self) -> str:
        if self.pid is None:
            return "another process"
        return f"process {self.pid}, started at {self.started_at}"


def find_workspace(checkout: Path, root: Path) -> Workspace | None:
    """Return the workspace of ``checkout``, or ``None`` without one. Changes nothing.

    Raises ``WorkspaceError`` if there is a marker that leads to no workspace of this checkout.
    """
    identifier = _read_marker(checkout)
    if identifier is None:
        return None
    folder = _find_folder(root, identifier)
    marker = checkout / MARKER
    if folder is None:
        raise WorkspaceError(
            f"the workspace {identifier} of this folder is not in {root}. Restore it, or "
            f"correct [workspace] root. To begin with an empty one, delete {marker}"
        )
    workspace = _load(folder, identifier)
    if not _is_same(workspace.checkout, checkout):
        raise WorkspaceError(
            f"{marker} belongs to the workspace of {workspace.checkout}. If this folder is a "
            "copy, delete that file here, and Nexus creates a workspace for this folder. If "
            f"the folder was moved, run: nexus workspace --attach {identifier}"
        )
    return workspace


def open_workspace(checkout: Path, root: Path, *, is_temporary: bool = False) -> Workspace:
    """Return the workspace of ``checkout``, and create it the first time.

    Raises ``WorkspaceError``. It is not owned yet; see ``claim_workspace``. Nobody has to
    think of the backups of one that ``is_temporary``.
    """
    found = find_workspace(checkout, root)
    if found is not None:
        return found
    with explain_failure(root):
        former = _list_former(checkout, root)
        created = _create(checkout, root)
    if created is None:
        # Another process was faster.
        return open_workspace(checkout, root, is_temporary=is_temporary)
    _LOGGER.info("Created the workspace %s", created.path)
    if not is_temporary:
        # Once, on every system. What a backup has copied is out of the reach of Nexus.
        _LOGGER.info(
            "Voice and inference diagnostics, if they are turned on, are stored in %s and "
            "expire there. Copies in a backup do not. To keep to the configured retention, "
            "exclude this folder from your backups; see docs/configuration.md",
            created.data / DIAGNOSTICS,
        )
    for workspace in former:
        # Also after the same path was used for another checkout, so nobody may assume it.
        _LOGGER.warning(
            "An earlier workspace of this path still exists: %s. To use it again, run: "
            "nexus workspace --attach %s",
            workspace.path,
            workspace.id,
        )
    return created


@contextmanager
def claim_workspace(workspace: Workspace) -> Generator[OwnedWorkspace]:
    """Own ``workspace`` in this block. Raises ``WorkspaceError`` if somebody else does."""
    with contextlib.ExitStack() as stack:
        stack.enter_context(_lock_unchanged(workspace))
        storage = choose_storage(workspace.data, workspace.old_data)
        if storage == workspace.old_data:
            stack.enter_context(_lock_old_data(workspace))
            # Before we had the lock, somebody may have deleted it.
            if find_storage(workspace.data, workspace.old_data) != storage:
                raise WorkspaceError("the stored data has just been changed; start again")
        start_id = uuid4().hex
        owner = {
            "pid": os.getpid(),
            "start_id": start_id,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        file = workspace.path / _OWNER
        with explain_failure(workspace.path):
            replace_record(file, owner)
        stack.callback(_remove, file)
        owned = OwnedWorkspace(workspace, start_id, storage, stack.pop_all())
    try:
        yield owned
    finally:
        owned._end()


def migrate_data(workspace: Workspace) -> OldFiles:
    """Copy the data of the checkout into ``workspace``. See ``copy_old_files``."""
    with _lock_unchanged(workspace), _lock_old_data(workspace):
        return copy_old_files(workspace.data, workspace.old_data)


def delete_originals(workspace: Workspace) -> OldFiles:
    """Delete what ``migrate_data`` has copied. See ``delete_old_files``."""
    with _lock_unchanged(workspace), _lock_old_data(workspace):
        return delete_old_files(workspace.data, workspace.old_data)


def describe_storage(workspace: Workspace) -> tuple[Path, OldFiles]:
    """Return the folder that counts, and what is in the one of the checkout. Changes nothing."""
    storage = find_storage(workspace.data, workspace.old_data)
    return storage, find_old_files(workspace.old_data)


@contextmanager
def temporary_workspace() -> Generator[OwnedWorkspace]:
    """Own a new workspace that is deleted at the end, for programs, evaluations and tests.

    It has nothing to do with the workspace of the folder in which the program was started.
    """
    with tempfile.TemporaryDirectory(prefix="nexus-") as folder:
        checkout = Path(folder) / "temporary"
        checkout.mkdir()
        root = Path(folder) / "workspaces"
        with claim_workspace(open_workspace(checkout, root, is_temporary=True)) as owned:
            yield owned


def find_owner(workspace: Workspace) -> Owner | None:
    """Return who uses ``workspace`` now, or ``None``."""
    try:
        # Shared, so that several may look. ``_lock`` waits for the moment that this takes.
        with _open_lock(workspace.path, fcntl.LOCK_SH):
            return None
    except BlockingIOError:
        return _read_owner(workspace)
    except OSError as err:
        raise _cannot_lock(workspace.path, err) from err


def attach_workspace(identifier: str, checkout: Path, root: Path) -> Workspace:
    """Make an existing workspace the one of ``checkout``, such as after it was moved.

    Raises ``WorkspaceError`` if it is in use, or if its present checkout still has it. No
    data is moved or deleted. After an interruption, it can be repeated.
    """
    folder = _find_folder(root, identifier) if _is_identifier(identifier) else None
    if folder is None:
        raise WorkspaceError(f"there is no workspace {identifier} in {root}")
    workspace = _load(folder, identifier)
    with contextlib.ExitStack() as locks:
        locks.enter_context(_lock(workspace))
        present = _read_marker(checkout)
        if present not in (None, identifier):
            # A Nexus that is running here would go on with the present one.
            used = _find_folder(root, present)
            if used is not None:
                locks.enter_context(_lock(_load(used, present)))
        before = workspace.checkout
        if not _is_same(before, checkout) and _read_marker(before) == identifier:
            raise WorkspaceError(f"the workspace {identifier} is still the one of {before}")
        with explain_failure(workspace.path):
            attached = Workspace(identifier, folder, checkout.resolve())
            replace_record(
                folder / _DESCRIPTION, _describe(attached, read_record(folder / _DESCRIPTION))
            )
            replace_record(checkout / MARKER, _mark(identifier))
    return attached


def _create(checkout: Path, root: Path) -> Workspace | None:
    """Create a workspace and then the marker, or nothing if there is a marker already."""
    checkout = checkout.resolve()
    identifier = str(uuid4())
    name = checkout.name.encode()[:_MAX_NAME_BYTES].decode(errors="ignore") or "nexus"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    workspace = Workspace(identifier, root / f"{name}-{identifier}", checkout)
    workspace.path.mkdir(mode=0o700)
    try:
        workspace.data.mkdir(mode=0o700)
        workspace.instructions.write_text(_INSTRUCTIONS, encoding="utf-8")
        created = {"created_at": datetime.now(UTC).isoformat(timespec="seconds")}
        replace_record(workspace.path / _DESCRIPTION, _describe(workspace, created))
        # Last. An interruption leaves an empty workspace, and no marker that leads nowhere.
        marker = checkout / MARKER
        with temporary_copy(marker, encode_record(_mark(identifier))) as copy:
            # Unlike a renaming, this fails if the name is taken.
            marker.hardlink_to(copy)
    except BaseException as error:
        # Nobody knows this folder yet, and it holds nothing but the files from above.
        shutil.rmtree(workspace.path, ignore_errors=True)
        if isinstance(error, FileExistsError):
            return None
        raise
    return workspace


@contextmanager
def _lock_unchanged(workspace: Workspace) -> Generator[None]:
    with _lock(workspace):
        # Before we had the lock, it may have been attached to another checkout, or its checkout
        # may have got another workspace. Both of those would use the old data of the checkout.
        if (
            _load(workspace.path, workspace.id) != workspace
            or _read_marker(workspace.checkout) != workspace.id
        ):
            raise WorkspaceError("the workspace has just been changed; start again")
        yield


@contextmanager
def _lock_old_data(workspace: Workspace) -> Generator[None]:
    """Lock the data in the checkout, which two workspaces may use if the marker was replaced.

    Always after the lock of the workspace.
    """
    folder = workspace.old_data
    if not folder.is_dir():
        yield
        return
    in_use = (
        f"{folder} cannot be used: its data is in use by another Nexus, with another workspace "
        "of this checkout. Stop that Nexus first. Nothing was changed"
    )
    with _lock_folder(folder, lambda: in_use):
        yield


def _remove(file: Path) -> None:
    with contextlib.suppress(OSError):
        file.unlink()


def _lock(workspace: Workspace) -> AbstractContextManager[None]:
    return _lock_folder(
        workspace.path,
        lambda: (
            f"the workspace {workspace.path} is in use by {_read_owner(workspace)}. "
            "Stop that Nexus first. To run two at the same time, give each a "
            "checkout of its own, such as a Git worktree. Nothing was changed"
        ),
    )


@contextmanager
def _lock_folder(folder: Path, explain_use: Callable[[], str]) -> Generator[None]:
    deadline = time.monotonic() + _LOCK_SECONDS
    with contextlib.ExitStack() as stack:
        while True:
            try:
                stack.enter_context(_open_lock(folder, fcntl.LOCK_EX))
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise WorkspaceError(explain_use()) from None
            except OSError as err:
                raise _cannot_lock(folder, err) from err
            time.sleep(0.05)
        yield


@contextmanager
def _open_lock(folder: Path, kind: int) -> Generator[None]:
    """Lock the folder itself, because a file for it could be deleted while it is in use.

    Child processes do not inherit the descriptor, so they cannot keep the lock.
    """
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, kind | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def _cannot_lock(folder: Path, error: OSError) -> WorkspaceError:
    return WorkspaceError(
        f"the folder {folder} cannot be locked: {name_failure(error)}. It must be on a local disk"
    )


def _read_owner(workspace: Workspace) -> Owner:
    try:
        content = json.loads((workspace.path / _OWNER).read_bytes())
        return Owner(int(content["pid"]), str(content["started_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return Owner()


def _list_former(checkout: Path, root: Path) -> list[Workspace]:
    """Return workspaces that name ``checkout``, although it has no marker."""
    found: list[Workspace] = []
    for file in sorted(root.glob(f"*/{_DESCRIPTION}")):
        # A damaged one must not keep this checkout from getting its own.
        with contextlib.suppress(WorkspaceError):
            workspace = _load(file.parent)
            if _is_same(workspace.checkout, checkout):
                found.append(workspace)
    return found


def _find_folder(root: Path, identifier: str) -> Path | None:
    found = list(root.glob(f"*-{identifier}"))
    if len(found) > 1:
        raise WorkspaceError(
            f"{root} has several folders of the workspace {identifier}. Move copies elsewhere"
        )
    return found[0] if found else None


def _load(folder: Path, identifier: str | None = None) -> Workspace:
    file = folder / _DESCRIPTION
    content = read_record(file) or {}
    found, checkout = content.get("id"), content.get("checkout")
    if (
        not _is_identifier(found)
        or not isinstance(checkout, str)
        or identifier not in (None, found)
    ):
        raise WorkspaceError(f"{file} is missing or damaged. Restore it from a backup")
    return Workspace(found, folder, Path(checkout))


def _read_marker(checkout: Path) -> str | None:
    content = read_record(checkout / MARKER)
    if content is None:
        return None
    identifier = content.get("workspace_id")
    if not _is_identifier(identifier):
        raise damaged(checkout / MARKER)
    return identifier


def _is_identifier(value: object) -> TypeGuard[str]:
    """Whether it is a UUID in the usual form, which is also safe as a part of a path."""
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def _is_same(one: Path, other: Path) -> bool:
    try:
        # Also right for links, and for a disk that ignores upper and lower case.
        return one.samefile(other)
    except OSError:
        return False


def _describe(workspace: Workspace, before: Mapping[str, object] | None) -> dict[str, object]:
    return {
        "format": FORMAT,
        "id": workspace.id,
        "created_at": (before or {}).get("created_at"),
        "checkout": str(workspace.checkout),
    }


def _mark(identifier: str) -> dict[str, object]:
    return {"format": FORMAT, "workspace_id": identifier}
