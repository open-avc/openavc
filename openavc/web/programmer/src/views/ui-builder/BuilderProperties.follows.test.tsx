import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { MasterElement, ProjectConfig, UIElement, UIPage } from "../../api/types";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { BuilderProperties } from "./BuilderProperties";

// A theme colour a control has none of its own for shows in its row, as the
// panel draws it, and a colour that follows one of the theme's colours (the
// built-in themes' gauge fill, selected list row and active matrix route
// follow the accent) says so.

const GAUGE = { id: "g1", type: "gauge", label: "Level", style: {}, bindings: {} } as unknown as UIElement;
const LIST = { id: "l1", type: "list", label: "Sources", style: {}, bindings: {} } as unknown as UIElement;

const THEME = {
  projectId: "dark-default",
  themes: [],
  defaults: {
    gauge: { gauge_color: "#e91e63", gauge_bg_color: "#2a2a4a" },
    list: { item_active_bg: "#e91e63" },
  },
  ownDefaults: {},
  defaultsOn: () => ({}),
  follows: { gauge: { gauge_color: "accent" }, list: { item_active_bg: "accent" } },
};

const EDITS = {
  editControl: vi.fn(), rename: vi.fn(), editPage: vi.fn(), reparent: vi.fn(),
  editMaster: vi.fn(), demote: vi.fn(), deleteMaster: vi.fn(),
};

function show(element: UIElement, masters: MasterElement[] = []) {
  const page = { id: "main", name: "Main", elements: [element] } as unknown as UIPage;
  const project = {
    devices: [], macros: [], variables: [], scripts: [],
    ui: { settings: { accent_color: "#e91e63" }, pages: [page], master_elements: masters },
  } as unknown as ProjectConfig;
  useUIBuilderStore.setState({ selectedElementId: element.id, selectedElementIds: [element.id], selectedMasterElementId: null });
  return render(
    <BuilderProperties
      page={page} masters={masters} project={project} theme={THEME}
      onThemeChange={undefined} onPageTheme={vi.fn()} onOpenStylesheet={vi.fn()} onOpenAutomatic={vi.fn()} edits={EDITS}
    />,
  );
}

afterEach(() => {
  useUIBuilderStore.setState({ selectedElementId: null, selectedElementIds: [], selectedMasterElementId: null });
});

describe("a colour the theme draws", () => {
  it("shows a gauge's colours and says its fill follows the accent", () => {
    show(GAUGE);
    expect(screen.getByPlaceholderText("#e91e63")).toBeTruthy();
    expect(screen.getByPlaceholderText("#2a2a4a")).toBeTruthy();
    expect(screen.getAllByText("Follows Accent")).toHaveLength(1);
  });

  it("says a list's selected row follows the accent", () => {
    show(LIST);
    expect(screen.getByText("Follows Accent").getAttribute("title")).toBe("Changes with the theme's Accent color");
  });

  it("says nothing once the control has a colour of its own", () => {
    show({ ...GAUGE, style: { gauge_color: "#00ff00" } } as unknown as UIElement);
    expect(screen.queryByText("Follows Accent")).toBeNull();
  });
});
