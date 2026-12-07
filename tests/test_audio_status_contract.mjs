// Browser side of the shared audio availability contract.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { audioAvailability, publishedStatus, publishedNarrations, requestPhase, preparationState,
  earlierTranscript } from "../ailectures/static/audio-status.mjs";

const contract = JSON.parse(readFileSync(new URL("./audio_status_contract.json", import.meta.url)));
for (const testCase of contract.cases) {
  const served = { id: testCase.row.id, kind: testCase.row.kind, spoken_sha256: testCase.row.spoken_sha256,
    audio_status: testCase.status };
  // Compact catalog rows carry only the projection: no client reclassification.
  for (const [scope, expected] of Object.entries(testCase.availability)) {
    assert.equal(audioAvailability(served, contract.settings[scope]), expected, `${testCase.name}: ${scope}`);
  }
  // Full rows assembled on the client derive the same projection.
  const full = { ...testCase.row, ...(testCase.earlier_release ? { earlier_audio_release: testCase.earlier_release } : {}) };
  assert.deepEqual(publishedStatus(full), testCase.status, testCase.name);
  assert.deepEqual(publishedNarrations(served), testCase.status.narrations);
}
for (const testCase of contract.requests) {
  const { job, row, status } = testCase;
  // Older payloads without a server status derive the same phase.
  assert.equal(requestPhase(job), status.phase, testCase.name);
  assert.equal(requestPhase({ ...job, state: "queued", status }), status.phase, testCase.name);
  assert.equal(earlierTranscript(null, { ...job, status }), status.transcript === "earlier", testCase.name);
  if (row) assert.equal(earlierTranscript(row, job), status.transcript === "earlier", testCase.name);
}
assert.equal(preparationState({ state: "running", status: { phase: "publishing" } }), "Publishing");
assert.equal(preparationState({ state: "running", status: { phase: "rendering" } }), "running");
console.log(`Audio status contract: ${contract.cases.length} published and ${contract.requests.length} request cases agree.`);
