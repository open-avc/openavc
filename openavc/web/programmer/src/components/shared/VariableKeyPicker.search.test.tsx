/**
 * @vitest-environment jsdom
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, fireEvent } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";

// The state key picker's search takes words the way an integrator describes a
// value ("projector connect"): each word anywhere in the row, in any order.
// A key that nothing reports yet (a sub-unit's, before the device connects)
// can still be picked as typed, by choosing to.

vi.mock("../../api/restClient", () => ({
  getDevice: vi.fn(async () => ({ driver_info: { state_variables: {} } })),
  listChildEntities: vi.fn(async () => null),
}));

import { VariableKeyPicker } from "./VariableKeyPicker";
import { useProjectStore } from "../../store/projectStore";
import { useConnectionStore } from "../../store/connectionStore";

const PROJECT = {
  openavc_version: "0.19.0",
  project: { id: "p", name: "P" },
  devices: [{ id: "projector_1", name: "Projector", driver: "acme_widget", config: {} }],
  variables: [{ id: "room_active", type: "boolean", label: "Room Active" }],
  ui: { pages: [] },
} as unknown as ProjectConfig;

beforeEach(() => {
  useProjectStore.setState({ project: PROJECT });
  useConnectionStore.setState({
    liveState: {
      "device.projector_1.connected": true,
      "device.projector_1.power": "on",
      "system.uptime": 12,
    },
  });
});

async function openAndSearch(text: string, props: Partial<Parameters<typeof VariableKeyPicker>[0]> = {}) {
  const onChange = vi.fn();
  render(<VariableKeyPicker value="" onChange={onChange} {...props} />);
  await act(async () => {
    fireEvent.click(screen.getByRole("button"));
  });
  fireEvent.change(screen.getByPlaceholderText("Search state keys..."), { target: { value: text } });
  return onChange;
}

describe("the state key picker's search", () => {
  it("finds a value by words in different parts of the row", async () => {
    await openAndSearch("projector connect");
    expect(screen.getByText("device.projector_1.connected")).toBeInTheDocument();
    expect(screen.queryByText("device.projector_1.power")).toBeNull();
    expect(screen.queryByText(/No keys matching/)).toBeNull();
  });

  it("takes the words in any order", async () => {
    await openAndSearch("connect   projector");
    expect(screen.getByText("device.projector_1.connected")).toBeInTheDocument();
  });

  it("finds nothing when one word is in no row", async () => {
    await openAndSearch("projector volume");
    expect(screen.getByText(/No keys matching/)).toBeInTheDocument();
  });

  it("still finds a key typed in part", async () => {
    await openAndSearch("projector_1.conn");
    expect(screen.getByText("device.projector_1.connected")).toBeInTheDocument();
  });
});

describe("a key nothing reports yet", () => {
  it("can be picked as typed", async () => {
    const onChange = await openAndSearch("device.projector_1.input.03.level");
    expect(screen.getByText(/No keys matching/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Use this key as typed"));
    expect(onChange).toHaveBeenCalledWith("device.projector_1.input.03.level");
  });

  it("is offered beside rows that only contain it", async () => {
    await openAndSearch("device.projector_1.conn");
    expect(screen.getByText("device.projector_1.connected")).toBeInTheDocument();
    expect(screen.getByText("Use this key as typed")).toBeInTheDocument();
  });

  it("is not offered for a key the list already has", async () => {
    await openAndSearch("device.projector_1.power");
    expect(screen.queryByText("Use this key as typed")).toBeNull();
  });

  it("is not offered for words that are not a key", async () => {
    await openAndSearch("projector volume");
    expect(screen.queryByText("Use this key as typed")).toBeNull();
  });

  it("is not offered for a key with no known first part", async () => {
    await openAndSearch("projector_1.input");
    expect(screen.queryByText("Use this key as typed")).toBeNull();
  });

  it("is not offered in a picker that leaves device values out, which chooses a key to write", async () => {
    await openAndSearch("device.projector_1.input.03.level", { showDeviceState: false });
    expect(screen.queryByText("Use this key as typed")).toBeNull();
  });

  it("is not offered where keys under its first part are refused", async () => {
    await openAndSearch("system.ghost", { refusedPrefixes: ["system."] });
    expect(screen.queryByText("Use this key as typed")).toBeNull();
  });
});
