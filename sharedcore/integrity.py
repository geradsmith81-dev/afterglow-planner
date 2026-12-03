"""Program-file check against MANIFEST.sha256 (standard library only).

Two line formats are read, and the format is chosen for the whole file:
    <sha256>  <path>                 (the Streamlit apps)
    <sha256>  <size in bytes>  <path>    (Stratum, DEM to Unreal, Drone Survey to Unreal)
Paths use '/' (a '\' is accepted), are relative to the program folder, and may start with '*' (sha256sum's
binary marker). Blank lines and lines starting with '#' are ignored.

A line that cannot be read is reported as a "damaged list" problem; reading and checking never raise
(finding SA-01: one malformed line used to stop the app from starting, with no message).
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Iterable, NamedTuple

MANIFEST = 'MANIFEST.sha256'
CHUNK = 1 << 20
_HEX64 = re.compile(r'[0-9a-fA-F]{64}')
DEFAULT_SKIP_DIRS = frozenset({'__pycache__', '.git', '.venv', '.venv.new', '.venv.old', '.pytest_cache',
                               '.mypy_cache', '.ruff_cache', '.idea', '.vscode'})
DEFAULT_SKIP_FILES = frozenset({MANIFEST, 'Thumbs.db', 'desktop.ini', '.DS_Store'})
DEFAULT_SKIP_SUFFIXES = ('.pyc', '.pyo', '.log', '.tmp')


class Entry(NamedTuple):
    digest: str          # lower-case hex
    size: int | None     # None in the two-column format
    path: str            # relative, '/' separated
    line: int            # line number in the manifest (1-based)


def sha256_file(path: str) -> str:
    """Hex SHA-256 of a file, read in 1 MB pieces."""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(CHUNK), b''):
            h.update(chunk)
    return h.hexdigest()


def _clean_path(raw: str) -> str | None:
    """Normalised relative path, or None when it is empty, absolute or leaves the folder."""
    p = raw.strip().lstrip('*').replace('\\', '/')
    if not p or p.startswith('/') or re.match(r'^[A-Za-z]:', p):
        return None
    parts = [x for x in p.split('/') if x not in ('', '.')]
    if not parts or any(x == '..' for x in parts):
        return None
    return '/'.join(parts)


def read_manifest(path: str, fmt: str = 'auto') -> tuple[list[Entry], list[str]]:
    """Read a manifest. Returns (entries, problems); problems are 'damaged list: ...' texts. Never raises.

    fmt: 'auto' (decide from the lines), 'plain' (sha  path) or 'sized' (sha  size  path).
    """
    name = os.path.basename(path)
    try:
        with open(path, 'rb') as f:
            raw = f.read()
    except FileNotFoundError:
        return [], [f'missing: {name} (the list of program files)']
    except OSError as e:
        return [], [f'damaged list: {name} could not be read ({e.strerror or e})']
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return [], [f'damaged list: {name} is not readable text']
    rows = []
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s and not s.startswith('#'):
            rows.append((no, s))
    if fmt == 'auto':
        sized = sum(1 for _, s in rows if len(s.split(None, 2)) == 3 and s.split(None, 2)[1].isdigit()
                    and _HEX64.fullmatch(s.split(None, 2)[0]))
        valid = sum(1 for _, s in rows if _HEX64.fullmatch(s.split(None, 1)[0]))
        fmt = 'sized' if valid and sized * 2 > valid else 'plain'
    entries, problems = [], []
    for no, s in rows:
        parts = s.split(None, 2) if fmt == 'sized' else s.split(None, 1)
        want = 3 if fmt == 'sized' else 2
        expect = '<checksum>  <size>  <path>' if fmt == 'sized' else '<checksum>  <path>'
        if len(parts) != want or not _HEX64.fullmatch(parts[0]) or (fmt == 'sized' and not parts[1].isdigit()):
            problems.append(f'damaged list: line {no} of {name} is not "{expect}"')
            continue
        rel = _clean_path(parts[-1])
        if rel is None:
            problems.append(f'damaged list: line {no} of {name} names a path outside the program folder')
            continue
        entries.append(Entry(parts[0].lower(), int(parts[1]) if fmt == 'sized' else None, rel, no))
    return entries, problems


def verify(root: str, manifest: str = MANIFEST, size_only: Iterable[str] = (), fmt: str = 'auto') -> list[str]:
    """Check the program folder against its manifest. Returns problems; an empty list means every file matches.

    Problems look like 'missing: x', 'changed: y' or 'damaged list: ...'. size_only lists path prefixes
    (e.g. 'python/') whose files are checked by size only; it needs the sized format. Never raises.
    """
    mf = manifest if os.path.isabs(manifest) else os.path.join(root, manifest)
    entries, problems = read_manifest(mf, fmt)
    prefixes = tuple(size_only)
    for e in entries:
        p = os.path.join(root, *e.path.split('/'))
        try:
            st = os.stat(p)
        except OSError:
            problems.append(f'missing: {e.path}')
            continue
        if not os.path.isfile(p):
            problems.append(f'missing: {e.path}')
            continue
        if e.size is not None and st.st_size != e.size:
            problems.append(f'changed: {e.path}')
            continue
        if e.size is not None and prefixes and e.path.startswith(prefixes):
            continue
        try:
            if sha256_file(p) != e.digest:
                problems.append(f'changed: {e.path}')
        except OSError as ex:
            problems.append(f'changed: {e.path} (could not be read: {ex.strerror or ex})')
    return problems


def list_files(root: str, skip_dirs=DEFAULT_SKIP_DIRS, skip_files=DEFAULT_SKIP_FILES,
               skip_suffixes=DEFAULT_SKIP_SUFFIXES, exclude: Iterable[str] = ()) -> list[str]:
    """Sorted relative paths ('a/b.py') of the files under root, without caches, environments and logs.

    exclude: extra relative paths or folder prefixes ('cache/', 'tests/_work/') to leave out.
    """
    ex = tuple(x.replace('\\', '/') for x in exclude)
    out = []
    for dp, dn, fn in os.walk(root):
        rel_dir = os.path.relpath(dp, root).replace('\\', '/')
        rel_dir = '' if rel_dir == '.' else rel_dir + '/'
        dn[:] = sorted(d for d in dn if d not in skip_dirs and not (rel_dir + d + '/').startswith(ex)
                       and (rel_dir + d) not in ex)
        for f in fn:
            rel = rel_dir + f
            if f in skip_files and rel_dir == '' or f.endswith(tuple(skip_suffixes)) or rel in ex or rel.startswith(ex):
                continue
            if f in ('Thumbs.db', 'desktop.ini', '.DS_Store'):
                continue
            out.append(rel)
    return sorted(out)


def manifest_text(root: str, files: Iterable[str], sizes: bool = False, header: str = '') -> str:
    """The text of a manifest for the given files (sorted; '\n' line ends)."""
    lines = [('# ' + h if not h.startswith('#') else h) for h in header.splitlines() if h.strip()] if header else []
    for rel in sorted(set(files)):
        p = os.path.join(root, *rel.split('/'))
        d = sha256_file(p)
        lines.append(f'{d}  {os.path.getsize(p)}  {rel}' if sizes else f'{d}  {rel}')
    return '\n'.join(lines) + '\n'


def write_manifest(root: str, files: Iterable[str] | None = None, manifest: str = MANIFEST, sizes: bool = False,
                   header: str = '') -> int:
    """Write the manifest (atomically) for files (default: list_files(root)). Returns the number of files listed."""
    from . import atomic
    files = list_files(root) if files is None else [f.replace('\\', '/') for f in files]
    files = [f for f in files if f != manifest]
    atomic.write_text_atomic(os.path.join(root, manifest), manifest_text(root, files, sizes, header), newline='\n')
    return len(set(files))


def tree_sha256(root: str, skip: Iterable[str] = ('PINNED.txt',)) -> tuple[str, int]:
    """(hash, number of files) of a folder tree: SHA-256 over sorted 'path NUL sha256 LF' lines.

    __pycache__ folders and .pyc files are ignored, and so are the top-level names in skip.
    """
    skip = set(skip)
    files = [f for f in list_files(root, skip_dirs=frozenset({'__pycache__'}), skip_files=frozenset(),
                                   skip_suffixes=('.pyc', '.pyo')) if f not in skip]
    h = hashlib.sha256()
    for rel in files:
        h.update(f'{rel}\0{sha256_file(os.path.join(root, *rel.split("/")))}\n'.encode('utf-8'))
    return h.hexdigest(), len(files)
