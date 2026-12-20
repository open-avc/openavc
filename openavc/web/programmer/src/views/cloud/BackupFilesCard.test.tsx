import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// The Cloud page's switch for project files in cloud backups: on unless
// turned off, shown when the paired cloud takes them or while it is off, and
// each press saves the setting and shows what it means now.

const status = { included: true, cloud_takes_them: true };
const getBackupFiles = vi.fn(async () => ({ ...status }));
const setBackupFiles = vi.fn(async (included: boolean) => ({ ...status, included }));

vi.mock("../../api/restClient", () => ({
  getBackupFiles: () => getBackupFiles(),
  setBackupFiles: (included: boolean) => setBackupFiles(included),
}));

import { BackupFilesCard } from "./BackupFilesCard";

beforeEach(() => {
  Object.assign(status, { included: true, cloud_takes_them: true });
  getBackupFiles.mockClear();
  setBackupFiles.mockClear();
});

describe("BackupFilesCard", () => {
  it("says what backups hold and turns the files off and on again", async () => {
    render(<BackupFilesCard />);
    const toggle = await screen.findByRole("switch", { name: "Include project files in cloud backups" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText(/Included\. Cloud backups hold the project's scripts/)).toBeInTheDocument();

    await userEvent.click(toggle);
    await waitFor(() => expect(setBackupFiles).toHaveBeenCalledWith(false));
    expect(await screen.findByText(/Left out\. Cloud backups hold the project file only/)).toBeInTheDocument();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");

    await userEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(setBackupFiles).toHaveBeenLastCalledWith(true));
  });

  it("is hidden while the cloud takes no files and they are on, and shown while they are off", async () => {
    Object.assign(status, { cloud_takes_them: false });
    const { container } = render(<BackupFilesCard />);
    await waitFor(() => expect(getBackupFiles).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();

    Object.assign(status, { included: false });
    render(<BackupFilesCard />);
    expect(await screen.findByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("shows nothing on a system that is not paired", () => {
    const { container } = render(<BackupFilesCard paired={false} />);
    expect(container).toBeEmptyDOMElement();
    expect(getBackupFiles).not.toHaveBeenCalled();
  });
});
