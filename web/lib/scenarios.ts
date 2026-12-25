import type { ScenarioId } from "./trace";

export const scenarios: { id: ScenarioId; name: string; story: string }[] = [
  {
    id: "wrong-order",
    name: "Wrong order",
    story:
      "The customer read the message, then the older “sent” update turned up last. It is recorded, but it can't pull the status backwards.",
  },
  {
    id: "in-order",
    name: "Same ID",
    story:
      "Nothing goes wrong here except the obvious fix. All three updates carry one message ID, so removing duplicates by ID alone keeps the first and throws away the rest.",
  },
  {
    id: "duplicate",
    name: "Sent twice",
    story:
      "If a server answers too slowly, the same message is delivered again. Three deliveries still make one message.",
  },
  {
    id: "forged",
    name: "Forged",
    story:
      "Anyone can find a public address and post to it. One request has no signature. The other copies a real signature onto different text.",
  },
  {
    id: "crash",
    name: "Crash",
    story:
      "The connection drops after the update is written but before it is committed. The database undoes the half-finished work and the update runs again.",
  },
];
