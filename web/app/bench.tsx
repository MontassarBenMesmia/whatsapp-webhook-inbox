"use client";

import { useEffect, useRef, useState } from "react";
import { scenarios } from "../lib/scenarios";
import { centre, explain, label, type ScenarioId, type Step, ticks, toThreads, type Trace } from "../lib/trace";

type Props = { recorded: Record<ScenarioId, Trace>; recordedOn: string };
type Run = "idle" | "running" | "failed";

export function Bench({ recorded, recordedOn }: Props) {
  const [id, setId] = useState<ScenarioId>("wrong-order");
  const [live, setLive] = useState<Partial<Record<ScenarioId, Trace>>>({});
  const [hasServer, setHasServer] = useState(false);
  const [run, setRun] = useState<Run>("idle");
  const latest = useRef(0);

  useEffect(() => {
    // The public copy is static and has no service behind it.
    if (process.env.NEXT_PUBLIC_STATIC === "1") return;
    fetch("/ready")
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => setHasServer(body?.status === "ready"))
      .catch(() => setHasServer(false));
  }, []);

  const scenario = scenarios.find((s) => s.id === id)!;
  const trace = live[id] ?? recorded[id];

  function choose(next: ScenarioId) {
    latest.current++;
    setId(next);
    setRun("idle");
  }

  async function runLive() {
    const ticket = ++latest.current;
    setRun("running");
    try {
      const response = await fetch(`/api/scenarios/${id}`, { method: "POST" });
      if (!response.ok) throw new Error(String(response.status));
      const result = (await response.json()) as Trace;
      if (ticket !== latest.current) return;
      setLive((current) => ({ ...current, [id]: result }));
      setRun("idle");
    } catch {
      if (ticket === latest.current) setRun("failed");
    }
  }

  return (
    <section className="bench" aria-label="Delivery problems">
      <fieldset className="picker">
        <legend>Choose a problem</legend>
        {scenarios.map((s) => (
          <label key={s.id}>
            <input type="radio" name="scenario" value={s.id} checked={s.id === id} onChange={() => choose(s.id)} />
            <span>{s.name}</span>
          </label>
        ))}
      </fieldset>

      <p className="story" aria-live="polite">
        {scenario.story}
      </p>

      <Threads key={`${id}-${trace.message_id}`} steps={trace.steps} />

      <div className="outcomes">
        <Outcome title="This service" result={trace.result} expected={trace.expected} />
        <Outcome title="Removing duplicates by ID" result={trace.id_only} expected={trace.expected} />
      </div>

      <div className="source">
        <p role="status">
          {run === "failed"
            ? "The server didn't answer. Check that the database is running, then try again."
            : live[id]
              ? "This result just came from the running service."
              : `Recorded from the running service on ${recordedOn}.`}
        </p>
        {hasServer && (
          <button type="button" onClick={runLive} disabled={run === "running"}>
            {run === "running" ? "Running…" : "Run it now"}
          </button>
        )}
      </div>
    </section>
  );
}

function Threads({ steps }: { steps: Step[] }) {
  const { sources, threads } = toThreads(steps);
  const forged = steps.every((s) => s.outcome === "rejected");
  return (
    <div className="threads">
      <h2>{forged ? "Sent by a stranger" : "What really happened"}</h2>
      <ol className="row" style={{ gridTemplateColumns: `repeat(${sources.length}, 1fr)` }}>
        {sources.map((s) => (
          <li key={s.kind}>
            <strong>{label[s.kind]}</strong>
            <span>{s.happened === 0 ? "at the start" : `${s.happened} s later`}</span>
          </li>
        ))}
      </ol>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {threads.map((t) => {
          const from = centre(t.source, sources.length);
          const to = centre(t.arrival, steps.length);
          return (
            <path key={t.arrival} className={t.outcome} d={`M${from} 0 C${from} 50 ${to} 50 ${to} 100`} />
          );
        })}
      </svg>
      <ol className="row arrivals" style={{ gridTemplateColumns: `repeat(${steps.length}, 1fr)` }}>
        {steps.map((s, i) => (
          <li key={i} className={s.outcome}>
            <strong>{label[s.kind]}</strong>
            <span>{explain(s, steps.slice(0, i))}</span>
          </li>
        ))}
      </ol>
      <h2>What the server dealt with, in order</h2>
    </div>
  );
}

function Outcome({ title, result, expected }: { title: string; result: string; expected: string }) {
  const right = result === expected;
  const mark = ticks(result);
  const text = mark ? label[result as "sent"] : result === "nothing" ? "Nothing stored" : `${result} stored`;
  return (
    <div className={right ? "outcome" : "outcome wrong"}>
      <h3>{title}</h3>
      <p className="state">
        {mark && <Ticks {...mark} />}
        {text}
      </p>
      <p>{right ? "Correct" : `Wrong, the message was already ${expected}`}</p>
    </div>
  );
}

function Ticks({ count, read }: { count: 1 | 2; read: boolean }) {
  return (
    <svg className={read ? "ticks read" : "ticks"} viewBox="0 0 32 20" aria-hidden="true">
      <path d="m3 11 6 6L20 4" />
      {count === 2 && <path d="m13 15 2 2L28 4" />}
    </svg>
  );
}
