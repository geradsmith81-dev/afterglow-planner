"""Small page helpers shared by the apps.

month_box follows the cross-app convention of 1 December 2026: month drop-downs must not open the phone
or tablet keyboard, which hides the list. filter_mode=None turns typing off in the box (Streamlit 1.66 and
later); an older Streamlit without filter_mode gets an ordinary box. The check is made with
inspect.signature on st.selectbox, as in every app's own copy.
"""
from __future__ import annotations

import inspect

_NO_TYPING = None


def no_typing_kwargs(selectbox=None) -> dict:
    """{'filter_mode': None} when selectbox (default st.selectbox) accepts filter_mode, else {}."""
    global _NO_TYPING
    if selectbox is None and _NO_TYPING is not None:
        return dict(_NO_TYPING)
    fn = selectbox
    if fn is None:
        import streamlit as st
        fn = st.selectbox
    try:
        ok = 'filter_mode' in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        ok = False
    kw = {'filter_mode': None} if ok else {}
    if selectbox is None:
        _NO_TYPING = kw
    return dict(kw)


def month_box(where, *args, **kwargs):
    """where.selectbox(...) without typing, for month lists. where is st, st.sidebar or a column.

    A filter_mode given by the caller is kept.
    """
    try:
        kw = no_typing_kwargs()
    except ImportError:                    # no Streamlit installed: look at where.selectbox itself
        kw = no_typing_kwargs(where.selectbox)
    kw.update(kwargs)
    return where.selectbox(*args, **kw)
