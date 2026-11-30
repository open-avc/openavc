import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// The Discovery tab reads the driver contract's discovery tables (types.gen.ts,
// from drivers/spec.py, the tables the server's discovery reader reads): the
// block's keys, the probe waits, the keys only TLS reads, and the second
// question it starts. tests/test_discovery_contract_tables.py holds the
// reader to the same tables.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import {
  DISCOVERY_BLOCK_KEYS,
  FOLLOW_UP_STEP_TEMPLATE,
  TCP_PROBE_TIMEOUT_MS,
  UDP_PROBE_TIMEOUT_MS,
  TLS_ONLY_PROBE_KEYS,
  type DriverDefinition,
} from "../../api/types";

function draft(discovery: unknown): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    discovery,
  } as unknown as DriverDefinition;
}

function written(onUpdate: ReturnType<typeof vi.fn>) {
  return onUpdate.mock.calls.at(-1)?.[0].discovery;
}

function editMdns() {
  fireEvent.change(screen.getByDisplayValue("_acme._tcp.local."), {
    target: { value: "_acme-ctl._tcp.local." },
  });
}

describe("The Discovery tab's keys", () => {
  it("keeps a key it does not show when another is edited", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({ mdns: "_acme._tcp.local.", a_newer_key: { on: true } })}
        onUpdate={onUpdate}
      />,
    );
    editMdns();
    expect(written(onUpdate)).toEqual({
      mdns: ["_acme-ctl._tcp.local."],
      a_newer_key: { on: true },
    });
  });

  it("writes the block in the contract's order", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({
          snmp_pen: 4242,
          port_open: [4352],
          tcp_probe: { port: 5000 },
          mdns: "_acme._tcp.local.",
          requires: "0.32.0",
        })}
        onUpdate={onUpdate}
      />,
    );
    editMdns();
    const keys = Object.keys(written(onUpdate));
    expect(keys).toEqual(DISCOVERY_BLOCK_KEYS.filter((k) => keys.includes(k)));
    expect(keys).toHaveLength(5);
  });
});

describe("A TCP probe on the Discovery tab", () => {
  it("drops every key only TLS reads when TLS is turned off", () => {
    const onUpdate = vi.fn();
    const probe: Record<string, unknown> = { port: 5000, tls: true };
    for (const key of TLS_ONLY_PROBE_KEYS) probe[key] = "CN=ACME-";
    render(
      <DiscoveryHintsEditor
        draft={draft({ tcp_probe: probe })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.click(screen.getByLabelText("wrap the connection in TLS"));
    expect(written(onUpdate)).toEqual({ tcp_probe: { port: 5000 } });
  });

  it("starts a second question from the contract's template", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({ tcp_probe: { port: 5000 } })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.click(
      screen.getByLabelText("ask something else on the same connection"),
    );
    expect(written(onUpdate).tcp_probe.then).toEqual(FOLLOW_UP_STEP_TEMPLATE);
  });

  it("shows the contract's wait for a probe that writes none", () => {
    render(
      <DiscoveryHintsEditor
        draft={draft({
          tcp_probe: { port: 5000 },
          udp_probe: { port: 6000, send_ascii: "ID?", expect: "ACME" },
        })}
        onUpdate={vi.fn()}
      />,
    );
    const [tcp, udp] = screen.getAllByLabelText("Probe timeout (ms)");
    expect(tcp.getAttribute("placeholder")).toBe(String(TCP_PROBE_TIMEOUT_MS));
    expect(udp.getAttribute("placeholder")).toBe(String(UDP_PROBE_TIMEOUT_MS));
  });
});
