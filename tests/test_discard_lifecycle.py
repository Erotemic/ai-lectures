"""Discarded custom readings: retained for the retention period, then explicit GC.

Ownership is the root's recorded workspace kind and intent is the discard
record; a custom reading promoted into the official library keeps official
retention.
"""
import json
import time

import pytest

from ailectures.custom_reader import create_draft, discard_draft
from ailectures.garbage import collect_garbage, garbage_plan
from ailectures.library import Library
from ailectures.state import ListenerState
from ailectures.workspaces import CUSTOM_READER, OFFICIAL, mark_workspace, workspace_kind

DAY = 86400


def age_discard(library, lecture_id, days):
    with library.store.connect() as db:
        db.execute("UPDATE custom_discards SET discarded_at=? WHERE lecture_id=?", (time.time() - days * DAY, lecture_id))


def release_of(library, pack_id):
    with library.store.connect() as db:
        release, = db.execute("SELECT release FROM releases WHERE pack_id=?", (pack_id,)).fetchone()
    return release, library.store.packs / pack_id / release


def discarded(library, text):
    draft = create_draft(library, text)
    discard_draft(library, draft["id"])
    return (draft, *release_of(library, draft["pack_id"]))


def test_discarded_reading_is_retained_then_collected_explicitly(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    kept = create_draft(library, "A reading the listener keeps.")
    assert workspace_kind(library.store.root) == CUSTOM_READER
    draft, release, directory = discarded(library, "A reading the listener discarded.")

    plan = garbage_plan(library)
    assert plan["workspace"] == CUSTOM_READER and plan["lifecycle"]["discarded_custom_readings"]
    assert plan["candidates"] == []
    assert any(item.get("lecture_id") == draft["id"] and item["reason"] == "Discarded within retention period"
               for item in plan["retained_recent"])

    age_discard(library, draft["id"], 31)
    plan = garbage_plan(library)
    candidate, = plan["candidates"]
    assert candidate["kind"] == "discarded-release" and candidate["release"] == release
    assert plan["reclaimable_bytes"] > 0 and directory.is_dir()  # Preview only.
    collect_garbage(library, plan["plan_id"])
    assert not directory.exists()
    with library.store.connect() as db:
        assert db.execute("SELECT 1 FROM releases WHERE release=?", (release,)).fetchone() is None
    assert set(library.snapshot()["lectures"]) == {kept["id"]}


def test_promoted_reading_in_the_official_library_keeps_official_retention(tmp_path):
    custom = Library(tmp_path / "readings", discover=False)
    draft = create_draft(custom, "A reading promoted into the official library.")
    _release, directory = release_of(custom, draft["pack_id"])
    official = Library(tmp_path / "library", discover=False)
    mark_workspace(official.store.root, OFFICIAL)
    official.store.install(directory)  # Explicit promotion (portable import).
    official.store.remove(draft["pack_id"])
    with official.store.connect() as db:
        # Even a discard-shaped record does not make official content collectable.
        db.execute("INSERT INTO custom_discards VALUES (?,?,?,?)",
                   (draft["id"], draft["pack_id"], "audio-x", time.time() - 365 * DAY))
    plan = garbage_plan(official, keep_days=0)
    assert plan["workspace"] == OFFICIAL and not plan["lifecycle"]["discarded_custom_readings"]
    assert not any(item.get("pack_id") == draft["pack_id"] for item in plan["candidates"])
    assert (official.store.packs / draft["pack_id"]).is_dir()
    with pytest.raises(ValueError, match="custom reader workspace"):
        discard_draft(official, draft["id"])


def test_missing_discard_records_and_references_are_retained(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    legacy, _release, legacy_dir = discarded(library, "Discarded before discard records existed.")
    with library.store.connect() as db:
        db.execute("DELETE FROM custom_discards WHERE lecture_id=?", (legacy["id"],))
    heard, heard_release, heard_dir = discarded(library, "Discarded after someone listened.")
    age_discard(library, heard["id"], 365)
    state = ListenerState(library.store.state)
    who = state.create_profile("Listener")["id"]
    with state.connect() as db:
        db.execute("INSERT INTO progress VALUES (?,?,?,?)", (who, heard["id"], 1, json.dumps({"release": heard_release})))
    plan = garbage_plan(library, keep_days=0)
    assert plan["candidates"] == []
    reasons = {item["lecture_id"]: item["reason"] for item in plan["retained_recent"] if "lecture_id" in item}
    assert reasons[legacy["id"]].startswith("No discard record")
    assert reasons[heard["id"]].startswith("Referenced by listener history")
    assert legacy_dir.is_dir() and heard_dir.is_dir()


def test_restored_reading_is_not_collected(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    draft, _release, directory = discarded(library, "Discarded, then restored.")
    age_discard(library, draft["id"], 365)
    library.store.install(directory)  # Explicit restore of the same release.
    plan = garbage_plan(library, keep_days=0)
    assert not any(item.get("lecture_id") == draft["id"] for item in plan["candidates"])
    # The restore withdrew the discard, so an ordinary deactivation later is
    # not a discard and gives no basis for collection.
    library.store.remove(draft["pack_id"])
    with library.store.connect() as db:
        assert db.execute("SELECT 1 FROM custom_discards WHERE lecture_id=?", (draft["id"],)).fetchone() is None
    plan = garbage_plan(library, keep_days=0)
    assert not any(item.get("lecture_id") == draft["id"] for item in plan["candidates"])
    assert directory.is_dir()


def test_discard_record_left_by_an_earlier_restore_is_withdrawn(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    draft, _release, directory = discarded(library, "Restored before restores cleared discards.")
    library.store.install(directory)
    with library.store.connect() as db:  # The state an earlier restore left behind.
        db.execute("INSERT INTO custom_discards VALUES (?,?,?,?)",
                   (draft["id"], draft["pack_id"], "audio-x", time.time() - 365 * DAY))
    library.store.remove(draft["pack_id"])
    plan = garbage_plan(library, keep_days=0)
    assert not any(item.get("lecture_id") == draft["id"] for item in plan["candidates"])


def test_workspace_markers_cannot_be_reinterpreted(tmp_path):
    from ailectures.web import create_app

    root = tmp_path / "library"
    create_app(root, custom_reader_root=tmp_path / "readings")
    assert workspace_kind(root) == OFFICIAL and workspace_kind(tmp_path / "readings") == CUSTOM_READER
    with pytest.raises(ValueError, match="custom reader workspace"):
        create_app(tmp_path / "readings", custom_reader_root=tmp_path / "other")
    with pytest.raises(ValueError):
        mark_workspace(root, CUSTOM_READER)


def test_cli_opens_a_custom_root_in_its_own_scope(tmp_path, monkeypatch, capsys):
    from ailectures.__main__ import main
    from ailectures.catalog import RepositoryCatalog

    library = Library(tmp_path / "readings", discover=False)
    create_draft(library, "A reading opened from the command line.")
    checkout = tmp_path / "checkout"
    (checkout / "content").mkdir(parents=True)
    monkeypatch.chdir(checkout)  # Where the CLI would default to composing the repository.
    with pytest.raises(SystemExit) as refused:
        main(["--library", str(library.store.root), "gc", "--repository", str(checkout)])
    assert refused.value.code == 1

    def composed(*_args, **_kwargs):
        raise AssertionError("a custom root composed repository sources")
    monkeypatch.setattr(RepositoryCatalog, "__init__", composed)
    capsys.readouterr()
    main(["--library", str(library.store.root), "gc"])
    assert json.loads(capsys.readouterr().out)["workspace"] == CUSTOM_READER
    main(["--library", str(library.store.root), "list"])
    # Commands that read lectures read the custom root's own reading.
    capsys.readouterr()
    main(["--library", str(library.store.root), "word-cloud", "--find", "command line", "--find-only", "--json"])
    assert json.loads(capsys.readouterr().out)["lookup"]["lectures"] == 1
