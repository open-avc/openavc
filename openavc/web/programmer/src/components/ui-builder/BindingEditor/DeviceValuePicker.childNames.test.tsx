/**
 * The Value picker names a device's sub-units as the Devices view and a
 * command's picker do: the name typed in the project, else the name the
 * device reports, read live, else the type and the id. It named them by the
 * typed name or the id only, so a channel the device calls "Program level"
 * was listed as "Channel 2".
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  ChildEntitiesListResponse,
  ChildEntityEntry,
  ProjectConfig,
  UIElement,
} from "../../../api/types";
import { useConnectionStore } from "../../../store/connectionStore";

vi.mock("../../../api/restClient", () => ({
  getDevice: vi.fn(async () => ({ id: "amp", driver_info: { state_variables: {} }, state: {} })),
  listChildEntities: vi.fn(async () => children()),
}));

import { DeviceValuePicker } from "./DeviceValuePicker";

function channel(localId: number, label = ""): ChildEntityEntry {
  const padded = String(localId).padStart(2, "0");
  return {
    local_id: localId,
    local_id_padded: padded,
    label,
    display_name: label,
    config: {},
    registered: true,
    state: {},
  };
}

function children(): ChildEntitiesListResponse {
  return {
    device_id: "amp",
    child_entity_types: {
      channel: {
        label: "Channel",
        label_plural: "Channels",
        label_field: "name",
        state_variables: {
          name: { type: "string", label: "Name" },
          gain: { type: "number", label: "Gain" },
        },
      },
    } as unknown as ChildEntitiesListResponse["child_entity_types"],
    children: { channel: [channel(1, "Lectern"), channel(2), channel(3)] },
  };
}

const project = {
  devices: [{ id: "amp", name: "Amp", driver: "acme_widget" }],
} as unknown as ProjectConfig;
const fader = { id: "f1", type: "fader" } as unknown as UIElement;

function pickerBoundTo(key: string) {
  render(
    <DeviceValuePicker
      keyValue={key}
      project={project}
      element={fader}
      onKeyChange={() => {}}
      onElementPatch={() => {}}
    />,
  );
}

afterEach(() => {
  useConnectionStore.setState({ liveState: {} });
});

describe("the Value picker's names for a device's sub-units", () => {
  it("names a sub-unit by the name its device reports", async () => {
    useConnectionStore.setState({ liveState: { "device.amp.channel.02.name": "Program level" } });
    pickerBoundTo("device.amp.channel.02.gain");
    expect(await screen.findByText("Program level · Gain")).toBeTruthy();
  });

  it("follows a name the device reports while the picker is open", async () => {
    useConnectionStore.setState({ liveState: { "device.amp.channel.02.name": "Program level" } });
    pickerBoundTo("device.amp.channel.02.gain");
    await screen.findByText("Program level · Gain");
    act(() => {
      useConnectionStore.setState({ liveState: { "device.amp.channel.02.name": "Wireless 1" } });
    });
    await waitFor(() => expect(screen.getByText("Wireless 1 · Gain")).toBeTruthy());
  });

  it("puts the name typed in the project before the device's", async () => {
    useConnectionStore.setState({ liveState: { "device.amp.channel.01.name": "Program level" } });
    pickerBoundTo("device.amp.channel.01.gain");
    expect(await screen.findByText("Lectern · Gain")).toBeTruthy();
  });

  it("names a sub-unit nothing names by its type and id", async () => {
    pickerBoundTo("device.amp.channel.03.gain");
    expect(await screen.findByText("Channel 3 · Gain")).toBeTruthy();
  });
});
