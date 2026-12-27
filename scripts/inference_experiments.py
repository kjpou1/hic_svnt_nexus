"""Live experiments of checkpoint 03.2B.4 that need more than one request.

They print measurements for a person to interpret, and are not tests.
"""

import argparse
import asyncio
import sys
from statistics import median

import httpx
from inference_probe import Result, add_profile_arguments, build_client, load_profile, measure
from inference_scenarios import SHORT, long_request

from hic_svnt_nexus.core.config import ConfigurationError, InferenceProfile
from hic_svnt_nexus.harness.inference import InferenceProvider
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider


class ExperimentError(Exception):
    """The experiment cannot answer its question."""


def row(label: str, result: Result, origin: float | None = None) -> None:
    """Print one invocation; with ``origin``, also when its text arrived."""
    finished = result.finished
    outcome = result.error if finished is None else finished.reason
    ttft = "-" if result.ttft is None else f"{result.ttft:.3f}"
    rate = "-" if result.rate is None else f"{result.rate:.1f}"
    load = finished.timings.load_seconds if finished else None
    text = ""
    if origin is not None and result.first_text and result.last_text:
        text = f"  text {result.first_text - origin:.3f}-{result.last_text - origin:.3f}"
    print(
        f"{label:<14} {outcome:<12} ttft {ttft:>6}  elapsed {result.elapsed:7.3f}  "
        f"tok/s {rate:>6}  load {'-' if load is None else f'{load:.3f}'}{text}",
        flush=True,
    )


async def _require(provider: InferenceProvider, label: str) -> Result:
    result = await measure(provider, SHORT)
    row(label, result)
    if result.finished is None:
        raise ExperimentError(f"the request '{label}' failed")
    return result


# EXP-006


async def concurrency(provider: InferenceProvider, limit: int, rounds: int = 3) -> None:
    """Fill the admission limit, ask for one more, and reuse the first free place."""
    await _require(provider, "warm-up")
    for number in range(1, rounds + 1):
        print(f"\nround {number}: {limit} places, {limit + 1} requests at once")
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(measure(provider, long_request(f"{number}-{index}", 256)))
                for index in range(limit + 1)
            ]
            waiting = set(tasks)
            # A refusal also ends a task, but frees no place.
            while waiting:
                done, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                if any(task.result().finished for task in done):
                    break
            still_active = len(waiting)
            replacement = await measure(provider, SHORT)
        results = [task.result() for task in tasks]
        origin = min(result.started for result in results)
        for index, result in enumerate(results):
            row(f"request {index}", result, origin)
        row("replacement", replacement, origin)
        served = [result for result in results if result.finished]
        tokens = [result.finished.usage.output_tokens for result in served if result.finished]
        wall = max(result.ended for result in results) - origin
        known = [count for count in tokens if count is not None]
        total = f"{sum(known) / wall:.1f} tokens/s" if len(known) == len(results) - 1 else "unknown"
        print(
            f"finished {len(served)}, busy {sum(r.error == 'busy' for r in results)}, "
            f"most text streams at once {_most_at_once(served)}, "
            f"active when the replacement was sent {still_active}, "
            f"together {total} (while also serving the replacement)"
        )


def _most_at_once(results: list[Result]) -> int:
    spans = [(r.first_text, r.last_text) for r in results if r.first_text and r.last_text]
    return max((sum(a <= start <= b for a, b in spans) for start, _ in spans), default=0)


# EXP-007A


async def cancellation(
    provider: InferenceProvider, rounds: int = 5, head_start: float = 1.0
) -> None:
    """Compare a short request on an idle service, beside a long one, and after cancelling it."""
    await _require(provider, "warm-up")
    rates: dict[str, list[float]] = {"idle": [], "beside": [], "cancelled": []}

    def note(kind: str, result: Result) -> None:
        if result.rate is None:
            raise ExperimentError("the service reported no generation rate")
        rates[kind].append(result.rate)

    for number in range(1, rounds + 1):
        print(f"\nround {number}")
        note("idle", await _require(provider, "idle"))
        async with asyncio.TaskGroup() as group:
            long = await _start_long(group, provider, f"{number}-a", head_start)
            note("beside", await _require(provider, "beside"))
            if long.done():
                raise ExperimentError("the long answer ended too early to be a comparison")
            # Not cancelled, so that nothing can be left over for the next measurement.
            full = await long
            row("long", full)
        async with asyncio.TaskGroup() as group:
            long = await _start_long(group, provider, f"{number}-b", head_start)
            if long.done():
                raise ExperimentError("the long answer ended before it was cancelled")
            long.cancel()
            await asyncio.wait([long])
            note("cancelled", await _require(provider, "cancelled"))
        # In case the service did not stop, let it finish before the next round.
        await asyncio.sleep(full.elapsed)

    print()
    for kind, values in rates.items():
        print(f"{kind:<10} median {median(values):.1f}, {min(values):.1f}-{max(values):.1f} tok/s")
    print(judge(rates["idle"], rates["beside"], rates["cancelled"]))


