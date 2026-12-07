"""Discarded custom readings: retained for the retention period, then explicit GC."""
import json
import time

from ailectures.custom_reader import create_draft, discard_draft
from ailectures.garbage import collect_garbage, garbage_plan
from ailectures.library import Library
from ailectures.state import ListenerState

DAY = 86400


def age_retirement(library, pack_id, days):
    with library.store.connect() as db:
        db.execute("UPDATE retirements SET retired_at=? WHERE pack_id=?", (time.time() - days * DAY, pack_id))


def discarded(library, text):
    draft = create_draft(library, text)
    discard_draft(library, draft["id"])
    with library.store.connect() as db:
        release, = db.execute("SELECT release FROM releases WHERE pack_id=?", (draft["pack_id"],)).fetchone()
    return draft, release, library.store.packs / draft["pack_id"] / release


def test_discarded_reading_is_retained_then_collected_explicitly(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    kept = create_draft(library, "A reading the listener keeps.")
    draft, release, directory = discarded(library, "A reading the listener discarded.")
    with library.store.connect() as db:
        retired_at, = db.execute("SELECT retired_at FROM retirements WHERE pack_id=?", (draft["pack_id"],)).fetchone()
    assert time.time() - retired_at < 60

    plan = garbage_plan(library)
    assert plan["candidates"] == []
    assert any(item.get("lecture_id") == draft["id"] and item["reason"] == "Discarded within retention period"
               for item in plan["retained_recent"])

    age_retirement(library, draft["pack_id"], 31)
    plan = garbage_plan(library)
    candidate, = plan["candidates"]
    assert candidate["kind"] == "discarded-release" and candidate["release"] == release
    assert plan["reclaimable_bytes"] > 0 and directory.is_dir()  # Preview only.
    collect_garbage(library, plan["plan_id"])
    assert not directory.exists()
    with library.store.connect() as db:
        assert db.execute("SELECT 1 FROM releases WHERE release=?", (release,)).fetchone() is None
        assert db.execute("SELECT 1 FROM retirements WHERE pack_id=?", (draft["pack_id"],)).fetchone() is None
    assert set(library.snapshot()["lectures"]) == {kept["id"]}


def test_unknown_discard_time_and_listener_references_are_retained(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    legacy, _release, legacy_dir = discarded(library, "Discarded before discard times were recorded.")
    with library.store.connect() as db:
        db.execute("DELETE FROM retirements WHERE pack_id=?", (legacy["pack_id"],))
    heard, heard_release, heard_dir = discarded(library, "Discarded after someone listened.")
    age_retirement(library, heard["pack_id"], 365)
    state = ListenerState(library.store.state)
    who = state.create_profile("Listener")["id"]
    with state.connect() as db:
        db.execute("INSERT INTO progress VALUES (?,?,?,?)", (who, heard["id"], 1, json.dumps({"release": heard_release})))
    plan = garbage_plan(library)
    assert plan["candidates"] == []
    reasons = {item["lecture_id"]: item["reason"] for item in plan["retained_recent"] if "lecture_id" in item}
    assert reasons[legacy["id"]].startswith("Discard time unknown")
    assert reasons[heard["id"]].startswith("Referenced by listener history")
    assert legacy_dir.is_dir() and heard_dir.is_dir()


def test_reactivated_pack_has_no_retirement(tmp_path):
    library = Library(tmp_path / "readings", discover=False)
    draft, _release, directory = discarded(library, "Discarded, then restored.")
    library.store.install(directory)  # Explicit restore of the same release.
    with library.store.connect() as db:
        assert db.execute("SELECT 1 FROM retirements WHERE pack_id=?", (draft["pack_id"],)).fetchone() is None
