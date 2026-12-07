"""Immutable pack releases and transactional, live library activation.

Published directories are durable data. SQLite owns only local activation and
historical catalog snapshots; producers never edit a shared registry.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from functools import lru_cache
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from .audio_status import same_transcript
from .core import (
    Conflict,
    canonical,
    checksum,
    contained,
    digest,
    file_digest,
    finite,
    lecture_revision,
    name,
    qualified,
    read_json,
    write_json_durable,
    relative,
    text_digest,
    write_json,
)


@lru_cache(maxsize=256)
def media_digest(path, mtime, ctime, size, inode):
    return file_digest(Path(path))


def recording_id(recording):
    return digest({k: v for k, v in recording.items() if k != "id"})


def validate_catalog(catalog, checksums):
    if not isinstance(catalog, dict) or set(catalog) != {
        "lectures",
        "courses",
        "relationships",
    }:
        raise ValueError("Invalid catalog structure")
    if (
        not isinstance(catalog["lectures"], dict)
        or not isinstance(catalog["courses"], dict)
        or not isinstance(catalog["relationships"], list)
    ):
        raise ValueError("Invalid catalog records")
    for key, row in catalog["lectures"].items():
        qualified(key)
        if (
            row.get("id") != key
            or not isinstance(row.get("title"), str)
            or not isinstance(row.get("transcript"), str)
        ):
            raise ValueError("Invalid lecture record")
        if text_digest(row["transcript"]) != row.get(
            "spoken_sha256"
        ) or lecture_revision(row) != row.get("revision"):
            raise ValueError(f"Lecture revision mismatch: {key}")
        for recording in row.get("recordings", []):
            validate_recording(recording, row, checksums)
    for key, course in catalog["courses"].items():
        qualified(key)
        if (
            course.get("id") != key
            or not isinstance(course.get("title"), str)
            or not isinstance(course.get("lectures"), list)
        ):
            raise ValueError("Invalid course record")
        if len(set(course["lectures"])) != len(course["lectures"]):
            raise ValueError("Duplicate course member")
        for lecture_id in course["lectures"]:
            qualified(lecture_id)  # Other packs may supply optional course steps.
    for relation in catalog["relationships"]:
        qualified(relation["from"])
        qualified(relation["to"])
        if relation["type"] not in {
            "hard_depends_on",
            "soft_depends_on",
            "expands_on",
            "original_parent",
            "alternative_presentation",
            "related_to",
            "listening_next",
            "proof_depends_on",
            "historical_influence",
        }:
            raise ValueError("Unknown relationship type")


def validate_recording(recording, row, checksums):
    name(recording["variant"])
    checksum(recording["recipe"])
    if not same_transcript(row, recording) or recording.get(
        "id"
    ) != recording_id(recording):
        raise ValueError("Recording does not match its speech or artifact identity")
    pages, segments = recording["pages"], recording["segments"]
    if (
        not isinstance(pages, list)
        or not pages
        or not all(isinstance(p, str) and p for p in pages)
    ):
        raise ValueError("Recording requires speech page text")
    if " ".join(" ".join(pages).split()) != " ".join(row["transcript"].split()):
        raise ValueError("Recording pages do not cover the canonical transcript")
    indexes = []
    for segment in segments:
        index = segment["index"]
        if (
            isinstance(index, bool)
            or not isinstance(index, int)
            or not 0 <= index < len(pages)
        ):
            raise ValueError("Invalid segment index")
        indexes.append(index)
        path = relative(segment["path"])
        if checksums.get(path) != checksum(segment["sha256"]):
            raise ValueError("Recording checksum not present in pack")
        finite(segment["duration"], 0.001)
        if segment["media_type"] not in {
            "audio/mpeg",
            "audio/wav",
            "audio/ogg",
            "audio/mp4",
        }:
            raise ValueError("Unsupported recording media type")
        timing = segment.get("timings")
        if timing is not None and not isinstance(timing, dict):
            raise ValueError("Invalid timing record")
    if indexes != sorted(set(indexes)):
        raise ValueError("Duplicate or unordered segments")
    if not isinstance(recording.get("complete"), bool) or recording["complete"] != (
        indexes == list(range(len(pages)))
    ):
        raise ValueError("Incorrect recording completeness")


def load_release(directory):
    directory = Path(directory).resolve()
    manifest = read_json(contained(directory, "pack.json"))
    sums = read_json(contained(directory, "checksums.json"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported pack schema version")
    if manifest.get("kind", "source") not in {"source", "media"}:
        raise ValueError("Unsupported pack kind")
    name(manifest["id"])
    if manifest.get("parent") is not None:
        checksum(manifest["parent"])
    for key, release in manifest.get("dependencies", {}).items():
        name(key)
        checksum(release)
    if not isinstance(sums, dict) or not sums or "catalog.json" not in sums:
        raise ValueError("Missing checksum index")
    for path, expected in sums.items():
        checksum(expected)
        if file_digest(contained(directory, path)) != expected:
            raise ValueError(f"Checksum mismatch: {path}")
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError("Pack symlinks are not supported")
    # Side notes and unrelated files do not invalidate declared playable media.
    # Only indexed payloads participate in the release identity and serving API.
    identity = {k: v for k, v in manifest.items() if k != "release"}
    if digest({"manifest": identity, "checksums": sums}) != manifest.get("release"):
        raise ValueError("Pack release digest mismatch")
    catalog = read_json(directory / "catalog.json")
    validate_catalog(catalog, sums)
    for key in catalog["lectures"]:
        if key.split(":")[0] not in manifest.get("namespaces", []):
            raise ValueError("Lecture namespace not declared")
    return dict(manifest=manifest, catalog=catalog, directory=directory, checksums=sums)


def place_file(source, target, link_from=()):
    """Copy ``source``, or hard-link it when it lies in an immutable release.

    ``link_from`` names release directories whose files are never rewritten in
    place. Mutable speech caches are always copied, so later cache writes or
    clearing cannot affect published bytes. Falls back to a copy when a link
    is impossible (another filesystem, link limits, permissions).
    """
    source = Path(source)
    if link_from and not source.is_symlink():
        resolved = source.resolve()
        if any(resolved.is_relative_to(Path(root).resolve()) for root in link_from):
            try:
                os.link(resolved, target)
                return "linked"
            except OSError:
                pass
    shutil.copyfile(source, target)
    return "copied"


def export_release(
    pack, destination, *, parent=None, dependencies=None, media=None, kind="source", link_from=()
):
    """Export a source pack plus explicitly selected recordings; never scan caches."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".export-", dir=destination.parent
    ) as temporary:
        stage = Path(temporary) / "release"
        stage.mkdir()
        catalog = dict(
            lectures=deepcopy(pack["lectures"]),
            courses=deepcopy(pack["courses"]),
            relationships=deepcopy(pack.get("relationships", [])),
        )
        for row in catalog["lectures"].values():
            row.pop("origin", None)
            row.pop("url", None)
            row["recordings"] = []
        for item in media or []:
            lecture_id, recording, files = item
            if lecture_id not in catalog["lectures"]:
                raise ValueError("Recording refers to a lecture outside this pack")
            catalog["lectures"][lecture_id]["recordings"].append(deepcopy(recording))
            for path, source in files.items():
                target = contained(stage, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if file_digest(target) != file_digest(source):
                        raise Conflict(
                            "Two recordings claim different bytes for the same path"
                        )
                else:
                    place_file(source, target, link_from)
        for path, data in pack.get("extra_files", {}).items():
            target = contained(stage, path)
            if target.exists():
                raise Conflict("Duplicate extra file")
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, Path):
                shutil.copyfile(data, target)
            else:
                target.write_bytes(data)
        write_json(stage / "catalog.json", catalog)
        sums = {
            p.relative_to(stage).as_posix(): file_digest(p)
            for p in sorted(stage.rglob("*"))
            if p.is_file()
        }
        if kind not in {"source", "media"}:
            raise ValueError("Unknown pack kind")
        manifest = dict(
            schema_version=1,
            id=name(pack["id"]),
            title=pack["title"],
            parent=parent,
            kind=kind,
            namespaces=sorted({key.split(":")[0] for key in catalog["lectures"]}),
            dependencies=dependencies or {},
        )
        manifest["release"] = digest({"manifest": manifest, "checksums": sums})
        write_json(stage / "checksums.json", sums)
        write_json(stage / "pack.json", manifest)
        load_release(stage)
        stage.rename(destination)
    return manifest


