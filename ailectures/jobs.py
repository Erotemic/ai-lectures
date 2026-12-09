"""Durable preparation requests and cross-process worker leases.

Only explicit preparation requests enter this queue. Backend configuration and
speech snapshots stay in ignored local state, outside portable content packs.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .core import canonical, checksum, digest
from .audio_status import render_target


class JobStore:
    def __init__(self, directory):
        self.database = Path(directory) / "production.sqlite3"
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, specification TEXT NOT NULL,
                state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                retry_at REAL NOT NULL DEFAULT 0, owner TEXT, lease_until REAL,
                published TEXT, error TEXT, inventory TEXT,
                created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS cache_epochs (scope TEXT PRIMARY KEY, epoch TEXT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS jobs_by_state ON jobs(state)")
            db.execute("""CREATE INDEX IF NOT EXISTS jobs_by_speech ON jobs(
                json_extract(specification, '$.row.id'),
                json_extract(specification, '$.row.spoken_sha256'))""")
            if "requested_blocks" not in {
                row[1] for row in db.execute("PRAGMA table_info(jobs)")
            }:
                db.execute("ALTER TABLE jobs ADD COLUMN requested_blocks TEXT")
            if "replacement_id" not in {row[1] for row in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN replacement_id TEXT")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def decode(row):
        result = dict(row)
        result["specification"] = json.loads(result["specification"])
        result["inventory"] = (
            json.loads(result["inventory"]) if result["inventory"] else None
        )
        result["requested_blocks"] = (
            json.loads(result["requested_blocks"])
            if result["requested_blocks"] is not None
            else None
        )
        return result

    def get(self, job_id):
        checksum(job_id)
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError("Unknown preparation job")
        return self.decode(row)

    def list(self, lecture_id=None):
        with self.connect() as db:
            where = (
                " WHERE json_extract(specification, '$.row.id')=?" if lecture_id else ""
            )
            return [
                self.decode(row)
                for row in db.execute(
                    "SELECT * FROM jobs" + where + " ORDER BY created_at,id",
                    (lecture_id,) if lecture_id else (),
                )
            ]

    FINISHED = ("ready", "cancelled", "replaced")

    def list_current(self):
        """Jobs that are not finished: active ones and those needing attention."""
        with self.connect() as db:
            return [self.decode(row) for row in db.execute(
                "SELECT * FROM jobs WHERE state NOT IN ('ready','cancelled','replaced','cleared') ORDER BY created_at,id")]

    def list_finished(self, limit, offset=0):
        """The newest finished jobs, decoding only the requested page."""
        with self.connect() as db:
            total = db.execute("SELECT count(*) FROM jobs WHERE state IN ('ready','cancelled','replaced')").fetchone()[0]
            ids = [row[0] for row in db.execute(
                "SELECT id FROM jobs WHERE state IN ('ready','cancelled','replaced') ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                (limit, offset))] if limit else []
            rows = {row["id"]: self.decode(row) for row in db.execute(
                f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
        return [rows[job_id] for job_id in ids if job_id in rows], total

    def active_audio(self):
        """Read queue coverage without loading transcripts or block inventories."""
        with self.connect() as db:
            rows = db.execute(
                """SELECT id, state, requested_blocks,
                          json_extract(specification, '$.row.id') AS lecture_id,
                          json_extract(specification, '$.row.spoken_sha256') AS spoken_sha256,
                          json_extract(specification, '$.profile') AS profile,
                          json_extract(specification, '$.voice_profile.revision') AS profile_revision,
                          COALESCE(json_extract(specification, '$.voice'),
                                   json_extract(specification, '$.configuration.environment.DKVIS_AUDIO_TTS_VOICE'),
                                   json_extract(specification, '$.configuration.settings.voice')) AS voice,
                          json_extract(specification, '$.speed') AS speed
                   FROM jobs WHERE state IN ('queued','running')"""
            )
            return [
                dict(row, requested_blocks=json.loads(row["requested_blocks"]) if row["requested_blocks"] is not None else None)
                for row in rows
            ]

    @staticmethod
    def lecture_id(directory, job_id):
        """Read a job's owner without opening or initializing a writable queue."""
        checksum(job_id)
        database = Path(directory) / "production.sqlite3"
        if database.is_file():
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
                    row = db.execute("SELECT json_extract(specification, '$.row.id') FROM jobs WHERE id=?", (job_id,)).fetchone()
                    if row and isinstance(row[0], str):
                        return row[0]
        raise KeyError("Unknown preparation job")

    @staticmethod
    def has_pending(directory):
        database = Path(directory) / "production.sqlite3"
        if not database.is_file():
            return False
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
                return False  # Another process may still be initializing the queue.
            return db.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running') LIMIT 1").fetchone() is not None

    def retire_queued(self, job_ids):
        if not job_ids:
            return
        with self.connect() as db:
            db.executemany("""UPDATE jobs SET state='superseded',error=?,updated_at=?
                WHERE id=? AND state='queued'""",
                [("This job is for an earlier transcript. Prepare the current transcript to update its audio.",
                  time.time(), key) for key in job_ids])

    def states(self):
        """Inspect queue identities without loading frozen transcripts/recipes."""
        with self.connect() as db:
            return dict(db.execute("SELECT id,state FROM jobs"))

    @staticmethod
    def _resolve_target(db, job_id, specification):
        # Preserve old durable IDs, including pre-consolidation jobs. The
        # lookup is inside enqueue's write transaction, not a racy UI check.
        if db.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
            return job_id
        target = render_target(specification)
        if target is None:
            return job_id
        row = specification['row']
        candidates = db.execute("""SELECT id, specification FROM jobs
            WHERE json_extract(specification, '$.row.id')=?
              AND json_extract(specification, '$.row.spoken_sha256')=?
              AND state != 'cleared'
            ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'queued' THEN 1
                      WHEN 'ready' THEN 2 ELSE 3 END, updated_at DESC, id""",
            (row['id'], row['spoken_sha256']))
        for candidate in candidates:
            if render_target(json.loads(candidate['specification'])) == target:
                return candidate['id']
        return job_id

    def resolve_targets(self, specifications):
        """Read-only planning; enqueue resolves again under its write lock."""
        with self.connect() as db:
            return [(self._resolve_target(db, key, spec), spec) for key, spec in specifications]

    def enqueue(self, specifications, *, blocks=None, requeue_ready=False, missing_published=(), fresh_cache=False, skip_active_audio=False, replaces=None):
        now = time.time()
        accepted = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if replaces is not None:
                checksum(replaces)
                if len(specifications) != 1 or blocks is not None or skip_active_audio or fresh_cache:
                    raise ValueError("A replacement prepares one whole lecture")
                source = db.execute("SELECT * FROM jobs WHERE id=?", (replaces,)).fetchone()
                if source is None:
                    raise KeyError("Unknown preparation job")
                if source["state"] == "replaced":
                    return [source["replacement_id"]]
                if source["state"] not in {"failed", "settings_changed", "superseded", "ready", "cancelled"}:
                    raise ValueError("Only stopped preparations can be replaced")
                if json.loads(source["specification"])["row"]["id"] != specifications[0][1]["row"]["id"]:
                    raise ValueError("A replacement must prepare the same lecture")
            if skip_active_audio:
                active = set(map(tuple, db.execute(
                    """SELECT json_extract(specification, '$.row.id'),
                              json_extract(specification, '$.row.spoken_sha256')
                       FROM jobs
                       WHERE state IN ('queued','running') AND requested_blocks IS NULL"""
                )))
            for job_id, specification in specifications:
                checksum(job_id)
                if skip_active_audio:
                    row = specification["row"]
                    speech = (row["id"], row["spoken_sha256"])
                    if speech in active:
                        continue
                    active.add(speech)
                needs_publication = requeue_ready or job_id in missing_published
                job_id = self._resolve_target(db, job_id, specification)
                accepted.append(job_id)
                scope = self.cache_scope(specification)
                if repair := specification.get("repair"):
                    if blocks != repair["blocks"]:
                        raise ValueError("A repair can request only its original selected blocks")
                    for other in db.execute("""SELECT id,specification FROM jobs
                            WHERE state IN ('queued','running') AND id != ?
                            AND json_extract(specification, '$.row.id') = ?
                            AND json_extract(specification, '$.repair') IS NOT NULL""",
                            (job_id, specification["row"]["id"])):
                        if self.cache_scope(json.loads(other["specification"])) == scope:
                            raise ValueError("Another repair is already active for this recording")
                if fresh_cache:
                    new_epoch = specification.get("cache_epoch")
                    if not scope or not new_epoch:
                        raise ValueError("Fresh preparation requires a voice cache scope and epoch")
                    self._clear_voice(db, scope, new_epoch)
                epoch = db.execute(
                    "SELECT epoch FROM cache_epochs WHERE scope=?",
                    (scope,),
                ).fetchone()
                if specification.get("cache_epoch") != (epoch[0] if epoch else None):
                    raise ValueError(
                        "This voice cache was cleared; start a new preparation"
                    )
                data = canonical(specification).decode()
                requested = canonical(blocks).decode() if blocks is not None else None
                previous = db.execute(
                    "SELECT * FROM jobs WHERE id=?", (job_id,)
                ).fetchone()
                if previous is None:
                    db.execute(
                        "INSERT INTO jobs (id,specification,state,created_at,updated_at,requested_blocks) VALUES (?,?,?,?,?,?)",
                        (job_id, data, "queued", now, now, requested),
                    )
                elif previous["specification"] != data and (
                    render_target(specification) is None or
                    render_target(json.loads(previous["specification"])) != render_target(specification)
                ):
                    raise ValueError(
                        "Preparation identity has conflicting specifications"
                    )
                elif previous["state"] in {"failed", "cancelled", "settings_changed", "superseded", "replaced"}:
                    db.execute(
                        "UPDATE jobs SET specification=?,state='queued',attempts=0,retry_at=0,error=NULL,owner=NULL,lease_until=NULL,published=NULL,inventory=NULL,replacement_id=NULL,requested_blocks=?,updated_at=? WHERE id=?",
                        (data if replaces is not None else previous["specification"], requested, now, job_id),
                    )
                else:
                    old_blocks = (
                        json.loads(previous["requested_blocks"])
                        if previous["requested_blocks"] is not None
                        else None
                    )
                    combined = (
                        blocks
                        if previous["state"] == "ready"
                        else (
                            sorted(set(old_blocks) | set(blocks))
                            if old_blocks is not None and blocks is not None
                            else None
                        )
                    )
                    merged = (
                        canonical(combined).decode() if combined is not None else None
                    )
                    if merged != previous["requested_blocks"] or (needs_publication and previous["state"] == "ready"):
                        if previous["state"] == "ready":
                            db.execute(
                                "UPDATE jobs SET specification=?,requested_blocks=?,state='queued',attempts=0,retry_at=0,owner=NULL,lease_until=NULL,published=NULL,inventory=NULL,error=NULL,updated_at=? WHERE id=?",
                                (data if replaces is not None else previous["specification"], merged, now, job_id),
                            )
                        else:
                            db.execute(
                                "UPDATE jobs SET requested_blocks=?,published=NULL,updated_at=? WHERE id=?",
                                (merged, now, job_id),
                            )
            # Retire the stopped request only after its replacement is accepted,
            # in the same transaction. Keep published/cancelled history intact.
            if replaces is not None and accepted[0] != replaces:
                db.execute("""UPDATE jobs SET state='replaced',replacement_id=?,updated_at=?
                    WHERE id=? AND state IN ('failed','settings_changed','superseded')""",
                    (accepted[0], now, replaces))
        return accepted

    @staticmethod
    def cache_scope(spec):
        if spec.get("voice_profile"):
            return digest(
                [
                    spec["row"]["id"],
                    spec["voice_profile"]["id"],
                    spec["voice_profile"]["revision"],
                ]
            )
        if "configuration" not in spec:
            return None  # JobStore also supports non-speech work specifications.
        config = spec["configuration"]
        voice = (
            spec.get("voice")
            or config["environment"].get("DKVIS_AUDIO_TTS_VOICE")
            or config["settings"]["voice"]
        )
        return digest([spec["row"]["id"], spec["profile"], voice])

    def cache_epochs(self):
        with self.connect() as db:
            return dict(db.execute("SELECT scope,epoch FROM cache_epochs"))

    def cache_epoch(self, scope):
        with self.connect() as db:
            row = db.execute(
                "SELECT epoch FROM cache_epochs WHERE scope=?", (scope,)
            ).fetchone()
            return row[0] if row else None

    def clear_voice(self, scope, epoch, callback):
        """Fence enqueue/publication while retiring this voice's current cache."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._clear_voice(db, scope, epoch, callback)

    def _clear_voice(self, db, scope, epoch, callback=None):
        matching = [
            (row["id"], row["state"])
            for row in db.execute("SELECT id,state,specification FROM jobs")
            if self.cache_scope(json.loads(row["specification"])) == scope
        ]
        if any(state in {"queued", "running"} for _, state in matching):
            raise ValueError(
                "Stop generation for this lecture and voice before clearing its cache"
            )
        if callback is not None:
            callback()
        db.execute("INSERT OR REPLACE INTO cache_epochs VALUES (?,?)", (scope, epoch))
        db.executemany(
            "UPDATE jobs SET state='cleared',inventory=NULL,published=NULL WHERE id=?",
            [(job_id,) for job_id, _ in matching],
        )

    def claim(self, owner, *, limit=2, lease_seconds=60):
        now = time.time()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE jobs SET state='queued',owner=NULL,lease_until=NULL,updated_at=? WHERE state='running' AND lease_until<?",
                (now, now),
            )
            active = db.execute(
                "SELECT count(*) FROM jobs WHERE state='running'"
            ).fetchone()[0]
            capacity = max(0, limit - active)
            interactive_only = (
                limit > 0
                and capacity == 0
                and not db.execute(
                    "SELECT 1 FROM jobs WHERE state='running' AND requested_blocks IS NOT NULL LIMIT 1"
                ).fetchone()
            )
            # Keep one slot available for explicitly selected blocks even when
            # background whole-lecture preparations fill the normal capacity.
            scope = " AND requested_blocks IS NOT NULL" if interactive_only else ""
            candidates = db.execute(
                "SELECT id FROM jobs WHERE state='queued' AND retry_at<=?"
                + scope
                + " ORDER BY requested_blocks IS NULL,created_at,id LIMIT ?",
                (now, 1 if interactive_only else capacity),
            ).fetchall()
            for row in candidates:
                db.execute(
                    "UPDATE jobs SET state='running',owner=?,lease_until=?,inventory=NULL,attempts=attempts+1,updated_at=? WHERE id=?",
                    (owner, now + lease_seconds, now, row["id"]),
                )
        return [self.get(row["id"]) for row in candidates]

    def heartbeat(self, owner, lease_seconds=60):
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET lease_until=? WHERE owner=? AND state='running'",
                (time.time() + lease_seconds, owner),
            )

    def save(self, job_id, owner, *, inventory=None, published=None):
        now = time.time()
        with self.connect() as db:
            changed = db.execute(
                """UPDATE jobs SET inventory=?,published=COALESCE(?,published),
                state=CASE WHEN ? IS NULL THEN state ELSE 'ready' END,error=NULL,updated_at=?
                WHERE id=? AND owner=? AND state='running' """,
                (
                    canonical(inventory).decode() if inventory else None,
                    published,
                    published,
                    now,
                    job_id,
                    owner,
                ),
            ).rowcount
        return bool(changed)

    def fail(self, job_id, owner, error, *, retry=True, max_attempts=3, delay=5, superseded=False):
        now = time.time()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND owner=? AND state='running'",
                (job_id, owner),
            ).fetchone()
            if row:
                state = (
                    "superseded" if superseded else
                    "queued"
                    if retry and row["attempts"] < max_attempts
                    else "failed"
                    if retry
                    else "settings_changed"
                )
                db.execute(
                    "UPDATE jobs SET state=?,error=?,retry_at=?,owner=NULL,lease_until=NULL,updated_at=? WHERE id=?",
                    (
                        state,
                        str(error)[:2000],
                        now + min(300, delay * 2 ** max(0, row["attempts"] - 1)),
                        now,
                        job_id,
                    ),
                )

    def publish(self, job_id, owner, inventory, callback, *, requested_blocks=None):
        """Fence activation against another process reclaiming this request.

        Activation and the final job receipt happen while the ownership row is
        write-locked. Immutable files can remain staged if a process crashes;
        retrying the same output is idempotent in the pack store.
        """
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state,owner,requested_blocks FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None or row["state"] != "running" or row["owner"] != owner:
                return None
            expected = (
                canonical(requested_blocks).decode()
                if requested_blocks is not None
                else None
            )
            if row["requested_blocks"] != expected:
                return None
            published = callback()
            db.execute(
                "UPDATE jobs SET state='ready',published=?,inventory=?,error=NULL,updated_at=? WHERE id=?",
                (published, canonical(inventory).decode(), time.time(), job_id),
            )
            return published

    def cancel(self, job_id):
        self.get(job_id)
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET state='cancelled',owner=NULL,lease_until=NULL,updated_at=? WHERE id=? AND state NOT IN ('ready','replaced','cleared')",
                (time.time(), job_id),
            )

    def cancel_all(self):
        """Cancel the active queue in one transaction without reading job payloads."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            ids = [
                row["id"]
                for row in db.execute("SELECT id FROM jobs WHERE state IN ('queued','running')")
            ]
            db.execute(
                "UPDATE jobs SET state='cancelled',owner=NULL,lease_until=NULL,updated_at=?"
                " WHERE state IN ('queued','running')",
                (time.time(),),
            )
        return ids

    def retain_cancelled_inventory(self, job_id, inventory):
        """Refresh stopped-block counts without changing a retried job's state."""
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET inventory=? WHERE id=? AND state='cancelled'",
                (canonical(inventory).decode(), job_id),
            )

    def release(self, owner):
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET state='queued',owner=NULL,lease_until=NULL,updated_at=? WHERE owner=? AND state='running'",
                (time.time(), owner),
            )
