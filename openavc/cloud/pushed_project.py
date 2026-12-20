"""
OpenAVC Cloud: THE reading of a project the cloud pushes, and the words for
one that was not applied.

A config push and a restored whole backup bring a project from the cloud. Each
is read as Save reads a whole project (``core/sent_project``), repaired as an
import is (``read_push``), and one that cannot be read is refused in the push's
own words (``PushRefused``): never the value, which may be a login, and never a
migration step's text, which can quote one. A push that fails once the running
system was handed it is answered by ``not_applied_answer``, in the words every
door that changes the project uses (``api/error_messages.describe_change_failure``).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from openavc.core.project_update import MigrationNotes
from openavc.utils.logger import get_logger

log = get_logger("openavc.cloud.command_handler")

#: Why a push was not applied when it failed before the project was handed
#: to the running system, for a cause ``describe_change_failure`` does not
#: word (a backup that could not be saved it does). The cause is in the
#: local log.
NOT_REACHED = "the system could not prepare the change. The Programmer's Log has the details."

#: Why a push built on a read of the project (``expected_revision``) was not
#: applied: a save landed on this system after the read.
CHANGED_SINCE_READ = (
    "this system's project changed after the cloud read it, and this push would have "
    "replaced that change. Push again to merge into the project as it is now."
)

#: Why a push the format chain could not read was not applied. The cause,
#: which can quote a value from the project, is in the local log.
UNREADABLE = "this system could not read the pushed project. The Programmer's Log has the details."

#: Why a push with no openavc_version was not applied.
NO_VERSION = (
    "the project has no openavc_version, so this system cannot tell which format it "
    "was saved in. Push the whole project as a system exports it, openavc_version included."
)


class PushRefused(Exception):
    """A push refused before the running system was given it; its text is
    the answer."""


def not_applied_answer(exc: Exception) -> str:
    """What the cloud is told about a push that was not applied, in the words
    every door that changes the project uses (``describe_change_failure``):
    never the exception's own text or a path on this system, which the cloud
    keeps."""
    from openavc.api.error_messages import describe_change_failure, not_applied

    failure = describe_change_failure(exc)
    if failure is None:
        log.error(f"Config push not applied: {type(exc).__name__}: {exc}")
        return not_applied(NOT_REACHED)
    if failure.code == "not_applied":
        return failure.sentence
    if failure.code == "conflict":
        return not_applied(CHANGED_SINCE_READ)
    return f"Not applied: {failure.sentence}"


def _schema_problems(exc: ValidationError) -> str:
    """A pushed project that is not valid, as each field and its message:
    never the value, which may be a login."""
    from openavc.api.errors import validation_error_lines

    return "; ".join(validation_error_lines(exc.errors(include_url=False, include_input=False)))


def read_push(project_json: dict[str, Any]) -> tuple[Any, MigrationNotes]:
    """The pushed project as Save reads a whole project
    (``core/sent_project.py``), repaired as an import is, and what its
    migration changed; a refusal in the push's own words."""
    from openavc.api.error_messages import not_applied
    from openavc.core import sent_project

    try:
        return sent_project.read_sent_project(project_json, repair=True)
    except sent_project.ProjectVersionMissingError as missing:
        raise PushRefused(not_applied(NO_VERSION)) from missing
    except ValidationError as invalid:
        raise PushRefused(f"Invalid project schema: {_schema_problems(invalid)}") from invalid
    except (ValueError, TypeError) as unreadable:
        # A migration step's own text, which can quote a value.
        log.warning(f"Config push refused: {type(unreadable).__name__}: {unreadable}")
        raise PushRefused(not_applied(UNREADABLE)) from unreadable
