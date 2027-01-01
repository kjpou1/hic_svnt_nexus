"""Asking a model again until it answers: it may ask for tools, and gets their results.

The loop knows neither the conversation nor its lease. The engine decides which tools a run
gets, and whether the answer counts. Without tools, there is exactly one round.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import date
from uuid import uuid4

from hic_svnt_nexus.harness.context import RunId
from hic_svnt_nexus.harness.events import (
    AnswerDelta,
    ModelStarted,
    RunFailure,
    ToolFinished,
    ToolStarted,
)
from hic_svnt_nexus.harness.generation import GenerationPolicy, ModelCall
from hic_svnt_nexus.harness.inference import (
    InferenceProvider,
    InferenceRequest,
    Message,
    ToolCall,
)
from hic_svnt_nexus.harness.inspection import RunInspector
from hic_svnt_nexus.harness.prompts import AfterTools, PromptIdentity
from hic_svnt_nexus.harness.records import (
    ModelCallRecord,
    RunClock,
    ToolCallRecord,
    ToolOutcome,
    ToolReason,
)
from hic_svnt_nexus.harness.tools.contract import Tool, ToolError, ToolErrorCode, ToolResult
from hic_svnt_nexus.harness.tools.dates import describe_dates, mark_dates
from hic_svnt_nexus.harness.tools.passages import choose_passages, read_pages
from hic_svnt_nexus.harness.tools.shorten import shorten

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LoopLimits:
    """Of one run. After the last round with tools, the model has to answer without them."""

    rounds: int = 3
    calls: int = 3
    # Of all results together. The harness cannot count tokens.
    result_characters: int = 5000
    # Of one list of web pages. Only passages that fit the question are kept of it, and reading
    # is most of the time until the first word (EXP-024).
    page_characters: int = 2000
    # From the first round until no further tool begins or goes on. A model has its own limit.
    seconds: float = 60.0
    # How long a later round waits if another run has taken the place at the model.
    busy_seconds: float = 15.0


@dataclass(frozen=True, slots=True)
class ToolAccess:
    """What an engine needs to give tools to its runs."""

    # Asked once at the beginning of a run. May be empty.
    offer: Callable[[], Awaitable[Sequence[Tool]]]
    # For a run with these tools. Its text says what they can do, and denies none of them.
    generation: Callable[[Sequence[Tool]], GenerationPolicy]
    after_tools: AfterTools
    limits: LoopLimits = LoopLimits()
    # Where the user is. With it, the model learns which dates of a web page are past.
    today: Callable[[], date] | None = None


_BEFORE_CONTACT: frozenset[ToolErrorCode] = frozenset(
    {
        "invalid_arguments",
        "disabled",
        "not_authorized",
        "definition_changed",
        "unavailable",
        "unauthenticated",
        "timeout",
    }
)
_NOT_EXECUTED: dict[ToolReason, str] = {
    "unknown_tool": "there is no tool with this name",
    "limit_reached": "no further call is allowed for this request",
    "repeated": "the same call was made before",
    "invalid_arguments": "the arguments are wrong",
    "timeout": "the tool could not be reached in time",
}
_CUT = "\n\n[The rest of the result was left out.]"
# A longer one would bury the instruction. The model has it anyway.
_MAX_REPEATED = 300


class AgentLoop:
    """The rounds of one run. Do not reuse it."""

    def __init__(
        self,
        provider: InferenceProvider,
        request: InferenceRequest,
        run_id: RunId,
        clock: RunClock,
        tools: Sequence[Tool] = (),
        limits: LoopLimits | None = None,
        *,
        history_turns: int = 0,
        prompt: PromptIdentity | None = None,
        inspector: RunInspector | None = None,
        today: date | None = None,
        after_tools: AfterTools | None = None,
    ) -> None:
        """Tools need ``after_tools``."""
        self._provider = provider
        self._request = request
        self._run_id = run_id
        self._clock = clock
        self._tools = {tool.definition.name: tool for tool in tools}
        if len(self._tools) < len(tools):
            raise ValueError("two tools have the same name")
        if tools and after_tools is None:
            raise ValueError("a run with tools needs the instructions for their results")
        self._limits = limits or LoopLimits()
        self._history_turns = history_turns
        self._prompt = prompt
        self._inspector = inspector
        self._today = today
        self._after_tools = after_tools
        self._question = request.messages[-1].content
        # What the model may read of web pages.
        self._pages = ""
        self._room = self._limits.result_characters
        self._deadline = 0.0
        self._answered: tuple[str, tuple[ToolCall, ...]] = "", ()
        self._last_call_id = ""
        # Name and arguments of all calls that were executed.
        self._executed: list[tuple[str, object]] = []
        self.answer = ""
        # In the order in which they began, however the run ends.
        self.model_calls: list[ModelCallRecord] = []
        self.tool_calls: list[ToolCallRecord] = []

    async def events(
        self,
    ) -> AsyncGenerator[ModelStarted | AnswerDelta | ToolStarted | ToolFinished]:
        """Report what happens. Ends normally only with ``answer``, else ``RunFailure``."""
        self._deadline = asyncio.get_running_loop().time() + self._limits.seconds
        definitions = tuple(tool.definition for tool in self._tools.values())
        messages = self._request.messages
        may_ask = bool(definitions)
        for number in range(1, self._limits.rounds + 2):
            request = replace(
                self._request, messages=messages, tools=definitions if may_ask else ()
            )
            call = self._create_call(request, is_first=number == 1)
            async with aclosing(self._ask(call, request, is_first=number == 1)) as asking:
                async for event in asking:
                    yield event
            text, calls = self._answered
            if not calls:
                self.answer = text
                return
            results: list[Message] = []
            begun = 0
            try:
                for each in calls:
                    begun += 1
                    async with aclosing(self._handle(each, results)) as handling:
                        async for event in handling:
                            yield event
            finally:
                # Only if the run ends here: no model will read about them, but the record has to.
                self._note_not_begun(calls[begun:])
            # What a tool has answered may try to give instructions. So from then on, the model
            # can no longer send anything outside, such as parts of the conversation.
            may_ask = (
                number < self._limits.rounds
                and len(self._executed) < self._limits.calls
                and self._remaining() > 0
                and not any(
                    record.outcome in ("completed", "reported_error") for record in self.tool_calls
                )
            )
            if not may_ask:
                results[-1] = replace(results[-1], content=results[-1].content + self._remind())
            messages = (*messages, Message("assistant", text, calls), *results)
        raise AssertionError("the last round offers no tools, so it cannot ask for one")

    def _remind(self) -> str:
        """Repeat the task. After the results, that works better than a warning before them.

        See EXP-018. No wording makes it certain, so the last round has no tools either.
        """
        prompt = self._after_tools
        assert prompt is not None  # Checked with the tools.
        question = " ".join(self._question.split())
        message = prompt.long_question
        if len(question) <= _MAX_REPEATED:
            # Otherwise, the model often answers in the language of the results.
            message = prompt.question.format(question=repr(question))
        dates = ""
        if self._pages and self._today:
            dates = f" {describe_dates(self._pages, self._today, prompt)}"
        answer_now = prompt.answer_now.format(message=message, dates=dates, style=prompt.style)
        return f"\n\n{answer_now}"

    def _remaining(self) -> float:
        return self._deadline - asyncio.get_running_loop().time()

    # The model

    def _create_call(self, request: InferenceRequest, *, is_first: bool) -> ModelCall:
        prompt = self._prompt
        if prompt is not None and self._after_tools is not None and not is_first:
            # It reads more than the first round, so it is another prompt.
            prompt = self._after_tools.identify(prompt)
        return ModelCall(
            self._provider,
            request,
            self._run_id,
            self._clock,
            "conversation",
            history_turns=self._history_turns,
            prompt=prompt,
            # Later requests hold arguments and results of tools, which nobody may store.
            inspector=self._inspector if is_first else None,
        )

    async def _ask(
        self, call: ModelCall, request: InferenceRequest, *, is_first: bool
    ) -> AsyncGenerator[ModelStarted | AnswerDelta]:
        """Report one round. What the model has answered is in ``_answered`` then."""
        patience = asyncio.get_running_loop().time() + self._limits.busy_seconds
        while True:
            try:
                async with aclosing(call.events()) as events:
                    async for event in events:
                        yield event
            except RunFailure:
                # Another run took the place while a tool was working.
                is_busy = call.record is not None and call.record.outcome == "busy"
                if is_first or not is_busy or asyncio.get_running_loop().time() >= patience:
                    self._note(call)
                    raise
            except BaseException:
                self._note(call)
                raise
            else:
                self._note(call)
                self._answered = call.answer, call.tool_calls
                return
            await asyncio.sleep(0.25)
            call = self._create_call(request, is_first=False)

    def _note(self, call: ModelCall) -> None:
        if call.record is None:
            return
        self.model_calls.append(call.record)
        self.tool_calls = [
            record
            # Refused before the service was asked, such as for a model that is busy.
            if record.result_sent_to or call.record.provider is None
            else replace(record, result_sent_to=call.call_id)
            for record in self.tool_calls
        ]
        self._last_call_id = call.call_id

    # The tools

    def _note_not_begun(self, calls: Sequence[ToolCall]) -> None:
        self.tool_calls += [
            ToolCallRecord(
                uuid4().hex,
                self._last_call_id,
                call.name if call.name in self._tools else None,
                "not_executed",
                "cancelled",
            )
            for call in calls
        ]

    async def _handle(
        self, call: ToolCall, results: list[Message]
    ) -> AsyncGenerator[ToolStarted | ToolFinished]:
        """Execute one call if that is allowed. Always adds what the model may read about it."""
        tool = self._tools.get(call.name)
        # A model can put anything into a name, so only a known one is passed on.
        name = call.name if tool else None
        began = self._clock.elapsed()
        # Valid if the run is cancelled meanwhile: the tool may have had its effect.
        record = ToolCallRecord(
            uuid4().hex, self._last_call_id, name, "unknown", "cancelled", began, 0.0
        )
        objection = self._find_objection(call, tool)
        if tool is None or objection is not None:
            record = replace(
                record,
                outcome="not_executed",
                reason=objection,
                offset_seconds=None,
                seconds=None,
            )
            self.tool_calls.append(record)
            text = self._describe_refusal(objection)
        else:
            self._executed.append((call.name, call.arguments))
            self.tool_calls.append(record)
            try:
                yield ToolStarted(self._run_id, record.call_id, call.name, call.arguments)
                outcome, reason, text, is_cut = await self._execute(tool, call)
                record = replace(record, outcome=outcome, reason=reason, truncated=is_cut)
            finally:
                record = replace(record, seconds=self._clock.elapsed() - began)
                self.tool_calls[-1] = record
        results.append(Message("tool", text, tool_call_id=call.id))
        yield ToolFinished(
            self._run_id, record.call_id, name, record.outcome, record.seconds or 0.0
        )

    def _find_objection(self, call: ToolCall, tool: Tool | None) -> ToolReason | None:
        if tool is None:
            return "unknown_tool"
        if (call.name, call.arguments) in self._executed:
            return "repeated"
        if len(self._executed) >= self._limits.calls or self._remaining() <= 0:
            return "limit_reached"
        return None

    async def _execute(
        self, tool: Tool, call: ToolCall
    ) -> tuple[ToolOutcome, ToolReason | None, str, bool]:
        """Never raises for a defect of a tool: the model gets words instead."""
        limit = asyncio.timeout(self._remaining())
        try:
            async with limit:
                result: object = await tool.execute(call.arguments)
        except ToolError as err:
            if err.code in _BEFORE_CONTACT:
                return (
                    "not_executed",
                    err.code,
                    self._describe_refusal(err.code, err.problems),
                    False,
                )
            if err.code == "outcome_unknown":
                return "unknown", err.code, _describe_unknown(), False
            return "failed", err.code, "The tool gave no usable answer.", False
        except asyncio.CancelledError:
            # As for skills: without a request to this task, something else was cancelled.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            return "unknown", "defect", _describe_unknown(), False
        except TimeoutError:
            reason: ToolReason = "timeout" if limit.expired() else "defect"
            return "unknown", reason, _describe_unknown(), False
        except Exception as err:  # noqa: BLE001 -- a defective tool must not end the run
            # Without its message, which may hold content.
            _LOGGER.error("A tool of run %s has a defect: %s", self._run_id, type(err).__name__)
            return "unknown", "defect", _describe_unknown(), False
        if not isinstance(result, ToolResult):
            return "failed", "defect", "The tool gave no usable answer.", False
        text, is_cut = self._shorten(result, call)
        if result.is_error:
            return (
                "reported_error",
                None,
                f"The tool reported an error.\n{self._mark(text)}",
                is_cut,
            )
        if not text:
            return "completed", None, "No result was found.", is_cut
        return "completed", None, self._mark(text), is_cut

    def _shorten(self, result: ToolResult, call: ToolCall) -> tuple[str, bool]:
        text = result.text.strip()
        if not text and result.structured:
            text = json.dumps(result.structured, ensure_ascii=False)
        # Halves of a character could not be sent.
        text = text.encode(errors="replace").decode()
        pages = None if result.is_error else read_pages(text)
        shown, is_cut = text, False
        if pages is None:
            shown, is_cut = shorten(text, self._room)
        else:
            room = min(self._room, self._limits.page_characters)
            if len(text) > room:
                # What the model has searched for is often in the language of the pages.
                wanted = f"{self._question} {json.dumps(dict(call.arguments), ensure_ascii=False)}"
                shown, is_cut = choose_passages(pages, room, wanted, self._today), True
            self._pages += f"\n{shown}"
            if self._today:
                shown = mark_dates(shown, self._today)
        self._room = max(0, self._room - len(shown))
        if is_cut:
            return shown + _CUT, True
        return shown, result.truncated

    def _mark(self, text: str) -> str:
        """Show where the words of others begin and end.

        They stay unchanged. If they contain the mark, another one is used, as for translations.
        """
        assert self._after_tools is not None  # Checked with the tools.
        lowered, mark = text.lower(), "result"
        number = 1
        while f"<{mark}>" in lowered or f"</{mark}>" in lowered:
            number += 1
            mark = f"result-{number}"
        return self._after_tools.result.format(mark=mark, text=text)

    def _describe_refusal(
        self, reason: ToolReason | None, problems: tuple[tuple[str, str], ...] = ()
    ) -> str:
        why = _NOT_EXECUTED.get(reason or "defect", "the tool cannot be used now")
        details = "".join(f" {name}: {rule}." for name, rule in problems)
        known = f" The tools are: {', '.join(self._tools)}." if reason == "unknown_tool" else ""
        return f"Not executed: {why}.{details}{known}"


def _describe_unknown() -> str:
    return "No answer arrived. It is not known whether the tool was executed."
