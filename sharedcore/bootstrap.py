r"""Starter code: set up the app's private Python environment (.venv) and start the launcher, with no
command window (standard library only, so it runs before the app's own environment exists).

The app's "Start app.pyw", "Share on this network.pyw" and "Create desktop icon.pyw" call
tools\bootstrap.py, which calls main(SPEC, mode). Setup is safe to interrupt or fail:
  * the new environment is built beside the old one (.venv.new) and swapped in only when the install
    succeeded; a failed install keeps the working .venv (findings SB-004 and SA-11);
  * a second start during setup does not run a second installer into the same folder (SA-31);
  * a half-finished swap (.venv missing, .venv.old present) is put back at the next start.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import filecmp
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass

from .locks import FileLock

NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
MB_OK, MB_ICONERROR, MB_ICONWARNING, MB_ICONINFO = 0, 0x10, 0x30, 0x40
PACKAGE_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # <app>/sharedcore -> <app>


class SetupError(Exception):
    """Setup did not finish. str(e) is a key of texts(); kept_old tells whether the previous .venv still works."""

    def __init__(self, key: str, kept_old: bool = False):
        super().__init__(key)
        self.key = key
        self.kept_old = kept_old


def _venv_exe(venv: str, name: str) -> str:
    if os.name == 'nt':
        return os.path.join(venv, 'Scripts', name + '.exe')
    return os.path.join(venv, 'bin', 'python3' if name == 'pythonw' else name)   # pragma: no cover


@dataclass(frozen=True)
class Paths:
    """Where the starter's files are, for one app folder."""
    here: str
    data: str
    log: str
    venv: str
    req: str
    launch: str
    icon: str
    setup_lock: str

    @property
    def vpy(self) -> str:
        return _venv_exe(self.venv, 'python')

    @property
    def vpyw(self) -> str:
        return _venv_exe(self.venv, 'pythonw')

    @property
    def done(self) -> str:
        """Copy of the requirements the working .venv was built from."""
        return os.path.join(self.venv, 'installed-requirements.txt')

    @property
    def new(self) -> str:
        return self.venv + '.new'

    @property
    def old(self) -> str:
        return self.venv + '.old'

    @classmethod
    def for_app(cls, spec, here: str | None = None) -> 'Paths':
        here = os.path.abspath(here or PACKAGE_HERE)
        if spec.data_dir:
            data = spec.data_dir()
        else:
            base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
            data = os.path.join(base, spec.data_folder)
        return cls(here=here, data=data, log=os.path.join(data, 'logs', 'setup.log'),
                   venv=os.path.join(here, '.venv'), req=os.path.join(here, 'requirements.txt'),
                   launch=os.path.join(here, 'tools', 'launch.py'),
                   icon=os.path.join(here, *spec.icon.replace('\\', '/').split('/')),
                   setup_lock=os.path.join(data, 'setup.lock'))


def texts(spec, paths: Paths) -> dict:
    """The messages the starter can show."""
    app = spec.app
    return {
        'nopython': ('Python was not found on this computer.\n\nPlease install it from https://www.python.org/downloads/ '
                     '(tick "Add python.exe to PATH" on the first installer screen), then start ' + app + ' again.'),
        'oldpython': ("This computer's Python is older than 3.12. " + app + ' needs Python 3.12 or newer (it is tested '
                      'with 3.15).\n\nPlease install a current Python from https://www.python.org/downloads/ and try again.'),
        'fail': ('Setup did not complete. Check your internet connection, then start ' + app + ' again.\n\n'
                 'If the log says "no matching distribution" or "could not find a version", this computer\'s Python is '
                 'newer than the versions ' + app + ' was tested with: install Python 3.15 from '
                 'https://www.python.org/downloads/ and try again. If it says "hashes do not match", a download was '
                 'damaged or altered; try again later.\n\nDetails: ' + paths.log),
        'kept': ('The update of ' + app + "'s components did not complete, so " + app + ' will start with the '
                 'components it had before. Nothing was removed.\n\nCheck your internet connection and start ' + app +
                 ' again to finish the update.\n\nDetails: ' + paths.log),
        'locked': ('The new components of ' + app + ' are ready, but the old ones are in use, probably because ' + app +
                   ' is still running. Quit ' + app + ', then start it again.\n\nDetails: ' + paths.log),
        'busy': (app + ' is already being set up. It opens by itself when the setup is finished.'),
    }


