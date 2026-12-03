"""Desktop-only behaviour shared by the apps: data folder, Quit button, automatic shutdown, the sharing
password, telling the person at this computer apart from other devices, wrong-password limits and
clearing stored data.

Call configure(SPEC) once (the app's desktop.py wrapper does this). Streamlit is never imported at module
level: pages pass their ``st`` module in, so this file also loads in the starters, before the app's own
environment exists. Everything is off on the hosted copy, because only the launcher sets PREFIX_DESKTOP=1.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import shutil
import threading
import time
from typing import Callable, NamedTuple

__all__ = ['configure', 'spec', 'is_desktop', 'data_dir', 'state_file', 'share_password', 'is_sharing',
           'via_internet', 'client_is_local', 'client_key', 'AttemptLimiter', 'limiter', 'blocked_for',
           'record_failure', 'wait_text', 'require_password', 'office_unlock', 'is_office', 'on_shutdown',
           'shutdown', 'start_idle_watch', 'ClearResult', 'clear_folders', 'cache_dirs', 'desktop_controls',
           'FORWARD_HEADERS']

log = logging.getLogger('sharedcore.desktop')
_SPEC = None
_exit = os._exit                      # replaced in tests
_sleep = time.sleep                   # the pause after a wrong password (replaced in tests)


def configure(app_spec) -> None:
    """Set the AppSpec this process works for. Call before any other function here."""
    global _SPEC, log
    _SPEC = app_spec
    log = logging.getLogger(app_spec.slug + '.desktop')


def spec():
    """The configured AppSpec (RuntimeError when configure() has not been called)."""
    if _SPEC is None:
        raise RuntimeError('sharedcore.desktop.configure(SPEC) has not been called')
    return _SPEC


def _env(name: str) -> str:
    return os.environ.get(spec().prefix + name) or ''


# ------------------------------------------------------------------------------------------ where things are
def is_desktop() -> bool:
    """True when the app was started by the desktop launcher (PREFIX_DESKTOP=1)."""
    return _env('_DESKTOP') == '1'


def data_dir() -> str:
    """Per-user data folder: %LOCALAPPDATA%\\<data_folder>, unless the AppSpec's data_dir hook decides."""
    s = spec()
    if s.data_dir:
        return s.data_dir()
    base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
    return os.path.join(base, s.data_folder)


def state_file() -> str:
    """The running-server note (server.json) in the data folder."""
    return os.path.join(data_dir(), 'server.json')


def share_password() -> str:
    """The one-time sharing password set by the launcher, or '' when not shared."""
    return _env('_SHARE_PASSWORD')


def is_sharing() -> bool:
    """True while the app is shared on the network (PREFIX_SHARING=1 or a sharing password is set)."""
    return _env('_SHARING') == '1' or bool(share_password())


# ------------------------------------------------------------------------------------------ who is asking
FORWARD_HEADERS = ('cf-connecting-ip', 'cf-ray', 'cdn-loop', 'x-forwarded-for', 'forwarded', 'x-real-ip')


def _headers(st) -> dict:
    try:
        return {k.lower(): v for k, v in st.context.headers.items()}
    except Exception:                       # no browser request (tests, starters) or an older Streamlit
        log.debug('Request headers not available', exc_info=True)
        return {}


def _ip(st) -> str:
    try:
        return (st.context.ip_address or '').strip()
    except Exception:                       # no browser request (tests, starters) or an older Streamlit
        log.debug('Client address not available', exc_info=True)
        return ''


def _is_loopback(ip: str) -> bool:
    if not ip:
        return False
    try:
        return ipaddress.ip_address(ip.split('%')[0]).is_loopback
    except ValueError:
        return ip == 'localhost'


def via_internet(st) -> bool:
    """True for a visitor who came through an internet connector (or claims to, with forwarding headers).

    Such requests reach the app from this computer's own connector, so their address looks local; the
    headers the connector adds give them away. Adding the headers can only make a visitor count as remote,
    never as local, so this errs on the safe side.
    """
    h = _headers(st)
    return any(k in h for k in FORWARD_HEADERS)


def client_is_local(st) -> bool:
    """True when the person using this page is sitting at this computer.

    Not shared: the server only listens on this computer, so every visitor is local (unless the request
    came through an internet connector). Shared: only a loopback address counts; an unknown one does not.
    """
    if via_internet(st):
        return False
    if not is_sharing():
        return True
    return _is_loopback(_ip(st))


def client_key(st) -> str:
    """Who is trying a password, for the wrong-password limits (finding SB-005).

    The connection's own address (st.context.ip_address). Forwarding headers are used only when the
    request came through the internet connector on this computer (loopback address plus the headers);
    a device on the network cannot pick a new key per try by sending made-up headers.
    """
    ip = _ip(st)
    if _is_loopback(ip) and via_internet(st):
        h = _headers(st)
        fwd = (h.get('cf-connecting-ip') or (h.get('x-forwarded-for') or '').split(',')[0]).strip()
        if fwd:
            return 'internet:' + fwd
        return 'internet:unknown'
    return ip or 'unknown'


