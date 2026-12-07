"""Publication boundaries exercised with independent, killable OS processes."""

import json
import select
import subprocess
import sys

from ailectures.packs import PackStore, export_release
from test_content_packs import source_pack


def start(root, source, hook=""):
    code = (
        """
import json, sys
from ailectures.packs import PackStore
from ailectures.core import Conflict
store = PackStore(sys.argv[1])
"""
        + hook
        + """
print('ready', flush=True)
sys.stdin.read(1)
try:
    print(json.dumps(store.install(sys.argv[2])), flush=True)
except Conflict:
    print('conflict', flush=True)
"""
    )
    return subprocess.Popen(
        [sys.executable, "-c", code, str(root), str(source)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def line(child):
    assert select.select([child.stdout], [], [], 15)[0], "child publication timed out"
    return child.stdout.readline().strip()


def run_pair(root, paths):
    children = [start(root, path) for path in paths]
    try:
        for child in children:
            assert line(child) == "ready"
        for child in children:
            child.stdin.write("x")
            child.stdin.flush()
        results = [line(child) for child in children]
        for child in children:
            assert child.wait(timeout=15) == 0, child.stderr.read()
        return results
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=15)


def test_independent_processes_merge_and_competing_revisions_conflict(tmp_path):
    root = tmp_path / "library"
    PackStore(root)
    paths = [tmp_path / "music", tmp_path / "stories"]
    for namespace, path in zip(["music", "stories"], paths):
        export_release(source_pack(namespace), path)
    results = run_pair(root, paths)
    assert all(result != "conflict" for result in results)
    store = PackStore(root)
    assert set(store.snapshot()["lectures"]) == {"music:001000", "stories:001000"}
    base = json.loads(results[0])["release"]
    revisions = [tmp_path / "a", tmp_path / "b"]
    for text, path in zip(["First revision.", "Second revision."], revisions):
        export_release(source_pack("music", text), path, parent=base)
    results = run_pair(root, revisions)
    assert results.count("conflict") == 1
    assert len(store.active()) == 2


def test_killed_activation_keeps_old_selection_and_complete_files_retry(tmp_path):
    root = tmp_path / "library"
    first = tmp_path / "first"
    export_release(source_pack(), first)
    store = PackStore(root)
    base = store.install(first)
    revision = tmp_path / "revision"
    updated = export_release(
        source_pack(text="A revised interval."), revision, parent=base["release"]
    )
    # compose runs after writing the new selection, inside its SQLite transaction.
    hook = """
def interrupted(rows, **_options):
    print('before-commit', flush=True)
    sys.stdin.read(1)
store.compose = interrupted
"""
    child = start(root, revision, hook)
    try:
        assert line(child) == "ready"
        child.stdin.write("x")
        child.stdin.flush()
        assert line(child) == "before-commit"
        # Another process can still read the prior committed catalog.
        assert PackStore(root).active()[0]["release"] == base["release"]
        child.kill()
        child.communicate(timeout=15)
        assert PackStore(root).active()[0]["release"] == base["release"]
        # Staged bytes become discoverable only after selection checks pass,
        # so a killed activation leaves no unregistered release candidate.
        assert not (root / "packs" / base["id"] / updated["release"]).exists()
        store.install(revision)
        assert store.active()[0]["release"] == updated["release"]
        assert (
            store.historical(base["release"], "music:001000")[0]["transcript"]
            != "A revised interval."
        )
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=15)


def revision_setup(tmp_path):
    root = tmp_path / "library"
    first = tmp_path / "first"
    export_release(source_pack(), first)
    store = PackStore(root)
    base = store.install(first)
    revision = tmp_path / "revision"
    updated = export_release(source_pack(text="A revised interval."), revision, parent=base["release"])
    return store, base, revision, updated


def test_failure_after_move_before_commit_restores_staging(tmp_path, monkeypatch):
    store, base, revision, updated = revision_setup(tmp_path)
    destination = store.packs / base["id"] / updated["release"]

    def failing(db):
        assert destination.is_dir()  # The bytes were in the pack tree ...
        raise OSError("simulated failure before commit")
    monkeypatch.setattr(store, "_write_lock", failing)
    try:
        store.install(revision)
    except OSError:
        pass
    else:
        raise AssertionError("activation should have failed")
    monkeypatch.undo()
    # ... and are gone again: discovery cannot activate the failed release.
    assert not destination.exists() and not list(store.packs.glob("*/.*.activating"))
    fresh = PackStore(store.root, discovery_roots=[], interval=0)
    fresh.snapshot()
    assert fresh.active()[0]["release"] == base["release"]
    store.install(revision)  # A retry converges.
    assert store.active()[0]["release"] == updated["release"]


def test_killed_after_move_before_commit_is_quarantined_not_activated(tmp_path):
    store, base, revision, updated = revision_setup(tmp_path)
    root = store.root
    destination = root / "packs" / base["id"] / updated["release"]
    hook = """
def interrupted(db):
    print('moved', flush=True)
    sys.stdin.read(1)
store._write_lock = interrupted
"""
    child = start(root, revision, hook)
    try:
        assert line(child) == "ready"
        child.stdin.write("x")
        child.stdin.flush()
        assert line(child) == "moved"
        assert destination.is_dir()
        # While the activation is in flight, discovery neither waits nor uses it.
        reader = PackStore(root, interval=0)
        reader.snapshot()
        assert reader.active()[0]["release"] == base["release"] and destination.is_dir()
        child.kill()
        child.communicate(timeout=15)
        reader.reconcile(force=True)
        assert reader.active()[0]["release"] == base["release"]
        assert not destination.exists() and not list(store.packs.glob("*/.*.activating"))
        quarantined, = (root / "recovered-activations").iterdir()
        assert (quarantined / "pack.json").is_file()  # Retained, not deleted.
        assert [item["action"] for item in reader.recovered_activations] == ["quarantined uncommitted activation"]
        store.install(revision)
        assert store.active()[0]["release"] == updated["release"]
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=15)


def test_marker_left_after_commit_is_cleared_without_moving_media(tmp_path):
    store, base, revision, updated = revision_setup(tmp_path)
    store.install(revision)
    marker = store.packs / base["id"] / f".{updated['release']}.activating"
    marker.write_text("{}")  # Died after commit, before removing its marker.
    reader = PackStore(store.root, interval=0)
    reader.snapshot()
    assert not marker.exists()
    assert reader.active()[0]["release"] == updated["release"]
    assert (store.packs / base["id"] / updated["release"] / "pack.json").is_file()
