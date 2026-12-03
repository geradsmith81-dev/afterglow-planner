"""The old module-level names of tools/launch.py, tools/bootstrap.py and desktop.py, for the thin wrappers.

Before sharedcore, every app's launcher, starter and desktop module defined the same names with the app's own
values built in (APP, PORT, check_files(), healthy(), needs_setup(), ...). A wrapper keeps all of them working,
with their old signatures, by one line:

    globals().update(compat.launch_names(SPEC, HERE))       # tools/launch.py
    globals().update(compat.bootstrap_names(SPEC, HERE))    # tools/bootstrap.py
    globals().update(compat.desktop_names(SPEC))            # desktop.py (after `from sharedcore.desktop import *`)

The lists were taken from the ten Streamlit apps' own files on 2 December 2026 (LAUNCH_NAMES, BOOTSTRAP_NAMES,
DESKTOP_NAMES below). They include a few names that only one app had but that map directly onto AppSpec fields
or launcher functions (Stock Paper Trader's USER_DIRS, MOVE_FILES, MOVE_UNLISTED; Reminisce Bull Sale's
MB_SYSTEMMODAL, MB_TOPMOST, wait_for_exit). App-specific behaviour with no sharedcore equivalent (for example
Bull Sale's page_url or start_internet, Sky Gahshomar's tidy_console, Trader's manifest_files) stays in that
app's own wrapper. Standard library only; Streamlit is not imported.
"""
from __future__ import annotations

import argparse
import logging

# Public names the old files defined (the union over the ten apps), checked by tests/test_compat.py.
LAUNCH_NAMES = (
    'APP', 'HERE', 'ICON', 'IDYES', 'MANIFEST', 'MB_DEFBUTTON2', 'MB_ICONERROR', 'MB_ICONINFO', 'MB_ICONWARNING',
    'MB_OK', 'MB_YESNO', 'MB_SYSTEMMODAL', 'MB_TOPMOST', 'OLD_SHORTCUTS', 'PORT', 'PREFIX', 'SCRIPT',
    'SHARE_ALLOWED', 'SHORTCUT', 'SLUG', 'URL', 'WINDOW_SIZE', 'DATA_DIRS', 'MOVE_OLD', 'USER_DIRS', 'MOVE_FILES',
    'MOVE_UNLISTED', 'log', 'check_files', 'healthy', 'local_addresses', 'main', 'make_shortcut', 'message',
    'open_window', 'pid_alive', 'port_in_use', 'prepare_data_dir', 'running_state', 'sha256', 'start_logging',
    'new_password', 'shortcut_target', 'show_share_window', 'wait_for_exit')
BOOTSTRAP_NAMES = (
    'APP', 'DATA', 'DONE', 'HERE', 'ICON', 'LAUNCH', 'LOG', 'MB_ICONERROR', 'MB_ICONINFO', 'MB_OK', 'NO_WINDOW',
    'REQ', 'SetupError', 'TEXT', 'VENV', 'VPY', 'VPYW', 'find_python', 'launch', 'main', 'make_shortcut', 'message',
    'needs_setup', 'run', 'setup', 'with_progress')
DESKTOP_NAMES = (
    'APP', 'PREFIX', 'CLEAR_TEXT', 'CLEAR_TITLE', 'log', 'client_is_local', 'desktop_controls', 'is_desktop',
    'is_sharing', 'require_password', 'shutdown', 'start_idle_watch', 'state_file', 'cache_dirs', 'clear_folders',
    'data_dir', 'share_password')


