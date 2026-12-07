"""A message the IDE or the panel posts to a window is a statement, never a returned value.

Safari's engine (WebKit) makes proper tail calls in strict code, and every
module is strict. A callback whose last act is `return w.postMessage(...)`, or
an arrow whose body is that call, has its own frame dropped before the post
runs; when the browser called the callback itself (a promise's `then`, a
timer), nothing of the sender is left on the stack, and WebKit names the
window the message went to as its sender. A receiver that checks who sent it
then refuses it: the UI Builder's Preview drew nothing in WebKit for exactly
this, because the panel takes the Builder's messages only from its parent.

CI's browser tests run in Chromium, which has no such calls, so this reads
the sources instead: every post is written as a statement.
"""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "openavc" / "web"
SOURCES = [
    *(WEB / "panel").rglob("*.js"),
    *(WEB / "programmer" / "src").rglob("*.ts"),
    *(WEB / "programmer" / "src").rglob("*.tsx"),
    *(WEB / "simulator" / "src").rglob("*.ts"),
    *(WEB / "simulator" / "src").rglob("*.tsx"),
]

#: An arrow whose body is the post (`=> w.postMessage(`, `=> (w?.postMessage(`),
#: or a post that is returned.
_RETURNED_POST = re.compile(
    r"(=>|\breturn)\s*\(?\s*[\w$.?\[\]()]*?\??\.postMessage\(",
)


def _sources() -> list[Path]:
    return sorted(
        p for p in SOURCES
        if "node_modules" not in p.parts and not re.search(r"\.test\.tsx?$", p.name)
    )


def test_the_sources_are_found() -> None:
    names = {p.name for p in _sources()}
    assert {"builder_link.js", "Canvas.tsx", "PanelPreviewFrame.tsx"} <= names


def test_no_post_is_a_returned_value() -> None:
    found = []
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        for match in _RETURNED_POST.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"{path.relative_to(WEB)}:{line}: {match.group(0).strip()}")
    assert not found, (
        "write each post as a statement in a block, not as an arrow's body or a "
        "returned value, or WebKit names its receiver as its sender:\n" + "\n".join(found)
    )


def test_the_check_sees_the_shape_it_refuses() -> None:
    caught = [
        "p.then((r) => frame.contentWindow?.postMessage(msg, origin))",
        "p.then((r) =>\n      iframe.contentWindow?.postMessage(",
        "setTimeout(() => (w.postMessage(msg, origin)), 0)",
        "function f() { return parent.postMessage(msg, '*'); }",
    ]
    passed = [
        "p.then((r) => { frame.contentWindow?.postMessage(msg, origin); })",
        "try { window.parent.postMessage(msg, window.location.origin); } catch (_) {}",
        "worker.postMessage(project);",
    ]
    assert all(_RETURNED_POST.search(s) for s in caught)
    assert not any(_RETURNED_POST.search(s) for s in passed)
