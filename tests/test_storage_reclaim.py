"""Verified hard-linking and staging removal within one library root.

Reproduces the pre-change layout: each media release is a full copy, and
production left a staging copy of every release in exports/.
"""
import json
import os
import shutil
from uuid import uuid4

import pytest

from ailectures.core import Conflict
from ailectures.packs import PackStore, export_release
from ailectures.reclaim import apply_reclaim, plan_reclaim, recover_reclaim, usage
from test_content_packs import media_for, source_pack

PACK_ID = "audio-" + "a" * 24


def distinct(media):
    """Give a fixture recording its own bytes (fixtures share silent audio)."""
    from ailectures.core import file_digest
    from ailectures.packs import recording_id

    key, recording, files = media
    (path, source), = files.items()
    source.write_bytes(source.read_bytes() + b"\x00distinct")
    recording["segments"][0]["sha256"] = file_digest(source)
    recording["id"] = recording_id(recording)
    return key, recording, files


def old_style_library(tmp_path):
    root = tmp_path / "library"
    store = PackStore(root)
    pack = source_pack()
    export_release(pack, tmp_path / "source")
    store.install(tmp_path / "source")
    media = dict(pack, id=PACK_ID, courses={})
    first, second = media_for(pack, tmp_path, variant="narrator-a"), distinct(media_for(pack, tmp_path, variant="narrator-b"))
    releases, parent = [], None
    for recordings in ([first], [first, second]):
        staging = root / "exports" / f"{PACK_ID}-{uuid4().hex}"
        manifest = export_release(media, staging, media=recordings, kind="media", parent=parent)
        store.install(staging)  # Old behavior: copy, leaving the export behind.
        releases.append(manifest["release"])
        parent = manifest["release"]
    # A publication whose activation never happened, and a hand-made bundle.
    orphan = root / "exports" / f"{PACK_ID}-{uuid4().hex}"
    export_release(dict(media, title="orphan"), orphan, media=[second], kind="media", parent=parent)
    shutil.copytree(tmp_path / "source", root / "exports" / "curated")
    return store, releases, orphan


def snapshot_view(store):
    snapshot = PackStore(store.root).snapshot()
    return json.dumps({key: row["recordings"] for key, row in snapshot["lectures"].items()}, sort_keys=True)


def test_plan_links_verified_duplicates_and_removes_only_registered_staging(tmp_path, monkeypatch):
    store, releases, orphan = old_style_library(tmp_path)
    before_view, before_usage = snapshot_view(store), usage(store.root)
    plan = plan_reclaim(store, workers=2)
    summary = plan["summary"]
    assert summary["link_operations"] >= 1 and summary["staging_directories"] == 2
    assert summary["findings"] == 0
    reasons = {item["path"]: item["reason"] for item in plan["retained"]}
    assert "exports/curated" in reasons and f"exports/{orphan.name}" in reasons
    media = lambda measured: {k: measured["logical_bytes"][k] for k in ("packs", "exports")}
    assert media(usage(store.root)) == media(before_usage)  # The preview only saved its plan.

    # Libraries validated before the v2 fingerprint hold legacy (ctime) ones.
    with store.connect() as db:
        for release in releases:
            legacy = PackStore._directory_signatures(store.packs / PACK_ID / release)[1]
            db.execute("UPDATE release_validation SET signature=? WHERE release=?", (legacy, release))
    receipt = apply_reclaim(store, plan["plan_id"])
    assert receipt["state"] == "complete" and receipt["skipped"] == []
    assert receipt["removed_staging"] == 2
    # No release is rehashed at the next startup, including keepers' releases.
    import ailectures.packs as packs
    with monkeypatch.context() as patch:
        patch.setattr(packs, "load_release", lambda directory: pytest.fail(f"rehashed {directory}"))
        for release in releases:
            PackStore(store.root)._candidate(store.packs / PACK_ID / release)
    first_dir, second_dir = (store.packs / PACK_ID / release for release in releases)
    shared = "artifacts/narrator-a/000.wav"
    assert (first_dir / shared).stat().st_ino == (second_dir / shared).stat().st_ino
    assert orphan.is_dir() and (store.root / "exports" / "curated").is_dir()
    assert sorted(p.name for p in (store.root / "exports").iterdir()) == sorted(["curated", orphan.name])
    after = usage(store.root)
    assert after["unique_bytes"] < before_usage["unique_bytes"]
    # Identities, catalog and media serving are unchanged ...
    assert snapshot_view(store) == before_view
    for release in releases:
        fresh = PackStore(store.root)
        recording = json.loads(fresh._lookup_release(release)["catalog"])["lectures"]["music:001000"]["recordings"][0]
        path, segment = fresh.media_file(release, recording["id"], 0)
        assert "playback_warning" not in segment
    # A second application is a no-op.
    again = apply_reclaim(store, plan["plan_id"])
    assert again["linked"] == 0 and again["removed_staging"] == 0


