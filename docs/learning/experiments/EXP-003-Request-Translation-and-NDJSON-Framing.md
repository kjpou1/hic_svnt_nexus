# EXP-003 — Request Translation and NDJSON Framing

**Date:** 2026-12-27  
**Project:** Hic Svnt Nexus  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2B.1 — Adapter foundations  
**Status:** Observed before/after experiments; checkpoint acceptance remains a separate decision.  
**Original baseline:** review commit `4fc43920efdf0089a412dae78e0b99891b5972da`  
**Corrected baseline:** working-tree review corrections based on that commit, not yet committed at the time Kenneth reran EXP-003. Record the correction commit when published; do not imply that the corrected run was already committed.  
**Operator:** Kenneth Pouncey. Independent original-parser review: ChatGPT. Corrections and regression tests: Claude Code.

## 1. Objective

Exercise our actual request translation and NDJSON parser before constructing an HTTP inference adapter. Verify that argument omission, exact text, transport fragmentation, framing boundaries, errors and memory limits behave as intended. A source review found two defects: an oversized temporary slice made before a size check and ambiguous duplicate JSON keys silently accepted. Run the same script before and after the fixes to demonstrate their effect.

This experiment is a continuation of Teachable Moment 05 (03.2B.1), not a live model evaluation. EXP-002 measured actual Ollama concurrency; EXP-003 deliberately does not contact Ollama.

## 2. Component coverage and architectural position

The diagram shows the eventual inference pipeline. The payload translator and parser were exercised **separately**; the script never executed the entire pipeline.

```text
InferenceRequest / GenerationOptions   <-- Existing neutral types, exercised
                  |
OllamaOptions -------------------------> _build_payload()   <-- TESTED: 003A
                                               |
                                         HTTP request      <-- Not implemented yet
                                               |
                                         Ollama            <-- Not contacted
                                               |
                                         HTTP response     <-- Not exercised
                                               |
Synthetic byte chunks -----------------> read_ndjson()     <-- TESTED: 003B–F
                                               |
                                         InferenceEvent   <-- Next checkpoint: 03.2B.2
                                         normalization
                                               |
                                         AgentEngine       <-- Outside experiment scope
```

| Component | Source file (relative to `src/hic_svnt_nexus/`) | Experiment | Actual coverage |
| --- | --- | --- | --- |
| `InferenceRequest`, `Message`, `GenerationOptions` | `harness/inference.py` | 003A | Construction of two representative neutral requests |
| `OllamaOptions` | `core/config.py` | 003A | Explicit and omitted option construction; not exhaustive configuration validation |
| `_build_payload()` | `inference/llm/ollama.py` | 003A | Native field mapping, omission and zero/false preservation |
| `read_ndjson()` | `inference/protocols/ndjson.py` | 003B–F | Framing, byte boundaries, EOF, invalid input and allocation behavior |
| `NdjsonError` | `inference/protocols/ndjson.py` | 003C–F | Observed rejection and fixed messages |
| HTTP request and HTTP response | Future Ollama adapter | None | Not implemented/exercised in this checkpoint |
| Ollama inference service | External local service | None | No network request |
| Neutral event normalization | Future 03.2B.2 implementation | None | Not implemented in this stage |
| Runtime, AgentEngine, FastAPI, devices | Other application layers | None | Not involved |

This table is component-level experimental coverage, not measured line coverage or branch coverage. Standard regression tests cover additional configuration details.

## 3. Reproduction

Run from the Nexus inference worktree with its existing environment. Use the same script on the original baseline and on the corrections. No model needs to be loaded. There is no HTTP client, subprocess, socket or API call. The name `qwen3.5:4b` is just a string in a dictionary.

The following is the Python body supplied to Kenneth for both runs. It is an interactive teaching script, not a normative test suite. It prints results instead of asserting them so we can inspect unexpected behavior.

```bash
uv run python - <<'PY'
# Paste the Python body below.
PY
```

