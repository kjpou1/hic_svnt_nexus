"""EXP-010, part C: the experiments that need a person near the Donkey, in one session.

Stop Nexus first. Takes about four minutes. Run from the repository root:

    uv run --frozen python docs/learning/experiments/EXP-010/with_person.py CONFIG_FILE

Everything is written to with_person-output.txt, with the answers. No audio is stored.
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
DEVICE = "donkey-01"
LAB = ["scripts/device_lab.py"]
PROTOCOL = ["docs/learning/experiments/EXP-010/device_protocol.py"]

STEPS: tuple[tuple[str, str, list[str], str | None], ...] = (
    (
        "Playback",
        "Just listen. A quiet tone of 3 seconds follows.",
        [*LAB, "playback", DEVICE, "--config", "{config}"],
        "Did you hear one tone of about 3 seconds, without gaps?",
    ),
    (
        "Capture",
        "When asked, say the wake word, and then talk or count for 5 seconds.",
        [*LAB, "capture", DEVICE, "--config", "{config}"],
        "Did the light of the Donkey go out at the end, without an error?",
    ),
    (
        "Interruption",
        (
            "When asked, say the wake word. A tone of 15 seconds follows.\n"
            "When you hear it, say the wake word again. Say nothing else, and wait."
        ),
        [*LAB, "interruption", DEVICE, "--config", "{config}", "--repeat", "2"],
        "Did the tone stop at once, both times?",
    ),
    (
        "Recovery",
        "Just listen. A tone of 6 seconds, a pause, and a tone of 1 second follow.",
        [*LAB, "recovery", DEVICE, "--config", "{config}"],
        "Did you hear the second tone, about 1 second long?",
    ),
    (
        "Connection lost while interrupted",
        (
            "A tone of 12 seconds follows. When asked, say the wake word once.\n"
            "Then only listen for a tone of 1 second."
        ),
        [*PROTOCOL, "{host}", "--only", "lost_while_interrupted"],
        "Did the long tone stop, and did you hear the tone of 1 second afterwards?",
    ),
    (
        "Wake word during the boundary",
        (
            "A tone of 12 seconds follows. When asked, say the wake word once.\n"
            "Nexus is not ready then, so a red light is expected, and the tone goes on to its\n"
            "end. A tone of 1 second follows."
        ),
        [*PROTOCOL, "{host}", "--only", "wake_word_during_boundary"],
        "Which light did you see after the wake word, and did you hear both tones?",
    ),
)


def show(line: str) -> None:
    """Translate the events of the Lab for the person; others are only recorded."""
    if ">>>" in line:
        print(line, flush=True)
    if not line.startswith("{"):
        return
    event = json.loads(line)
    if event.get("action") == "say_wake_word":
        print("  >>> SAY THE WAKE WORD NOW <<<", flush=True)
    elif event["type"] == "experiment_finished":
        print(f"  {event['outcome']} {event['error'] or ''}", flush=True)


def main() -> None:
    config = sys.argv[1]
    with (HERE / "with_person-output.txt").open("w", encoding="utf-8") as output:
        for title, instruction, command, question in STEPS:
            print(f"\n=== {title} ===\n{instruction}")
            input("Press Enter to begin. ")
            command = [part.format(config=config, host="donkey-01") for part in command]
            shown = " ".join("CONFIG_FILE" if part == config else part for part in command)
            output.write(f"\n$ uv run --frozen python {shown}\n")
            process = subprocess.Popen(
                [sys.executable, "-B", "-u", *command],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            assert process.stdout
            for line in process.stdout:
                output.write(line)
                show(line.rstrip())
            output.write(f"exit status {process.wait()}\n")
            answer = input(f"{question} (y/n, or a remark) ")
            output.write(f"QUESTION {question}\nANSWER {answer}\n")
            output.flush()
    print("\nThank you, that was all.")


if __name__ == "__main__":
    main()
