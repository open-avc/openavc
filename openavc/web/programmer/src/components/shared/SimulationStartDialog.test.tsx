/**
 * @vitest-environment jsdom
 * @vitest-environment-options { "url": "http://localhost:8080/programmer/" }
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// An IR device is simulated exactly when the bridge it sends through is, so
// the dialog ticks and unticks them together and says so on both rows. The
// pairs come from the server (the simulation status's `simulated_with`).

vi.mock("../../store/projectStore", () => ({
  useProjectStore: (selector: (s: unknown) => unknown) => selector({ project: { devices: [
    { id: "rack", name: "Rack Bridge", driver: "acme_bridge", config: {} },
    { id: "tv", name: "TV", driver: "acme_ir", config: {} },
    { id: "box", name: "Cable Box", driver: "acme_ir", config: {} },
    { id: "deck", name: "Deck", driver: "acme_serial", config: {} },
    { id: "screen", name: "Screen", driver: "acme", config: {} },
  ] } }),
}));

import { SimulationStartDialog } from "./SimulationStartDialog";

const fetchMock = vi.fn();
const PAIRS = { tv: "rack", box: "rack" };

function answering(status: number, body: unknown) {
  fetchMock.mockImplementation(() => Promise.resolve(new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" },
  })));
}

beforeEach(() => {
  fetchMock.mockReset();
  answering(200, { active: false, starting: false, ui_url: null, devices: {}, simulated_with: PAIRS, process_alive: false });
  window.fetch = fetchMock as typeof window.fetch;
});

async function openDialog() {
  const onStart = vi.fn();
  render(<SimulationStartDialog onClose={() => {}} onStart={onStart} />);
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  return onStart;
}

function box(name: RegExp) {
  return screen.getByRole("checkbox", { name });
}

describe("SimulationStartDialog", () => {
  it("names the bridge on each IR device and the IR devices on the bridge", async () => {
    await openDialog();
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/simulation\/status$/);
    expect(await screen.findAllByText("Sends through Rack Bridge; simulated with it")).toHaveLength(2);
    expect(screen.getByText("Simulated with its IR devices: TV, Cable Box")).toBeInTheDocument();
    expect(box(/^Deck/)).toBeChecked();
  });

  it("unticks the bridge and every IR device on it with any one of them", async () => {
    const onStart = await openDialog();
    await screen.findAllByText("Sends through Rack Bridge; simulated with it");
    await userEvent.click(box(/^TV/));
    expect(box(/^Rack Bridge/)).not.toBeChecked();
    expect(box(/^Cable Box/)).not.toBeChecked();
    expect(box(/^Deck/)).toBeChecked();
    expect(screen.getByText("2 of 5 selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start Simulation" }));
    expect(onStart).toHaveBeenCalledWith(["deck", "screen"]);
  });

  it("ticks the bridge's IR devices with it, the hidden ones included", async () => {
    const onStart = await openDialog();
    await screen.findAllByText("Sends through Rack Bridge; simulated with it");
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Find devices" }), "rack");
    expect(screen.queryByRole("checkbox", { name: /^TV/ })).not.toBeInTheDocument();
    await userEvent.click(box(/^Rack Bridge/));
    expect(screen.getByText("3 of 5 selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start Simulation" }));
    expect(onStart).toHaveBeenCalledWith(["rack", "tv", "box"]);
  });

  it("leaves a serial device on the bridge's pass-through to be chosen on its own", async () => {
    const onStart = await openDialog();
    await screen.findAllByText("Sends through Rack Bridge; simulated with it");
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    await userEvent.click(box(/^Deck/));
    await userEvent.click(screen.getByRole("button", { name: "Start Simulation" }));
    expect(onStart).toHaveBeenCalledWith(["deck"]);
  });

  it("ticks each device on its own when the server does not answer", async () => {
    answering(500, { detail: "down" });
    const onStart = await openDialog();
    await userEvent.click(box(/^TV/));
    expect(box(/^Rack Bridge/)).toBeChecked();
    expect(screen.queryByText(/^Sends through/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start Simulation" }));
    expect(onStart).toHaveBeenCalledWith(["rack", "box", "deck", "screen"]);
  });
});
