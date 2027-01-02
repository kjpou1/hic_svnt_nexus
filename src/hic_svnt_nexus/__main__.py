"""Command-line entry point for Hic Svnt Nexus."""

import argparse
import logging
import socket
from importlib.metadata import version
from pathlib import Path

import uvicorn

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    Settings,
    SettingsSource,
)
from hic_svnt_nexus.core.runtime import InferenceActivationError
from hic_svnt_nexus.core.speech import VoiceActivationError
from hic_svnt_nexus.core.storage import DIAGNOSTICS
from hic_svnt_nexus.core.workspace import (
    OwnedWorkspace,
    Workspace,
    WorkspaceError,
    attach_workspace,
    claim_workspace,
    delete_originals,
    describe_storage,
    find_owner,
    find_workspace,
    migrate_data,
    open_workspace,
)
from hic_svnt_nexus.observability.backups import start_backup_check

_LOGGER = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> None:
    """Run the command line; without a command, show the application identity."""
    parser = argparse.ArgumentParser(prog="nexus", description="Hic Svnt Nexus")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="start the backend and connect to devices")
    serve.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    serve.add_argument("--port", type=int, help="override the configured port")
    serve.add_argument(
        "--lan",
        action="store_true",
        help="listen on all interfaces; the API has no authentication",
    )
    workspace = commands.add_parser(
        "workspace",
        help="show the workspace of this folder",
        description="Show the workspace of the folder in which this is started. Changes nothing "
        "without an option.",
    )
    workspace.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    actions = workspace.add_mutually_exclusive_group()
    actions.add_argument(
        "--migrate",
        action="store_true",
        help="copy the data in data/ of this folder into the workspace, and use it there",
    )
    actions.add_argument(
        "--delete-originals",
        action="store_true",
        help="delete what --migrate has copied, except files that were changed since",
    )
    actions.add_argument(
        "--attach",
        metavar="ID",
        help="use this existing workspace here, such as after the folder was moved",
    )
    args = parser.parse_args(argv)

    if args.command == "serve":
        _serve(serve, args.config, args.port, args.lan)
    elif args.command == "workspace":
        _manage_workspace(workspace, args)
    else:
        print(f"Hic Svnt Nexus {version('hic-svnt-nexus')}")
        print("Same body. New brain. My rules.")


def _serve(parser: argparse.ArgumentParser, config: Path, port: int | None, lan: bool) -> None:
    source = SettingsSource(config, DEFAULT_ENV_FILE, host="0.0.0.0" if lan else None, port=port)
    # With the options, so that the runtime judges the address that is really used.
    settings = _load(parser, source)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    try:
        # Before anything else exists. The port would be too late: a runtime has started, and
        # has deleted what is too old, before the server notices that the port is taken.
        workspace = open_workspace(Path.cwd(), settings.workspace.root.expanduser())
        with claim_workspace(workspace) as owned:
            for line in _describe_old_data(workspace):
                _LOGGER.warning("%s", line)
            # Where the diagnostics really are: in the workspace, or still in the checkout.
            start_backup_check(
                owned.storage / DIAGNOSTICS,
                is_storing=settings.voice.diagnostics.enabled
                or settings.observability.inference_diagnostics.enabled,
            )
            _run(parser, settings, source, owned)
    except WorkspaceError as err:
        parser.error(str(err))


def _run(
    parser: argparse.ArgumentParser,
    settings: Settings,
    source: SettingsSource,
    workspace: OwnedWorkspace,
) -> None:
    try:
        app = create_app(settings, DEFAULT_ENV_FILE, source, workspace)
    except (ConfigurationError, InferenceActivationError, VoiceActivationError) as err:
        parser.error(str(err))
    # One process owns the runtime, so that each device has a single connection.
    # Access logs are off because the frontend polls continuously.
    uvicorn.run(
        app,
        host=settings.backend.host,
        port=settings.backend.port,
        workers=1,
        access_log=False,
        # Do not let an unfinished conversation request delay shutdown for long.
        timeout_graceful_shutdown=5,
    )


def _load(parser: argparse.ArgumentParser, source: SettingsSource) -> Settings:
    try:
        return source.load()
    except FileNotFoundError as err:
        parser.error(f"{err} (copy config/nexus.example.toml to get started)")
    except ConfigurationError as err:
        parser.error(f"invalid configuration: {err}")


def _manage_workspace(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    settings = _load(parser, SettingsSource(args.config, DEFAULT_ENV_FILE))
    # It may create a workspace, and then has to say the same as ``serve``.
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    checkout, root = Path.cwd(), settings.workspace.root.expanduser()
    try:
        if args.attach is not None:
            attach_workspace(args.attach, checkout, root)
        elif args.migrate or args.delete_originals:
            _refuse_while_running(settings)
            if args.migrate:
                copied = migrate_data(open_workspace(checkout, root))
                print(
                    f"Copied and compared {len(copied.files)} file(s). The originals are unchanged."
                )
            elif workspace := find_workspace(checkout, root):
                kept = delete_originals(workspace)
                print(f"Deleted the originals. Changed since, and kept: {len(kept.files)} file(s).")
        workspace = find_workspace(checkout, root)
        if workspace is None:
            print("This folder has no workspace yet. The first start of Nexus creates it.")
            return
        owner, (storage, _) = find_owner(workspace), describe_storage(workspace)
        print(f"Workspace: {workspace.path}")
        print(f"ID:        {workspace.id}")
        print(f"Checkout:  {workspace.checkout}")
        print(f"Data:      {storage}")
        print(f"In use:    {f'yes, by {owner}' if owner else 'no'}")
        for line in _describe_old_data(workspace):
            print(line)
    except WorkspaceError as err:
        parser.error(str(err))


def _describe_old_data(workspace: Workspace) -> list[str]:
    """Say what is still in the folder of the checkout, which a person has to decide about."""
    storage, old = describe_storage(workspace)
    if storage == workspace.old_data:
        lines = [
            (
                f"{len(old.files)} file(s) with stored data are still in {storage}, and used there. "
                "To copy them into the workspace, stop Nexus and run: nexus workspace --migrate"
            )
        ]
        if old.others:
            lines.append(f"These stay where they are: {', '.join(old.others)}")
        return lines
    if old.files:
        return [
            (
                f"{len(old.files)} file(s) in {workspace.old_data} are not used any more, and do not "
                "expire. They may contain what was said. After you have checked the Activity page, "
                "stop Nexus and run: nexus workspace --delete-originals"
            )
        ]
    return []


def _refuse_while_running(settings: Settings) -> None:
    """A Nexus from before workspaces knows no lock, but it answers at its port."""
    host, port = settings.backend.host, settings.backend.port
    host = "127.0.0.1" if host == "0.0.0.0" else host
    try:
        socket.create_connection((host, port), timeout=1).close()
    except OSError:
        return
    raise WorkspaceError(
        f"something answers at {host}:{port}, probably a Nexus. Stop it first. Nothing was changed"
    )


if __name__ == "__main__":
    main()
