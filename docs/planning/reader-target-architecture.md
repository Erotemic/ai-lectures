# Reader and audio production: target architecture

Proposed architecture, 7 December 2026. This is the durable direction for the
reader, library, and production subsystem, not a claim that the target is
implemented. It follows the source snapshot `57f86521f436` and the December 7
audio-status, custom-reader, and non-migrating safety overlays. Verify the
actual checkout before assigning implementation status.

## 1. Goal and design rules

The system is an audio-first library of independently authored and portable
content. Prepared playback is useful without inference hardware, the source
checkout, a presentation renderer, or a reachable speech service. On a capable
server, missing audio can be produced while the listener reads or navigates.
Pasted text is another source of the same content model, not another player,
pack format, or generation system. The official and custom workspaces have
separate ownership and storage, but share implementation and speech capacity.

An elegant architecture means a small number of explicit contracts, clear
ownership, and predictable failure behavior. It does not mean maximizing the
number of classes, packages, databases, or abstract interfaces.

- One authoritative owner per fact. Derived indexes, summaries and caches are
  disposable projections, with explicit inputs and invalidation rules.
- Make invalid states difficult to construct. Validate at trust boundaries and
  on changed inputs, not by rehashing or revalidating the entire library on
  every startup. Report actionable nonfatal errors where unaffected content
  can still be used. Reject activation when composition or integrity cannot be
  established; never destroy a working selection to fix a malformed candidate.
- Distinguish content identity, spoken identity, rendering requirements,
  production intent, and published artifacts. A UI should never have to guess
  which identity a percentage describes.
- Treat existing generated audio as durable. Upgrades must not require
  resynthesis or deletion. A file named `cache` is not necessarily expendable.
- Prefer small pure functions and concrete services with production consumers.
  Extract only boundaries that eliminate actual duplicated logic or coupling.
- Keep lightweight playback independent of optional production and `dkvis`
  rendering dependencies. Preserve native browser modules and portable packs.

Non-goals: a rewrite, a new frontend framework, a new distributed queue service,
mandatory authentication for the existing household deployment, a new pack
format without evidence, moving authored sources again, or restructuring the
mathematical visualization code.

## 2. Mental model

```mermaid
flowchart TD
    Author[Authored manuscripts / installed source packs] --> Lib
    Paste[Pasted text / custom source packs] --> Draft
    subgraph Official[Official workspace]
        Lib[Library and active selections]
        Jobs[Durable requests]
        Media[Immutable media and cache]
        Listeners[Listener state]
        Lib --> Jobs
        Media --> Lib
    end
    subgraph Custom[Custom workspace]
        Draft[Library and active selections]
        DJobs[Durable requests]
        DMedia[Immutable media and cache]
        DListeners[Listener state]
        Draft --> DJobs
        DMedia --> Draft
    end
    Jobs --> Scheduler[Shared speech scheduler]
    DJobs --> Scheduler
    Voices[Shared voice registry and backend configuration] --> Scheduler
    Scheduler --> TTS[Optional speech backend]
    Scheduler --> Media
    Scheduler --> DMedia
    Lib --> View[Workspace-scoped read models]
    Draft --> View
    Jobs --> View
    DJobs --> View
    View --> Clients[Reader / Production / Statistics / CLI / Export]
    Clients --> Listeners
    Clients --> DListeners
```

The arrows are conceptual dependencies/data flow, not permission to access both
roots from one request. A workspace-scoped operation sees only its own library,
requests, media and listener state. Shared voice configuration and the scheduler
must not create a shared transcript store, cross-root cache, or cross-workspace
publication path.

The system has a useful read path and an optional write/production path. Ready
recordings use the read path only. Production adds artifacts to the library; it
never becomes an alternative definition of the library.

## 3. Authority map and boundaries

Names below are conceptual owners; existing modules should evolve toward them.
Do not create a parallel implementation just to obtain these names.

