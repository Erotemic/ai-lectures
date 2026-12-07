"""Process-wide admission for speech synthesis, keyed by physical backend.

Capacity belongs to the speech server, not to a lecture job, voice profile or
workspace. Every reader engine (saved profiles, legacy narrators, interactive
lookahead, voice previews, official and custom workspaces) synthesizes through
``AudioLectureLibrary._generate``, which holds one slot of the backend's gate
for the duration of the synthesis call. Cache hits never reach that call and
consume no slot. Durable requests stay in the existing job store; this module
only orders and bounds in-process execution.

The limit is local to this process. It does not account for other processes
(such as a concurrent CLI generation run) or external clients of the same
server, and it is not a claim about the server's hardware limit. It is the
largest worker count configured by a live engine for the backend, unless
``DKVIS_SPEECH_BACKEND_CONCURRENCY`` sets an explicit limit.

Waiting requests are admitted by priority class (interactive ``playback``
before background ``cache`` before ``prefetch``), with aging so sustained
interactive demand cannot starve background work indefinitely, then by
arrival. A cancelled request leaves the wait queue; a released slot is
always returned, including after failures.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import itertools
import os
import threading
import time
from urllib.parse import urlsplit
import weakref

from dkvis.presentation.audio_jobs import PRIORITY

# One priority class (10 units) is gained per AGING_SECONDS of waiting.
AGING_SECONDS = 30.0
POLL_SECONDS = 0.25
ENVIRONMENT_LIMIT = 'DKVIS_SPEECH_BACKEND_CONCURRENCY'


def backend_identity(endpoint):
    """Normalize an endpoint URL to the server it addresses (scheme://host:port).

    Paths and query strings select APIs on the same server, so they do not
    describe separate capacity.
    """
    parts = urlsplit(str(endpoint).strip())
    scheme = (parts.scheme or 'http').lower()
    host = (parts.hostname or '').lower()
    port = parts.port or {'http': 80, 'https': 443}.get(scheme)
    if ':' in host:
        host = f'[{host}]'
    return f'{scheme}://{host}:{port}' if port else f'{scheme}://{host}'


def explicit_limit():
    value = os.environ.get(ENVIRONMENT_LIMIT)
    if not value:
        return None
    limit = int(value)
    if not 1 <= limit <= 64:
        raise ValueError(f'{ENVIRONMENT_LIMIT} must be between 1 and 64')
    return limit


@dataclass(eq=False)
class _Waiter:
    kind: str
    sequence: int
    arrived: float = field(default_factory=time.monotonic)

    def rank(self, now):
        aged = PRIORITY.get(self.kind, PRIORITY['cache']) - 10 * (now - self.arrived) / AGING_SECONDS
        return (aged, self.sequence)


class BackendGate:
    """Bounded, priority-ordered slots for one speech backend."""

    def __init__(self, identity):
        self.identity = identity
        self._condition = threading.Condition()
        self._declared = weakref.WeakKeyDictionary()
        self._waiters = []
        self._active = {}
        self._sequence = itertools.count()
        self.admitted = 0

    def declare(self, owner, workers):
        """Record a live engine's configured concurrency for this backend."""
        with self._condition:
            self._declared[owner] = max(1, int(workers))
            self._condition.notify_all()

    def withdraw(self, owner):
        with self._condition:
            self._declared.pop(owner, None)

    @property
    def limit(self):
        configured = explicit_limit()
        if configured is not None:
            return configured
        with self._condition:
            return max(self._declared.values(), default=1)

    def _next(self, now):
        return min(self._waiters, key=lambda waiter: waiter.rank(now))

    @contextmanager
    def slot(self, kind='playback', *, cancelled=lambda: False, progress=None):
        """Hold one slot; ``cancelled`` is polled while waiting and may raise."""
        waiter = _Waiter(kind, next(self._sequence))
        marked = False
        with self._condition:
            self._waiters.append(waiter)
            try:
                while True:
                    limit = self.limit
                    if sum(self._active.values()) < limit and self._next(time.monotonic()) is waiter:
                        break
                    if progress is not None and not marked:
                        # Existing reader status reports this as waiting for
                        # the backend rather than as active synthesis time.
                        marked = 'upstream_state' not in progress
                        if marked:
                            progress['upstream_state'] = 'queued'
                        progress['capacity'] = 'waiting'
                    cancelled()
                    self._condition.wait(POLL_SECONDS)
            finally:
                self._waiters.remove(waiter)
                self._condition.notify_all()
            self._active[kind] = self._active.get(kind, 0) + 1
            self.admitted += 1
        if progress is not None:
            progress.pop('capacity', None)
            if marked:
                progress.pop('upstream_state', None)
        try:
            yield
        finally:
            with self._condition:
                self._active[kind] -= 1
                self._condition.notify_all()

    def snapshot(self):
        with self._condition:
            waiting = {}
            for waiter in self._waiters:
                waiting[waiter.kind] = waiting.get(waiter.kind, 0) + 1
            # ``None``: no live engine declared a limit (nothing is running).
            configured = explicit_limit()
            limit = configured if configured is not None else max(self._declared.values(), default=None)
            return dict(backend=self.identity, limit=limit,
                        active=sum(self._active.values()),
                        active_by_kind={k: v for k, v in self._active.items() if v},
                        waiting=waiting, admitted=self.admitted)


_gates = {}
_gates_lock = threading.Lock()


def gate(endpoint):
    identity = backend_identity(endpoint)
    with _gates_lock:
        if identity not in _gates:
            _gates[identity] = BackendGate(identity)
        return _gates[identity]


def snapshot():
    """Diagnostics for every backend this process has synthesized against."""
    with _gates_lock:
        gates = list(_gates.values())
    return [item.snapshot() for item in sorted(gates, key=lambda item: item.identity)]