```python
import asyncio
import json
import tracemalloc

from hic_svnt_nexus.core.config import OllamaOptions
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceRequest,
    Message,
)
from hic_svnt_nexus.inference.llm.ollama import (
    _build_payload,
)
from hic_svnt_nexus.inference.protocols.ndjson import (
    NdjsonError,
    read_ndjson,
)


def heading(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


async def chunks(data, size):
    for start in range(0, len(data), size):
        yield data[start : start + size]


async def parse(data, size=7, limit=1024):
    try:
        async for record in read_ndjson(
            chunks(data, size),
            max_record_bytes=limit,
        ):
            print("RECORD:", repr(record))

        print("END OF INPUT")

    except NdjsonError as error:
        print("REJECTED:", error)


async def main():

    heading("EXP-003A: Request translation")

    messages = (
        Message("system", "Respond in Italian."),
        Message("user", "Why is the sky blue?"),
    )

    request = InferenceRequest(
        messages,
        GenerationOptions(
            max_output_tokens=128,
            temperature=0,
            seed=0,
        ),
    )

    print(
        json.dumps(
            _build_payload(
                "qwen3.5:4b",
                request,
                OllamaOptions(
                    think=False,
                    num_ctx=4096,
                ),
            ),
            indent=2,
            ensure_ascii=False,
        )
    )

    print("\nUnspecified optional settings:")

    request = InferenceRequest(
        messages,
        GenerationOptions(max_output_tokens=128),
    )

    print(
        json.dumps(
            _build_payload(
                "qwen3.5:4b",
                request,
                OllamaOptions(),
            ),
            indent=2,
        )
    )

    heading("EXP-003B: One-byte fragmentation")

    data = ('{"text":"Caffè 😀"}\n{"text":"a\u2028b"}\n{"done":true}\n').encode("utf-8")

    print("Total bytes:", len(data))
    print("Python splitlines:", len(data.decode().splitlines()))

    await parse(data, size=1)

    heading("EXP-003C: Incomplete records versus incomplete streams")

    print("Stream ends between records:")
    await parse(b'{"text":"Hello"}\n')

    print("\nStream ends inside a record:")
    await parse(b'{"text":"Hello"}\n{"done":')

    print("\nComplete object without final newline:")
    await parse(b'{"done":true}')

    heading("EXP-003D: Malformed records")

    for label, data in [
        ("Invalid JSON", b'{"value":}\n'),
        ("Invalid UTF-8", b'{"text":"\xff"}\n'),
        ("Non-JSON numeric constant", b'{"value":NaN}\n'),
        ("Duplicate keys", b'{"done":false,"done":true}\n'),
        ("Escaped surrogate", b'{"text":"\\ud83d"}\n'),
    ]:
        print("\nCASE:", label)
        await parse(data)

    heading("EXP-003E: Record-size protection")

    await parse(
        b'{"text":"' + b"x" * 100 + b'"}\n',
        size=1,
        limit=64,
    )

    heading("EXP-003F: Temporary allocation before rejection")

    incoming = b'{"ok":true}\n' + b"x" * (8 * 1024 * 1024) + b"\n"

    async def source():
        yield incoming

    parser = read_ndjson(
        source(),
        max_record_bytes=64,
    )

    print("First record:", await anext(parser))

    tracemalloc.start()

    try:
        await anext(parser)
    except NdjsonError as error:
        print("REJECTED:", error)
    finally:
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        await parser.aclose()

    print(f"Peak additional allocation: {peak:,} bytes")


asyncio.run(main())
```

## 4. Original observed output

Kenneth supplied the following terminal output from the first run. Shell prompt and leading command echo omitted; output otherwise transcribed as supplied.

```text
======================================================================
EXP-003A: Request translation
======================================================================
{
  "model": "qwen3.5:4b",
  "messages": [
    {
      "role": "system",
      "content": "Respond in Italian."
    },
    {
      "role": "user",
      "content": "Why is the sky blue?"
    }
  ],
  "stream": true,
  "options": {
    "num_predict": 128,
    "temperature": 0,
    "seed": 0,
    "num_ctx": 4096
  },
  "think": false
}

Unspecified optional settings:
{
  "model": "qwen3.5:4b",
  "messages": [
    {
      "role": "system",
      "content": "Respond in Italian."
    },
    {
      "role": "user",
      "content": "Why is the sky blue?"
    }
  ],
  "stream": true,
  "options": {
    "num_predict": 128
  }
}

======================================================================
EXP-003B: One-byte fragmentation
======================================================================
Total bytes: 54
Python splitlines: 4
RECORD: {'text': 'Caffè 😀'}
RECORD: {'text': 'a\u2028b'}
RECORD: {'done': True}
END OF INPUT

======================================================================
EXP-003C: Incomplete records versus incomplete streams
======================================================================
Stream ends between records:
RECORD: {'text': 'Hello'}
END OF INPUT

Stream ends inside a record:
RECORD: {'text': 'Hello'}
REJECTED: the stream ended inside a record

Complete object without final newline:
RECORD: {'done': True}
END OF INPUT

======================================================================
EXP-003D: Malformed records
======================================================================

CASE: Invalid JSON
REJECTED: a record is not a JSON object in UTF-8

CASE: Invalid UTF-8
REJECTED: a record is not a JSON object in UTF-8

CASE: Non-JSON numeric constant
REJECTED: a record is not a JSON object in UTF-8

CASE: Duplicate keys
RECORD: {'done': True}
END OF INPUT

CASE: Escaped surrogate
RECORD: {'text': '\ud83d'}
END OF INPUT

======================================================================
EXP-003E: Record-size protection
======================================================================
REJECTED: a record is too long

======================================================================
EXP-003F: Temporary allocation before rejection
======================================================================
First record: {'ok': True}
REJECTED: a record is too long
Peak additional allocation: 8,390,077 bytes
```

