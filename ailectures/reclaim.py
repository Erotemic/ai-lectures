"""Verified, journaled reclamation of duplicate published media in one workspace.

Two operations, both limited to one library root (never across workspaces):

* Replace byte-identical copies of immutable release files under ``packs/``
  with hard links to one verified copy. Every distinct inode is hashed and
  must match the SHA-256 its release declares; mismatches are reported and
  never linked or repaired. Paths, manifests, checksums, release and
  recording IDs, and media URLs are unchanged.
* Remove leftover production publication staging (``exports/audio-<pack>-<uuid>``)
  whose release is registered and installed with exactly the same declared
  files. Staging whose release never activated, hand-made bundles and user
  export tickets are retained.

Speech caches (``build-cache/``) are mutable and are not touched. ``plan`` is
read-only and saves the verified plan; ``apply`` requires the reader and all
preparation/export commands to be stopped (exclusive media lock), rechecks
every file's identity, journals its progress and is restartable. ``recover``
finishes an interrupted run. See docs/planning/audio-storage-migration-handoff.md.
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import time
from uuid import uuid4

from .core import contained, digest, file_digest, read_json, write_json
from .maintenance import media_lock

STAGING_EXPORT = re.compile(r"audio-[0-9a-f]{24}-[0-9a-f]{32}")
SCHEMA = "storage-reclaim-v1"


def _identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def _releases(store):
    with store.connect() as db:
        rows = list(db.execute("SELECT release, pack_id FROM releases ORDER BY pack_id, release"))
    for release, pack_id in rows:
        directory = store.packs / pack_id / release
        if directory.is_dir():
            yield release, pack_id, directory


def plan_reclaim(store, *, workers=4, report_progress=None):
    """Inventory, verify and plan; changes nothing except saving the plan file."""
    root = store.root
    files = []  # (release, relative path, declared sha, identity)
    retained, findings = [], []
    sums_by_release = {}
    for release, pack_id, directory in _releases(store):
        try:
            sums = read_json(directory / "checksums.json")
        except (OSError, ValueError) as exc:
            findings.append(dict(release=release, issue="unreadable checksum index", detail=str(exc)))
            continue
        sums_by_release[release] = (pack_id, sums)
        for relative, expected in sums.items():
            try:
                path = contained(directory, relative)
                if not path.is_file() or path.is_symlink():
                    raise FileNotFoundError(relative)
                files.append((release, f"packs/{pack_id}/{release}/{relative}", expected, _identity(path)))
            except (OSError, ValueError) as exc:
                findings.append(dict(release=release, path=relative, issue="missing or invalid file", detail=str(exc)))

    # Verify every distinct inode once against its declared checksum.
    inodes = {}
    for release, path, expected, identity in files:
        inodes.setdefault(tuple(identity[:2]), (path, set()))[1].add(expected)
    total = len(inodes)
    if report_progress:
        report_progress("verify", 0, total)
    def check(item):
        (_dev_ino, (path, expected)) = item
        try:
            return file_digest(root / path), expected
        except OSError:
            return None, expected
    verified = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for done, ((key, (path, expected)), (actual, _)) in enumerate(
                zip(inodes.items(), executor.map(check, inodes.items())), 1):
            if actual is not None and expected == {actual}:
                verified[key] = actual
            else:
                findings.append(dict(path=path, issue="checksum mismatch", declared=sorted(expected), actual=actual))
            if report_progress and (done % 500 == 0 or done == total):
                report_progress("verify", done, total)

    groups = defaultdict(list)
    for release, path, expected, identity in files:
        groups[expected].append(dict(release=release, path=path, identity=identity))
    links = []
    link_bytes = 0
    for expected, members in sorted(groups.items()):
        good = [m for m in members if verified.get(tuple(m["identity"][:2])) == expected]
        if len({tuple(m["identity"][:2]) for m in good}) < 2:
            continue
        by_inode = defaultdict(list)
        for member in good:
            by_inode[tuple(member["identity"][:2])].append(member)
        # Keep the inode that already has the most names, then the first path.
        keeper = min(by_inode.values(), key=lambda paths: (-len(paths), min(p["path"] for p in paths)))[0]
        for key, paths in sorted(by_inode.items()):
            if key == tuple(keeper["identity"][:2]):
                continue
            if key[0] != keeper["identity"][0]:
                findings.append(dict(path=paths[0]["path"], issue="different device; not linked"))
                continue
            link_bytes += keeper["identity"][2]
            for member in paths:
                links.append(dict(keeper=keeper["path"], keeper_identity=keeper["identity"],
                                  path=member["path"], identity=member["identity"], release=member["release"],
                                  sha256=expected))

    staging, staging_bytes = [], 0
    exports = root / "exports"
    for directory in sorted(exports.iterdir()) if exports.is_dir() else ():
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        if not STAGING_EXPORT.fullmatch(directory.name):
            retained.append(dict(path=f"exports/{directory.name}", reason="not production publication staging"))
            continue
        try:
            manifest = read_json(directory / "pack.json")
            sums = read_json(directory / "checksums.json")
        except (OSError, ValueError) as exc:
            retained.append(dict(path=f"exports/{directory.name}", reason=f"unreadable manifest: {exc}"))
            continue
        release = manifest.get("release")
        installed = sums_by_release.get(release)
        if manifest.get("kind") != "media" or installed is None:
            retained.append(dict(path=f"exports/{directory.name}", release=release,
                                 reason="release was never activated; may hold unpublished audio"))
            continue
        pack_id, installed_sums = installed
        if installed_sums != sums or directory.name.rsplit("-", 1)[0] != pack_id:
            retained.append(dict(path=f"exports/{directory.name}", release=release,
                                 reason="contents differ from the installed release"))
            continue
        # The installed copy of every declared file must have verified.
        installed_dir = f"packs/{pack_id}/{release}"

        def installed_ok(relative):
            try:
                identity = _identity(root / installed_dir / relative)
                return (verified.get(tuple(identity[:2])) == sums[relative]
                        and _identity(directory / relative)[2] == identity[2])
            except OSError:
                return False
        entries = [(p, _identity(p)) for p in sorted(directory.rglob("*"))]
        if not all(installed_ok(relative) for relative in sums):
            retained.append(dict(path=f"exports/{directory.name}", release=release,
                                 reason="installed copy did not verify"))
            continue
        size = sum(identity[2] for path, identity in entries if path.is_file())
        staging_bytes += size
        staging.append(dict(path=f"exports/{directory.name}", release=release, installed=installed_dir,
                            fingerprint=digest([[str(p.relative_to(directory)), i] for p, i in entries]),
                            bytes=size))

    operations = dict(links=links, staging=staging)
    plan = dict(schema=SCHEMA, root=str(root), created_at=time.time(),
                plan_id=digest(operations), operations=operations,
                summary=dict(release_files=len(files), distinct_files_verified=len(verified),
                             link_operations=len(links), link_bytes=link_bytes,
                             staging_directories=len(staging), staging_bytes=staging_bytes,
                             findings=len(findings), retained=len(retained)),
                findings=findings, retained=retained,
                notes=["Read-only preview: nothing has been changed.",
                       "Apply requires the reader and preparation/export commands to be stopped."])
    write_json(store.state / "reclaim-plans" / f"{plan['plan_id']}.json", plan)
    return plan


def _receipt_path(store, ticket):
    return store.state / "reclaim-receipts" / f"{ticket}.json"


def recover_reclaim(store):
    """Finish interrupted runs: drop temporary links, delete verified trash."""
    recovered = []
    for path in sorted(store.packs.rglob(".*.reclaim-*")):
        path.unlink()
        recovered.append(dict(action="removed temporary link", path=str(path.relative_to(store.root))))
    exports = store.root / "exports"
    for trash in sorted(exports.glob(".reclaim-trash-*")) if exports.is_dir() else ():
        ticket = trash.name.removeprefix(".reclaim-trash-")
        if not _receipt_path(store, ticket).is_file():
            raise ValueError(f"Unrecognized reclaim staging directory; inspect {trash}")
        shutil.rmtree(trash)
        recovered.append(dict(action="removed verified staging copies", ticket=ticket))
    return recovered


def _upgrade_fingerprints(store):
    """Convert unchanged legacy (ctime) fingerprints before linking.

    A new link changes the ctime of the file it shares, which would make a
    legacy fingerprint of any release holding a keeper stale and force a full
    rehash at the next startup. Upgrading first needs no hashing.
    """
    with store.connect() as db:
        stored = dict(db.execute("SELECT release, signature FROM release_validation"))
    for release, pack_id, directory in _releases(store):
        signature = stored.get(release)
        if signature and not signature.startswith("v2:"):
            current, legacy = store._directory_signatures(directory)
            if signature == legacy:
                with store.connect() as db:
                    db.execute("UPDATE release_validation SET signature=? WHERE release=?", (current, release))


def apply_reclaim(store, plan_id, *, report_progress=None):
    with media_lock(store.root, exclusive=True):
        recover_reclaim(store)
        plan_file = store.state / "reclaim-plans" / f"{plan_id}.json"
        if not plan_file.is_file():
            raise ValueError("Unknown reclaim plan; run a fresh preview")
        plan = read_json(plan_file)
        if plan.get("schema") != SCHEMA or digest(plan["operations"]) != plan_id:
            raise ValueError("Reclaim plan is invalid")
        root = store.root
        ticket = uuid4().hex
        receipt = dict(id=ticket, plan_id=plan_id, started_at=time.time(), linked=0, skipped=[],
                       removed_staging=0, state="running")
        write_json(_receipt_path(store, ticket), receipt)
        _upgrade_fingerprints(store)
        touched = set()
        links = plan["operations"]["links"]
        for done, item in enumerate(links, 1):
            keeper, target = root / item["keeper"], root / item["path"]
            try:
                keeper_now, target_now = _identity(keeper), _identity(target)
            except OSError:
                receipt["skipped"].append(dict(path=item["path"], reason="file missing"))
                continue
            if target_now[:2] == keeper_now[:2]:
                continue  # Already linked (restarted run).
            if keeper_now != item["keeper_identity"] or target_now != item["identity"]:
                receipt["skipped"].append(dict(path=item["path"], reason="changed since verification"))
                continue
            temporary = target.with_name(f".{target.name}.reclaim-{ticket}")
            try:
                os.link(keeper, temporary)
                os.replace(temporary, target)
            except OSError as exc:
                temporary.unlink(missing_ok=True)
                receipt["skipped"].append(dict(path=item["path"], reason=str(exc)))
                continue
            receipt["linked"] += 1
            touched.add(item["release"])
            if report_progress and (done % 1000 == 0 or done == len(links)):
                report_progress("link", done, len(links))
        write_json(_receipt_path(store, ticket), receipt)
        # The stat fingerprint of each release whose files changed inode is
        # refreshed now, from bytes verified by the plan, so normal startup
        # does not rehash them.
        with store.connect() as db:
            pack_of = dict(db.execute("SELECT release, pack_id FROM releases"))
        for release in sorted(touched):
            store.record_validation(release, store.packs / pack_of[release] / release)
        trash = root / "exports" / f".reclaim-trash-{ticket}"
        for item in plan["operations"]["staging"]:
            source = root / item["path"]
            if not source.is_dir():
                continue
            entries = [(p, _identity(p)) for p in sorted(source.rglob("*"))]
            if digest([[str(p.relative_to(source)), i] for p, i in entries]) != item["fingerprint"] \
                    or not (root / item["installed"]).is_dir():
                receipt["skipped"].append(dict(path=item["path"], reason="changed since verification"))
                continue
            trash.mkdir(exist_ok=True)
            source.rename(trash / source.name)
            receipt["removed_staging"] += 1
        write_json(_receipt_path(store, ticket), receipt)
        if trash.exists():
            shutil.rmtree(trash)
        receipt.update(state="complete", finished_at=time.time())
        write_json(_receipt_path(store, ticket), receipt)
        return receipt


def usage(root):
    """Logical bytes per top-level area, and unique physical bytes overall."""
    root = Path(root)
    seen, physical, areas = set(), 0, {}
    for area in ("packs", "exports", "build-cache", "state"):
        logical = 0
        for path in (root / area).rglob("*") if (root / area).is_dir() else ():
            try:
                stat = path.lstat()
            except OSError:
                continue
            if not path.is_file() or path.is_symlink():
                continue
            logical += stat.st_size
            key = (stat.st_dev, stat.st_ino)
            if key not in seen:
                seen.add(key)
                physical += stat.st_size
        areas[area] = logical
    return dict(logical_bytes=areas, unique_bytes=physical)
