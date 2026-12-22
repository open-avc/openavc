/**
 * Panel Settings > Automatic behavior: everything the panel does on its own,
 * each with its switch, beside a page that shows it. Choosing a row's "Show
 * me", or changing its switch, puts that case on the page, drawn by the panel
 * itself with the settings and the stylesheet as they stand in the dialog. A
 * row that is off opens to what to do in its place (OwnWay).
 */
import { useMemo, useState, type CSSProperties } from "react";
import type { MacroRunningLook, ProjectConfig, UISettings } from "../../api/types";
import {
  BEHAVIORS, isOff, MACRO_LOOKS, projectChoice, starterState, type Behavior, type ShowAs,
} from "../../components/ui-builder/automatic/behaviors";
import { OwnWay, StarterStyle } from "../../components/ui-builder/automatic/OwnWay";
import {
  SAMPLE_HEIGHT, SAMPLE_PAGE_ID, SAMPLE_VMIN, SAMPLE_WIDTH, sampleProject, sampleState,
} from "../../components/ui-builder/automatic/sample";
import { PanelPreviewFrame } from "../../components/ui-builder/PanelPreviewFrame";
import { Toggle } from "../settings/settingsControls";

const NOTE: CSSProperties = { fontSize: 11, color: "var(--text-muted)", marginTop: 2 };
const LIST: CSSProperties = { flex: "1 1 54%", minWidth: 0, overflow: "auto", paddingRight: "var(--space-md)" };
const SAMPLE: CSSProperties = { flex: "1 1 46%", minWidth: 0, display: "flex", flexDirection: "column", gap: "var(--space-sm)" };

/** What to do on the sample page to see a case, where looking is not enough. */
const TRY: Partial<Record<ShowAs, string>> = {
  normal: "Click Show me on a row to see it here.",
  command_refused: "Move Volume or press Projector. It is refused a moment later.",
  error_messages: "Press Projector to see it again.",
  touch_effects: "Touch or point at the controls.",
  offline_cover: "Try to touch a control.",
};

interface TabProps {
  project: ProjectConfig;
  draft: UISettings;
  patch: (p: Partial<UISettings>) => void;
  css: string;
  onCss: (css: string) => void;
}

function Choice({ behavior, draft, patch }: { behavior: Behavior } & Pick<TabProps, "draft" | "patch">) {
  const choice = projectChoice(draft, behavior);
  if (typeof choice === "boolean") {
    return <Toggle label={behavior.label} checked={choice} onChange={(on) => patch({ [behavior.setting]: on })} />;
  }
  return (
    <select
      aria-label={behavior.label}
      value={choice}
      onChange={(e) => patch({ auto_macro_running: e.target.value as MacroRunningLook })}
    >
      {MACRO_LOOKS.map(([look, label]) => <option key={look} value={look}>{label}</option>)}
    </select>
  );
}

function Row({ behavior, shown, onShow, draft, patch, css, onCss }: {
  behavior: Behavior;
  shown: boolean;
  onShow: () => void;
} & Omit<TabProps, "project">) {
  const off = isOff(projectChoice(draft, behavior));
  const leftOver = !off && behavior.css && starterState(css, behavior.css) === "added" ? behavior.css : null;
  const change = (p: Partial<UISettings>) => {
    patch(p);
    onShow();
  };
  return (
    <div style={{ padding: "var(--space-md) 0", borderBottom: "1px solid var(--border-color)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        <span style={{ flex: 1, fontWeight: 600, fontSize: "var(--font-size-sm)" }}>{behavior.label}</span>
        <button
          type="button"
          aria-pressed={shown}
          aria-label={`Show me: ${behavior.label}`}
          onClick={onShow}
          style={{
            padding: "2px 10px", fontSize: 12, cursor: "pointer", borderRadius: "var(--border-radius)",
            border: `1px solid ${shown ? "var(--accent)" : "var(--border-color)"}`,
            background: "transparent", color: shown ? "var(--accent)" : "var(--text-secondary)",
          }}
        >
          Show me
        </button>
        <Choice behavior={behavior} draft={draft} patch={change} />
      </div>
      <div style={NOTE}>{behavior.sees}</div>
      {off && <OwnWay behavior={behavior} css={css} onCss={(next) => { onCss(next); onShow(); }} />}
      {leftOver && (
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", marginTop: 6 }}>
          <StarterStyle starter={leftOver} css={css} onCss={(next) => { onCss(next); onShow(); }} />
        </div>
      )}
    </div>
  );
}

export function AutomaticBehaviorTab({ project, draft, patch, css, onCss }: TabProps) {
  const [showAs, setShowAs] = useState<ShowAs>("normal");
  const sample = useMemo(() => sampleProject(project, draft, css, showAs), [project, draft, css, showAs]);
  const state = useMemo(() => sampleState(showAs), [showAs]);
  const shown = BEHAVIORS.find((behavior) => behavior.showAs === showAs);
  return (
    <div style={{ display: "flex", gap: "var(--space-lg)", height: "100%", minHeight: 0 }}>
      <div style={LIST}>
        <div style={{ ...NOTE, fontSize: 12, marginTop: 0 }}>
          The panel does these on its own. Turn one off to do it your own way. One control can differ: select it, then
          open Style &gt; Automatic behavior.
        </div>
        {BEHAVIORS.map((behavior) => (
          <Row
            key={behavior.setting}
            behavior={behavior}
            shown={behavior.showAs === showAs}
            onShow={() => setShowAs(behavior.showAs)}
            draft={draft}
            patch={patch}
            css={css}
            onCss={onCss}
          />
        ))}
      </div>
      <div style={SAMPLE}>
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", fontSize: "var(--font-size-sm)" }}>
          <span style={{ flex: 1, fontWeight: 600 }}>{shown ? `Sample: ${shown.label}` : "Sample"}</span>
          {shown && (
            <button type="button" onClick={() => setShowAs("normal")} style={{ fontSize: 12, color: "var(--text-secondary)", cursor: "pointer" }}>
              Back to normal
            </button>
          )}
        </div>
        <div style={{ flex: 1, minHeight: 0 }}>
          <PanelPreviewFrame
            project={sample}
            pageId={SAMPLE_PAGE_ID}
            demoState={state}
            showAs={showAs}
            panelWidth={SAMPLE_WIDTH}
            panelHeight={SAMPLE_HEIGHT}
            vmin={SAMPLE_VMIN}
            title="Automatic behavior sample"
          />
        </div>
        <div style={NOTE}>{TRY[showAs]} Nothing here is sent to a device.</div>
      </div>
    </div>
  );
}