async def _start_long(
    group: asyncio.TaskGroup, provider: InferenceProvider, label: str, head_start: float
) -> asyncio.Task[Result]:
    """Start a long answer, and return a while after its first text."""
    begun = asyncio.Event()
    task = group.create_task(
        measure(provider, long_request(label, 512), lambda text: begun.set()),
    )
    waiter = group.create_task(begun.wait())
    await asyncio.wait([task, waiter], return_when=asyncio.FIRST_COMPLETED)
    waiter.cancel()
    await asyncio.sleep(head_start)
    return task


def judge(idle: list[float], beside: list[float], cancelled: list[float]) -> str:
    """Say which comparison the rates after a cancellation resemble."""
    if min(idle) <= max(beside):
        return "INCONCLUSIVE: a long answer did not clearly slow down the short one"
    middle = (median(idle) + median(beside)) / 2
    if min(cancelled) > max(max(beside), middle):
        return "Like idle: consistent with the service having stopped (indirect evidence)"
    if max(cancelled) < min(min(idle), middle):
        return "Like beside: consistent with the service still computing (indirect evidence)"
    return "INCONCLUSIVE: the rates after cancelling are not clearly like either"


# EXP-007B


async def recovery(client: httpx.AsyncClient, profile: InferenceProfile, attempts: int = 20) -> int:
    """Time out while the model loads, then within an answer, always with one client."""
    provider = OllamaProvider(client, profile)
    print(f"read_timeout {profile.read_timeout} s; the model should not be loaded yet")
    for attempt in range(1, attempts + 1):
        result = await measure(provider, SHORT)
        row(f"attempt {attempt}", result)
        if result.finished is not None:
            break
        if result.error != "timeout":
            raise ExperimentError("an attempt failed for another reason than a timeout")
    else:
        raise ExperimentError("no attempt succeeded; loading may begin again each time")
    if attempt == 1:
        print("INCONCLUSIVE: nothing timed out; unload the model, or lower read_timeout")

    print("\noverall_timeout 1.0 s within a long answer")
    limited = OllamaProvider(client, profile.model_copy(update={"overall_timeout": 1.0}))
    interrupted = await measure(limited, long_request("deadline", 512))
    row("long", interrupted)
    if interrupted.error != "timeout" or interrupted.first_text is None:
        print("INCONCLUSIVE: the deadline did not end an answer that had begun")
    await _require(provider, "afterwards")
    return attempt


async def _run(name: str, profile: InferenceProfile) -> None:
    async with build_client(profile) as client:
        if name == "recovery":
            await recovery(client, profile)
            return
        limit = profile.max_concurrent_generations
        if limit < 2:
            raise ExperimentError("this experiment needs max_concurrent_generations of 2 or more")
        provider = OllamaProvider(client, profile)
        await (concurrency(provider, limit) if name == "concurrency" else cancellation(provider))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inference_experiments.py", description=__doc__)
    parser.add_argument("experiment", choices=("concurrency", "cancellation", "recovery"))
    add_profile_arguments(parser)
    args = parser.parse_args(argv)
    try:
        profile = load_profile(args.config, args.profile)
    except ConfigurationError as err:
        parser.error(str(err))
    try:
        asyncio.run(_run(args.experiment, profile))
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except ExperimentError as err:
        return _stop(err)
    except BaseExceptionGroup as group:
        # A task group wraps the errors of its body.
        if (expected := group.subgroup(ExperimentError)) is None:
            raise
        return _stop(expected.exceptions[0])
    return 0


def _stop(error: BaseException) -> int:
    print(f"stopped: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
