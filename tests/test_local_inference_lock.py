from __future__ import annotations

import multiprocessing
from pathlib import Path

from modules.local_inference_lock import LocalInferenceFileLock


def _hold_lock(path: str, ready: object, release: object) -> None:
    lock = LocalInferenceFileLock(path)
    if not lock.acquire(5):
        raise RuntimeError("The child process could not acquire the inference lock.")
    ready.set()
    if not release.wait(5):
        raise RuntimeError("The child process was not asked to release the lock.")
    lock.release()


def test_inference_lock_serializes_separate_processes(tmp_path: Path) -> None:
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    release = context.Event()
    lock_path = str(tmp_path / "inference.lock")
    process = context.Process(
        target=_hold_lock,
        args=(lock_path, ready, release),
    )
    process.start()
    try:
        assert ready.wait(10)
        contender = LocalInferenceFileLock(lock_path)
        assert contender.acquire(0.1) is False
        release.set()
        process.join(10)
        assert process.exitcode == 0
        assert contender.acquire(1)
        contender.release()
    finally:
        release.set()
        if process.is_alive():
            process.terminate()
            process.join(5)
