"""EXP-021: which generic labels let a new skill take its requests?

    uv run --frozen python docs/learning/experiments/EXP-021/run_routing.py OUTPUT

Uses the real LLMRouter with the real skills, the real adapter and the active local profile. Only
the policy differs:
    current     as in Nexus: the labels without a skill name examples, one of them "translating"
    plain       the same without the examples
    precedence  as "plain", and the instruction says that these labels are the last choice

No text of a policy names a skill. Fixed before the run, together with the dataset:
- A decision is RIGHT if label and arguments are the expected ones. In a text, only quotation
  marks, case and punctuation at its ends may differ.
- For "none" (no target, or an unsupported one), every decision without a skill is right.
- HARMFUL is a skill that was not expected, or one with a wrong argument. Everything else that is
  not right is a miss: the conversation or a refusal answers.
- Preferred is the policy with the fewest harmful decisions, then the most right ones. "precedence"
  is preferred if it is no worse, because Kenneth wants registered capabilities to go first.
"""

import argparse
import asyncio
import hashlib
import json
import random
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, TextIO
from zoneinfo import ZoneInfo

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    InferenceProfile,
    is_loopback,
    load_settings,
)
from hic_svnt_nexus.core.prompts import ROUTING
from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
)
from hic_svnt_nexus.harness.inspection import InspectedCall, InspectedDecision
from hic_svnt_nexus.harness.llm_router import LLMRouter
from hic_svnt_nexus.harness.routing_prompt import NoSkill, RoutingPolicy, RoutingPrompt
from hic_svnt_nexus.harness.skill import Argument, SkillCall
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.translation.prompt import LANGUAGES
from hic_svnt_nexus.skills.translation.skill import TranslationSkill

DATASET = Path("evals/datasets/routing-translation-v1.jsonl")
MODEL = "qwen3.5:9b"
RUNS = 2
ORDER_SEED = 21


class FirstDeclaration(TranslationSkill):
    """The skill as it was in this part. Its declaration changed because of the result."""

    arguments = (
        TranslationSkill.arguments[0],
        Argument(
            "target_language",
            "Into which language? Null if the user names none, or one that is not listed.",
            LANGUAGES,
        ),
    )


SKILLS = (DateTimeSkill(ZoneInfo("Europe/Rome")), FirstDeclaration())


# As in Nexus when this part ran. Afterwards, "plain" replaced it.
CURRENT = replace(
    ROUTING,
    no_skill={
        **ROUTING.no_skill,
        "general_question": NoSkill(
            "no_match",
            "Anything else that a conversation can answer in words, such as questions about facts, "
            "explanations, writing, translating or advice",
        ),
        "unsupported_action": NoSkill(
            "unsupported",
            "Something that must happen outside this conversation and that no other label can do, "
            "such as buying, booking, playing music, sending messages or switching something on",
        ),
    },
)


def without_examples(policy: RoutingPolicy) -> RoutingPolicy:
    general, unsupported = (
        policy.no_skill[name] for name in ("general_question", "unsupported_action")
    )
    changed = {
        "general_question": replace(
            general, description="Anything else that a conversation can answer in words"
        ),
        "unsupported_action": replace(
            unsupported,
            description="Something that must happen outside this conversation and that no other "
            "label can do",
        ),
    }
    return replace(policy, no_skill={**policy.no_skill, **changed})


def with_precedence(policy: RoutingPolicy) -> RoutingPolicy:
    last = ", ".join(policy.no_skill)
    rule = f" The labels {last} are only for requests that none of the labels before them covers."
    return replace(policy, instruction=policy.instruction + rule)


PLAIN = without_examples(CURRENT)
POLICIES = {"current": CURRENT, "plain": PLAIN, "precedence": with_precedence(PLAIN)}


class Collector:
    def __init__(self) -> None:
        self.call: InspectedCall | None = None

    def add_call(self, call: InspectedCall) -> None:
        self.call = call

    def add_decision(self, decision: InspectedDecision) -> None:
        pass


async def decide(router: LLMRouter, item: dict[str, Any], run_id: str) -> dict[str, Any]:
    collector = Collector()
    context = RunContext(
        RunId(run_id),
        ConversationId("experiment"),
        ClientId("experiment"),
        LOCAL_USER,
        item["request"],
        (),
        inspector=collector,
    )
    decision = await router.route(context)
    call = collector.call
    result = decision.result
    chosen = result if isinstance(result, SkillCall) else None
    return {
        "outcome": decision.outcome,
        "reason": decision.reason,
        "skill": chosen and chosen.skill,
        "arguments": dict(chosen.arguments) if chosen else None,
        "language": chosen and chosen.language,
        "raw": call and call.answer,
        "record": call and asdict(call.record),
    }


def describe_evidence(profile: InferenceProfile) -> dict[str, Any]:
    command = ["git", "rev-parse", "HEAD"]
    commit = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    prompts = {name: RoutingPrompt.build(SKILLS, policy) for name, policy in POLICIES.items()}
    return {
        "kind": "evidence",
        "commit": commit.strip(),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
        "model": profile.model,
        "options": profile.ollama_options,
        "order_seed": ORDER_SEED,
        "prompts": {
            name: {"fingerprint": prompt.identity.fingerprint, "system": prompt.system}
            for name, prompt in prompts.items()
        },
    }


async def conduct(
    file: TextIO, profile: InferenceProfile, items: list[dict[str, Any]], evidence: dict[str, Any]
) -> None:
    plan = [(run, name, item) for run in range(RUNS) for name in POLICIES for item in items]
    random.Random(ORDER_SEED).shuffle(plan)
    async with create_inference_client() as client:
        provider = OllamaProvider(client, profile)
        # Loading the model must not run into the limit of one decision.
        routers = {
            name: LLMRouter(provider, SKILLS, replace(policy, timeout=60))
            for name, policy in POLICIES.items()
        }
        file.write(json.dumps(evidence, ensure_ascii=False, default=str) + "\n")
        for number, (run, name, item) in enumerate(plan):
            found = await decide(routers[name], item, f"{number:032x}")
            line = {"kind": "decision", "policy": name, "run": run, "id": item["id"], **found}
            file.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            file.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    inference = load_settings(DEFAULT_CONFIG_FILE, None).inference
    profile = inference.profiles[inference.active_profile or ""]
    if not is_loopback(profile.base_url.host or "") or profile.model != MODEL:
        parser.error(f"the active profile is not {MODEL} on this computer")
    items = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    with output.open("x", encoding="utf-8") as file:
        asyncio.run(conduct(file, profile, items, describe_evidence(profile)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
