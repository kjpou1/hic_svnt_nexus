"""Keeping one call of a tool as a file, after a person has read exactly this file.

Nothing is written by itself. The file is private: a person may copy it to the tests or to the
evaluations, and Nexus never does. Nobody replays it yet; see Milestone 08, extension 2.
"""

import hashlib
import json
import os
import re
import tempfile
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from hic_svnt_nexus.harness.tools.contract import ToolDefinition, ToolError, ToolResult

# In the storage of the runtime. Fixed, so that no setting can write elsewhere.
FOLDER = "mcp-fixtures"
FORMAT = 1
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MAX_NAME = 60
# What an editor or a page would not show, or would show in another order. Escaped, so that the
# person sees all of the file. Single surrogates could not even be written.
_HIDDEN = re.compile(
    "[\x7f-\x9f\u00ad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff\ud800-\udfff]"
)

type Clean = Callable[[str], tuple[str, int]]


class FixtureError(Exception):
    """No file was written. ``code`` is a fixed word."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Call:
    """What was asked and what came back. Its ``repr`` shows neither."""

    at: datetime
    definition: ToolDefinition
    arguments: Mapping[str, object]
    outcome: ToolResult | ToolError
    seconds: float

    def __repr__(self) -> str:
        return f"Call({self.definition.name!r}, {self.at})"


class LastCall:
    """Holds only the last call, in memory, until the next one or the end of Nexus."""

    def __init__(self) -> None:
        self._id = ""
        self._call: Call | None = None

    def keep(self, call: Call) -> str:
        if isinstance(call.outcome, ToolResult):
            call = replace(call, outcome=replace(call.outcome, raw=None))
        self._id, self._call = uuid.uuid4().hex, call
        return self._id

    def get(self, call_id: str) -> Call:
        if self._call is None or call_id != self._id:
            raise FixtureError("call_not_kept")
        return self._call


@dataclass(frozen=True, slots=True)
class Fixture:
    """A file that could be written, and nothing else than this one."""

    path: Path
    content: str
    # Credentials that were found and replaced.
    secrets_removed: int

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.content.encode()).hexdigest()


def prepare(call: Call, name: str, clean: Clean, folder: Path) -> Fixture:
    """Return the next version of ``name`` in ``folder`` for ``call``. Writes nothing. Blocks."""
    if len(name) > _MAX_NAME or not _NAME.fullmatch(name):
        raise FixtureError("name_form")
    identifier = f"{name}-v{_find_last_version(folder, name) + 1}"
    definition = asdict(call.definition) | {"fingerprint": call.definition.fingerprint}
    record: dict[str, object] = {
        "format": FORMAT,
        "id": identifier,
        "recorded_at": call.at.isoformat(),
        "nexus_version": version("hic-svnt-nexus"),
        "secrets_removed": 0,
        "tool": definition,
        "arguments": call.arguments,
        "result": None,
        "error": None,
        "seconds": {"total": round(call.seconds, 3)},
    }
    if isinstance(call.outcome, ToolError):
        record["error"] = {"code": call.outcome.code, "problems": call.outcome.problems}
    else:
        result = asdict(call.outcome)
        del result["raw"]
        timings = {step: round(seconds, 3) for step, seconds in result.pop("timings").items()}
        record |= {"result": result, "seconds": timings | {"total": round(call.seconds, 3)}}
    text, removed = clean(_write(record))
    cleaned = json.loads(text)
    if cleaned["tool"] != json.loads(_write(definition)):
        # It would no longer be the definition of its fingerprint.
        raise FixtureError("secret_in_definition")
    cleaned["secrets_removed"] = removed
    content = _HIDDEN.sub(lambda sign: f"\\u{ord(sign[0]):04x}", _write(cleaned)) + "\n"
    return Fixture(folder / f"{identifier}.json", content, removed)


def save(fixture: Fixture) -> None:
    """Write the complete file, or nothing. Never replaces one. Blocks."""
    try:
        folder = fixture.path.parent
        folder.parent.mkdir(parents=True, exist_ok=True)
        folder.mkdir(mode=0o700, exist_ok=True)
        # Only its owner may read it.
        descriptor, copy = tempfile.mkstemp(dir=folder, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(fixture.content.encode())
                file.flush()
                os.fsync(file.fileno())
            try:
                # Unlike a renaming, this fails if the name is taken.
                fixture.path.hardlink_to(copy)
            except FileExistsError:
                raise FixtureError("fixture_changed") from None
        finally:
            Path(copy).unlink(missing_ok=True)
    except OSError as err:
        raise FixtureError("not_writable") from err


def _write(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _find_last_version(folder: Path, name: str) -> int:
    pattern = re.compile(rf"{re.escape(name)}-v(\d{{1,9}})\.json")
    try:
        found = [pattern.fullmatch(file.name) for file in folder.iterdir()]
    except FileNotFoundError:
        return 0
    except OSError as err:
        raise FixtureError("not_writable") from err
    return max((int(match[1]) for match in found if match), default=0)
