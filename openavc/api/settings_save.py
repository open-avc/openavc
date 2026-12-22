"""The parts of a Settings save (``PATCH /api/system/config``) that change
``SystemConfig``: each runs inside ``saved_or_put_back``."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


def set_settings(
    cfg: Any, body: dict[str, Any], new_password: str | None, new_api_key: str | None,
) -> list[str]:
    """Each setting ``body`` names that this server has, set, and the two
    credentials in their stored form. The sections touched."""
    from openavc.api.auth import store_admin_password, store_api_key

    touched = [name for name, fields in body.items() if _set_section(cfg, name, fields)]
    if new_password is not None:
        store_admin_password(new_password)
    if new_api_key is not None:
        store_api_key(new_api_key)
    if (new_password is not None or new_api_key is not None) and "auth" not in touched:
        touched.append("auth")
    return touched


def _set_section(cfg: Any, name: str, fields: Any) -> bool:
    """Whether this server has the section, its known fields set."""
    current = cfg.section(name) if isinstance(fields, dict) else None
    if not current:
        return False
    for key in filter(current.__contains__, fields):
        cfg.set(name, key, fields[key])
    return True


@contextmanager
def safety_net_put_back_on_failure(cfg: Any) -> Iterator[None]:
    """The way back from a change of who can connect, armed before the save
    so there is never one without the other, as it was when that save fails."""
    from openavc import listen_safety_net

    armed = listen_safety_net.read(cfg.data_dir)
    try:
        yield
    except BaseException:
        listen_safety_net.put_back(cfg.data_dir, armed)
        raise
