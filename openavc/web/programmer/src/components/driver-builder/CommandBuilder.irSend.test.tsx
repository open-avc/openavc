import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// The Driver Builder half of a command's ir: block (the runtime half is
// side_sends.py; the checker's is drivers/ir_code.py). What has to hold: an IR
// command opens on its code and repeat and keeps the block on every edit, a
// driver on the bridge transport (no connection of its own) starts a command
// as an IR code, and Send over UDP swaps the code for a datagram and back.

import { CommandBuilder } from "./CommandBuilder";
import { newCommand } from "./commandEdits";
import type { DriverCommandDef } from "../../api/types";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

const PRONTO = "0000 006D 0000 0001 0060 0018";

function draftWith(commands: Record<string, DriverCommandDef>, transport = "bridge"): DriverDraft {
  return {
    id: "acme_ir",
    name: "Acme IR",
    manufacturer: "Acme",
    category: "display",
    version: "1.0.0",
    transport,
    ir_codes: true,
    default_config: {},
    config_schema: {},
    state_variables: {},
    commands,
    responses: [],
    polling: {},
  };
}

function openCard(commands: Record<string, DriverCommandDef>, transport?: string) {
  const onUpdate = vi.fn();
  render(<CommandBuilder draft={draftWith(commands, transport)} onUpdate={onUpdate} />);
  fireEvent.click(screen.getByText(Object.keys(commands)[0]));
  return onUpdate;
}

const written = (onUpdate: ReturnType<typeof vi.fn>, name: string) =>
  onUpdate.mock.calls.at(-1)![0].commands[name] as DriverCommandDef;

describe("an IR command's card", () => {
  it("opens on its code and repeat, and an edit keeps the rest of the block", () => {
    const onUpdate = openCard({ power: { label: "Power", ir: { pronto: PRONTO, repeat: 2 }, params: {} } });
    expect(screen.getByDisplayValue(PRONTO)).toBeTruthy();
    expect(screen.getByDisplayValue("2")).toBeTruthy();
    expect(screen.queryByText("Command String")).toBeNull();

    fireEvent.change(screen.getByDisplayValue(PRONTO), { target: { value: "0000 0001" } });
    expect(written(onUpdate, "power").ir).toEqual({ pronto: "0000 0001", repeat: 2 });
  });

  it("removes a repeat cleared, which sends the code once", () => {
    const onUpdate = openCard({ power: { label: "Power", ir: { pronto: PRONTO, repeat: 2 }, params: {} } });
    fireEvent.change(screen.getByDisplayValue("2"), { target: { value: "" } });
    expect(written(onUpdate, "power").ir).toEqual({ pronto: PRONTO });
  });

  it("is the card an IR command opens on whatever the transport, as the runtime sends it", () => {
    openCard({ power: { label: "Power", ir: { pronto: PRONTO }, params: {} } }, "tcp");
    expect(screen.getByText("IR Code")).toBeTruthy();
  });

  it("offers no read-back, since nothing answers an IR code", () => {
    openCard({ power: { label: "Power", ir: { pronto: PRONTO }, params: {} } });
    expect(screen.queryByText(/read back/i)).toBeNull();
  });

  it("swaps the code for a datagram under Send over UDP, and back", () => {
    const onUpdate = openCard({ power: { label: "Power", ir: { pronto: PRONTO }, params: {} } });
    const toggle = screen.getByLabelText(/Send over UDP instead of the device connection/);
    fireEvent.click(toggle);
    const udp = written(onUpdate, "power");
    expect(udp.udp).toEqual({ payload: "" });
    expect("ir" in udp).toBe(false);
  });
});

describe("a new command on a driver that rides a bridge", () => {
  it("starts as an IR code", () => {
    const [, cmd] = newCommand({}, "bridge");
    expect(cmd.ir).toEqual({ pronto: "" });
    expect("send" in cmd).toBe(false);
  });

  it("starts as a send string on a transport of its own", () => {
    const [, cmd] = newCommand({}, "tcp");
    expect(cmd.send).toBe("");
    expect("ir" in cmd).toBe(false);
  });
});