| Fact or operation | Authority | Current starting points |
| --- | --- | --- |
| Authored text, metadata, collection membership and relations | Source packs and source adapters | `catalog.py`, `manuscripts.py`, `source_paths.py`, `discovery.py` |
| Active source/media selection, historical release lookup | Workspace library and transactional pack store | `library.py`, `packs.py`, `source_snapshots.py` |
| Spoken text, sentence and page structure | Transcript/pagination kernel | `core.py`, `dkvis/presentation/audio_library.py` |
| Saved voice configuration and exact frozen rendering inputs | Voice registry and render recipe | `voice_profiles.py`, `voices.py`, `voice_references.py`, `render_recipe.py` |
| What work was requested, attempt state, cancellation, leases | Durable job store | `jobs.py`, `generation_queue.py` |
| Backend capacity, admission and interactive priority | Shared scheduler | orchestration in `production.py` and speech workers in `audio_library.py` |
| Which bytes exist and are validated for a render target | Speech cache / immutable media store | `audio_library.py`, `packs.py`, `audio_audit.py` |
| Publishing verified audio and committing active media selection | Media publication protocol | `production.py`, `packs.py`, `maintenance.py` |
| Current availability, freshness, coverage, production activity | Derived audio-status projection | `audio_status.py`, `static/audio-status.mjs`, catalog projections |
| Saved position, queue, feedback, learning activity | Workspace listener state | `state.py`, `learning_plan.py`, `reactions.py` |
| Retention, backup, storage reports and reclamation | Workspace storage lifecycle | `storage.py`, `garbage.py`, `exports.py`, `deployment.py` |
| Workspace roots, service construction, resource access and API | Workspace composition and HTTP adapter | `web.py`, `custom_reader.py`, `serving.py`, `settings.py` |

A good end state has narrow dependencies:

- Pure transcript, identity, recipe and status functions do not import web,
  databases, optional renderers or live TTS clients. Put I/O behind the callers.
- The library composes validated sources and published media. It does not need
  a scheduler to answer a catalog request.
- The job store records requests and attempts; it does not decide which media
  are current or act as a live inventory of the speech cache.
- The scheduler handles admission and execution, the publisher handles verified
  publication, and the API assembles these existing services rather than
  reimplementing their decisions.
- CLI and web paths call the same services for generation, freshness, import,
  export and maintenance. The browser owns presentation and local interaction
  state, not independent content validity rules.

Extract modules from `web.py` and `production.py` as concrete consumers move to
these boundaries. A large file is not itself an architectural failure. Prefer
removing duplicated behavior to mechanically splitting files or adding a generic
repository/service/interface hierarchy. The number of durable databases is a
secondary decision: no new database merely to record derived status.

## 4. Identity and compatibility contract

| Identity | Meaning |
| --- | --- |
| Workspace identity | Ownership and route/storage scope |
| Qualified lecture ID | Stable content identity inside its workspace |
| Lecture revision | Full authored document version; provenance, historical reading, feedback |
| Spoken hash | Exact spoken-transcript identity and freshness |
| Frozen render target | Exact speech inputs: spoken content, delivery spans, pagination policy, voice/profile revision, backend/model/settings, render speed, cache epoch and any other inputs required by existing rendering semantics |
| Page/cache key | Existing exact page text/index, pagination and synthesis inputs; retain existing encoding and namespace |
| Job ID | Durable request/attempt lineage, not a recording identity |
| Recording ID | Immutable published recording identity |
| Release ID | Immutable pack release identity |
| File checksum | Identity/integrity of actual bytes, not a transcript or recipe |

Compare spoken hashes for transcript freshness, and compare the appropriate full
render target for reuse and production matching. Metadata-only changes must not
cause unnecessary synthesis, but a change that actually affects spoken delivery
or recipe inputs must not be ignored. Rendering speed is not playback speed.
A superseded request may have useful cached blocks; its output must not be
activated as if it were a current request.

Existing identifiers, serialized job specifications, profile revisions, cache
keys and page boundaries are compatibility contracts. Do not change their hash
inputs or encoding merely to simplify internal code. A new conceptual
`RenderTarget` may initially wrap existing identities and matching functions;
it need not introduce a new persisted identity. Any future versioned identity
change requires explicit compatibility/reuse behavior and evidence that older
recordings remain accessible. Preserve historical URLs and listener positions.

