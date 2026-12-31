"""Rules for names that become URL path segments (portfolios, groups)."""

from __future__ import annotations

import unicodedata

MAX_NAME_LENGTH = 64

# Characters that render as nothing, or reorder the text around them, so two
# different names can look identical (or one can read as another). Zero-width
# joiners and non-joiners are NOT here: emoji sequences and some scripts need them.
INVISIBLE_IN_NAMES = frozenset(
    [0x00AD, 0x061C, 0x200B, 0x200E, 0x200F, 0x2028, 0x2029, 0x2060, 0xFEFF]
    + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))
)


def clean_name(name: str | None, kind: str = "Portfolio") -> str:
    """Strip and validate a new portfolio or group name (``kind`` words the messages).

    A name ends up in URL paths (``/portfolios/{name}``, ``/groups/{name}``) and in the hash route,
    so a ``/`` or ``\\`` would make it unreachable, ``.`` and ``..`` would be
    resolved by the browser as path steps (``DELETE /portfolios/..`` is
    ``DELETE /``), and control characters are never intended. Everything else, including spaces, ``&``, ``%``, ``#``
    and ``?``, is fine because clients percent-encode it.
    """
    # NFC, so a composed and a decomposed "é" are the same name.
    name = unicodedata.normalize("NFC", (name or "").strip())
    if not name:
        raise ValueError(f"{kind} name is required.")
    if name in (".", ".."):
        raise ValueError(f"{kind} name cannot be . or .. (a URL resolves them as path steps).")
    if any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError(f"{kind} name cannot contain / or \\ or control characters.")
    if any(ord(c) in INVISIBLE_IN_NAMES for c in name):
        raise ValueError(f"{kind} name cannot contain invisible or text-direction characters.")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"{kind} name is limited to {MAX_NAME_LENGTH} characters.")
    return name


def fold(name: str) -> str:
    """The key two names must not share: normalised, then case-folded (so ``ß`` == ``ss``)."""
    return unicodedata.normalize("NFC", name).casefold()
