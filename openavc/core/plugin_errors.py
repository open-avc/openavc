"""What the plugin API raises, and what a plugin raises to say why it cannot
start.

Both are imported from ``openavc.core.plugin_api``, the plugin's one front,
which re-exports them: a plugin never imports this module by name.

Standard library only.
"""

from __future__ import annotations


class PluginPermissionError(Exception):
    """Raised when a plugin attempts an action it hasn't declared."""


class PluginRefusal(RuntimeError):
    """Raise from ``start()`` with a sentence for the integrator setting up the plugin.

    The plugin's card in the Programmer shows the sentence, and the AI
    assistant answers with it as written, so word it for the person who has
    to act: what is missing and where to put it right ("Enter the API key in
    this plugin's settings."). Anything else ``start()`` raises still shows on
    the card, but the assistant is told only that the plugin couldn't start
    and that the Programmer's Log has the details: the assistant's answers are
    kept in the cloud chat history, and an exception's own text is not
    written for a reader and may carry a local path or an address.

    A RuntimeError, so code that catches one still catches it, and so the
    fallback a plugin that also runs on earlier releases imports it with
    behaves the same there, where the card shows the sentence as before::

        try:
            from openavc.core.plugin_api import PluginRefusal
        except ImportError:  # OpenAVC before 0.38.0
            PluginRefusal = RuntimeError
    """
