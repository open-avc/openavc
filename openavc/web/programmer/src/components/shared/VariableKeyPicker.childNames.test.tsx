/**
 * @vitest-environment jsdom
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, fireEvent } from "@testing-library/react";
import type { ChildEntitiesListResponse, ProjectConfig } from "../../api/types";

// The state key picker (triggers, conditions, macro steps, bindings) names a
// device's sub-unit as the Devices view and the UI Builder's Value picker do:
// the project's name, else the name the device reports, read live, else the
// type and the id. Searching for that name finds the sub-unit's values.

const { getDevice, listChildEntities } = vi.hoisted(() => ({
  getDevice: vi.fn(),
  listChildEntities: vi.fn(),
}));

vi.mock("../../api/restClient", () => ({ getDevice, listChildEntities }));

import { VariableKeyPicker } from "./VariableKeyPicker";
import { useProjectStore } from "../../store/projectStore";
import { useConnectionStore } from "../../store/connectionStore";

/** A device whose blocks are named by their `name` value, with one block
 *  that has no project label: the device reports "E15 Trigger". */
function children(deviceId: string, projectLabel = ""): ChildEntitiesListResponse {
  return {
    device_id: deviceId,
    child_entity_types: {
      block: {
        label: "Block",
        id_format: { kind: "string" },
        label_field: "name",
        state_variables: { name: { type: "string", label: "Name" }, on_1: { type: "boolean", label: "On 1" } },
      },
    } as unknown as ChildEntitiesListResponse["child_entity_types"],
    children: {
      block: [
        {
          local_id: "e15t_trig",
          local_id_padded: "e15t_trig",
          label: projectLabel,
          display_name: projectLabel || "E15 Trigger",
          config: {},
          registered: true,
          state: { name: "E15 Trigger" },
        },
      ],
    },
  };
}

function project(deviceId: string): ProjectConfig {
  return {
    openavc_version: "0.19.0",
    project: { id: "p", name: "P" },
    devices: [{ id: deviceId, name: "Room Audio", driver: "acme_widget", config: {} }],
    variables: [],
    ui: { pages: [] },
  } as unknown as ProjectConfig;
}

function setUp(deviceId: string, projectLabel = "") {
  getDevice.mockResolvedValue({ driver_info: { state_variables: {} } });
  listChildEntities.mockResolvedValue(children(deviceId, projectLabel));
  useProjectStore.setState({ project: project(deviceId) });
  useConnectionStore.setState({
    liveState: {
      [`device.${deviceId}.block.e15t_trig.name`]: "E15 Trigger",
      [`device.${deviceId}.block.e15t_trig.on_1`]: false,
    },
  });
}

async function openPicker() {
  render(<VariableKeyPicker value="" onChange={() => {}} />);
  await act(async () => {
    fireEvent.click(screen.getByRole("button"));
  });
}

beforeEach(() => {
  getDevice.mockReset();
  listChildEntities.mockReset();
});

describe("the state key picker's names for a device's sub-units", () => {
  it("names a sub-unit by the name the device reports, as the Devices view does", async () => {
    setUp("audio1");
    await openPicker();
    expect(await screen.findByText("E15 Trigger · On 1")).toBeInTheDocument();
    expect(screen.queryByText("Block e15t_trig · On 1")).toBeNull();
  });

  it("finds the sub-unit's values by that name", async () => {
    setUp("audio2");
    await openPicker();
    await screen.findByText("E15 Trigger · On 1");
    fireEvent.change(screen.getByPlaceholderText("Search state keys..."), { target: { value: "E15 Trigger" } });
    expect(screen.getByText("E15 Trigger · On 1")).toBeInTheDocument();
  });

  it("follows a name the device reports after the list was fetched", async () => {
    setUp("audio3");
    await openPicker();
    await screen.findByText("E15 Trigger · On 1");
    act(() => useConnectionStore.getState().applyStateUpdate({ "device.audio3.block.e15t_trig.name": "Lectern" }));
    expect(await screen.findByText("Lectern · On 1")).toBeInTheDocument();
  });

  it("names it by the project's name for it first", async () => {
    setUp("audio4", "Talking");
    await openPicker();
    expect(await screen.findByText("Talking · On 1")).toBeInTheDocument();
  });
});