def launch_names(spec, here: str) -> dict:
    """tools/launch.py's old names, bound to this app. main() exits with the launcher's exit code."""
    from . import desktop, integrity, launcher
    desktop.configure(spec)

    def message(text, flags=launcher.MB_OK | launcher.MB_ICONINFO):
        return launcher.message(spec, text, flags)

    def check_files():
        return launcher.check_files(here, spec)

    def prepare_data_dir():
        return launcher.prepare_data_dir(spec, here)[0]

    def start_logging(data, echo=False):
        return launcher.start_logging(spec, data, echo)

    def healthy(timeout=1.0):
        return launcher.healthy(spec.port, timeout)

    def port_in_use():
        return launcher.port_in_use(spec.port)

    def running_state():
        return launcher.running_state(spec)

    def open_window(url=None):
        launcher.open_window(spec, url)

    def shortcut_target():
        return launcher.shortcut_target(here)

    def make_shortcut():
        return launcher.make_shortcut(spec, here)

    def show_share_window(addrs, pw):
        ctx = launcher.LaunchContext(spec=spec, here=here, args=argparse.Namespace(share=True), share=True,
                                     address='0.0.0.0', addresses=list(addrs), password=pw)
        return launcher.show_share_window(ctx)

    def wait_for_exit(pid, timeout=30):
        return launcher.wait_for_exit(pid, spec.port, timeout)

    def main():
        raise SystemExit(launcher.run(spec, here=here))

    return dict(
        HERE=here, APP=spec.app, SLUG=spec.slug, PORT=spec.port, PREFIX=spec.prefix, SCRIPT=spec.script,
        ICON=spec.icon, SHORTCUT=spec.shortcut, OLD_SHORTCUTS=list(spec.old_shortcuts),
        SHARE_ALLOWED=spec.share_allowed, WINDOW_SIZE=spec.window_size,
        DATA_DIRS={k: list(v) for k, v in spec.data_dirs.items()},
        USER_DIRS={k: list(v) for k, v in spec.user_dirs.items()}, MOVE_OLD=list(spec.move_old),
        MOVE_FILES=list(spec.move_files), MOVE_UNLISTED=list(spec.move_unlisted), URL=spec.url,
        MANIFEST=integrity.MANIFEST, MB_OK=launcher.MB_OK, MB_YESNO=launcher.MB_YESNO,
        MB_ICONWARNING=launcher.MB_ICONWARNING, MB_ICONERROR=launcher.MB_ICONERROR, MB_ICONINFO=launcher.MB_ICONINFO,
        MB_DEFBUTTON2=launcher.MB_DEFBUTTON2, MB_SYSTEMMODAL=launcher.MB_SYSTEMMODAL, MB_TOPMOST=launcher.MB_TOPMOST,
        IDYES=launcher.IDYES, log=logging.getLogger(spec.slug + '.launch'), pid_alive=launcher.pid_alive,
        sha256=integrity.sha256_file, local_addresses=launcher.local_addresses, new_password=launcher.new_password,
        message=message, check_files=check_files, prepare_data_dir=prepare_data_dir, start_logging=start_logging,
        healthy=healthy, port_in_use=port_in_use, running_state=running_state, open_window=open_window,
        shortcut_target=shortcut_target, make_shortcut=make_shortcut, show_share_window=show_share_window,
        wait_for_exit=wait_for_exit, main=main)


def bootstrap_names(spec, here: str) -> dict:
    """tools/bootstrap.py's old names, bound to this app (paths fixed when the wrapper is imported, as before)."""
    from . import bootstrap as core
    paths = core.Paths.for_app(spec, here)

    def message(text, flags=core.MB_OK | core.MB_ICONINFO):
        core.message(spec, text, flags)

    def run(cmd, capture=False, timeout=None):
        return core.run(paths, cmd, capture, timeout)

    def needs_setup():
        return core.needs_setup(paths)

    def find_python():
        return core.find_python(paths)

    def make_shortcut():
        return core.make_shortcut(paths)

    def setup():
        core.setup(spec, paths)

    def with_progress(work):
        core.with_progress(spec, paths, work)

    def launch(share=False):
        core.launch(spec, paths, 'share' if share else 'start')

    def main(mode='start'):
        return core.main(spec, mode, here=here)

    return dict(
        HERE=paths.here, APP=spec.app, DATA=paths.data, LOG=paths.log, VENV=paths.venv, VPY=paths.vpy,
        VPYW=paths.vpyw, REQ=paths.req, DONE=paths.done, LAUNCH=paths.launch, ICON=paths.icon,
        NO_WINDOW=core.NO_WINDOW, MB_OK=core.MB_OK, MB_ICONERROR=core.MB_ICONERROR, MB_ICONINFO=core.MB_ICONINFO,
        TEXT=core.texts(spec, paths), SetupError=core.SetupError, PATHS=paths, message=message, run=run,
        needs_setup=needs_setup, find_python=find_python, make_shortcut=make_shortcut, setup=setup,
        with_progress=with_progress, launch=launch, main=main)


def desktop_names(spec) -> dict:
    """desktop.py's old constants and private helpers (the functions come from `from sharedcore.desktop import *`).

    Note: clear_folders() now returns ClearResult (files, bytes, left, left_bytes); the old copies returned
    (files, bytes). In December 2026 no app called it outside desktop.py."""
    from . import desktop
    desktop.configure(spec)
    return dict(APP=spec.app, PREFIX=spec.prefix, CLEAR_TITLE=spec.clear_title, CLEAR_TEXT=spec.clear_text,
                log=logging.getLogger(spec.slug + '.desktop'), _active_sessions=desktop._active_sessions,
                _quit_now=desktop._quit_now, _folder_size=desktop._folder_size)
