"""Read-only integrity audit of one library root.

Never writes inside the library: SQLite is opened ``mode=ro`` and files are
only ``lstat``ed and read. It:

* validates every registered release (active and historical) directly with the
  pack loader, hashing each distinct inode once;
* compares stored validation fingerprints with current stat fingerprints, and
  reports any release that cached validation would accept but direct
  validation rejects;
* summarizes identities (lectures, releases, selections, recordings and segment
  checksums, catalog generation) and compares them with a baseline (an earlier
  audit's output);
* lists reclaim receipts and, for staging removed by applied reclaim plans,
  checks evidence from an optional ``fdupes -r`` output and pre-apply listing
  that every removed file duplicated its installed counterpart;
* measures logical, unique-inode and allocated bytes.

Output paths are relative to the library root, so evidence is portable.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading
import time

from . import packs
from .core import canonical, digest, file_digest, read_json
from .packs import PackStore, load_release
from .reclaim import ABSENT, usage

SCHEMA = "library-integrity-audit-v2"


class ReadOnlyStore(PackStore):
    """A pack store view that cannot write: no table creation, ``mode=ro``."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.packs = self.root / "packs"
        self.state = self.root / "state"
        self.database = self.state / "catalog.sqlite3"
        self.discover = False
        self.discovery_roots = [self.packs]
        self.recovered_activations = []
        self._lock = threading.RLock()
        self._reconcile_lock = threading.RLock()
        self.reconcile_on_read = False
        self._parsed = {}
        self._validated = {}
        self.errors = []

    @contextmanager
    def connect(self, *, timeout=30):
        db = sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=timeout)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()


def identity_summary(store):
    snapshot = store.snapshot(copy=False)
    with store.connect() as db:
        releases = sorted(r[0] for r in db.execute("SELECT release FROM releases"))
        selections = sorted(map(tuple, db.execute("SELECT pack_id, release, enabled FROM selections")))
    recordings = {key: [(r["id"], r["variant"], r["complete"],
                         [(s["index"], s["path"], s["sha256"]) for s in r["segments"]])
                        for r in row["recordings"]] for key, row in snapshot["lectures"].items()}
    return dict(lectures=len(snapshot["lectures"]), releases=len(releases), releases_digest=digest(releases),
                selections_digest=digest(selections), recordings_digest=digest(recordings),
                recordings=sum(len(v) for v in recordings.values()), generation=snapshot["generation"])


def _fdupes_groups(path, root):
    """Map library-relative paths to fdupes group numbers (``fdupes -r`` output)."""
    prefixes = [f"./{root.name}/", f"{root}/"]
    groups, group = {}, 0
    for line in Path(path).read_text(errors="replace").splitlines():
        if not line.strip():
            group += 1
            continue
        for prefix in prefixes:
            if line.startswith(prefix):
                groups[line[len(prefix):]] = group
    return groups


# Precedence when one path appears in several applications of a plan: a
# removal is final; otherwise the most decisive recorded outcome stands.
_PRECEDENCE = ("removed", "restored", "interrupted", "skipped", "absent at apply", "unattributed", "not applied")


def staging_outcomes(root, receipts, plans):
    """Per planned staging path, what the receipts say actually happened.

    Current receipts record each staging path's state (``removed``,
    ``restored`` by recovery, or ``quarantining``, i.e. interrupted) and each
    skip with its reason. Historical v1 receipts record only a removal count
    and skips: their removals are inferred as planned minus skipped, accepted
    only when that matches the recorded count and every such path is gone,
    and otherwise reported as unattributed. Repeated applications of one plan
    are merged by path.
    """
    root = Path(root)
    outcomes = {}

    def note(path, item, state, receipt, reason=None, basis="receipt"):
        current = outcomes.setdefault(path, dict(state="not applied", item=item, receipts=[], basis=None))
        current["receipts"].append(receipt.get("id"))
        if _PRECEDENCE.index(state) < _PRECEDENCE.index(current["state"]):
            current.update(state=state, reason=reason, basis=basis)

    for receipt in receipts:
        plan_file = plans.get(receipt.get("plan_id"))
        if plan_file is None:
            continue
        items = {item["path"]: item for item in read_json(plan_file)["operations"]["staging"]}
        skipped = {entry["path"]: entry.get("reason") for entry in receipt.get("skipped", []) if entry.get("path") in items}
        if "staging" in receipt:
            recorded = {}
            for record in receipt["staging"]:
                state = record.get("state")
                recorded[record["path"]] = ("interrupted" if state == "quarantining" else
                                            state if state in ("removed", "restored") else "unattributed")
            for path, item in items.items():
                if path in recorded:
                    note(path, item, recorded[path], receipt)
                elif path in skipped:
                    state = "absent at apply" if skipped[path] == ABSENT else "skipped"
                    note(path, item, state, receipt, reason=skipped[path])
                elif receipt.get("state") == "complete":
                    note(path, item, "absent at apply", receipt, reason="no outcome recorded")
                else:
                    note(path, item, "not applied", receipt)
            continue
        # Historical v1 receipt: a count and skips only.
        inferred = [path for path in items if path not in skipped]
        consistent = (receipt.get("state") == "complete" and len(inferred) == receipt.get("removed_staging")
                      and not any((root / path).exists() for path in inferred))
        for path, item in items.items():
            if path in skipped:
                note(path, item, "skipped", receipt, reason=skipped[path])
            elif consistent:
                note(path, item, "removed", receipt, basis="v1 receipt: count matches plan minus skips; path absent")
            else:
                note(path, item, "unattributed", receipt,
                     reason="v1 receipt count does not match the plan, or the run did not complete")
    return outcomes


