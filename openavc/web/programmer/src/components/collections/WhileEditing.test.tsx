import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { projectOf } from "../../test/collectionFixtures";
import { CanvasToolbar } from "../ui-builder/CanvasToolbar";
import { OpenEditNote, useAskFirst } from "./WhileEditing";

// What the rest of the Programmer says while a collection is open.

const project = (editing: object | null) => projectOf({ home: ["go"], bar: ["level"] }, {
  added_collections: [{ id: "a1", name: "Bar audio", parts: { page: { bar: "m" } }, waiting: {}, editing }] as ProjectConfig["added_collections"],
});
const OPEN = project({ id: "c1", page: "bar" });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  useCollectionsStore.setState({ open: [] });
  useProjectStore.setState({ project: OPEN });
});

describe("a window that replaces the project or saves a copy", () => {
  it("says that what is open is lost with it, or is in it", () => {
    const { rerender } = render(<OpenEditNote replaced />);
    expect(screen.getByRole("alert")).toHaveTextContent("You are still editing the collection Bar audio, and your changes to it are not saved.");
    rerender(<OpenEditNote />);
    expect(screen.getByRole("alert")).toHaveTextContent("The page you are editing it on is saved in the project too");
  });

  it("says nothing when none is open", () => {
    useProjectStore.setState({ project: project(null) });
    expect(render(<OpenEditNote replaced />).container).toBeEmptyDOMElement();
  });
});

describe("importing a project", () => {
  function Import({ go }: { go: () => void }) {
    const { start, asking } = useAskFirst("Import a project", go);
    return <><button onClick={start}>Import</button>{asking}</>;
  }

  it("asks first while one is open", () => {
    const go = vi.fn();
    render(<Import go={go} />);
    press("Import");
    press("Cancel");
    expect(go).not.toHaveBeenCalled();
    press("Import");
    press("Import a project anyway");
    expect(go).toHaveBeenCalledOnce();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("goes straight on when none is", () => {
    useProjectStore.setState({ project: project(null) });
    const go = vi.fn();
    render(<Import go={go} />);
    press("Import");
    expect(go).toHaveBeenCalledOnce();
  });
});

describe("the page it is on", () => {
  const menuOf = (title: RegExp) => {
    fireEvent.contextMenu(screen.getByTitle(title));
    return ["Save as collection", "Set as home page", "Delete"].filter((name) => screen.queryByRole("button", { name }));
  };

  it("is marked on its tab, and is not offered as the home page or as another collection", () => {
    render(<CanvasToolbar pages={OPEN.ui.pages} selectedPageId="home" />);
    expect(screen.getByTitle("The collection Bar audio, open to be changed")).toBeInTheDocument();
    expect(menuOf(/^bar:/)).toEqual(["Delete"]);
    expect(menuOf(/^home:/)).toEqual(["Save as collection", "Delete"]);
  });
});
