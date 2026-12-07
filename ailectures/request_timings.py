"""Server time per route, for operators: a Server-Timing header and a summary.

``RequestTimings`` measures each HTTP request from arrival to the start of its
response (handler time; streaming a media body is not server work) and adds
``Server-Timing: app;dur=<ms>``, which browsers show in their network panel and
expose to the page's Performance API. ``TimingRecorder`` keeps a bounded window
of recent durations per endpoint, reported by the health projection. Labels are
endpoint names, never paths, so lecture identities and search text are not
recorded and the number of labels stays bounded.
"""
from __future__ import annotations

import threading
import time
from collections import deque

from starlette.datastructures import MutableHeaders


class TimingRecorder:
    def __init__(self, window=200):
        self.window = window
        self._lock = threading.Lock()
        self._samples = {}
        self._counts = {}
        self.started = time.time()

    def record(self, label, milliseconds):
        with self._lock:
            samples = self._samples.get(label)
            if samples is None:
                samples = self._samples[label] = deque(maxlen=self.window)
            samples.append(milliseconds)
            self._counts[label] = self._counts.get(label, 0) + 1

    def snapshot(self, limit=40):
        """Endpoints by recent 95th-percentile server time, slowest first."""
        with self._lock:
            items = [(label, sorted(samples), self._counts[label]) for label, samples in self._samples.items()]
        rows = []
        for label, ordered, count in items:
            def quantile(q):
                return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)
            rows.append(dict(endpoint=label, requests=count, window=len(ordered), p50_ms=quantile(0.5),
                             p95_ms=quantile(0.95), max_ms=round(ordered[-1], 1)))
        rows.sort(key=lambda row: -row["p95_ms"])
        return dict(since=self.started, endpoints=rows[:limit])


def endpoint_label(scope):
    endpoint = scope.get("endpoint")
    name = getattr(endpoint, "__name__", type(endpoint).__name__ if endpoint is not None else "unmatched")
    workspace = "custom-reader " if scope.get("root_path", "").endswith("/custom-reader") else ""
    return f"{workspace}{scope.get('method', '')} {name}"


class RequestTimings:
    def __init__(self, app, recorder):
        self.app = app
        self.recorder = recorder

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()

        async def timed_send(message):
            if message["type"] == "http.response.start":
                milliseconds = (time.perf_counter() - started) * 1000
                MutableHeaders(scope=message).append("Server-Timing", f"app;dur={milliseconds:.1f}")
                self.recorder.record(endpoint_label(scope), milliseconds)
            await send(message)

        await self.app(scope, receive, timed_send)
