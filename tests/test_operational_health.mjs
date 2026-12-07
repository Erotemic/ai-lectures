import assert from "node:assert/strict";
import { healthModel } from "../ailectures/static/operational-health.mjs";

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
console.log("operational health model ok");
