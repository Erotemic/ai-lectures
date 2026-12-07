# Audio availability and production status

Audio readiness is a derived view of existing data, not another stored registry.

- `spoken_sha256` identifies the spoken transcript. The full lecture `revision`
  is still used for document provenance, historical playback and feedback.
- Published recordings come from the composed library; a complete recording
  is complete only for its own narration recipe. Collection playback coverage
  can count any current complete recording, whereas preparation coverage is
  scoped to the selected profile revision (or legacy profile, voice and speed).
- Queued/running jobs represent production intent and observed speech cache
  inventory. Their rendered blocks are not counted as published blocks. A
  completed request can be a partial recording, and all requested blocks
  rendered can mean publication is pending. Historical job observations are
  not current cache probes.
- The server projects published facts once, as `audio_status` on catalog rows
  (every view), lecture detail and job playback rows:
  `{availability, narrations: [{variant, recording_id, complete, blocks,
  total, profile, profile_revision, voice, speed}], earlier_release?}`.
  `availability` is `complete`, `partial`, `stale` (only an earlier
  transcript's recording exists), `missing` or `not-applicable`
  (presentation). It is derived from the composed library alone, so it shares
  the catalog generation/ETag; job state is never part of it.
- `audio_status.py` produces the projection; `static/audio-status.mjs` reads
  it. Preparation scope (`settings`) filters `narrations` with the same
  `matches_preparation` rule on both sides. A client-side fallback derives the
  same projection only for full rows that carry recordings, and never trusts a
  recording without a matching speech hash. `tests/audio_status_contract.json`
  is the cross-layer fixture used by both the Python and JS tests. Job
  matching always requires the spoken hash.
- Job records served by the production endpoints (list, `?active=1`, single
  job and prepare responses) carry `status: {phase, transcript, active}`,
  classified against the current library row. `phase` is `queued`,
  `rendering`, `publishing` (every requested block observed rendered, not yet
  published), `request-complete` (possibly a partial lecture), `superseded`,
  `failed`, `cancelled`, `settings_changed` or `cleared`. `transcript` is
  `current`, `earlier` or `unknown` (lecture absent or no speech hash). The
  browser reads these rather than recomputing them; the same contract fixture
  covers both layers. A job status is not a publication receipt.
- Metadata-only edits reuse frozen preparation targets and existing durable job
  IDs when the rendering inputs are unchanged. Render identity preserves title
  delivery spans, frozen recipe/configuration, base recording and cache epoch.
  Existing duplicate historical job records are retained. No destructive
  migration or audio cleanup is required. The job store adds a lookup index.
- A changed spoken transcript supersedes obsolete queued/running requests on
  reconciliation; already rendered reusable speech remains cached. An external
  speech service may still finish an in-flight request. Publication checks
  freshness again before activation.
- New single-lecture prepare/clear requests send the expected spoken hash;
  revision-only older clients retain their original stricter guard. Full
  revision and release IDs still scope immutable playback/history.
- The lecture controller updates published inventory independently of the
  playing recording. A production link requests its exact narration variant;
  when unavailable, the job remains visible with an explicit notice. Other
  active jobs are shown separately from the selected narrator's progress.
- Presentation-only content is not a missing audio lecture. Physical release
  storage inventory and current composed library coverage describe different
  populations and should remain distinguishable.

Regression coverage: `tests/test_narrator_playback.mjs` and
`tests/test_production_recovery.py` exercise metadata edits, active versus
historical jobs, stale transcript retirement, rendered versus published
coverage, scoped navigation and noninterrupting publication refresh.
