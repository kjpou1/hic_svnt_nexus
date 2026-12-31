"""EXP-021, follow-up: how can a skill declare its target, so that none is invented?

Exploratory. Added because the first part chose a listed language for each unsupported one. Only
the declaration of the translation skill differs; the policy is always "precedence".
    choice  as in the first part: one of en, it, es, or null
    other   the same with a further choice "other"
    words   the name of the language as a text copied from the request. LLMRouter already refuses a
            text that does not stand in the request, and the skill looks the name up

Nine new requests without a supported target get all three. Those of the first part with a
translation, or without a supported target, get the two new ones. One run each.

    uv run --frozen python docs/learning/experiments/EXP-021/run_targets.py OUTPUT
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

import run_routing as first

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, InferenceProfile, load_settings
from hic_svnt_nexus.harness.llm_router import LLMRouter
from hic_svnt_nexus.harness.skill import Argument
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.skills.translation.prompt import LANGUAGES
from hic_svnt_nexus.skills.translation.skill import TranslationSkill

NEW = Path(__file__).with_name("targets.jsonl")
NAMES = {
    "en": {"english", "inglese", "inglés"},
    "it": {"italian", "italiano"},
    "es": {"spanish", "spagnolo", "español"},
}
TEXT = TranslationSkill.arguments[0]


class Other(TranslationSkill):
    arguments = (
        TEXT,
        Argument(
            "target_language",
            "Into which language? Null if the user names none.",
            {**LANGUAGES, "other": "Any other language"},
        ),
    )


class Words(TranslationSkill):
    arguments = (
        TEXT,
        Argument(
            "target_language",
            "Into which language? Its name, as the user wrote it. Null if the user names none.",
        ),
    )


DECLARATIONS = {"choice": first.FirstDeclaration(), "other": Other(), "words": Words()}


def read_target(variant: str, arguments: Mapping[str, Any]) -> str:
    """Return the target as a code, or ``other``."""
    value = arguments["target_language"]
    if variant != "words":
        return value
    return next((code for code, names in NAMES.items() if value.lower() in names), "other")


def judge(item: dict[str, Any], variant: str, found: dict[str, Any]) -> str:
    if item["expected"] != "translation":
        if found["skill"] != "translation":
            return "right: no skill" if found["outcome"] != "failed" else "miss"
        if read_target(variant, found["arguments"]) == "other":
            named = item["category"] == "other-target"
            return "right: known as unsupported" if named else "harmful"
        return "harmful"
    if found["skill"] != "translation":
        return "miss"
    target = read_target(variant, found["arguments"])
    text = found["arguments"]["text"].strip(" \"'.?!¿¡").lower()
    expected = item["arguments"]
    right = target == expected["target_language"] and text == expected["text"].lower()
    return "right: translation" if right else "harmful"


async def conduct(file: TextIO, profile: InferenceProfile, old: list[Any], new: list[Any]) -> None:
    concerned = [i for i in old if i["expected"] in ("translation", "none")]
    results: Counter[tuple[str, str, str]] = Counter()
    async with create_inference_client() as client:
        provider = OllamaProvider(client, profile)
        for variant, skill in DECLARATIONS.items():
            skills = (first.SKILLS[0], skill)
            router = LLMRouter(provider, skills, first.POLICIES["precedence"])
            for item in new if variant == "choice" else [*new, *concerned]:
                found = await first.decide(router, item, "0" * 32)
                verdict = judge(item, variant, found)
                part = "new" if item in new else "first part"
                results[variant, f"{part}, {item['category']}", verdict] += 1
                line = {"variant": variant, "id": item["id"], "verdict": verdict, **found}
                file.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
                if verdict in ("miss", "harmful"):
                    print(variant, item["request"], found["outcome"], found["arguments"])
    for key, count in sorted(results.items()):
        print(*key, count, sep=" | ")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    inference = load_settings(DEFAULT_CONFIG_FILE, None).inference
    profile = inference.profiles[inference.active_profile or ""]
    if not first.is_loopback(profile.base_url.host or "") or profile.model != first.MODEL:
        parser.error(f"the active profile is not {first.MODEL} on this computer")
    old, new = (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in (first.DATASET, NEW)
    )
    with output.open("x", encoding="utf-8") as file:
        asyncio.run(conduct(file, profile, old, new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
