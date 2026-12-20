import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// The IR codes an IR code-set driver ships (default_config.ir_codes), written
// in the Driver Builder: added, labeled, given a code and a repeat, renamed
// and removed, each code keeping the keys the list does not show, and the
// rest of default_config left alone.

import { IrCodeSetSection, ShippedIrCodesEditor } from "./ShippedIrCodesEditor";
import type { DriverDefinition } from "../../api/types";

function draft(codes?: NonNullable<DriverDefinition["default_config"]>["ir_codes"]): DriverDefinition {
  return {
    id: "acme_tv_ir",
    name: "Acme TV (IR)",
    manufacturer: "Acme",
    category: "displays",
    version: "1.0.0",
    transport: "bridge",
    ir_codes: true,
    state_variables: {},
    default_config: codes ? { poll_interval: 0, ir_codes: codes } : { poll_interval: 0 },
  };
}

function open(d: DriverDefinition) {
  const onUpdate = vi.fn();
  render(<ShippedIrCodesEditor draft={d} onUpdate={onUpdate} />);
  return onUpdate;
}

function written(onUpdate: ReturnType<typeof vi.fn>) {
  return onUpdate.mock.calls.at(-1)?.[0].default_config;
}

const POWER = "0000 006D 0000 0022 0156 00AB";

describe("the IR codes a driver ships, in the Driver Builder", () => {
  it("adds a code beside the other defaults", () => {
    const onUpdate = open(draft());
    fireEvent.click(screen.getByRole("button", { name: /Add IR Code/ }));
    expect(written(onUpdate)).toEqual({ poll_interval: 0, ir_codes: { code_1: { pronto: "" } } });
  });

  it("writes a code's label, Pronto hex and repeat", () => {
    let onUpdate = open(draft({ power_on: { pronto: "" } }));
    fireEvent.change(screen.getByPlaceholderText(/Label/), { target: { value: "Power On" } });
    expect(written(onUpdate).ir_codes.power_on).toEqual({ pronto: "", label: "Power On" });

    document.body.innerHTML = "";
    onUpdate = open(draft({ power_on: { label: "Power On", pronto: "" } }));
    fireEvent.change(screen.getByPlaceholderText(/0000 006D/), { target: { value: POWER } });
    expect(written(onUpdate).ir_codes.power_on).toEqual({ label: "Power On", pronto: POWER });

    document.body.innerHTML = "";
    onUpdate = open(draft({ power_on: { label: "Power On", pronto: POWER, repeat: 3 } }));
    fireEvent.change(screen.getByDisplayValue("3"), { target: { value: "" } });
    expect(written(onUpdate).ir_codes.power_on).toEqual({ label: "Power On", pronto: POWER });
  });

  it("renames a code in its place, refusing a name another code has", () => {
    const onUpdate = open(draft({ power_on: { pronto: POWER }, power_off: { pronto: POWER } }));
    const box = screen.getByDisplayValue("power_on");
    fireEvent.change(box, { target: { value: "power_off" } });
    fireEvent.blur(box);
    expect(onUpdate).not.toHaveBeenCalled();

    fireEvent.change(box, { target: { value: "Power Toggle" } });
    fireEvent.blur(box);
    expect(Object.keys(written(onUpdate).ir_codes)).toEqual(["powertoggle", "power_off"]);
  });

  it("removes the code-set key with its last code", () => {
    const onUpdate = open(draft({ power_on: { pronto: POWER } }));
    fireEvent.click(screen.getByTitle("Remove code"));
    expect(written(onUpdate)).toEqual({ poll_interval: 0 });
  });
});

describe("the General tab's IR code-set row", () => {
  it("shows the IR Codes list once the driver is an IR code-set device", () => {
    const onUpdate = vi.fn();
    const plain = { ...draft(), ir_codes: undefined };
    const { rerender } = render(<IrCodeSetSection draft={plain} onUpdate={onUpdate} />);
    expect(screen.queryByRole("button", { name: /Add IR Code/ })).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "IR code-set device" }));
    expect(onUpdate.mock.calls.at(-1)?.[0]).toEqual({ ir_codes: true });
    rerender(<IrCodeSetSection draft={draft()} onUpdate={onUpdate} />);
    expect(screen.getByRole("button", { name: /Add IR Code/ })).toBeTruthy();
  });

  it("keeps showing codes the driver ships with the box unticked", () => {
    render(<IrCodeSetSection draft={{ ...draft({ power_on: { pronto: POWER } }), ir_codes: undefined }} onUpdate={vi.fn()} />);
    expect(screen.getByDisplayValue("power_on")).toBeTruthy();
  });
});
