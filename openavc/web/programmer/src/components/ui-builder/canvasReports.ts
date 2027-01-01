/**
 * What the panel in the canvas's frame tells the Builder, by message type:
 * the words typed on the canvas, the text it could not open and why, the size
 * each control's text was drawn at, and a custom control that failed.
 */
import { showError, showInfo } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";

/** Words typed on the canvas: the control, the authored path they belong at, the words. */
export type CommitText = (elementId: string, path: (string | number)[], value: string) => void;

interface PanelReport {
  type?: string;
  elementId?: string;
  message?: string;
  reason?: string;
  path?: (string | number)[];
  value?: string;
  fontSizeRem?: Record<string, number>;
  editableText?: string[];
  textRefusals?: Record<string, string>;
}

const isTable = (value: unknown) => !!value && typeof value === "object";

/**
 * What the panel drew each control's text at, after every render, and which
 * words can be typed over. The Style panel shows the size as the Font Size
 * placeholder; nothing on this side knows the panel's default any other way.
 */
function takeTextDefaults({ fontSizeRem, editableText, textRefusals }: PanelReport): void {
  const builder = useUIBuilderStore.getState();
  if (fontSizeRem && isTable(fontSizeRem)) builder.setTextDefaultsRem(fontSizeRem);
  if (!Array.isArray(editableText)) return;
  builder.setEditableTextIds(new Set(editableText), textRefusals && isTable(textRefusals) ? textRefusals : {});
}

function takeTypedText({ elementId, path, value }: PanelReport, commitText: CommitText): void {
  if (!elementId || !Array.isArray(path)) return;
  if (typeof value === "string") commitText(elementId, path, value);
}

const REPORTS = new Map<string | undefined, (report: PanelReport, commitText: CommitText) => void>([
  ["openavc:editor-text-defaults", takeTextDefaults],
  ["openavc:editor-text-commit", takeTypedText],
  // Not an error: the author double-clicked something whose words are not
  // theirs to own here, and the sentence says where they are.
  ["openavc:editor-text-refused", ({ reason }) => { if (reason) showInfo(reason); }],
  // A custom control runs in its own sandboxed frame, so a script error in it
  // is invisible out here and invisible on a wall panel. The panel shows what
  // it can in the element's box and forwards it; this is the half that puts it
  // in front of the person who wrote it.
  ["openavc:element-error", ({ elementId, message }) => showError(`${elementId || "Custom control"}: ${message || "failed"}`)],
]);

/** Act on one message from the panel; the words typed on it go to `commitText`. One it does not know is left alone. */
export function takeCanvasReport(data: unknown, commitText: CommitText): void {
  const report = (data ?? {}) as PanelReport;
  REPORTS.get(report.type)?.(report, commitText);
}
