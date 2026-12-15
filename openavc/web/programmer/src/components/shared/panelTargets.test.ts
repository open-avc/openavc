import { describe, expect, it } from "vitest";
import {
  OWN_SCREEN,
  approvedNames,
  choosing,
  panelChoice,
  reachSummary,
  sameName,
  targetOf,
  unknownNames,
} from "./panelTargets";

describe("which panels a page move takes", () => {
  it("is every panel when nothing, a blank or an unknown word is stored", () => {
    expect(targetOf({})).toBe("all");
    expect(targetOf({ panels: "" })).toBe("all");
    expect(targetOf({ panels: "a word from a later release" })).toBe("all");
    expect(targetOf({ panels: "pressed" })).toBe("pressed");
  });

  it("stores nothing for every panel and keeps the names for panels by name", () => {
    expect(choosing({ panels: "named", panel_names: ["Lobby"] }, "all")).toEqual({ panels: undefined, panel_names: undefined });
    expect(choosing({ panel_names: ["Lobby"] }, "named")).toEqual({ panels: "named", panel_names: ["Lobby"] });
    expect(choosing({ panels: "named", panel_names: ["Lobby"] }, "pressed")).toEqual({ panels: "pressed", panel_names: undefined });
  });

  it("carries only what the choice uses when the rest of an action changes", () => {
    expect(panelChoice({ panels: "all" })).toEqual({});
    expect(panelChoice({ panels: "pressed", panel_names: ["Lobby"] })).toEqual({ panels: "pressed" });
    expect(panelChoice({ panels: "named", panel_names: ["Lobby"] })).toEqual({ panels: "named", panel_names: ["Lobby"] });
  });
});

describe("a panel's name", () => {
  it("matches whatever its case or the spaces around it, as the server matches it", () => {
    expect(sameName("  stage ", "Stage")).toBe(true);
    expect(sameName("Stage Left", "Stage")).toBe(false);
  });

  it("is offered once however many panels were approved under it", () => {
    expect(approvedNames([{ name: "Lobby" }, { name: "lobby " }, { name: "Stage" }, { name: " " }])).toEqual(["Lobby", "Stage"]);
  });

  it("is one no approved panel has, the system's own screen aside", () => {
    expect(unknownNames(["Lobby", "Nobody", OWN_SCREEN], ["lobby"])).toEqual(["Nobody"]);
  });

  it("reads in a summary, nothing for every panel", () => {
    expect(reachSummary({})).toBe("");
    expect(reachSummary({ panels: "pressed" })).toBe("the panel that was pressed");
    expect(reachSummary({ panels: "named", panel_names: ["Lobby", OWN_SCREEN] })).toBe("Lobby, This system's own screen");
    expect(reachSummary({ panels: "named" })).toBe("no panel chosen");
  });
});