class AttemptLimiter:
    """Wrong-password limit: after max_fails failures within window_s seconds a key waits until the oldest
    of them is window_s old. Thread-safe; kept in memory for the life of the server."""

    def __init__(self, window_s: float = 15 * 60, max_fails: int = 8, clock: Callable[[], float] = time.time):
        self.window_s, self.max_fails, self._clock = window_s, max_fails, clock
        self._lock = threading.Lock()
        self._fails: dict[str, list[float]] = {}

    def blocked_for(self, key: str) -> int:
        """Seconds until key may try again (0 = allowed)."""
        now = self._clock()
        with self._lock:
            t = [x for x in self._fails.get(key, []) if now - x < self.window_s]
            self._fails[key] = t
            if len(t) >= self.max_fails:
                return int(self.window_s - (now - t[0])) + 1
        return 0

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._fails.setdefault(key, []).append(self._clock())

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


limiter = AttemptLimiter()


def blocked_for(key: str) -> int:
    """limiter.blocked_for(key)."""
    return limiter.blocked_for(key)


def record_failure(key: str) -> None:
    """limiter.record_failure(key)."""
    limiter.record_failure(key)


def wait_text(seconds: int) -> str:
    """'Too many wrong tries. Please wait about N minutes and try again.'"""
    m = max(1, round(seconds / 60))
    return f'Too many wrong tries. Please wait about {m} minute{"s" if m != 1 else ""} and try again.'


def _matches(given: str, pw: str) -> bool:
    return bool(pw) and hmac.compare_digest((given or '').strip().lower().encode('utf-8'),
                                            pw.lower().encode('utf-8'))


def require_password(st, password: str | None = None, heading: str | None = None, prompt: str | None = None,
                     button: str | None = None) -> None:
    """Ask visitors from other devices for the sharing password; stop the page until it is given.

    Wrong tries count against client_key(st) in the shared limiter.
    """
    pw = share_password() if password is None else password
    if not is_sharing() or not pw or client_is_local(st) or st.session_state.get('_dk_auth'):
        return
    app = spec().app
    who = 'share:' + client_key(st)
    st.markdown(heading or f'### {app} is shared from another computer')
    st.write(prompt or 'Enter the password shown in the sharing window on that computer.')
    with st.form('dk_pw', clear_on_submit=True):
        given = st.text_input('Password', type='password')
        ok = st.form_submit_button(button or f'Open {app}')
    if ok:
        wait = blocked_for(who)
        if wait:
            st.error(wait_text(wait))
            st.stop()
        if _matches(given, pw):
            limiter.reset(who)
            st.session_state['_dk_auth'] = True
            st.rerun()
        record_failure(who)
        _sleep(1.5)      # slows down guessing
        st.error('That password is not right.')
    st.stop()


def office_unlock(st, given: str, password: str, session_key: str = '_office') -> bool:
    """True (and session_state[session_key] set) when the office password is right.

    Never possible through the internet connector; wrong tries count against 'office:' + client_key(st).
    """
    if via_internet(st):
        return False
    key = 'office:' + client_key(st)
    if blocked_for(key):
        return False
    if _matches(given, password):
        limiter.reset(key)
        st.session_state[session_key] = True
        return True
    record_failure(key)
    _sleep(1.5)
    return False


def is_office(st, session_key: str = '_office') -> bool:
    """This computer, or a device unlocked with office_unlock(); never a visitor through the internet."""
    if via_internet(st):
        return False
    return client_is_local(st) or bool(st.session_state.get(session_key))


# ------------------------------------------------------------------------------------------ stopping the app
_shutdown_hooks: list = []
_shutting = threading.Lock()


def on_shutdown(fn: Callable[[], None]) -> None:
    """Run fn() when the app stops (each hook once, in order; errors are logged)."""
    _shutdown_hooks.append(fn)


def shutdown(reason: str, code: int = 0) -> None:
    """Stop the whole server process: run the shutdown hooks, remove server.json if it is this process's,
    flush the logs, and exit with code."""
    if not _shutting.acquire(blocking=False):      # a second caller waits for the first to finish
        time.sleep(5)
        _exit(code)
        return
    log.info('Stopping %s: %s', spec().app if _SPEC else 'the app', reason)
    for fn in list(_shutdown_hooks):
        try:
            fn()
        except Exception:
            log.exception('Shutdown step failed')
    try:
        with open(state_file(), encoding='utf-8') as f:
            mine = json.load(f).get('pid') == os.getpid()
        if mine:
            os.remove(state_file())
    except (OSError, ValueError, AttributeError):   # no server.json, or not this app's: nothing to remove
        log.debug('server.json was not removed', exc_info=True)
    for h in logging.getLogger().handlers:
        try:
            h.flush()
        except (OSError, ValueError):       # a closed or broken log stream must not stop the shutdown
            pass
    _exit(code)


