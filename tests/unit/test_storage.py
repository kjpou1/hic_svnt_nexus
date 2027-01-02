"""Where stored data is, and copying it from a checkout into its workspace.

All data is made up. ``old`` is ``data/`` of the checkout.
"""

import os
import stat
from pathlib import Path

import pytest

from hic_svnt_nexus.core import storage as module
from hic_svnt_nexus.core.storage import (
    DIAGNOSTICS,
    WorkspaceError,
    choose_storage,
    copy_old_files,
    delete_old_files,
    find_storage,
)
from hic_svnt_nexus.lab import fixtures
from hic_svnt_nexus.observability import diagnostics

FILES = {
    "requests.jsonl": b'{"new": 1}\n',
    "requests.jsonl.1": b'{"old": 1}\n{"damaged',
    "voice-diagnostics/2027-01-01T10.jsonl": "Wie spät ist es?\n".encode(),
    "voice-diagnostics/2027-01-01T11.jsonl": b"",
    "mcp-fixtures/search-result.json": b"{}",
}
OTHERS = {
    ".gitignore": b"*\n",
    "captures/2026/run.json": b"evidence",
    "notes.txt": b"mine",
    "voice-diagnostics/my copy.jsonl": b"mine",
}


def fill(folder: Path, files: dict[str, bytes]) -> None:
    for number, (name, content) in enumerate(files.items()):
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        os.utime(file, ns=(10**18 + number, 10**18 + number))


def snapshot(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(file.relative_to(folder)): (file.read_bytes(), file.stat().st_mtime_ns)
        for file in folder.rglob("*")
        if file.is_file() and file.name != "storage.json"
    }


@pytest.fixture
def data(tmp_path: Path) -> Path:
    path = tmp_path / "workspace/data"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def old(tmp_path: Path) -> Path:
    path = tmp_path / "checkout/data"
    fill(path, FILES | OTHERS)
    return path


def test_old_files_count_until_they_are_migrated(data: Path, old: Path) -> None:
    before = snapshot(old)
    assert choose_storage(data, old) == old
    copied = copy_old_files(data, old)
    assert choose_storage(data, old) == data
    assert set(copied.files) == set(FILES)
    assert set(copied.others) == {"captures", "notes.txt", "voice-diagnostics/my copy.jsonl"}
    # With their times, because retention and the order of the records depend on them.
    assert snapshot(data) == {name: before[name] for name in FILES}
    assert snapshot(old) == before
    assert stat.S_IMODE((data / "requests.jsonl").stat().st_mode) == 0o600
    assert stat.S_IMODE((data / "voice-diagnostics").stat().st_mode) == 0o700


def test_nothing_is_migrated_twice(data: Path, old: Path) -> None:
    copy_old_files(data, old)
    (data / "requests.jsonl").write_bytes(b"newer\n")
    with pytest.raises(WorkspaceError, match="nothing to migrate"):
        copy_old_files(data, old)
    assert (data / "requests.jsonl").read_bytes() == b"newer\n"


def test_an_empty_start_is_decided_for_good(data: Path, tmp_path: Path) -> None:
    """Otherwise, files that an older Nexus writes later would hide the history."""
    old = tmp_path / "checkout/data"
    assert find_storage(data, old) == data
    assert list(data.iterdir()) == []
    assert choose_storage(data, old) == data
    fill(old, FILES)
    assert choose_storage(data, old) == data


@pytest.mark.parametrize("step", ["_copy", "_checksum", "_flush_folder"])
@pytest.mark.parametrize("error", [OSError(28, "full"), KeyboardInterrupt()])
def test_an_interrupted_copy_changes_nothing_and_can_be_repeated(
    data: Path, old: Path, monkeypatch: pytest.MonkeyPatch, step: str, error: BaseException
) -> None:
    before, original, calls = snapshot(old), getattr(module, step), []

    def fail(*args: Path) -> object:
        calls.append(args)
        if len(calls) == 2:
            raise error
        return original(*args)

    with monkeypatch.context() as patch:
        patch.setattr(module, step, fail)
        with pytest.raises((WorkspaceError, KeyboardInterrupt)):
            copy_old_files(data, old)
    assert choose_storage(data, old) == old
    assert snapshot(old) == before
    # Meanwhile, Nexus went on with the old files.
    (old / "voice-diagnostics/2027-01-01T10.jsonl").unlink()
    (old / "requests.jsonl").write_bytes(b"newer\n")
    copy_old_files(data, old)
    expected = {name: state for name, state in snapshot(old).items() if name in FILES}
    assert snapshot(data) == expected


