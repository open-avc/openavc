import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

// What a plugin's install left unmet, each line as the server words it, with
// Retry only when a line is one a retry could change.

const retry = vi.fn();
vi.mock("../../store/pluginStore", () => ({
  usePluginStore: (selector: (s: unknown) => unknown) =>
    selector({ retryDependencies: retry, installingIds: new Set<string>() }),
}));

import { AttentionLines } from "./PluginNeedsAttention";

const FAILED = "acme-sdk>=1.0 could not be installed (its download from PyPI failed)";
const KEPT = "acme-sdk>=2.0 could not be installed (the acme-sdk 1.0.0 installed for plugins, which another plugin may use, is kept)";

beforeEach(() => retry.mockReset());

describe("what needs attention", () => {
  it("lists each line and offers Retry for one a retry could change", () => {
    retry.mockResolvedValueOnce(undefined);
    render(<AttentionLines pluginId="acme_widget" lines={[{ text: FAILED, retry: true }, { text: KEPT, retry: false }]} />);

    expect(screen.getByText(FAILED)).toBeTruthy();
    expect(screen.getByText(KEPT)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledWith("acme_widget");
  });

  it("offers no Retry when no retry could change a line", () => {
    render(<AttentionLines pluginId="acme_widget" lines={[{ text: KEPT, retry: false }]} />);

    expect(screen.getByText(KEPT)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("says why a retry was refused", async () => {
    retry.mockRejectedValueOnce(new Error("Plugin 'acme_widget' is not installed"));
    render(<AttentionLines pluginId="acme_widget" lines={[{ text: FAILED, retry: true }]} />);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("Plugin 'acme_widget' is not installed")).toBeTruthy();
  });
});
