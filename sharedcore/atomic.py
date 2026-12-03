"""Safe file writes and reads (standard library only).

Writes go to a uniquely named temporary file in the same folder, are flushed to disk, and then replace
the target in one step, so an interrupted write never leaves a half-written file (finding SA-03).
read_json_safe never raises for a damaged file: it keeps a .bad copy and returns the problem, so the
caller can tell the user instead of silently falling back to defaults.
"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import json
import os
import shutil
import tempfile
import time

_REPLACE_TRIES = 8


def _replace(src: str, dst: str) -> None:
    """os.replace with a few retries: on Windows a virus scanner or indexer may hold the target briefly."""
    for i in range(_REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == _REPLACE_TRIES - 1:
                raise
            time.sleep(0.05 * (i + 1))


def write_bytes_atomic(path: str, data: bytes) -> None:
    """Write bytes to path atomically (temporary file, fsync, replace)."""
    path = os.fspath(path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.', suffix='.tmp', dir=folder)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_text_atomic(path: str, text: str, encoding: str = 'utf-8', newline: str | None = None) -> None:
    """Write text atomically. newline=None writes os.linesep for '\n' (like open()); '\n' keeps '\n'."""
    if newline is None:
        text = text.replace('\n', os.linesep) if os.linesep != '\n' else text
    elif newline not in ('', '\n'):
        text = text.replace('\n', newline)
    write_bytes_atomic(path, text.encode(encoding))


def write_json_atomic(path: str, obj, indent: int | None = 2, **dumps_kw) -> None:
    """Write obj as JSON (UTF-8) atomically. The JSON is built in full before anything is written."""
    text = json.dumps(obj, indent=indent, ensure_ascii=dumps_kw.pop('ensure_ascii', False), **dumps_kw)
    write_text_atomic(path, text + '\n', newline='\n')


def _bad_name(path: str) -> str:
    cand = path + '.bad'
    n = 2
    while os.path.exists(cand):
        cand = f'{path}.{n}.bad'
        n += 1
    return cand


def read_json_safe(path: str, default=None, expect: type | tuple | None = None):
    """Read a JSON file. Returns (value, problem).

    * file missing: (copy of default, None);
    * file readable and valid (and of type expect, when given): (value, None);
    * file damaged: a copy is kept as <name>.bad (or <name>.2.bad, ...), and (copy of default, problem text)
      is returned;
    * file not readable (permissions, locked): (copy of default, problem text); nothing is copied.
    """
    path = os.fspath(path)
    name = os.path.basename(path)
    try:
        with open(path, 'rb') as f:
            raw = f.read()
    except FileNotFoundError:
        return copy.deepcopy(default), None
    except OSError as e:
        return copy.deepcopy(default), f'{name} could not be read ({e.strerror or e}); the defaults are used.'
    try:
        value = json.loads(raw.decode('utf-8-sig'))
        if expect is not None and not isinstance(value, expect):
            raise ValueError(f'expected {getattr(expect, "__name__", expect)}, found {type(value).__name__}')
    except (ValueError, UnicodeDecodeError) as e:
        bad = _bad_name(path)
        kept = ''
        try:
            shutil.copy2(path, bad)
            kept = f' A copy of the damaged file was kept as {os.path.basename(bad)}.'
        except OSError:
            pass
        reason = str(e).splitlines()[0][:120]
        return copy.deepcopy(default), f'{name} is damaged and could not be read ({reason}).{kept} The defaults are used.'
    return value, None


@contextlib.contextmanager
def temp_path(directory: str, prefix: str = '_tmp', suffix: str = ''):
    """A unique, not yet existing path in directory, removed again afterwards (if it exists).

    Use it instead of a fixed scratch name such as _snapshot.db, so two simultaneous operations never
    share a file (finding SB-006).
    """
    os.makedirs(directory, exist_ok=True)
    stamp = _dt.datetime.now().strftime('%Y%m%d%H%M%S')
    fd, p = tempfile.mkstemp(prefix=f'{prefix}-{stamp}-', suffix=suffix, dir=directory)
    os.close(fd)
    os.remove(p)
    try:
        yield p
    finally:
        for _ in range(_REPLACE_TRIES):
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p)
                elif os.path.exists(p):
                    os.remove(p)
                break
            except PermissionError:
                time.sleep(0.05)
            except OSError:
                break
