"""A small operational health projection for one reader workspace.

Read-only facts, computed on request: catalog refresh/reconciliation, pack
discovery errors and recovered activations, durable job state, speech
backend capacity, and workspace persistence. No raw pasted text, transcript
or voice configuration is included; job errors are truncated messages.
"""
from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time

EPHEMERAL_FILESYSTEMS = {"overlay", "aufs"}  # Container image layers.
FAILURE_WINDOW_SECONDS = 24 * 3600


def _mounts():
    try:
        lines = Path("/proc/self/mountinfo").read_text().splitlines()
    except OSError:
        return []
    mounts = []
    for line in lines:
        fields, _, rest = line.partition(" - ")
        parts = fields.split()
        if len(parts) >= 5 and rest:
            point = parts[4].encode().decode("unicode_escape")
            mounts.append((point, rest.split()[0]))
    return mounts


def container_layer(path):
    """True if ``path`` would be stored on a container's ephemeral image layer."""
    path = Path(path).resolve()
    existing = next((p for p in (path, *path.parents) if p.exists()), Path("/"))
    best = None
    for point, filesystem in _mounts():
        if existing == Path(point) or existing.is_relative_to(point):
            if best is None or len(point) >= len(best[0]):
                best = (point, filesystem)
    return best is not None and best[0] == "/" and best[1] in EPHEMERAL_FILESYSTEMS


def job_summary(state, *, now=None):
    database = Path(state) / "production.sqlite3"
    if not database.is_file():
        return dict(states={}, recent_failures=[], oldest_queued_seconds=None)
    now = time.time() if now is None else now
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
            return dict(states={}, recent_failures=[], oldest_queued_seconds=None)
        states = dict(db.execute("SELECT state, count(*) FROM jobs GROUP BY state"))
        oldest = db.execute("SELECT min(created_at) FROM jobs WHERE state='queued'").fetchone()[0]
        failures = [
            dict(id=row[0], lecture_id=row[1], error=(row[2] or "")[:300], updated_at=row[3])
            for row in db.execute(
                """SELECT id, json_extract(specification, '$.row.id'), error, updated_at FROM jobs
                   WHERE state='failed' AND updated_at>=? ORDER BY updated_at DESC LIMIT 10""",
                (now - FAILURE_WINDOW_SECONDS,),
            )
        ]
    return dict(states=states, recent_failures=failures,
                oldest_queued_seconds=None if oldest is None else round(now - oldest, 1))


def workspace_health(store, *, reconciliation, catalog_errors=(), custom=None, speech=None):
    """Assemble the projection; ``warnings`` lists anything actionable."""
    warnings = []
    if reconciliation.get("error"):
        warnings.append(reconciliation["error"])
    warnings.extend(f"Pack discovery: {error}" for error in catalog_errors)
    quarantine = store.root / "recovered-activations"
    quarantined = sorted(p.name for p in quarantine.iterdir()) if quarantine.is_dir() else []
    if quarantined:
        warnings.append(f"{len(quarantined)} interrupted publication(s) were moved to {quarantine}; "
                        "they were never activated and are retained for inspection")
    try:
        jobs = job_summary(store.state)
    except sqlite3.Error as exc:
        jobs = dict(error=str(exc))
        warnings.append(f"Preparation queue unreadable: {exc}")
    if jobs.get("recent_failures"):
        warnings.append(f"{len(jobs['recent_failures'])} preparation request(s) failed in the last 24 hours")
    if custom and custom.get("warning"):
        warnings.append(custom["warning"])
    return dict(
        status="degraded" if warnings else "ok",
        checked_at=time.time(),
        library_root=str(store.root),
        reconciliation=dict(reconciliation),
        catalog=dict(errors=list(catalog_errors),
                     recovered_activations=list(getattr(store, "recovered_activations", [])),
                     quarantined_activations=quarantined),
        production=jobs,
        speech_backends=speech if speech is not None else [],
        custom_workspace=custom,
        warnings=warnings,
    )
