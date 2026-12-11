from __future__ import annotations

import threading
import time


class RestartGuard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_requests = 0
        self._draining_until = 0.0

    def try_begin_request(self) -> bool:
        with self._lock:
            self._expire_drain()
            if self._draining_until:
                return False
            self._active_requests += 1
            return True

    def end_request(self) -> None:
        with self._lock:
            self._active_requests = max(0, self._active_requests - 1)

    def begin_drain(self, lease_seconds: float) -> None:
        with self._lock:
            self._expire_drain()
            self._draining_until = time.monotonic() + lease_seconds

    def cancel_drain(self) -> None:
        with self._lock:
            self._draining_until = 0.0

    def active_requests(self) -> int:
        with self._lock:
            self._expire_drain()
            return self._active_requests

    def _expire_drain(self) -> None:
        if self._draining_until and time.monotonic() >= self._draining_until:
            self._draining_until = 0.0


restart_guard = RestartGuard()
