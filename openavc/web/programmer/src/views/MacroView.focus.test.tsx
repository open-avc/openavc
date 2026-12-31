import { StrictMode } from "react";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MacroConfig } from "../api/types";

// A link to one macro, from another screen or from this one.

vi.mock("../components/macros/MacroList", () => ({ MacroList: () => null }));
vi.mock("../components/macros/MacroEditor", () => ({ MacroEditor: ({ macro }: { macro: MacroConfig }) => <div>Editing {macro.name}</div> }));
vi.mock("../components/macros/macroLint", () => ({ useMacroLint: () => new Map() }));
vi.mock("../components/macros/triggerRuns", () => ({ useTriggerRuns: () => undefined }));

import { useNavigationStore } from "../store/navigationStore";
import { useProjectStore } from "../store/projectStore";
import { projectOf } from "../test/collectionFixtures";
import { MacroView } from "./MacroView";

const macro = (id: string, name: string): MacroConfig => ({ id, name, steps: [] });
const open = (id: string) => useNavigationStore.getState().navigateTo("macros", { type: "macro", id });

beforeEach(() => {
  useProjectStore.setState({ project: projectOf({ home: [] }, { macros: [macro("start", "Start"), macro("stop", "Stop")] }) });
  useNavigationStore.setState({ pendingFocus: null });
});

describe("a link to a macro", () => {
  it("opens it when the screen is drawn twice, as a first draw can be", () => {
    open("start");
    render(<StrictMode><MacroView /></StrictMode>);
    expect(screen.getByText("Editing Start")).toBeInTheDocument();
    expect(useNavigationStore.getState().pendingFocus).toBeNull();
  });

  it("opens another one while the screen is up, and leaves other links alone", () => {
    render(<MacroView />);
    act(() => open("stop"));
    expect(screen.getByText("Editing Stop")).toBeInTheDocument();
    act(() => useNavigationStore.setState({ pendingFocus: { type: "script", id: "room" } }));
    expect(useNavigationStore.getState().pendingFocus).toEqual({ type: "script", id: "room" });
  });
});
