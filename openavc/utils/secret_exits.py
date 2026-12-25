"""THE rules for a value on its way out by an exit that may not carry a secret.

``utils/secret_audience`` says which exits may carry a secret at all, and
``utils/log_redaction`` holds every secret the system knows (one registry,
fed by one collector). These are the three shapes a value leaves in, each
asked by every exit of that shape, naming the exit:

  - **a state value** (:func:`state_value_as`): the cloud's relay, its alerts
    and the assistant's state tools, and the state's own log line. Driver
    state on this system may carry a secret (a camera's stream address holds
    its login so a panel can play it); every other exit gets a value a driver
    wrote under a credential's name as ``***`` (:func:`named_secret_state`),
    unless the driver marks it ``secret: false``, and its text as
    :func:`text_as` gives it.
  - **a text** (:func:`text_as`): the password of any
    ``scheme://user:password@host`` address and every registered secret
    masked.
  - **a config nothing declares the secrets of** (:func:`config_as`): a
    plugin's, an orphaned device's. Each field named like a credential is
    ``***`` at any depth and every other text is as :func:`text_as` gives it;
    ``log_redaction.keep_masked_secrets`` with ``shown`` set to the same
    exit's :func:`text_as` puts the saved text back when the config is sent
    back as it was read.
  - **a message** (:func:`message_as`): what a frame a WebSocket client is
    sent carries, each text at any depth as :func:`text_as` gives it
    (``core/ws_hub.frame_as`` asks it for each field but the frame's own
    routing names).
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.utils.log_redaction import (
    IDENTITY_KEYS,
    REDACTED,
    SECRET_KEY_EXACT,
    get_secret_registry,
    is_secret_key,
    mask_secrets_by_name,
    mask_url_password,
    secret_text,
)
from openavc.utils.secret_audience import may_carry_secret


# A credential's name in a config that is an ordinary word for a reading: a
# device's own id for an input, a preset or a scene. A setting's credential is
# masked wherever its value turns up (the registry), whatever its name in state.
_READING_NAMES = frozenset({"key"})

# The whole names a state value is masked under, beside every name holding one
# of ``log_redaction.SECRET_KEY_SUBSTRINGS``. The Driver Builder reads both
# (generated into ``types.gen.ts``) to offer ``secret: false`` where it matters.
MASKED_STATE_NAMES = SECRET_KEY_EXACT - IDENTITY_KEYS - _READING_NAMES


def named_secret_state(key: Any, value: Any, *, usernames: bool = False) -> bool:
    """Whether ``value`` is text or a number a driver wrote to state under a
    credential's name (``auth_token``, ``password``, a ``pin`` read as a
    number: ``is_secret_key`` on the key's last part, the bare word ``key``
    aside). A username names an account, so it counts only for an exit about
    its one device (``usernames``, a report). A value the driver marks
    ``secret: false`` is none, which the registry knows by its whole key
    (``device.<id>.<name>``): under a shorter one the name alone decides."""
    if not secret_text(value):
        return False
    name = str(key).rsplit(".", 1)[-1].lower()
    if name in _READING_NAMES or not is_secret_key(name):
        return False
    if name in IDENTITY_KEYS:
        return usernames
    return not get_secret_registry().readings.holds(key)


def state_value_as(where: Any, key: Any, value: Any) -> Any:
    """The state value under ``key`` as the exit ``where`` may carry it:
    as it is where it may carry a secret; else ``***`` under a credential's
    name, and its text as :func:`text_as` gives it. A number is given as it
    is unless it is a registered secret itself (a PIN the driver read as
    one); a flag and nothing always are."""
    if may_carry_secret(where):
        return value
    if named_secret_state(key, value):
        return REDACTED
    text = secret_text(value)
    if text is not None and not isinstance(value, str):
        return REDACTED if text_as(where, text) == REDACTED else value
    return text_as(where, value)


def text_as(where: Any, text: Any) -> Any:
    """``text`` as the exit ``where`` may carry it: as it is where it may
    carry a secret; else with the password of any
    ``scheme://user:password@host`` address and every registered secret
    masked. Anything but text is returned as it is."""
    if not isinstance(text, str) or not text:
        return text
    if may_carry_secret(where):
        return text
    if "@" in text:
        text = mask_url_password(text)
    registry = get_secret_registry()
    return registry.masked(where, text) if registry.has_secrets() else text


def _text_leaves(value: Any, shown: Callable[[str], str]) -> Any:
    """``value`` with each text inside it, at any depth, as ``shown`` gives it."""
    if isinstance(value, dict):
        return {key: _text_leaves(item, shown) for key, item in value.items()}
    if isinstance(value, list):
        return [_text_leaves(item, shown) for item in value]
    return shown(value) if isinstance(value, str) and value != REDACTED else value


def config_as(where: Any, config: Any) -> Any:
    """A config nothing declares the secrets of as the exit ``where`` may
    carry it: each field named like a credential as ``***``
    (``log_redaction.mask_secrets_by_name``), every other text as
    :func:`text_as` gives it."""
    if may_carry_secret(where):
        return config
    return _text_leaves(mask_secrets_by_name(config), lambda text: text_as(where, text))


# What a message may hold that JSON writes as it is.
_JSON_SCALARS = (int, float, bool, type(None))


def message_as(where: Any, message: Any) -> Any:
    """A message on its way to a client as the exit ``where`` may carry it:
    as it is where it may carry a secret; else a copy with each text inside
    it, at any depth, as :func:`text_as` gives it, and a value JSON cannot
    write as its text so given, so an encoder's ``default=str`` writes
    nothing unmasked. Never changes ``message``: the bus hands every
    subscriber the same payload."""
    if may_carry_secret(where):
        return message
    return _message_leaves(where, message)


def _message_leaves(where: Any, value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _message_leaves(where, item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_message_leaves(where, item) for item in value]
    return _leaf_as(where, value)


def _leaf_as(where: Any, value: Any) -> Any:
    """One value in a message: a number, a flag or nothing as it is, anything
    else as its text masked."""
    if isinstance(value, _JSON_SCALARS):
        return value
    return text_as(where, str(value))


def addresses_as(where: Any, info: dict) -> dict:
    """A device's listing, details or connection test with where it connects,
    and the links built from its address, as the exit ``where`` may carry them:
    a login typed into the address keeps its username, its password masked."""
    return {**info, **{key: message_as(where, info[key]) for key in ("connection", "actions") if key in info}}
