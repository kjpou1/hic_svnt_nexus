"""Execution of runs."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable
from contextlib import aclosing, asynccontextmanager
from copy import deepcopy
from uuid import uuid4

from hic_svnt_nexus.harness.context import (
    ConversationLease,
    ConversationStore,
    InvalidRequestError,
    RunContext,
    RunId,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.events import (
    AssistantResponse,
    FailureCode,
    RunCompleted,
    RunEvent,
    RunFailed,
    RunFailure,
    RunStarted,
    SkillFinished,
    SkillStarted,
)
from hic_svnt_nexus.harness.generation import GenerationPolicy, ModelCall
from hic_svnt_nexus.harness.inference import InferenceError, InferenceProvider
from hic_svnt_nexus.harness.router import Router
from hic_svnt_nexus.harness.skill import SkillCall, SkillLookup, SkillResult

_LOGGER = logging.getLogger(__name__)

UNSUPPORTED_TEXT = "Sorry, I can't help with that yet."

_FAILURE_MESSAGES: dict[FailureCode, str] = {
    "skill_failed": "Something went wrong while handling your request.",
    "timeout": "Your request took too long.",
    "internal_error": "Something went wrong inside Nexus.",
    "model_busy": "The language model is busy with other requests. Try again in a moment.",
    "model_unavailable": "The language model is not available.",
    "model_failed": "The language model did not give a usable answer.",
    "answer_truncated": "The answer became too long and was cut off. "
    "It is not part of the conversation.",
}


class AgentEngine:
    """Runs requests: route, then execute one skill or ask the model, and respond.

    The model is asked only if no skill matches. A router or skill that fails does not
    lead to it. Without a provider, such requests are answered as unsupported.

    The engine creates no tasks. A run executes in the task that consumes its
    events, and cancelling that task cancels the run.
    """

    def __init__(
        self,
        router: Router,
        skills: SkillLookup,
        conversations: ConversationStore,
        *,
        step_timeout: float = 30.0,
        max_text_length: int = 4000,
        provider: InferenceProvider | None = None,
        generation: GenerationPolicy | None = None,
    ) -> None:
        self._router = router
        self._skills = skills
        self._conversations = conversations
        self._step_timeout = step_timeout
        self._max_text_length = max_text_length
        self._provider = provider
        self._generation = generation or GenerationPolicy()

    @asynccontextmanager
    async def open_run(self, request: RunRequest) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
        """Claim the conversation and provide the events of the run.

        Entering raises a ``RequestError`` if the request is refused. Leaving
        always releases the conversation, even if no event was consumed.
        """
        text = request.text.strip()
        if not text:
            raise InvalidRequestError("the message is empty")
        if len(text) > self._max_text_length:
            raise InvalidRequestError(
                f"the message is longer than {self._max_text_length} characters"
            )
        lease = self._conversations.claim(request.conversation_id)
        try:
            context = RunContext(
                run_id=RunId(uuid4().hex),
                conversation_id=request.conversation_id,
                client_id=request.client_id,
                user_id=request.user_id,
                text=text,
                history=lease.history,
            )
            async with aclosing(self._execute(context, lease)) as events:
                yield events
        finally:
            lease.release()

    async def _execute(
        self, context: RunContext, lease: ConversationLease
    ) -> AsyncGenerator[RunEvent]:
        run_id = context.run_id
        started = time.monotonic()
        outcome = "cancelled"
        try:
            yield RunStarted(run_id, context.conversation_id)
            terminal: RunCompleted | RunFailed
            try:
                call = await self._route(context)
                if call is None:
                    if self._provider is None:
                        response = AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
                    else:
                        model_call = ModelCall(self._provider, context, self._generation)
                        async with aclosing(model_call.events()) as events:
                            async for event in events:
                                yield event
                        # The provider has released its resources by now.
                        response = AssistantResponse(model_call.answer, "answered")
                else:
                    yield SkillStarted(run_id, call.skill)
                    skill_started = time.monotonic()
                    result = await self._execute_skill(call, context)
                    yield SkillFinished(run_id, call.skill, time.monotonic() - skill_started)
                    response = AssistantResponse(result.text, "answered", call.skill)
                # Completion boundary. Nothing may await between here and the
                # terminal event, so cancellation falls either before the
                # commit or after the run has completed.
                lease.commit(Turn(context.text, response.text, response.outcome))
                terminal = RunCompleted(run_id, response)
            except RunFailure as err:
                # An inference error says no more than its code, which is logged already.
                cause = None if isinstance(err.__cause__, InferenceError) else err.__cause__
                _LOGGER.error("Run %s failed: %s", run_id, err.code, exc_info=cause)
                terminal = RunFailed(run_id, err.code, _FAILURE_MESSAGES[err.code])
            except Exception:
                _LOGGER.exception("Run %s failed: internal_error", run_id)
                terminal = RunFailed(run_id, "internal_error", _FAILURE_MESSAGES["internal_error"])
            # Released first, so that a client may reply to the terminal event
            # immediately without finding the conversation busy.
            lease.release()
            outcome = terminal.type
            yield terminal
        finally:
            _LOGGER.info("Run %s: %s after %.3fs", run_id, outcome, time.monotonic() - started)

    async def _route(self, context: RunContext) -> SkillCall | None:
        return await self._limit(self._router.route(context), "internal_error")

    async def _execute_skill(self, call: SkillCall, context: RunContext) -> SkillResult:
        skill = self._skills.get(call.skill)
        if skill is None:
            raise LookupError(f"router chose an unknown skill: {call.skill}")
        # Routers may reuse calls, so a skill gets arguments it cannot share with other runs.
        arguments = deepcopy(call.arguments)
        return await self._limit(skill.execute(arguments, context), "skill_failed")

    async def _limit[T](self, step: Awaitable[T], failure: FailureCode) -> T:
        """Await ``step`` within the time limit, translating its errors."""
        limit = asyncio.timeout(self._step_timeout)
        try:
            async with limit:
                return await step
        except asyncio.CancelledError as err:
            # Cancelling the run is a request to this task, which the task counts.
            # Without one, something inside the step was cancelled instead.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            raise RunFailure(failure) from err
        except Exception as err:
            # A step may also raise a TimeoutError of its own.
            raise RunFailure("timeout" if limit.expired() else failure) from err
