"""Model calls on the disk: what is stored, switches, limits and secrets. Words are synthetic."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hic_svnt_nexus.harness.context import RunId
from hic_svnt_nexus.harness.inspection import DeclaredSkill, InspectedCall, InspectedDecision
from hic_svnt_nexus.harness.records import ModelCallRecord
from hic_svnt_nexus.harness.skill import Argument, SkillCall
from hic_svnt_nexus.observability.diagnostics import (
    MAX_RECORD_BYTES,
    DiagnosticsPolicy,
    DiagnosticStore,
)
from hic_svnt_nexus.observability.secrets import REMOVED, SecretFilter
from hic_svnt_nexus.voice.content import TurnProgress
from hic_svnt_nexus.voice.models import VoiceTurnRecord

START = datetime(2026, 12, 31, 7, 30, tzinfo=UTC)
RUN = RunId("b" * 32)
KEY = "synthetic-key-0123"
BOTH = DiagnosticsPolicy(enabled=True, inference=True)
INFERENCE = DiagnosticsPolicy(inference=True)
BODY = '{"model": "small",  "messages":[{"role":"user","content":"¿Qué hora es?"}]}'
RECORD = ModelCallRecord(
    provider="local",
    model="small",
    outcome="completed",
    offset_seconds=0.1,
    seconds=0.5,
    first_text_seconds=0.2,
    delivery_seconds=0.0,
    delivery_before_first_text_seconds=0.0,
    text_deltas=1,
    history_turns=0,
    history_turns_sent=0,
    history_characters_sent=0,
    reported=None,
    report_verified=False,
    call_id="c1",
    purpose="routing",
)
CALL = InspectedCall(RUN, START, RECORD, BODY.encode(), ' {"intent":\n"datetime"}')
TURN = VoiceTurnRecord(
    turn_id="a" * 32, device_id="donkey", started_at=START, seconds=2.0, outcome="answered",
    run_id=RUN,
)  # fmt: skip


def unused() -> TurnProgress:
    raise AssertionError("only the live trace asks for this")


class Diagnostics:
    def __init__(self, folder: Path, policy: DiagnosticsPolicy, key: str = KEY) -> None:
        self.folder = folder
        self.now = START
        self.store = DiagnosticStore(
            policy, {}, folder=folder, secrets=SecretFilter([key]), now=lambda: self.now
        )

    def add_call(self, **changes: Any) -> None:
        run = self.store.begin_run()
        assert run is not None
        run.add_call(replace(CALL, **changes))

    @property
    def content(self) -> str:
        return "".join(f.read_text(encoding="utf-8") for f in self.folder.glob("*"))

    @property
    def kinds(self) -> set[str]:
        return {json.loads(line)["kind"] for line in self.content.splitlines()} - {"nexus"}


@asynccontextmanager
async def running(
    tmp_path: Path, policy: DiagnosticsPolicy, key: str = KEY
) -> AsyncGenerator[Diagnostics]:
    diagnostics = Diagnostics(tmp_path / "stored", policy, key)
    diagnostics.store.start()
    try:
        yield diagnostics
    finally:
        await diagnostics.store.stop()


async def test_body_and_answer_are_kept_character_for_character(tmp_path: Path) -> None:
    async with running(tmp_path, INFERENCE) as diagnostics:
        run = diagnostics.store.begin_run()
        assert run is not None
        later = replace(RECORD, call_id="c2", purpose="conversation", outcome="cancelled")
        run.add_call(InspectedCall(RUN, START + timedelta(seconds=1), later, None, "Unfinis"))
        run.add_call(CALL)
        chosen = SkillCall("datetime", {"query": "time"}, "es")
        query = Argument("query", "What to tell", {"time": "The time"})
        declared = DeclaredSkill("datetime", "Tells the time", (query,))
        run.add_decision(InspectedDecision(RUN, "c1", "selected", None, chosen, (declared,)))
        diagnostics.add_call(run_id=RunId("d" * 32))
        await diagnostics.store.settle()
        found = await diagnostics.store.find_run(RUN)
        assert found is not None
        first, second = found.calls  # In the order in which they began.
        assert (first.submitted, first.answer) == (BODY, CALL.answer)
        assert (first.purpose, first.secrets_removed, first.omitted) == ("routing", 0, {})
        assert first.measurements["seconds"] == 0.5
        assert (second.submitted, second.answer) == (None, "Unfinis")
        [decision] = found.decisions
        assert (decision.call_id, decision.skill) == ("c1", "datetime")
        assert (decision.arguments, decision.language) == ({"query": "time"}, "es")
        described = {"name": "query", "description": "What to tell"}
        described |= {"choices": {"time": "The time"}, "required": True, "between": None}
        assert decision.declared == (
            {"name": "datetime", "description": "Tells the time", "arguments": [described]},
        )
        assert found.turn is None
        assert await diagnostics.store.find_run("e" * 32) is None


async def test_each_collection_has_its_own_switch(tmp_path: Path) -> None:
    async with running(tmp_path, BOTH) as diagnostics:
        store = diagnostics.store
        turn, run = store.begin(unused), store.begin_run()
        assert turn is not None
        assert run is not None
        turn.finish(TURN)  # Still waits for the disk, and is not affected.
        store.configure(DiagnosticsPolicy(enabled=True))
        assert store.begin_run() is None
        run.add_call(CALL)  # Began while it was on, but is not written any more.
        await store.settle()
        assert diagnostics.kinds == {"turn"}

        store.configure(INFERENCE)
        assert store.begin(unused) is None
        run.add_call(CALL)  # Turning it on again does not bring back the old run.
        diagnostics.add_call()
        await store.settle()
        assert diagnostics.kinds == {"turn", "inference_call"}
        found = await store.find_run(RUN)
        assert found is not None
        assert found.turn is not None
        assert (len(found.calls), found.turn.record.turn_id) == (1, TURN.turn_id)


async def test_clearing_deletes_both_and_stops_what_is_going_on(tmp_path: Path) -> None:
    async with running(tmp_path, BOTH) as diagnostics:
        store = diagnostics.store
        turn, run = store.begin(unused), store.begin_run()
        assert turn is not None
        assert run is not None
        diagnostics.add_call()
        await store.clear()
        turn.finish(TURN)
        run.add_call(CALL)
        await store.settle()
        assert diagnostics.kinds == set()
        diagnostics.add_call()  # A new run is stored again.
        await store.settle()
        assert diagnostics.kinds == {"inference_call"}


async def test_expired_calls_are_not_shown(tmp_path: Path) -> None:
    async with running(tmp_path, INFERENCE) as diagnostics:
        diagnostics.add_call()
        await diagnostics.store.settle()
        diagnostics.now += timedelta(hours=24, minutes=1)
        assert await diagnostics.store.find_run(RUN) is None


async def test_what_is_too_large_is_left_out_and_not_cut(tmp_path: Path) -> None:
    async with running(tmp_path, INFERENCE) as diagnostics:
        diagnostics.add_call(submitted=b"x" * MAX_RECORD_BYTES)
        await diagnostics.store.settle()
        found = await diagnostics.store.find_run(RUN)
        assert found is not None
        [call] = found.calls
        assert (call.submitted, call.answer) == (None, CALL.answer)
        assert call.omitted == {"submitted": MAX_RECORD_BYTES}
        assert call.measurements["model"] == "small"


async def test_secrets_are_removed_and_counted(tmp_path: Path) -> None:
    async with running(tmp_path, INFERENCE) as diagnostics:
        run = diagnostics.store.begin_run()
        assert run is not None
        run.add_call(replace(CALL, submitted=f'{{"content":"{KEY}"}}'.encode(), answer=KEY))
        arguments = {"text": f"translate {KEY}"}
        chosen = SkillCall("translation", arguments, "en")
        run.add_decision(InspectedDecision(RUN, "c1", "selected", None, chosen))
        await diagnostics.store.settle()
        assert KEY not in diagnostics.content
        found = await diagnostics.store.find_run(RUN)
        assert found is not None
        assert found.calls[0].submitted == f'{{"content":"{REMOVED}"}}'
        assert found.calls[0].secrets_removed == 2
        assert found.decisions[0].arguments == {"text": f"translate {REMOVED}"}


async def test_a_decision_is_stored_whatever_a_key_looks_like(tmp_path: Path) -> None:
    async with running(tmp_path, INFERENCE, "n0123456789") as diagnostics:
        run = diagnostics.store.begin_run()
        assert run is not None
        arguments = {"text": "a\n0123456789"}
        run.add_decision(
            InspectedDecision(RUN, "c1", "selected", None, SkillCall("x", arguments, "en"))
        )
        await diagnostics.store.settle()
        found = await diagnostics.store.find_run(RUN)
        assert found is not None
        assert found.decisions[0].arguments == arguments
        assert diagnostics.store.status().lost == 0


async def test_only_the_stored_copy_is_changed(tmp_path: Path) -> None:
    body = json.dumps({"content": KEY}).encode()
    call = replace(CALL, submitted=body, answer=KEY)
    async with running(tmp_path, INFERENCE) as diagnostics:
        run = diagnostics.store.begin_run()
        assert run is not None
        run.add_call(call)
        await diagnostics.store.settle()
        assert KEY not in diagnostics.content
    assert (call.submitted, call.answer) == (body, KEY)


def test_nothing_shows_content_by_accident() -> None:
    chosen = SkillCall("datetime", {"query": "hora"}, "es")
    shown = repr(CALL) + repr(InspectedDecision(RUN, "c1", "selected", None, chosen))
    assert "hora" not in shown
    assert "intent" not in shown
