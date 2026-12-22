"""Put why a control did not work in var.failure_message, then clear it.

Bind a label's text to var.failure_message to show it.
"""
from openavc import after, cancel_timer, on_event, state

SHOW_FOR = 8  # seconds
clearing = None


def clear():
    state.set("var.failure_message", "")


@on_event("ui.failed.*")
async def show(event):
    global clearing
    if clearing:
        cancel_timer(clearing)
    state.set("var.failure_message", event.get("message", ""))
    clearing = after(SHOW_FOR, clear)
