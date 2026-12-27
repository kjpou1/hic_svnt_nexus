"""Turns a reviewed capture into a test fixture.

Without ``--approve``, it only shows what would be stored, and a code for exactly
that body, metadata and expected result. With the code, it stores them.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from inference_capture import FORMAT, ROOT, encode_json
from inference_probe import is_complete_answer, show

FIXTURES = ROOT / "tests" / "fixtures" / "captures" / "ollama"
APPROVAL_FILE = "approved.sha256"
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class PromotionError(ValueError):
    """The capture cannot become a fixture."""


def read_candidate(capture: Path) -> dict[str, bytes]:
    """Return the files of the fixture that ``capture`` would become."""
    try:
        body = (capture / "body.ndjson").read_bytes()
        metadata = (capture / "capture.json").read_bytes()
        expected = _draft_expected(body, json.loads(metadata))
    except OSError:
        raise PromotionError("the capture cannot be read") from None
    except (KeyError, TypeError, AttributeError, ValueError) as err:
        if isinstance(err, PromotionError):
            raise
        raise PromotionError("the capture has an unexpected structure") from err
    return {"body.ndjson": body, "capture.json": metadata, "expected.json": encode_json(expected)}


def approval_code(files: dict[str, bytes]) -> str:
    """Identify the content of all ``files`` together."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(f"{name} {len(files[name])}\n".encode() + files[name])
    return digest.hexdigest()


def promote(files: dict[str, bytes], name: str, approval: str, fixtures: Path = FIXTURES) -> Path:
    """Store ``files`` as a new fixture, if ``approval`` is the code for them."""
    target = check_name(name, fixtures)
    if approval != approval_code(files):
        raise PromotionError("the approval is not for this content; review it again")
    fixtures.mkdir(parents=True, exist_ok=True)
    try:
        # Fails if anything has this name, so nothing is ever overwritten.
        target.mkdir()
    except FileExistsError:
        raise PromotionError("a fixture with this name exists") from None
    try:
        for file, content in files.items():
            (target / file).write_bytes(content)
        (target / APPROVAL_FILE).write_text(f"{approval}\n")
    except BaseException:
        shutil.rmtree(target)
        raise
    return target


def check_name(name: str, fixtures: Path = FIXTURES) -> Path:
    if len(name) > 64 or not _NAME.fullmatch(name):
        raise PromotionError("a name has lowercase letters, digits and single hyphens only")
    target = fixtures / name
    if target.exists() or target.is_symlink():
        raise PromotionError("a fixture with this name exists")
    return target


def _draft_expected(body: bytes, capture: dict[str, Any]) -> dict[str, Any]:
    """Derive the expected result from the bytes, deliberately without the adapter."""
    if capture["format"] != FORMAT or capture["service"]["adapter"] != "ollama_native":
        raise PromotionError("the format or adapter of the capture is not supported")
    if capture["body"]["state"] != "complete":
        raise PromotionError(f"the body is not complete: {capture['body']['state']}")
    if capture["body"]["sha256"] != hashlib.sha256(body).hexdigest() or sum(
        size for _, size in capture["body"]["pieces"]
    ) != len(body):
        raise PromotionError("the body is not the one that was captured")
    if "other_fields" in capture["request"]:
        raise PromotionError("the request has fields that were not recorded")
    records = [json.loads(line) for line in body.split(b"\n") if line.strip()]
    status, outcome = capture["response"]["status"], capture["outcome"]
    if status == 404 and len(records) == 1 and "not found" in records[0]["error"]:
        expected = {"error": "model_not_found", "answer_complete": False}
        if outcome != expected:
            raise PromotionError("the adapter reported another outcome")
        return expected
    if (
        status != 200
        or not records
        or any("error" in record for record in records)
        or [record["done"] for record in records] != [False] * (len(records) - 1) + [True]
    ):
        raise PromotionError("only finished answers and missing models can become fixtures")
    last = records[-1]
    pieces = [text for record in records if (text := record["message"].get("content"))]
    complete = is_complete_answer(last["done_reason"], pieces)
    if outcome != {
        "reason": last["done_reason"],
        "fragments": len(pieces),
        "answer_complete": complete,
    }:
        raise PromotionError("the adapter reported another outcome")
    return {
        "reason": last["done_reason"],
        "answer_complete": complete,
        "pieces": pieces,
        "usage": {
            "input_tokens": last.get("prompt_eval_count"),
            "output_tokens": last.get("eval_count"),
            "cached_input_tokens": last.get("prompt_eval_cached_count"),
        },
        "timings": {
            "total_seconds": _to_seconds(last.get("total_duration")),
            "load_seconds": _to_seconds(last.get("load_duration")),
            "prompt_seconds": _to_seconds(last.get("prompt_eval_duration")),
            "generation_seconds": _to_seconds(last.get("eval_duration")),
        },
    }


def _to_seconds(nanoseconds: int | None) -> float | None:
    return None if nanoseconds is None else nanoseconds / 1e9


def describe(files: dict[str, bytes]) -> str:
    """Everything that a reviewer must judge, except for the raw records."""
    capture, expected = json.loads(files["capture.json"]), json.loads(files["expected.json"])
    # Long, and already compared with the body.
    capture["body"]["pieces"] = f"{len(capture['body']['pieces'])} pieces"
    records = [json.loads(line) for line in files["body.ndjson"].split(b"\n") if line.strip()]
    messages = [record.get("message") or {} for record in records]
    thinking = "".join(message.get("thinking") or "" for message in messages)
    fields = {name for record in records for name in record}
    fields |= {f"message.{name}" for message in messages for name in message}
    parts = {
        "METADATA": json.dumps(capture, indent=2, ensure_ascii=False),
        "FIELDS IN THE BODY": ", ".join(sorted(fields)),
        "FIRST RECORD": files["body.ndjson"].split(b"\n")[0].decode(),
        "LAST RECORD": files["body.ndjson"].rstrip().split(b"\n")[-1].decode(),
        "THINKING": thinking or "(none)",
        "VISIBLE TEXT": "".join(expected.get("pieces", [])) or "(none)",
        "EXPECTED RESULT": json.dumps(expected, indent=2, ensure_ascii=False),
    }
    text = "\n\n".join(f"--- {title}\n{content}" for title, content in parts.items())
    if not expected["answer_complete"]:
        text += "\n\nThis is NOT a complete conversational answer."
    return show(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="promote_capture.py", description=__doc__)
    parser.add_argument("capture", type=Path, help="directory of the capture")
    parser.add_argument("name", help="name of the new fixture")
    parser.add_argument("--approve", metavar="CODE", help="the code shown by the review")
    args = parser.parse_args(argv)
    try:
        check_name(args.name)
        files = read_candidate(args.capture)
        if args.approve is None:
            print(describe(files))
            print(f"\nAll records: {args.capture / 'body.ndjson'}")
            print(f"Nothing was stored. To approve all of this: --approve {approval_code(files)}")
        else:
            print(f"stored {promote(files, args.name, args.approve)}")
    except PromotionError as err:
        parser.error(str(err))
    return 0


if __name__ == "__main__":
    sys.exit(main())
