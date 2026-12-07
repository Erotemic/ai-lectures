# Read-only integrity audit after the applied reclaim (7 December 2026)

The first `reclaim` implementation (plan schema `storage-reclaim-v1`) was applied
to both library roots on 7 December 2026, before an independent review found
four safety defects in it (staging deletion without reverifying surviving bytes,
whole-release fingerprint refresh after partial verification, removal of staging
holding unindexed files, and activation recovery). Those defects are fixed in the
`storage-reclaim-v2` tool and the pack store. This document records a read-only
audit of the libraries as they were left by the v1 run. Nothing was repaired,
regenerated, deleted or migrated by this audit.

## Method

- SQLite catalogs opened with `mode=ro`; library files only `lstat`ed and read.
- Every registered release (active and historical) validated directly with the
  pack loader (`load_release`): declared checksums, release digest, catalog and
  namespace checks. Each distinct inode was hashed once and the result reused for
  its other names.
- Stored validation fingerprints compared with current stat fingerprints, to
  check that cached validation and direct validation agree.
- Identities (lectures, releases, selections, recordings and their segment
  paths/checksums, catalog generation) recomputed and compared with the baseline
  saved immediately before the apply.
- Removed staging directories reconstructed from the v1 plans, a pre-apply file
  listing of `exports/` (audio files only, 14:14) and the operator's `fdupes -r`
  output (14:37); the apply ran at 14:56 (official) and 15:00 (custom).
- The audit is the committed, read-only `integrity-audit` command
  (`ailectures/integrity_audit.py`, `tests/test_integrity_audit.py`). Its
  machine-readable outputs and the pre-apply identity baselines are in
  [evidence/](evidence/README.md), with the commands to reproduce them; a rerun
  with the committed command matched the first (scratch) run exactly.

## Results

| Check | `library-data` | `library-data-custom-reader` |
| --- | --- | --- |
| Registered releases (selected / historical) | 2530 (1336 / 1194) | 76 (2 / 74) |
| Release directories missing | 0 | 0 |
| Releases failing direct validation | 0 | 0 |
| Declared files verified by hash | 85,403 | 3,353 |
| Distinct inodes hashed | 67,871 | 309 |
| Cached validation accepts, direct rejects | 0 | 0 |
| Releases without a matching stored fingerprint | 0 | 0 |
| Identity differences from pre-apply baseline | none | none |
| Removed staging directories | 2512 | 75 |
| Removed staging files proven byte-identical to the installed copy at the same path (fdupes groups) | 89,401 of 89,401 | 3,502 of 3,502 |
| Directories whose fdupes file count differs from the installed release's file count | 0 | 0 |
| Directories whose staging logical bytes differ from the installed release's bytes | 0 | 0 |
| Retained `exports/` entries from the plan still present | 28 of 28 | none planned |

Every removed staging file was therefore a byte-identical duplicate of a file at
the same path in its installed release, and no staging directory held additional
bytes: per directory, the duplicated files account for exactly the installed file
count and the staging byte total. The only case this evidence cannot exclude is
an extra zero-length file that was the only empty file in the whole tree (fdupes
would not group it, and it adds no bytes). 115 official staging directories were
created after the 14:14 listing; fdupes covers all of their files.

## Receipts

| Root | Receipt | Plan | Linked | Staging removed | Skipped | Duration |
| --- | --- | --- | --- | --- | --- | --- |
| official | `ce5bf781…` | `723e79de…` (v1) | 22,592 | 2512 | 0 | 33 s |
| custom | `d9638eb7…` | `1a0a8146…` (v1) | 3,196 | 75 | 0 | 3 s |

v1 receipts were plain file writes (not atomic/durable) and journaled no
per-directory state; both runs completed, and no `.reclaim-*` temporary links or
trash directories remain.

## Before/after space

Filesystem `used` bytes (`df -B1`, a shared filesystem, so other activity can
add noise) measured immediately before and after each apply:

| Root | Before | After | Freed | v1 plan's logical estimate |
| --- | --- | --- | --- | --- |
| official | 1,877,651,402,752 | 1,850,218,754,048 | 27,432,648,704 (25.5 GiB) | 28,194,819,521 |
| custom | 1,849,042,984,960 | 1,848,761,118,720 | 281,866,240 (0.26 GiB) | 1,988,804,821 |

The v1 plan summed logical bytes; many custom-root names already shared inodes,
so its estimate overstated that saving by about 7x. The v2 preview reports
`reclaimable_allocated_bytes`, counting only inodes whose every name it replaces
or removes. An earlier hand-off message quoted the logical figure (~1.85 GiB) for
the custom root; the measured saving is 0.26 GiB.

Current usage (after), measured by `ailectures.reclaim.usage`:

| Area (official) | Logical | Unique inodes | Allocated |
| --- | --- | --- | --- |
| packs | 22,428,954,931 | 16,403,775,480 | 16,547,176,448 |
| exports | 4,769,225,396 | 4,769,225,396 | 4,771,889,152 |
| build-cache | 16,033,656,742 | 16,033,656,742 | 16,393,773,056 |
| state | 4,998,757,287 | 4,998,757,287 | 4,998,778,880 |

Custom root: packs 1,018,409,967 logical, 47,827,667 unique, 48,558,080 allocated;
build-cache 24.5 MB; state 53.8 MB.

## Findings and unresolved items

- No integrity defect was found in either root. The v1 defects did not manifest
  in this run: all installed copies verify, cached and direct validation agree for
  every release, and no removed staging held unique data.
- 954 official release rows store the catalog as the original file text (with a
  trailing newline) rather than canonical JSON. They parse to the identical
  catalog and are unchanged from the pre-apply backup. Benign and pre-existing;
  not changed.
- `build-cache/` (16.0 GB) still holds speech files identical to published media.
  It is a mutable cache and was deliberately not linked or removed.
- 21 hand-made bundles and 7 never-activated staging directories in official
  `exports/` are retained, as planned.
- The v1 plan files remain in `state/reclaim-plans/`; the v2 tool refuses to apply
  them. No further migration was applied.
