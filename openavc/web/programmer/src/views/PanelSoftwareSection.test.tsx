import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/restClient", () => ({ installPanelSoftware: vi.fn() }));
vi.mock("../store/toastStore", () => ({ showError: vi.fn(), showSuccess: vi.fn() }));

import * as api from "../api/restClient";
import { showError, showSuccess } from "../store/toastStore";
import { PanelSoftwareSection } from "./PanelSoftwareSection";
import { UpdateAvailableCard } from "./UpdateAvailableCard";

const install = vi.mocked(api.installPanelSoftware);
const RUNS = { "system.panel_software.version": "0.3.27", "system.panel_software.install_idle_seconds": 600 };
const FOUND = { ...RUNS, "system.panel_software.available_version": "0.3.28" };

beforeEach(() => vi.clearAllMocks());

describe("PanelSoftwareSection", () => {
  it("has nothing to press until a newer version is found", () => {
    const { container, rerender } = render(<PanelSoftwareSection liveState={{}} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<PanelSoftwareSection liveState={RUNS} />);
    expect(screen.getByText("0.3.27")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("installs the version it names, and says what happens next", async () => {
    let finish = (_: { success: boolean; message: string }) => {};
    install.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<PanelSoftwareSection liveState={FOUND} />);
    fireEvent.click(screen.getByRole("button", { name: "Install 0.3.28" }));
    expect(screen.getByRole("button", { name: "Downloading..." })).toBeDisabled();
    finish({ success: true, message: "Panel software 0.3.28 is ready on this panel." });
    await waitFor(() => expect(showSuccess).toHaveBeenCalledWith("Panel software 0.3.28 is ready on this panel."));
    expect(screen.getByRole("button", { name: "Install 0.3.28" })).toBeEnabled();
  });

  it.each([
    ["a refusal", () => install.mockResolvedValue({ success: false, error: "There is no newer panel software to install." }),
      "There is no newer panel software to install."],
    ["a failed request", () => install.mockRejectedValue(new Error("Failed to fetch")), /^Panel software was not installed: /],
  ])("says why after %s", async (_, answer, said) => {
    answer();
    render(<PanelSoftwareSection liveState={FOUND} />);
    fireEvent.click(screen.getByRole("button", { name: "Install 0.3.28" }));
    await waitFor(() => expect(showError).toHaveBeenCalledWith(
      typeof said === "string" ? said : expect.stringMatching(said)));
  });

  it("says why a check got no answer", () => {
    render(<PanelSoftwareSection liveState={{ ...RUNS, "system.panel_software.check_error": "OpenAVC Cloud could not be reached." }} />);
    expect(screen.getByText("OpenAVC Cloud could not be reached.")).toBeInTheDocument();
  });
});

describe("UpdateAvailableCard", () => {
  it("names what was found, and draws nothing when nothing was", () => {
    const { container, rerender } = render(<UpdateAvailableCard liveState={RUNS} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<UpdateAvailableCard liveState={FOUND} />);
    expect(screen.getByText("Panel software 0.3.28 available")).toBeInTheDocument();
    expect(screen.getByText("View and install")).toBeInTheDocument();
    rerender(<UpdateAvailableCard liveState={{ ...FOUND, "system.update_available": "0.43.0" }} />);
    expect(screen.getByText("View changelog and install")).toBeInTheDocument();
  });
});
