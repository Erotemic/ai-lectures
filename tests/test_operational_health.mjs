import assert from "node:assert/strict";
import { healthHeadline, healthModel, healthView, nextHealthState, pageLoadTimings } from "../ailectures/static/operational-health.mjs";

// Shape served by /api/library/health; the view adds no state of its own.
const report = {
  status: "degraded",
  warnings: ["one", "two"],
  reconciliation: { last_success: 90, consecutive_failures: 0 },
  production: { states: { failed: 1, ready: 3 }, recent_failures: [{ id: "x" }] },
  catalog: { quarantined_activations: ["r-1"] },
  custom_workspace: { enabled: false, root: "/r" },
  speech_backends: [{
    backend: "http://tts:8000", limit: 2, active: 1, waiting: { cache: 2, playback: 1 },
    oldest_wait_seconds: 4,
    by_kind: {
      playback: { admitted: 2, promoted: 1, wait_seconds: 1, held_seconds: 6 },
      cache: { admitted: 2, promoted: 0, wait_seconds: 3, held_seconds: 10 },
    },
  }],
};

const model = healthModel(report, 100);
assert.equal(model.degraded, true);
assert.equal(model.warnings.length, 2);
assert.equal(model.lastSuccessAge, 10);
assert.deepEqual(model.jobs, { failed: 1, ready: 3 });
assert.equal(model.quarantined.length, 1);
const [backend] = model.backends;
assert.equal(backend.waiting, 3);
assert.equal(backend.admitted, 4);
assert.equal(backend.promoted, 1);
assert.equal(backend.meanWait, 1);       // Admission wait ...
assert.equal(backend.meanSynthesis, 4);  // ... is separate from synthesis.
assert.equal(model.custom.enabled, false);

const quiet = healthModel({ status: "ok", reconciliation: {} }, 0);
assert.equal(quiet.degraded, false);
assert.equal(quiet.lastSuccessAge, null);
assert.deepEqual(quiet.backends, []);

// A failed refresh keeps the last good report, marks it stale and exposes
// the failure; the next success clears both.
let responses = [report, new Error("HTTP 502"), new Error("HTTP 503"), { status: "ok" }];
const view = healthView({
  fetch: async () => {
    const next = responses.shift();
    if (next instanceof Error) throw next;
    return next;
  },
});
let state = await view.refresh();
assert.equal(state.report, report);
assert.equal(healthHeadline(state, state.receivedAt).stale, false);
state = await view.refresh();
assert.equal(state.report, report);             // Last success preserved ...
assert.equal(state.error, "HTTP 502");           // ... failure exposed ...
assert.equal(healthHeadline(state).stale, true); // ... and marked stale.
state = await view.refresh();
assert.equal(state.failures, 2);
assert.equal(state.error, "HTTP 503");
state = await view.refresh();
assert.equal(state.error, null);
assert.equal(state.failures, 0);
assert.equal(healthHeadline(state).stale, false);

// A first refresh that fails reports the failure rather than nothing.
const failedFirst = nextHealthState(null, { error: new Error("offline") }, 5);
assert.equal(failedFirst.report, undefined);
assert.equal(healthHeadline(failedFirst, 5).stale, true);

// Server endpoint timings pass through; page-load timings read the browser's
// own measurements (marks and API resource entries with Server-Timing).
assert.deepEqual(healthModel({ request_timings: { endpoints: [{ endpoint: "GET catalog", p95_ms: 9 }] } }).endpoints,
  [{ endpoint: "GET catalog", p95_ms: 9 }]);
const entries = {
  mark: [{ name: "library:first-render", startTime: 412.4 }, { name: "other", startTime: 1 }],
  resource: [
    { name: "http://x/library-assets/app.mjs", duration: 900 },
    { name: "http://x/api/library/catalog?view=navigation", duration: 120.6, transferSize: 5000,
      serverTiming: [{ name: "app", duration: 14 }] },
    { name: "http://x/custom-reader/api/listeners", duration: 30 },
  ],
};
const timings = pageLoadTimings({ getEntriesByType: (type) => entries[type] || [] });
assert.deepEqual(timings.milestones, [{ name: "first-render", ms: 412 }]);
assert.deepEqual(timings.requests.map((r) => [r.path, r.ms, r.server_ms]),
  [["/api/library/catalog", 121, 14], ["/custom-reader/api/listeners", 30, null]]);
assert.deepEqual(pageLoadTimings(undefined), { milestones: [], requests: [] });
console.log("operational health model ok");

// DOM replaceChildren stringifies null rather than omitting it. Optional
// sections must be filtered out before rendering the quiet health report.
globalThis.document = { createElement: () => ({ append() {}, setAttribute() {} }) };
const target = { isConnected: true, replaceChildren(...children) {
  assert.ok(children.every(child => child !== null && child !== undefined));
  assert.equal(children.length, 4);
}};
await healthView({ fetch: async () => ({ status: "ok" }) }).refresh(target);
