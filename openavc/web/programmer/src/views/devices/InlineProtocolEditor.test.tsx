import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { OwnProtocolRows } from "../../api/types";

/**
 * The Commands & Responses editor edits the rows the server reads, so Save
 * keeps what the form does not show, and marks in place each row the server
 * says the device cannot use.
 */

const mocks = vi.hoisted(() => ({
  state: { project: { devices: [] as Array<Record<string, unknown>> } },
  readOwnProtocol: vi.fn(),
  updateDevice: vi.fn(),
  syncDeviceConfig: vi.fn(async () => {}),
}));

vi.mock("../../store/projectStore", () => ({
  useProjectStore: (selector: (s: unknown) => unknown) => selector(mocks.state),
  syncDeviceConfig: mocks.syncDeviceConfig,
}));

vi.mock("../../api/restClient", () => ({
  readOwnProtocol: mocks.readOwnProtocol,
  updateDevice: mocks.updateDevice,
  sendRaw: vi.fn(),
}));

import { InlineProtocolEditor } from "./InlineProtocolEditor";

const CONFIG = {
  delimiter: "\r",
  commands: {
    set_input: { label: "Set Input", send: "IN {n}", params: { n: { type: "integer", min: 1, max: 4 } } },
  },
  responses: [{ match: "^PWR=(\\w+)$", mappings: [{ group: 1, state: "power" }] }],
};

const ROWS: OwnProtocolRows = {
  commands: [{
    key: "set_input", written: CONFIG.commands.set_input, form: "command",
    fields: { label: "Set Input", send: "IN {n}" },
    kept: { params: { n: { type: "integer", min: 1, max: 4 } } }, problems: [],
  }],
  responses: [{ key: 0, written: CONFIG.responses[0], form: null, fields: {}, kept: CONFIG.responses[0], problems: [] }],
  state_variables: [],
  ir_codes: [],
  problems: [],
};

function renderEditor() {
  render(
    <InlineProtocolEditor
      deviceId="gen1"
      driverInfo={{ transport: "tcp" }}
      connected={false}
      onSaved={vi.fn()}
    />,
  );
}

describe("the Commands & Responses editor", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.state.project = { devices: [{ id: "gen1", config: CONFIG }] };
    mocks.readOwnProtocol.mockResolvedValue(ROWS);
  });

  it("holds its add buttons until the device's rows have been read, so none is saved in their place", async () => {
    let release: (rows: OwnProtocolRows) => void = () => {};
    mocks.readOwnProtocol.mockReturnValueOnce(new Promise<OwnProtocolRows>((resolve) => { release = resolve; }));
    renderEditor();

    expect(screen.getByRole("button", { name: /Add command/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Add response/ })).toBeDisabled();
    release(ROWS);
    expect(await screen.findByDisplayValue("Set Input")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Add command/ })).toBeEnabled();
  });

  it("keeps a command's params and a reply in the driver format when a label is changed", async () => {
    mocks.updateDevice.mockResolvedValue({ status: "updated" });
    renderEditor();
    await waitFor(() => expect(mocks.readOwnProtocol).toHaveBeenCalledWith("gen1", CONFIG));
    expect(await screen.findByTestId("own-protocol-kept-row")).toBeTruthy();

    fireEvent.change(await screen.findByDisplayValue("Set Input"), { target: { value: "Choose Input" } });
    fireEvent.click(screen.getByTestId("inline-protocol-save"));

    await waitFor(() => expect(mocks.updateDevice).toHaveBeenCalledTimes(1));
    expect(mocks.updateDevice).toHaveBeenCalledWith("gen1", {
      config: {
        delimiter: "\r",
        commands: {
          set_input: {
            label: "Choose Input", send: "IN {n}", params: { n: { type: "integer", min: 1, max: 4 } },
          },
        },
        responses: CONFIG.responses,
      },
    });
  });

  it("marks the row the server refuses, with the server's sentence", async () => {
    const refusal = "Device 'Gen' cannot use this row of its own protocol: Response 2 sets no variable. "
      + "Correct or remove it, then save again.";
    mocks.updateDevice.mockRejectedValue(new Error(refusal));
    renderEditor();
    await screen.findByTestId("own-protocol-kept-row");

    fireEvent.click(screen.getByRole("button", { name: /Add response/ }));
    fireEvent.change(screen.getByPlaceholderText("PWR ON"), { target: { value: "PWR OFF" } });
    mocks.readOwnProtocol.mockResolvedValueOnce({
      ...ROWS,
      responses: [
        ROWS.responses[0],
        { key: 1, written: {}, form: "contains", fields: {}, kept: {}, problems: ["Response 2 sets no variable."] },
      ],
    });
    fireEvent.click(screen.getByTestId("inline-protocol-save"));

    expect(await screen.findByText("Response 2 sets no variable.")).toBeTruthy();
    expect(screen.getByText(refusal, { exact: false })).toBeTruthy();
  });

  it("shows the rows the server says the device cannot use when it opens", async () => {
    mocks.readOwnProtocol.mockResolvedValue({
      ...ROWS,
      commands: [{ ...ROWS.commands[0], problems: ["Command 'set_input': something is wrong."] }],
    });
    renderEditor();
    const marks = await screen.findByTestId("own-protocol-row-problems");
    expect(marks.textContent).toContain("Command 'set_input': something is wrong.");
  });
});

describe("before the project has loaded here", () => {
  it("reads the device's saved settings rather than none", async () => {
    vi.clearAllMocks();
    mocks.state.project = { devices: [] };
    mocks.readOwnProtocol.mockResolvedValue(ROWS);
    renderEditor();
    await waitFor(() => expect(mocks.readOwnProtocol).toHaveBeenCalledWith("gen1", undefined));
    expect(await screen.findByDisplayValue("Set Input")).toBeTruthy();
  });
});
