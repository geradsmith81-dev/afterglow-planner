r"""The desktop launcher shared by the apps: tools\launch.py calls run(SPEC).

Run with pythonw.exe by the starter, so no command window appears. It:
  1. checks the program files against MANIFEST.sha256 and warns if any are missing or changed;
  2. keeps user data in %LOCALAPPDATA%\<data_folder> (moving older program-folder data there once);
  3. holds a single-instance lock for its whole life, so two quick starts cannot both start a server
     (finding SA-32); a second start opens the copy that is already running;
  4. runs the Streamlit server for this computer only (127.0.0.1), logging to the data folder, and stops
     it when the app window is closed (idle watch);
  5. with --share, and only when the AppSpec allows sharing, listens on the network, asks other devices
     for a password and shows the address and password in the sharing window, whose closing stops the app;
  6. --make-shortcut puts the icon on the Desktop and in the Start menu (names quoted safely for PowerShell).
"""
from __future__ import annotations

import argparse
import ctypes
import dataclasses
import http.client
import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Any, Callable

from . import atomic, desktop, integrity
from .locks import FileLock

PACKAGE_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = integrity.MANIFEST
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
MB_OK, MB_YESNO, MB_ICONWARNING, MB_ICONERROR, MB_ICONINFO, MB_DEFBUTTON2 = 0, 4, 0x30, 0x10, 0x40, 0x100
MB_SYSTEMMODAL, MB_TOPMOST = 0x1000, 0x40000
IDYES = 6
log = logging.getLogger('sharedcore.launch')
_INSTANCE_LOCK: FileLock | None = None     # held for the life of the launcher process


@dataclasses.dataclass
class LaunchContext:
    """What the hooks get: the spec, the program folder, the parsed arguments and the run's state."""
    spec: Any
    here: str
    args: argparse.Namespace
    data: str = ''
    logfile: str = ''
    share: bool = False
    address: str = '127.0.0.1'
    addresses: list = dataclasses.field(default_factory=list)
    password: str = ''
    message: Callable = None
    open_window: Callable = None


# ------------------------------------------------------------------------------------------ Windows helpers
def message(spec, text: str, flags: int = MB_OK | MB_ICONINFO) -> int:
    """A Windows message box; returns the button pressed (0 when none could be shown)."""
    log.info('Message shown: %s', text.replace('\n', ' / '))
    try:
        return ctypes.windll.user32.MessageBoxW(0, text, spec.app, flags | 0x10000)   # MB_SETFOREGROUND
    except (AttributeError, OSError, ctypes.ArgumentError):   # no Windows message boxes here
        print(text)
        return 0


def pid_alive(pid) -> bool:
    """True while process pid is running."""
    try:
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259                  # STILL_ACTIVE
    except (AttributeError, OSError, ValueError, TypeError, OverflowError, ctypes.ArgumentError):
        return False                                            # not Windows, or not a process id


# ------------------------------------------------------------------------------------------ 1. file check
def check_files(here: str, spec=None) -> list:
    """Problems found by integrity.verify() for the program folder ([] when every file matches)."""
    return integrity.verify(here)


def files_problem_text(spec, problems: list) -> str:
    shown = '\n'.join(problems[:12]) + ('\n...' if len(problems) > 12 else '')
    damaged = any(p.startswith('damaged list') for p in problems)
    return (f"Some of {spec.app}'s program files are missing or have been changed"
            + (', or the list of program files (MANIFEST.sha256) is damaged' if damaged else '') + ':\n\n'
            f'{shown}\n\nThe safest fix is to download {spec.app} again and unzip a fresh copy.\n\n'
            f'Start {spec.app} anyway?')


