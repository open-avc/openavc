/**
 * A plugin's own page: the file a `page` view names, from the plugin's
 * folder, in a sandboxed frame that fills the view, and the messages the IDE
 * and the page exchange.
 *
 * The messages are the ones a panel sends a plugin's panel element
 * (web/panel/modules/frames.js), so a page is written as an element is:
 *
 *   to the page    openavc:init   the theme, the plugin's own state, and a
 *                                 token for the plugin's own routes when the
 *                                 view declares `ext_auth`
 *                  openavc:theme  the theme again, whenever the IDE's changes
 *                  openavc:state  one of the plugin's own state keys changed
 *                  openavc:token  the next token, before the last one ends
 *   from the page  openavc:unsaved       whether it holds unsaved changes;
 *                                        while it does, the IDE asks before
 *                                        leaving the view or closing the tab
 *                  openavc:navigate      open another of the IDE's views
 *                  openavc:request-init  send openavc:init again
 *                  openavc:error         a failure to show the person
 *
 * A message is taken only from this frame's own window. Keys pressed in the
 * frame never reach the IDE, so the page owns its shortcuts and its undo.
 */
import { useLayoutEffect, useRef } from "react";
import { BASE } from "../../api/base";
import * as api from "../../api/restClient";
import type { PluginExtension } from "../../api/restClient";
import { useConnectionStore } from "../../store/connectionStore";
import { isView, useNavigationStore } from "../../store/navigationStore";
import { showError } from "../../store/toastStore";
import {
  ideTheme,
  ownState,
  pageAllow,
  pageSandbox,
  pageSource,
  refreshDelay,
  stateChanges,
} from "./pluginPageHelpers";

type PageMessage = { type?: unknown; [field: string]: unknown };

/** One open page: what it has been told, and what stops it. */
class PageBridge {
  private told: Record<string, unknown> | null = null;
  private toldTheme = "";
  private refresh: ReturnType<typeof setTimeout> | undefined;
  private stops: Array<() => void> = [];
  private stopped = false;

  constructor(
    private readonly ext: PluginExtension,
    private readonly frame: HTMLIFrameElement,
  ) {
    const onMessage = (event: MessageEvent) => this.onMessage(event);
    const opened = () => void this.open();
    window.addEventListener("message", onMessage);
    frame.addEventListener("load", opened);
    const theme = new MutationObserver(() => this.tellTheme());
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    this.stops.push(
      () => window.removeEventListener("message", onMessage),
      () => frame.removeEventListener("load", opened),
      () => theme.disconnect(),
      useConnectionStore.subscribe((now, before) => {
        if (now.liveState !== before.liveState) this.tellState();
      }),
    );
  }

  /** Stop listening, forget the token's timer, and take back what the page
   *  said about unsaved changes: it is gone. */
  stop(): void {
    this.stopped = true;
    clearTimeout(this.refresh);
    for (const stop of this.stops.splice(0)) stop();
    useNavigationStore.getState().setUnsaved(null);
  }

  private post(message: Record<string, unknown>): void {
    // A sandboxed frame has an opaque origin, so there is none to name: what
    // keeps this safe is that a message is read only from this frame's window.
    this.frame.contentWindow?.postMessage(message, "*");
  }

  /** The opening message: the theme, the plugin's own state and, for a view
   *  that declares `ext_auth`, a token for the plugin's own routes. Sent when
   *  the frame loads, and again when the page asks. */
  async open(): Promise<void> {
    const token = this.ext.ext_auth ? await this.fetchToken() : undefined;
    if (this.stopped) return;
    const { theme, scheme } = ideTheme();
    this.toldTheme = JSON.stringify(theme);
    this.told = ownState(useConnectionStore.getState().liveState, this.ext);
    this.post({
      type: "openavc:init",
      plugin_id: this.ext.plugin_id,
      view_id: this.ext.id,
      theme,
      scheme,
      state: this.told,
      ext_token: token,
    });
  }

  /** A token for the plugin's own routes, and a timer for the next one. An
   *  open system needs none and answers with an empty one. */
  private async fetchToken(): Promise<string | undefined> {
    try {
      const answer = await api.getPluginExtToken(this.ext.plugin_id);
      if (!answer.token) return undefined;
      clearTimeout(this.refresh);
      if (!this.stopped) {
        this.refresh = setTimeout(() => void this.retoken(), refreshDelay(answer.expires_at, Date.now()));
      }
      return answer.token;
    } catch {
      return undefined;
    }
  }

  private async retoken(): Promise<void> {
    const token = await this.fetchToken();
    if (token && !this.stopped) this.post({ type: "openavc:token", ext_token: token });
  }

  private tellTheme(): void {
    if (this.told === null) return;
    const { theme, scheme } = ideTheme();
    const told = JSON.stringify(theme);
    if (told === this.toldTheme) return;
    this.toldTheme = told;
    this.post({ type: "openavc:theme", theme, scheme });
  }

  private tellState(): void {
    if (this.told === null) return;
    const now = ownState(useConnectionStore.getState().liveState, this.ext);
    for (const [key, value] of stateChanges(this.told, now)) {
      this.post({ type: "openavc:state", key, value });
    }
    this.told = now;
  }

  /** What the page may say, each with what the IDE does about it. */
  private readonly heard = new Map<string, (message: PageMessage) => void>([
    ["openavc:unsaved", (message) => {
      useNavigationStore.getState().setUnsaved(message.unsaved === true ? this.ext.label : null);
    }],
    ["openavc:navigate", (message) => {
      if (isView(message.view)) useNavigationStore.getState().navigateTo(message.view);
    }],
    ["openavc:request-init", () => void this.open()],
    ["openavc:error", (message) => {
      showError(`${this.ext.label}: ${String(message.message || "error").slice(0, 200)}`);
    }],
  ]);

  private onMessage(event: MessageEvent): void {
    if (event.source !== this.frame.contentWindow) return;
    const message = event.data as PageMessage | null;
    // Only a type this table holds is answered: anything else the page
    // sends finds no handler here.
    const said = typeof message?.type === "string" ? this.heard.get(message.type) : undefined;
    if (typeof said === "function") said(message as PageMessage);
  }
}

export function PluginPageFrame({ ext }: { ext: PluginExtension }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const src = pageSource(ext, BASE);
  // The view as it was served: the plugin list is loaded again now and then,
  // and an entry that says the same thing is the same page, left open.
  const served = JSON.stringify(ext);

  // Before the browser can deliver the frame's load, so the opening message
  // is never missed.
  useLayoutEffect(() => {
    if (!frame.current) return;
    const bridge = new PageBridge(JSON.parse(served) as PluginExtension, frame.current);
    return () => bridge.stop();
  }, [served]);

  if (!src) {
    return (
      <div style={{ padding: "var(--space-lg)", color: "var(--text-muted)", fontSize: "var(--font-size-sm)" }}>
        {ext.plugin_name} did not name a page for this view.
      </div>
    );
  }
  return (
    <iframe
      key={served}
      ref={frame}
      title={ext.label}
      src={src}
      sandbox={pageSandbox(ext)}
      allow={pageAllow(ext)}
      style={{ flex: 1, width: "100%", minHeight: 0, border: "none", display: "block" }}
    />
  );
}