An optimized paginator must produce exactly the same successful legacy outputs
for the same inputs, without bumping its version. If oversized-token handling
or a new segmentation policy deliberately changes successful outputs, make it
explicit and preserve old readers/recipes and cache lookup. Test equivalence
against the actual old implementation, not just a newly written specification.

## 5. Read models: a consistent answer to audio questions

The server should supply canonical facts, with a compact catalog projection and
separately refreshed production/detail projections. No independently persisted
`is_complete`, stale flag or progress percentage. The installed library remains
the authority for published availability; a job is not a publication receipt.

For a lecture and narration choice, expose at least:

- current spoken identity, generation eligibility and the scope of the recipe;
- published recording identity and exact published coverage (block indexes or
  counts over a known denominator), completeness, and earlier recordings;
- active request identities and states, requested coverage, observed rendered
  coverage and observation time; publishing/pending state when appropriate;
- other current complete recordings and other active narration targets;
- whether production is available independently of recording availability.

Represent unknown/not observed explicitly. Historical job inventory is not a
fresh cache probe; do not sum multiple overlapping inventories or treat old
failed/cancelled jobs as active. Do not compute a combined percentage when page
layouts or recipes differ. A job may complete a partial request. A lecture may
have complete published audio while another recipe is rendering. All blocks
rendered may still mean publication pending. An earlier recording may be retained
and playable historically without satisfying current coverage.

Consumers use the same definitions, labeled by scope:

| Consumer | Meaning |
| --- | --- |
| General library and collections | Any current complete/partial published audio; generation-eligible population |
| Preparation dialog | Published coverage for the exact selected rendering target, active matching requests |
| Production | Requested/rendered progress and publication state for each job, with explicit superseded/failed/waiting conditions |
| Lecture detail | Published coverage of selected narrator, matching active request, other available narrators and jobs |
| Statistics | Explicitly labeled aggregate of those facts; raw storage inventory is a different report |
| Deployment/export | Exact selected published artifacts, not an estimate based on active jobs |

Clicking from Production retains the narration target; opening a lecture from
browsing may prefer playable audio but explains work underway in other voices.
Background publication refreshes available recordings without replacing the
immutable artifact currently playing. Pin the relevant recording/revision in
playback, feedback, and progress operations.

The current Python/JS status helpers are a useful intermediate step. Move the
semantic authority to a server projection where feasible. Where a browser needs
local computation for responsiveness, use the same explicit contract fixtures
and avoid implicit rules such as a missing hash meaning a trusted record. Keep
volatile job state out of the large catalog generation/ETag. Use a lightweight
revisioned or bounded polling projection; no need to introduce a streaming
protocol unless measurements justify it. Indicate stale/failed synchronization
without interrupting playback. Reconcile responses by their scope/identity so
out-of-order responses cannot replace newer or unrelated state.

## 6. Production lifecycle and shared capacity

Durable work belongs to each workspace. Capacity belongs to the physical speech
backend, not to a lecture job or a workspace. Reuse current durable job/lease
mechanisms and existing TTS clients; introduce shared admission at the actual
synthesis call boundary so saved/legacy profiles, interactive lookahead, bulk
jobs and voice preview cannot independently exceed the same managed capacity.

```text
request -> resolve/freeze target -> enqueue/reuse durable request
        -> admit missing blocks -> render/reuse cache -> validate bytes
        -> publish immutable release -> activate -> record receipt
```

Separate request state, per-block observations, published coverage and backend
health. A transient backend failure should retain prepared bytes and actionable
retry state; browsing and installed playback must remain available. Cancel or
supersede obsolete work at reconciliation and recheck the target and active
source dependency before activation. Already submitted external requests may
finish; fence their publication by request/lease and workspace ownership.

One scheduler per process (or a genuinely shared admission mechanism when there
are multiple producer processes) should coordinate backend capacity. Normalize
backend identities from actual configuration rather than assuming different
voice profile IDs mean different hardware. Specify what capacity is guaranteed
if the backend is also used by external clients; do not claim a global hardware
limit from a process-local semaphore. Discovery is advisory; configured limits
and safe fallback behavior remain explicit.

