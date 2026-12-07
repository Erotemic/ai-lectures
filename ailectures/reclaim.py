"""Verified, journaled reclamation of duplicate published media in one workspace.

Two operations, both limited to one library root (never across workspaces):

* Replace byte-identical copies of immutable release files under ``packs/``
  with hard links to one verified copy. Every distinct inode is hashed and
  must match the SHA-256 its release declares; mismatches are reported and
  never linked or repaired. Paths, manifests, checksums, release and
  recording IDs, and media URLs are unchanged. A release is linked only if
  its whole directory is still exactly what its last full validation
  certified, and its fingerprint is refreshed only if nothing but the linked
  names changed meanwhile. Apply hashes every keeper and target again before
  replacing a name: a stat identity is not evidence of content. A release
  found holding wrong bytes is not linked into, and its cached validation is
  cleared so the next startup checks it fully.
* Remove leftover production publication staging (``exports/audio-<pack>-<uuid>``)
  only with positive evidence for every file: each regular file has a
  counterpart at the same path in the registered, installed release with
  identical bytes, rehashed (both copies) under the exclusive lock just before
  removal. Staging holding any other file, link or special entry, staging whose
  release never activated, hand-made bundles and user export tickets are retained.

Speech caches (``build-cache/``) are mutable and are not touched. ``plan`` is
read-only and saves the verified plan; ``apply`` requires the reader and all
preparation/export commands to be stopped (exclusive media lock), rechecks
every identity, durably journals each removal before it happens, and is
restartable. ``recover`` finishes an interrupted run, deleting quarantined
copies only after re-verifying the surviving references and restoring anything
it cannot verify. See docs/planning/audio-storage-migration-handoff.md.
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import stat as stat_module
import time
from uuid import uuid4

from .core import contained, digest, file_digest, read_json, write_json_durable
from .maintenance import media_lock

STAGING_EXPORT = re.compile(r"audio-[0-9a-f]{24}-[0-9a-f]{32}")
TEMPORARY_LINK = re.compile(r"\.(?P<name>.+)\.reclaim-(?P<ticket>[0-9a-f]{32})")
SCHEMA = "storage-reclaim-v2"


ABSENT = "not present at apply"  # Receipt reason: staging already gone.


def _identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def _allocated(stat):
    blocks = getattr(stat, "st_blocks", None)
    return stat.st_size if blocks is None else blocks * 512


def _hash(path):
    try:
        return file_digest(path)
    except OSError:
        return None


def _releases(store):
    with store.connect() as db:
        rows = list(db.execute("SELECT release, pack_id FROM releases ORDER BY pack_id, release"))
    for release, pack_id in rows:
        directory = store.packs / pack_id / release
        if directory.is_dir():
            yield release, pack_id, directory


def _staging_inventory(directory, installed):
    """Classify one staging directory; return (files, dirs, reason)."""
    files, dirs = [], []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        mode = path.lstat().st_mode
        if stat_module.S_ISDIR(mode):
            dirs.append(relative)
        elif not stat_module.S_ISREG(mode):
            return None, None, f"contains a link or special file: {relative}"
        else:
            counterpart = installed / relative
            if counterpart.is_symlink() or not counterpart.is_file():
                return None, None, f"holds a file the installed release does not: {relative}"
            files.append(relative)
    return files, dirs, None


def plan_reclaim(store, *, workers=4, report_progress=None):
    """Inventory, verify and plan; changes nothing except saving the plan file."""
    root = store.root
    files = []  # (release, relative path, declared sha, identity)
    retained, findings = [], []
    sums_by_release = {}
    links_by_inode = {}  # (dev, ino) -> (nlink, allocated bytes)

    def note(path):
        stat = path.lstat()
        links_by_inode[(stat.st_dev, stat.st_ino)] = (stat.st_nlink, _allocated(stat))
        return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]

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
                files.append((release, f"packs/{pack_id}/{release}/{relative}", expected, note(path)))
            except (OSError, ValueError) as exc:
                findings.append(dict(release=release, path=relative, issue="missing or invalid file", detail=str(exc)))

    # Verify every distinct inode once against its declared checksum.
    inodes = {}
    for release, path, expected, identity in files:
        inodes.setdefault(tuple(identity[:2]), (path, set()))[1].add(expected)
    total = len(inodes)
    if report_progress:
        report_progress("verify", 0, total)
    verified = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        hashes = executor.map(lambda item: _hash(root / item[1][0]), inodes.items())
        for done, ((key, (path, expected)), actual) in enumerate(zip(inodes.items(), hashes), 1):
            if actual is not None and expected == {actual}:
                verified[key] = actual
            else:
                findings.append(dict(path=path, issue="checksum mismatch", declared=sorted(expected), actual=actual))
            if report_progress and (done % 500 == 0 or done == total):
                report_progress("verify", done, total)

    groups = defaultdict(list)
    for release, path, expected, identity in files:
        groups[expected].append(dict(release=release, path=path, identity=identity))
    links, keepers = [], set()
    for expected, members in sorted(groups.items()):
        good = [m for m in members if verified.get(tuple(m["identity"][:2])) == expected]
        if len({tuple(m["identity"][:2]) for m in good}) < 2:
            continue
        by_inode = defaultdict(list)
        for member in good:
            by_inode[tuple(member["identity"][:2])].append(member)
        # Keep the inode that already has the most names, then the first path.
        keeper = min(by_inode.values(), key=lambda paths: (-len(paths), min(p["path"] for p in paths)))[0]
        keepers.add(tuple(keeper["identity"][:2]))
        for key, paths in sorted(by_inode.items()):
            if key == tuple(keeper["identity"][:2]):
                continue
            if key[0] != keeper["identity"][0]:
                findings.append(dict(path=paths[0]["path"], issue="different device; not linked"))
                continue
            for member in paths:
                links.append(dict(keeper=keeper["path"], keeper_identity=keeper["identity"],
                                  path=member["path"], identity=member["identity"], release=member["release"],
                                  sha256=expected))

    staging = []
    exports = root / "exports"
    candidates = []
    for directory in sorted(exports.iterdir()) if exports.is_dir() else ():
        if not directory.is_dir() or directory.is_symlink() or directory.name.startswith("."):
            continue
        record = dict(path=f"exports/{directory.name}")
        if not STAGING_EXPORT.fullmatch(directory.name):
            retained.append(dict(record, reason="not production publication staging"))
            continue
        try:
            manifest = read_json(directory / "pack.json")
        except (OSError, ValueError) as exc:
            retained.append(dict(record, reason=f"unreadable manifest: {exc}"))
            continue
        release = manifest.get("release")
        installed = sums_by_release.get(release)
        if manifest.get("kind") != "media" or installed is None:
            retained.append(dict(record, release=release,
                                 reason="release was never activated; may hold unpublished audio"))
            continue
        pack_id, installed_sums = installed
        if directory.name.rsplit("-", 1)[0] != pack_id:
            retained.append(dict(record, release=release, reason="staging name does not match its pack"))
            continue
        installed_dir = store.packs / pack_id / release
        try:
            names, dirs, reason = _staging_inventory(directory, installed_dir)
        except OSError as exc:
            names, dirs, reason = None, None, f"unreadable: {exc}"
        if reason:
            retained.append(dict(record, release=release, reason=reason))
            continue
        candidates.append((directory, record, release, pack_id, installed_sums, installed_dir, names, dirs))

    # Hash both copies of every staging file: removal needs positive evidence.
    pairs = [(directory / name, installed_dir / name)
             for directory, _r, _rel, _p, _s, installed_dir, names, _d in candidates for name in names]
    if report_progress:
        report_progress("staging", 0, len(pairs))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        flat = list(executor.map(_hash, [path for pair in pairs for path in pair]))
    digests = {path: flat[i] for i, path in enumerate(path for pair in pairs for path in pair)}
    removed_names = defaultdict(int)  # (dev, ino) -> names this plan removes or replaces
    for item in links:
        removed_names[tuple(item["identity"][:2])] += 1
    for directory, record, release, pack_id, installed_sums, installed_dir, names, dirs in candidates:
        entries, problem = [], None
        for name in names:
            mine, theirs = digests[directory / name], digests[installed_dir / name]
            if mine is None or mine != theirs or installed_sums.get(name, mine) != mine:
                problem = f"differs from the installed release: {name}"
                break
            entries.append(dict(path=name, identity=note(directory / name), sha256=mine))
        if problem:
            retained.append(dict(record, release=release, reason=problem))
            continue
        for entry in entries:
            removed_names[tuple(entry["identity"][:2])] += 1
        staging.append(dict(record, release=release, pack_id=pack_id, files=entries, directories=dirs,
                            bytes=sum(entry["identity"][2] for entry in entries)))
    if report_progress:
        report_progress("staging", len(pairs), len(pairs))

    # Bytes are reclaimable only when every name of an inode is removed or
    # replaced by this plan (and it is not a keeper gaining names).
    reclaimable = sum(links_by_inode[key][1] for key, count in removed_names.items()
                      if key not in keepers and count >= links_by_inode[key][0])
    operations = dict(links=links, staging=staging)
    plan = dict(schema=SCHEMA, root=str(root), created_at=time.time(),
                plan_id=digest(operations), operations=operations,
                summary=dict(release_files=len(files), distinct_files_verified=len(verified),
                             link_operations=len(links),
                             staging_directories=len(staging),
                             staging_logical_bytes=sum(item["bytes"] for item in staging),
                             reclaimable_allocated_bytes=reclaimable,
                             findings=len(findings), retained=len(retained)),
                findings=findings, retained=retained,
                notes=["Read-only preview: nothing has been changed.",
                       "Reclaimable bytes count only inodes whose every name this plan replaces or removes.",
                       "Apply requires the reader and preparation/export commands to be stopped."])
    write_json_durable(store.state / "reclaim-plans" / f"{plan['plan_id']}.json", plan)
    return plan


def _receipt_path(store, ticket):
    return store.state / "reclaim-receipts" / f"{ticket}.json"


def _load_plan(store, plan_id):
    plan_file = store.state / "reclaim-plans" / f"{plan_id}.json"
    if not plan_file.is_file():
        raise ValueError("Unknown reclaim plan; run a fresh preview")
    plan = read_json(plan_file)
    if plan.get("schema") != SCHEMA or digest(plan["operations"]) != plan_id:
        raise ValueError("Reclaim plan is invalid or from an older version; run a fresh preview")
    return plan


def _verify_staging(store, item, directory, *, partial=False):
    """Return None only if every remaining file is a verified duplicate.

    Rehashes both the staging file and its surviving installed counterpart.
    ``partial`` accepts a subset of the planned files (an interrupted delete).
    """
    with store.connect() as db:
        row = db.execute("SELECT pack_id FROM releases WHERE release=?", (item["release"],)).fetchone()
    if row is None or row[0] != item["pack_id"]:
        return "installed release is no longer registered"
    installed = store.packs / item["pack_id"] / item["release"]
    planned = {entry["path"]: entry for entry in item["files"]}
    seen_files, seen_dirs = set(), set()
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        mode = path.lstat().st_mode
        if stat_module.S_ISDIR(mode):
            if relative not in item["directories"]:
                return f"unexpected directory: {relative}"
            seen_dirs.add(relative)
            continue
        entry = planned.get(relative)
        if entry is None or not stat_module.S_ISREG(mode):
            return f"unexpected entry: {relative}"
        identity = _identity(path)
        if identity[1:] != entry["identity"][1:]:
            return f"changed since verification: {relative}"
        counterpart = installed / relative
        if counterpart.is_symlink() or not counterpart.is_file():
            return f"installed copy is missing: {relative}"
        if _hash(path) != entry["sha256"] or _hash(counterpart) != entry["sha256"]:
            return f"bytes no longer match the installed copy: {relative}"
        seen_files.add(relative)
    if not partial and (seen_files != set(planned) or seen_dirs != set(item["directories"])):
        return "changed since verification"
    return None


def recover_reclaim(store):
    """Finish interrupted runs; delete nothing that does not reverify."""
    recovered = []
    receipts, plans = {}, {}

    def plan_for(ticket):
        if ticket not in plans:
            plans[ticket] = None
            path = _receipt_path(store, ticket)
            try:
                receipts[ticket] = read_json(path)
                plans[ticket] = _load_plan(store, receipts[ticket]["plan_id"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return plans[ticket]

    for path in sorted(store.packs.rglob(".*.reclaim-*")):
        match = TEMPORARY_LINK.fullmatch(path.name)
        plan = plan_for(match["ticket"]) if match else None
        relative = path.with_name(match["name"]).relative_to(store.root).as_posix() if match else None
        item = next((op for op in plan["operations"]["links"] if op["path"] == relative), None) if plan else None
        keeper = store.root / item["keeper"] if item else None
        try:
            safe = (item is not None and path.is_file() and not path.is_symlink()
                    and _identity(keeper) == item["keeper_identity"]
                    and _identity(path)[:2] == item["keeper_identity"][:2])
        except OSError:
            safe = False
        if safe:  # Only an extra name of the verified keeper: no bytes are lost.
            path.unlink()
            recovered.append(dict(action="removed temporary link", path=str(path.relative_to(store.root))))
        else:
            recovered.append(dict(action="retained unverified temporary link", path=str(path.relative_to(store.root))))
    exports = store.root / "exports"
    for trash in sorted(exports.glob(".reclaim-trash-*")) if exports.is_dir() else ():
        ticket = trash.name.removeprefix(".reclaim-trash-")
        if not _receipt_path(store, ticket).is_file():
            raise ValueError(f"Unrecognized reclaim staging directory; inspect {trash}")
        plan = plan_for(ticket)
        items = {Path(item["path"]).name: item for item in plan["operations"]["staging"]} if plan else {}
        outcomes = {}
        for entry in sorted(trash.iterdir()):
            item = items.get(entry.name)
            reason = _verify_staging(store, item, entry, partial=True) if item else "not in the reclaim plan"
            if reason is None:
                shutil.rmtree(entry)
                outcomes[entry.name] = "removed"
                recovered.append(dict(action="removed verified staging copy", ticket=ticket, path=entry.name))
            elif not (exports / entry.name).exists():
                entry.rename(exports / entry.name)
                outcomes[entry.name] = "restored"
                recovered.append(dict(action="restored unverified staging", ticket=ticket,
                                      path=f"exports/{entry.name}", reason=reason))
            else:
                recovered.append(dict(action="retained unverified staging", ticket=ticket,
                                      path=str(entry.relative_to(store.root)), reason=reason))
        if not any(trash.iterdir()):
            trash.rmdir()
        receipt = receipts.get(ticket)
        if isinstance(receipt, dict) and outcomes:
            for record in receipt.get("staging", []):
                name = Path(record.get("path", "")).name
                if name in outcomes:
                    record["state"] = outcomes[name]
            receipt["recovered_at"] = time.time()
            write_json_durable(_receipt_path(store, ticket), receipt)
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


def _without_ctime(entries):
    return {path: (mtime, size, ino, mode) for path, mtime, _ctime, size, ino, mode in entries}


def apply_reclaim(store, plan_id, *, report_progress=None):
    with media_lock(store.root, exclusive=True):
        recover_reclaim(store)
        plan = _load_plan(store, plan_id)
        root = store.root
        ticket = uuid4().hex
        receipt = dict(id=ticket, plan_id=plan_id, started_at=time.time(), state="running", phase="link",
                       linked=0, skipped=[], uncertified=[], staging=[], removed_staging=0)
        journal = _receipt_path(store, ticket)
        write_json_durable(journal, receipt)
        _upgrade_fingerprints(store)
        with store.connect() as db:
            stored = dict(db.execute("SELECT release, signature FROM release_validation"))
            pack_of = dict(db.execute("SELECT release, pack_id FROM releases"))
        by_release = defaultdict(list)
        for item in plan["operations"]["links"]:
            by_release[item["release"]].append(item)
        # Stat identity is not evidence of content at the destructive boundary:
        # an in-place rewrite can keep size and restore mtime. Every keeper and
        # target is hashed again here (each keeper inode once per run).
        fresh, damaged, reported = {}, set(), set()

        def keeper_digest(path):
            stat = path.lstat()
            key = (stat.st_dev, stat.st_ino)
            if key not in fresh:
                fresh[key] = _hash(path)
            return fresh[key]

        def mismatch(relative, actual, release_id):
            damaged.add(release_id)
            if relative not in reported:
                reported.add(relative)
                receipt.setdefault("findings", []).append(
                    dict(path=relative, issue="bytes no longer match the declared checksum", actual=actual))
        done = 0
        for release, items in sorted(by_release.items()):
            directory = store.packs / pack_of.get(release, "-") / release
            try:
                before = store._stat_entries(directory)
            except OSError:
                before = None
            # Link only into a release that is exactly what its last full
            # validation certified; otherwise leave it for normal revalidation.
            if before is None or stored.get(release) != store._signature_of(before):
                receipt["uncertified"].append(dict(release=release, reason="changed since its last validation; not linked"))
                receipt["skipped"].extend(dict(path=item["path"], reason="release changed since its last validation")
                                          for item in items)
                continue
            linked = {}
            for item in items:
                done += 1
                keeper, target = root / item["keeper"], root / item["path"]
                try:
                    keeper_now, target_now = _identity(keeper), _identity(target)
                except OSError:
                    receipt["skipped"].append(dict(path=item["path"], reason="file missing"))
                    continue
                if target_now[:2] == keeper_now[:2]:
                    linked[str(target)] = keeper  # Already linked (restarted run).
                    continue
                if keeper_now != item["keeper_identity"] or target_now != item["identity"]:
                    receipt["skipped"].append(dict(path=item["path"], reason="changed since verification"))
                    continue
                actual = keeper_digest(keeper)
                if actual != item["sha256"]:
                    mismatch(item["keeper"], actual, Path(item["keeper"]).parts[2])
                    receipt["skipped"].append(dict(path=item["path"], reason="keeper bytes changed since verification"))
                    continue
                actual = _hash(target)
                if actual != item["sha256"]:
                    mismatch(item["path"], actual, release)
                    receipt["skipped"].append(dict(path=item["path"], reason="bytes changed since verification"))
                    continue
                temporary = target.with_name(f".{target.name}.reclaim-{ticket}")
                try:
                    os.link(keeper, temporary)
                    os.replace(temporary, target)
                except OSError as exc:
                    temporary.unlink(missing_ok=True)
                    receipt["skipped"].append(dict(path=item["path"], reason=str(exc)))
                    continue
                linked[str(target)] = keeper
                receipt["linked"] += 1
                if report_progress and done % 1000 == 0:
                    report_progress("link", done, len(plan["operations"]["links"]))
            # Certify only if every entry is the previously certified one,
            # except the names just replaced by their verified keepers.
            # Replacing a name updates its parent directory's mtime/size only;
            # the directory listing itself is compared entry by entry.
            expected, observed = _without_ctime(before), _without_ctime(after := store._stat_entries(directory))
            for path, keeper in linked.items():
                stat = keeper.lstat()
                expected[path] = (stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_mode)
                parent = str(Path(path).parent)
                if parent in expected and parent in observed:
                    expected[parent] = observed[parent][:2] + expected[parent][2:]
            if observed == expected and release not in damaged:
                store.record_validation(release, directory, signature=store._signature_of(after))
            elif linked:
                receipt["uncertified"].append(dict(release=release, reason="changed during reclaim; left for revalidation"))
        # A release found holding wrong bytes loses its cached validation, so the
        # next startup hashes it fully instead of trusting its stat fingerprint.
        # Nothing is repaired; the damaged file is reported and left in place.
        if damaged:
            with store.connect() as db:
                db.executemany("DELETE FROM release_validation WHERE release=?", [(r,) for r in sorted(damaged)])
            receipt["uncertified"].extend(dict(release=r, reason="bytes no longer match declared checksums; "
                                               "validation cleared for a full check") for r in sorted(damaged))
        receipt["phase"] = "staging"
        write_json_durable(journal, receipt)
        trash = root / "exports" / f".reclaim-trash-{ticket}"
        for item in plan["operations"]["staging"]:
            source = root / item["path"]
            if source.is_symlink() or (source.exists() and not source.is_dir()):
                receipt["skipped"].append(dict(path=item["path"], reason="no longer a staging directory"))
                continue
            if not source.exists():  # e.g. removed by an earlier application.
                receipt["skipped"].append(dict(path=item["path"], reason=ABSENT))
                continue
            reason = _verify_staging(store, item, source)
            if reason:
                receipt["skipped"].append(dict(path=item["path"], reason=reason))
                continue
            record = dict(path=item["path"], state="quarantining")
            receipt["staging"].append(record)
            write_json_durable(journal, receipt)  # Journal before the move.
            trash.mkdir(exist_ok=True)
            source.rename(trash / source.name)
            shutil.rmtree(trash / source.name)
            record["state"] = "removed"
            receipt["removed_staging"] += 1
            write_json_durable(journal, receipt)
        if trash.exists():
            trash.rmdir()
        receipt.update(state="complete", phase="done", finished_at=time.time())
        write_json_durable(journal, receipt)
        return receipt


def usage(root):
    """Logical, unique-inode and allocated bytes, per area and overall.

    * logical: the sum of every name's size (a hard-linked file counts in
      every release holding it);
    * unique: each distinct inode's size once;
    * allocated: each distinct inode's allocated blocks once (sparse files,
      block rounding and filesystem compression make it differ from unique).
    An inode named in two areas is attributed to the first area scanned.
    ``external_names`` counts names of these inodes outside the scanned areas
    (for example another copy of the library); their bytes are still counted.
    """
    root = Path(root)
    seen = {}
    areas = {}
    for area in ("packs", "exports", "build-cache", "state"):
        logical = unique = allocated = 0
        base = root / area
        for path in base.rglob("*") if base.is_dir() else ():
            try:
                stat = path.lstat()
            except OSError:
                continue
            if not stat_module.S_ISREG(stat.st_mode):
                continue
            logical += stat.st_size
            key = (stat.st_dev, stat.st_ino)
            if key in seen:
                seen[key][1] += 1
                continue
            seen[key] = [stat.st_nlink, 1]
            unique += stat.st_size
            allocated += _allocated(stat)
        areas[area] = dict(logical=logical, unique=unique, allocated=allocated)
    return dict(
        logical_bytes={area: values["logical"] for area, values in areas.items()},
        areas=areas,
        logical_total=sum(values["logical"] for values in areas.values()),
        unique_bytes=sum(values["unique"] for values in areas.values()),
        allocated_bytes=sum(values["allocated"] for values in areas.values()),
        external_names=sum(max(0, nlink - names) for nlink, names in seen.values()),
    )
