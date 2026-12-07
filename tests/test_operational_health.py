"""Operational health projection and custom-workspace persistence guard."""
import time

from starlette.testclient import TestClient

import ailectures.health as health
from ailectures.web import create_app


def test_health_reports_reconciliation_jobs_and_quarantined_publications(tmp_path):
    root = tmp_path / "official"
    app = create_app(root, custom_reader_root=tmp_path / "drafts", interval=0.05)
    with TestClient(app) as client:
        deadline = time.monotonic() + 5
        while client.get("/api/library/health").json()["reconciliation"]["last_success"] is None:
            assert time.monotonic() < deadline, "reconciliation never succeeded"
            time.sleep(0.02)
        report = client.get("/api/library/health").json()
        assert report["status"] == "ok" and report["warnings"] == []
        assert report["workspace"] == "official"
        assert report["custom_workspace"]["enabled"] is True
        assert report["production"]["states"] == {}
        custom = client.get("/custom-reader/api/library/health").json()
        assert custom["workspace"] == "custom" and custom["library_root"] == str((tmp_path / "drafts").resolve())

        # An interrupted publication quarantined by activation recovery.
        (root / "recovered-activations" / "abc-1234").mkdir(parents=True)
        # A failed preparation request.
        from ailectures.jobs import JobStore
        store = JobStore(root / "state")
        with store.connect() as db:
            db.execute("INSERT INTO jobs (id, specification, state, error, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                       ("0" * 64, '{"row": {"id": "music:001000"}}', "failed", "backend unreachable", time.time(), time.time()))
        report = client.get("/api/library/health").json()
        assert report["status"] == "degraded"
        assert report["catalog"]["quarantined_activations"] == ["abc-1234"]
        assert report["production"]["states"] == {"failed": 1}
        failure, = report["production"]["recent_failures"]
        assert failure["lecture_id"] == "music:001000" and failure["error"] == "backend unreachable"
        assert len(report["warnings"]) == 2


def test_default_custom_root_on_container_layer_is_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "_mounts", lambda: [("/", "overlay")])
    app = create_app(tmp_path / "library")
    assert app.state.custom_reader is None
    with TestClient(app) as client:
        assert client.get("/custom-reader/").status_code == 404
        report = client.get("/api/library/health").json()
        assert report["custom_workspace"]["enabled"] is False
        assert report["status"] == "degraded"
    assert not (tmp_path / "library-custom-reader").exists()
    # An explicitly configured root is the operator's decision; it is reported.
    explicit = create_app(tmp_path / "library", custom_reader_root=tmp_path / "readings")
    assert explicit.state.custom_reader is not None
    with TestClient(explicit) as client:
        report = client.get("/api/library/health").json()
        assert report["custom_workspace"]["enabled"] and report["custom_workspace"]["ephemeral"]
        assert report["status"] == "degraded"


def test_container_layer_detection_uses_the_nearest_mount(tmp_path, monkeypatch):
    mounts = [("/", "overlay"), (str(tmp_path / "volume"), "ext4")]
    monkeypatch.setattr(health, "_mounts", lambda: mounts)
    assert health.container_layer(tmp_path / "volume" / "readings")
    (tmp_path / "volume").mkdir()
    assert not health.container_layer(tmp_path / "volume" / "readings")
    assert health.container_layer(tmp_path / "elsewhere")
    monkeypatch.setattr(health, "_mounts", lambda: [("/", "ext4")])
    assert not health.container_layer(tmp_path / "elsewhere")


def test_custom_workspace_tests_do_not_depend_on_the_host_filesystem(tmp_path):
    # The suite-wide fixture fixes the mount table; even on an overlay CI
    # runner the default custom root is used.
    assert not health.container_layer(tmp_path / "library-custom-reader")
    app = create_app(tmp_path / "library")
    assert app.state.custom_reader is not None
