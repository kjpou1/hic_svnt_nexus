"""Execution of runs."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Sequence
from contextlib import aclosing, asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import assert_never
from uuid import uuid4

from hic_svnt_nexus.harness.context import (
    ConversationBusyError,
    ConversationLease,
    ConversationNotFoundError,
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
from hic_svnt_nexus.harness.generation import (
    GenerationPolicy,
    SkillModelAccess,
    build_request,
)
from hic_svnt_nexus.harness.inference import InferenceError, InferenceProvider
from hic_svnt_nexus.harness.inspection import BeginInspection
from hic_svnt_nexus.harness.loop import AgentLoop, ToolAccess
from hic_svnt_nexus.harness.policies import (
    Choose,
    LanguageMode,
    LanguagePolicies,
    answer_like_the_question,
    choose_randomly,
)
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    PolicySource,
    PreparationOutcome,
    RefusalReason,
    RefusedRequest,
    RequestRecord,
    ResponseLanguageSource,
    RunClock,
    RunObserver,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import (
    RouteAttempt,
    RouteDecision,
    RouteOutcome,
    Router,
    Unrouted,
)
from hic_svnt_nexus.harness.skill import SkillCall, SkillLookup, SkillResult
from hic_svnt_nexus.harness.tools.contract import Tool

_LOGGER = logging.getLogger(__name__)

UNSUPPORTED_TEXT = "Sorry, I can't help with that yet."

_FAILURE_MESSAGES: dict[FailureCode, str] = {
    "routing_failed": "Nexus could not decide how to handle your request. Try again in a moment.",
    "skill_failed": "Something went wrong while handling your request.",
    "timeout": "Your request took too long.",
    "internal_error": "Something went wrong inside Nexus.",
    "model_busy": "The language model is busy with other requests. Try again in a moment.",
    "model_unavailable": "The language model is not available.",
    "model_failed": "The language model did not give a usable answer.",
    "answer_truncated": "The answer became too long and was cut off. "
    "It is not part of the conversation.",
}


@dataclass(slots=True)
class _Recording:
    """What is known about one run so far.

    ``open_run`` owns it and passes it on explicitly. A context variable would not do:
    a run may begin in one task and be closed by another.
    """

    run_id: RunId
    request: RunRequest
    clock: RunClock = field(default_factory=RunClock.start)
    released_after: float | None = None
    terminal: RunCompleted | RunFailed | None = None
    terminal_event_consumed: bool = False
    route: StepRecord | None = None
    route_outcome: RouteOutcome | None = None
    route_attempts: tuple[RouteAttempt, ...] = ()
    # Of routers, as they end.
    route_calls: list[ModelCallRecord] = field(default_factory=list[ModelCallRecord])
    skill: StepRecord | None = None
    model_call: ModelCallRecord | None = None
    earlier_model_calls: tuple[ModelCallRecord, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    tool_preparation: ToolPreparationRecord | None = None
    language_policy: LanguageMode | None = None
    language_policy_source: PolicySource | None = None
    routed_language: str | None = None
    response_language: str | None = None
    response_language_source: ResponseLanguageSource | None = None

    def conversation_released(self) -> None:
        if self.released_after is None:
            self.released_after = self.clock.elapsed()

    def finish(self) -> RunRecord:
        self.conversation_released()
        assert self.released_after is not None
        terminal = self.terminal
        completed = isinstance(terminal, RunCompleted)
        return RunRecord(
            run_id=self.run_id,
            conversation_id=self.request.conversation_id,
            client_id=self.request.client_id,
            started_at=self.clock.started_at,
            seconds=self.clock.elapsed(),
            conversation_held_seconds=self.released_after,
            outcome="cancelled" if terminal is None else "completed" if completed else "failed",
            failure=terminal.code if isinstance(terminal, RunFailed) else None,
            response=terminal.response.outcome if completed else None,
            terminal_event_consumed=self.terminal_event_consumed,
            route=self.route,
            route_outcome=self.route_outcome,
            route_attempts=self.route_attempts,
            interrupted_route_calls=() if self.route_outcome else tuple(self.route_calls),
            skill=self.skill,
            model_call=self.model_call,
            earlier_model_calls=self.earlier_model_calls,
            tool_calls=self.tool_calls,
            tool_preparation=self.tool_preparation,
            request_language=self.request.language,
            language_policy=self.language_policy,
            response_language=self.response_language,
            request_language_source=self.request.language_source if self.request.language else None,
            routed_language=self.routed_language,
            language_policy_source=self.language_policy_source,
            response_language_source=self.response_language_source,
            origin=self.request.origin,
        )


class AgentEngine:
    """Runs requests: route, then execute one skill or ask the model, and respond.

    The router alone chooses the skill. If it chooses none, its reason decides whether the
    model is asked. It can use the tools of ``tool_access``, but only for a request that matched
    nothing: one that is uncertain or ambiguous must never lead to an action. A router or
    skill that fails does not lead to it, and neither does a request that the router knows to
    be unsupported. Without a provider, requests for the model are answered as unsupported.
    With one, ``generation`` is needed, and a skill may ask the model once, with a prompt of
    its own; see ``SkillModel``.

    The engine creates no tasks. A run executes in the task that consumes its
    events, and cancelling that task cancels the run.

    ``language_policies`` are asked once for each execution of a skill, before it begins.

    ``observer`` receives one record for each request, after everything it used was released.
    It holds no text of a conversation. ``inspection`` may ask for that, for one run at a time.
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
        observer: RunObserver | None = None,
        inspection: BeginInspection = lambda: None,
        language_policies: LanguagePolicies = answer_like_the_question,
        choose: Choose = choose_randomly,
        tool_access: ToolAccess | None = None,
    ) -> None:
        if provider is not None and generation is None:
            raise ValueError("an engine with a provider needs a generation policy")
        self._router = router
        self._skills = skills
        self._conversations = conversations
        self._step_timeout = step_timeout
        self._max_text_length = max_text_length
        self._provider = provider
        self._generation = generation
        self._observer = observer
        self._begin_inspection = inspection
        self._language_policies = language_policies
        self._choose = choose
        self._tool_access = tool_access

    @asynccontextmanager
    async def open_run(self, request: RunRequest) -> AsyncGenerator[AsyncGenerator[RunEvent]]:
        """Claim the conversation and provide the events of the run.

        Entering raises a ``RequestError`` if the request is refused. Leaving
        always releases the conversation, even if no event was consumed.
        """
        try:
            text, lease = self._admit(request)
        except (InvalidRequestError, ConversationNotFoundError, ConversationBusyError) as err:
            self._report(
                RefusedRequest(
                    request.client_id, datetime.now(UTC), _describe_refusal(err), request.origin
                )
            )
            raise
        recording: _Recording | None = None
        try:
            # Within the boundary, so that a failure here releases the conversation too.
            recording = _Recording(RunId(uuid4().hex), request)
            context = RunContext(
                run_id=recording.run_id,
                conversation_id=request.conversation_id,
                client_id=request.client_id,
                user_id=request.user_id,
                text=text,
                history=lease.history,
                language=request.language,
                note_model_call=recording.route_calls.append,
                inspector=self._begin_inspection(),
            )
            async with aclosing(self._execute(context, lease, recording)) as events:
                yield events
        finally:
            lease.release()
            # Nothing here awaits, so a cancellation cannot prevent the report.
            if recording is not None:
                self._report(recording.finish())

    def _admit(self, request: RunRequest) -> tuple[str, ConversationLease]:
        """Check the message and claim its conversation."""
        text = request.text.strip()
        if not text:
            raise InvalidRequestError("the message is empty")
        if len(text) > self._max_text_length:
            raise InvalidRequestError(
                f"the message is longer than {self._max_text_length} characters"
            )
        return text, self._conversations.claim(request.conversation_id)

    def _report(self, record: RequestRecord) -> None:
        if self._observer is None:
            return
        try:
            self._observer(record)
        except Exception:
            # Isolation boundary: observing a request must not change its result.
            _LOGGER.exception("Observing a request failed")

    async def _execute(
        self, context: RunContext, lease: ConversationLease, recording: _Recording
    ) -> AsyncGenerator[RunEvent]:
        run_id, clock = context.run_id, recording.clock
        yield RunStarted(run_id, context.conversation_id)
        terminal: RunCompleted | RunFailed
        try:
            began = clock.elapsed()
            try:
                decision = await self._route(context)
            finally:
                recording.route = clock.step("route", began)
            recording.route_outcome = decision.outcome
            recording.route_attempts = decision.attempts
            call = decision.result
            if not isinstance(call, SkillCall):
                if not _may_converse(call) or self._provider is None:
                    response = AssistantResponse(UNSUPPORTED_TEXT, "unsupported")
                else:
                    tools = await self._offer_tools(recording) if call == "no_match" else ()
                    loop = self._create_loop(self._provider, context, clock, tools)
                    try:
                        async with aclosing(loop.events()) as events:
                            async for event in events:
                                yield event
                    finally:
                        if loop.model_calls:
                            *earlier, recording.model_call = loop.model_calls
                            recording.earlier_model_calls = tuple(earlier)
                        recording.tool_calls = tuple(loop.tool_calls)
                    # The provider has released its resources by now.
                    response = AssistantResponse(loop.answer, "answered")
            else:
                policy = self._language_policies(call.skill)
                # The matched phrase is surer of its language than speech recognition.
                chosen = policy.resolve(self._choose)
                language = chosen or call.language or context.language
                provider = self._provider
                model = (
                    None
                    if provider is None
                    else SkillModelAccess(provider, run_id, clock, context.inspector)
                )
                context = replace(
                    context,
                    response_language=language,
                    model=model,
                    note_model_call=None,
                    inspector=None,
                )
                recording.language_policy = policy.mode
                recording.language_policy_source = "settings" if policy.configured else "default"
                recording.routed_language = call.language
                recording.response_language = language
                recording.response_language_source = (
                    "policy"
                    if chosen
                    else "router"
                    if call.language
                    else "request"
                    if context.language
                    else None
                )
                yield SkillStarted(run_id, call.skill, policy.mode, language)
                began = clock.elapsed()
                try:
                    result = await self._execute_skill(call, context)
                finally:
                    recording.skill = clock.step(call.skill, began)
                    if model is not None:
                        model.close()
                        recording.model_call = model.record
                # A skill may have a reason for another one, such as a translation.
                if result.language and (result.chose_language or result.language != language):
                    recording.response_language = result.language
                    recording.response_language_source = "skill"
                yield SkillFinished(run_id, call.skill, recording.skill.seconds)
                response = AssistantResponse(
                    result.text, "answered", call.skill, result.language, result.spoken_text
                )
            # Completion boundary. Nothing may await between here and the
            # terminal event, so cancellation falls either before the
            # commit or after the run has completed.
            lease.commit(Turn(context.text, response.text, response.outcome))
            terminal = RunCompleted(run_id, response)
        except RunFailure as err:
            # An inference error says no more than its code, which is recorded already.
            cause = None if isinstance(err.__cause__, InferenceError) else err.__cause__
            _LOGGER.error("Run %s failed: %s", run_id, err.code, exc_info=cause)
            terminal = RunFailed(run_id, err.code, _FAILURE_MESSAGES[err.code])
        except Exception:
            _LOGGER.exception("Run %s failed: internal_error", run_id)
            terminal = RunFailed(run_id, "internal_error", _FAILURE_MESSAGES["internal_error"])
        # Released first, so that a client may reply to the terminal event
        # immediately without finding the conversation busy.
        lease.release()
        recording.conversation_released()
        recording.terminal = terminal
        yield terminal
        recording.terminal_event_consumed = True

    async def _offer_tools(self, recording: _Recording) -> Sequence[Tool]:
        if self._tool_access is None:
            return ()
        began = recording.clock.elapsed()
        # Unless it ends in another way.
        outcome: PreparationOutcome = "cancelled"
        tools: tuple[Tool, ...] = ()
        limit = asyncio.timeout(self._step_timeout)
        try:
            async with limit:
                tools = tuple(await self._tool_access.offer())
            outcome = "completed"
        except Exception as err:  # noqa: BLE001 -- a conversation is possible without tools
            outcome = "timeout" if limit.expired() else "failed"
            tools = ()
            _LOGGER.warning("No tools are available: %s", type(err).__name__)
        finally:
            recording.tool_preparation = ToolPreparationRecord(
                began,
                recording.clock.elapsed() - began,
                outcome,
                len(tools) if outcome == "completed" else None,
            )
        return tools

    def _create_loop(
        self,
        provider: InferenceProvider,
        context: RunContext,
        clock: RunClock,
        tools: Sequence[Tool],
    ) -> AgentLoop:
        policy, access = self._generation, self._tool_access
        assert policy is not None  # Checked with the provider.
        if tools and access is not None:
            policy = access.generation(tools)
        return AgentLoop(
            provider,
            build_request(context, policy),
            context.run_id,
            clock,
            tools,
            access.limits if access else None,
            history_turns=len(context.history),
            prompt=policy.identity,
            inspector=context.inspector,
            today=access.today() if access and access.today else None,
            after_tools=access.after_tools if access else None,
        )

    async def _route(self, context: RunContext) -> RouteDecision:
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
        except RunFailure:
            # The model could not answer a skill, and the reason is known.
            raise
        except Exception as err:
            # A step may also raise a TimeoutError of its own.
            raise RunFailure("timeout" if limit.expired() else failure) from err


def _may_converse(reason: Unrouted) -> bool:
    """Return whether a request without a skill may be answered as general conversation."""
    match reason:
        case "no_match" | "uncertain" | "ambiguous":
            # For the last two until Nexus can ask what was meant.
            return True
        case "unsupported":
            return False
        case "failed":
            raise RunFailure("routing_failed")
        case _:
            assert_never(reason)


def _describe_refusal(
    error: InvalidRequestError | ConversationNotFoundError | ConversationBusyError,
) -> RefusalReason:
    match error:
        case InvalidRequestError():
            return "invalid_request"
        case ConversationNotFoundError():
            return "conversation_not_found"
        case ConversationBusyError():
            return "conversation_busy"
