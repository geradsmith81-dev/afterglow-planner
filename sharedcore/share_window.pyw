r"""The sharing window: a small window started by the launcher in share mode, in place of a command window.

It shows the address(es) to open on other devices and the password. Closing it (or pressing "Stop sharing")
stops the sharing and the app; it also closes by itself when the app stops. The details arrive on standard
input as JSON, so the password never appears on a command line. From Reminisce Bull Sale's fork, which adds
an optional internet section (address, QR code and progress read from a state file).

Fields of the JSON: app, port, addresses, password, parent (process id), icon, and optionally
internet (bool), state_file, folder, texts. texts may set: title, heading, keep_open, audience, wifi_title,
password_label, note, internet_title, confirm_close (bool), confirm_text, qr_query (default '?key={password}').
"""
import base64
import ctypes
import json
import os
import sys

DEFAULT_TEXTS = {
    'title': '{app} - shared on this network',
    'heading': '{app} is shared on this network',
    'keep_open': '',
    'audience': 'On a phone, tablet or another computer on the same Wi-Fi, open:',
    'wifi_title': '',
    'password_label': 'Password:',
    'note': ('The password is new each time; anyone who has it can use the app. If Windows Firewall asks, '
             'allow Python on PRIVATE networks only. Do not share on public Wi-Fi (cafes, hotels, conferences).'),
    'internet_title': ' On a cellular signal, or any internet connection ',
    'confirm_close': False,
    'confirm_text': 'Stop sharing?\n\nOther devices will no longer be able to open {app}, and the app closes.',
    'qr_query': '?key={password}',
}


def load(text):
    """The window settings from the JSON text on standard input."""
    info = json.loads(text or '{}')
    app = info.get('app') or 'The app'
    port = int(info.get('port') or 0)
    texts = dict(DEFAULT_TEXTS)
    texts.update(info.get('texts') or {})
    for k, v in list(texts.items()):
        if isinstance(v, str):
            texts[k] = v.replace('{app}', app)
    addrs = [f'http://{ip}:{port}' for ip in info.get('addresses') or []] or \
        [f"(this computer's network address):{port}"]
    return dict(app=app, port=port, parent=int(info.get('parent') or 0), password=info.get('password', ''),
                internet=bool(info.get('internet')), state_file=info.get('state_file') or '',
                folder=info.get('folder') or '', icon=info.get('icon') or '', addresses=addrs, texts=texts)


def parent_alive(pid):
    if not pid:
        return True
    try:
        k = ctypes.windll.kernel32
    except AttributeError:                       # not Windows
        return True
    h = k.OpenProcess(0x00100000, False, int(pid))          # SYNCHRONIZE
    if not h:
        return False
    try:
        return k.WaitForSingleObject(h, 0) == 0x102         # WAIT_TIMEOUT: still running
    finally:
        k.CloseHandle(h)


def read_state(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):            # no state file yet, or half written: try again next second
        return {}


