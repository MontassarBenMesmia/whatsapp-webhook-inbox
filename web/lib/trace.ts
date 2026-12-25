export type Kind = "message" | "sent" | "delivered" | "read";
export type Outcome = "applied" | "kept" | "rejected" | "rolled_back";
export type Step = { kind: Kind; happened: number; http: number; outcome: Outcome };
export type Trace = {
  scenario: ScenarioId;
  message_id: string;
  steps: Step[];
  result: string;
  id_only: string;
  expected: string;
};
export type ScenarioId = "in-order" | "wrong-order" | "duplicate" | "forged" | "crash";

export type Thread = { source: number; arrival: number; outcome: Outcome };

/** Events in the order they really happened, and a thread from each one to every time it arrived. */
export function toThreads(steps: Step[]): { sources: Step[]; threads: Thread[] } {
  const sources: Step[] = [];
  for (const step of [...steps].sort((a, b) => a.happened - b.happened)) {
    if (!sources.some((s) => s.kind === step.kind)) sources.push(step);
  }
  const threads = steps.map((step, arrival) => ({
    source: sources.findIndex((s) => s.kind === step.kind),
    arrival,
    outcome: step.outcome,
  }));
  return { sources, threads };
}

/** Centre of column `index` out of `count`, as a percentage. */
export const centre = (index: number, count: number) => ((index + 0.5) / count) * 100;

export function explain(step: Step, previous: Step[]): string {
  if (step.http === 401) return "Refused, no signature";
  if (step.http === 403) return "Refused, text was altered";
  if (step.outcome === "rolled_back") return "Crashed, nothing saved";
  if (step.outcome === "applied") {
    return previous.at(-1)?.outcome === "rolled_back" ? "Tried again, saved" : "Saved";
  }
  return previous.some((p) => p.kind === step.kind) ? "Already have it" : "Older news, status stays";
}

export const label: Record<Kind, string> = {
  message: "Message",
  sent: "Sent",
  delivered: "Delivered",
  read: "Read",
};

/** Ticks as WhatsApp users know them. Null when the result is not a status. */
export function ticks(result: string): { count: 1 | 2; read: boolean } | null {
  if (result === "sent") return { count: 1, read: false };
  if (result === "delivered") return { count: 2, read: false };
  if (result === "read") return { count: 2, read: true };
  return null;
}
