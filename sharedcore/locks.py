"""An exclusive lock file that the operating system releases when the process ends (standard library only).

Used for the single-instance launcher lock and the first-time-setup lock. A crashed process never leaves
a stale lock behind, because the lock is a byte-range lock on an open file handle, not the file's existence.
"""
from __future__ import annotations

import os
import time

if os.name == 'nt':
    import msvcrt
else:                                    # pragma: no cover - the apps run on Windows
    import fcntl


class FileLock:
    """FileLock(path).acquire(timeout=0) -> bool; release(); also usable as ``with FileLock(p):`` (blocking)."""

    def __init__(self, path: str):
        self.path = path
        self._fd = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def _try(self) -> bool:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            if os.name == 'nt':
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:                        # pragma: no cover
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def acquire(self, timeout: float = 0, poll: float = 0.1) -> bool:
        """Take the lock; wait up to timeout seconds (0 = try once). True when this object now holds it."""
        if self._fd is not None:
            return True
        end = time.monotonic() + max(0.0, timeout)
        while True:
            if self._try():
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(poll)

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if os.name == 'nt':
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:                        # pragma: no cover
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(fd)

    def __enter__(self):
        self.acquire(timeout=10 ** 9)
        return self

    def __exit__(self, *exc):
        self.release()
        return False