def message(spec, text: str, flags: int = MB_OK | MB_ICONINFO) -> None:
    """A Windows message box (nothing when none can be shown)."""
    try:
        ctypes.windll.user32.MessageBoxW(0, text, spec.app, flags | 0x10000)    # MB_SETFOREGROUND
    except (AttributeError, OSError, ctypes.ArgumentError):   # no Windows message boxes here
        pass


def _log(paths: Paths, line: str) -> None:
    try:
        os.makedirs(os.path.dirname(paths.log), exist_ok=True)
        with open(paths.log, 'a', encoding='utf-8', errors='replace') as f:
            f.write(f'{dt.datetime.now():%Y-%m-%d %H:%M:%S} {line}\n')
    except OSError:
        pass


def run(paths: Paths, cmd, capture: bool = False, timeout: float | None = None):
    """Run a program with no window. Returns (exit code or None if it could not start, output if captured)."""
    try:
        if capture:
            r = subprocess.run(cmd, cwd=paths.here, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               errors='replace', creationflags=NO_WINDOW, timeout=timeout)
            return r.returncode, r.stdout
        _log(paths, 'run: ' + ' '.join(cmd))
        os.makedirs(os.path.dirname(paths.log), exist_ok=True)
        with open(paths.log, 'a', encoding='utf-8', errors='replace') as f:
            r = subprocess.run(cmd, cwd=paths.here, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                               creationflags=NO_WINDOW, timeout=timeout)
        _log(paths, f'exit code {r.returncode}')
        return r.returncode, ''
    except (OSError, subprocess.SubprocessError) as e:
        if not capture:
            _log(paths, f'could not run {cmd[0]}: {e}')
        return None, ''


def find_python(paths: Paths, runner=None):
    """A Python 3.12 or newer to build .venv with: (path to python.exe or None, whether an older one was found)."""
    runner = runner or run
    probe = 'import sys; print(sys.executable); sys.exit(0 if sys.version_info >= (3, 12) else 3)'
    base = os.path.join(sys.base_prefix, 'python.exe') if os.name == 'nt' else sys.executable
    cands = [[base]]                                   # the Python that is running this file
    cands += [['py', '-' + v] for v in ('3.15', '3.14', '3.13', '3.12')] + [['py', '-3'], ['python']]
    old = False
    for c in cands:
        if len(c) == 1 and os.path.isabs(c[0]) and not os.path.exists(c[0]):
            continue
        rc, out = runner(paths, c + ['-c', probe], capture=True, timeout=60)
        exe = (out or '').strip().splitlines()[-1:] or ['']
        if rc == 0 and exe[0] and os.path.exists(exe[0]):
            return exe[0], old
        if rc == 3:
            old = True
    return None, old


def recover(paths: Paths) -> None:
    """Put back a .venv that a setup interrupted between its two renames."""
    if not os.path.exists(paths.venv) and os.path.isdir(paths.old):
        try:
            os.replace(paths.old, paths.venv)
            _log(paths, 'restored .venv from .venv.old (an earlier setup was interrupted)')
        except OSError as e:
            _log(paths, f'could not restore .venv.old: {e}')


def needs_setup(paths: Paths) -> bool:
    """True when .venv is missing or was built from a different requirements.txt."""
    if not os.path.exists(paths.vpyw):
        return True
    try:
        return not filecmp.cmp(paths.req, paths.done, shallow=False)
    except OSError:
        return True


def _rmtree(p: str) -> bool:
    shutil.rmtree(p, ignore_errors=True)
    return not os.path.exists(p)


