from copy import deepcopy

from starlette.testclient import TestClient

from ailectures.core import digest, lecture_revision
from ailectures.jobs import JobStore
from ailectures.packs import export_release
from ailectures.web import create_app
from test_content_packs import media_for, source_pack


def test_lecture_controls_pass_narrator_and_course_batches_skip_non_audio(tmp_path):
    class Producer:
        def __init__(self):
            self.requests = []
            self.probes = []

        def profile_catalog(self, *, probe=False):
            self.probes.append(probe)
            return dict(profiles=[], tools_available=True)

        def prepare(self, key, profile, **settings):
            from ailectures.audio_status import require_audio_input

            require_audio_input(pack["lectures"][key], revision=settings.get("revision"),
                                spoken_sha256=settings.get("spoken_sha256"))
            self.requests.append((key, profile, settings))
            return dict(id="requested")

        def prepare_many(self, keys, profile, **settings):
            self.requests.append((keys, profile, settings))
            return [dict(id="requested") for key in keys]

        def tick(self):
            pass

        def close(self):
            pass

    pack = source_pack()
    visual = deepcopy(pack["lectures"]["music:001000"])
    visual.update(id="music:002000", kind="presentation", title="A visual companion")
    visual["revision"] = lecture_revision(visual)
    pack["lectures"][visual["id"]] = visual
    pack["courses"]["music:main"]["lectures"] += [visual["id"], "missing:001000"]
    export_release(pack, tmp_path / "pack")
    producer = Producer()
    app = create_app(tmp_path / "library", generation_manager=producer)
    app.state.library.store.install(tmp_path / "pack")
    with TestClient(app) as client:
        assert client.get("/api/library/production?probe=0").status_code == 200
        assert producer.probes == [False]
        selection = dict(
            lecture_id="music:001000",
            revision=pack["lectures"]["music:001000"]["revision"],
            profile="narrator-b",
            voice="af_heart",
            speed=1.1,
        )
        assert (
            client.post("/api/library/production/prepare", json=selection).status_code
            == 202
        )
        assert producer.requests[-1] == (
            "music:001000",
            "narrator-b",
            dict(voice="af_heart", speed=1.1, revision=selection["revision"], spoken_sha256=None),
        )
        assert (
            client.post(
                "/api/library/production/prepare",
                json=dict(selection, revision="older"),
            ).status_code
            == 409
        )
        assert len(producer.requests) == 1
        assert (
            client.post(
                "/api/library/production/prepare",
                json=dict(
                    course_id="music:main", profile="narrator-b", voice="af_heart"
                ),
            ).status_code
            == 202
        )
        assert producer.requests[-1][0] == ["music:001000"]


def test_bulk_generation_checks_current_audio_and_whole_jobs(tmp_path):
    pack = source_pack()
    complete, partial, missing, pending, visual = [f"music:{index:03}000" for index in range(1, 6)]
    for key in (partial, missing, pending, visual):
        row = deepcopy(pack["lectures"][complete])
        row.update(id=key, kind="presentation" if key == visual else "audio")
        row["revision"] = lecture_revision(row)
        pack["lectures"][key] = row

    class Producer:
        def __init__(self):
            self.queue = JobStore(tmp_path / "jobs")
            self.requests = []

        def prepare_many(self, keys, profile, **settings):
            self.requests.append((keys, profile, settings))
            return [{"lecture_id": key} for key in keys]

        def active_audio(self):
            return self.queue.active_audio()

        def tick(self):
            pass

        def close(self):
            pass

    complete_media = media_for(pack, tmp_path)
    partial_media = media_for({"lectures": {partial: pack["lectures"][partial]}}, tmp_path, variant="partial", complete=False)
    export_release(pack, tmp_path / "pack", media=[complete_media, partial_media])
    producer = Producer()
    current = pack["lectures"][pending]["spoken_sha256"]
    spec = {"row": {"id": pending, "spoken_sha256": current}, "profile": "other-voice"}
    producer.queue.enqueue([(digest("pending"), spec)])
    older = {"row": {"id": missing, "spoken_sha256": "earlier"}, "profile": "other-voice"}
    producer.queue.enqueue([(digest("earlier"), older)])
    same_text = dict(
        row={"id": partial, "spoken_sha256": current},
        profile="narrator-b", voice="af_heart", speed=1,
    )
    producer.queue.enqueue([(digest("blocks"), same_text)], blocks=[0])

    app = create_app(tmp_path / "library", generation_manager=producer)
    app.state.library.store.install(tmp_path / "pack")
    with TestClient(app) as client:
        url = "/api/library/production/prepare"
        request = dict(
            lecture_ids=[complete, partial, missing, missing, pending, visual],
            profile="narrator-b", voice="af_heart",
        )
        active = client.get("/api/library/production/jobs?active=1").json()["jobs"]
        assert {job["lecture_id"] for job in active} == {pending, missing, partial}
        assert all("inventory" not in job and "specification" not in job for job in active)
        result = client.post(url, json=dict(request, coverage="any"))
        assert result.status_code == 202
        assert producer.requests[-1] == (
            [partial, missing], "narrator-b",
            dict(voice="af_heart", speed=1, skip_active_audio=True),
        )
        result = client.post(url, json=dict(request, coverage="voice"))
        assert result.status_code == 202
        assert producer.requests[-1][0] == [complete, partial, missing, pending]
        result = client.post(url, json=dict(request, coverage="any", lecture_ids=[complete, pending, visual]))
        assert result.status_code == 202
        assert result.json() == {"jobs": []}
        assert len(producer.requests) == 2

    # Even if a simultaneous request selects another voice, the queue's write
    # transaction admits just one whole job for the same current speech.
    duplicate = dict(spec, profile="narrator-b")
    assert producer.queue.enqueue([(digest("duplicate"), duplicate)], skip_active_audio=True) == []
    assert producer.queue.enqueue([(digest("whole"), same_text)], skip_active_audio=True) == [digest("whole")]