def test_corrupt_files_are_reported_and_never_linked(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    damaged = store.packs / PACK_ID / releases[0] / "artifacts/narrator-a/000.wav"
    data = bytearray(damaged.read_bytes())
    data[-1] ^= 0xFF
    damaged.write_bytes(bytes(data))
    plan = plan_reclaim(store, workers=1)
    assert any(item["issue"] == "checksum mismatch" and item["path"].endswith(f"{releases[0]}/artifacts/narrator-a/000.wav")
               for item in plan["findings"])
    assert all(not op["path"].endswith("narrator-a/000.wav") and not op["keeper"].endswith(f"{releases[0]}/artifacts/narrator-a/000.wav")
               for op in plan["operations"]["links"])
    # The staging copy of the damaged release is retained: its installed copy did not verify.
    assert any(item["reason"] == "installed copy did not verify" for item in plan["retained"])
    apply_reclaim(store, plan["plan_id"])
    assert damaged.read_bytes() == bytes(data)  # Not silently repaired.


def test_changes_after_preview_are_skipped(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    target = store.root / plan["operations"]["links"][0]["path"]
    data = target.read_bytes()
    target.unlink()
    target.write_bytes(data)  # Same bytes, new identity: no longer what was verified.
    staging = store.root / plan["operations"]["staging"][0]["path"]
    (staging / "note.txt").write_text("added later")
    receipt = apply_reclaim(store, plan["plan_id"])
    skipped = {item["path"] for item in receipt["skipped"]}
    assert plan["operations"]["links"][0]["path"] in skipped
    assert plan["operations"]["staging"][0]["path"] in skipped and staging.is_dir()


def test_apply_requires_stopped_readers_and_a_known_plan(tmp_path):
    from ailectures.maintenance import media_lock

    store, _releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    with media_lock(store.root):
        with pytest.raises(ValueError, match="stopped"):
            apply_reclaim(store, plan["plan_id"])
    with pytest.raises(ValueError, match="Unknown reclaim plan"):
        apply_reclaim(store, "0" * 64)


def test_recovery_removes_temporary_links_and_verified_trash(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    ticket = uuid4().hex
    leftover = store.packs / PACK_ID / releases[1] / "artifacts" / f".000.wav.reclaim-{ticket}"
    os.link(store.packs / PACK_ID / releases[0] / "catalog.json", leftover)
    from ailectures.core import write_json
    write_json(store.state / "reclaim-receipts" / f"{ticket}.json", {"id": ticket, "plan_id": plan["plan_id"]})
    trash = store.root / "exports" / f".reclaim-trash-{ticket}"
    shutil.move(store.root / plan["operations"]["staging"][0]["path"], trash / "moved")
    recovered = recover_reclaim(store)
    assert not leftover.exists() and not trash.exists()
    assert {item["action"] for item in recovered} == {"removed temporary link", "removed verified staging copies"}
    unknown = store.root / "exports" / ".reclaim-trash-unknown"
    unknown.mkdir()
    with pytest.raises(ValueError, match="Unrecognized"):
        recover_reclaim(store)
