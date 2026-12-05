import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

// Adding a network deck by address: the plugin adds no deck at a port past
// 65535, and its settings check refuses a save that adds one, so the dialog
// never writes one. An empty or 0 port means the deck's default, 5343.

import { NetworkDeckDialog } from "./NetworkDeckDialog";

// What the plugin's test route answers, or a failed request when null.
let testAnswer: Record<string, unknown> | null = { success: true };

beforeEach(() => {
  testAnswer = { success: true };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.endsWith("/network/test")) {
        if (testAnswer === null) throw new Error("offline");
        const answer = testAnswer;
        return { json: async () => answer };
      }
      return { json: async () => ({ browse_available: false, found: [] }) };
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function openDialog() {
  const onConfigChange = vi.fn();
  render(
    <NetworkDeckDialog
      pluginId="streamdeck"
      config={{ network_decks: [] }}
      onConfigChange={onConfigChange}
      onClose={() => {}}
    />,
  );
  fireEvent.change(screen.getByPlaceholderText("192.168.1.40"), { target: { value: "192.0.2.20" } });
  const port = screen.getByTitle("Port (5343 unless changed on the device)");
  const add = screen.getByRole("button", { name: "Add deck" });
  const test = screen.getByRole("button", { name: "Test" });
  return { port, add, test, onConfigChange };
}

describe("NetworkDeckDialog port", () => {
  it("adds a deck at a port up to 65535", () => {
    const { port, add, onConfigChange } = openDialog();
    fireEvent.change(port, { target: { value: "65535" } });
    expect(add).not.toBeDisabled();
    fireEvent.click(add);
    expect(onConfigChange).toHaveBeenCalledWith({
      network_decks: [{ host: "192.0.2.20", port: 65535 }],
    });
  });

  it("adds a deck at the default port for an empty or 0 port", () => {
    for (const value of ["", "0"]) {
      const { port, add, onConfigChange } = openDialog();
      fireEvent.change(port, { target: { value } });
      fireEvent.click(add);
      expect(onConfigChange).toHaveBeenCalledWith({
        network_decks: [{ host: "192.0.2.20", port: 5343 }],
      });
      cleanup();
    }
  });

  it("adds and tests nothing at a port past 65535, and says why", () => {
    const { port, add, test, onConfigChange } = openDialog();
    fireEvent.change(port, { target: { value: "70000" } });
    expect(add).toBeDisabled();
    expect(test).toBeDisabled();
    fireEvent.click(add);
    expect(onConfigChange).not.toHaveBeenCalled();
    expect(screen.getByText("Enter a port from 1 to 65535.")).toBeInTheDocument();
  });
});

describe("NetworkDeckDialog test button", () => {
  it("says the deck is reachable", async () => {
    const { test } = openDialog();
    fireEvent.click(test);
    expect(await screen.findByText("Reachable, ready to add.")).toBeInTheDocument();
  });

  it("says why the deck is not reachable", async () => {
    testAnswer = { success: false, error: "connection refused" };
    const { test } = openDialog();
    fireEvent.click(test);
    expect(await screen.findByText("Not reachable: connection refused")).toBeInTheDocument();
  });

  it("says the test failed when the request does", async () => {
    testAnswer = null;
    const { test } = openDialog();
    fireEvent.click(test);
    expect(await screen.findByText("Not reachable: test failed")).toBeInTheDocument();
  });
});
