import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api/restClient", () => ({
  getCloudStatus: vi.fn(),
  cloudPair: vi.fn(),
  cloudUnpair: vi.fn(),
}));

import * as api from "../api/restClient";
import type { CloudStatus } from "../api/systemClient";
import { CloudSettingsView } from "./CloudSettingsView";

const REFUSED =
  "The cloud no longer accepts this system's key (it was unpaired in the portal, its account was closed, or the space was paired to another system). Pair it again to reconnect; to keep its history, use a reconnect token for this space.";

const UNPAIRED_BY_THE_CLOUD: CloudStatus = {
  enabled: false,
  connected: false,
  state: "not_paired",
  state_label: "Not paired",
  state_sentence: REFUSED,
  system_id: "",
  endpoint: "",
  unpaired_reason: "key_refused",
  default_cloud_api_url: "https://cloud.example.net",
};

describe("CloudSettingsView after the cloud stopped accepting the key", () => {
  beforeEach(() => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(UNPAIRED_BY_THE_CLOUD);
  });

  it("says why and offers the pair form, not Unpair", async () => {
    render(<CloudSettingsView />);
    expect(await screen.findByText(REFUSED)).toBeTruthy();
    expect(screen.getByText("Not paired")).toBeTruthy();
    expect(screen.getByText("Pair with OpenAVC Cloud")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Unpair" })).toBeNull();
  });
});
