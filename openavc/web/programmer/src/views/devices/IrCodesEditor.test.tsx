import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// Shared, hoisted mock state. `state.project` is mutated by tests to simulate a
// project that hydrates AFTER the editor mounts (the re-sync case).
const mocks = vi.hoisted(() => ({
  state: {
    project: {
      devices: [] as Array<Record<string, unknown>>,
      connections: {} as Record<string, unknown>,
    },
  },
  updateDevice: vi.fn(async (_id: string, _patch: unknown) => ({})),
  syncDeviceConfig: vi.fn(async () => {}),
  irEmit: vi.fn(async () => ({})),
  irImport: vi.fn(async () => ({ pronto: "0000 1111" })),
  // What the server says of a code, by name (drivers/own_protocol_rows.py).
  problems: {} as Record<string, string[]>,
}));

/** A stand-in for the server's reading of a device's own IR codes: the
 *  editor's fields of each code, its other keys kept, a repeat read as the
 *  rule reads one (tests/test_ir_code_rule.py holds the real one). */
function serverRows(config: Record<string, unknown> | undefined) {
  const codes = (config?.ir_codes ?? {}) as Record<string, Record<string, unknown>>;
  return {
    commands: [], responses: [], state_variables: [], problems: [],
    ir_codes: Object.entries(codes).map(([key, code]) => {
      const { label, pronto, repeat, ...kept } = code;
      const read = Math.min(50, Math.max(1, Math.floor(Number(repeat ?? 1)) || 1));
      return {
        key, written: code, form: "ir_code", kept,
        fields: { label: label ?? key, pronto: pronto ?? "", repeat: read },
        problems: mocks.problems[key] ?? [],
      };
    }),
  };
}

vi.mock("../../store/projectStore", () => ({
  useProjectStore: (selector: (s: unknown) => unknown) => selector(mocks.state),
  syncDeviceConfig: mocks.syncDeviceConfig,
}));

vi.mock("../../api/restClient", () => ({
  updateDevice: mocks.updateDevice,
  irEmit: mocks.irEmit,
  irImport: mocks.irImport,
  readOwnProtocol: async (_id: string, config?: Record<string, unknown>) => serverRows(config),
}));

vi.mock("../../api/irLearn", () => ({
  IrLearnSession: class {
    start() {}
    stop() {}
    close() {}
  },
}));

vi.mock("./IrDbSearch", () => ({ IrDbSearch: () => null }));

import { IrCodesEditor } from "./IrCodesEditor";

const DEVICE_ID = "ir1";
const VALID_PRONTO = "0000 006D 0000 0022";

function deviceWith(codes: Record<string, unknown> | undefined) {
  return {
    id: DEVICE_ID,
    name: "Living Room TV",
    config: codes ? { ir_codes: codes } : {},
  };
}

function setProject(devices: Array<Record<string, unknown>>) {
  mocks.state.project = { devices, connections: {} };
}

function renderEditor() {
  return render(
    <IrCodesEditor deviceId={DEVICE_ID} connected={false} onSaved={vi.fn()} />,
  );
}

beforeEach(() => {
  mocks.updateDevice.mockClear();
  mocks.syncDeviceConfig.mockClear();
  mocks.problems = {};
  setProject([deviceWith(undefined)]);
});

function savedCodes(): Record<string, Record<string, unknown>> {
  const [, patch] = mocks.updateDevice.mock.calls[0] as [
    string,
    { config: { ir_codes: Record<string, Record<string, unknown>> } },
  ];
  return patch.config.ir_codes;
}

describe("IrCodesEditor — silent-drop on save", () => {
  it("blocks the save and flags a named row that has no captured code", async () => {
    const user = userEvent.setup();
    renderEditor();

    await user.click(screen.getByRole("button", { name: /add code/i }));
    await user.type(screen.getByPlaceholderText("Power On"), "Volume Up");
    await user.click(screen.getByRole("button", { name: /^save$/i }));

    // The row would be dropped by buildIrCodes — the save must be refused, not
    // silently persisted-minus-the-row while the header claims "Saved".
    expect(mocks.updateDevice).not.toHaveBeenCalled();
    expect(screen.getByText(/needs a captured signal/i)).toBeInTheDocument();
    expect(screen.getByText(/needs a code before saving/i)).toBeInTheDocument();
    expect(screen.queryByText(/^\s*Saved\s*$/)).not.toBeInTheDocument();
  });

  it("saves once the row gets a real code, sending it in the payload", async () => {
    const user = userEvent.setup();
    renderEditor();

    await user.click(screen.getByRole("button", { name: /add code/i }));
    await user.type(screen.getByPlaceholderText("Power On"), "Volume Up");

    // Blocked first…
    await user.click(screen.getByRole("button", { name: /^save$/i }));
    expect(mocks.updateDevice).not.toHaveBeenCalled();

    // …paste a Pronto code into the row, then save succeeds with the code.
    await user.click(screen.getByRole("button", { name: /paste pronto/i }));
    await user.type(
      screen.getByPlaceholderText(/Paste Pronto hex/i),
      VALID_PRONTO,
    );
    await user.click(screen.getByRole("button", { name: /^apply$/i }));
    await user.click(screen.getByRole("button", { name: /^save$/i }));

    expect(mocks.updateDevice).toHaveBeenCalledTimes(1);
    const [id, patch] = mocks.updateDevice.mock.calls[0] as [
      string,
      { config: { ir_codes: Record<string, { pronto: string }> } },
    ];
    expect(id).toBe(DEVICE_ID);
    const codes = patch.config.ir_codes;
    expect(Object.keys(codes)).toHaveLength(1);
    expect(Object.values(codes)[0].pronto).toBe(VALID_PRONTO);
  });
});

