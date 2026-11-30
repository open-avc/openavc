import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api/restClient", () => ({
  getCloudStatus: vi.fn(),
  cloudPair: vi.fn(),
  cloudUnpair: vi.fn(),
}));

import * as api from "../api/restClient";
import type { CloudStatus } from "../api/systemClient";
import { CloudSettingsView } from "./CloudSettingsView";

const NOT_PAIRED: CloudStatus = {
  enabled: false,
  connected: false,
  state: "not_paired",
  state_label: "Not set up",
  state_sentence: "",
  system_id: "",
  endpoint: "",
  default_cloud_api_url: "https://cloud.example.net",
};

function addressBox(): HTMLInputElement {
  const label = screen.getByText("Cloud API URL");
  return label.parentElement!.querySelector("input") as HTMLInputElement;
}

describe("CloudSettingsView pair address", () => {
  beforeEach(() => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(NOT_PAIRED);
    vi.mocked(api.cloudPair).mockResolvedValue({
      status: "paired", system_id: "sys-1", endpoint: "wss://cloud.example.net/agent/v1",
      cloud: "cloud.example.net", agent_started: true,
    });
  });

  it("starts from the server's default cloud and pairs with it", async () => {
    render(<CloudSettingsView />);
    await screen.findByText("Cloud API URL");
    expect(addressBox().value).toBe("https://cloud.example.net");

    await userEvent.type(screen.getByPlaceholderText("Paste your pairing token here"), "tok");
    await userEvent.click(screen.getByRole("button", { name: /pair/i }));
    expect(api.cloudPair).toHaveBeenCalledWith("tok", "https://cloud.example.net");
  });

  it("pairs with the address somebody typed", async () => {
    render(<CloudSettingsView />);
    await screen.findByText("Cloud API URL");
    await userEvent.clear(addressBox());
    await userEvent.type(addressBox(), "https://my-cloud.example.org");

    await userEvent.type(screen.getByPlaceholderText("Paste your pairing token here"), "tok");
    await userEvent.click(screen.getByRole("button", { name: /pair/i }));
    expect(api.cloudPair).toHaveBeenCalledWith("tok", "https://my-cloud.example.org");
  });
});