def audit_library(root, *, baseline=None, fdupes=None, listing=None, workers=8, report_progress=None):
    store = ReadOnlyStore(root)
    root = store.root
    started = time.time()
    with store.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT release, pack_id, catalog FROM releases")]
        stored = dict(db.execute("SELECT release, signature FROM release_validation").fetchall())
        selected = {r[0] for r in db.execute("SELECT release FROM selections WHERE enabled=1")}

    missing, paths = [], []
    for row in rows:
        directory = store.packs / row["pack_id"] / row["release"]
        if directory.is_dir():
            paths.extend(p for p in directory.rglob("*") if p.is_file() and not p.is_symlink())
        else:
            missing.append(row["release"])
    inodes = {}
    for path in paths:
        stat = path.lstat()
        inodes.setdefault((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns), path)
    hashes = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for done, (key, value) in enumerate(zip(inodes, executor.map(file_digest, inodes.values())), 1):
            hashes[key] = value
            if report_progress and (done % 5000 == 0 or done == len(inodes)):
                report_progress("hash", done, len(inodes))

    def cached(path):
        stat = Path(path).lstat()
        key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        return hashes[key] if key in hashes else file_digest(path)

    failures, text_differs, disagreements, unfingerprinted = [], [], [], []
    declared = 0
    original, packs.file_digest = packs.file_digest, cached
    try:
        for row in rows:
            directory = store.packs / row["pack_id"] / row["release"]
            if not directory.is_dir():
                continue
            try:
                release = load_release(directory)
                valid = (release["manifest"]["release"] == row["release"]
                         and release["manifest"]["id"] == row["pack_id"])
                if not valid:
                    failures.append(dict(release=row["release"], issue="manifest identity differs from registration"))
                if canonical(release["catalog"]).decode() != row["catalog"]:
                    text_differs.append(row["release"])
                declared += len(release["checksums"])
            except Exception as exc:  # noqa: BLE001 - every failure is reported
                valid = False
                failures.append(dict(release=row["release"], issue=str(exc)))
            fingerprints = PackStore._directory_signatures(directory)
            fingerprinted = stored.get(row["release"]) in fingerprints
            if not fingerprinted:
                unfingerprinted.append(row["release"])
            if fingerprinted and not valid:
                disagreements.append(row["release"])
    finally:
        packs.file_digest = original

    identity = identity_summary(store)
    if baseline is not None:
        baseline = baseline.get("identity", {}).get("now", baseline)
    report = dict(
        schema=SCHEMA, root=root.name, started_at=started,
        releases=dict(registered=len(rows), selected=len(selected & {r["release"] for r in rows}),
                      missing_directories=missing, failures=failures,
                      directly_valid=len(rows) - len(missing) - len(failures),
                      declared_files_verified=declared, files_in_release_directories=len(paths),
                      distinct_inodes_hashed=len(inodes),
                      cached_validation_accepts_but_direct_rejects=disagreements,
                      without_matching_fingerprint=unfingerprinted,
                      stored_catalog_text_differs_from_file=text_differs),
        identity=dict(now=identity, baseline=baseline,
                      differences=None if baseline is None else
                      {k: [baseline.get(k), v] for k, v in identity.items() if baseline.get(k) != v}),
    )

    plans = {p.stem: p for p in sorted((store.state / "reclaim-plans").glob("*.json"))}
    receipts = [read_json(p) for p in sorted((store.state / "reclaim-receipts").glob("*.json"))]
    report["reclaim_receipts"] = receipts
    groups = _fdupes_groups(fdupes, root) if fdupes else None
    listed = None
    if listing:
        listed = {}
        for line in Path(listing).read_text().splitlines():
            parts = Path(line).parts
            if "exports" in parts:
                index = parts.index("exports")
                if len(parts) > index + 2:
                    listed.setdefault(parts[index + 1], []).append(Path(*parts[index + 2:]).as_posix())
    outcomes, retained = staging_outcomes(root, receipts, plans), []
    for receipt in receipts:
        plan_file = plans.get(receipt.get("plan_id"))
        if plan_file is not None and receipt.get("state") == "complete":
            retained += [dict(path=item["path"], present=(root / item["path"]).exists())
                         for item in read_json(plan_file).get("retained", [])]
    retained = list({item["path"]: item for item in retained}.values())  # Repeated applications.
    staging = []
    for path, outcome in sorted(outcomes.items()):
        if outcome["state"] != "removed":
            continue
        item = outcome["item"]
        installed_rel = item.get("installed") or f"packs/{item['pack_id']}/{item['release']}"
        installed = root / installed_rel
        files = {p.relative_to(installed).as_posix(): p.stat().st_size for p in installed.rglob("*") if p.is_file()}
        record = dict(path=path, release=item["release"], basis=outcome["basis"], receipts=outcome["receipts"],
                      present_now=(root / path).exists(), installed_present=installed.is_dir(),
                      staging_bytes=item["bytes"], installed_bytes=sum(files.values()), installed_files=len(files))
        if groups is not None:
            prefix = path + "/"
            names = [p[len(prefix):] for p in groups if p.startswith(prefix)]
            record["fdupes_names"] = len(names)
            record["not_proven_identical"] = sorted(
                n for n in names if groups.get(f"{installed_rel}/{n}") != groups[prefix + n])
        if listed is not None:
            names = listed.get(Path(path).name)
            record["listed_before_apply"] = names is not None
            if names is not None:
                record["listed_without_installed_counterpart"] = sorted(set(names) - set(files))
        staging.append(record)
    counts = {}
    for outcome in outcomes.values():
        counts[outcome["state"]] = counts.get(outcome["state"], 0) + 1
    report["removed_staging"] = dict(
        directories=len(staging),
        planned_directories=len(outcomes),
        outcomes=counts,
        byte_total_mismatches=[r["path"] for r in staging if r["staging_bytes"] != r["installed_bytes"]],
        removed_but_present=[r["path"] for r in staging if r["present_now"]],
        fdupes_evidence=None if groups is None else dict(
            files_proven_identical=sum(r["fdupes_names"] - len(r["not_proven_identical"]) for r in staging),
            files_not_proven=sum(len(r["not_proven_identical"]) for r in staging),
            directories_with_count_mismatch=[r["path"] for r in staging if r["fdupes_names"] != r["installed_files"]]),
        records=staging,
        not_removed=[dict(path=path, state=o["state"], reason=o.get("reason"), receipts=o["receipts"],
                          present_now=(root / path).exists())
                     for path, o in sorted(outcomes.items()) if o["state"] != "removed"],
    )
    report["retained_from_plans"] = dict(count=len(retained), missing=[r["path"] for r in retained if not r["present"]])
    report["usage"] = usage(root)
    report["finished_at"] = time.time()
    return report


def summary(report):
    """The headline figures, for terminals and documentation."""
    releases = report["releases"]
    staging = report["removed_staging"]
    return dict(
        root=report["root"],
        releases={k: (len(v) if isinstance(v, list) else v) for k, v in releases.items()},
        identity_differences=report["identity"]["differences"],
        removed_staging=dict(directories=staging["directories"],
                             outcomes=staging["outcomes"],
                             removed_but_present=len(staging["removed_but_present"]),
                             byte_total_mismatches=len(staging["byte_total_mismatches"]),
                             fdupes_evidence=None if staging["fdupes_evidence"] is None else
                             {k: (len(v) if isinstance(v, list) else v) for k, v in staging["fdupes_evidence"].items()}),
        retained_missing=len(report["retained_from_plans"]["missing"]),
        usage=dict(logical=report["usage"]["logical_total"], unique=report["usage"]["unique_bytes"],
                   allocated=report["usage"]["allocated_bytes"]),
    )
