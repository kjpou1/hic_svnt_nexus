"""EXP-021, last part: the real TranslationSkill with both generic policies, all 54 requests.

uv run --frozen python docs/learning/experiments/EXP-021/run_final.py OUTPUT
"""

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any, TextIO

import run_routing as first
from run_targets import NEW

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, InferenceProfile, load_settings
from hic_svnt_nexus.harness.llm_router import LLMRouter
from hic_svnt_nexus.harness.routing_prompt import RoutingPrompt
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.skills.translation.skill import TranslationSkill, find_language

LABELS = {"no_match": "general_question", "unsupported": "unsupported_action"}
ENDS = " \"'.,;:!?¡¿"


def is_right(item: dict[str, Any], found: dict[str, Any]) -> bool:
    given = found["arguments"]
    if item["expected"] == "none":
        # Either no skill, or one that knows that it cannot do it, if a language was named.
        known = item["category"] == "other-target" and found["skill"] == "translation"
        return found["outcome"] != "failed" and (
            found["skill"] is None or (known and find_language(given["target_language"]) is None)
        )
    if found["skill"] is None:
        return LABELS.get(found["outcome"]) == item["expected"]
    if found["skill"] != item["expected"]:
        return False
    if found["skill"] != "translation":
        return given == item["arguments"]
    return (
        find_language(given["target_language"]) == item["arguments"]["target_language"]
        and given["text"].strip(ENDS).lower() == item["arguments"]["text"].strip(ENDS).lower()
    )


async def conduct(file: TextIO, profile: InferenceProfile, items: list[dict[str, Any]]) -> None:
    skills = (first.SKILLS[0], TranslationSkill())
    async with create_inference_client() as client:
        provider = OllamaProvider(client, profile)
        for name in ("plain", "precedence"):
            policy = first.POLICIES[name]
            router = LLMRouter(provider, skills, policy)
            right: dict[str, Counter[bool]] = defaultdict(Counter)
            language: Counter[bool] = Counter()
            seconds: list[float] = []
            print(f"\n{name}: {RoutingPrompt.build(skills, policy).identity.fingerprint}")
            for item in items:
                found = await first.decide(router, item, "0" * 32)
                verdict = is_right(item, found)
                same = json.loads(found["raw"])["language"] == item["language"]
                right[item["category"]][verdict] += 1
                language[same] += 1
                seconds.append(found["record"]["seconds"])
                line = {"policy": name, "id": item["id"], "right": verdict, **found}
                file.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
                if not verdict:
                    print("  WRONG", item["request"], found["outcome"], found["raw"])
                if not same:
                    print("  request language wrong:", item["request"])
            for category, counts in right.items():
                print(f"  {category:16}{counts[True]:3} of {counts.total()}")
            print(f"  request language {language[True]} of {language.total()}")
            print(f"  {median(seconds):.2f} s median, {max(seconds):.2f} s longest")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    inference = load_settings(DEFAULT_CONFIG_FILE, None).inference
    profile = inference.profiles[inference.active_profile or ""]
    if not first.is_loopback(profile.base_url.host or "") or profile.model != first.MODEL:
        parser.error(f"the active profile is not {first.MODEL} on this computer")
    items = [
        json.loads(line)
        for path in (first.DATASET, NEW)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    with output.open("x", encoding="utf-8") as file:
        asyncio.run(conduct(file, profile, items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