def _active_sessions():
    """Number of open app windows, or None while Streamlit is still starting up."""
    from streamlit.runtime import Runtime
    if not Runtime.exists():
        return None
    mgr = getattr(Runtime.instance(), '_session_mgr', None)   # set a moment after the runtime exists
    if mgr is None:
        return None
    return mgr.num_active_sessions()


def start_idle_watch(idle_s: float = 90, first_s: float = 600, poll_s: float = 5,
                     *, _count=None, _stop=None, _sleep=None) -> threading.Thread:
    """Stop the server once the app window has been closed. Returns the (daemon) watcher thread.

    Counts polls rather than clock time, so a computer waking from sleep is not mistaken for a long idle
    spell. While Streamlit is still starting (no runtime, or no session manager yet) the poll does not
    count as an error; the watch gives up only after 12 consecutive failed polls.
    """
    count = _count or _active_sessions
    stop = _stop or shutdown
    sleep = _sleep or time.sleep
    need = max(1, int(round(idle_s / poll_s)))
    first_polls = max(1, int(round(first_s / poll_s)))

    def run():
        seen = False
        empty = waited = failures = 0
        while True:
            sleep(poll_s)
            try:
                n = count()
                failures = 0
            except Exception:
                failures += 1
                if failures >= 12:
                    log.exception('Automatic shutdown is off: cannot count open app windows')
                    return
                continue
            if n is None:          # Streamlit still starting: not counted
                continue
            if n > 0:
                seen, empty = True, 0
                continue
            if not seen:
                waited += 1
                if waited >= first_polls:
                    stop('no app window was opened within %d seconds' % first_s)
                    return
                continue
            empty += 1
            if empty >= need:
                stop('the app window was closed')
                return

    name = (spec().slug if _SPEC else 'sharedcore') + '-idle-watch'
    th = threading.Thread(target=run, name=name, daemon=True)
    th.start()
    return th


def _quit_now():
    shutdown('Quit button')


# ------------------------------------------------------------------------------------------ stored data
class ClearResult(NamedTuple):
    files: int        # files removed
    bytes: int        # bytes removed
    left: int         # files that could not be removed (open in another program, no permission)
    left_bytes: int


def _folder_size(path: str) -> tuple[int, int]:
    n = b = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                b += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return n, b


def clear_folders(paths) -> ClearResult:
    """Delete the contents of the given folders and recount afterwards, so files that could not be deleted
    are reported as left, not as removed (finding SA-12)."""
    n_all = b_all = left = left_b = 0
    for p in paths:
        if not p or not os.path.isdir(p):
            continue
        n, b = _folder_size(p)
        shutil.rmtree(p, ignore_errors=True)
        os.makedirs(p, exist_ok=True)
        n2, b2 = _folder_size(p)
        n_all += n - n2
        b_all += b - b2
        left += n2
        left_b += b2
    return ClearResult(n_all, b_all, left, left_b)


def cache_dirs() -> list[str]:
    """The stored-data folders the launcher set up for this run (empty on the hosted copy)."""
    raw = _env('_CLEAR_DIRS')
    return [p for p in raw.split(os.pathsep) if p]


# ------------------------------------------------------------------------------------------ page controls
def desktop_controls(st, on_cleared=None, where=None) -> None:
    """The 'This computer' expander (stored data, data folder, Quit), for the person at this computer only.

    where: the container to draw in (default st; Reminisce Bull Sale passes st.sidebar).
    """
    if not is_desktop() or not client_is_local(st):
        return
    s = spec()
    box = where if where is not None else st
    dirs = cache_dirs()
    title = 'This computer: stored data and quitting' if dirs else f'This computer: quitting {s.app}'
    with box.expander(title):
        if dirs:
            if s.clear_text:
                st.caption(s.clear_text)
            sure = st.checkbox('Yes, delete the ' + s.clear_title, key='dk_clear_sure')
            if st.button('Clear stored data', key='dk_clear', disabled=not sure):
                r = clear_folders(dirs)
                if on_cleared:
                    on_cleared()
                st.success(f'Removed {r.files:,} stored files ({r.bytes / 1e6:,.1f} MB).')
                if r.left:
                    st.warning(f'{r.left:,} files ({r.left_bytes / 1e6:,.1f} MB) could not be removed, probably '
                               f'because another program has them open. Quit {s.app}, close other programs '
                               'and try again.')
        st.caption(f"{s.app}'s data folder on this computer: {data_dir()}")
        if is_sharing():
            st.caption(f'{s.app} is shared on this network. Close the sharing window (the one with the password) '
                       'to stop sharing.')
        if st.button(f'Quit {s.app}', key='dk_quit', type='primary'):
            st.info(f'{s.app} has stopped. You can close this window.')
            st.html('<script>setTimeout(function(){try{window.close()}catch(e){}}, 400)</script>',
                    unsafe_allow_javascript=True)
            threading.Timer(1.0, _quit_now).start()