Prefer interactive missing-next-block work over bulk work, with fairness/aging
so sustained interactive demand does not starve everything else. Bound queues,
retry with backoff, and release slots on cancellation/failure. Existing cache
hits should not consume a synthesis slot. Do not introduce a second durable job
queue; the scheduler dispatches the existing requests. Test two workspaces,
multiple concurrent jobs, cache hits, failures and cancellation against a
controlled backend, then measure real time-to-next-audio and throughput locally.

## 7. Publication, storage and retention

### Publication protocol

A published release is immutable; active selection is the mutable pointer. A
publication intent/receipt protocol should make staging, activation and job
completion idempotent across failure boundaries. Reuse the pack store's existing
selection authority and maintenance/lease fences. Do not make a job record the
sole evidence that a release was activated.

1. Freeze the expected source selection and rendering target; stage verified
   artifacts without changing the active selection.
2. Record a recoverable publication intent, with deterministic identity and
   expected activation preconditions.
3. Validate integrity, dependency and current-source/lease conditions, activate
   through the pack store's transactional selection operation.
4. Reconcile the durable receipt to the job; clean disposable staging only once
   its ownership and completed publication are established.

Recovery after failure at any boundary must converge to the prior usable
selection or the intended verified release, without synthesis, accidental
reactivation of discarded readings, or duplicate retained copies. A source
change or activation conflict can legitimately reject an obsolete intent.
Physical files that are not registered are not automatically published media.
Keep a usable last-known-good catalog on transient refresh/import failure.

### Physical storage

Keep the portable format self-contained and existing paths/URLs compatible.
Reduce physical duplication of immutable audio within each workspace; begin by
measuring hard links/reflinks for byte-identical immutable files on the actual
filesystem. Hard links are safe only when all writers replace rather than mutate
shared inodes; reflinks require filesystem support. Verify bytes, timing sidecars,
ownership and writer behavior. A checksum-addressed internal blob store is a
possible later implementation if simpler mechanisms are insufficient. It is not
an unconditional new on-disk format. Do not share inodes or blobs across roots.

Production staging is not a user export. Separate their ownership/lifetimes;
explicit portable exports remain independently available. Preserve historical
playback and all existing release IDs. Deduplicating bytes does not require
collapsing logical releases or changing their identities. Avoid quadratic
physical retention when incrementally publishing N equal-sized blocks; measure
actual allocated bytes and distinguish metadata/release-count overhead from
media copying. Report logical and physical usage separately.

### Retention

- Archive hides a reading while retaining it; discard removes active custom
  membership and fences further access/publication; export creates a separately
  retained portable artifact. These are distinct operations. Per-reading
  secure erasure is not currently implemented and must not be implied.
- An explicit maintenance operation may reclaim unreferenced data after a
  conservative retention interval, with a preview, revalidation under the
  appropriate lock, and recovery. Define roots from active and retained
  releases, historical playback/listener references, dependencies, job leases
  and intent, source snapshots, caches and intentional exports/backups. If
  reference ownership is uncertain, retain and report it. Not active does not
  mean safe to delete.
- Treat legacy audio caches, partial/unpublished blocks, timing data, and
  historical artifacts as valuable until their ownership is established.
  Backups/restores and portable transfer must preserve their documented scope.

The physical migration is separately gated by
[audio-storage-migration-handoff.md](audio-storage-migration-handoff.md). An
agent must inventory the real configured roots and run compatibility tests on
copies before operator-reviewed changes. No automatic migration, relinking,
regeneration or cleanup on normal startup or as a side effect of a code upgrade.

## 8. Workspace and operational boundaries

The custom workspace is a second instance of the same library model. Pasted
literal text becomes a native single-lecture source pack, with active membership
as its history index. Reuse the existing narrator, timeline, preparation,
listener state, and export machinery; no separate draft database. Promotion is
explicit portable export/import (and optional authoring/curation), never an
implicit move or cross-root activation. The source root and custom root are
disjoint, including resolved paths. All workspace operations, including CLI,
backup, exports, jobs, resource URLs and cache access, take the proper scope.

