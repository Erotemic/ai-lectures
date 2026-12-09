// Published audio facts are projected by the server (ailectures/audio_status.py)
// as row.audio_status on catalog, detail and job playback rows. Clients read
// that projection rather than reclassifying recordings. The fallback below
// applies only to full rows assembled on the client; it never trusts a
// recording without a matching speech hash. Jobs are never published audio,
// and matching a job always requires its speech hash.
export const sameTranscript = (row, item) => Boolean(row?.spoken_sha256 &&
  row.spoken_sha256 === item?.spoken_sha256);
export const activeJob = job => ["queued", "running"].includes(job?.state);
export const terminalJob = job => ["failed", "cancelled", "settings_changed", "superseded", "replaced", "cleared"].includes(job?.state);
// Job records from the server carry status {phase, transcript, active}
// classified against the current library (ailectures/audio_status.py).
export const earlierTranscript = (row, job) => job?.status && job.status.transcript !== "unknown"
  ? job.status.transcript === "earlier"
  : Boolean(row && job?.spoken_sha256 && !sameTranscript(row, job));

export function matchesPreparation(item, settings) {
  return !settings || (item?.profile === settings.profile &&
    (settings.profile_revision ? item?.profile_revision === settings.profile_revision
      : item?.voice === settings.voice && (item?.speed ?? item?.speech_speed ?? 1) === (settings.speed ?? 1)));
}

export function currentRecordings(row, settings = null) {
  return (row?.recordings || []).filter(r => !r._job && sameTranscript(row, r) &&
    (!settings || r.generator && matchesPreparation(r.generator, settings)));
}

const narration = r => ({ variant: r.variant, recording_id: r.id, complete: Boolean(r.complete),
  blocks: r.segments?.length ?? 0, total: r.pages?.length ?? 0,
  profile: r.generator?.profile ?? null, profile_revision: r.generator?.profile_revision ?? null,
  voice: r.generator?.voice ?? null, speed: r.generator?.speed ?? r.generator?.speech_speed ?? 1 });

function classify(status, settings) {
  if (status.availability === "not-applicable") return "not-applicable";
  const narrations = status.narrations.filter(item => matchesPreparation(item, settings));
  if (narrations.some(item => item.complete)) return "complete";
  if (narrations.length) return "partial";
  return status.earlier_release ? "stale" : "missing";
}

export function publishedStatus(row) {
  if (row?.audio_status) return row.audio_status;
  if (!row || row.kind === "presentation") return { availability: "not-applicable", narrations: [] };
  const status = { narrations: currentRecordings(row).map(narration),
    ...(row.earlier_audio_release ? { earlier_release: row.earlier_audio_release } : {}) };
  return { ...status, availability: classify({ ...status, availability: null }) };
}

export const publishedNarrations = (row, settings = null) =>
  publishedStatus(row).narrations.filter(item => matchesPreparation(item, settings));
export const audioAvailability = (row, settings = null) => classify(publishedStatus(row), settings);
export const hasCompleteAudio = (row, settings = null) => audioAvailability(row, settings) === "complete";

export function matchesJob(row, job, choice) {
  return Boolean(!job?.repair && choice?.variant && job?.lecture_id === row.id && sameTranscript(row, job) &&
    job.variant === choice.variant &&
    (!choice.profile_revision || job.profile_revision === choice.profile_revision) &&
    (choice.speed === undefined || job.speed === choice.speed));
}

export function selectJob(row, jobs, choice) {
  return jobs.filter(job => matchesJob(row, job, choice) && !["cleared", "replaced"].includes(job.state))
    .sort((a, b) => Number(activeJob(b)) - Number(activeJob(a)) ||
      Number(b.requested_blocks === null) - Number(a.requested_blocks === null) ||
      (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0) ||
      Number(b.state === "running") - Number(a.state === "running") ||
      a.id.localeCompare(b.id))[0];
}

export function requestPhase(job) {
  if (!job) return "";
  if (job.status?.phase) return job.status.phase;
  if (job.state === "ready") return "request-complete";
  if (job.state !== "running") return job.state;
  const inventory = job.inventory || {}, states = inventory.states || [];
  return inventory.total && (job.requested_blocks == null ? inventory.ready === inventory.total
    : job.requested_blocks.every(index => states[index] === "ready")) ? "publishing" : "rendering";
}

// Repair progress is relative to the selected clips, not to the full recording.
export function renderedRequestCoverage(job) {
  const inventory = job.inventory || {};
  if (job.repair) {
    const blocks = job.repair.blocks;
    return {ready: blocks.filter(index => inventory.states?.[index] === "ready").length,
      total: blocks.length, label: "selected clips"};
  }
  return {ready: inventory.ready || 0, total: inventory.total || 0, label: "blocks"};
}

const PHASE_LABELS = { "request-complete": "Request complete", superseded: "Superseded request", replaced: "Replaced request",
  publishing: "Publishing", rendering: "running" };
export function preparationState(job) {
  const phase = requestPhase(job);
  return PHASE_LABELS[phase] ?? phase;
}
