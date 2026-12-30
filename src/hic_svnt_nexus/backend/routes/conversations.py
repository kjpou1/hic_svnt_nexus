"""Text conversations, streamed as newline-delimited JSON."""

import json
from collections.abc import AsyncGenerator
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from hic_svnt_nexus.backend.dependencies import RuntimeDependency
from hic_svnt_nexus.backend.streaming import LimitedStreamingResponse
from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationBusyError,
    ConversationId,
    ConversationNotFoundError,
    InvalidRequestError,
    RunRequest,
)
from hic_svnt_nexus.harness.events import RunCompleted, RunEvent, SkillStarted
from hic_svnt_nexus.memory.conversations import ConversationLimitError

router = APIRouter(prefix="/conversations", tags=["conversations"])

_CLIENT = ClientId("http")
_NDJSON = "application/x-ndjson"


class ConversationResponse(BaseModel):
    id: str


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


async def open_run(
    conversation_id: str, message: MessageRequest, runtime: RuntimeDependency
) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
    """Own the conversation from before the response starts until it has ended."""
    request = RunRequest(ConversationId(conversation_id), _CLIENT, message.text)
    try:
        async with runtime.text_engine.open_run(request) as events:
            yield events
    except ConversationNotFoundError as err:
        raise HTTPException(404, str(err)) from err
    except ConversationBusyError as err:
        raise HTTPException(409, str(err)) from err
    except InvalidRequestError as err:
        raise HTTPException(422, str(err)) from err


@router.post("", status_code=201, responses={503: {"description": "All conversations in use"}})
async def create_conversation(runtime: RuntimeDependency) -> ConversationResponse:
    """Start an empty conversation."""
    try:
        return ConversationResponse(id=runtime.conversations.create())
    except ConversationLimitError as err:
        raise HTTPException(503, str(err)) from err


@router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={
        200: {"description": "Run events, one JSON object per line", "content": {_NDJSON: {}}},
        404: {"description": "Unknown conversation"},
        409: {"description": "The conversation is busy"},
    },
)
async def send_message(
    events: Annotated[AsyncGenerator[RunEvent], Depends(open_run)],
    runtime: RuntimeDependency,
) -> StreamingResponse:
    """Run a message and stream its events.

    Closing the request cancels the run, and so does not reading the response. A run
    that has already completed stays completed, even if its last event is not delivered.
    """
    return LimitedStreamingResponse(
        _encode(events),
        send_timeout=runtime.settings.backend.send_timeout,
        media_type=_NDJSON,
        headers={"Cache-Control": "no-store"},
    )


async def _encode(events: AsyncGenerator[RunEvent]) -> AsyncGenerator[str]:
    async for event in events:
        content = asdict(event)
        if isinstance(event, RunCompleted):
            # Nothing here speaks, so the wording for listening is no part of this API.
            del content["response"]["spoken_text"]
        elif isinstance(event, SkillStarted):
            # For diagnostics. The response names its language itself.
            del content["language_policy"], content["language"]
        yield json.dumps(content) + "\n"
