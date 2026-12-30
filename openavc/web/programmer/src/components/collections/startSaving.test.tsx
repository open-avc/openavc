import { describe, it, expect, beforeEach, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { MacroConfig, UIPage } from "../../api/types";
import { el, page } from "../../test/uiBuilderHarness";
import { projectOf } from "../../test/collectionFixtures";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { MacroExports } from "../macros/MacroExports";
import { BuilderContextMenu } from "../../views/ui-builder/BuilderContextMenu";
import { SaveScriptAsCollection } from "./SaveScriptAsCollection";
import { saveControls, savePage } from "./startSaving";

// Each place a collection is saved from opens the Save window on what is
// picked there, with a name to start from.

const HOME: UIPage = page("home", [el("go", "button", { label: "Go" }), el("mute", "button", { label: "", text: "Mute" } as never)], {});
const NOTHING = { page: "", controls: null, macros: [], scripts: [], also: [] };
const saving = () => useCollectionsStore.getState().saving;
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => { useCollectionsStore.setState({ saving: null }); });

describe("saving from the page", () => {
  it.each([
    [["go"], "Go"],
    [["mute"], "Mute"],
    [["go", "mute"], ""],
  ])("picks the controls %j, named after one alone", (controls, name) => {
    saveControls(HOME, controls);
    expect(saving()).toEqual({ picked: { ...NOTHING, page: "home", controls }, name });
  });

  it("picks all of a page", () => {
    savePage(HOME);
    expect(saving()).toEqual({ picked: { ...NOTHING, page: "home" }, name: "Home" });
  });

  it.each([
    [[], "Save as Collection", ["go"]],
    [["go", "mute"], "Save as Collection (2)", ["go", "mute"]],
  ])("from the right-click menu with %j selected", (selected, row, controls) => {
    useUIBuilderStore.setState({ selectedElementIds: selected, contextMenu: { x: 0, y: 0, elementId: "go", isMaster: false } } as never);
    render(<BuilderContextMenu edits={{} as never} page={HOME} />);
    fireEvent.click(screen.getByText(row));
    expect(saving()!.picked.controls).toEqual(controls);
  });
});

it("saves a macro from the Macros view", () => {
  const macro = { id: "start", name: "Start", steps: [] } as unknown as MacroConfig;
  render(<MacroExports macro={macro} onConvertToScript={vi.fn()} style={{}} />);
  click("Save as Collection");
  expect(saving()).toEqual({ picked: { ...NOTHING, macros: ["start"] }, name: "Start" });
});

describe("saving from the Code view", () => {
  const show = (type: string, unsaved = false) => {
    useProjectStore.setState({ project: projectOf({}, { scripts: [{ id: "room", file: "room.py", description: "" }] } as never) });
    render(<SaveScriptAsCollection open={{ type, id: "room" }} unsaved={unsaved} style={{}} />);
  };

  it("saves the open script", () => {
    show("script");
    click("Save as Collection");
    expect(saving()).toEqual({ picked: { ...NOTHING, scripts: ["room"] }, name: "room" });
  });

  it("waits for a change to it to be saved", () => {
    show("script", true);
    expect(screen.getByRole("button", { name: "Save as Collection" })).toBeDisabled();
    expect(screen.getByTitle("Save the script first")).toBeInTheDocument();
  });

  it("is not offered for a driver open there", () => {
    show("driver");
    expect(screen.queryByRole("button")).toBeNull();
  });
});