Shared configuration includes voice recipes/backend preferences and capacity.
It must not contain custom transcript, media or listening payload. Keep custom
and official volumes independently persistent, including container deployments;
report and back up the two roots independently. A joint operational dashboard
may summarize resource use without exposing or merging content. Default paths
must not silently place the custom library on an ephemeral container layer.

Use common HTTP mutation-origin protection and a centralized workspace resource
access policy. A retired custom source cannot be reached by guessing an old
job or ordinary media URL; retained explicit exports are a separate lifecycle.
Origin protection is not authentication; continue supporting the documented
household-access model, and do not present the custom workspace as a private
vault. If multi-user access control is added later, enforce it at the same
boundary, not separately per UI tab.

Maintain a small operational health projection: last successful refresh and
reconciliation, backend reachability/capacity, actionable failures, listener
sync backlog, and task health. Log exceptions with enough context to diagnose
and retry; avoid logging raw pasted text or sensitive voice configuration.
Unexpected background failures must be visible and recoverable, rather than
silently terminating work or falsely reporting healthy stale data. Errors in
one item or optional capability should not hide unrelated prepared content.

## 9. Implementation sequence and gates

This is a dependency-ordered plan, not an instruction to perform one large
refactor. Each slice should be independently reviewable and deployable, retain
all existing public identities, and have a concrete production consumer. The
December 7 overlays address some prerequisites; confirm their presence in the
working checkout and preserve their regressions.

| Slice | Deliverable and closure evidence |
| --- | --- |
| A. Compatibility baseline | Existing library audit, identity/cache/page fixtures, preserved historical URLs, portable export and playback-only regression. Reuse `audio_audit.py` and existing tests before inventing another audit tool. |
| B. Non-migrating correctness | Shared freshness rules, request origin and workspace boundaries, nonfatal synchronization warnings, compatible validation and linear-time segmentation. Already partially addressed by the overlays; verify current source and tests. |
| C. Canonical read model | Server status projection for at least the catalog, preparation dialog, Production and lecture detail; then stats, CLI and deployment use the appropriate same facts. Remove replaced predicates, add cross-layer fixtures, preserve compact catalog caching. No persistent status store. |
| D. Shared execution capacity | One actual synthesis admission authority across existing managed consumers; fairness and priority tests; meaningful queue/backend diagnostics; no new queue or changes to recipes. |
| E. Publication protocol | Recoverable intent/receipt, fenced activation and staging ownership; fault injection at filesystem/SQL boundaries; retries converge without regeneration. Coordinate with the storage agent before altering common code. |
| F. Physical storage/lifecycle | Separate agent campaign: read-only actual-root inventory, minimal compatible deduplication plan, verification on copies, operator-reviewed application. Future incremental storage linear in bytes; conservative explicit GC and accurate physical accounting. |
| G. Operational consolidation | Scope CLI and deployment/volumes/backup/health consistently; remove obsolete paths when all consumers and compatibility adapters are accounted for. Preserve standalone prepared playback and authoring. |

Read-only inventory in A/F can happen immediately. New publication storage changes
and live migration require their own compatibility gates; C/D do not require
moving any audio. E and F share publication/lifetime boundaries and must agree on
ownership before either removes staging data. Do not block useful non-migrating
fixes on finishing the entire target architecture. A cleanup/refactor is finished
when the replaced authority has no remaining consumers, not when a new helper has
been added alongside the old logic.

## 10. Acceptance tests for the final architecture