def archive_release(directory, destination):
    load_release(directory)
    with ZipFile(
        destination, "x", compression=ZIP_DEFLATED, allowZip64=True
    ) as archive:
        for path in sorted(Path(directory).rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory).as_posix())


def unpack_archive(archive_path, destination, *, max_bytes=100 * 1024**3):
    """Only extract indexed regular files to staging; never overlay a repository."""
    with ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = set()
        total = 0
        for entry in entries:
            path = entry.filename.rstrip("/")
            relative(path)
            if path in names:
                raise ValueError("Duplicate archive entry")
            names.add(path)
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode) or (
                stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))
            ):
                raise ValueError("Archive entries must be regular files or directories")
            total += entry.file_size
            if total > max_bytes:
                raise ValueError("Pack exceeds extraction size limit")
        if total > shutil.disk_usage(Path(destination).parent).free:
            raise ValueError("Insufficient disk space for pack")
        for entry in entries:
            target = contained(destination, entry.filename.rstrip("/"))
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
    return load_release(destination)


# Explicit discard intent for a reading: its source pack and dependent media
# pack, recorded by ``remove_many(..., discard=...)`` in the deselection
# transaction and cleared by ``activate_install`` when either pack is selected
# again. Garbage collection treats a record as intent only while it exists.
DISCARDS = """CREATE TABLE IF NOT EXISTS custom_discards (
    lecture_id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, media_pack_id TEXT NOT NULL,
    discarded_at REAL NOT NULL)"""


