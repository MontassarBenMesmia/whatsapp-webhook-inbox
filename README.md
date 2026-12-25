# WhatsApp Webhook Inbox

A WhatsApp update can arrive twice, late, forged, or while your server is crashing. This service receives the updates 360Dialog sends and still ends with the right status for every message.

**[Open the demo](https://montassarbenmesmia.github.io/whatsapp-webhook-inbox/)** (recorded runs, nothing to install)

![The demo page. The read update arrives before the sent update, and the final status is still read.](docs/screenshot.png)

I built this from 360Dialog's public documentation. It is not affiliated with 360Dialog, Meta or WhatsApp. All traffic is simulated; I have not connected it to a real WhatsApp number.

## The problem

When you send a WhatsApp message, you get separate updates for sent, delivered and read. The docs say two things about them:

- The signature carries no timestamp, so protect against replays by removing duplicates "on the message or status id" ([signature validation](https://docs.360dialog.com/partner/onboarding/webhook-events-and-setup/signature-validation)).
- The order you receive updates may not be the order they happened ([webhook reference](https://docs.360dialog.com/docs/messaging/webhook/webhook-reference)).

In the example payloads, all three updates carry the same ID. So if you take the first point literally and keep one update per ID, you store "sent" and throw away "delivered" and "read". This service uses the ID together with the status.

## Results

One run of [`proof/run_proof.py`](proof/run_proof.py) on a Windows laptop, against real server and worker processes and PostgreSQL 17:

| | |
|---|---|
| Requests, shuffled, about 30% of them repeated | 4,098 |
| Worker processes killed while requests arrived | 5 |
| Messages with a wrong final status | **0 of 1,000** |
| The same traffic with one update kept per ID | 431 of 1,000 wrong |
| Customer messages lost or stored twice | 0 of 1,000 |
| Forged requests refused | 200 of 200 |
| Time to answer | median 75.4 ms, 99% within 914.5 ms, 0.66% over 1 s |

360Dialog [asks for](https://docs.360dialog.com/docs/messaging/webhook) a median of 250 ms or less and under 1% of requests over 1 second. This run meets both, but a laptop says little about your servers.

## Run it

You need Docker.

```sh
docker compose up --build
```

Open http://localhost:8000. This starts PostgreSQL, the API and two workers. The page's "Run it now" button uses the real code.

To receive real webhooks, set `PLATFORM_SECRET` and `DEMO_MODE=0` (see [`.env.example`](.env.example)), put HTTPS in front, and point your webhook at `/webhook`.

<details>
<summary>Run the tests without Compose</summary>

```sh
docker run -d --name inbox-pg -p 127.0.0.1:45432:5432 -e POSTGRES_USER=inbox -e POSTGRES_PASSWORD=inbox-local postgres:17-alpine
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt && pip install --group dev
pytest

export DATABASE_URL=postgresql://inbox:inbox-local@127.0.0.1:45432/inbox
python -m proof.run_proof
cd web && npm ci && npm run build && npm test && npx playwright install chromium && npm run e2e
```
</details>

## How it works

```mermaid
flowchart LR
  D[360Dialog] -->|signed webhook| A[API: check signature, save raw body, answer 200]
  A --> E[(webhook_events)]
  E --> W[Workers: apply one event per transaction]
  W --> S[(message_status, status_history, inbound_messages)]
```

- **Save first, answer second.** 200 means the event is in PostgreSQL. If saving fails, the sender gets 503 and tries again. Waiting for the database is capped at about 4 seconds, because the docs allow 5.
- **PostgreSQL is the queue.** Workers claim rows with `FOR UPDATE SKIP LOCKED`. The result and the "done" mark commit together, so a killed worker leaves nothing half-written. I skipped Redis because it would add a second place where an event can get lost.
- **Status by rank, not by time.** Timestamps only have one-second precision, so two updates can tie. The order is sent, failed, delivered, read, played, and a message only moves up. Putting `failed` below `delivered` is my choice: proof of delivery wins.
- **Bad events step aside.** An unreadable event is set aside at once. Other errors wait 1, 2, 4 and 8 seconds first. `python -m inbox retry-dead` puts them back in the queue.

The API code is in [`app.py`](inbox/app.py), the worker in [`worker.py`](inbox/worker.py) and every SQL statement in [`store.py`](inbox/store.py).

## Security

- The HMAC-SHA256 signature is checked on the exact bytes received, in constant time, before anything is parsed or stored. Missing gives 401, wrong gives 403.
- Bodies over 3 MiB are refused. All SQL uses parameters.
- Logs contain event numbers and error types, never message text. A test checks this.
- The container runs as a non-root user on a read-only filesystem. CI audits the dependencies, and the workflow actions are pinned to exact commits.

## What is wrong with it

- **It has never seen a real webhook.** The payloads follow the documented examples. Real traffic will contain something I missed.
- **Only database work happens once.** If a worker also sent a reply through the API, a crash could send it twice. That needs an outbox table.
- **An event that kills the whole process is retried forever,** because the crash also undoes the attempt counter. Errors that Python can catch are counted.
- **Customer messages are kept forever.** Processed raw bodies are deleted after 30 days, but `inbound_messages` has no retention rule yet, and set-aside events stay until you deal with them.
- **One secret at a time.** Changing it means a short gap where valid requests get 403 and depend on the retry.
- **No metrics or alerts.** You have to look in the table to notice a growing queue.
- **Demo mode is for local use.** It has no login or rate limit.

## AI assistance

I built this with Claude Code. It wrote most of the code and tests from the goals and constraints I gave it. The checks above are there so that nobody has to take the code on trust: they run on every push.
