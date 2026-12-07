# Audio storage migration: agent handoff

> **Status (7 December 2026).** A first `reclaim` tool was applied to both
> roots; review then found safety defects in it, now fixed in `reclaim` v2.
> The applied run was audited read-only with no integrity issues found: see
> [storage-reclaim-audit-2026-12-07.md](storage-reclaim-audit-2026-12-07.md).
> No further migration has been applied.

## Objective and constraints

Reduce physical duplication of existing generated audio and make incremental
publication scale linearly in retained bytes, without generating replacement
speech. Work against the actual local checkout and the actual configured
library roots. This task is deliberately separate from the non-migrating
correctness patch. Do not alter or run the current garbage collector simply
to reclaim space before the compatibility inventory is complete.

Treat all existing generated audio as durable. Preserve the official/custom
workspace boundary, portable pack format, existing recording IDs, release IDs,
spoken hashes, revision hashes, page boundaries, pagination version, cache
keys, job IDs, job specifications, historical URLs and listener progress.
Do not coalesce files across workspace roots. Do not change voice recipes or
initiate TTS as a side effect of a migration. Do not remove legacy audio-cache
files, backups, exports, inactive releases or unpublished cached blocks based
on filenames or apparent redundancy alone.

## Evidence from the supplied directory listing (2026-12-07)

The listing is a path inventory, not a database dump or an inventory of
physical blocks/inodes. Counts of entries ending in `.ogg`:

| Root | Location | Paths |
|---|---|---:|
| library-data | build-cache | 59,341 |
| library-data | exports | 81,715 |
| library-data | packs | 81,590 |
| library-data-custom-reader | build-cache | 17 |
| library-data-custom-reader | exports | 135 |
| library-data-custom-reader | packs | 135 |

The official root also contains MP3, WAV, timing sidecars and state files;
`audio-cache/` holds legacy audio. The presence of repeated names does not
establish equal content. The listing cannot reveal hard links, reflinks,
checksums, disk usage, live job leases or which exports were requested by users.
Read actual metadata and bytes before making any classification.

## Code starting points

- `ailectures/production.py`: `_publication`, `publish`, `_blend_recording`,
  `playback`, `playback_file`, `clear_saved_cache`, `clear_voice_cache`.
- `ailectures/packs.py`: `export_release`, `load_release`, `stage_install`,
  `activate_install`, `_lookup_release`, `media_file`, `reconcile`.
- `ailectures/library.py`: active composition, source and historical snapshots,
  cleared recordings and retained media revisions.
- `ailectures/jobs.py`: durable jobs, specifications, state and cache epochs.
- `ailectures/garbage.py`: plan, retention references, collection, recovery.
- `ailectures/storage.py`: storage report, backup and restore.
- `ailectures/maintenance.py`: existing shared/exclusive media locking.
- `ailectures/exports.py`, `deployment.py`, `custom_reader.py`, `audio_audit.py`:
  portable/export semantics, selected library deployment, workspace lifecycle,
  existing integrity checks. Reuse these mechanisms where possible.
- `dkvis/presentation/audio_library.py` and `ailectures/voice_profiles.py`:
  speech-cache keys and saved narration recipes.

## Stage 0: read-only inventory and reproducible baseline

Discover roots from actual server configuration, not just repo-relative
names. Record git revision, configured roots, mount/device boundaries, whether
hard links/reflinks are supported, current production jobs, and free space.
Use read-only SQL or safe snapshots of database state; no startup scan that
implicitly activates candidates. Inventory current and inactive releases,
selection/alias/dependency rows, source snapshots, published media, user
exports, production intermediate exports, cache files and timing sidecars,
listener references and backups. Explicitly distinguish user downloads from
production staging artifacts by manifests and receipts, not directory names.
Report file counts, logical bytes, allocated bytes where supported, inode
sharing, missing/corrupt references and byte-identical groups within each root.
Filter by size first, stream SHA-256 for candidates and verify equality; do
not trust a filename hash, extension, declared checksum, or mtime alone.
Record existing integrity failures separately; do not silently repair them.
Save a machine-readable before-state for compatibility comparisons.

