// Catalog recordings are current published media, already filtered by Library.
// Compact playback-only rows intentionally omit the per-recording hash. Jobs
// are never projected that way: matching a job always requires its speech hash.
export const sameTranscript = (row, item) => Boolean(row?.spoken_sha256 &&
  row.spoken_sha256 === item?.spoken_sha256);
export const activeJob = job => ["queued", "running"].includes(job?.state);
export const terminalJob = job => ["failed", "cancelled", "settings_changed", "superseded", "cleared"].includes(job?.state);
export const earlierTranscript = (row, job) => Boolean(row && job?.spoken_sha256 && !sameTranscript(row, job));

export function matchesPreparation(item, settings) {
  return !settings || (item?.profile === settings.profile &&
    (settings.profile_revision ? item?.profile_revision === settings.profile_revision
      : item?.voice === settings.voice && (item?.speed ?? item?.speech_speed ?? 1) === (settings.speed ?? 1)));
}

export function currentRecordings(row, settings = null) {
  return (row?.recordings || []).filter(r => !r._job &&
    (!r.spoken_sha256 || sameTranscript(row, r)) &&
    (!settings || r.generator && matchesPreparation(r.generator, settings)));
}

export function audioAvailability(row, settings = null) {
  if (!row || row.kind === "presentation") return "not-applicable";
  const recordings = currentRecordings(row, settings);
  if (recordings.some(r => r.complete)) return "complete";
  if (recordings.length) return "partial";
  return row.earlier_audio_release ? "stale" : "missing";
}
export const hasCompleteAudio = (row, settings = null) => audioAvailability(row, settings) === "complete";

export function matchesJob(row, job, choice) {
  return Boolean(choice?.variant && job?.lecture_id === row.id && sameTranscript(row, job) &&
    job.variant === choice.variant &&
    (!choice.profile_revision || job.profile_revision === choice.profile_revision) &&
    (choice.speed === undefined || job.speed === choice.speed));
}

export function selectJob(row, jobs, choice) {
  return jobs.filter(job => matchesJob(row, job, choice) && job.state !== "cleared")
    .sort((a, b) => Number(activeJob(b)) - Number(activeJob(a)) ||
      Number(b.requested_blocks === null) - Number(a.requested_blocks === null) ||
      (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0) ||
      Number(b.state === "running") - Number(a.state === "running") ||
      a.id.localeCompare(b.id))[0];
}

export function preparationState(job) {
  if (!job) return "";
  if (job.state === "ready") return "Request complete";
  if (job.state === "superseded") return "Superseded transcript";
  if (job.state === "running" && job.inventory?.total &&
      (job.requested_blocks === null ? job.inventory.ready === job.inventory.total
        : job.requested_blocks?.every(index => job.inventory.states?.[index] === "ready"))) return "Publishing";
  return job.state;
}
