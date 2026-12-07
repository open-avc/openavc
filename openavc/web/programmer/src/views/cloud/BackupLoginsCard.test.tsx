import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// The Cloud page's switch for logins in cloud backups: shown only when the
// paired cloud takes them, a passphrase typed twice turns it on, and once on
// it offers a new passphrase or turning it off.

const status = {
  included: false,
  set_at: null as string | null,
  cloud_takes_them: true,
  project_holds_logins: true,
  restored_sealed_at: null as string | null,
};
const getBackupLogins = vi.fn(async () => ({ ...status }));
const includeBackupLogins = vi.fn(async (_p: string) => ({ ...status, included: true, set_at: "2026-12-06T10:00:00+00:00" }));
const leaveOutBackupLogins = vi.fn(async () => ({ ...status, included: false }));

vi.mock("../../api/restClient", () => ({
  getBackupLogins: () => getBackupLogins(),
  includeBackupLogins: (p: string) => includeBackupLogins(p),
  leaveOutBackupLogins: () => leaveOutBackupLogins(),
}));

import { BackupLoginsCard } from "./BackupLoginsCard";

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(status, { included: false, set_at: null, cloud_takes_them: true, project_holds_logins: true });
});

describe("logins in cloud backups", () => {
  it("is not shown when the paired cloud does not take them", async () => {
    status.cloud_takes_them = false;
    const { container } = render(<BackupLoginsCard />);
    await waitFor(() => expect(getBackupLogins).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("asks for the passphrase twice and turns them on", async () => {
    render(<BackupLoginsCard />);
    expect(await screen.findByText(/Set a backup passphrase so a replacement system restores/)).toBeTruthy();
    const button = screen.getByRole("button", { name: "Include logins" });
    expect((button as HTMLButtonElement).disabled).toBe(true);

    await userEvent.type(screen.getByLabelText("Passphrase"), "correct horse");
    await userEvent.type(screen.getByLabelText("Passphrase again"), "correct horse");
    await userEvent.click(button);

    expect(includeBackupLogins).toHaveBeenCalledWith("correct horse");
    expect(await screen.findByText(/^Included\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop including logins" })).toBeTruthy();
  });

  it("turns them off and says what the stored backups keep", async () => {
    Object.assign(status, { included: true, set_at: "2026-12-01T10:00:00+00:00" });
    render(<BackupLoginsCard />);
    await userEvent.click(await screen.findByRole("button", { name: "Stop including logins" }));

    expect(leaveOutBackupLogins).toHaveBeenCalled();
    expect(await screen.findByText(/keep the logins they hold until they age out/)).toBeTruthy();
  });
});
