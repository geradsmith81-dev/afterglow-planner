"""Phone layout: one switch the pages consult to fit a small, upright screen.

It starts ON when the browser says it is a phone (User-Agent contains Mobile, iPhone, iPod or Android) and
can be changed in the sidebar. Streamlit is imported only when a function is called.
"""
from __future__ import annotations

import logging

KEY = 'phone_layout'
PHONE_WORDS = ('mobi', 'iphone', 'ipod', 'android')
HELP = ('Fits the pages to a phone: settings in a panel at the top, the month as a list. '
        'It switches on by itself on phones.')


def _st(st=None):
    if st is not None:
        return st
    import streamlit
    return streamlit


def is_phone_agent(user_agent: str | None) -> bool:
    """True when a User-Agent text names a phone (or an Android tablet)."""
    ua = (user_agent or '').lower()
    return any(w in ua for w in PHONE_WORDS)


def detected(st=None) -> bool:
    """True when this browser identifies itself as a phone."""
    st = _st(st)
    try:
        ua = st.context.headers.get('User-Agent') or ''
    except Exception:                       # no browser (tests) or an old Streamlit
        logging.getLogger('sharedcore.device').debug('User-Agent not available', exc_info=True)
        ua = ''
    return is_phone_agent(ua)


def phone(st=None) -> bool:
    """The current phone-layout setting (starts as detected())."""
    st = _st(st)
    if KEY not in st.session_state:
        st.session_state[KEY] = detected(st)
    return bool(st.session_state[KEY])


def switch(st=None, help: str = HELP) -> None:
    """The sidebar 'Phone layout' toggle. Call once per run, before the page runs."""
    st = _st(st)
    phone(st)
    st.sidebar.toggle('Phone layout', key=KEY, help=help)


def input_panel(label: str, expanded: bool = False, st=None):
    """The sidebar on a computer, a fold-out panel at the top of the page on a phone."""
    st = _st(st)
    if phone(st):
        return st.expander(label, expanded=expanded, icon=':material/tune:')
    return st.sidebar
