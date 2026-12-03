"""AppSpec: everything the shared launcher, starter and desktop code need to know about one app.

Each app defines one AppSpec in <app>/app_spec.py (``SPEC = AppSpec(...)``). Its identity (theme, pages,
engines) stays in the app; only names, the port, folders and optional hook functions go here.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Callable, Mapping, Optional

# Ports in use by the apps covered by C:\\SharedCore\\CLAUDE.md, plus the two other local services.
KNOWN_PORTS = {
    8501: 'Sidereal Enochian Chart', 8502: 'Biodynamic Gardening Calendar', 8504: 'The Sidereal Oracle',
    8505: 'Sky Luach', 8510: 'Afterglow', 8511: 'Sky Taqwim', 8512: 'Ridgeline', 8513: 'Sky Gahshomar',
    8514: 'Sky Paschalion', 8516: 'Stock Paper Trader', 8520: 'Reminisce Bull Sale', 8640: 'DEM to Unreal',
    8650: 'Drone Survey to Unreal', 8765: 'Stock Decision Model',
}

Hook = Optional[Callable[..., Any]]


def _parts(v) -> tuple:
    if isinstance(v, str):
        return tuple(p for p in v.replace('\\', '/').split('/') if p)
    return tuple(v)


@dataclasses.dataclass(frozen=True)
class AppSpec:
    """Settings for one app. Only app, slug, prefix, port, install_folder, data_folder and icon are required.

    data_dirs:     environment variable -> folder under the data folder, cleared by "Clear stored data".
    user_dirs:     environment variable -> folder under the data folder for the user's own records; never cleared.
    move_old:      program-folder subfolders that older versions used; moved once into the data folder.
    move_files:    (old path in program folder, new path in data folder) pairs, moved once.
    move_unlisted: (program subfolder, data subfolder) pairs; files there that MANIFEST.sha256 does not list
                   (results the user made) are moved once.
    extra_modes:   starter mode -> launcher arguments, e.g. {'internet': ('--internet',)}.
    share_texts:   texts for the sharing window (see share_window.pyw for the keys).
    Hooks (all optional; ctx is a launcher.LaunchContext):
      add_arguments(parser)          extra launcher command-line options;
      data_dir()                     the data folder, when the app decides it itself;
      prepare_data(ctx)              after the data folder and logging are ready;
      share_password(ctx) -> str     the sharing password (default: a new random one each start);
      share_environment(ctx) -> dict environment variables for share mode (default PREFIX_SHARE_PASSWORD);
      share_window_extra(ctx) -> dict  extra fields for the sharing window;
      already_running(ctx, state) -> int | None   another copy answers on the port; return an exit code,
                                     or None after stopping it so that this copy starts;
      before_server(ctx) -> int | None  last step before the server starts; an int stops with that code;
      state_extra(ctx) -> dict       extra fields for server.json;
      start_page(ctx) -> str         page path to open (default: --page, else the main page).
    """
    app: str
    slug: str
    prefix: str
    port: int
    install_folder: str
    data_folder: str
    icon: str
    shortcut: str = ''
    old_shortcuts: tuple = ()
    share_allowed: bool = True
    no_binary: tuple = ()
    data_dirs: Mapping[str, tuple] = dataclasses.field(default_factory=dict)
    user_dirs: Mapping[str, tuple] = dataclasses.field(default_factory=dict)
    move_old: tuple = ()
    move_files: tuple = ()
    move_unlisted: tuple = ()
    script: str = 'app.py'
    window_size: str = '1360,960'
    clear_title: str = 'stored data'
    clear_text: str = ''
    share_texts: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    extra_modes: Mapping[str, tuple] = dataclasses.field(default_factory=dict)
    manifest_sizes: bool = False
    release_exclude: tuple = ()
    add_arguments: Hook = None
    data_dir: Hook = None
    prepare_data: Hook = None
    share_password: Hook = None
    share_environment: Hook = None
    share_window_extra: Hook = None
    already_running: Hook = None
    before_server: Hook = None
    state_extra: Hook = None
    start_page: Hook = None

    def __post_init__(self):
        problems = []
        if not self.app.strip():
            problems.append('app must not be empty')
        if not re.fullmatch(r'[a-z][a-z0-9_]*', self.slug or ''):
            problems.append(f'slug {self.slug!r} must be lower-case letters, digits or _')
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', self.prefix or ''):
            problems.append(f'prefix {self.prefix!r} must be upper-case letters, digits or _')
        if not isinstance(self.port, int) or not 1024 <= self.port <= 65535:
            problems.append(f'port {self.port!r} must be a whole number from 1024 to 65535')
        for name in ('install_folder', 'data_folder'):
            v = getattr(self, name)
            if not v or re.search(r'[\\/:*?"<>|]', v) or v.strip() != v or v in ('.', '..'):
                problems.append(f'{name} {v!r} must be a plain folder name')
        if problems:
            raise ValueError('AppSpec: ' + '; '.join(problems))
        object.__setattr__(self, 'shortcut', self.shortcut or self.app + '.lnk')
        object.__setattr__(self, 'old_shortcuts', tuple(self.old_shortcuts))
        object.__setattr__(self, 'no_binary', tuple(self.no_binary))
        object.__setattr__(self, 'data_dirs', {k: _parts(v) for k, v in dict(self.data_dirs).items()})
        object.__setattr__(self, 'user_dirs', {k: _parts(v) for k, v in dict(self.user_dirs).items()})
        object.__setattr__(self, 'move_old', tuple(self.move_old))
        object.__setattr__(self, 'move_files', tuple(tuple(x) for x in self.move_files))
        object.__setattr__(self, 'move_unlisted', tuple(tuple(x) for x in self.move_unlisted))
        object.__setattr__(self, 'extra_modes', {k: tuple(v) for k, v in dict(self.extra_modes).items()})
        object.__setattr__(self, 'release_exclude', tuple(self.release_exclude))

    @property
    def url(self) -> str:
        """The address of the app on this computer, e.g. http://localhost:8505."""
        return f'http://localhost:{self.port}'

    def modes(self) -> dict:
        """Starter mode -> launcher arguments: 'start', 'share' (when sharing is allowed) and extra_modes."""
        m = {'start': ()}
        if self.share_allowed:
            m['share'] = ('--share',)
        m.update(self.extra_modes)
        return m


def port_owner(port: int) -> str | None:
    """The app or service known to use this port, or None."""
    return KNOWN_PORTS.get(port)
