"""Run the real server and workers, misbehave on purpose, then compare the database with the truth.

    python -m proof.run_proof            # needs DATABASE_URL pointing at an empty test database

Traffic is simulated. It follows the payload shapes in 360Dialog's public documentation.
"""

import asyncio
import json
import os
import platform
import random
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psycopg

from inbox import demo, store
from inbox.payload import parse
from inbox.security import sign

ROOT = Path(__file__).parent.parent
SECRET = "proof-run-platform-secret"
PORT = 8123
CONVERSATIONS = 1000
SENDERS = 20
SCHEMA = "proof"


def build_traffic(rng: random.Random) -> tuple[list[tuple[bytes, str]], dict[str, str], int]:
    """Return (requests, expected final status by message id, number of forged requests)."""
    genuine: list[bytes] = []
    expected: dict[str, str] = {}
    start = 1_766_000_000
    for i in range(CONVERSATIONS):
        out_id = f"wamid.OUT{i}"
        reached = rng.choice(
            [["sent"], ["sent", "delivered"], ["sent", "delivered", "read"], ["sent", "failed"]]
        )
        genuine += [demo.webhook_body(s, out_id, start + i + n) for n, s in enumerate(reached)]
        expected[out_id] = reached[-1]
        genuine.append(demo.webhook_body("message", f"wamid.IN{i}", start + i))
    repeated = [body for body in genuine if rng.random() < 0.3]
    requests = [(body, sign(body, SECRET)) for body in genuine + repeated]
    forged = [(demo.webhook_body("message", f"wamid.FAKE{i}", start), "0" * 64) for i in range(200)]
    requests += forged
    rng.shuffle(requests)
    return requests, expected, len(forged)


async def send_all(requests: list[tuple[bytes, str]]) -> tuple[list[int], list[float]]:
    codes: list[int] = []
    timings: list[float] = []
    queue = iter(requests)

    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}", timeout=10) as client:

        async def sender() -> None:
            for body, signature in queue:
                began = time.perf_counter()
                response = await client.post(
                    "/webhook", content=body, headers={"x-360dialog-signature": signature}
                )
                timings.append((time.perf_counter() - began) * 1000)
                codes.append(response.status_code)

        await asyncio.gather(*(sender() for _ in range(SENDERS)))
    return codes, timings


def wait_until_ready() -> None:
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/ready", timeout=2).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    raise SystemExit("The server did not start")


def main() -> None:
    base_url = os.environ["DATABASE_URL"]
    url = f"{base_url}?options=-csearch_path%3D{SCHEMA}"
    with psycopg.connect(base_url, autocommit=True) as admin:
        admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        admin.execute(f"CREATE SCHEMA {SCHEMA}")
    db = psycopg.connect(url, autocommit=True)
    store.migrate(db)

    env = {**os.environ, "DATABASE_URL": url, "PLATFORM_SECRET": SECRET}
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": env, "cwd": ROOT}

    def start_worker() -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", "inbox", "worker"], **quiet)

    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "inbox.app:from_env", "--factory", "--port", str(PORT)], **quiet
    )
    workers = [start_worker(), start_worker()]
    try:
        wait_until_ready()
        requests, expected, forged = build_traffic(random.Random(360))
        began = time.perf_counter()

        kills = 0

        async def send_and_kill() -> tuple[list[int], list[float]]:
            nonlocal kills
            sending = asyncio.create_task(send_all(requests))
            while not sending.done():
                await asyncio.sleep(1)
                if not sending.done() and kills < 5:
                    victim = workers.pop(0)
                    victim.kill()
                    victim.wait()
                    workers.append(start_worker())
                    kills += 1
            return await sending

        codes, timings = asyncio.run(send_and_kill())
        sent_in = time.perf_counter() - began
        while db.execute("SELECT count(*) FROM webhook_events WHERE state = 'pending'").fetchone()[0]:
            time.sleep(0.2)

        actual = dict(db.execute("SELECT message_id, status FROM message_status").fetchall())
        messages = db.execute("SELECT count(*) FROM inbound_messages").fetchone()[0]
        id_only: dict[str, str] = {}
        for (body,) in db.execute("SELECT body FROM webhook_events ORDER BY id"):
            for s in parse(bytes(body))[1]:
                id_only.setdefault(s.message_id, s.status)
        timings.sort()
        result = {
            "run_at": datetime.now(UTC).strftime("%Y-%m-%d"),
            "machine": f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
            "traffic": "simulated",
            "requests": len(requests),
            "accepted": codes.count(200),
            "forged_sent": forged,
            "forged_rejected": codes.count(403),
            "worker_kills": kills,
            "conversations": CONVERSATIONS,
            "wrong_final_status": sum(actual.get(k) != v for k, v in expected.items()),
            "wrong_final_status_id_only": sum(id_only.get(k) != v for k, v in expected.items()),
            "inbound_expected": CONVERSATIONS,
            "inbound_stored": messages,
            "median_ms": round(timings[len(timings) // 2], 1),
            "p99_ms": round(timings[int(len(timings) * 0.99)], 1),
            "over_1s_percent": round(100 * sum(t > 1000 for t in timings) / len(timings), 2),
            "requests_per_second": round(len(requests) / sent_in),
        }
    finally:
        for process in [server, *workers]:
            process.kill()
            process.wait()
        db.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
        db.close()

    with demo.connect(base_url) as conn:
        scenarios = {name: demo.run_scenario(conn, SECRET, name) for name in demo.SCENARIOS}
    recorded = {"results": result, "scenarios": scenarios}
    (ROOT / "web" / "data" / "recorded.json").write_text(
        json.dumps(recorded, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2))
    if (
        result["wrong_final_status"]
        or messages != CONVERSATIONS
        or codes.count(403) != forged
        or codes.count(200) + forged != len(requests)
    ):
        raise SystemExit("FAILED: the database does not match the traffic that was sent")
    print("PASSED: every message ended in the right state")


if __name__ == "__main__":
    main()
