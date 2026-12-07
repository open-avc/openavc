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
const openRestoredLogins = vi.fn(async (_p: string) => {
  Object.assign(status, { included: true, set_at: "2026-12-06T10:00:00+00:00", restored_sealed_at: null });
  return { status: "restored", needs_login: [], plugins_need_login: [], isc_key_needed: false, saved_values_needed: [] };
});
const skipRestoredLogins = vi.fn(async () => ({ status: "skipped" }));

vi.mock("../../api/restClient", () => ({
  getBackupLogins: () => getBackupLogins(),
  includeBackupLogins: (p: string) => includeBackupLogins(p),
  leaveOutBackupLogins: () => leaveOutBackupLogins(),
  openRestoredLogins: (p: string) => openRestoredLogins(p),
  skipRestoredLogins: () => skipRestoredLogins(),
}));

vi.mock("../../store/toastStore", () => ({
  showSuccess: vi.fn(),
  showLastingWarning: vi.fn(),
}));

import { BackupLoginsCard } from "./BackupLoginsCard";

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(status, {
    included: false, set_at: null, cloud_takes_them: true, project_holds_logins: true, restored_sealed_at: null,
  });
});

describe("logins in cloud backups", () => {
  it("offers a restored backup's waiting logins their passphrase instead of a new one", async () => {
    status.restored_sealed_at = "2026-12-01T10:00:00+00:00";
    render(<BackupLoginsCard />);
    expect(await screen.findByText(/A restored backup's logins, sealed on .*, wait for their passphrase\./)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Include logins" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Enter passphrase" }));
    await userEvent.type(screen.getByLabelText("Passphrase"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Bring them in" }));

    expect(openRestoredLogins).toHaveBeenCalledWith("correct horse");
    expect(await screen.findByText(/^Included\./)).toBeTruthy();
  });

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
