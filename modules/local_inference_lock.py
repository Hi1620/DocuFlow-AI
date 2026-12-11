from __future__ import annotations

import errno
import os
from pathlib import Path
import time
from typing import BinaryIO


class LocalInferenceFileLock:
    """Cross-process exclusive lock for Ollama requests on this local machine."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            from modules.database import get_database_path

            path = get_database_path().parent / "ollama-inference.lock"
        self.path = Path(path)
        self._file: BinaryIO | None = None
        self._acquired = False

    def acquire(self, timeout_seconds: float) -> bool:
        if self._file is not None:
            raise RuntimeError("This inference lock is already being used.")
        if timeout_seconds < 0:
            return False

        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        self._file = handle
        deadline = time.monotonic() + timeout_seconds

        while True:
            handle.seek(0)
            try:
                self._try_lock(handle)
            except OSError as exc:
                if not self._is_contention(exc):
                    self._file = None
                    handle.close()
                    raise
                if time.monotonic() >= deadline:
                    self._file = None
                    handle.close()
                    return False
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
                continue
            self._acquired = True
            return True

    def release(self) -> None:
        handle = self._file
        if handle is None:
            return
        try:
            if self._acquired:
                handle.seek(0)
                self._unlock(handle)
        finally:
            self._acquired = False
            self._file = None
            handle.close()

    @staticmethod
    def _try_lock(handle: BinaryIO) -> None:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return

        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    @staticmethod
    def _unlock(handle: BinaryIO) -> None:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            return

        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _is_contention(error: OSError) -> bool:
        if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            return True
        return getattr(error, "winerror", None) in {33, 36, 167}
