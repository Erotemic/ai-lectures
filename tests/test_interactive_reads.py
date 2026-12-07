"""Interactive reads do no discovery or full re-parsing; background work keeps them warm."""
from copy import deepcopy
import json
import time

from starlette.testclient import TestClient

from ailectures.jobs import JobStore
from ailectures.library import Library
from ailectures.packs import PackStore, export_release
from ailectures.web import create_app
from test_content_packs import media_for, source_pack


def audio_addon(pack, tmp_path, name, variant):
    addon = deepcopy(pack)
    addon["id"] = "music-audio"
    addon["courses"] = {}
    directory = tmp_path / name
    export_release(addon, directory, media=[media_for(addon, tmp_path, variant=variant)], kind="media")
    return directory


def library_with_audio(tmp_path):
    pack = source_pack()
    base = export_release(pack, tmp_path / "base")
    library = Library(tmp_path / "library", discover=False)
    library.store.install(tmp_path / "base")
    library.store.install(audio_addon(pack, tmp_path, "audio-a", "narrator-a"))
    return library, pack, base["release"]


def test_recomposition_reuses_parsed_releases_and_matches_a_fresh_store(tmp_path):
    library, pack, _base = library_with_audio(tmp_path)
    store = library.store
    first = store.snapshot(copy=False)
    source_release = first["lectures"]["music:001000"]["origin"]["release"]
    parsed = store._parsed[source_release]
    parent = next(p["release"] for p in first["packs"] if p["id"] == "music-audio")
    addon = deepcopy(pack)
    addon["id"], addon["courses"] = "music-audio", {}
    export_release(addon, tmp_path / "audio-b", media=[media_for(addon, tmp_path, variant="narrator-b")],
                   kind="media", parent=parent)
    store.install(tmp_path / "audio-b")
    second = store.snapshot(copy=False)
    # The unchanged source release was not parsed again; the replaced media
    # release left the cache, and the result equals a fresh composition.
    assert store._parsed[source_release] is parsed
    assert parent not in store._parsed
    fresh = PackStore(store.root, discover=False).snapshot()
    assert json.dumps(second["lectures"], sort_keys=True) == json.dumps(fresh["lectures"], sort_keys=True)
    assert second["generation"] == fresh["generation"]
    variants = {r["variant"] for r in second["lectures"]["music:001000"]["recordings"]}
    assert variants == {"narrator-b"}
    # Composition never edits the shared parsed catalogs.
    assert all("narrator-b" != r["variant"] for r in parsed["lectures"]["music:001000"]["recordings"])


def test_content_generation_ignores_published_audio(tmp_path):
    library, _pack, base = library_with_audio(tmp_path)
    before = library.snapshot(copy=False)
    library.store.remove("music-audio")
    audio_only = library.snapshot(copy=False)
    assert audio_only["generation"] != before["generation"]
    assert audio_only["content_generation"] == before["content_generation"]
    revised = source_pack(text="A revised lecture about the octave.")
    export_release(revised, tmp_path / "revised", parent=base)
    library.store.install(tmp_path / "revised")
    assert library.snapshot(copy=False)["content_generation"] != before["content_generation"]



def test_standalone_media_packs_change_content_and_publications_do_not(tmp_path):
    # A media pack that is the only provider of its lectures and collections
    # is authored content: installing or removing it changes the identity
    # clients use to keep loaded details; a new audio release does not.
    library = Library(tmp_path / "library", discover=False)
    empty = library.snapshot(copy=False)["content_generation"]
    standalone = source_pack("stories")
    standalone["id"] = "stories-audio"
    first = export_release(standalone, tmp_path / "audio-a", kind="media",
                           media=[media_for(standalone, tmp_path, variant="narrator-a")])
    library.store.install(tmp_path / "audio-a")
    installed = library.snapshot(copy=False)
    assert "stories:001000" in installed["lectures"] and "stories:main" in installed["courses"]
    assert installed["content_generation"] != empty
    export_release(standalone, tmp_path / "audio-b", kind="media", parent=first["release"],
                   media=[media_for(standalone, tmp_path, variant="narrator-b")])
    library.store.install(tmp_path / "audio-b")
    republished = library.snapshot(copy=False)
    assert republished["generation"] != installed["generation"]
    assert republished["content_generation"] == installed["content_generation"]
    library.store.remove("stories-audio")
    removed = library.snapshot(copy=False)
    assert "stories:001000" not in removed["lectures"]
    assert removed["content_generation"] == empty


def test_published_audio_for_source_lectures_keeps_content_generation(tmp_path):
    library, pack, _base = library_with_audio(tmp_path)
    before = library.snapshot(copy=False)
    parent = next(p["release"] for p in before["packs"] if p["id"] == "music-audio")
    addon = deepcopy(pack)
    addon["id"], addon["courses"] = "music-audio", {}
    export_release(addon, tmp_path / "audio-b", media=[media_for(addon, tmp_path, variant="narrator-b")],
                   kind="media", parent=parent)
    library.store.install(tmp_path / "audio-b")
    after = library.snapshot(copy=False)
    assert after["generation"] != before["generation"]
    assert after["content_generation"] == before["content_generation"]