describe("IrCodesEditor — pre-hydration re-sync", () => {
  it("adopts saved codes that arrive after the editor mounted empty", async () => {
    // Mount before the project has this device (empty devices list).
    setProject([]);
    const { rerender } = renderEditor();
    expect(screen.getByText(/no codes yet/i)).toBeInTheDocument();

    // Project hydrates: the device (with a saved code) appears in the store.
    setProject([deviceWith({ power: { label: "Power", pronto: VALID_PRONTO, repeat: 1 } })]);
    rerender(
      <IrCodesEditor deviceId={DEVICE_ID} connected={false} onSaved={vi.fn()} />,
    );

    // The editor must re-sync instead of staying stuck on the empty snapshot.
    expect(await screen.findByDisplayValue("Power")).toBeInTheDocument();
  });

  it("does not clobber in-progress edits when the project hydrates late", async () => {
    const user = userEvent.setup();
    setProject([]);
    const { rerender } = renderEditor();

    // The operator starts a row before hydration lands.
    await user.click(screen.getByRole("button", { name: /add code/i }));
    await user.type(screen.getByPlaceholderText("Power On"), "My Row");

    // Now the project hydrates with a different, saved code.
    setProject([deviceWith({ power: { label: "Power", pronto: VALID_PRONTO, repeat: 1 } })]);
    rerender(
      <IrCodesEditor deviceId={DEVICE_ID} connected={false} onSaved={vi.fn()} />,
    );

    // The dirty edit survives; the late hydration is NOT force-loaded over it.
    expect(screen.getByDisplayValue("My Row")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("Power")).not.toBeInTheDocument();
  });
});

describe("IrCodesEditor — the codes the server reads", () => {
  it("saves a code under its own name when its label is edited, keeping what the form does not show", async () => {
    const user = userEvent.setup();
    setProject([deviceWith({
      PowerOn: { pronto: VALID_PRONTO, note: "front panel" },
      vol_up: { label: "Volume Up", pronto: VALID_PRONTO, repeat: 2.5 },
    })]);
    renderEditor();

    const name = await screen.findByDisplayValue("PowerOn");
    await user.clear(name);
    await user.type(name, "Power On");
    await user.click(screen.getByRole("button", { name: /^save$/i }));

    expect(savedCodes()).toEqual({
      PowerOn: { note: "front panel", label: "Power On", pronto: VALID_PRONTO, repeat: 1 },
      // Not touched: saved exactly as the device held it.
      vol_up: { label: "Volume Up", pronto: VALID_PRONTO, repeat: 2.5 },
    });
  });

  it("shows what the server says of a code under it", async () => {
    mocks.problems = {
      vol_up: ["IR code 'vol_up' has a repeat of 2.5, but a repeat is a whole number from 1 to 50, so it is read as 2."],
    };
    setProject([deviceWith({ vol_up: { label: "Volume Up", pronto: VALID_PRONTO, repeat: 2.5 } })]);
    renderEditor();

    expect(await screen.findByText(/so it is read as 2\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Repeat")).toHaveValue(2);
  });

  it("marks a repeat outside the rule and blocks the save", async () => {
    const user = userEvent.setup();
    setProject([deviceWith({ power: { label: "Power", pronto: VALID_PRONTO, repeat: 1 } })]);
    renderEditor();

    const repeat = await screen.findByLabelText("Repeat");
    await user.clear(repeat);
    await user.type(repeat, "80");
    await user.click(screen.getByRole("button", { name: /^save$/i }));

    expect(mocks.updateDevice).not.toHaveBeenCalled();
    expect(screen.getByText("A repeat is a whole number from 1 to 50.")).toBeInTheDocument();
    expect(screen.getByText(/Correct the marked code\./)).toBeInTheDocument();

    await user.clear(repeat);
    await user.type(repeat, "3");
    await user.click(screen.getByRole("button", { name: /^save$/i }));
    expect(savedCodes()).toEqual({ power: { label: "Power", pronto: VALID_PRONTO, repeat: 3 } });
  });
});