def _retry_replace(src: str, dst: str, tries: int = 10) -> None:
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.3)


def swap_in(paths: Paths) -> None:
    """Make .venv.new the working .venv: .venv -> .venv.old, .venv.new -> .venv, then delete .venv.old.
    If the second rename fails, the old .venv is put back and SetupError('locked', kept_old=True) is raised."""
    old = paths.old
    if os.path.exists(old) and not _rmtree(old):
        old = f'{paths.venv}.old-{dt.datetime.now():%Y%m%d%H%M%S}'
    had_old = os.path.exists(paths.venv)
    if had_old:
        try:
            _retry_replace(paths.venv, old)
        except OSError as e:
            _log(paths, f'could not move the old .venv aside: {e}')
            _rmtree(paths.new)
            raise SetupError('locked', kept_old=True)
    try:
        _retry_replace(paths.new, paths.venv)
    except OSError as e:
        _log(paths, f'could not move .venv.new into place: {e}')
        if had_old and not os.path.exists(paths.venv):
            os.replace(old, paths.venv)
        raise SetupError('locked' if had_old else 'fail', kept_old=had_old)
    if had_old and not _rmtree(old):
        _log(paths, f'{old} could not be removed now; it is removed at a later setup')


def pip_command(spec, python: str, req: str) -> list:
    """The pip install command: hashed lock only, wheels only (except spec.no_binary)."""
    cmd = [python, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--require-hashes',
           '--only-binary', ':all:']
    if spec.no_binary:
        cmd += ['--no-binary', ','.join(spec.no_binary)]
    return cmd + ['-r', req]


def setup(spec, paths: Paths, runner=None) -> None:
    """Build .venv.new from requirements.txt and swap it in. Raises SetupError; the old .venv is kept on failure."""
    runner = runner or run
    had_old = os.path.exists(paths.vpyw)
    _log(paths, f'--- setup of {spec.app} in {paths.here}')
    if os.path.exists(paths.new) and not _rmtree(paths.new):
        _log(paths, 'a left-over .venv.new could not be removed')
        raise SetupError('fail', kept_old=had_old)
    for stale in [p for p in os.listdir(paths.here) if p.startswith('.venv.old')] if os.path.isdir(paths.here) else []:
        _rmtree(os.path.join(paths.here, stale))
    py, old_py = find_python(paths, runner)
    if not py:
        raise SetupError('oldpython' if old_py else 'nopython', kept_old=had_old)
    _log(paths, f'using {py}')
    rc, _ = runner(paths, [py, '-m', 'venv', paths.new])
    if rc != 0:
        _rmtree(paths.new)
        raise SetupError('fail', kept_old=had_old)
    rc, _ = runner(paths, pip_command(spec, _venv_exe(paths.new, 'python'), paths.req))
    if rc != 0:
        _rmtree(paths.new)                 # the working .venv is left exactly as it was
        _log(paths, 'install failed; the previous environment is kept' if had_old else 'install failed')
        raise SetupError('fail', kept_old=had_old)
    shutil.copyfile(paths.req, os.path.join(paths.new, 'installed-requirements.txt'))
    swap_in(paths)
    make_shortcut(paths, runner)
    _log(paths, 'setup finished')


def make_shortcut(paths: Paths, runner=None) -> bool:
    """Put the app icon on the Desktop and in the Start menu (tools/launch.py --make-shortcut)."""
    runner = runner or run
    rc, _ = runner(paths, [paths.vpy, paths.launch, '--make-shortcut'], timeout=120)
    return rc == 0


