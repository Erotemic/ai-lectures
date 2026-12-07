"""Publication staging, linear incremental storage and recovery boundaries.

Controlled sender; no TTS server. See docs/planning/reader-target-architecture.md
(slice E) and docs/planning/audio-storage-migration-handoff.md (stage 2).
"""
import os
import shutil

import pytest

from ailectures.packs import PackStore, export_release
from test_content_packs import source_pack
from test_production_recovery import finished, manager_for, setup_library

TEXT = "\n\n".join(("Passage %d offers a clear idea with an example. " % n * 5).strip() for n in range(3))


def recording_files(store, release):
    with store.connect() as db:
        pack_id, = db.execute("SELECT pack_id FROM releases WHERE release=?", (release,)).fetchone()
    directory = store.packs / pack_id / release
    return {p.relative_to(directory).as_posix(): p for p in (directory / "artifacts").rglob("*") if p.is_file()}


def staging_leftovers(root):
    return sorted(p.name for p in root.iterdir() if p.name.startswith((".publish-", ".install-", ".import-")))


def test_incremental_publication_links_unchanged_blocks_and_leaves_no_staging(tmp_path, monkeypatch):
    library, _pack, _manifest, audio, config = setup_library(tmp_path, monkeypatch, text=TEXT)
    calls = []

    def sender(text, settings, dest):
        calls.append(text)
        shutil.copyfile(audio, dest)

    manager = manager_for(library, config, sender)
    try:
        first = finished(manager, manager.prepare("music:001000", "test", blocks=[0])["id"])
        second = finished(manager, manager.prepare("music:001000", "test", blocks=[1])["id"])
        assert first["state"] == second["state"] == "ready"
        store = library.store
        old, new = recording_files(store, first["published"]), recording_files(store, second["published"])
        assert len(old) == 1 and len(new) == 2
        (path, original), = old.items()
        # The unchanged block is the same inode, not a second copy.
        assert new[path].stat().st_ino == original.stat().st_ino
        assert len({p.stat().st_ino for p in new.values()}) == 2
        # Production staging never lands in user exports or lingers in the root.
        assert not (store.root / "exports").exists() or not any((store.root / "exports").iterdir())
        assert staging_leftovers(store.root) == []
        assert len(calls) == 2
    finally:
        manager.close()


def test_linking_into_a_release_does_not_force_revalidation(tmp_path, monkeypatch):
    root = tmp_path / "library"
    export_release(source_pack(), tmp_path / "first")
    store = PackStore(root)
    manifest = store.install(tmp_path / "first")
    directory = store.packs / manifest["id"] / manifest["release"]
    # Another release hard-links one of this release's files (changing ctime).
    os.link(directory / "catalog.json", tmp_path / "shared-link")
    import ailectures.packs as packs

    def unexpected(directory):
        raise AssertionError("an unchanged release was rehashed")
    monkeypatch.setattr(packs, "load_release", unexpected)
    fresh = PackStore(root)
    assert fresh._candidate(directory)["manifest"]["release"] == manifest["release"]


def test_legacy_validation_fingerprints_upgrade_without_rehashing(tmp_path, monkeypatch):
    root = tmp_path / "library"
    export_release(source_pack(), tmp_path / "first")
    store = PackStore(root)
    manifest = store.install(tmp_path / "first")
    directory = store.packs / manifest["id"] / manifest["release"]
    current, legacy = PackStore._directory_signatures(directory)
    with store.connect() as db:
        db.execute("UPDATE release_validation SET signature=?", (legacy,))
    import ailectures.packs as packs
    monkeypatch.setattr(packs, "load_release", lambda directory: pytest.fail("rehashed"))
    assert PackStore(root)._candidate(directory)["manifest"]["release"] == manifest["release"]
    with store.connect() as db:
        assert db.execute("SELECT signature FROM release_validation").fetchone()[0] == current
    # A replaced file (new inode) is still detected and fully revalidated.
    monkeypatch.undo()
    replacement = directory / "catalog.json"
    data = replacement.read_bytes()
    replacement.unlink()
    replacement.write_bytes(data)
    calls = []
    original = packs.load_release
    monkeypatch.setattr(packs, "load_release", lambda d: calls.append(d) or original(d))
    PackStore(root)._candidate(directory)
    assert calls


