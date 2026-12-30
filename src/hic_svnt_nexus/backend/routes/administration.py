"""Showing, saving and reloading the settings, on this computer only.

The rules are those of ``core/administration.py``. Nothing here returns keys, paths, or the
recording and the words of a voice.
"""

import io
import wave
from collections.abc import Awaitable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hic_svnt_nexus.backend.dependencies import read_json_body, require_own_page
from hic_svnt_nexus.core.administration import (
    ChangeResult,
    SettingsAdministration,
    SettingsConflictError,
    SettingsRefusedError,
    list_voices,
)
from hic_svnt_nexus.core.config import VolumeDb
from hic_svnt_nexus.voice.speech import Speech, SpeechError

_MAX_BYTES = 10_000
_GAIN_UNSUPPORTED = (
    "The speech synthesis service does not support this volume. "
    "Update and restart the service, or use 0."
)

# This exception to the need for a login is limited to initial development; see the
# specification of the settings page.
router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_own_page)])


class _Reload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # The file that the client has seen.
    file: str = Field(max_length=64)


class _Change(_Reload):
    changes: dict[str, bool | int | float | str | list[str] | None] = Field(min_length=1)
    reload: bool = False


class _Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    # Without one, the default voice speaks.
    language: str | None = Field(None, max_length=3)
    volume_db: VolumeDb
    # Instead of the saved one.
    reference_voice: str | None = Field(None, max_length=200)
    # The default voice, although the language may have one of its own in the file.
    use_default: bool = False


def _get_administration(request: Request) -> SettingsAdministration:
    administration = request.app.state.administration
    if administration is None:
        raise HTTPException(409, {"code": "no_file"})
    return administration


Administration = Annotated[SettingsAdministration, Depends(_get_administration)]


async def _attempt(
    administration: SettingsAdministration, work: Awaitable[ChangeResult]
) -> dict[str, Any]:
    try:
        result = await work
    except SettingsConflictError as err:
        raise HTTPException(409, {"code": "file_changed"}) from err
    except SettingsRefusedError as err:
        problems = [{"path": path, "reason": reason} for path, reason in err.problems]
        raise HTTPException(422, {"code": "refused", "problems": problems}) from err
    return asdict(result) | {"state": asdict(await administration.state())}


@router.get("")
async def show_settings(administration: Administration, response: Response) -> dict[str, Any]:
    """The saved and the active settings, and where they differ."""
    response.headers["Cache-Control"] = "no-store"
    return asdict(await administration.state())


@router.get("/voices")
def show_voices(_: Administration) -> list[str]:
    """The names of the voices that can be chosen."""
    return list_voices()


@router.post("/voice-preview", response_class=Response)
async def preview_voice(request: Request, administration: Administration) -> Response:
    """Return a sentence, spoken at the given volume. Nothing is saved."""
    body = await read_json_body(request, _Preview)
    try:
        speech = await administration.preview(
            body.language, body.volume_db, body.reference_voice, use_default=body.use_default
        )
    except SettingsRefusedError as err:
        raise HTTPException(422, str(err)) from err
    except SpeechError as err:
        if err.code == "gain_unsupported":
            raise HTTPException(409, _GAIN_UNSUPPORTED) from err
        raise HTTPException(503, f"Speech synthesis failed: {err.code}") from err
    return Response(_to_wav(speech), media_type="audio/wav", headers={"Cache-Control": "no-store"})


def _to_wav(speech: Speech) -> bytes:
    result = io.BytesIO()
    with wave.open(result, "wb") as writer:
        writer.setframerate(speech.audio_format.rate)
        writer.setsampwidth(speech.audio_format.width)
        writer.setnchannels(speech.audio_format.channels)
        writer.writeframes(speech.pcm)
    return result.getvalue()


@router.patch("")
async def change_settings(request: Request, administration: Administration) -> dict[str, Any]:
    """Save changes, and activate them if ``reload`` is true.

    ``saved`` and ``activated`` are separate: a file may be saved without being active.
    """
    body = await read_json_body(request, _Change, _MAX_BYTES)
    return await _attempt(
        administration, administration.change(body.file, body.changes, body.reload)
    )


@router.post("/reload")
async def reload_settings(request: Request, administration: Administration) -> dict[str, Any]:
    """Activate what is saved, as far as that is possible without a restart."""
    body = await read_json_body(request, _Reload)
    return await _attempt(administration, administration.reload(body.file))
