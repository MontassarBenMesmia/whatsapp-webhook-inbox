import { describe, expect, it } from "vitest";
import recorded from "../data/recorded.json";
import { scenarios } from "../lib/scenarios";
import { centre, explain, type Step, ticks, toThreads } from "../lib/trace";

const step = (kind: Step["kind"], happened: number, outcome: Step["outcome"] = "applied", http = 200): Step => ({
  kind,
  happened,
  outcome,
  http,
});

describe("toThreads", () => {
  it("keeps real order on top and arrival order below", () => {
    const { sources, threads } = toThreads([step("delivered", 2), step("read", 9), step("sent", 0, "kept")]);
    expect(sources.map((s) => s.kind)).toEqual(["sent", "delivered", "read"]);
    expect(threads.map((t) => [t.source, t.arrival])).toEqual([[1, 0], [2, 1], [0, 2]]);
  });

  it("draws every repeat from one source", () => {
    const { sources, threads } = toThreads([step("message", 0), step("message", 0, "kept")]);
    expect(sources).toHaveLength(1);
    expect(threads.map((t) => t.source)).toEqual([0, 0]);
  });
});

it("places columns at their centres", () => {
  expect([centre(0, 2), centre(1, 2), centre(0, 1)]).toEqual([25, 75, 50]);
});

describe("explain", () => {
  it.each([
    [step("message", 0, "rejected", 401), [], "Refused, no signature"],
    [step("message", 0, "rejected", 403), [], "Refused, text was altered"],
    [step("message", 0, "kept"), [step("message", 0)], "Already have it"],
    [step("sent", 0, "kept"), [step("read", 9)], "Older news, status stays"],
    [step("delivered", 2), [step("delivered", 2, "rolled_back")], "Tried again, saved"],
  ])("%o", (s, before, text) => {
    expect(explain(s, before)).toBe(text);
  });
});

it("shows blue ticks only for read", () => {
  expect(ticks("read")).toEqual({ count: 2, read: true });
  expect(ticks("delivered")).toEqual({ count: 2, read: false });
  expect(ticks("1 message")).toBeNull();
});

it("has a recorded run for every scenario, and each one ended correctly", () => {
  for (const { id } of scenarios) {
    expect(recorded.scenarios[id].result).toBe(recorded.scenarios[id].expected);
  }
});
