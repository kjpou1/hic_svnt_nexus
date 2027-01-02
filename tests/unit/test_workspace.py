"""The identity of a workspace, its association with a checkout, and its one owner."""

import json
import logging
import os
import shutil
import signal
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from fixtures.workspace import owning

from hic_svnt_nexus.core import workspace as module
from hic_svnt_nexus.core.config import ConfigurationError, load_settings
from hic_svnt_nexus.core.workspace import (
    MARKER,
    Owner,
    Workspace,
    WorkspaceError,
    attach_workspace,
    claim_workspace,
    delete_originals,
    find_owner,
    find_workspace,
    migrate_data,
    open_workspace,
    temporary_workspace,
)

OTHER_ID = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "home" / "workspaces"


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    return make_checkout(tmp_path, "nexus")


def make_checkout(folder: Path, name: str) -> Path:
    path = folder / name
    path.mkdir()
    return path


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(file.relative_to(folder)): file.read_bytes()
        for file in folder.rglob("*")
        if file.is_file()
    }


# Identity


def test_the_first_start_creates_a_workspace(checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    assert str(UUID(workspace.id)) == workspace.id
    assert workspace.path == root / f"nexus-{workspace.id}"
    assert sorted(file.name for file in workspace.path.iterdir()) == [
        "AGENTS.md",
        "data",
        "workspace.json",
    ]
    assert stat.S_IMODE(workspace.path.stat().st_mode) == 0o700
    assert stat.S_IMODE((workspace.path / "workspace.json").stat().st_mode) == 0o600
    assert [file.name for file in checkout.iterdir()] == [MARKER]


def notices(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [text for text in caplog.messages if "exclude this folder from your backups" in text]


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_only_the_creation_names_the_folder_for_the_backups(
    tmp_path: Path,
    checkout: Path,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    platform: str,
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(sys, "platform", platform)
    workspace = open_workspace(checkout, root)
    [notice] = notices(caplog)
    assert str(workspace.data / "voice-diagnostics") in notice
    # It asks nobody to believe that the folder was created or excluded.
    assert not (workspace.data / "voice-diagnostics").exists()
    for _ in range(2):
        with claim_workspace(open_workspace(checkout, root)):
            pass
    moved = checkout.rename(tmp_path / "moved")
    attach_workspace(workspace.id, moved, root)
    open_workspace(moved, root)
    assert len(notices(caplog)) == 1
    # Another checkout has a folder of its own.
    open_workspace(make_checkout(tmp_path, "other"), root)
    assert len(notices(caplog)) == 2


def test_simultaneous_first_starts_give_one_notice(
    checkout: Path, root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: open_workspace(checkout, root), range(8)))
    assert len(notices(caplog)) == 1


def test_a_temporary_workspace_needs_no_notice(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    with temporary_workspace(), owning():
        pass
    assert notices(caplog) == []


def test_a_restart_uses_the_same_workspace_and_changes_nothing(checkout: Path, root: Path) -> None:
    first = open_workspace(checkout, root)
    first.instructions.write_text("My own instructions.")
    before = snapshot(root)
    assert open_workspace(checkout, root) == first
    assert snapshot(root) == before


def test_only_the_identifier_counts_and_not_the_name_of_the_folder(
    checkout: Path, root: Path
) -> None:
    workspace = open_workspace(checkout, root)
    renamed = root / f"my-nexus-{workspace.id}"
    workspace.path.rename(renamed)
    found = open_workspace(checkout, root)
    assert (found.id, found.path) == (workspace.id, renamed)


def test_long_names_of_checkouts_are_shortened(tmp_path: Path, root: Path) -> None:
    checkout = make_checkout(tmp_path, "ü" * 120)
    workspace = open_workspace(checkout, root)
    assert workspace.path.name == f"{'ü' * 100}-{workspace.id}"


def test_worktrees_have_their_own_and_branches_do_not(tmp_path: Path, root: Path) -> None:
    def git(folder: Path, *arguments: str) -> None:
        names = {
            f"GIT_{role}_{part}": "test"
            for role in ("AUTHOR", "COMMITTER")
            for part in ("NAME", "EMAIL")
        }
        environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | names
        environment |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        command = ["git", "-C", str(folder), *arguments]
        subprocess.run(command, check=True, capture_output=True, env=environment)

    main, tree = make_checkout(tmp_path, "main"), tmp_path / "tree"
    git(main, "init")
    git(main, "commit", "--allow-empty", "-m", "first")
    git(main, "worktree", "add", "-b", "topic", str(tree))
    first, second = open_workspace(main, root), open_workspace(tree, root)
    assert first.id != second.id

    git(tree, "checkout", "-b", "other")
    assert open_workspace(tree, root) == second

    # The workspace stays, and a new worktree in the same place does not get it.
    git(main, "worktree", "remove", "--force", str(tree))
    assert second.data.is_dir()
    git(main, "worktree", "add", str(tree), "topic")
    assert open_workspace(tree, root).id not in (first.id, second.id)
    assert second.data.is_dir()


def test_the_marker_is_ignored_by_git() -> None:
    project = Path(__file__).resolve().parents[2]
    command = ["git", "-C", str(project), "check-ignore", "-q", MARKER]
    assert subprocess.run(command, check=False).returncode == 0


def test_a_lost_marker_leads_to_a_new_workspace_and_names_the_old_one(
    checkout: Path, root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    first = open_workspace(checkout, root)
    assert not caplog.records
    (checkout / MARKER).unlink()
    second = open_workspace(checkout, root)
    assert second.id != first.id and first.data.is_dir()
    assert f"nexus workspace --attach {first.id}" in caplog.text
    assert attach_workspace(first.id, checkout, root) == first
    assert open_workspace(checkout, root) == first


def test_simultaneous_first_starts_agree(checkout: Path, root: Path) -> None:
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda _: open_workspace(checkout, root), range(8)))
    assert len({workspace.id for workspace in found}) == 1
    assert [folder.name for folder in root.iterdir()] == [found[0].path.name]


# Copies and damage. Nothing may be shared, replaced or begun anew without being noticed.


def test_a_copied_marker_is_refused(tmp_path: Path, checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    copy = tmp_path / "copy"
    shutil.copytree(checkout, copy)
    before = snapshot(root)
    with pytest.raises(WorkspaceError, match="If this folder is a copy, delete that file"):
        open_workspace(copy, root)
    with pytest.raises(WorkspaceError, match="still the one of"):
        attach_workspace(workspace.id, copy, root)
    assert snapshot(root) == before
    (copy / MARKER).unlink()
    assert open_workspace(copy, root).id != workspace.id
    assert open_workspace(checkout, root) == workspace


def test_a_link_to_the_checkout_is_the_same_checkout(
    tmp_path: Path, checkout: Path, root: Path
) -> None:
    workspace = open_workspace(checkout, root)
    (tmp_path / "link").symlink_to(checkout)
    assert open_workspace(tmp_path / "link", root) == workspace


def test_a_moved_checkout_is_attached_on_request_only(
    tmp_path: Path, checkout: Path, root: Path
) -> None:
    workspace = open_workspace(checkout, root)
    (workspace.data / "file").write_text("kept")
    moved = checkout.rename(tmp_path / "moved")
    with pytest.raises(WorkspaceError, match=f"--attach {workspace.id}"):
        open_workspace(moved, root)
    attached = attach_workspace(workspace.id, moved, root)
    assert attached == open_workspace(moved, root)
    assert attached.path == workspace.path
    assert (attached.data / "file").read_text() == "kept"
    assert json.loads((attached.path / "workspace.json").read_text())["created_at"]


def test_a_missing_workspace_is_not_replaced_by_an_empty_one(
    tmp_path: Path, checkout: Path, root: Path
) -> None:
    workspace = open_workspace(checkout, root)
    with pytest.raises(WorkspaceError, match="correct \\[workspace\\] root"):
        open_workspace(checkout, tmp_path / "elsewhere")
    assert not (tmp_path / "elsewhere").exists()
    hidden = workspace.path.rename(tmp_path / "hidden")
    with pytest.raises(WorkspaceError, match="Restore it"):
        open_workspace(checkout, root)
    hidden.rename(workspace.path)
    assert open_workspace(checkout, root) == workspace


def test_two_folders_of_one_workspace_are_refused(checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    shutil.copytree(workspace.path, root / f"copy-{workspace.id}")
    with pytest.raises(WorkspaceError, match="several folders"):
        open_workspace(checkout, root)


@pytest.mark.parametrize("content", ["", "{", "[]", "{}", '{"format": 2}', '{"format": 1}'])
@pytest.mark.parametrize("in_checkout", [True, False])
def test_damaged_files_are_refused_and_kept(
    checkout: Path, root: Path, content: str, in_checkout: bool
) -> None:
    workspace = open_workspace(checkout, root)
    file = checkout / MARKER if in_checkout else workspace.path / "workspace.json"
    file.write_text(content)
    with pytest.raises(WorkspaceError):
        open_workspace(checkout, root)
    assert file.read_text() == content
    assert len(list(root.iterdir())) == 1


@pytest.mark.parametrize("identifier", ["*", "../x", "", OTHER_ID.upper().replace("0", "A"), 7])
def test_only_an_identifier_is_looked_for(checkout: Path, root: Path, identifier: object) -> None:
    open_workspace(checkout, root)
    (checkout / MARKER).write_text(json.dumps({"format": 1, "workspace_id": identifier}))
    with pytest.raises(WorkspaceError, match="damaged"):
        open_workspace(checkout, root)
    with pytest.raises(WorkspaceError, match="there is no workspace"):
        attach_workspace(str(identifier), checkout, root)


def test_an_interrupted_creation_leaves_nothing_in_the_way(
    checkout: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "hardlink_to", fail)
        with pytest.raises(WorkspaceError, match="No space left"):
            open_workspace(checkout, root)
    assert not list(checkout.iterdir()) and not list(root.iterdir())
    # As after the end of the process: a folder without its description.
    (root / f"nexus-{OTHER_ID}").mkdir()
    assert open_workspace(checkout, root).id != OTHER_ID


def test_a_folder_that_cannot_be_written_is_explained(checkout: Path, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("")
    with pytest.raises(WorkspaceError, match="choose another folder"):
        open_workspace(checkout, tmp_path / "file" / "workspaces")


# Ownership

_CHILD = """
import sys, time
from pathlib import Path
from hic_svnt_nexus.core.workspace import claim_workspace, open_workspace
with claim_workspace(open_workspace(Path(sys.argv[1]), Path(sys.argv[2]))):
    print("owned", flush=True)
    time.sleep(60)
"""


def start_owner(checkout: Path, root: Path) -> subprocess.Popen[str]:
    command = [sys.executable, "-c", _CHILD, str(checkout), str(root)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    assert process.stdout and process.stdout.readline() == "owned\n"
    return process


def test_a_second_owner_is_refused_and_changes_nothing(checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    with claim_workspace(workspace) as owned:
        before = snapshot(root)
        with (
            pytest.raises(WorkspaceError, match=f"in use by process {os.getpid()}, started at"),
            claim_workspace(workspace),
        ):
            pytest.fail("there are two owners")
        assert snapshot(root) == before
        stored = json.loads((workspace.path / "runtime.json").read_text())
        assert stored["start_id"] == owned.start_id
    assert find_owner(workspace) is None
    with claim_workspace(workspace) as again:
        assert again.workspace == owned.workspace
        assert again.start_id != owned.start_id


def test_different_workspaces_are_owned_at_the_same_time(
    tmp_path: Path, checkout: Path, root: Path
) -> None:
    other = make_checkout(tmp_path, "other")
    with (
        claim_workspace(open_workspace(checkout, root)) as one,
        claim_workspace(open_workspace(other, root)) as two,
    ):
        assert one.workspace.data != two.workspace.data


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt, SystemExit])
def test_an_error_releases_the_workspace(
    checkout: Path, root: Path, error: type[BaseException]
) -> None:
    workspace = open_workspace(checkout, root)
    with pytest.raises(error), claim_workspace(workspace):
        raise error
    assert find_owner(workspace) is None
    assert not (workspace.path / "runtime.json").exists()


@pytest.mark.parametrize("number", [signal.SIGKILL, signal.SIGTERM])
def test_the_end_of_a_process_releases_the_workspace(
    checkout: Path, root: Path, number: signal.Signals
) -> None:
    process = start_owner(checkout, root)
    try:
        workspace = find_workspace(checkout, root)
        assert workspace
        owner = find_owner(workspace)
        assert owner and owner.pid == process.pid
        with (
            pytest.raises(WorkspaceError, match=f"process {process.pid}"),
            claim_workspace(workspace),
        ):
            pass
    finally:
        process.send_signal(number)
        process.communicate()
    # Its description was left behind, and proves nothing.
    assert (workspace.path / "runtime.json").exists()
    assert find_owner(workspace) is None
    with claim_workspace(workspace):
        assert find_owner(workspace) != owner


def test_a_child_does_not_keep_the_workspace(checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    with claim_workspace(workspace):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert find_owner(workspace) is None
    finally:
        child.kill()
        child.wait()


def test_an_owner_without_a_description_is_still_an_owner(checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    with claim_workspace(workspace):
        for content in ("", "{}", "[]", '{"pid": "x", "started_at": 1}'):
            (workspace.path / "runtime.json").write_text(content)
            assert find_owner(workspace) == Owner()
        with (
            pytest.raises(WorkspaceError, match="in use by another process"),
            claim_workspace(workspace),
        ):
            pass


def test_a_workspace_in_use_cannot_be_attached(tmp_path: Path, checkout: Path, root: Path) -> None:
    workspace = open_workspace(checkout, root)
    other = make_checkout(tmp_path, "other")
    used = open_workspace(other, root)
    with claim_workspace(workspace):
        # While it runs. Afterwards, nobody could own it by its old place.
        moved = checkout.rename(tmp_path / "moved")
        before = snapshot(tmp_path)
        with pytest.raises(WorkspaceError, match="in use"):
            attach_workspace(workspace.id, moved, root)
        assert snapshot(tmp_path) == before
    # Nor another one while the folder itself is in use.
    with claim_workspace(used):
        before = snapshot(tmp_path)
        with pytest.raises(WorkspaceError, match="in use"):
            attach_workspace(workspace.id, other, root)
        assert snapshot(tmp_path) == before


def test_a_workspace_that_was_just_attached_elsewhere_is_not_owned(
    tmp_path: Path, checkout: Path, root: Path
) -> None:
    workspace = open_workspace(checkout, root)
    moved = checkout.rename(tmp_path / "moved")
    attach_workspace(workspace.id, moved, root)
    with pytest.raises(WorkspaceError, match="just been changed"), claim_workspace(workspace):
        pass
    assert find_owner(workspace) is None


@pytest.mark.parametrize("how", ["new", "attached"])
def test_a_workspace_whose_checkout_has_another_one_is_not_owned(
    tmp_path: Path, checkout: Path, root: Path, how: str
) -> None:
    """Both would use the data of the checkout, each with a lock of its own."""
    (checkout / "data").mkdir()
    (checkout / "data/requests.jsonl").write_bytes(b"{}\n")
    stale = open_workspace(checkout, root)
    (checkout / MARKER).unlink()
    if how == "new":
        present = open_workspace(checkout, root)
    else:
        other = make_checkout(tmp_path, "other")
        identifier = open_workspace(other, root).id
        shutil.rmtree(other)
        present = attach_workspace(identifier, checkout, root)
    before = snapshot(tmp_path)
    with claim_workspace(present) as owned:
        assert owned.storage == stale.old_data
        with pytest.raises(WorkspaceError, match="just been changed"), claim_workspace(stale):
            pass
    for change in (migrate_data, delete_originals):
        with pytest.raises(WorkspaceError, match="just been changed"):
            change(stale)
    assert find_owner(stale) is None
    assert snapshot(tmp_path) == before


def test_a_disk_that_cannot_lock_is_refused(
    checkout: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = open_workspace(checkout, root)

    def fail(*_: object) -> None:
        raise OSError(45, "Operation not supported")

    monkeypatch.setattr(module.fcntl, "flock", fail)
    with pytest.raises(WorkspaceError, match="must be on a local disk"), claim_workspace(workspace):
        pass


# The old data of a checkout


def keep_old_data(checkout: Path) -> Path:
    """Data from before there were workspaces."""
    file = checkout / "data/requests.jsonl"
    file.parent.mkdir()
    file.write_bytes(b"{}\n")
    return file


def replace_marker(tmp_path: Path, checkout: Path, root: Path, how: str) -> Workspace:
    """Give ``checkout`` another workspace, although the present one may be in use."""
    (checkout / MARKER).unlink()
    if how == "new":
        return open_workspace(checkout, root)
    other = make_checkout(tmp_path, "other")
    identifier = open_workspace(other, root).id
    shutil.rmtree(other)
    return attach_workspace(identifier, checkout, root)


def assert_old_data_is_in_use(workspace: Workspace) -> None:
    with pytest.raises(WorkspaceError, match="data is in use"), claim_workspace(workspace):
        pass
    for change in (migrate_data, delete_originals):
        with pytest.raises(WorkspaceError, match="data is in use"):
            change(workspace)
    # Nothing of the attempt is left.
    assert find_owner(workspace) is None


@pytest.mark.parametrize("how", ["new", "attached"])
def test_old_data_has_one_owner_although_the_marker_was_replaced(
    tmp_path: Path, checkout: Path, root: Path, how: str
) -> None:
    file = keep_old_data(checkout)
    with claim_workspace(open_workspace(checkout, root)) as owned:
        late = owned.hold()
        late.__enter__()
        present = replace_marker(tmp_path, checkout, root, how)
        assert_old_data_is_in_use(present)
    # Like the workspace itself, until everything that stores has ended.
    assert_old_data_is_in_use(present)
    assert file.read_bytes() == b"{}\n"
    late.__exit__(None, None, None)
    with claim_workspace(present) as owned:
        assert owned.storage == file.parent
    assert migrate_data(present).files == ("requests.jsonl",)


@pytest.mark.parametrize("step", ["copy_old_files", "delete_old_files"])
def test_nobody_uses_old_data_while_it_is_migrated_or_deleted(
    tmp_path: Path,
    checkout: Path,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    keep_old_data(checkout)
    workspace = open_workspace(checkout, root)
    if step == "delete_old_files":
        migrate_data(workspace)
    work = getattr(module, step)
    present: list[Workspace] = []

    def interfere(data: Path, old: Path) -> object:
        monkeypatch.undo()
        present.append(replace_marker(tmp_path, checkout, root, "new"))
        assert_old_data_is_in_use(present[0])
        return work(data, old)

    monkeypatch.setattr(module, step, interfere)
    change = migrate_data if step == "copy_old_files" else delete_originals
    assert change(workspace).files == (("requests.jsonl",) if change is migrate_data else ())
    with claim_workspace(present[0]):
        pass


def test_originals_are_not_deleted_while_another_workspace_uses_them(
    checkout: Path, root: Path
) -> None:
    file = keep_old_data(checkout)
    migrated = open_workspace(checkout, root)
    migrate_data(migrated)
    (checkout / MARKER).unlink()
    with claim_workspace(open_workspace(checkout, root)) as owned:
        assert owned.storage == file.parent
        (checkout / MARKER).unlink()
        attach_workspace(migrated.id, checkout, root)
        with pytest.raises(WorkspaceError, match="data is in use"):
            delete_originals(migrated)
        assert file.exists()
        # It has its own copy, and needs the old data no more.
        with claim_workspace(migrated) as other:
            assert other.storage == migrated.data
    assert delete_originals(migrated).files == ()
    assert not file.exists()


def test_old_data_that_was_just_deleted_is_not_used(
    checkout: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = keep_old_data(checkout)
    workspace = open_workspace(checkout, root)
    choose = module.choose_storage

    def choose_and_lose(data: Path, old: Path) -> Path:
        storage = choose(data, old)
        file.unlink()
        return storage

    monkeypatch.setattr(module, "choose_storage", choose_and_lose)
    with pytest.raises(WorkspaceError, match="just been changed"), claim_workspace(workspace):
        pass
    monkeypatch.undo()
    with claim_workspace(workspace) as owned:
        assert owned.storage == workspace.data


def test_old_data_of_different_checkouts_is_used_at_the_same_time(
    tmp_path: Path, root: Path
) -> None:
    checkouts = [make_checkout(tmp_path, name) for name in ("one", "two")]
    files = [keep_old_data(checkout) for checkout in checkouts]
    one, two = (open_workspace(checkout, root) for checkout in checkouts)
    with claim_workspace(one) as first, claim_workspace(two) as second:
        assert [first.storage, second.storage] == [file.parent for file in files]
    with claim_workspace(one):
        assert migrate_data(two).files == ("requests.jsonl",)


# Until everything that stores has ended


def test_a_holder_keeps_the_workspace_after_the_block(
    checkout: Path, root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    workspace = open_workspace(checkout, root)
    with claim_workspace(workspace) as owned:
        late = owned.hold()
        late.__enter__()
    assert "stays locked" in caplog.text
    assert find_owner(workspace) == Owner(os.getpid(), owned_since(workspace))
    with pytest.raises(WorkspaceError, match="in use"), claim_workspace(workspace):
        pass
    with pytest.raises(WorkspaceError, match="not owned any more"), owned.hold():
        pass
    late.__exit__(None, None, None)
    assert find_owner(workspace) is None
    with claim_workspace(workspace):
        pass


def owned_since(workspace: Workspace) -> str:
    return json.loads((workspace.path / "runtime.json").read_bytes())["started_at"]


def test_one_runtime_at_a_time_uses_an_owned_workspace(checkout: Path, root: Path) -> None:
    with claim_workspace(open_workspace(checkout, root)) as owned:
        with (
            owned.use_for_runtime(),
            pytest.raises(WorkspaceError, match="another runtime"),
            owned.use_for_runtime(),
        ):
            pass
        with owned.use_for_runtime():
            pass


def test_the_next_runtime_waits_for_everything_that_still_stores(
    checkout: Path, root: Path
) -> None:
    with claim_workspace(open_workspace(checkout, root)) as owned:
        with owned.use_for_runtime():
            late = owned.hold()
            late.__enter__()
        with pytest.raises(WorkspaceError, match="still storing"), owned.use_for_runtime():
            pass
        late.__exit__(None, None, None)
        with owned.use_for_runtime():
            pass


def test_no_link_leads_out_of_the_storage(checkout: Path, root: Path, tmp_path: Path) -> None:
    with claim_workspace(open_workspace(checkout, root)) as owned:
        assert owned.locate("voice-diagnostics") == owned.workspace.data / "voice-diagnostics"
        (owned.storage / "voice-diagnostics").symlink_to(tmp_path)
        with pytest.raises(WorkspaceError, match="is a link"):
            owned.locate("voice-diagnostics")


def test_data_is_migrated_by_the_owner_only(checkout: Path, root: Path) -> None:
    (checkout / "data").mkdir()
    (checkout / "data/requests.jsonl").write_bytes(b"{}\n")
    workspace = open_workspace(checkout, root)
    with claim_workspace(workspace) as owned:
        assert owned.storage == workspace.old_data
        for change in (migrate_data, delete_originals):
            with pytest.raises(WorkspaceError, match="in use"):
                change(workspace)
    assert migrate_data(workspace).files == ("requests.jsonl",)
    with claim_workspace(workspace) as owned:
        assert owned.storage == workspace.data
    assert delete_originals(workspace).files == ()
    assert list((checkout / "data").iterdir()) == []


# Configuration


def test_the_root_is_no_relative_path(tmp_path: Path) -> None:
    file = tmp_path / "nexus.toml"
    file.write_text("")
    assert load_settings(file).workspace.root == Path("~/.nexus/workspaces")
    for value in ("~/elsewhere", "/srv/nexus"):
        file.write_text(f'[workspace]\nroot = "{value}"')
        assert load_settings(file).workspace.root == Path(value)
    for value in ("workspaces", "~somebody/x", ""):
        file.write_text(f'[workspace]\nroot = "{value}"')
        with pytest.raises(ConfigurationError, match="workspace.root: root must be an absolute"):
            load_settings(file)


def test_the_paths_lie_in_the_workspace(tmp_path: Path) -> None:
    workspace = Workspace(OTHER_ID, tmp_path, tmp_path)
    assert workspace.data == tmp_path / "data"
    assert workspace.instructions == tmp_path / "AGENTS.md"
