"""Command-line entry point for Hic Svnt Nexus."""

import argparse
import logging
from importlib.metadata import version
from pathlib import Path

import uvicorn

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    load_settings,
)
from hic_svnt_nexus.core.runtime import InferenceActivationError
from hic_svnt_nexus.core.speech import VoiceActivationError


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
    args = parser.parse_args(argv)

    if args.command == "serve":
        _serve(serve, args.config, args.port, args.lan)
    else:
        print(f"Hic Svnt Nexus {version('hic-svnt-nexus')}")
        print("Same body. New brain. My rules.")


def _serve(parser: argparse.ArgumentParser, config: Path, port: int | None, lan: bool) -> None:
    try:
        settings = load_settings(config, DEFAULT_ENV_FILE)
    except FileNotFoundError as err:
        parser.error(f"{err} (copy config/nexus.example.toml to get started)")
    except ConfigurationError as err:
        parser.error(f"invalid configuration: {err}")

    # Applied to the settings, so that the runtime judges the address that is really used.
    changes: dict[str, object] = {}
    if lan:
        changes["host"] = "0.0.0.0"
    if port is not None:
        changes["port"] = port
    backend = settings.backend.model_copy(update=changes)
    settings = settings.model_copy(update={"backend": backend})

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    try:
        app = create_app(settings, DEFAULT_ENV_FILE)
    except (InferenceActivationError, VoiceActivationError) as err:
        parser.error(str(err))
    # One process owns the runtime, so that each device has a single connection.
    # Access logs are off because the frontend polls continuously.
    uvicorn.run(
        app,
        host=backend.host,
        port=backend.port,
        workers=1,
        access_log=False,
        # Do not let an unfinished conversation request delay shutdown for long.
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