def qr_png(text, folder=''):
    """PNG bytes of a QR code (sharedcore's own encoder), or None."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (here, folder):
            if p and p not in sys.path:
                sys.path.insert(0, p)
        import qr_code
        return qr_code.png(text, scale=5, border=3)
    except Exception:  # noqa: BLE001 - optional picture (needs Pillow); the address is shown without it
        return None


def message_text(cfg):
    t = cfg['texts']
    return (f"{cfg['texts']['heading']}.\n\n{t['audience']}\n" + '\n'.join('    ' + a for a in cfg['addresses'])
            + f"\n\n{t['password_label']}  {cfg['password']}\n\n"
            + ('The internet address is shown in the app.\n\n' if cfg['internet'] else '')
            + 'If Windows Firewall asks, allow Python on PRIVATE networks only. Do not share on public Wi-Fi.\n\n'
            'Click OK to stop sharing and close the app.')


def message_only(cfg):
    ctypes.windll.user32.MessageBoxW(0, message_text(cfg), cfg['texts']['title'], 0x40 | 0x10000)


def window(cfg):
    import tkinter as tk
    from tkinter import ttk
    t = cfg['texts']
    app, pw = cfg['app'], cfg['password']
    root = tk.Tk()
    root.title(t['title'])
    root.resizable(False, False)
    try:
        root.iconbitmap(cfg['icon'])
    except (tk.TclError, OSError):           # icon missing or unreadable: the window works without it
        pass
    f = ttk.Frame(root, padding=18)
    f.pack()
    ttk.Label(f, text=t['heading'], font=('Segoe UI', 12, 'bold')).pack(anchor='w')
    if t['keep_open']:
        ttk.Label(f, text=t['keep_open'], foreground='#a12916', wraplength=460, justify='left').pack(anchor='w',
                                                                                                    pady=(4, 0))

    def copy(text):
        root.clipboard_clear()
        root.clipboard_append(text)

    def password_row(parent, pady):
        row = ttk.Frame(parent)
        row.pack(anchor='w', pady=pady)
        ttk.Label(row, text=t['password_label']).pack(side='left')
        ttk.Label(row, text=pw, font=('Consolas', 15, 'bold')).pack(side='left', padx=10)
        ttk.Button(row, text='Copy', command=lambda: copy(pw)).pack(side='left')

    net = {}
    if t['wifi_title'] or cfg['internet']:
        password_row(f, (10, 2))
        if cfg['internet']:
            box = ttk.LabelFrame(f, text=t['internet_title'], padding=10)
            box.pack(anchor='w', fill='x', pady=(12, 4))
            net['status'] = ttk.Label(box, text='Connecting to the internet...', wraplength=440, justify='left')
            net['status'].pack(anchor='w')
            net['url'] = ttk.Label(box, text='', font=('Consolas', 12))
            net['url'].pack(anchor='w', pady=(4, 0))
            net['qr'] = ttk.Label(box)
            net['qr'].pack(anchor='w', pady=(6, 0))
            net['copy'] = ttk.Button(box, text='Copy address', state='disabled')
            net['copy'].pack(anchor='w', pady=(6, 0))
            net['shown'] = ''
        wifi = ttk.LabelFrame(f, text=t['wifi_title'] or ' On this network ', padding=10)
        wifi.pack(anchor='w', fill='x', pady=(8, 4))
        for a in cfg['addresses']:
            ttk.Label(wifi, text=a, font=('Consolas', 12)).pack(anchor='w')
    else:
        ttk.Label(f, text=t['audience']).pack(anchor='w', pady=(10, 2))
        for a in cfg['addresses']:
            ttk.Label(f, text=a, font=('Consolas', 13)).pack(anchor='w', padx=12)
        password_row(f, (12, 2))
    ttk.Label(f, wraplength=460, justify='left', text=t['note']).pack(anchor='w', pady=(10, 12))

    def ask_close():
        if t['confirm_close']:
            from tkinter import messagebox
            if not messagebox.askyesno(app, t['confirm_text'], icon='warning', default='no', parent=root):
                return
        root.destroy()
    ttk.Button(f, text='Stop sharing and close ' + app, command=ask_close).pack(anchor='e')
    root.protocol('WM_DELETE_WINDOW', ask_close)

    def update_internet():
        s = read_state(cfg['state_file'])
        state = s.get('internet', 'starting')
        if state == 'downloading':
            net['status'].config(text='Downloading the free internet connector (first time only): '
                                      f'{int(100 * (s.get("progress") or 0))}%')
        elif state in ('starting', 'connecting'):
            net['status'].config(text='Connecting to the internet...')
        elif state == 'failed':
            net['status'].config(text='Not on the internet: ' + (s.get('error') or 'the connection failed.') +
                                      '\nDevices on this network can still open the app.')
            net['url'].config(text='')
            net['qr'].config(image='')
            net['copy'].config(state='disabled')
            net['shown'] = ''
        elif state == 'ready':
            url = s.get('public_url') or ''
            if url and url != net['shown']:
                net['shown'] = url
                net['status'].config(text='Phones anywhere (cellular or Wi-Fi) scan this code or open:')
                net['url'].config(text=url)
                png = qr_png(url.rstrip('/') + '/' + t['qr_query'].replace('{password}', pw), cfg['folder'])
                if png:
                    img = tk.PhotoImage(data=base64.b64encode(png).decode())
                    net['qr'].config(image=img)
                    net['qr'].image = img
                net['copy'].config(state='normal', command=lambda: copy(url))

    def watch():
        if not parent_alive(cfg['parent']):
            root.destroy()
            return
        if cfg['internet']:
            try:
                update_internet()
            except Exception:  # noqa: BLE001 - keeps the window (and the app) running; retried each second
                pass
        root.after(1000, watch)
    root.after(300, watch)
    root.mainloop()


def main(stdin_text=None):
    cfg = load(sys.stdin.read() if stdin_text is None else stdin_text)
    if parent_alive(cfg['parent']):
        try:
            window(cfg)
        except Exception:  # noqa: BLE001 - no usable Tk window: the same details in a plain Windows message
            message_only(cfg)


if __name__ == '__main__':
    main()