| Invariant | Observable test |
| --- | --- |
| Metadata-only edit | Current published recording and compatible active request remain current; no new synthesis. |
| Spoken edit | Earlier media does not count toward current coverage; old request cannot activate; reusable blocks remain intact. |
| Multiple voices | Selected voice complete, another rendering: all views report both facts and Production links retain target. |
| Partial request / publication lag | Request can finish with partial lecture; all rendered is not all published. |
| Active and historical requests | Active matching request is not hidden by a newer cancelled/failed record. |
| Open player during publication | Latest inventory updates while immutable playback, position and feedback context stay stable. |
| Offline playback | Clean standalone reader install plays prepared packs without outbound requests, FFmpeg, renderer or TTS imports. |
| Import isolation | Malformed candidate cannot break the usable catalog; legacy valid releases remain supported. |
| Large pasted text | Successful legacy sentence/page results identical; near-linear segmentation; bounded/reused pagination work; oversized text errors actionable. |
| Workspace isolation | No custom text/audio in official catalog, jobs, media, exports or backups; discard fences late publication and ordinary access. |
| Backend capacity | Combined managed concurrent synthesis respects limit across workspaces/recipes; cancellation frees slots; interactive work progresses without indefinite starvation of bulk. |
| Publication recovery | Crash/failure after each staging, activation and receipt boundary; repeated recovery preserves selections/bytes and requires no TTS. |
| Storage | N incremental equal-sized blocks retain O(N) audio bytes, measured on supported storage; historical media and explicit exports unchanged. |
| Upgrade/migration | Before/after full identity and checksum comparison, cache hits, listener state, in-progress requests, zero migration TTS calls; backup/restore and portable import round trip. |
| Diagnostics | Poll/backend/worker failure is observable, recovery clears warnings, prepared playback continues. |

Use synthetic and copied fixtures for destructive/fault tests. For compatibility
with the existing server, measure a read-only baseline from the actual library
and compare before/after at the approved migration boundary. Do not infer file
ownership or physical bytes from a directory tree. The source corpus equivalence
check is valuable but cannot substitute for an installed-library verification.

## 11. Relationship to existing plans

This is a successor direction for the software architecture, not a replacement
for the detailed operator guide or evidence of completed work:

- [Original audio-first refactor](content-packs-and-library-refactor.md) and
  [completion audit](refactor-completion-audit.md): preserve their portable,
  lightweight, live-composed reader and authoring contracts.
- [Authored source consolidation](content-storage-migration.md): a distinct
  migration; do not confuse source paths with generated audio storage.
- [Audio status](../audio-status.md) and [custom reader](../custom-reader.md):
  current implementation semantics from the recent overlays, subject to the
  stated target changes and compatibility constraints.
- [Content pack/operator guide](../content-packs.md),
  [reader performance](../reader-performance.md), and
  [voice profiles](../voice-profiles.md): preserve their operational and format
  contracts; update them alongside implemented changes, not in advance.
- [Audio storage migration handoff](audio-storage-migration-handoff.md):
  authoritative execution constraints for the separate physical migration.

When a proposed change conflicts with an existing documented contract, identify
and resolve the conflict explicitly, test compatibility, and update the relevant
documentation. Do not silently reinterpret an old release or mark an aspirational
architecture as complete.

## 12. Final dispositions (7 December 2026, after the third review)

Every slice is closed: done where the named tests or committed audit evidence
demonstrate it, and otherwise an explicit, intentional limitation recorded
below. Further work on a limitation needs a new concrete consumer or
measurement, not continuation of this plan.