def test_reads_leave_discovery_and_source_scans_to_the_background(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    library = Library(tmp_path / "library", discovery_roots=[incoming], interval=0)
    library.snapshot(copy=False)
    library.store.reconcile_on_read = library.refresh_sources_on_read = False
    export_release(source_pack(), incoming / "music")
    scans = []
    original = library.store.reconcile
    monkeypatch.setattr(library.store, "reconcile", lambda **kw: (scans.append(kw), original(**kw))[1])
    assert "music:001000" not in library.snapshot(copy=False)["lectures"]
    assert scans == []  # An ordinary read did not scan the filesystem.
    assert "music:001000" in library.refresh_in_background()["lectures"]
    assert len(scans) == 1
    export_release(source_pack("stories"), incoming / "stories")
    assert "stories:001000" in library.snapshot(refresh=True, copy=False)["lectures"]  # Explicit refresh still scans.


def test_server_reads_switch_to_background_reconciliation_after_its_first_cycle(tmp_path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    export_release(source_pack(), incoming / "music")
    app = create_app(tmp_path / "library", discovery_roots=[incoming], interval=0.05)
    library = app.state.library
    with TestClient(app) as client:
        # Before the first background cycle, reads still find what is on disk.
        assert "music:001000" in {row["id"] for row in client.get("/api/library/catalog?view=navigation").json()["lectures"]}
        deadline = time.monotonic() + 10
        while library.store.reconcile_on_read and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not library.store.reconcile_on_read and not library.refresh_sources_on_read
        export_release(source_pack("stories"), incoming / "stories")
        while time.monotonic() < deadline:
            ids = {row["id"] for row in client.get("/api/library/catalog?view=navigation").json()["lectures"]}
            if "stories:001000" in ids:
                break
            time.sleep(0.02)
        assert "stories:001000" in ids  # Found by the background loop.
        document = client.get("/api/library/catalog?view=navigation").json()
        assert document["content_generation"] and document["generation"]


def job_row(job_id, state, updated_at):
    specification = {"row": {"id": "music:001000", "transcript": "x" * 1000}}
    return (job_id, json.dumps(specification), state, updated_at, updated_at)


def test_finished_job_history_is_counted_and_paged(tmp_path):
    jobs = JobStore(tmp_path)
    with jobs.connect() as db:
        rows = [job_row(f"{n:064x}", state, n) for n, state in enumerate(
            ["ready"] * 30 + ["cancelled"] * 5 + ["queued", "running", "failed", "cleared"])]
        db.executemany("INSERT INTO jobs (id, specification, state, created_at, updated_at) VALUES (?,?,?,?,?)", rows)
    assert [job["state"] for job in jobs.list_current()] == ["queued", "running", "failed"]
    page, total = jobs.list_finished(10)
    assert total == 35 and len(page) == 10
    assert [job["updated_at"] for job in page] == list(range(34, 24, -1))  # Newest first.
    assert jobs.list_finished(0) == ([], 35)
    later, _ = jobs.list_finished(10, offset=30)
    assert len(later) == 5


class Production:
    def __init__(self):
        self.calls = []

    def current(self):
        self.calls.append("current")
        return [dict(id="a", lecture_id="music:001000", state="queued")]

    def finished(self, limit):
        self.calls.append(("finished", limit))
        return [dict(id="b", lecture_id="music:001000", state="ready", updated_at=1)][:limit], 7

    def list(self, lecture_id=None):
        raise AssertionError("the Production poll must not list every historical job")

    def tick(self):
        pass


def test_production_poll_loads_current_jobs_and_history_on_demand(tmp_path):
    producer = Production()
    client = TestClient(create_app(tmp_path / "library", generation_manager=producer))
    closed = client.get("/api/library/production/jobs?scope=current&history=0").json()
    assert [job["id"] for job in closed["jobs"]] == ["a"]
    assert closed["history"] == [] and closed["history_total"] == 7
    opened = client.get("/api/library/production/jobs?scope=current&history=20").json()
    assert [job["id"] for job in opened["history"]] == ["b"]
    assert producer.calls == ["current", ("finished", 0), "current", ("finished", 20)]
    assert client.get("/api/library/production/jobs?scope=current&history=9999").status_code == 400


def test_server_timing_reports_endpoints_without_paths(tmp_path):
    client = TestClient(create_app(tmp_path / "library"))
    response = client.get("/api/library/lectures/music:404404")
    assert response.headers["server-timing"].startswith("app;dur=")
    client.get("/api/library/catalog?view=search&id=private%20words")
    endpoints = client.get("/api/library/health").json()["request_timings"]["endpoints"]
    labels = {row["endpoint"] for row in endpoints}
    assert {"GET catalog", "GET lecture"} <= labels
    assert not any("404404" in label or "private" in label for label in labels)
    assert all(row["p95_ms"] >= row["p50_ms"] >= 0 for row in endpoints)