def test_rejected_activation_consumes_staging_and_keeps_selection(tmp_path, monkeypatch):
    library, _pack, _manifest, audio, config = setup_library(tmp_path, monkeypatch, text=TEXT)

    def sender(text, settings, dest):
        shutil.copyfile(audio, dest)

    manager = manager_for(library, config, sender)
    try:
        first = finished(manager, manager.prepare("music:001000", "test", blocks=[0])["id"])
        selected = [r["release"] for r in library.store.active()]
        original = library.store.activate_install

        def failing(release, **kwargs):
            raise OSError("simulated failure during activation")
        monkeypatch.setattr(library.store, "activate_install", failing)
        failed = finished(manager, manager.prepare("music:001000", "test", blocks=[1])["id"])
        assert failed["state"] == "failed" and "simulated failure" in failed["error"]
        assert [r["release"] for r in library.store.active()] == selected
        assert staging_leftovers(library.store.root) == []
        monkeypatch.setattr(library.store, "activate_install", original)
        assert first["published"] in selected
    finally:
        manager.close()


def test_publication_failing_after_move_before_commit_retries_without_synthesis(tmp_path, monkeypatch):
    library, _pack, _manifest, audio, config = setup_library(tmp_path, monkeypatch, text=TEXT)
    calls = []

    def sender(text, settings, dest):
        calls.append(text)
        shutil.copyfile(audio, dest)

    manager = manager_for(library, config, sender)
    try:
        finished(manager, manager.prepare("music:001000", "test", blocks=[0])["id"])
        selected = [r["release"] for r in library.store.active()]
        releases_before = {p.name for p in library.store.packs.glob("audio-*/*")}

        def failing(db):
            raise OSError("simulated failure before commit")
        with monkeypatch.context() as patch:
            patch.setattr(library.store, "_write_lock", failing)
            failed = finished(manager, manager.prepare("music:001000", "test", blocks=[1])["id"])
        assert failed["state"] == "failed"
        assert [r["release"] for r in library.store.active()] == selected
        assert {p.name for p in library.store.packs.glob("audio-*/*")} == releases_before
        library.store.reconcile(force=True)  # Discovery does not resurrect it.
        assert [r["release"] for r in library.store.active()] == selected
        rendered = len(calls)
        retried = finished(manager, manager.prepare("music:001000", "test", blocks=[1])["id"])
        assert retried["state"] == "ready" and retried["published"] in [r["release"] for r in library.store.active()]
        assert len(calls) == rendered  # The retry reused the rendered block.
        assert staging_leftovers(library.store.root) == []
    finally:
        manager.close()


def test_activation_without_job_receipt_converges_without_synthesis(tmp_path, monkeypatch):
    """Crash after the pack store activated, before the job recorded it."""
    library, _pack, _manifest, audio, config = setup_library(tmp_path, monkeypatch, text=TEXT)
    calls = []

    def sender(text, settings, dest):
        calls.append(text)
        shutil.copyfile(audio, dest)

    first = manager_for(library, config, sender)
    from ailectures.jobs import JobStore
    original = JobStore.publish

    def crash_after_activation(self, job_id, owner, inventory, callback, **kwargs):
        callback()  # Activation commits in the pack store...
        raise SystemExit("simulated crash before the job receipt")  # ...but no receipt.
    monkeypatch.setattr(JobStore, "publish", crash_after_activation)
    request = first.prepare("music:001000", "test")
    try:
        with pytest.raises(SystemExit):
            for _ in range(400):
                first.tick()
                import time
                time.sleep(0.02)
    finally:
        monkeypatch.setattr(JobStore, "publish", original)
        first.close()
    activated = [r["release"] for r in library.store.active() if r["pack_id"].startswith("audio-")]
    assert len(activated) == 1
    rendered = len(calls)
    assert first.jobs.get(request["id"])["state"] != "ready"
    second = manager_for(library, config, sender)
    try:
        # Lease expiry is the real recovery path; release it explicitly here.
        second.jobs.release(first.owner)
        result = finished(second, request["id"])
        assert result["state"] == "ready"
        assert result["published"] == activated[0]  # Same release, not a duplicate.
        assert len(calls) == rendered  # Recovery needed no speech synthesis.
        assert staging_leftovers(library.store.root) == []
    finally:
        second.close()


def test_crash_abandoned_staging_is_a_retention_bounded_gc_candidate(tmp_path):
    import time
    from ailectures.garbage import garbage_plan
    from ailectures.library import Library

    library = Library(tmp_path / "library")
    old = library.store.root / ".publish-crashed" / "release"
    recent = library.store.root / ".install-running" / "release"
    for path in (old, recent):
        path.mkdir(parents=True)
        (path / "catalog.json").write_text("{}")
    stale = time.time() - 40 * 86400
    for path in (old / "catalog.json", old, old.parent):
        os.utime(path, (stale, stale))
    plan = garbage_plan(library, keep_days=30)
    assert [(c["kind"], c["path"]) for c in plan["candidates"]] == [("abandoned-staging", ".publish-crashed")]
    assert any(r["path"] == ".install-running" for r in plan["retained_recent"])
