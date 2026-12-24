import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

// What the platform says about a reply rule reaches that rule's card: the
// editor hands the Responses section the same issues its lists show.

const api = vi.hoisted(() => ({
  updateDriverDefinition: vi.fn(),
  listDriverDefinitions: vi.fn(),
  validateDriverDefinition: vi.fn(),
}));
vi.mock("../../api/restClient", () => api);

import { DriverEditor } from "./DriverEditor";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

const WORDS = "Response Rule 1: invalid regex '(?<n>\\d+)': unknown extension ?<n at position 1";

const draft = {
  id: "acme_widget",
  name: "Acme Widget",
  manufacturer: "Acme",
  category: "utility",
  version: "1.0.0",
  transport: "tcp",
  delimiter: "\r",
  default_config: { port: 4000 },
  config_schema: {
    host: { type: "string", required: true, label: "IP Address" },
    port: { type: "integer", required: true, label: "Port" },
  },
  state_variables: { level: { type: "integer", label: "Level" } },
  responses: [{ match: "(?<n>\\d+)", set: { level: "$1" } }],
  commands: {},
  polling: {},
  source: "user",
} as unknown as DriverDraft;

beforeEach(() => {
  vi.clearAllMocks();
  api.listDriverDefinitions.mockResolvedValue([]);
  api.validateDriverDefinition.mockResolvedValue({
    issues: [{ severity: "error", message: WORDS, path: "responses[0].match" }],
  });
});

describe("the Responses section of a saved driver", () => {
  it("shows the platform's issue about a pattern in its rule's card and marks the pattern", async () => {
    render(
      <DriverEditor
        draft={draft}
        dirty={false}
        saving={false}
        error={null}
        isNew={false}
        readOnly={false}
        originalId="acme_widget"
        commentLines={0}
        addedConnectionFields={[]}
        onUpdate={() => {}}
        onSave={() => {}}
        onExport={() => {}}
        onDuplicate={() => {}}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /^Behavior/ }));
    const card = screen.getByRole("group", { name: "Response Rule 1" });
    expect(await within(card).findByText(WORDS)).toBeInTheDocument();
    expect(within(card).getByPlaceholderText("e.g., In(\\d+) All")).toHaveAttribute("aria-invalid", "true");
  });
});
