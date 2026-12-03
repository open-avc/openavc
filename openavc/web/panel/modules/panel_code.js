/**
 * Which panel code the server serves, and whether this page still runs it.
 *
 * A panel stays open for months and its socket comes back by itself after a
 * restart, so the page would go on running the code it loaded before an
 * update, against the project the updated server sends it: a kind of control
 * the update added is a blank space until somebody opens the panel again.
 *
 * The server names its panel code in every ui.definition (`panel_code`, a
 * stamp of the files it serves under /panel: core/panel_code.py). The first
 * name a page hears is its own, since it was loaded from that server a moment
 * before. A later one that differs says the server now serves other code,
 * and the page loads itself again (panel.js `_takeDefinition`), which fetches
 * it: every file under /panel is revalidated on a load.
 *
 * A page loaded again starts with no name, so it loads once for each change
 * and never in a loop. A server that names nothing (one from before this)
 * changes nothing.
 */

export class PanelCode {
    constructor() {
        this._own = null;
    }

    /** Take the name a ui.definition carries. True when it is not the one
     *  this page runs. */
    isAnother(name) {
        if (typeof name !== 'string' || !name) return false;
        if (this._own === null) {
            this._own = name;
            return false;
        }
        return name !== this._own;
    }
}
