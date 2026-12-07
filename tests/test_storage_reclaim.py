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
    assert summary["findings"] == 0 and summary["reclaimable_allocated_bytes"] > 0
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
    assert after["allocated_bytes"] < before_usage["allocated_bytes"]
    assert after["logical_bytes"]["packs"] == before_usage["logical_bytes"]["packs"]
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
    assert any(item["reason"].startswith("differs from the installed release") for item in plan["retained"])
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


def link_items(plan, release):
    return [op for op in plan["operations"]["links"] if op["release"] == release]


def test_installed_copy_corrupted_after_preview_keeps_staging(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    item = next(item for item in plan["operations"]["staging"] if item["release"] == releases[0])
    installed = store.packs / PACK_ID / releases[0] / "artifacts/narrator-a/000.wav"
    data = bytearray(installed.read_bytes())
    data[-1] ^= 0xFF
    installed.write_bytes(bytes(data))  # In place, after the preview.
    receipt = apply_reclaim(store, plan["plan_id"])
    assert (store.root / item["path"]).is_dir()
    assert any(entry["path"] == item["path"] for entry in receipt["skipped"])


def test_release_changed_after_preview_is_neither_linked_nor_certified(tmp_path):
    from ailectures.packs import load_release

    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    changed = plan["operations"]["links"][0]["release"]
    directory = store.packs / PACK_ID / changed
    catalog = directory / "catalog.json"
    catalog.write_text(catalog.read_text().replace("}", " }", 1))
    with store.connect() as db:
        before = db.execute("SELECT signature FROM release_validation WHERE release=?", (changed,)).fetchone()[0]
    receipt = apply_reclaim(store, plan["plan_id"])
    assert any(entry["release"] == changed for entry in receipt["uncertified"])
    for item in link_items(plan, changed):
        assert (store.root / item["path"]).stat().st_ino == item["identity"][1]
    with store.connect() as db:
        after = db.execute("SELECT signature FROM release_validation WHERE release=?", (changed,)).fetchone()[0]
    assert after == before
    with pytest.raises(ValueError):
        load_release(directory)
    with pytest.raises(ValueError):  # Cached validation agrees with direct validation.
        PackStore(store.root, discover=False)._candidate(directory)


def test_release_changed_while_linking_is_left_for_revalidation(tmp_path, monkeypatch):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    changed = plan["operations"]["links"][0]["release"]
    catalog = store.packs / PACK_ID / changed / "catalog.json"
    real_link = os.link

    def link_then_edit(source, destination):
        real_link(source, destination)
        if not catalog.read_text().startswith(" "):
            catalog.write_text(" " + catalog.read_text())
    monkeypatch.setattr(os, "link", link_then_edit)
    receipt = apply_reclaim(store, plan["plan_id"])
    monkeypatch.undo()
    assert receipt["linked"] >= 1
    assert any(entry["release"] == changed for entry in receipt["uncertified"])
    with pytest.raises(ValueError):
        PackStore(store.root, discover=False)._candidate(store.packs / PACK_ID / changed)


def test_staging_with_unique_or_differing_files_is_retained(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    stagings = {read_release(path): path for path in (store.root / "exports").glob(f"{PACK_ID}-*")}
    unique = stagings[releases[0]]
    (unique / "artifacts" / "unpublished.wav").write_bytes(b"only copy")
    differing = stagings[releases[1]]
    (differing / "notes.txt").write_text("staging note")
    (store.packs / PACK_ID / releases[1] / "notes.txt").write_text("installed note")
    plan = plan_reclaim(store)
    reasons = {item["path"]: item["reason"] for item in plan["retained"]}
    assert "does not" in reasons[f"exports/{unique.name}"]
    assert "differs" in reasons[f"exports/{differing.name}"]
    assert plan["operations"]["staging"] == []
    apply_reclaim(store, plan["plan_id"])
    assert (unique / "artifacts" / "unpublished.wav").read_bytes() == b"only copy"
    assert differing.is_dir()


def read_release(path):
    return json.loads((path / "pack.json").read_text())["release"]


def interrupted(store, plan):
    """A durable receipt and a staging copy quarantined, partly deleted."""
    from ailectures.core import write_json_durable

    ticket = uuid4().hex
    write_json_durable(store.state / "reclaim-receipts" / f"{ticket}.json",
                       {"id": ticket, "plan_id": plan["plan_id"], "state": "running",
                        "staging": [{"path": item["path"], "state": "quarantining"} for item in plan["operations"]["staging"]]})
    trash = store.root / "exports" / f".reclaim-trash-{ticket}"
    trash.mkdir()
    for item in plan["operations"]["staging"]:
        (store.root / item["path"]).rename(trash / os.path.basename(item["path"]))
    return ticket, trash


def test_recovery_reverifies_before_deleting_quarantined_staging(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    ticket, trash = interrupted(store, plan)
    good, bad = (next(i for i in plan["operations"]["staging"] if i["release"] == r) for r in releases)
    (trash / os.path.basename(good["path"]) / "catalog.json").unlink()  # Deletion was under way.
    shutil.rmtree(store.packs / PACK_ID / releases[1] / "artifacts")  # Survivor gone.
    recovered = recover_reclaim(store)
    actions = {item["path"]: item["action"] for item in recovered}
    assert actions[os.path.basename(good["path"])] == "removed verified staging copy"
    assert actions[bad["path"]] == "restored unverified staging"
    assert (store.root / bad["path"] / "pack.json").is_file() and not trash.exists()
    receipt = json.loads((store.state / "reclaim-receipts" / f"{ticket}.json").read_text())
    assert {r["path"]: r["state"] for r in receipt["staging"]} == {good["path"]: "removed", bad["path"]: "restored"}
    # A trash directory without a receipt is never deleted.
    unknown = store.root / "exports" / ".reclaim-trash-unknown"
    unknown.mkdir()
    with pytest.raises(ValueError, match="Unrecognized"):
        recover_reclaim(store)


def test_recovery_removes_only_verified_temporary_links(tmp_path):
    from ailectures.core import write_json_durable

    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    ticket = uuid4().hex
    write_json_durable(store.state / "reclaim-receipts" / f"{ticket}.json", {"id": ticket, "plan_id": plan["plan_id"]})
    item = plan["operations"]["links"][0]
    target = store.root / item["path"]
    verified = target.with_name(f".{target.name}.reclaim-{ticket}")
    os.link(store.root / item["keeper"], verified)
    other = store.packs / PACK_ID / releases[1] / f".notes.txt.reclaim-{ticket}"
    other.write_bytes(b"not a keeper")
    recovered = recover_reclaim(store)
    assert not verified.exists() and other.read_bytes() == b"not a keeper"
    assert {item["action"] for item in recovered} == {"removed temporary link", "retained unverified temporary link"}


def test_plans_from_the_previous_schema_are_refused(tmp_path):
    from ailectures.core import digest, write_json

    store, _releases, _orphan = old_style_library(tmp_path)
    operations = {"links": [], "staging": []}
    plan_id = digest(operations)
    write_json(store.state / "reclaim-plans" / f"{plan_id}.json",
               {"schema": "storage-reclaim-v1", "plan_id": plan_id, "operations": operations})
    with pytest.raises(ValueError, match="fresh preview"):
        apply_reclaim(store, plan_id)


def test_keeper_rewritten_in_place_with_restored_mtime_is_never_propagated(tmp_path):
    from ailectures.core import file_digest

    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    item = plan["operations"]["links"][0]
    keeper, target = store.root / item["keeper"], store.root / item["path"]
    good = target.read_bytes()
    stat = keeper.stat()
    data = bytearray(keeper.read_bytes())
    data[-1] ^= 0xFF
    with keeper.open("r+b") as stream:  # Same inode and size ...
        stream.write(bytes(data))
    os.utime(keeper, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # ... and mtime.
    assert keeper.stat().st_ino == stat.st_ino and keeper.stat().st_size == stat.st_size
    receipt = apply_reclaim(store, plan["plan_id"])
    assert target.read_bytes() == good and target.stat().st_ino != keeper.stat().st_ino
    assert any(entry["path"] == item["path"] for entry in receipt["skipped"])
    assert any(f["path"] == item["keeper"] for f in receipt["findings"])
    keeper_release = item["keeper"].split("/")[2]
    with pytest.raises(ValueError):  # Its cached validation no longer vouches for it.
        PackStore(store.root, discover=False)._candidate(store.packs / PACK_ID / keeper_release)
    # The target's release still validates, cached and directly.
    from ailectures.packs import load_release
    load_release(store.packs / PACK_ID / item["release"])
    PackStore(store.root, discover=False)._candidate(store.packs / PACK_ID / item["release"])
    assert file_digest(target) == item["sha256"]


def test_target_rewritten_in_place_is_not_replaced_or_certified(tmp_path):
    store, releases, _orphan = old_style_library(tmp_path)
    plan = plan_reclaim(store)
    item = plan["operations"]["links"][0]
    target = store.root / item["path"]
    stat = target.stat()
    data = bytearray(target.read_bytes())
    data[-1] ^= 0xFF
    with target.open("r+b") as stream:
        stream.write(bytes(data))
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    receipt = apply_reclaim(store, plan["plan_id"])
    assert target.read_bytes() == bytes(data)  # Reported, not repaired or replaced.
    assert any(entry["release"] == item["release"] for entry in receipt["uncertified"])
    with pytest.raises(ValueError):
        PackStore(store.root, discover=False)._candidate(store.packs / PACK_ID / item["release"])