# ------------------------------------------------------------------------------------------ 2. user data
def prepare_data_dir(spec, here: str) -> tuple[str, list]:
    """Create the data folder and its subfolders and move older data once. Returns (folder, notes for the log)."""
    desktop.configure(spec)
    data = desktop.data_dir()
    os.makedirs(os.path.join(data, 'logs'), exist_ok=True)
    notes = []
    for rel in spec.move_old:
        old, new = os.path.join(here, *rel.split('/')), os.path.join(data, *rel.split('/'))
        if os.path.isdir(old) and not os.path.exists(new):
            try:
                shutil.move(old, new)      # one-time move of stored data out of the program folder
                notes.append(f'moved {old} -> {new}')
            except OSError as e:           # kept in the notes, which the launcher writes to the log
                notes.append(f'could not move {old}: {e}')

    def move_file(old, new):
        if not os.path.isfile(old):
            return
        if os.path.exists(new):          # never overwrite the user's newer copy
            notes.append(f'kept in place (already in the data folder): {old}')
            return
        try:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            shutil.move(old, new)
            notes.append(f'moved {old} -> {new}')
        except OSError as e:               # kept in the notes, which the launcher writes to the log
            notes.append(f'could not move {old}: {e}')

    for rel, dest in spec.move_files:
        move_file(os.path.join(here, *rel.split('/')), os.path.join(data, *dest.split('/')))
    if spec.move_unlisted:
        entries, problems = integrity.read_manifest(os.path.join(here, MANIFEST))
        listed = None if (not entries and problems) else {e.path for e in entries}
        for rel, dest in spec.move_unlisted:
            src = os.path.join(here, *rel.split('/'))
            if listed is None or not os.path.isdir(src):
                continue
            for name in sorted(os.listdir(src)):
                if os.path.isfile(os.path.join(src, name)) and f'{rel}/{name}' not in listed:
                    move_file(os.path.join(src, name), os.path.join(data, *dest.split('/'), name))
    for parts in list(spec.data_dirs.values()) + list(spec.user_dirs.values()):
        os.makedirs(os.path.join(data, *parts), exist_ok=True)
    return data, notes


def start_logging(spec, data: str, echo: bool = False) -> str:
    """Log to <data>/logs/<slug>.log (keeping the last four runs). Without echo, stdout and stderr go there too."""
    logs = os.path.join(data, 'logs')
    cur = os.path.join(logs, spec.slug + '.log')
    for i in (3, 2, 1):
        src = cur if i == 1 else os.path.join(logs, f'{spec.slug}.{i - 1}.log')
        dst = os.path.join(logs, f'{spec.slug}.{i}.log')
        try:
            if os.path.exists(src):
                os.replace(src, dst)
        except OSError:
            pass
    stream = open(cur, 'a', encoding='utf-8', buffering=1, errors='replace')
    if not echo:                            # pythonw.exe has no console: send everything to the log
        sys.stdout = sys.stderr = stream
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    return cur


# ------------------------------------------------------------------------------------------ 3. one copy at a time
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never send local checks to a proxy


def healthy(port: int, timeout: float = 1.0) -> bool:
    """True when a Streamlit server answers on 127.0.0.1:port."""
    try:
        with _LOCAL.open(f'http://127.0.0.1:{port}/_stcore/health', timeout=timeout) as r:
            return r.status == 200 and r.read().strip() == b'ok'
    except (OSError, http.client.HTTPException, ValueError):     # nothing (or not Streamlit) answers
        return False


