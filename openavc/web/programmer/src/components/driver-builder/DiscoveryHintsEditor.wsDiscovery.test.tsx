import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A driver names the WS-Discovery types its device answers for: the type's
// local name and its namespace, with optional filters on the device's scopes.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import type { DriverDefinition } from "../../api/types";

const ACME_NS = "http://example.com/acme/discovery";

function draft(discovery: unknown): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    discovery,
  } as unknown as DriverDefinition;
}

describe("The WS-Discovery type", () => {
  it("starts as the camera type, which the author can change", () => {
    const onUpdate = vi.fn();
    render(<DiscoveryHintsEditor draft={draft(undefined)} onUpdate={onUpdate} />);
    fireEvent.click(screen.getByText("Add WS-Discovery type"));
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      ws_discovery: [
        {
          type: "NetworkVideoTransmitter",
          namespace: "http://www.onvif.org/ver10/network/wsdl",
        },
      ],
    });
  });

  it("is shown when written on its own, and an edit writes a list", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({ ws_discovery: { type: "AcmeTransmitter", namespace: ACME_NS } })}
        onUpdate={onUpdate}
      />,
    );
    expect(screen.getByDisplayValue("AcmeTransmitter")).toBeTruthy();
    expect(screen.getByDisplayValue(ACME_NS)).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("Hardware filter (exact, e.g. P3265-V)"), {
      target: { value: "W-100" },
    });
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      ws_discovery: [{ type: "AcmeTransmitter", namespace: ACME_NS, hardware: "W-100" }],
    });
  });

  it("drops an emptied filter and keeps the rest", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({
          ws_discovery: [
            { type: "AcmeTransmitter", namespace: ACME_NS, name: "Lobby", cross_vendor: true },
          ],
        })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.change(screen.getByDisplayValue("Lobby"), { target: { value: "" } });
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      ws_discovery: [{ type: "AcmeTransmitter", namespace: ACME_NS, cross_vendor: true }],
    });
  });
});