## 5. Corrected observed output

Kenneth reran the same script after Claude implemented the two corrections. Output transcribed as supplied; shell prompt and command echo omitted.

```text
======================================================================
EXP-003A: Request translation
======================================================================
{
  "model": "qwen3.5:4b",
  "messages": [
    {
      "role": "system",
      "content": "Respond in Italian."
    },
    {
      "role": "user",
      "content": "Why is the sky blue?"
    }
  ],
  "stream": true,
  "options": {
    "num_predict": 128,
    "temperature": 0,
    "seed": 0,
    "num_ctx": 4096
  },
  "think": false
}

Unspecified optional settings:
{
  "model": "qwen3.5:4b",
  "messages": [
    {
      "role": "system",
      "content": "Respond in Italian."
    },
    {
      "role": "user",
      "content": "Why is the sky blue?"
    }
  ],
  "stream": true,
  "options": {
    "num_predict": 128
  }
}

======================================================================
EXP-003B: One-byte fragmentation
======================================================================
Total bytes: 54
Python splitlines: 4
RECORD: {'text': 'Caffè 😀'}
RECORD: {'text': 'a\u2028b'}
RECORD: {'done': True}
END OF INPUT

======================================================================
EXP-003C: Incomplete records versus incomplete streams
======================================================================
Stream ends between records:
RECORD: {'text': 'Hello'}
END OF INPUT

Stream ends inside a record:
RECORD: {'text': 'Hello'}
REJECTED: the stream ended inside a record

Complete object without final newline:
RECORD: {'done': True}
END OF INPUT

======================================================================
EXP-003D: Malformed records
======================================================================

CASE: Invalid JSON
REJECTED: a record is not a JSON object in UTF-8

CASE: Invalid UTF-8
REJECTED: a record is not a JSON object in UTF-8

CASE: Non-JSON numeric constant
REJECTED: a record is not a JSON object in UTF-8

CASE: Duplicate keys
REJECTED: a record repeats a key

CASE: Escaped surrogate
RECORD: {'text': '\ud83d'}
END OF INPUT

======================================================================
EXP-003E: Record-size protection
======================================================================
REJECTED: a record is too long

======================================================================
EXP-003F: Temporary allocation before rejection
======================================================================
First record: {'ok': True}
REJECTED: a record is too long
Peak additional allocation: 1,468 bytes
```

## 6. Expected versus observed

| Experiment | What it tests | Before | After | Interpretation |
| --- | --- | --- | --- | --- |
| 003A | Translate neutral message and options data | Correct payload; 0 and false retained; unspecified options omitted | Identical | No regression in payload construction |
| 003B | Split UTF-8 bytes and only use LF framing | Three records reconstructed, despite splitting every byte; splitlines() would yield four pieces | Identical | Framing independent of chunk size; Unicode separator preserved |
| 003C | Distinguish framing from application completion | A complete object accepted without LF; cutoff inside object rejected; cutoff between objects ends normally | Identical | Parser cannot decide if native inference is complete |
| 003D | Malformed JSON, invalid UTF-8 and NaN literal | Rejected | Rejected | Existing validation preserved |
| 003D | Repeated key | Last value silently kept | Rejected: a record repeats a key | Corrected ambiguity policy |
| 003D | Lone escaped UTF-16 surrogate | Accepted | Accepted | Visible-text validation deferred to 03.2B.2 |
| 003E | Record too long across multiple chunks | Rejected | Rejected | Retained-record limit already worked |
| 003F | Temporary allocation for an oversized segment | Rejected, but peak additional allocation 8,390,077 bytes | Rejected, peak additional allocation 1,468 bytes | Corrected ordering: check before copying |

### 6.1 Why a false or zero setting must survive serialization

The first payload contains `temperature: 0`, `seed: 0`, `think: false`, and `num_ctx: 4096`. The second contains none of those fields. It still includes the required output limit. The two payloads have identical messages and model identity.

