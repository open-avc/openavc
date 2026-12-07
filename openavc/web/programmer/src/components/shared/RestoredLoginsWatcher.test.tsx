import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A backup restored from OpenAVC Cloud that brought its logins sealed: the
// passphrase prompt opens on whatever page is open, the right passphrase
// restores them, Skip leaves them out, and Later (or Escape) keeps them
// waiting without asking again until another backup is restored.

const storeState = { revision: 1 };
vi.mock("../../store/projectStore", () => ({
  useProjectStore: (selector: (s: typeof storeState) => unknown) => selector(storeState),
}));

const showSuccess = vi.fn();
const showLastingWarning = vi.fn();
vi.mock("../../store/toastStore", () => ({
  showSuccess: (m: string) => showSuccess(m),
  showLastingWarning: (m: string) => showLastingWarning(m),
}));

let sealedAt: string | null = "2026-12-01T10:00:00+00:00";
const getBackupLogins = vi.fn(async () => ({ restored_sealed_at: sealedAt }));
const openRestoredLogins = vi.fn(async (_p: string) => ({
  status: "restored", needs_login: [], plugins_need_login: [], isc_key_needed: false, saved_values_needed: [],
}));
const skipRestoredLogins = vi.fn(async () => ({ status: "skipped" }));
vi.mock("../../api/restClient", () => ({
  getBackupLogins: () => getBackupLogins(),
  openRestoredLogins: (p: string) => openRestoredLogins(p),
  skipRestoredLogins: () => skipRestoredLogins(),
}));

import { RestoredLoginsWatcher } from "./RestoredLoginsWatcher";

beforeEach(() => {
  vi.clearAllMocks();
  sealedAt = "2026-12-01T10:00:00+00:00";
  storeState.revision = 1;
});

describe("a restored backup's logins", () => {
  it("asks for the passphrase and restores them", async () => {
    render(<RestoredLoginsWatcher />);
    expect(await screen.findByText(/This backup includes logins, sealed on/)).toBeTruthy();

    await userEvent.type(screen.getByLabelText("Passphrase"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Bring them in" }));

    expect(openRestoredLogins).toHaveBeenCalledWith("correct horse");
    expect(showSuccess).toHaveBeenCalledWith(expect.stringContaining("Cloud backups of this system now include logins"));
    await waitFor(() => expect(screen.queryByText(/This backup includes logins/)).toBeNull());
  });

  it("leaves them out on Skip", async () => {
    render(<RestoredLoginsWatcher />);
    await userEvent.click(await screen.findByRole("button", { name: "Skip" }));
    expect(skipRestoredLogins).toHaveBeenCalled();
    expect(openRestoredLogins).not.toHaveBeenCalled();
  });

  it("keeps them on Later and asks again only for another restore", async () => {
    const { rerender } = render(<RestoredLoginsWatcher />);
    await userEvent.click(await screen.findByRole("button", { name: "Later" }));
    expect(skipRestoredLogins).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByText(/This backup includes logins/)).toBeNull());

    storeState.revision = 2;
    rerender(<RestoredLoginsWatcher />);
    await waitFor(() => expect(getBackupLogins).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/This backup includes logins/)).toBeNull();

    sealedAt = "2026-12-02T10:00:00+00:00";
    storeState.revision = 3;
    rerender(<RestoredLoginsWatcher />);
    expect(await screen.findByText(/This backup includes logins, sealed on/)).toBeTruthy();
  });

  it("keeps them when the prompt is closed with Escape", async () => {
    render(<RestoredLoginsWatcher />);
    await screen.findByText(/This backup includes logins/);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByText(/This backup includes logins/)).toBeNull());
    expect(skipRestoredLogins).not.toHaveBeenCalled();
  });

  it("asks nothing when no logins wait", async () => {
    sealedAt = null;
    const { container } = render(<RestoredLoginsWatcher />);
    await waitFor(() => expect(getBackupLogins).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });
});
