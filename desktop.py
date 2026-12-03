"""Desktop-only behaviour for Afterglow (thin wrapper: the code is in sharedcore/desktop.py).

Covers where this computer keeps Afterglow's data, the Quit button, the automatic shutdown when the app
window is closed, the password used when the app is shared on the local network, and clearing stored data.
Everything here is switched off on the hosted (GitHub / Streamlit Community Cloud) copy, because only
tools/launch.py sets AFTERGLOW_DESKTOP=1. Pages keep using ``import desktop as dk``.
"""
from app_spec import SPEC
from sharedcore import compat
from sharedcore import desktop as _core

_core.configure(SPEC)
from sharedcore.desktop import *  # noqa: E402,F401,F403

globals().update(compat.desktop_names(SPEC))