| Slice | Disposition | Demonstrated evidence |
| --- | --- | --- |
| A | Done | `tests/test_identity_compatibility.py` freezes spoken hashes, revisions, pagination, page cache keys, profile revisions/cache keys, scopes, variants, recording/release and job IDs; older job IDs are reused. Identities of both real roots unchanged across the reclaim ([evidence](evidence/README.md)). |
| B | Done (December 7 overlays) | `tests/test_non_migrating_safety.py`. |
| C | Done | Server `audio_status` and job `status` projections serve the catalog, detail, job playback, preparation and Production; the CLI (`prepare --skip-complete`) and deployment (`bundle`, `--require-complete`) use the same projection. Cross-layer fixture `tests/audio_status_contract.json` (Python and JS). Remaining `complete` reads are recording-level data, not separate predicates. |
| D | Done in-process | One admission gate per backend shared by every managed consumer in the server process: priority, aging, cancellation, two-workspace limit, promotion of a waiting request; per-class admissions, promotions, admission wait and slot hold time. Generation history stores service time (synthesis plus post-processing) with admission wait separate, excluded from estimates and in-flight service time (`tests/test_speech_capacity.py`). Backend state is reported once, by the health projection. |
| E | Done for in-process failure and process death | Activation is the commit; staged bytes enter `packs/` only inside the write transaction under a marker; error before commit restores staging; a killed activation is quarantined to `recovered-activations/`, never activated (`tests/test_pack_processes.py`, `tests/test_publication_storage.py`). |
| F | Done; applied run audited | `reclaim` v2 hashes keeper and target at the link boundary, links only into releases matching their last full validation, removes staging only with per-file positive evidence under the exclusive lock, journals durably (recording each staging directory's outcome, including directories already absent), and recovers by reverifying (`tests/test_storage_reclaim.py`). The read-only `integrity-audit` reports per-directory outcomes from receipts, merged across repeated applications, and reads historical count-only receipts conservatively (`tests/test_integrity_audit.py`). Committed v2 evidence: all 2,606 releases validate directly, no cached/direct disagreement, identities unchanged, every removal confirmed and every removed staging file proven a duplicate. |
| G | Done | Health projection per workspace, shown in Production and Settings; a failed refresh is shown with the last report marked stale (`tests/test_operational_health.py`, `tests/test_operational_health.mjs`). One reconciliation record feeds catalog warnings and health. Workspace kind recorded explicitly; a root of one kind cannot be served as the other; every CLI command opens a custom root in its own scope (no repository or discovered sources). Discard intent is written with the deselection and withdrawn by restoring the reading inside the activation transaction; collection requires a custom workspace, a discard record and retention since the discard; promoted readings keep official retention (`tests/test_discard_lifecycle.py`). Default custom root refused on a container's ephemeral layer; tests fix the mount table (`tests/conftest.py`). |

Removed authorities and paths: the duplicate backend-capacity field in the
Production profile response, the separate reconciliation-error variable, the
`retirements` table (replaced by discard records), and the per-command `gc`
workspace special case (replaced by CLI-wide scoping).

### Intentional limitations

- **Admission is per server process.** CLI generation and external clients of a
  speech backend are not admitted by the server's gate. Cross-process or
  distributed scheduling is out of scope until a measured shared deployment
  needs it. Real time-to-next-audio and throughput have not been measured
  against the live backend.
- **No separate publication intent table.** The committed selection is the
  receipt. Pack directory renames are not fsynced, so power-loss durability is
  the filesystem's. `library.lock.json` is a diagnostic written inside the
  activation transaction and can briefly show a selection that then rolls back.
- **Startup validation is a stat fingerprint.** It cannot detect an in-place
  rewrite that preserves size and mtime; the reclaim boundary hashes, and
  `integrity-audit` verifies the whole root on demand.
- **Storage scope.** `build-cache/` (about 16 GB) duplicates are intentionally
  untouched; reflinks were not evaluated. No further destructive migration is
  planned.
- **Workspace marking is conservative.** A custom root that has not been served
  or saved since markers were introduced is treated as official (official
  retention, official CLI scope) until it is.
- **Deployment.** `compose.yaml` documents the custom volume as a commented
  option because the image runs `--playback-only`. There is no server-side
  listener sync backlog to report.
- **Discard is not secure deletion** (see `docs/custom-reader.md`).

## 13. User-visible responsiveness (final campaign, 7 December 2026)

Opening the application took several seconds on a library of about 2,400
lectures and 1,335 active media releases while bulk production published audio.
The causes were work and waits on the interactive path, not missing loading
indicators. Each item below removes work or a blocking dependency; tests are
named. This closes the reader architecture plan.

| # | Issue | Disposition |
| --- | --- | --- |
| 1 | Reads triggered discovery, source rescans and full recomposition | Releases are immutable, so the pack store parses each active release's catalog once (`_parsed`, evicted when inactive) instead of re-parsing all of them (133 MB of JSON in the real library) after every publication; activation validates selections without reading every catalog's text, and the diagnostic lock file no longer loads catalogs. Filesystem discovery and repository rescans run in the server's background loop (taken under a separate lock, so reads never wait behind a scan), which also pre-composes and pre-builds the navigation catalog; reads only check committed selections, so publications through the store are visible at once. Explicit refresh still scans synchronously; until the loop's first cycle, reads discover as before. Per-lecture discovery/description facts and word counts are reused while their authored inputs are unchanged (`tests/test_interactive_reads.py`, `tests/test_catalog_cache.py`). |
| 2 | First render waited for listener synchronization | The library renders with this device's saved progress; listener state synchronizes in parallel, and pages that show progress re-render (preserving state) only if it changed, never interrupting a playing lecture. |
| 3 | Production and Settings fetched the full catalog | They, and the learning map, learning plan and metadata audit, use the compact navigation catalog (`tests/test_catalog_view.mjs`). |
| 4 | No reuse of the catalog across reloads | The last navigation catalog of each workspace is kept in IndexedDB on the device (keyed by workspace and client asset version), rendered first, and revalidated with the page's existing preload request (ETag). |
| 5 | One published clip invalidated every loaded detail and rebuilt whole pages | Catalogs carry `content_generation`, the identity of the effective composed authored content: source releases plus what media packs contribute (lectures no source provides, by authored revision; courses; relationships; withheld ambiguous lectures). A publication leaves it unchanged; installing or removing a standalone media pack changes it. Loaded details stay valid and take current audio facts from the navigation rows; the full-view merge drops rows navigation no longer lists. Audio badges, compact labels and bulk-audio counts update at once, then the active catalog view re-renders from the catalog in memory (at most one re-render per 1.5 s, nothing refetched) so filter membership, readiness and result counts, graph labels and row handlers follow; scroll, URL filters, focus, expanded sections and playback are kept. Authored changes re-render immediately with the same state restored (`tests/test_catalog_view.mjs`, `tests/test_section_state.mjs`, `tests/test_interactive_reads.py`). |
| 6 | Every Production poll decoded all historical jobs | The poll requests unfinished jobs in full and the finished-history count; history pages are fetched only while the history is open (`scope=current&history=N`; `tests/test_interactive_reads.py`, `tests/test_production_jobs.mjs`). |
| 7 | Global navigation | Ctrl/⌘ K opens **Go to**: continue listening, recent visits, favorites and ranked title search over the loaded catalog, with full-text search as an action (`tests/test_quick_open.mjs`). |

_Review follow-up (7 December 2026):_ the first version of row 5 derived `content_generation` from pack kind, ignoring standalone media packs that are the only provider of their lectures, so installing or removing one left stale lectures in loaded full catalogs; and audio-only updates refreshed indicators but not audio-dependent view state. Both are corrected as described above. Further performance work should follow the operator's measurements from this revision (Settings → Server health → Response times).

**Measurements.** Taken on this development machine with
`tools/catalog_read_benchmark.py` and an equivalent script on a temporary copy
of the real library's active catalog (read-only for the library), not on the
running server; numbers vary by machine and load. Old and new code were run back
to back on the same copy:

| Path | Before | After |
| --- | --- | --- |
| Library snapshot after one media selection change | 2,743 ms | 253 ms |
| Navigation catalog request after a media change (reads still rescanning sources) | 3,045 ms | 200 ms |
| Same, with background reconciliation owning rescans, before / after its warm-up | — | ≈ 230 / ≈ 100 ms (the loop also pre-builds the response) |
| Navigation catalog unchanged / revalidated (304) | 26 ms / — | 18 ms / 7 ms |
| Production job poll (2,490 jobs, 118 MB of specifications) | 846 ms, 3.3 MB JSON | 46 ms, 65 KB (history page on demand: 33 ms) |

The first composition after a server start still costs about 2.5–4 s (parsing
the active catalogs once); the background loop's first cycle pays it, and a
browser with a kept catalog does not wait for it. Actual page-load and request
timings on the deployment are visible in Settings → Server health → Response
times, the health report's `request_timings` and `Server-Timing` headers
(`docs/deploying-selected-library.md#response-times`). No measured improvement
on the live server is claimed here.

**Limitations kept intentionally.** Source snapshots for composed views are
still written when a publication changes a view (no storage format change);
`source_snapshots` holds about 4.2 GB of such views in the real library, a
retention question for a future storage pass. Library composition (≈ 150–350 ms)
still runs on a read if a publication lands between background cycles. The full
catalog remains about 10 MB for pages that need every lecture's details. Clip
repair and jump-to-text belong to the separate audio-quality overlay and were
not changed.