def with_progress(spec, paths: Paths, work, gui: bool | None = None) -> None:
    """Run work() in the background while a small window says what is happening (no command window)."""
    if gui is None:
        gui = os.environ.get('SHAREDCORE_NO_GUI') != '1'
    box = {}

    def target():
        try:
            work()
        except BaseException as e:  # noqa: BLE001 - kept and re-raised below, in the main thread
            box['err'] = e

    th = threading.Thread(target=target, daemon=True)
    tk = None
    if gui:
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError:                 # Python installed without tkinter: a message box instead
            tk = None
    app = spec.app
    if tk is None:
        if gui:
            message(spec, app + ' will now install its components (tested versions, each checked against its '
                    'published checksum). This needs an internet connection and takes about 2 to 5 minutes.\n\n'
                    'Click OK to begin. The app opens by itself when it is ready.')
        th.start()
        th.join()
    else:
        root = tk.Tk()
        root.title(app + ' - setting up')
        root.resizable(False, False)
        try:
            root.iconbitmap(paths.icon)
        except (tk.TclError, OSError):      # icon missing or unreadable: the window works without it
            pass
        frame = ttk.Frame(root, padding=18)
        frame.pack()
        ttk.Label(frame, text=f'{app} is installing its components', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        ttk.Label(frame, wraplength=440, justify='left',
                  text='Only the exact versions the app was tested with are installed, and each download is '
                       'checked against its published checksum. This needs an internet connection and takes '
                       'about 2 to 5 minutes. The app opens by itself when it is ready.').pack(anchor='w', pady=(8, 12))
        bar = ttk.Progressbar(frame, mode='indeterminate', length=440)
        bar.pack()
        bar.start(12)
        root.protocol('WM_DELETE_WINDOW', lambda: None)      # closing mid-install would leave it half done
        th.start()

        def poll():
            if th.is_alive():
                root.after(300, poll)
            else:
                bar.stop()
                root.destroy()
        root.after(300, poll)
        root.mainloop()
        th.join()
    if 'err' in box:
        raise box['err']


def launch(spec, paths: Paths, mode: str = 'start') -> None:
    """Start tools/launch.py with the environment's pythonw.exe and the arguments for mode."""
    args = list(spec.modes()[mode])
    subprocess.Popen([paths.vpyw, paths.launch] + args, cwd=paths.here, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, close_fds=True)


def main(spec, mode: str = 'start', here: str | None = None, gui: bool | None = None) -> int:
    """The starters' entry point. mode: 'start', 'share', 'shortcut' or one of spec.extra_modes. Returns an exit code."""
    paths = Paths.for_app(spec, here)
    t = texts(spec, paths)
    if mode != 'shortcut' and mode not in spec.modes():
        message(spec, f'{spec.app} cannot be started in mode "{mode}".', MB_OK | MB_ICONERROR)
        return 1
    try:
        recover(paths)
        if needs_setup(paths):
            lock = FileLock(paths.setup_lock)
            if not lock.acquire(timeout=0):
                message(spec, t['busy'])
                return 0
            try:
                if needs_setup(paths):          # another start may have finished it meanwhile
                    try:
                        with_progress(spec, paths, lambda: setup(spec, paths), gui=gui)
                    except SetupError as e:
                        if e.kept_old and os.path.exists(paths.vpyw):
                            message(spec, t['locked'] if e.key == 'locked' else t['kept'], MB_OK | MB_ICONWARNING)
                            if e.key == 'locked':
                                return 1
                        else:
                            message(spec, t.get(e.key, t['fail']), MB_OK | MB_ICONERROR)
                            return 1
            finally:
                lock.release()
        if mode == 'shortcut':
            if make_shortcut(paths):
                message(spec, f'{spec.app} icon is now on your Desktop and in the Start menu.')
                return 0
            message(spec, f'The icon could not be made. Details: {paths.log}', MB_OK | MB_ICONERROR)
            return 1
        launch(spec, paths, mode)
        return 0
    except Exception as e:  # noqa: BLE001 - last-resort guard: shown to the user, traceback in setup.log
        _log(paths, f'error: {e!r}\n{traceback.format_exc()}')
        message(spec, f'{spec.app} could not start.\n\n{e}\n\nDetails: {paths.log}', MB_OK | MB_ICONERROR)
        return 1