class PackStore:
    def __init__(
        self, root, *, discovery_roots=(), interval=2.0, pins=None, excluded=(), discover=True
    ):
        self.root = Path(root).resolve()
        self.packs = self.root / "packs"
        self.state = self.root / "state"
        self.packs.mkdir(parents=True, exist_ok=True)
        self.state.mkdir(parents=True, exist_ok=True)
        self.database = self.state / "catalog.sqlite3"
        self.discovery_roots = [
            self.packs,
            *(Path(p).resolve() for p in discovery_roots),
        ]
        self.interval = interval
        self.discover = discover
        self.pins = {name(k): checksum(v) for k, v in (pins or {}).items()}
        self.excluded = {name(k) for k in excluded}
        self._last_scan = -float("inf")
        self._lock = threading.RLock()  # Snapshot cache.
        # Discovery has its own lock, always taken before (never inside) the
        # snapshot lock, so reads are not blocked behind a filesystem scan.
        self._reconcile_lock = threading.RLock()
        # Ordinary reads discover new filesystem candidates themselves. A server
        # with a background reconciliation loop turns this off so that no
        # interactive request pays for discovery and validation.
        self.reconcile_on_read = True
        # Parsed catalogs by release. Releases are immutable, so a catalog is
        # parsed once while active rather than on every recomposition.
        self._parsed = {}
        self._validated = {}
        self._media_segments = lru_cache(maxsize=8)(self._load_media_segments)
        self.errors = []
        self.recovered_activations = []
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS selections (
                    pack_id TEXT PRIMARY KEY, release TEXT NOT NULL, enabled INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS releases (
                    release TEXT PRIMARY KEY, pack_id TEXT NOT NULL, directory TEXT NOT NULL,
                    manifest TEXT NOT NULL, catalog TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS release_aliases (
                    original TEXT PRIMARY KEY, replacement TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS release_validation (release TEXT PRIMARY KEY, signature TEXT NOT NULL);
            """)
            db.execute(DISCARDS)

    @contextmanager
    def connect(self, *, timeout=30):
        db = sqlite3.connect(self.database, timeout=timeout)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def active(self, db=None):
        if db is None:
            with self.connect() as connection:
                return self.active(connection)
        return [
            self.release_row(r)
            for r in db.execute("""SELECT r.* FROM releases r JOIN selections s
                ON r.release=s.release WHERE s.enabled=1 ORDER BY r.pack_id""")
        ]

    def release_row(self, row):
        # Library roots can move between machines or be restored from backup.
        # Pack identity, rather than an old machine's absolute path, owns lookup.
        row = dict(row)
        name(row["pack_id"])
        checksum(row["release"])
        row["directory"] = str(self.packs / row["pack_id"] / row["release"])
        return row

    def _catalog(self, row, read_catalog):
        """The parsed catalog of an immutable release (shared; never mutated)."""
        release = row["release"]
        catalog = self._parsed.get(release)
        if catalog is None:
            catalog = json.loads(read_catalog(release) if read_catalog else row["catalog"])
            for lecture in catalog["lectures"].values():
                lecture["origin"] = {"pack": row["pack_id"], "release": release}
                for rec in lecture.get("recordings", []):
                    rec["_release"] = release
            self._parsed[release] = catalog
        return catalog

    def _compose_selected(self, db):
        """Validate the current selections (inside the caller's transaction)."""
        rows = list(db.execute("""SELECT r.release,r.pack_id,r.manifest FROM releases r
            JOIN selections s ON r.release=s.release WHERE s.enabled=1 ORDER BY r.pack_id"""))
        return self.compose(rows, read_catalog=lambda release: db.execute(
            "SELECT catalog FROM releases WHERE release=?", (release,)).fetchone()[0])

    def compose(self, rows, *, read_catalog=None):
        result = dict(
            lectures={},
            courses={},
            relationships=[],
            packs=[],
            media_revisions={},
            conflicts=[],
        )
        active_releases = {r["pack_id"]: r["release"] for r in rows}
        media_packs = set()
        source_ids = set()
        ambiguous_media = set()
        media_courses, media_relationships = {}, []
        for row in sorted(
            rows, key=lambda r: json.loads(r["manifest"]).get("kind") == "media"
        ):
            manifest = json.loads(row["manifest"])
            catalog = self._catalog(row, read_catalog)
            is_media = manifest.get("kind") == "media"
            if is_media:
                media_packs.add(row["pack_id"])
            for key, expected in manifest.get("dependencies", {}).items():
                if active_releases.get(key) != expected:
                    raise Conflict(f"Missing required pack release: {key}:{expected}")
            result["packs"].append(manifest)
            for key, lecture in catalog["lectures"].items():
                if is_media:
                    result["media_revisions"].setdefault(key, []).append(lecture)
                    if key in ambiguous_media:
                        continue
                previous = result["lectures"].get(key)
                if previous and previous["revision"] != lecture["revision"]:
                    if is_media:
                        if not same_transcript(previous, lecture):
                            if key not in source_ids:
                                ambiguous_media.add(key)
                                result["lectures"].pop(key)
                            continue  # Retained old audio is not the revised lecture.
                    else:
                        raise Conflict(f"Conflicting lecture revision: {key}")
                if previous:
                    by_id = {r["id"]: r for r in previous["recordings"]}
                    by_id.update({r["id"]: r for r in lecture["recordings"]})
                    previous["recordings"] = list(by_id.values())
                else:
                    result["lectures"][key] = dict(lecture)  # Merging edits the copy.
                if not is_media:
                    source_ids.add(key)
            for key, course in catalog["courses"].items():
                if key in result["courses"] and result["courses"][key] != course:
                    raise Conflict(f"Conflicting course: {key}")
                result["courses"][key] = course
            result["relationships"].extend(catalog["relationships"])
            if is_media:
                media_courses.update(catalog["courses"])
                media_relationships.extend(catalog["relationships"])
        result["conflicts"] = sorted(ambiguous_media)
        identities = {}
        for key, row in result["lectures"].items():
            for alias in [key, *row.get("aliases", [])]:
                qualified(alias)
                if alias in identities and identities[alias] != key:
                    raise Conflict(f"Conflicting lecture alias: {alias}")
                identities[alias] = key
        result["generation"] = digest(sorted(active_releases.items()))
        # The effective authored content, unchanged when only published audio
        # changes. A source release fixes its content; media packs count for
        # what they contribute: lectures no source provides (by authored
        # revision, which excludes recordings), courses, relationships and
        # lectures withheld as ambiguous. Standalone media packs therefore
        # change it when installed or removed; a publication does not.
        result["content_generation"] = digest({
            "sources": sorted((pack, release) for pack, release in active_releases.items()
                              if pack not in media_packs),
            "media_lectures": sorted((key, row["revision"]) for key, row in result["lectures"].items()
                                     if key not in source_ids),
            "media_courses": sorted(media_courses.items()),
            "media_relationships": media_relationships,
            "conflicts": result["conflicts"],
        })
        return result

    def _write_lock(self, db):
        """Diagnostic export only. SQLite transactions are the activation authority."""
        active = db.execute("SELECT pack_id, release FROM selections WHERE enabled=1 ORDER BY pack_id").fetchall()
        temporary = self.root / (".library-lock-" + uuid4().hex)
        try:
            write_json(
                temporary,
                {
                    "schema_version": 1,
                    "packs": {r["pack_id"]: r["release"] for r in active},
                },
            )
            os.replace(temporary, self.root / "library.lock.json")
        finally:
            temporary.unlink(missing_ok=True)

    def install(self, source, *, expected=None):
        with self.stage_install(source) as release:
            return self.activate_install(release, expected=expected)

    @contextmanager
    def stage_install(self, source, *, move=False):
        """Prepare complete bytes in a hidden directory, without activating them.

        ``move`` is for a caller-owned, disposable export (production
        publication): it is renamed into staging instead of copied, and is
        consumed whether or not activation follows. User-supplied packs are
        always copied and left untouched.
        """
        source = Path(source).resolve()
        if source.is_file():
            with tempfile.TemporaryDirectory(
                prefix=".import-", dir=self.root
            ) as temporary:
                unpack_archive(source, Path(temporary) / "release")
                with self.stage_install(Path(temporary) / "release") as release:
                    yield release
                return
        release = load_release(source)
        manifest = release["manifest"]
        pack_id, revision = manifest["id"], manifest["release"]
        destination = self.packs / pack_id / revision
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source != destination:
            with tempfile.TemporaryDirectory(
                prefix=".install-", dir=self.root
            ) as temporary:
                staged = Path(temporary) / "release"
                try:
                    if not move:
                        raise OSError
                    source.rename(staged)
                except OSError:
                    shutil.copytree(source, staged, symlinks=True)
                yield load_release(staged)  # Detect edits while copying.
        else:
            yield release

    def activate_install(self, release, *, expected=None):
        """Publish already staged bytes and commit the selected release.

        Failure semantics: the release is activated exactly when this commits.
        Staged bytes enter the discoverable pack tree only inside the write
        transaction and under an activation marker. On an error before the
        commit they are moved back to the caller's staging; if the process dies
        instead, discovery ignores the marked directory and
        ``recover_activations`` quarantines it. A failed activation therefore
        never becomes active later.
        """
        manifest = release["manifest"]
        pack_id, revision = manifest["id"], manifest["release"]
        destination = self.packs / pack_id / revision
        staged = Path(release["directory"])
        marker, moved = None, False
        try:
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                # Check dependencies under the same write transaction as activation,
                # before moving staged bytes into the discoverable pack tree.
                for dependency, required in manifest.get("dependencies", {}).items():
                    selected = db.execute(
                        "SELECT release,enabled FROM selections WHERE pack_id=?", (dependency,)
                    ).fetchone()
                    if not selected or not selected["enabled"] or selected["release"] != required:
                        raise Conflict(f"Missing required pack release: {dependency}:{required}")
                previous = db.execute(
                    "SELECT * FROM selections WHERE pack_id=?", (pack_id,)
                ).fetchone()
                if previous and previous["release"] != revision:
                    base = expected if expected is not None else manifest.get("parent")
                    if base != previous["release"]:
                        raise Conflict(
                            f"Stale update to {pack_id}; expected base {previous['release']}"
                        )
                elif expected is not None and previous is None:
                    raise Conflict("Expected base pack is not installed")
                # Narrow admission check for newly registered data only. Do not
                # retrofit validation rules onto already registered releases.
                if db.execute("SELECT 1 FROM releases WHERE release=?", (revision,)).fetchone() is None:
                    for key, row in release["catalog"]["lectures"].items():
                        for field in ("metadata", "sources"):
                            if field in row and not isinstance(row[field], dict):
                                raise ValueError(f"{key}: {field} must be an object")
                db.execute(
                    "INSERT OR IGNORE INTO releases VALUES (?,?,?,?,?)",
                    (
                        revision,
                        pack_id,
                        str(destination),
                        canonical(manifest).decode(),
                        canonical(release["catalog"]).decode(),
                    ),
                )
                db.execute(
                    "INSERT OR REPLACE INTO selections VALUES (?,?,1)", (pack_id, revision)
                )
                # Restoring either pack of a discarded reading withdraws the
                # discard: a later ordinary deactivation is not a discard.
                db.execute("DELETE FROM custom_discards WHERE pack_id=? OR media_pack_id=?",
                           (pack_id, pack_id))
                self._compose_selected(db)  # Any conflict rolls back this activation.
                # Only publish the staged directory after all selection/compose
                # conflicts have been checked. Otherwise rejected releases become
                # discoverable as independent filesystem candidates.
                if staged != destination:
                    if destination.exists():
                        if load_release(destination)["manifest"]["release"] != revision:
                            raise Conflict(f"Unexpected directory at {destination}")
                    else:
                        marker = self._activation_marker(pack_id, revision)
                        write_json_durable(marker, {"release": revision, "started_at": time.time()})
                        staged.rename(destination)
                        moved = True
                self._write_lock(db)
                db.execute("INSERT OR REPLACE INTO release_validation VALUES (?,?)",
                           (revision, self._directory_signature(destination)))
            moved = False  # Committed: the release is active.
        except BaseException:
            if moved:
                try:
                    destination.rename(staged)
                except OSError:
                    marker = None  # Keep the marker; recovery quarantines the directory.
            raise
        finally:
            if marker is not None:
                marker.unlink(missing_ok=True)
        return manifest

    def _activation_marker(self, pack_id, revision):
        return self.packs / pack_id / f".{revision}.activating"

    def recover_activations(self, *, timeout=0.1):
        """Resolve activation markers left by a process that died mid-activation.

        A marked release that is registered committed: drop the marker. One that
        is not registered never activated: move it out of the pack tree to
        ``recovered-activations/`` (retained for the operator, never deleted).
        Runs under the activation write lock; if an activation is in flight the
        markers are left for a later pass and discovery keeps ignoring them.
        """
        markers = sorted(self.packs.glob("*/.*.activating"))
        if not markers:
            return []
        recovered = []
        try:
            with self.connect(timeout=timeout) as db:
                db.execute("BEGIN IMMEDIATE")
                for marker in markers:
                    revision = marker.name[1:-len(".activating")]
                    directory = marker.parent / revision
                    registered = db.execute(
                        "SELECT 1 FROM releases WHERE release=?", (revision,)
                    ).fetchone()
                    if directory.exists() and not registered:
                        quarantine = self.root / "recovered-activations" / f"{revision}-{uuid4().hex[:8]}"
                        quarantine.parent.mkdir(parents=True, exist_ok=True)
                        directory.rename(quarantine)
                        recovered.append(dict(action="quarantined uncommitted activation", release=revision,
                                              path=str(quarantine.relative_to(self.root))))
                    else:
                        recovered.append(dict(action="cleared activation marker", release=revision))
                    marker.unlink(missing_ok=True)
        except sqlite3.OperationalError:
            return []  # An activation holds the lock; retry on a later pass.
        return recovered

    def remove(self, pack_id):
        self.remove_many([pack_id])

    def remove_many(self, pack_ids, *, discard=None):
        """Deselect packs together; optionally record explicit discard intent.

        ``discard`` (lecture_id, pack_id, media_pack_id) is written in the same
        transaction, so a reading is never deselected-and-discarded by halves.
        """
        # A source and its dependent releases can be retired atomically.
        ids = [(name(pack_id),) for pack_id in dict.fromkeys(pack_ids)]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # A discard record whose source is still selected was withdrawn by a
            # restore (one made before activation cleared discard intent): an
            # ordinary deactivation now must not revive it.
            db.executemany("""DELETE FROM custom_discards WHERE (pack_id=?1 OR media_pack_id=?1)
                              AND pack_id IN (SELECT pack_id FROM selections WHERE enabled=1)""", ids)
            db.executemany("UPDATE selections SET enabled=0 WHERE pack_id=?", ids)
            if discard is not None:
                db.execute("INSERT OR REPLACE INTO custom_discards VALUES (?,?,?,?)",
                           (discard["lecture_id"], discard["pack_id"], discard["media_pack_id"], time.time()))
            self._compose_selected(db)
            self._write_lock(db)
        # Immutable releases remain readable for active players and feedback.

    @staticmethod
    def _directory_signatures(directory):
        """Stat-based release fingerprints: (current, legacy).

        The current ``v2:`` form omits ctime. Adding a hard link to an
        immutable file elsewhere (incremental publication, deduplication)
        changes only the shared inode's ctime and link count, so it must not
        force a full checksum revalidation of every release sharing it. Path,
        size, mtime, inode and mode still detect replaced or rewritten files.
        The legacy form (with ctime) recognizes signatures recorded earlier.
        """
        entries = PackStore._stat_entries(directory)
        return PackStore._signature_of(entries), digest(entries)

    @staticmethod
    def _stat_entries(directory):
        return [(str(p), s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino, s.st_mode)
                for p in sorted(Path(directory).rglob("*")) for s in [p.lstat()]]

    @staticmethod
    def _signature_of(entries):
        """The current fingerprint of ``_directory_signatures`` stat entries."""
        return "v2:" + digest([(path, mtime, size, ino, mode) for path, mtime, _ctime, size, ino, mode in entries])

    @classmethod
    def _directory_signature(cls, directory):
        return cls._directory_signatures(directory)[0]

    def record_validation(self, release_id, directory, *, signature=None):
        """Record a fully verified release's stat fingerprint.

        Only callers that have verified every file the fingerprint covers may
        pass ``signature``; it then certifies exactly those observed entries.
        """
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO release_validation SELECT release,? FROM releases WHERE release=?",
                       (signature or self._directory_signature(directory), release_id))

    def _candidate(self, directory):
        signature, legacy = self._directory_signatures(directory)
        key = str(directory)
        if key not in self._validated or self._validated[key][0] != signature:
            cached = None
            with self.connect() as db:
                registered = db.execute("""SELECT r.*, v.signature AS validated FROM releases r JOIN release_validation v
                    ON r.release=v.release WHERE r.release=? AND v.signature IN (?,?)""",
                    (Path(directory).name, signature, legacy)).fetchone()
                if registered and Path(directory).resolve() == Path(self.release_row(registered)["directory"]):
                    cached = dict(manifest=json.loads(registered["manifest"]), catalog=json.loads(registered["catalog"]),
                                  directory=Path(directory), checksums=read_json(Path(directory) / "checksums.json"))
                    if registered["validated"] != signature:
                        # Upgrade an unchanged legacy fingerprint without rehashing.
                        db.execute("UPDATE release_validation SET signature=? WHERE release=?",
                                   (signature, registered["release"]))
            if cached is None:
                cached = load_release(directory)
                with self.connect() as db:
                    db.execute("INSERT OR REPLACE INTO release_validation SELECT release,? FROM releases WHERE release=?",
                               (signature, cached["manifest"]["release"]))
            self._validated[key] = signature, cached
        return self._validated[key][1]

    def reconcile(self, *, force=False):
        with self._reconcile_lock:
            now = time.monotonic()
            if not force and now - self._last_scan < self.interval:
                return
            self._last_scan = now
            errors, candidates = [], {}
            self.recovered_activations += self.recover_activations()
            for root in self.discovery_roots:
                # Fixed supported depths; never descend into arbitrary media trees.
                paths = [
                    root / "pack.json",
                    *root.glob("*/pack.json"),
                    *root.glob("*/*/pack.json"),
                ]
                for path in paths:
                    if not path.is_file() or any(
                        p.startswith(".") for p in path.relative_to(root).parts
                    ):
                        continue
                    if path.parent.with_name(f".{path.parent.name}.activating").exists():
                        continue  # Mid-activation, or awaiting recovery: never a candidate.
                    try:
                        release = self._candidate(path.parent)
                        candidates.setdefault(release["manifest"]["id"], {})[
                            release["manifest"]["release"]
                        ] = release
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        errors.append(f"{path.parent.name}: {exc}")
            for pack_id, releases in candidates.items():
                if pack_id in self.excluded:
                    with self.connect() as db:
                        selected = db.execute(
                            "SELECT enabled FROM selections WHERE pack_id=?", (pack_id,)
                        ).fetchone()
                    if selected and selected["enabled"]:
                        try:
                            self.remove(pack_id)
                        except Conflict as exc:
                            errors.append(f"{pack_id}: {exc}")
                    continue
                while True:
                    with self.connect() as db:
                        previous = db.execute(
                            "SELECT * FROM selections WHERE pack_id=?", (pack_id,)
                        ).fetchone()
                    if previous and not previous["enabled"]:
                        break
                    current = previous["release"] if previous else None
                    if pack_id in self.pins:
                        pinned = self.pins[pack_id]
                        if current == pinned:
                            break
                        if pinned not in releases:
                            errors.append(f"{pack_id}: pinned release is not available")
                            break
                        try:
                            self.install(
                                releases[pinned]["directory"], expected=current
                            )
                        except (OSError, ValueError) as exc:
                            errors.append(f"{pack_id}: {exc}")
                        break
                    eligible = [
                        r
                        for rev, r in releases.items()
                        if rev != current
                        and (
                            r["manifest"].get("parent") == current
                            if current
                            else r["manifest"].get("parent") not in releases
                        )
                    ]
                    if len(eligible) > 1:
                        errors.append(
                            f"{pack_id}: competing releases; explicit merge/selection required"
                        )
                        break
                    if not eligible:
                        break
                    try:
                        self.install(eligible[0]["directory"])
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        errors.append(f"{pack_id}: {exc}")
                        break
            self.errors = errors

    def snapshot(self, *, copy=True):
        if self.discover and self.reconcile_on_read:
            self.reconcile()
        with self._lock:
            with self.connect() as db:
                key = tuple(tuple(row) for row in db.execute("SELECT pack_id,release FROM selections WHERE enabled=1 ORDER BY pack_id"))
            if key != getattr(self, "_snapshot_key", None):
                with self.connect() as db:
                    # Hold one read snapshot across the manifest and catalog
                    # queries while other processes can publish new releases.
                    db.execute("BEGIN")
                    rows = list(db.execute("""SELECT r.release,r.pack_id,r.manifest FROM releases r
                        JOIN selections s ON r.release=s.release WHERE s.enabled=1 ORDER BY r.pack_id"""))

                    def read_catalog(release):
                        return db.execute("SELECT catalog FROM releases WHERE release=?", (release,)).fetchone()[0]

                    self._snapshot_cache = self.compose(rows, read_catalog=read_catalog)
                    self._snapshot_key = tuple((row["pack_id"], row["release"]) for row in rows)
                active = {row["release"] for row in rows}
                for release in [r for r in self._parsed if r not in active]:
                    self._parsed.pop(release, None)
            return deepcopy(self._snapshot_cache) if copy else self._snapshot_cache

    def _lookup_release(self, release_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM releases WHERE release=?", (release_id,)
            ).fetchone()
            if row is None:
                row = db.execute(
                    """SELECT r.* FROM release_aliases a
                       JOIN releases r ON r.release=a.replacement WHERE a.original=?""",
                    (release_id,),
                ).fetchone()
        if row is None:
            raise KeyError("Unknown release")
        return self.release_row(row)

    def historical(self, release_id, lecture_id):
        checksum(release_id)
        qualified(lecture_id)
        row = self._lookup_release(release_id)
        lecture = json.loads(row["catalog"])["lectures"][lecture_id]
        return lecture, Path(row["directory"])

    def media_file(self, release_id, recording_id, index, *, allow_changed=False, allowed_lectures=None):
        checksum(release_id)
        checksum(recording_id)
        # Resolve aliases and removals on each request. The release identity
        # makes the decoded index reusable while it stays registered.
        with self.connect() as db:
            row = db.execute("SELECT release,pack_id FROM releases WHERE release=?", (release_id,)).fetchone()
            if row is None:
                row = db.execute("""SELECT r.release,r.pack_id FROM release_aliases a
                    JOIN releases r ON r.release=a.replacement WHERE a.original=?""", (release_id,)).fetchone()
        if row is None:
            raise KeyError("Unknown release")
        row = self.release_row(row)
        entry = self._media_segments(row["release"]).get((recording_id, index))
        if entry is None:
            raise KeyError("Unknown recording or block")
        segment, owners = entry
        if allowed_lectures is not None and owners.isdisjoint(allowed_lectures):
            raise KeyError("Unknown recording or block")
        path = contained(row["directory"], segment["path"])
        stamp = path.stat()
        actual = media_digest(str(path), stamp.st_mtime_ns, stamp.st_ctime_ns, stamp.st_size, stamp.st_ino)
        segment = deepcopy(segment)
        if actual != segment["sha256"]:
            if not allow_changed:
                raise ValueError("Published recording bytes changed; refusing an obsolete immutable URL")
            segment.update(sha256=actual, playback_warning="Stored audio differs from its published checksum. Playback is continuing with the available file.")
        return path, segment

    def _load_media_segments(self, release_id):
        row = self._lookup_release(release_id)
        catalog = json.loads(row["catalog"])
        index = {}
        for key, lecture in catalog["lectures"].items():
            for recording in lecture.get("recordings", []):
                for segment in recording["segments"]:
                    address = recording["id"], segment["index"]
                    # Identical recordings may be referenced by more than one
                    # lecture. Keep ownership alongside the immutable segment.
                    owners = index[address][1] if address in index else set()
                    owners.add(key)
                    index[address] = segment, owners
        return index
