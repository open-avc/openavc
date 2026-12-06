"""What the start says when its automatic rollback stops: ``RollbackStopped``
and its three sentences.

The automatic rollback after a failed start (``main._roll_back_a_failed_update``,
the steps in ``updater/rollback.py``) stops the start, its sentence on the
start page, in three places:

- before anything is touched, when the system has no earlier version the
  program that puts one back would take (``nothing_to_go_back_to``): the
  projects stay as they are and the next start runs the new version again;
- when the projects could not be put back as they were before the update
  (``projects_not_put_back``): the next start tries again;
- when, with the projects back, the earlier version could not be handed to
  what installs it (``not_started``): the next start tries again.

Each names the version that did not start and the one it goes back to, says
what happens next, and holds no path. ``marker`` is the pending-update
marker's contents (``from_version``, ``to_version``); a version it does not
name is left out of the sentence.
"""

from __future__ import annotations

#: Why a rollback stopped, when the error has no words of its own.
SEE_THE_SERVER_LOG = "Check the server log for the reason."


class RollbackStopped(RuntimeError):
    """An automatic rollback that stopped before the earlier version was put
    back; its text is the sentence the start stops with."""


def _did_not_start(marker: dict) -> str:
    failed = marker.get("to_version")
    return f"v{failed} did not start" if failed else "The update did not start"


def nothing_to_go_back_to(marker: dict) -> str:
    """No earlier version here that a rollback can put back: nothing was
    touched, and the next start runs the new version again."""
    failed = marker.get("to_version")
    earlier = marker.get("from_version")
    again = f"v{failed}" if failed else "it"
    back = (
        f"To go back to v{earlier}, install it again."
        if earlier else "To go back, install the earlier version again."
    )
    return (
        f"{_did_not_start(marker)}, and this system has no earlier version it can go back to. "
        f"Its projects were left as they are, and the next start tries {again} again. {back}"
    )


def _going_back(marker: dict) -> str:
    earlier = marker.get("from_version")
    if marker.get("to_version") and earlier:
        return f"{_did_not_start(marker)}, and going back to v{earlier}"
    return "The update did not start, and going back"


def projects_not_put_back(marker: dict, why: str | None) -> str:
    """The projects could not be put back as they were before the update;
    ``why`` is the reason and the remedy in words, when the error has them."""
    return (
        f"{_going_back(marker)} stopped because the projects could not be put back "
        f"as they were before the update. {why or SEE_THE_SERVER_LOG}"
    )


def not_started(marker: dict) -> str:
    """With the projects back, the earlier version could not be handed to
    what installs it (the Windows installer's task, the helper's instruction)."""
    return f"{_going_back(marker)} could not be started. The next start tries again. {SEE_THE_SERVER_LOG}"
