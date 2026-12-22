"""THE rule for whether the panel does something on its own for a control.

A project turns each automatic behavior off for every control
(``UISettings.auto_*``, and ``show_error_messages``), and one control can
differ (``UIElement.automatic``): the control's own choice where it has made
one, else the project's. The panel's copy is ``web/panel/modules/automatic.js``;
``tests/test_panel_automatic_mirror.py`` runs both over one corpus.

The server asks it where it answers for a panel: a toggle on a device that is
away presses the way its light is drawn, and with ``device_away`` off the light
keeps the last value (``core/press_rule.resolve_press``).
"""

from __future__ import annotations

from typing import Any

from openavc.core.project_loader import UISettings

#: The settings whose name is not the behavior's with ``auto_`` before it.
_NAMED_APART = {"error_messages": "show_error_messages"}


def setting_name(behavior: str) -> str:
    """The project setting for a behavior a control can choose for itself."""
    return _NAMED_APART.get(behavior, f"auto_{behavior}")


def _field(holder: Any, name: str) -> Any:
    return holder.get(name) if isinstance(holder, dict) else getattr(holder, name, None)


def chosen(settings: Any, element: Any, behavior: str) -> Any:
    """What is chosen for ``behavior`` on ``element``: its own choice, else
    the project's, else the default."""
    own = _field(_field(element, "automatic"), behavior)
    if own is not None:
        return own
    name = setting_name(behavior)
    project = _field(settings, name)
    return UISettings.model_fields[name].default if project is None else project
