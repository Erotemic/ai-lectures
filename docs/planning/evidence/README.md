# Storage evidence (7 December 2026)

Machine-readable outputs of the read-only `integrity-audit` command (schema
`library-integrity-audit-v2`, regenerated after the audit began reporting
per-directory staging outcomes from receipts), run after the v1 reclaim was
applied, and the identity baselines saved immediately before it. Both roots
have one historical (v1, count-only) receipt; its count matches the plan minus
skips and every such directory is gone, so all removals are confirmed
(2,512 official, 75 custom) with no skipped, restored or unattributed paths.

| File | Produced by |
| --- | --- |
| `library-data-identity-before-reclaim.json` | identity summary of the official root before the apply |
| `library-data-custom-reader-identity-before-reclaim.json` | same, custom-reader root |
| `library-data-integrity-audit.json` | `integrity-audit` of the official root (with fdupes output and pre-apply audio listing) |
| `library-data-custom-reader-integrity-audit.json` | `integrity-audit` of the custom-reader root (with fdupes output) |

Reproduce (read-only; writes only `--output`):

```bash
python -m ailectures --library library-data integrity-audit \
    --baseline docs/planning/evidence/library-data-identity-before-reclaim.json \
    --fdupes fdups-output.txt --pre-apply-listing list-exports.txt \
    --output /tmp/library-data-integrity-audit.json
python -m ailectures --library library-data-custom-reader integrity-audit \
    --baseline docs/planning/evidence/library-data-custom-reader-identity-before-reclaim.json \
    --fdupes fdups-output.txt --output /tmp/library-data-custom-reader-integrity-audit.json
```

The `fdupes -r` output (about 300,000 lines) and the pre-apply listing of
`exports/` audio files (18 MB) are inputs kept outside the repository; the
audit outputs record the per-directory conclusions drawn from them. Without
those inputs the command still re-verifies every release, identity and
receipt; the removed-staging evidence then reports byte totals only.
Paths in the outputs are relative to each library root.