def port_in_use(port: int) -> bool:
    """True when something accepts connections on 127.0.0.1:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(('127.0.0.1', port)) == 0


def running_state(spec) -> dict | None:
    """server.json of a running copy (None when there is none or its process has ended)."""
    desktop.configure(spec)
    st, _problem = atomic.read_json_safe(desktop.state_file(), None, expect=dict)
    if st and pid_alive(st.get('pid', 0)):
        return st
    return None


def instance_lock_path(spec) -> str:
    desktop.configure(spec)
    return os.path.join(desktop.data_dir(), 'launcher.lock')


def claim_instance(spec, timeout: float = 0) -> FileLock | None:
    """Take the single-instance lock (held until this process ends). None when another launcher holds it."""
    global _INSTANCE_LOCK
    lock = FileLock(instance_lock_path(spec))
    if not lock.acquire(timeout=timeout):
        return None
    _INSTANCE_LOCK = lock
    return lock


def wait_for_exit(pid: int, port: int, timeout: float = 30) -> bool:
    """Wait until the copy being replaced has stopped and freed the port."""
    for _ in range(int(timeout * 4)):
        if not pid_alive(pid) and not port_in_use(port):
            return True
        time.sleep(0.25)
    return False


def open_window(spec, url: str | None = None) -> None:
    """Open the app in an Edge app window (else the default browser)."""
    url = url or spec.url
    edge = None
    for base in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles')):
        if base:
            p = os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
            if os.path.exists(p):
                edge = p
                break
    try:
        if edge:
            subprocess.Popen([edge, f'--app={url}', f'--window-size={spec.window_size}'], close_fds=True)
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception:
        log.exception('Could not open the app window')


# ------------------------------------------------------------------------------------------ desktop icon
_PS_QUOTES = "'\u2018\u2019\u201a\u201b"      # PowerShell treats all of these as single quotes


def ps_quote(text: str) -> str:
    """A PowerShell single-quoted string literal for text (every kind of single quote is doubled)."""
    return "'" + ''.join(c + c if c in _PS_QUOTES else c for c in str(text)) + "'"


def shortcut_script(spec) -> str:
    """The PowerShell command that makes the shortcuts (no script file, so no execution-policy override).

    The program folder and the target come in through $env:DK_HERE and $env:DK_TARGET; the shortcut, icon
    and old shortcut names are quoted with ps_quote (findings DUP-08 and SA-10). The shortcut starts
    'Start app.pyw' with pyw.exe, so no command window opens (DUP-05).
    """
    old = ''.join(f'Remove-Item -LiteralPath (Join-Path $dir {ps_quote(n)}) -ErrorAction SilentlyContinue; '
                  for n in spec.old_shortcuts)
    return (
        "$here = $env:DK_HERE; $ws = New-Object -ComObject WScript.Shell; "
        "$targets = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')); "
        "$od = Join-Path $env:USERPROFILE 'OneDrive\\Desktop'; "
        "if ((Test-Path $od) -and ($targets -notcontains $od)) { $targets += $od }; "
        "foreach ($dir in $targets) { " + old +
        f"$s = $ws.CreateShortcut((Join-Path $dir {ps_quote(spec.shortcut)})); "
        "$s.TargetPath = $env:DK_TARGET; "
        "$s.Arguments = [char]34 + (Join-Path $here 'Start app.pyw') + [char]34; "
        "$s.WorkingDirectory = $here; "
        f"$s.IconLocation = (Join-Path $here {ps_quote(spec.icon)}); "
        "$s.WindowStyle = 1; $s.Save() }"
    )


def shortcut_target(here: str) -> str:
    """pyw.exe (Python's starter that never opens a command window), else the app's own pythonw.exe."""
    for p in (os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'pyw.exe'),
              os.path.join(os.environ.get('LOCALAPPDATA') or '', 'Programs', 'Python', 'Launcher', 'pyw.exe')):
        if os.path.exists(p):
            return p
    return os.path.join(here, '.venv', 'Scripts', 'pythonw.exe')


def make_shortcut(spec, here: str) -> int:
    """Make the Desktop and Start-menu shortcuts and remove spec.old_shortcuts. Returns PowerShell's exit code."""
    env = dict(os.environ, DK_HERE=here, DK_TARGET=shortcut_target(here))
    r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', shortcut_script(spec)],
                       env=env, capture_output=True, text=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        print(r.stderr.strip())
    return r.returncode


# ------------------------------------------------------------------------------------------ 5. sharing
def local_addresses() -> list:
    """This computer's network addresses (the outgoing one first)."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))      # picks the outgoing interface; sends nothing
            found.append(s.getsockname()[0])
    except OSError:                          # no network: the list may stay empty
        log.info('No outgoing network interface found', exc_info=True)
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith('127.') and ip not in found:
                found.append(ip)
    except (OSError, UnicodeError):          # host name not resolvable
        log.info('Host name addresses not found', exc_info=True)
    return found


def new_password() -> str:
    """A new one-time password such as 'k3hm9-x2pqa' (no look-alike letters)."""
    abc = 'abcdefghjkmnpqrstuvwxyz23456789'
    s = ''.join(secrets.choice(abc) for _ in range(10))
    return s[:5] + '-' + s[5:]


def share_window_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'share_window.pyw')


def share_window_info(ctx: LaunchContext) -> dict:
    spec = ctx.spec
    info = dict(app=spec.app, port=spec.port, addresses=ctx.addresses, password=ctx.password, parent=os.getpid(),
                icon=os.path.join(ctx.here, *spec.icon.replace('\\', '/').split('/')), folder=ctx.here,
                texts=dict(spec.share_texts))
    if spec.share_window_extra:
        info.update(spec.share_window_extra(ctx) or {})
    return info


def show_share_window(ctx: LaunchContext):
    """Start the sharing window; when it closes, the app stops. The details go to it on standard input,
    so the password is never on a command line. Returns the window's process."""
    exe = sys.executable
    if exe.lower().endswith('python.exe') and os.path.exists(exe[:-len('python.exe')] + 'pythonw.exe'):
        exe = exe[:-len('python.exe')] + 'pythonw.exe'
    p = subprocess.Popen([exe, share_window_path()], cwd=ctx.here, stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    p.stdin.write(json.dumps(share_window_info(ctx)).encode('utf-8'))
    p.stdin.close()

    def watch():
        p.wait()
        desktop.shutdown('the sharing window was closed')
    threading.Thread(target=watch, name=ctx.spec.slug + '-share', daemon=True).start()
    return p


# ------------------------------------------------------------------------------------------ the server
def streamlit_flags(spec, address: str, share: bool) -> list:
    flags = ['--server.port', str(spec.port), '--server.address', address, '--server.headless', 'true',
             '--server.fileWatcherType', 'none', '--server.runOnSave', 'false',
             '--global.developmentMode', 'false', '--client.toolbarMode', 'minimal']
    if share:
        # The sharing window replaces Streamlit's banner, which would also look up this network's public
        # internet address from an outside service: neither needed nor wanted.
        flags += ['--client.showErrorDetails', 'none', '--logger.hideWelcomeMessage', 'true']
    return flags


def _serve(ctx: LaunchContext) -> int:
    """Run Streamlit in this process (replaced in tests). Returns an exit code."""
    os.chdir(ctx.here)
    sys.argv = ['streamlit', 'run', os.path.join(ctx.here, ctx.spec.script)] + \
        streamlit_flags(ctx.spec, ctx.address, ctx.share)
    try:
        from streamlit.web import cli
        cli.main()
    except SystemExit as e:
        log.info('Streamlit exited with %s', e.code)
        if e.code not in (0, None):
            message(ctx.spec, f'{ctx.spec.app} stopped because of an error.\n\nDetails are in:\n{ctx.logfile}',
                    MB_OK | MB_ICONERROR)
            return e.code if isinstance(e.code, int) else 1
        return 0
    except BaseException:
        log.exception('%s stopped because of an error', ctx.spec.app)
        message(ctx.spec, f'{ctx.spec.app} stopped because of an error.\n\nDetails are in:\n{ctx.logfile}',
                MB_OK | MB_ICONERROR)
        return 1
    return 0


def parse_args(spec, argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog='launch.py', description=f'Start {spec.app}.')
    ap.add_argument('--share', action='store_true', help='share on this network (when the app allows it)')
    ap.add_argument('--make-shortcut', action='store_true', help='put the icon on the Desktop and in the Start menu')
    ap.add_argument('--wait-pid', type=int, default=0, help='wait for this process (a copy being replaced) to end')
    ap.add_argument('--page', default='', help='open this page of the app')
    if spec.add_arguments:
        spec.add_arguments(ap)
    return ap.parse_args(argv)


def _handle_running(ctx: LaunchContext) -> int | None:
    """A server already answers on the port. Returns an exit code, or None when this copy should start."""
    spec, a = ctx.spec, ctx.args
    st = running_state(spec)
    if st and st.get('port') == spec.port:
        if spec.already_running:
            return spec.already_running(ctx, st)
        if a.share and not st.get('share'):
            message(spec, f'{spec.app} is already running for this computer only.\n\nUse "Quit {spec.app}" at '
                    'the bottom of its page, then start "Share on this network" again.')
        else:
            ctx.open_window(_start_url(ctx))
        return 0
    message(spec, f'Another program is already using port {spec.port}, so {spec.app} cannot start.\n\n'
            'Close the other program (for example another app from the same series) and try again.',
            MB_OK | MB_ICONERROR)
    return 1


def _start_url(ctx: LaunchContext) -> str | None:
    page = ctx.spec.start_page(ctx) if ctx.spec.start_page else ctx.args.page
    return f'{ctx.spec.url}/{page.lstrip("/")}' if page else None


def run(spec, argv=None, here: str | None = None) -> int:
    """The launcher. tools/launch.py does ``sys.exit(launcher.run(SPEC))``. Returns an exit code."""
    here = os.path.abspath(here or PACKAGE_HERE)
    a = parse_args(spec, argv)
    if a.make_shortcut:
        return make_shortcut(spec, here)
    if a.share and not spec.share_allowed:
        message(spec, f'{spec.app} cannot be shared on the network. It only runs for the person at this computer.',
                MB_OK | MB_ICONWARNING)
        return 1
    desktop.configure(spec)
    ctx = LaunchContext(spec=spec, here=here, args=a, share=bool(a.share),
                        message=lambda text, flags=MB_OK | MB_ICONINFO: message(spec, text, flags),
                        open_window=lambda url=None: open_window(spec, url))
    ctx.data, notes = prepare_data_dir(spec, here)
    ctx.logfile = start_logging(spec, ctx.data, echo=False)
    log.info('%s launcher started from %s (share=%s)', spec.app, here, a.share)
    for n in notes:
        log.info('User data: %s', n)
    if spec.prepare_data:
        spec.prepare_data(ctx)

    problems = check_files(here, spec)
    if problems:
        log.warning('File check: %s', '; '.join(problems))
        if message(spec, files_problem_text(spec, problems), MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES:
            return 1

    if a.wait_pid:
        wait_for_exit(a.wait_pid, spec.port)
    # single instance: the lock covers the checks below and the server's whole life (finding SA-32)
    lock = claim_instance(spec, timeout=0)
    if lock is None:
        for _ in range(240):                     # another launcher is starting or running: wait for its server
            if healthy(spec.port, 0.5):
                code = _handle_running(ctx)
                if code is not None:
                    return code
                lock = claim_instance(spec, timeout=30)
                break
            time.sleep(0.5)
        if lock is None:
            message(spec, f'{spec.app} is already starting. Its window opens by itself when it is ready.')
            return 0
    try:
        if healthy(spec.port):
            code = _handle_running(ctx)
            if code is not None:
                return code
        if port_in_use(spec.port):
            message(spec, f'Another program is already using port {spec.port}, so {spec.app} cannot start.',
                    MB_OK | MB_ICONERROR)
            return 1

        p = spec.prefix
        os.environ[p + '_DESKTOP'] = '1'
        clear = []
        for var, parts in spec.data_dirs.items():
            os.environ[var] = os.path.join(ctx.data, *parts)
            clear.append(os.environ[var])
        os.environ[p + '_CLEAR_DIRS'] = os.pathsep.join(clear)
        for var, parts in spec.user_dirs.items():          # the user's records: never in the clear list
            os.environ[var] = os.path.join(ctx.data, *parts)
        if ctx.share:
            ctx.address = '0.0.0.0'
            ctx.addresses = local_addresses()
            ctx.password = spec.share_password(ctx) if spec.share_password else new_password()
            env = spec.share_environment(ctx) if spec.share_environment else {p + '_SHARE_PASSWORD': ctx.password}
            os.environ[p + '_SHARING'] = '1'
            os.environ.update(env)
            log.info('Shared on this network at %s (port %s)', ', '.join(ctx.addresses) or '?', spec.port)
        else:
            for k in ('_SHARE_PASSWORD', '_SHARING'):
                os.environ.pop(p + k, None)
        if spec.before_server:
            code = spec.before_server(ctx)
            if code is not None:
                return code
        if ctx.share:
            show_share_window(ctx)

        state = dict(pid=os.getpid(), port=spec.port, share=ctx.share, started=time.time(), folder=here)
        if spec.state_extra:
            state.update(spec.state_extra(ctx) or {})
        atomic.write_json_atomic(desktop.state_file(), state, indent=None)

        def open_when_ready():
            for _ in range(240):
                if healthy(spec.port, 0.5):
                    ctx.open_window(_start_url(ctx))
                    return
                time.sleep(0.5)
            message(spec, f'{spec.app} did not start.\n\nDetails are in:\n{ctx.logfile}', MB_OK | MB_ICONERROR)
            desktop.shutdown('server did not start', 1)

        threading.Thread(target=open_when_ready, name=spec.slug + '-open', daemon=True).start()
        if not ctx.share:
            desktop.start_idle_watch()       # in share mode the sharing window decides when the app stops
        code = _serve(ctx)
        desktop.shutdown('server stopped' if code == 0 else 'server exited', code)
        return code
    finally:
        # normally never reached: shutdown() ends the process. Early returns release the lock.
        lock.release()
