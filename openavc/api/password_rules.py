"""THE rules for a new Programmer password, asked by the two doors that set
one: first-run setup (``auth.claim_instance``) and the Settings save (``PATCH
/api/system/config``)."""

from __future__ import annotations

import unicodedata

PASSWORD_MIN_LENGTH = 8

PASSWORD_TOO_SHORT = f"Password must be at least {PASSWORD_MIN_LENGTH} characters."

PASSWORD_CANNOT_BE_TYPED = "A password can't contain a line break or another control character."


def password_too_short(password: str) -> bool:
    """THE admin-password floor, asked by both doors that set one: first-run
    setup (``claim_instance``) and the Settings save (``PATCH
    /api/system/config``). Before it was shared, the same password was refused
    on the first-run screen and accepted a minute later in Settings.

    Pass the trimmed value, which is what gets stored. The empty string counts
    as too short, so a door where empty means *clear the credential* (Settings)
    asks only about a non-empty value.

    A write-time rule only. A password already stored under the floor (set
    before the rule reached Settings, or written into ``system.json`` or the
    environment by hand) keeps signing in: refusing it at startup or at sign-in
    would lock the room out rather than protect it.
    """
    return len(password) < PASSWORD_MIN_LENGTH


def password_cannot_be_typed(password: str) -> bool:
    """Whether a new password holds a character no sign-in box takes, a line
    break first among them. The browser's box drops one, so the password would
    open nothing, and on a Raspberry Pi the same password becomes the system
    account's through a tool that reads one account a line. Asked by the two
    doors ``password_too_short`` is, of a new password only."""
    return any(unicodedata.category(character) == "Cc" for character in password)


#: The sentence for each refusal ``password_refusal`` names.
PASSWORD_REFUSALS = {"weak_password": PASSWORD_TOO_SHORT, "untypable_password": PASSWORD_CANNOT_BE_TYPED}


def password_refusal(password: str) -> str | None:
    """Which rule a new password breaks, a key of ``PASSWORD_REFUSALS``, or None."""
    if password_too_short(password):
        return "weak_password"
    return "untypable_password" if password_cannot_be_typed(password) else None
