"""Whether Time Machine copies the stored diagnostics, which Nexus cannot delete from there.

It only asks and logs, and changes nothing. See docs/configuration.md.
"""

import logging
import plistlib
import subprocess
import sys
import threading
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

# With its path, so that no other program of this name is started.
_TMUTIL = "/usr/bin/tmutil"
# It usually takes 0.1 s.
_TIMEOUT = 5.0
_HELP = "See 'Exclude the folder from backups first' in docs/configuration.md"


def start_backup_check(folder: Path, *, is_storing: bool) -> threading.Thread | None:
    """Look in the background whether ``folder`` is backed up, and log it. Never raises.

    ``is_storing`` says that the folder will be created if it is missing. Returns ``None`` on
    other systems than macOS. A thread, because the server has no event loop yet. It is a
    daemon, so neither the start nor the end of Nexus waits for it.
    """
    if sys.platform != "darwin":
        return None
    try:
        # Now, because the runtime may create it at any moment.
        exists = folder.is_dir()
        thread = threading.Thread(
            target=_check, args=(folder, exists, is_storing), name="backup check", daemon=True
        )
        thread.start()
    except (OSError, RuntimeError) as error:
        _remind(folder, type(error).__name__)
        return None
    return thread


def _check(folder: Path, exists: bool, is_storing: bool) -> None:
    try:
        # A new folder is excluded if the one above it is. tmutil itself does not say that a
        # folder is missing, and calls it included.
        present = folder if exists else next(path for path in folder.parents if path.is_dir())
        is_excluded = _ask(present)
    except Exception as error:  # noqa: BLE001 -- nothing here may matter to Nexus
        # Without its text, which may have more than is useful here.
        _remind(folder, type(error).__name__)
        return
    if is_excluded:
        _LOGGER.debug("Time Machine does not copy %s", folder)
    elif exists or is_storing:
        _LOGGER.warning(
            "Time Machine copies %s, which may contain what was said. Nexus cannot delete "
            "such copies. %s",
            folder,
            _HELP,
        )
    else:
        _remind(folder, "the folder does not exist yet")


def _ask(path: Path) -> bool:
    answer = subprocess.run(
        [_TMUTIL, "isexcluded", "-X", str(path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=_TIMEOUT,
        check=True,
    )
    [found] = plistlib.loads(answer.stdout)
    value = found["IsExcluded"]
    if value not in (0, 1):
        raise ValueError("unknown answer")
    return bool(value)


def _remind(folder: Path, reason: str) -> None:
    _LOGGER.info(
        "It is not known whether Time Machine copies %s (%s). Check it before you store "
        "diagnostics. %s",
        folder,
        reason,
        _HELP,
    )
