"""The complete prompt of the router, as the model gets it. Whether it works is an evaluation.

A failure here is a question, and not necessarily a defect: was the prompt meant to change? Then
nothing that was measured with the earlier one applies any more.
"""

import json
from typing import Any, cast

from hic_svnt_nexus.core.prompts import ROUTING
from hic_svnt_nexus.harness.prompts import fingerprint
from hic_svnt_nexus.harness.routing_prompt import RoutingPrompt
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill

DATETIME = DateTimeSkill(cast(Any, None))
SYSTEM = """\
You route requests sent to a personal assistant. Choose the one label that fits the user's \
request and fill in its arguments. Copy text arguments exactly as the user wrote them. Use null \
for an argument the user did not give. Do not answer the request.

language: In which language is the request itself written? Not a language that it only mentions. \
One of: en (English), it (Italian), es (Spanish).

Labels:
- datetime: Tells the current local time, today's date or today's day of the week. Not for other \
places, other days, opening hours or calculations with dates.
  - query: What is asked for? One of: time (The current time of day), date (Today's date), \
weekday (Today's day of the week).
- general_question: Anything else that a conversation can answer in words, such as questions \
about facts, explanations, writing, translating or advice
- unsupported_action: Something that must happen outside this conversation and that no other \
label can do, such as buying, booking, playing music, sending messages or switching something on
- ambiguous: Several labels, or several values of an argument, fit equally well, and the request \
does not say which one is meant
- uncertain: Another label may be meant, but the request is too unclear or incomplete to tell"""


def branch(label: str, arguments: dict[str, object]) -> dict[str, object]:
    def closed(properties: dict[str, object]) -> dict[str, object]:
        return {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }

    return closed(
        {
            "intent": {"type": "string", "enum": [label]},
            "language": {"enum": ["en", "it", "es", None]},
            "arguments": closed(arguments),
        }
    )


def test_prompt_and_schema_are_the_ones_that_were_tried_live() -> None:
    prompt = RoutingPrompt.build([DATETIME], ROUTING)
    assert prompt.system == SYSTEM
    schema = {
        "anyOf": [
            branch("datetime", {"query": {"enum": ["time", "date", "weekday", None]}}),
            *(
                branch(label, {})
                for label in ("general_question", "unsupported_action", "ambiguous", "uncertain")
            ),
        ]
    }
    # As text, because the order counts too.
    assert json.dumps(prompt.schema) == json.dumps(schema)
    assert (prompt.identity.name, prompt.identity.fingerprint) == ("routing", "fdcecbd6bf0b")


def test_fingerprint_covers_prompt_and_schema() -> None:
    prompt = RoutingPrompt.build([DATETIME], ROUTING)
    assert prompt.identity.fingerprint == fingerprint(prompt.system, json.dumps(prompt.schema))
