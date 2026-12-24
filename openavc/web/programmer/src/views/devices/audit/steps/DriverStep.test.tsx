import { describe, it, expect, beforeEach, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import type { AuditSessionState } from "../../../../api/auditClient";
import * as driversApi from "../../../../api/driverClient";
import { useAuditStore } from "../../../../store/auditStore";
import { DriverStep } from "./DriverStep";

// What the step says of a model typed under "My model is not listed": the
// report's note, unless the list holds that model spelled another way, when
// the note would be wrong and the list is where to choose it.

const NOTE = /The report notes that the driver does not list this model/;

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(driversApi, "listDrivers").mockResolvedValue([]);
  vi.spyOn(driversApi, "listInstalledDrivers").mockResolvedValue([]);
  vi.spyOn(driversApi, "fetchCommunityDrivers").mockResolvedValue([
    {
      id: "acme_projector", name: "Acme Projector", manufacturer: "Acme", version: "1.0.0",
      file: "projectors/acme_projector.avcdriver", category: "projector", transport: "tcp",
      compatible_models: [{ manufacturer: "Acme", models: ["DLP-100"], confidence: "full" }],
    },
  ] as unknown as Awaited<ReturnType<typeof driversApi.fetchCommunityDrivers>>);
  useAuditStore.setState({ session: { session_id: "s1" } as unknown as AuditSessionState });
});

async function typeModel(text: string) {
  render(<DriverStep />);
  fireEvent.change(await screen.findByLabelText("Manufacturer"), { target: { value: "Acme" } });
  fireEvent.change(screen.getByLabelText("Model"), { target: { value: "__not_listed__" } });
  fireEvent.change(screen.getByLabelText("Exact model"), { target: { value: text } });
}

describe("a model typed because it was not found in the list", () => {
  it("is noted as one the driver does not list", async () => {
    await typeModel("DLP-900");
    expect(screen.getByText(NOTE)).toBeTruthy();
  });

  it("is pointed to the list when the list spells it another way", async () => {
    await typeModel("dlp 100");
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.getByText(/This model is in the Model list as DLP-100\./)).toBeTruthy();
  });
});
