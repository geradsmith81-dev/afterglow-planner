"""iCalendar (RFC 5545) text helpers: escaping of TEXT values and folding of long lines.

From Sidereal Enochian's calendar_pages.py (_ics_escape and _fold), with carriage returns also handled.
Build the lines of a calendar, put TEXT values through escape() (or use text_prop), and join them with
serialize(), which folds every line to 75 octets and ends each with CRLF.
"""
from __future__ import annotations

LIMIT = 75     # octets per line, not counting CRLF (RFC 5545 section 3.1)


def escape(text) -> str:
    """Escape a TEXT value: backslash, semicolon, comma and line breaks (RFC 5545 section 3.3.11)."""
    s = str(text).replace('\r\n', '\n').replace('\r', '\n')
    return s.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n')


def fold(line: str, limit: int = LIMIT) -> str:
    """Fold one content line into pieces of at most limit octets (UTF-8), never splitting a character.
    Continuation pieces start with one space. Pieces are joined with CRLF."""
    b = line.encode('utf-8')
    out = []
    first = True
    while len(b) > (limit if first else limit - 1):
        cut = limit if first else limit - 1
        while cut > 0 and (b[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append((b'' if first else b' ') + b[:cut])
        b = b[cut:]
        first = False
    out.append((b'' if first else b' ') + b)
    return '\r\n'.join(x.decode('utf-8') for x in out)


def text_prop(name: str, value, params: str = '') -> str:
    """'NAME;PARAMS:escaped value' for a TEXT property such as SUMMARY, DESCRIPTION or LOCATION."""
    return f'{name}{";" + params if params else ""}:{escape(value)}'


def serialize(lines) -> str:
    """Fold every line and join with CRLF, ending with CRLF, as RFC 5545 requires."""
    return '\r\n'.join(fold(x) for x in lines) + '\r\n'
