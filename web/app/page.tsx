import recorded from "../data/recorded.json";
import type { ScenarioId, Trace } from "../lib/trace";
import { Bench } from "./bench";

const REPO = "https://github.com/MontassarBenMesmia/whatsapp-webhook-inbox";

export default function Page() {
  const r = recorded.results;
  const runDate = new Date(r.run_at).toLocaleDateString("en-GB", { dateStyle: "long", timeZone: "UTC" });
  return (
    <>
      <header className="masthead">
        <span>Webhook Inbox</span>
        <a href={REPO}>Source code</a>
      </header>
      <main>
        <h1>A WhatsApp update can arrive twice, late or forged. The status should still be right.</h1>
        <Bench recorded={recorded.scenarios as Record<ScenarioId, Trace>} recordedOn={runDate} />

        <section className="proof" aria-labelledby="proof">
          <h2 id="proof">Then I tried to break it at scale</h2>
          <p>
            {r.requests.toLocaleString("en")} simulated requests, shuffled, with repeats and forgeries mixed in. A
            worker process was killed {r.worker_kills} times while they were arriving.
          </p>
          <table>
            <caption>Wrong final statuses out of {r.conversations.toLocaleString("en")} messages</caption>
            <tbody>
              <tr>
                <th scope="row">Removing duplicates by message ID</th>
                <td>
                  <span className="bar" style={{ width: `${(r.wrong_final_status_id_only / r.conversations) * 100}%` }} />
                  <span>{r.wrong_final_status_id_only}</span>
                </td>
              </tr>
              <tr>
                <th scope="row">This service</th>
                <td>
                  <span>{r.wrong_final_status}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p className="fine">
            All {r.forged_rejected} forged requests were refused. Half of all requests were answered within{" "}
            {r.median_ms} ms and 99% within {r.p99_ms} ms, on one Windows laptop. Shuffling is kind to the simpler
            method: when updates arrive in order, it keeps “sent” every time.
          </p>
        </section>
      </main>
      <footer>
        Built by <a href="https://github.com/MontassarBenMesmia">Montassar Ben Mesmia</a> from 360Dialog’s public
        documentation. Not affiliated with 360Dialog, Meta or WhatsApp. All messages are simulated.
      </footer>
    </>
  );
}
