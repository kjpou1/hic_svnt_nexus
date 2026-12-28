"""Runs an experiment of the Experiment Lab from the terminal, without the backend.

Stop Nexus first, because a device serves one client. Prints one JSON object per line, as
the Lab page receives them. No audio is stored. ``live-recognition`` is missing on purpose:
the output is easily written to a file, which may not contain what a person said.

    uv run python scripts/device_lab.py playback donkey-01 --seconds 3
"""

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import asdict
from pathlib import Path

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    DeviceConfig,
    load_settings,
)
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.speech import (
    VoiceActivationError,
    create_detector_factory,
    listening_limits,
)
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.base import BorrowedDevice, DeviceState
from hic_svnt_nexus.devices.manager import DeviceManager
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab.events import ExperimentEvent, ExperimentFinished

type Experiment = Callable[[BorrowedDevice], AsyncGenerator[ExperimentEvent]]

# Longer than the longest recovery.
_CONNECT_TIMEOUT = 75.0


async def run(config: DeviceConfig, experiment: Experiment, repeat: int = 1) -> bool:
    """Print the events of ``experiment``, and return whether it passed each time."""
    supervisor = TaskSupervisor()
    devices = DeviceManager([config], EventBus(), supervisor)
    devices.start()
    passed = True
    try:
        for _ in range(repeat):
            # Also waits for the recovery after the last repetition.
            await _wait_until_connected(devices, config.id)
            with devices.borrow(config.id, lab.MAX_LOAN_SECONDS) as device:
                async with aclosing(experiment(device)) as events:
                    async for event in events:
                        print(json.dumps(asdict(event)), flush=True)
                        if isinstance(event, ExperimentFinished):
                            passed = passed and event.outcome == "passed"
        # So that the device is left in a known state.
        await _wait_until_connected(devices, config.id)
    finally:
        await supervisor.stop()
    return passed


async def _wait_until_connected(devices: DeviceManager, device_id: str) -> None:
    async def connected() -> None:
        while devices.statuses()[0].state is not DeviceState.CONNECTED:  # noqa: ASYNC110
            await asyncio.sleep(0.02)

    try:
        await asyncio.wait_for(connected(), _CONNECT_TIMEOUT)
    except TimeoutError:
        status = devices.status(device_id)
        reason = status.last_error if status else None
        sys.exit(f"{device_id} is not connected: {reason or 'no answer'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    names = ["connection", "playback", "capture", "interruption", "recovery", "listening"]
    parser.add_argument("experiment", choices=names)
    parser.add_argument("device", help="the identifier of a configured device")
    parser.add_argument("--seconds", type=float, default=3.0, help="only for playback")
    parser.add_argument("--sound", choices=["tone", "silence"], default="tone")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    arguments = parser.parse_args()
    try:
        settings = load_settings(arguments.config, DEFAULT_ENV_FILE)
    except (FileNotFoundError, ConfigurationError) as err:
        parser.error(str(err))
    config = next((item for item in settings.devices if item.id == arguments.device), None)
    if config is None:
        parser.error(f"unknown device: {arguments.device}")

    experiments: dict[str, Experiment] = {
        "connection": lab.connection,
        "playback": lambda device: lab.playback(device, arguments.seconds, arguments.sound),
        "capture": lab.capture,
        "interruption": lab.interruption,
        "recovery": lab.recovery,
    }
    if arguments.experiment == "listening":
        try:
            create_detector = create_detector_factory(settings)
        except VoiceActivationError as err:
            parser.error(str(err))
        if create_detector is None:
            parser.error("listening needs [voice.vad] in the configuration")
        experiments["listening"] = lambda device: lab.listening(
            device, create_detector(), listening_limits(settings)
        )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not asyncio.run(run(config, experiments[arguments.experiment], arguments.repeat)):
        sys.exit(1)


if __name__ == "__main__":
    main()
