"""Server side of the shared audio availability contract (no TTS required)."""
import json
from pathlib import Path

import pytest

from ailectures.audio_status import availability, has_complete_audio, published_status

CONTRACT = json.loads(Path(__file__).with_name("audio_status_contract.json").read_text())


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda case: case["name"])
def test_published_status_contract(case):
    status = published_status(case["row"], case["earlier_release"])
    assert status == case["status"]
    for scope, expected in case["availability"].items():
        settings = CONTRACT["settings"][scope]
        assert availability(status, settings) == expected, scope
        assert has_complete_audio(case["row"], settings) == (expected == "complete"), scope


def test_catalog_and_detail_serve_the_same_projection(tmp_path):
    from starlette.testclient import TestClient

    from ailectures.packs import PackStore, export_release
    from ailectures.web import create_app
    from test_content_packs import media_for, source_pack

    pack = source_pack()
    complete = media_for(pack, tmp_path)
    partial = media_for(pack, tmp_path, variant="narrator-b", complete=False)
    export_release(pack, tmp_path / "release", media=[complete, partial])
    PackStore(tmp_path / "library").install(tmp_path / "release")
    for playback_only in (False, True):
        with TestClient(create_app(tmp_path / "library", playback_only=playback_only)) as client:
            detail = client.get("/api/library/lectures/music:001000").json()
            status = detail["audio_status"]
            assert status["availability"] == "complete"
            assert sorted((n["variant"], n["complete"], n["blocks"], n["total"]) for n in status["narrations"]) == [
                ("narrator-a", True, 1, 1), ("narrator-b", False, 0, 1)]
            for view in ("navigation", "full"):
                rows = client.get("/api/library/catalog", params={"view": view}).json()["lectures"]
                assert rows[0]["audio_status"] == status, view
            # Compact navigation rows no longer duplicate recording summaries.
            navigation = client.get("/api/library/catalog", params={"view": "navigation"}).json()
            assert "recordings" not in navigation["lectures"][0]


@pytest.mark.parametrize("case", CONTRACT["requests"], ids=lambda case: case["name"])
def test_request_status_contract(case):
    from ailectures.audio_status import request_status

    assert request_status(case["job"], case["row"]) == case["status"]
