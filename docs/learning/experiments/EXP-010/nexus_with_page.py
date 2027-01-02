"""A complete Nexus and a real device, operated through the Lab page. Needs no person.

Starts Nexus as a process of its own, with only this device, and uses a browser without a
window. Stop any other Nexus first. Plays quiet tones for about three minutes.

    uv run --group browser python docs/learning/experiments/EXP-010/nexus_with_page.py HOST
"""

import asyncio
import json
import signal
import socket
import sys
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from playwright.async_api import Page, async_playwright, expect

DEVICE = "donkey-01"
FRONTEND = Path(__file__).resolve().parents[4] / "frontend"
LONGEST = 90_000  # Milliseconds, for a recovery that waits for a long sound.


def say(text: str) -> None:
    print(text, flush=True)


@asynccontextmanager
async def nexus(host: str, port: int, directory: str) -> AsyncGenerator[asyncio.subprocess.Process]:
    config = Path(directory) / "nexus.toml"
    config.write_text(
        f'[workspace]\nroot = "{directory}/workspaces"\n'
        f'[backend]\nport = {port}\nfrontend_dir = "{FRONTEND}"\n[[devices]]\nid = "{DEVICE}"\nname = "Donkey"\n'
        f'protocol = "wyoming"\nhost = "{host}"\nport = 16700\n'
    )
    with (Path(directory) / "log").open("ab") as log:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "hic_svnt_nexus", "serve", "--config", config,
            # Apart from the workspace and the data of this checkout. Added on 2027-01-01.
            cwd=directory, stdout=log, stderr=log,
        )  # fmt: skip
    try:
        yield process
    finally:
        if process.returncode is None:
            process.send_signal(signal.SIGINT)
            await process.wait()


async def status(url: str) -> dict[str, object]:
    async with httpx.AsyncClient(trust_env=False) as client:
        return (await client.get(f"{url}/api/devices/{DEVICE}")).json()


async def until(url: str, limit: float = 90, **expected: object) -> float:
    began = time.monotonic()
    async with asyncio.timeout(limit):
        while True:
            try:
                current = await status(url)
            except httpx.HTTPError:
                current = {}
            if all(current.get(name) == value for name, value in expected.items()):
                return time.monotonic() - began
            await asyncio.sleep(0.05)


async def begin(page: Page, name: str, seconds: float | None = None) -> None:
    await page.locator("#lab-experiments label").filter(has_text=name).click()
    if seconds is not None:
        await page.get_by_label("Seconds").fill(str(seconds))
    await expect(page.locator("#lab-start")).to_be_enabled(timeout=LONGEST)
    await page.locator("#lab-start").click()


async def result(page: Page) -> str:
    shown = page.locator("#lab-status")
    await expect(shown).not_to_have_text("Running", timeout=LONGEST)
    checks = await page.locator("#lab-checks li").all_inner_texts()
    measured = await page.locator("#lab-measurements > div").all_inner_texts()
    lines = [" ".join(text.split()) for text in [*checks, *measured]]
    return "\n    ".join([await shown.inner_text(), *lines])


async def main(host: str) -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as directory:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()

            async def open_page() -> Page:
                page = await browser.new_page()
                await page.goto(f"{url}/#lab")
                return page

            async with nexus(host, port, directory) as process:
                await until(url, state="connected")
                page = await open_page()

                say("\n1. The experiments that need nobody, from the page")
                for name, seconds in (("Connection", None), ("Playback", 3), ("Recovery", None)):
                    await begin(page, name, seconds)
                    say(f"  {name}: {await result(page)}")

                say("\n2. Ownership in another page, and the chat during an experiment")
                other = await open_page()
                await begin(page, "Playback", 8)
                label = other.locator("#device-links .status")
                await expect(label).to_have_text("In use by the Lab", timeout=6000)
                say(f"  The other page shows: {await label.inner_text()}")
                async with httpx.AsyncClient(base_url=url, trust_env=False) as client:
                    refused = await client.post(f"/api/lab/devices/{DEVICE}/connection", json={})
                    say(f"  A second experiment: {refused.status_code} {refused.json()['detail']}")
                await other.locator('[data-view-link="chat"]').click()
                await other.get_by_role("button", name="What time is it?").click()
                await expect(other.locator(".exchange .status")).to_have_text("Answered")
                say(f"  The chat answered, device borrowed: {(await status(url))['borrowed']}")
                say(f"  Playback: {await result(page)}")
                await other.close()

                say("\n3. Stop during a sound of 10 s")
                await begin(page, "Playback", 10)
                await expect(page.locator("#lab-action")).to_be_visible(timeout=LONGEST)
                await asyncio.sleep(2)
                await page.locator("#lab-stop").click()
                say(f"  The page shows: {await result(page)}")
                say(f"  Released after {await until(url, borrowed=False):.2f} s")
                say(f"  Recovered after another {await until(url, state='connected'):.2f} s")
                await begin(page, "Playback", 1)
                say(f"  Next sound: {await result(page)}")

                say("\n4. The page is closed during a sound of 10 s")
                await begin(page, "Playback", 10)
                await expect(page.locator("#lab-action")).to_be_visible(timeout=LONGEST)
                await asyncio.sleep(2)
                await page.close()
                say(f"  Released after {await until(url, borrowed=False):.2f} s")
                say(f"  Recovered after another {await until(url, state='connected'):.2f} s")
                page = await open_page()
                await begin(page, "Playback", 1)
                say(f"  Next sound: {await result(page)}")

                say("\n5. The process of Nexus is killed during a sound of 15 s")
                await begin(page, "Playback", 15)
                await expect(page.locator("#lab-action")).to_be_visible(timeout=LONGEST)
                await asyncio.sleep(2)
                process.kill()
                say(f"  Exit status {await process.wait()}")
                say(f"  The page shows: {await result(page)}")
                say(f"  {await page.locator('#lab-explanation').inner_text()}")

            stopped = "Runtime stopped" in (Path(directory) / "log").read_text()
            say(f"  'Runtime stopped' in the log: {stopped}")
            async with nexus(host, port, directory):
                say(
                    f"  Started again, device connected after {await until(url, state='connected'):.2f} s"
                )
                await expect(page.locator("#backend-status")).to_have_text(
                    "Online", timeout=LONGEST
                )
                await begin(page, "Playback", 1)
                say(f"  Next sound, from the same page: {await result(page)}")
                rows = await page.locator("#lab-messages tr").all_inner_texts()
                for row in rows:
                    say("    " + " | ".join(cell.strip() for cell in row.split("\t")))
            log = (Path(directory) / "log").read_text()
            say(f"  'Runtime stopped' after the graceful end: {'Runtime stopped' in log}")
            await browser.close()
            errors = [line for line in log.splitlines() if "ERROR" in line or "Traceback" in line]
            say(f"\nErrors in the log of Nexus: {json.dumps(errors)}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