## Stage 1: test the smallest compatible change

Prefer deduplicating immutable media files in-place within one workspace
using hard links or reflinks if their filesystem and lifecycle semantics are
appropriate. Keep manifests, checksums, relative paths, and media URLs
unchanged. No new blob schema unless existing storage cannot meet the need.
Do not hard-link mutable speech-cache files or writable user exports to
immutable releases: rewriting one inode must never corrupt other references.
First inspect all writers, including cache clearing, repair, backup, import,
and exported-pack creation. If immutability is not established, use a safe
copy/reflink or leave the object alone.

Implement a dry-run tool that returns a stable plan with expected original
file identity, size, actual digest, workspace and estimated savings. Exercise
on temporary fixture libraries and representative copies. Ensure the operation
is restartable and idempotent. Recheck all plan preconditions immediately
before applying, under exclusive maintenance locking with production stopped
and all concurrent writers excluded. Use same-directory temporary links or
copies, atomic replacement, durable journaling/receipt and appropriate fsync;
never delete the sole verified copy. Do not use a global `find ... -delete`,
`fdupes -d`, `rm -rf`, or cross-root link operation. Quarantine or leave
unclassified bytes. Account for permissions, owners, inode link counts,
cross-device failures and available space. Test rollback and recovery on a copy.

## Stage 2: fix future publication and retention

Trace the reason cumulative media releases copy prior blocks into both
production export directories and installed releases. Keep immutable
published identities and portable self-contained exports. Reduce physical
copying for new releases, and distinguish disposable publication staging from
explicit user exports. Use a receipt/recovery protocol before retiring any
intermediate data; test failures after each filesystem and SQL boundary.
Do not treat historical release availability as optional. Include references
from listener history, release aliases and dependencies, active/queued jobs,
source snapshots, inherited recordings, and exported artifacts. Ensure the
existing pack validation/signature cache remains correct after inode changes.

Design discard cleanup and reachability-based GC as a separate explicit
operation, with conservative retention, read-only preview, verified plan and
recovery. Discarded custom readings are inaccessible through ordinary reading
and job/media endpoints after the safety patch, but their bytes and explicit
exports remain on disk. No automatic physical deletion during upgrade. Fix
storage reporting to distinguish logical bytes from unique allocated bytes.
Backup/restore and offline portable deployment must still work, independently
for each workspace. Investigate incremental publication performance and
historical release count separately from byte deduplication.

## Acceptance gate before any live modification

Deliver the code and read-only actual-library report first. If any identity,
referent, file ownership, recovery, or legacy format is uncertain, classify it
as retained and report the ambiguity. Do not perform destructive cleanup as
part of proving the migration. A separate operator-reviewed apply plan is
required. On representative copied fixtures, verify:

- identical active selections and historical release/recording IDs;
- identical complete/partial/current/stale classifications and page text;
- same playable bytes and timing data (including old MP3 and newer Ogg);
- same saved and legacy narration cache hits; zero synthesis requests;
- queued/incomplete jobs resume without duplicate rendering;
- same listener positions, feedback, history and user-export availability;
- custom and official libraries remain separate;
- no lost reference after interrupted apply, retries, or rollback;
- compatible portable export, backup/restore and pack import;
- accurate measured physical savings and no repeated full audio hashing on
  normal player startup.

Tests should cover actual behavior, including fault injection, and avoid
mocking away the storage guarantees. Reuse existing production recovery,
content pack, audio audit, deployment/GC, and custom reader tests. Add focused
migration tests. Run a final read-only audit on the actual library and compare
to the saved baseline; document unresolved items, measured savings, and exact
commands for later operator-approved application.

## Related work not required for this migration

Shared speech scheduling across workspaces, a canonical server audio-status
projection, broader validation/schema work, oversized-token narration,
transactional publication recovery, and deployment volume ergonomics should
be handled in scoped follow-up changes. Do not bundle voice recipe changes,
new pagination policies, or broad refactors into storage migration.