@pytest.mark.parametrize("change", ["append", "replace", "add", "delete"])
def test_a_writer_without_a_lock_is_noticed(
    data: Path, old: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    original, file = module._checksum, old / "requests.jsonl"

    def write_meanwhile(copy: Path) -> str:
        if copy.name == "requests.jsonl":
            if change == "append":
                with file.open("ab") as records:
                    records.write(b"late\n")
            elif change == "replace":
                file.rename(old / "elsewhere")
                file.write_bytes(FILES["requests.jsonl"])
            elif change == "add":
                (old / "voice-diagnostics/2027-01-01T12.jsonl").write_bytes(b"late\n")
            else:
                file.unlink()
        return original(copy)

    monkeypatch.setattr(module, "_checksum", write_meanwhile)
    with pytest.raises(WorkspaceError, match=r"changed meanwhile|cannot be used"):
        copy_old_files(data, old)
    assert choose_storage(data, old) == old


def test_a_wrong_copy_is_not_used(data: Path, old: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_checksum", lambda file: "0")
    with pytest.raises(WorkspaceError, match="not the same"):
        copy_old_files(data, old)
    assert choose_storage(data, old) == old


def test_two_histories_are_refused(data: Path, old: Path) -> None:
    fill(data, {"requests.jsonl": b"other\n"})
    for use in (find_storage, choose_storage, copy_old_files):
        with pytest.raises(WorkspaceError, match="both have stored data"):
            use(data, old)


@pytest.mark.parametrize(
    "name", ["", "requests.jsonl", "voice-diagnostics", "voice-diagnostics/2027-01-01T10.jsonl"]
)
def test_links_are_refused(data: Path, old: Path, tmp_path: Path, name: str) -> None:
    """Another checkout could own the same files by another way."""
    link = old / name
    target = link.rename(tmp_path / "elsewhere")
    link.symlink_to(target)
    before = snapshot(tmp_path)
    for use in (choose_storage, copy_old_files):
        with pytest.raises(WorkspaceError, match="is a link"):
            use(data, old)
    assert snapshot(tmp_path) == before


def test_missing_data_is_not_replaced_by_nothing(data: Path, old: Path) -> None:
    copy_old_files(data, old)
    data.rename(data.with_name("lost"))
    with pytest.raises(WorkspaceError, match="is missing"):
        choose_storage(data, old)


def test_a_damaged_state_is_refused(data: Path, old: Path) -> None:
    for content in ('{"format": 1', '{"format": 1, "state": "x", "files": {}}', '{"format": 2}'):
        (data / "storage.json").write_text(content)
        with pytest.raises(WorkspaceError, match=r"damaged|another version"):
            choose_storage(data, old)
    # Its names are used for deleting.
    for name in ("../nexus.toml", "/etc/hosts", "captures/2026/run.json", "voice-diagnostics/../x"):
        (data / "storage.json").write_text(
            f'{{"format": 1, "state": "ready", "files": {{"{name}": "0"}}}}'
        )
        with pytest.raises(WorkspaceError, match="damaged"):
            delete_old_files(data, old)


def test_only_what_was_copied_is_deleted(data: Path, old: Path) -> None:
    with pytest.raises(WorkspaceError, match="nothing was migrated"):
        delete_old_files(data, old)
    copy_old_files(data, old)
    # The copy may have expired. A file that was changed since has content without a copy.
    (data / "voice-diagnostics/2027-01-01T10.jsonl").unlink()
    fill(old, {"requests.jsonl": b"newer\n", "voice-diagnostics/2027-01-01T12.jsonl": b"new\n"})
    kept = delete_old_files(data, old)
    assert set(kept.files) == {"requests.jsonl", "voice-diagnostics/2027-01-01T12.jsonl"}
    assert set(snapshot(old)) == {*OTHERS, *kept.files}
    assert "requests.jsonl" in snapshot(data)
    # It can be repeated.
    assert delete_old_files(data, old) == kept


def test_nothing_is_deleted_if_nothing_was_migrated(data: Path, tmp_path: Path) -> None:
    old = tmp_path / "checkout/data"
    choose_storage(data, old)
    fill(old, FILES)
    with pytest.raises(WorkspaceError, match="nothing was migrated"):
        delete_old_files(data, old)
    assert set(snapshot(old)) == set(FILES)


def test_the_folders_are_those_that_the_runtime_uses() -> None:
    """They are named twice, because only few modules may import the diagnostics."""
    assert DIAGNOSTICS == diagnostics.FOLDER
    assert module._FOLDERS == (diagnostics.FOLDER, fixtures.FOLDER)
