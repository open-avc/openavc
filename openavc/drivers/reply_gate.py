"""A YAML reply rule's ``only_when:`` gate: whether the rule may read this
reply now, judged against the state store.

The rules worth knowing before changing anything here:

* **The gate** is one ``{key, operator, value}`` condition, or an ``all:``
  (every one holds) or ``any:`` (one holds) list of them: the shape a driver
  action's ``visible_when`` takes. ``operator`` defaults to ``eq`` and is
  judged by ``eval_operator``, the macro and trigger conditions' own.
* **A key** that is a bare name is this device's own state variable, which
  is what an author writing ``key: examx_mode`` means. One that already
  carries a namespace (``var.``, ``device.<other>.`` and the rest of
  ``VALID_KEY_PREFIXES``) is read as written, after ``$id`` becomes this
  device's id, as in ``visible_when``. Where a driver is written, a bare
  key naming no declared variable is refused (``reply_name_checks``).
* **A malformed gate opens rather than closes**: a condition with no key or
  naming an operator nobody knows (a device's own reply rows reach here
  unchecked), a group whose items are none of them objects. A driver whose condition is
  nonsense reports what it always reported, rather than going silent on the
  one state variable somebody was watching. A group that is empty or not a
  list is not read at all, so the next one (or the gate as a single
  condition) decides; ``all`` is read before ``any``.
* **No gate** opens, and is answered first: it is nearly every rule.

``gate_open`` is the gate's reading of the shape, a leaf judged by the
caller: ``ReplyGate`` is a mixin ``ConfigurableDriver`` inherits, whose
``_rule_applies`` judges each leaf against the state store, and the regex,
JSON and OSC reply rules each ask it. The simulator validator judges a leaf
against the state its simulator starts in (``simulator.reply_reading``), so
the two read a gate's ``all:`` / ``any:`` and its malformed parts as one. A
poll or start-up entry's ``when_state:`` is another gate with a shape of its
own (``query_entries``).
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.core.condition_eval import UnknownOperator, eval_operator
from openavc.core.state_store import VALID_KEY_PREFIXES


def condition_key(key: str, device_id: str) -> str:
    """One condition key, as a state-store key: a bare name is the device's
    own state variable; one that carries a namespace is read as written,
    after ``$id`` becomes the device's id."""
    resolved = key.replace("$id", device_id)
    if resolved.startswith(VALID_KEY_PREFIXES):
        return resolved
    return f"device.{device_id}.{resolved}"


def gate_open(
    condition: dict[str, Any] | None, holds: Callable[[dict[str, Any]], bool]
) -> bool:
    """Whether an ``only_when:`` gate is open, ``holds`` judging each
    ``{key, operator, value}`` leaf: no gate opens, an ``all:`` group (read
    first) holds when every leaf does, an ``any:`` group when one does, a
    group with no object in it opens, and anything else is one leaf."""
    if not condition:
        return True
    for group_key, require_all in (("all", True), ("any", False)):
        group = condition.get(group_key)
        if isinstance(group, list) and group:
            results = [holds(c) for c in group if isinstance(c, dict)]
            if not results:
                return True
            return all(results) if require_all else any(results)
    return holds(condition)


def leaf_holds(cond: dict[str, Any], reading: Callable[[str], Any]) -> bool:
    """One ``{key, operator, value}`` leaf, ``reading`` giving what its key
    holds (the key as written): a leaf with no key, or naming an operator
    nobody knows, holds, and the operator defaults to ``eq``."""
    key = cond.get("key")
    if not isinstance(key, str) or not key:
        return True
    try:
        return eval_operator(str(cond.get("operator") or "eq"), reading(key), cond.get("value"))
    except UnknownOperator:
        return True


class ReplyGate:
    """The ``only_when:`` gate, for ``ConfigurableDriver``."""

    # Supplied by BaseDriver; declared here for the methods.
    device_id: str
    state: Any

    def _condition_key(self, key: str) -> str:
        """One condition key, as a state-store key (``condition_key``)."""
        return condition_key(key, self.device_id)

    def _condition_holds(self, cond: dict[str, Any]) -> bool:
        """One ``{key, operator, value}`` leaf, read from the state store."""
        return leaf_holds(cond, lambda key: self.state.get(self._condition_key(key)))

    def _rule_applies(self, condition: dict[str, Any] | None) -> bool:
        """Whether a response rule's ``only_when:`` gate is open right now."""
        return gate_open(condition, self._condition_holds)
