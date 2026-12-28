"""Demonstration for checkpoint 03.2B.5C: one request, and then four at once.

It only talks to a running Nexus, which sends the records. See section 6.8 of the
specification for how to start one.
"""

import argparse
import asyncio
import json

import httpx

PROMPT = "Explain in about 100 words why the sky is blue."


async def ask(client: httpx.AsyncClient, label: str) -> None:
    created = (await client.post("/api/conversations")).raise_for_status()
    messages = f"/api/conversations/{created.json()['id']}/messages"
    response = (await client.post(messages, json={"text": PROMPT})).raise_for_status()
    events = [json.loads(line) for line in response.text.splitlines()]
    # LangSmith shows the same identifier as the trace, with hyphens.
    print(f"{label:<10} {events[0]['run_id']}  {events[-1]['type']}", flush=True)


async def main(url: str) -> None:
    async with httpx.AsyncClient(base_url=url, timeout=300, trust_env=False) as client:
        await ask(client, "single")
        async with asyncio.TaskGroup() as group:
            for number in range(1, 5):
                group.create_task(ask(client, f"parallel {number}"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    asyncio.run(main(parser.parse_args().url))
