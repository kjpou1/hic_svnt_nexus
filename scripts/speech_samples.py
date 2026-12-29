"""Creates the spoken samples of the Lab, with voices of macOS.

They are written to assets/speech-samples/, which Git ignores. Existing files are kept,
so that measurements stay comparable. On another computer, copy the folder.

    uv run python scripts/speech_samples.py
"""

import argparse
import hashlib
import re
import subprocess
import sys

from hic_svnt_nexus.core.audio import SPEECH_FORMAT
from hic_svnt_nexus.lab import speech as lab
from hic_svnt_nexus.lab.report import ExperimentError

VOICES = {"en": "Samantha", "it": "Alice", "es": "Mónica"}


def installed_voices(listing: str) -> set[str]:
    """Return the names in the output of ``say -v ?``, such as ``Alice  it_IT  # Ciao!``."""
    lines = (re.match(r"(.+?)\s+[a-z]{2,3}_\w+\s+#", line) for line in listing.splitlines())
    return {line[1] for line in lines if line}


def create(name: lab.Sample, text: str) -> None:
    path = lab.SAMPLE_FOLDER / f"{name}.wav"
    # Renamed only when complete, because existing files are never written again.
    partial = path.with_suffix(".partial.wav")
    voice = VOICES[lab.language_of(name)]
    form = f"--data-format=LEI16@{SPEECH_FORMAT.rate}"
    subprocess.run(
        ["say", "-v", voice, "--file-format=WAVE", form, "-o", str(partial), text], check=True
    )
    partial.rename(path)


def main() -> None:
    argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0]).parse_args()
    if sys.platform != "darwin":
        sys.exit("The samples can be created only with macOS. Copy them from there.")
    listing = subprocess.run(["say", "-v", "?"], check=True, capture_output=True, text=True).stdout
    # For an unknown voice, say takes another one without an error, perhaps of another
    # language. That looks like a fault of the speech recognition.
    if missing := set(VOICES.values()) - installed_voices(listing):
        sys.exit(f"Install these voices in the system settings: {', '.join(sorted(missing))}")
    lab.SAMPLE_FOLDER.mkdir(parents=True, exist_ok=True)
    for name, text in lab.SAMPLES.items():
        if text is None:
            continue
        existed = (lab.SAMPLE_FOLDER / f"{name}.wav").exists()
        if not existed:
            create(name, text)
        try:
            pcm = lab.read_sample(name)
        except ExperimentError:
            sys.exit(f"{lab.SAMPLE_FOLDER / name}.wav cannot be used. Remove it to create it again")
        seconds = len(pcm) / SPEECH_FORMAT.bytes_per_second
        checksum = hashlib.sha256(pcm).hexdigest()[:16]
        print(f"{name:10} {seconds:5.1f} s  {checksum}  {'kept' if existed else 'created'}")


if __name__ == "__main__":
    main()
