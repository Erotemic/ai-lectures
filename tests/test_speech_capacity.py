"""Shared speech-backend admission across engines, jobs and workspaces.

A controlled in-process backend; no TTS server is required.
"""
import shutil
import threading
import time

import pytest

from dkvis.presentation import speech_capacity
from dkvis.presentation.audio_jobs import GenerationCancelled
from dkvis.presentation.speech_capacity import BackendGate, backend_identity


class Owner:
    """Stands in for a live engine declaring its worker count."""


def test_backend_identity_names_the_server_not_the_api_path():
    assert backend_identity("http://TTS.local/v1/audio/speech") == "http://tts.local:80"
    assert backend_identity("http://tts.local:80/") == "http://tts.local:80"
    assert backend_identity("https://tts.local") == "https://tts.local:443"
    assert backend_identity("http://tts.local:8001/v1") != backend_identity("http://tts.local:8002/v1")
    assert backend_identity("http://[::1]:9/x") == "http://[::1]:9"


def test_limit_is_the_largest_live_declaration_or_explicit(monkeypatch):
    gate, a, b = BackendGate("http://x:1"), Owner(), Owner()
    assert gate.limit == 1
    gate.declare(a, 2)
    gate.declare(b, 4)
    assert gate.limit == 4
    gate.withdraw(b)
    assert gate.limit == 2
    monkeypatch.setenv(speech_capacity.ENVIRONMENT_LIMIT, "3")
    assert gate.limit == 3
    monkeypatch.setenv(speech_capacity.ENVIRONMENT_LIMIT, "0")
    with pytest.raises(ValueError):
        gate.limit


def hold(gate, kind, order, release, **kwargs):
    def run():
        try:
            with gate.slot(kind, **kwargs):
                order.append(kind)
                release.wait(5)
        except GenerationCancelled:
            order.append("cancelled:" + kind)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail("condition not reached")


def test_interactive_work_is_admitted_before_waiting_background_work():
    gate, owner = BackendGate("http://x:2"), Owner()
    gate.declare(owner, 1)
    order, first, rest = [], threading.Event(), threading.Event()
    blocker = hold(gate, "cache", order, first)
    wait_until(lambda: order == ["cache"])
    threads = [hold(gate, "prefetch", order, rest)]
    wait_until(lambda: gate.snapshot()["waiting"] == {"prefetch": 1})
    threads.append(hold(gate, "cache", order, rest))
    threads.append(hold(gate, "playback", order, rest))
    wait_until(lambda: sum(gate.snapshot()["waiting"].values()) == 3)
    first.set()
    rest.set()
    for thread in [blocker, *threads]:
        thread.join(5)
    assert order == ["cache", "playback", "cache", "prefetch"]
    snapshot = gate.snapshot()
    assert snapshot["active"] == 0 and snapshot["waiting"] == {} and snapshot["admitted"] == 4


def test_aging_prevents_indefinite_starvation_of_background_work(monkeypatch):
    monkeypatch.setattr(speech_capacity, "AGING_SECONDS", 0.05)
    gate, owner = BackendGate("http://x:3"), Owner()
    gate.declare(owner, 1)
    order, first, rest = [], threading.Event(), threading.Event()
    blocker = hold(gate, "playback", order, first)
    wait_until(lambda: order == ["playback"])
    background = hold(gate, "cache", order, rest)
    wait_until(lambda: gate.snapshot()["waiting"] == {"cache": 1})
    time.sleep(0.2)  # Four aging periods: older background work now ranks first.
    late = hold(gate, "playback", order, rest)
    wait_until(lambda: sum(gate.snapshot()["waiting"].values()) == 2)
    first.set()
    rest.set()
    for thread in (blocker, background, late):
        thread.join(5)
    assert order == ["playback", "cache", "playback"]