A truthiness check such as `if value:` would lose valid zero and false settings. `is not None` preserves explicit choices. This is ordinary deterministic request mapping, separate from model behavior.

### 6.2 Why framing and completion are separate

The synthetic records in 003B contain a Unicode line separator and multi-byte characters. The byte stream is 54 bytes. Reading one byte at a time still reconstructs the same three records. Python's more general `str.splitlines()` yields four because U+2028 counts as a line separator there, but not in NDJSON framing.

003C shows why EOF alone is insufficient. A response ending between syntactically valid records has no framing error. The future Ollama adapter must independently require a supported terminal record and validate the full response.

The intentional compatibility policy accepts a complete final object without a trailing LF, although NDJSON normally specifies a newline delimiter. This does not imply a successful generation. An incomplete final object is refused.

### 6.3 Duplicate keys

The original Python JSON decoder resolved `{"done":false,"done":true}` to the last value. That can conceal ambiguous protocol data. The corrected parser rejects repeated keys, including duplicates at nested levels, identical duplicate values and differently encoded keys that decode to the same string (as reported by Claude's regression tests). The error contains a fixed message instead of the key or record.

This is a chosen stricter policy for Nexus; it is not evidence that Ollama has ever sent such a record.

### 6.4 Escaped surrogates

A JSON string containing the escape `\ud83d` is accepted by the current parser, unlike invalid raw UTF-8 bytes. The resulting isolated surrogate cannot be encoded as ordinary UTF-8. A valid escaped pair represents a normal Unicode character.

The agreed 03.2B.2 requirement is to validate visible text before emitting a `TextDelta` and reject invalid text rather than silently dropping, replacing, or combining halves across records. The generic parser's treatment is deliberately unchanged here. No actual Ollama response with an isolated surrogate was observed.

## 7. Memory defect and correction

Original source review found this shape:

```python
_extend(line, chunk[start:end], max_record_bytes)
```

The `chunk[start:end]` argument is evaluated first. The helper subsequently detects the record is too large, but allocating a large slice before the check defeats the intended allocation bound.

The corrected implementation, according to Claude's report, passes positions to the helper and checks the length before slicing. Exact corrected source will be verified after the correction commit is available.

The script allocates an existing 8 MiB oversized segment following a small valid record, consumes the first record, then starts tracemalloc before requesting the next record. Thus it measures peak extra traced Python allocations during the second read, not total process RSS, original input memory, or network buffers.

| Measurement | Before (bytes) | After (bytes) | Source |
| --- | ---: | ---: | --- |
| EXP-003F, Kenneth, same script | 8,390,077 | 1,468 | Observed terminal output |
| Independent baseline probe, ChatGPT | 8,389,613 | Not run against corrections | Pinned original parser in isolated Python 3.13 environment |
| Claude probe: oversized record ending with LF | 8,396,221 | 10,856 | Separate probe, reported by Claude |
| Claude probe: oversized record after valid one | 8,396,764 | 11,522 | Separate probe, reported by Claude |

The same-script measurement directly comparing Kenneth's two runs reduced peak additional traced allocation by 8,388,609 bytes (approximately 99.9825%, or about 5,715-fold smaller). Exact values depend on the probe and interpreter; the important finding is removal of an additional allocation proportional to the oversized segment.

The before/after probes from different reviewers should not be mixed into one percentage. The old parser does not always allocate a copy: Python can return the original bytes object for a full slice. Claude reported that two of six memory regression cases already passed on old code. They remain useful coverage for different input shapes.

The fix does not bound the memory of an arbitrarily large **incoming** chunk already allocated by the transport, nor all memory used by decoded JSON objects. The production adapter will need an appropriate transport read size, bounded record limit and other reliability controls.

## 8. Regression tests and software validation

The baseline review commit contains the original unit tests for configuration, request mapping, NDJSON parsing, and import boundaries. Claude reported the following after adding the two corrections:

| Validation | Original review checkpoint | Corrected working tree |
| --- | --- | --- |
| Ruff lint | Passed | Passed |
| Ruff formatting | 117 files passed after EXP-002 formatting | 117 files passed |
| Pyright | 0 errors, 0 warnings | 0 errors, 0 warnings |
| pytest | 507 passed | 525 passed |
| Warning | Known audioop deprecation | Same known warning |
| Corrected parser tests run against original parser | — | 15 failed, 54 passed |
| Browser, devices, model service | Not run | Not run |

Reported regression coverage includes pre-slice length checks across different segment shapes, duplicate keys at multiple depths and encoded forms, and fixed diagnostic text. The counts come from Claude's implementation report rather than an independent full test run.

ChatGPT independently inspected the original pinned source and ran four fragmentation and four invalid-input cases, reproduced the temporary allocation issue, confirmed duplicate-key last-value behavior, and confirmed the isolated surrogate issue. It did not independently rerun the dependency-backed configuration tests or the full test suite. The corrected source still requires pinned-commit review. Kenneth's corrected run establishes the before/after behavior shown above.

## 9. Engineering lessons

- The HTTP request mapper and NDJSON framing layer can be understood, tested and improved without a running model.
- Native service messages and typed inference events are different layers. The parser knows nothing about Ollama or completion reasons.
- Check size before allocating, not merely before retaining.
- A parser may accept ambiguous data by default; explicitly choose how the application handles it.
- Repeating the same experiment before and after a fix gives direct evidence that the defect was real and the correction changes the intended behavior.
- Regression tests should fail on the original defect, not merely pass on a repaired implementation.
- Distinguish syntax validation, protocol validation and application completion.

## 10. What was not tested

No real HTTP request, HTTP response framing, socket behavior, live Ollama generation, generation concurrency, cancellation of an inference invocation, timeout policy, token usage mapping, thinking output, LangSmith, FastAPI, AgentEngine, conversation commitment, browser rendering, or physical device sessions were exercised. The source's native response schema and all neutral event semantics remain future adapter work. The memory experiment does not establish process-wide memory safety, and the script is not a comprehensive protocol or security test.

## 11. Checkpoint consequences and cross-references

- **03.2B.1:** The two corrections are demonstrated by the repeated experiment; formal checkpoint acceptance still requires final source-code review.
- **03.2B.2:** Implement the native HTTP streaming adapter, enforce visible-text Unicode validity, validate terminal records through EOF and normalize events and failures. The record limit value remains an adapter design consideration.
- **03.2B.3:** Implement admission, deadlines, cancellation and cleanup, with ownership tests.
- **03.2B.4:** Capture real service bytes and introduce reviewed replay fixtures.
- **03.2B.5:** Observability; optional remote LangSmith integration subject to explicit approval.

Repository placement: `docs/learning/experiments/EXP-003-Request-Translation-and-NDJSON-Framing.md`.

Related documents (relative to that proposed location):

- [Teachable Moment 05 — Building the Ollama adapter](../Nexus-Teachable-Moment-05-Ollama-Adapter.md)
- [Milestone 03 specification](../../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter)
- [EXP-002 — Local inference concurrency and mixed workloads](EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md)

On repository integration, link this experiment from Teachable Moment 05 and the 03.2B.1 closure record. Add the correction commit ID once available, preserving that the corrected experiment was run before that commit.

**Provenance:** This record is based on the actual original and corrected terminal outputs supplied by Kenneth and the independent review and implementation reports. The reproduction script is the supplied teaching script, syntax-checked in creating this document; its corrected run was performed by Kenneth, not independently rerun by ChatGPT.

## 12. Repository review

Added by Claude Code on 2026-12-27, when this document was added to the repository. Sections 1 to 11 are kept as supplied, apart from the layout of the Python script, which Ruff formatted. The formatted script has the same syntax tree.

**Correction commit:** `a9c81c6d9c638c18531d35769c52274461b92e79`. Kenneth's corrected run took place before this commit, on the uncommitted working tree. Claude did not change the parser between reporting the corrections and committing them.

**Rerun.** Claude ran the script of section 3, as supplied and as formatted, with Python 3.12.1 on Kenneth's computer. No service was contacted.

| Parser | Output compared with sections 4 and 5 | Peak additional allocation |
| --- | --- | ---: |
| Original, from `4fc43920efdf0089a412dae78e0b99891b5972da` | Identical, except for the peak | 8,389,765 bytes |
| Corrected, as committed | Identical, except for the peak | 1,156 bytes |

Both peaks are 312 bytes lower than Kenneth's. The cause was not determined. The reduction is the same in both pairs of runs: 8,388,609 bytes, which is the 8 MiB segment and one byte.

**Claims checked**

- The arithmetic in section 7 is correct.
- Section 7 describes the correction as reported. The committed source matches: `_extend` receives positions, compares the length with the limit, and only then slices.
- The regression tests cover what section 6.3 attributes to them: nested objects, equal values and keys written with an escape.

**Not checked:** ChatGPT's separate measurement and its Python 3.13 environment. This rerun is by the author of the corrections and does not replace the independent review.

Stage 03.2B.1 was accepted after this review; its [closure record](../../specifications/milestone-03-inference.md#closure-record-for-032b1) refers to this experiment.
