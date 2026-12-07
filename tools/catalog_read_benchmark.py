#!/usr/bin/env python3
"""Time the reader's catalog read paths on a scratch copy of a real library.

Read-only for the library: its catalog database is opened with ``mode=ro`` and
only the active selections' rows are copied into a temporary root (the media
directories are not needed or touched). Prints wall-clock timings for the
request paths a browser uses at start-up and while audio is being published,
simulated by disabling and re-enabling active media selections in the copy.

    python tools/catalog_read_benchmark.py --library library-data --repository .

Timings depend on the machine and on what else is running; compare runs on the
same machine. For a live server, use Settings → Response times, the
``request_timings`` field of ``/api/library/health``, or the ``Server-Timing``
response header instead.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def copy_active(library, root):
    (root / "state").mkdir(parents=True)
    (root / "packs").mkdir()
    db = sqlite3.connect(f"file:{root / 'state' / 'catalog.sqlite3'}", uri=True)
    db.execute(f"ATTACH '{(library / 'state' / 'catalog.sqlite3').resolve().as_uri()}?mode=ro' AS source")
    db.execute("CREATE TABLE selections AS SELECT * FROM source.selections")
    db.execute("""CREATE TABLE releases AS SELECT r.* FROM source.releases r
                  JOIN source.selections s ON r.release=s.release WHERE s.enabled=1""")
    for table in ("release_aliases", "release_validation", "cleared_recordings"):
        db.execute(f"CREATE TABLE {table} AS SELECT * FROM source.{table}")
    # Identities only: composition consults which snapshots exist, not their text.
    db.execute("CREATE TABLE source_snapshots (release TEXT PRIMARY KEY, catalog TEXT NOT NULL)")
    db.execute("INSERT INTO source_snapshots SELECT release, '' FROM source.source_snapshots")
    db.execute("CREATE TABLE source_snapshot_rows (id TEXT PRIMARY KEY, document TEXT NOT NULL)")
    db.execute("INSERT INTO source_snapshot_rows SELECT id, '' FROM source.source_snapshot_rows")
    db.commit()
    db.execute("DETACH source")
    db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--repository", type=Path, help="Authored repository the server composes, if any")
    args = parser.parse_args(argv)
    from starlette.testclient import TestClient
    from ailectures.web import create_app

    with tempfile.TemporaryDirectory(prefix="catalog-read-benchmark-") as scratch:
        root = Path(scratch) / "library"
        copy_active(args.library, root)

        def timed(label, action):
            started = time.perf_counter()
            result = action()
            print(f"{label:52s} {1000 * (time.perf_counter() - started):8.0f} ms", flush=True)
            return result

        app = timed("start the server (create_app)", lambda: create_app(
            root, repository=args.repository, playback_only=True, interval=3600))
        library, client = app.state.library, TestClient(app)
        gzip = {"accept-encoding": "gzip"}
        navigation = "/api/library/catalog?view=navigation"
        timed("first navigation catalog (cold composition)", lambda: client.get(navigation, headers=gzip))
        # As after the background loop's first cycle.
        library.store.reconcile_on_read = library.refresh_sources_on_read = False
        timed("navigation catalog, unchanged", lambda: client.get(navigation, headers=gzip))
        tag = client.get(navigation).headers["etag"]
        timed("navigation revalidation (304)", lambda: client.get(navigation, headers={"If-None-Match": tag}))
        timed("full catalog", lambda: client.get("/api/library/catalog", headers=gzip))
        db = sqlite3.connect(root / "state" / "catalog.sqlite3")
        media = [row[0] for row in db.execute("""SELECT s.pack_id FROM selections s JOIN releases r ON r.release=s.release
            WHERE s.enabled=1 AND json_extract(r.manifest, '$.kind')='media' ORDER BY s.pack_id LIMIT 2""")]
        if len(media) == 2:
            def change(pack, enabled):
                db.execute("UPDATE selections SET enabled=? WHERE pack_id=?", (enabled, pack))
                db.commit()
            change(media[0], 0)
            timed("navigation after a media change, before warm-up", lambda: client.get(navigation, headers=gzip))
            change(media[1], 0)
            timed("full catalog after a media change", lambda: client.get("/api/library/catalog", headers=gzip))
            change(media[0], 1)
            timed("background refresh (off the request path)", library.refresh_in_background)
            timed("navigation after a media change, warmed", lambda: client.get(navigation, headers=gzip))
            change(media[1], 1)
        jobs = args.library / "state" / "production.sqlite3"
        if jobs.is_file():
            from ailectures.jobs import JobStore
            source = sqlite3.connect(f"{jobs.resolve().as_uri()}?mode=ro", uri=True)
            target = sqlite3.connect(root / "state" / "production.sqlite3")
            source.backup(target)
            target.close()
            store = JobStore(root / "state")
            timed("all jobs decoded (previous Production poll)", store.list)
            timed("unfinished jobs (Production poll)", store.list_current)
            timed("one page of finished history", lambda: store.list_finished(20))


if __name__ == "__main__":
    main()