def test_cancelled_waiters_leave_and_failures_release_slots():
    gate, owner = BackendGate("http://x:4"), Owner()
    gate.declare(owner, 1)
    order, release, cancel = [], threading.Event(), threading.Event()
    blocker = hold(gate, "cache", order, release)
    wait_until(lambda: order == ["cache"])
    progress = {}

    def cancelled():
        if cancel.is_set():
            raise GenerationCancelled("cancelled")
    waiter = hold(gate, "playback", order, release, cancelled=cancelled, progress=progress)
    wait_until(lambda: progress.get("capacity") == "waiting")
    assert progress["upstream_state"] == "queued"
    cancel.set()
    waiter.join(5)
    assert order == ["cache", "cancelled:playback"]
    release.set()
    blocker.join(5)
    with pytest.raises(RuntimeError):
        with gate.slot("cache"):
            raise RuntimeError("backend failure")
    assert gate.snapshot()["active"] == 0
    with gate.slot("cache"):  # The failed request returned its slot.
        assert gate.snapshot()["active"] == 1


def test_two_workspaces_and_concurrent_jobs_share_one_backend_limit(tmp_path, monkeypatch):
    from ailectures.production import GenerationManager
    from test_production_recovery import finished, manager_for, setup_library

    monkeypatch.delenv(speech_capacity.ENVIRONMENT_LIMIT, raising=False)
    # A port of its own keeps engines from other tests out of this gate.
    port = 20000 + abs(hash(str(tmp_path))) % 20000
    text = "\n\n".join(f"Passage {n} gives one clear idea and an example to remember." * 4 for n in range(5))
    roots = []
    for name in ("official", "custom"):
        (tmp_path / name).mkdir()
        library, _pack, _manifest, audio, config = setup_library(tmp_path / name, monkeypatch, text=text)
        config.write_text(config.read_text().replace("127.0.0.1:1", f"127.0.0.1:{port}"))
        roots.append((library, config))
    monkeypatch.setattr(GenerationManager, "speech_workers", lambda self, endpoint, model: 3)
    lock, active, peak, calls = threading.Lock(), [0], [0], []

    def sender(text, settings, dest):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            calls.append(text)
        try:
            time.sleep(0.2)  # Long enough that ungated jobs overlap (peak 6).
            shutil.copyfile(audio, dest)
        finally:
            with lock:
                active[0] -= 1

    gate = speech_capacity.gate(f"http://127.0.0.1:{port}")
    before = gate.admitted
    managers = [manager_for(library, config, sender) for library, config in roots]
    try:
        requests = [manager.prepare("music:001000", "test") for manager in managers]
        results = {}
        threads = [threading.Thread(target=lambda m=m, r=r: results.__setitem__(r["id"], finished(m, r["id"])))
                   for m, r in zip(managers, requests)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        assert {result["state"] for result in results.values()} == {"ready"}
        # Each engine alone would run three requests; together they still do.
        assert peak[0] <= 3
        pages = managers[0].status(requests[0]["id"])["inventory"]["total"]
        assert pages >= 4 and len(calls) == 2 * pages
        # Every admission was a real synthesis; cache hits never take a slot.
        assert gate.admitted - before == len(calls)
        assert gate.snapshot()["active"] == 0
        diagnostics = {item["backend"]: item for item in speech_capacity.snapshot()}
        # Finished jobs closed their engines, withdrawing their declarations.
        assert diagnostics[f"http://127.0.0.1:{port}"]["limit"] is None
        # Recorded service time excludes the backend admission wait.
        import sqlite3
        rows = []
        for library, _config in roots:
            for database in library.store.root.rglob("generation-times.sqlite3"):
                with sqlite3.connect(database) as db:
                    rows += db.execute("SELECT seconds, wait_seconds, synthesis_seconds, postprocess_seconds "
                                       "FROM completed").fetchall()
        assert len(rows) == len(calls)
        assert all(abs(seconds - (synthesis + post)) < 1e-6 and synthesis >= 0.2 for seconds, _w, synthesis, post in rows)
        by_kind = diagnostics[f"http://127.0.0.1:{port}"]["by_kind"]
        # Each row's admission wait is the gate's own measurement (whether or
        # not scheduling made these jobs contend), not part of service time.
        recorded_wait = sum(wait for _s, wait, _y, _p in rows)
        assert all(wait >= 0 for _s, wait, _y, _p in rows)
        assert abs(recorded_wait - sum(values["wait_seconds"] for values in by_kind.values())) < 0.001 * (len(rows) + 1)
        assert sum(values["held_seconds"] for values in by_kind.values()) >= 0.2 * len(calls)
    finally:
        for manager in managers:
            manager.close()


def test_waiting_background_request_is_promoted_and_measured():
    gate, owner = BackendGate("http://x:7"), Owner()
    gate.declare(owner, 1)
    order, first, rest = [], threading.Event(), threading.Event()
    blocker = hold(gate, "cache", order, first)
    wait_until(lambda: order == ["cache"])
    request = {"kind": "prefetch"}

    def promoted():
        with gate.slot(lambda: request["kind"]):
            order.append("promoted")
            rest.wait(5)
    waiter = threading.Thread(target=promoted, daemon=True)
    waiter.start()
    wait_until(lambda: gate.snapshot()["waiting"] == {"prefetch": 1})
    other = hold(gate, "cache", order, rest)
    wait_until(lambda: gate.snapshot()["waiting"] == {"prefetch": 1, "cache": 1})
    request["kind"] = "playback"  # The listener asked for this block.
    assert gate.snapshot()["waiting"] == {"playback": 1, "cache": 1}
    time.sleep(0.02)
    assert gate.snapshot()["oldest_wait_seconds"] >= 0.02
    first.set()
    rest.set()
    for thread in (blocker, waiter, other):
        thread.join(5)
    assert order == ["cache", "promoted", "cache"]
    metrics = gate.snapshot()
    assert metrics["by_kind"]["playback"]["admitted"] == 1
    assert metrics["by_kind"]["playback"]["promoted"] == 1
    assert metrics["by_kind"]["cache"]["admitted"] == 2
    assert metrics["by_kind"]["playback"]["max_wait_seconds"] > 0
    assert metrics["oldest_wait_seconds"] == 0


def test_queue_promotes_a_started_task_still_waiting_for_capacity():
    from dkvis.presentation.audio_jobs import SpeechQueue

    queue = SpeechQueue(workers=1, limit=4)
    started, release = threading.Event(), threading.Event()

    def work(task):
        started.set()
        release.wait(5)
        return task.kind
    try:
        task = queue.submit("block", work, kind="prefetch", lecture_id="x", page=0, words=1, config_key="c")
        started.wait(5)
        same = queue.submit("block", work, kind="playback", lecture_id="x", page=0, words=1, config_key="c")
        assert same is task and task.kind == "playback"
        release.set()
        assert task.future.result(5) == "playback"
    finally:
        release.set()
        queue.close() if hasattr(queue, "close") else None


def test_metrics_history_gains_breakdown_columns_and_estimates_service_time(tmp_path):
    import sqlite3
    from dkvis.presentation.audio_metrics import AudioMetrics

    path = tmp_path / "generation-times.sqlite3"
    with sqlite3.connect(path) as db:  # A history written before the split.
        db.execute("CREATE TABLE completed (config_hash TEXT NOT NULL, words INTEGER NOT NULL, "
                   "seconds REAL NOT NULL, recorded_at REAL NOT NULL)")
        db.execute("INSERT INTO completed VALUES ('k', 10, 9.0, ?)", (time.time() - 10,))
    metrics = AudioMetrics(tmp_path)
    metrics.record("k", 10, 3.0, wait_seconds=30.0, synthesis_seconds=2.5, postprocess_seconds=0.5)
    assert metrics.breakdown("k") == dict(samples=1, unsplit_samples=1, wait_seconds=30.0,
                                          synthesis_seconds=2.5, postprocess_seconds=0.5)
    assert metrics.estimate("k")["sample_count"] == 2  # Wait never enters service time.


def test_queue_reports_service_time_without_admission_wait():
    from dkvis.presentation.audio_jobs import SpeechQueue

    queue = SpeechQueue(workers=1, limit=4)
    release = threading.Event()

    def work(task):
        task.progress["admission_wait_seconds"] = 100.0
        release.wait(5)
    try:
        task = queue.submit("block", work, kind="cache", lecture_id="x", page=0, words=10, config_key="c")
        wait_until(lambda: task.started_at is not None and task.progress)
        time.sleep(0.05)
        described = queue.describe(task, seconds_per_word=0.6)
        assert described["service_seconds"] == 0 and described["elapsed_seconds"] >= 0
    finally:
        release.set()
        queue.close()
