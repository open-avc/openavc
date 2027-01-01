/**
 * What the picture of a collection shows: its first page, or the loose
 * controls cut out of the screen they were on, drawn in the page's own theme
 * when it has one, and as this project's draws them when not.
 *
 * Only how it looks goes to the frame that draws it: nothing that acts, and
 * none of this project's devices. It looks as it does in use, as far as the
 * server says what it would be showing (core/collection_in_use.py): a control
 * goes with what it shows when that is among it, and a label that is only some
 * other reading keeps its sentence, with "--" for the number. Nothing is fetched to draw it,
 * since a file from anyone can name any address: the images are the ones it
 * carries (web/panel/modules/base_path.js), and a web page is an empty box.
 */
import type { CollectionDrawing, ScreenBox } from "../../api/collectionsClient";
import type { ThemeDefinition } from "../../api/systemClient";
import type { ProjectConfig, UIElement, UIPage } from "../../api/types";
import { canvasBox, type ScreenSize } from "../ui-builder/canvasScreen";
import { withRowName } from "../ui-builder/liveName";
import { presetForOrientation } from "../ui-builder/uiBuilderHelpers";

export interface Picture {
  project: ProjectConfig;
  pageId: string;
  images: Record<string, string>;
  /** The theme its page brings, by the id the page has for it here. */
  themes: Record<string, ThemeDefinition>;
  /** What is shown, as if it was reported. */
  demoState: Record<string, unknown>;
  /** The size the frame draws at. */
  screen: ScreenSize;
  /** The part of it to show, in percent. */
  box: ScreenBox;
}

const WHOLE: ScreenBox = { x: 0, y: 0, w: 100, h: 100 };
/** Room left round loose controls, in percent, so a shadow or a glow is not cut. */
const MARGIN = 1;
/** Where an image's file ending is not the name of its type. */
const IMAGE_TYPES: Record<string, string> = { svg: "svg+xml", jpg: "jpeg", ico: "x-icon" };

/** The picture, or null for a collection with nothing to see in it. */
export function pictureOf(
  { pages, images, themes, state }: CollectionDrawing,
  spans: Partial<Record<string, ScreenBox>>,
  source: ProjectConfig,
  chosen: ScreenSize | undefined,
): Picture | null {
  if (!pages[0]) return null;
  const { page, brought } = withItsTheme(pages[0], themes);
  const orientation = drawnOrientation(page);
  const screen = presetForOrientation(chosen, orientation);
  const loose = spans[orientation];
  return {
    project: onlyLooks(page, source, state),
    pageId: page.id,
    images: addresses(images),
    themes: brought,
    demoState: state,
    screen: loose ? screen : canvasBox(page, false, screen),
    box: loose ? withMargin(loose) : WHOLE,
  };
}

/** The page with the theme it brings under an id nothing in this project has,
 *  where another theme may have the one it was saved with. */
function withItsTheme(page: UIPage, themes: Record<string, ThemeDefinition> | undefined) {
  const own = page.theme_id ? themes?.[page.theme_id] : undefined;
  if (!own) return { page, brought: {} };
  const id = `collection:${own.id}`;
  return { page: { ...page, theme_id: id }, brought: { [id]: { ...own, id } } };
}

function drawnOrientation(page: UIPage): string {
  const layouts = page.layouts ?? [];
  const found = layouts.find((l) => l.orientation === "landscape") ?? layouts.find((l) => l.primary) ?? layouts[0];
  return found?.orientation ?? "landscape";
}

function withMargin({ x, y, w, h }: ScreenBox): ScreenBox {
  const left = Math.max(0, x - MARGIN);
  const top = Math.max(0, y - MARGIN);
  return { x: left, y: top, w: Math.min(100, x + w + MARGIN) - left, h: Math.min(100, y + h + MARGIN) - top };
}

function addresses(images: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(images).map(([name, data]) => {
    const ending = name.split(".").pop()!.toLowerCase();
    return [name, `data:image/${IMAGE_TYPES[ending] ?? ending};base64,${data}`];
  }));
}

function onlyLooks(page: UIPage, source: ProjectConfig, state: Record<string, unknown>): ProjectConfig {
  const still = { ...page, elements: page.elements.map((element) => ({ ...element, ...asShown(element, state), url: undefined })) };
  return {
    openavc_version: source.openavc_version,
    settings: source.settings,
    project: { ...source.project, id: "collection", name: "Collection", description: "" },
    ui: { pages: [still], settings: { ...source.ui.settings, idle_page: page.id } },
    devices: [], device_groups: [], connections: {}, driver_dependencies: [], plugin_dependencies: [], plugins: {},
    variables: [], monitors: [], macros: [], scripts: [],
    isc: { enabled: false, shared_state: [], auth_key: "", peers: [], allowed_remote_commands: [] },
  };
}

interface Reading {
  key?: string;
  /** Every key of this form, `*` standing for any one part of it. */
  key_pattern?: string;
  format?: string;
  condition?: unknown;
  text_false?: string;
}

type Shown = Partial<Record<string, Reading>>;

/** What a control shows of `state`, and what it says when that is nothing. */
function asShown(element: UIElement, state: Record<string, unknown>) {
  // It says what is written on it: whose name it will be is chosen on adding it.
  const { label: _liveName, ...shown } = (element.bindings as { show?: Shown } | undefined)?.show ?? {};
  const known = Object.entries(shown).filter(([, reading]) => reading && isIn(state, reading));
  const show = Object.fromEntries(known) as Shown;
  return {
    text: show.value ? element.text : words(element), bindings: known.length > 0 ? { show } : {},
    options: element.options?.map((row) => withRowName(row, "")), items: element.items?.map((row) => withRowName(row, "")),
  };
}

function isIn(state: Record<string, unknown>, { key, key_pattern: pattern }: Reading): boolean {
  if (key) return key in state;
  const [before, after] = (pattern ?? "").split("*");
  return after !== undefined && Object.keys(state).some((one) => one.startsWith(before) && one.endsWith(after));
}

/** What a control says with nothing reported, as the panel words a label then
 *  (web/panel/modules/label.js). Its own text stands for a label that has some. */
function words({ type, text, bindings }: UIElement): string | undefined {
  if (text || type !== "label") return text;
  const reading = (bindings as { show?: { value?: Reading } } | undefined)?.show?.value;
  return reading && unreported(reading);
}

const unreported = ({ condition, text_false, format }: Reading) =>
  condition ? text_false : (format || "{value}").split("{value}").join("--");

/** How large a picture is drawn: as wide as there is room for, never over
 *  `height`, and never larger than on the screen. */
export function pictureScale({ screen, box }: Picture, width: number, height: number): number {
  return Math.min(1, width / ((box.w / 100) * screen.width), height / ((box.h / 100) * screen.height));
}
