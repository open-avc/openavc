import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, act, fireEvent } from "@testing-library/react";

// The regression this file exists for: on a CLAIMED instance a successful
// update left the progress dialog open under "Restarting server" until a
// two-minute watchdog called it slow. Session tokens live in server memory, so
// the restart being waited on invalidates this browser's token and the
// Programmer WebSocket comes back refused -- and that socket's snapshot was
// the dialog's only completion signal. The dialog asks the server's startup
// status, which needs no credential, names the version that started, and
// says why a start failed.
//
// Note what these tests deliberately do NOT do: they never move the mocked
// live state off "restarting"/0.24.1. That keeps the WebSocket completion path
// permanently silent, so anything that closes the dialog here can only be the
// status poll. A test that also updated the store would pass with the poll
// deleted.

const liveState: Record<string, unknown> = {};

vi.mock("../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: { liveState: Record<string, unknown> }) => unknown) =>
    selector({ liveState }),
}));

const showSuccess = vi.fn();
const showError = vi.fn();
vi.mock("../store/toastStore", () => ({
  showSuccess: (m: string) => showSuccess(m),
  showError: (m: string) => showError(m),
}));

vi.mock("../api/restClient", () => ({
  getUpdateStatus: vi.fn(async () => ({
    current_version: "0.24.1",
    deployment_type: "macos_app",
    can_self_update: true,
    rollback_available: true,
  })),
  getUpdateHistory: vi.fn(async () => []),
  checkForUpdates: vi.fn(async () => ({ update_available: false })),
  applyUpdate: vi.fn(async () => ({ success: true })),
  rollbackUpdate: vi.fn(async () => ({ success: true })),
}));

import { UpdatesView } from "./UpdatesView";
import * as api from "../api/restClient";
import { ApiError } from "../api/errors";
import { useNavigationStore } from "../store/navigationStore";

/** The server's answers: its startup status (`status`; a release too old
 *  to name its version there answers only `ready`), and /api/health's
 *  version. A status that is a function is asked again on every poll. */
function stubServer(
  status: Record<string, unknown> | (() => Record<string, unknown>),
  healthVersion = "",
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/startup-status")) {
        const body = typeof status === "function" ? status() : status;
        return new Response(JSON.stringify(body), { status: 200 });
      }
      if (url.includes("/api/health") && healthVersion) {
        return new Response(JSON.stringify({ status: "healthy", version: healthVersion }), { status: 200 });
      }
      return new Response("", { status: 404 });
    }),
  );
}

/** A server that started, on `version`. */
function ready(version: string) {
  return { phase: "ready", ready: true, version, error: null, problems: [], held: false, retry_in: null };
}

/** A start that failed with `error`. */
function failed(error: string, extra: Record<string, unknown> = {}) {
  return {
    phase: "failed", ready: false, version: "0.25.0", error, problems: [],
    held: false, retry_in: null, ...extra,
  };
}

/** Serve a ready server on `version`, as every test before the failed start did. */
function stubHealth(version: string) {
  stubServer(ready(version));
}

beforeEach(() => {
  for (const k of Object.keys(liveState)) delete liveState[k];
  liveState["system.update_status"] = "restarting";
  liveState["system.version"] = "0.24.1";
  showSuccess.mockClear();
  showError.mockClear();
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("UpdatesView progress dialog", () => {
  it("opens while the server is restarting", async () => {
    stubHealth("0.24.1");
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();
  });

  it("closes itself once the server reports the new version", async () => {
    // Server is back, on the new version, but the WebSocket never reconnects
    // (the live state below stays "restarting"/0.24.1 for the whole test).
    stubHealth("0.25.0");
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });

    await waitFor(() => {
      expect(screen.queryByText("Restarting server")).not.toBeInTheDocument();
    });
    expect(showSuccess).toHaveBeenCalledWith("Updated to v0.25.0");
  });

  it("stays open while the server still reports the old version", async () => {
    // The server answers its status before it restarts too. Treating that as
    // completion would close the dialog with a false success.
    stubHealth("0.24.1");
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    expect(screen.getByText("Restarting server")).toBeInTheDocument();
    expect(showSuccess).not.toHaveBeenCalled();
  });

  it("stays open while the server is not answering at all", async () => {
    // Mid-swap the daemon is down and every probe throws. That is the normal
    // middle of an update, not a failure.
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("connection refused"); }));
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    expect(screen.getByText("Restarting server")).toBeInTheDocument();
    expect(showSuccess).not.toHaveBeenCalled();
  });

  it("reports a rollback as a rollback, not an update", async () => {
    // Direction comes from the semver fall-back here, since no action was
    // started through this view (the cloud-initiated case).
    stubHealth("0.24.0");
    liveState["system.version"] = "0.25.0";
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });

    await waitFor(() => {
      expect(showSuccess).toHaveBeenCalledWith("Rolled back to v0.24.0");
    });
  });

  it("announces completion once, not once per poll", async () => {
    stubHealth("0.25.0");
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });

    expect(showSuccess).toHaveBeenCalledTimes(1);
  });

  it("says why the new version could not start, and what happens next", async () => {
    stubServer(failed("The project file could not be read.", { held: true }));
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });

    expect(await screen.findByText("OpenAVC could not start")).toBeInTheDocument();
    expect(screen.getByText("The project file could not be read.")).toBeInTheDocument();
    expect(
      screen.getByText("Fix the problem, then open the server's page and press Start again."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Do not close this window/)).not.toBeInTheDocument();
    expect(showSuccess).not.toHaveBeenCalled();
  });

  it("says a failed start is tried again, and settles when a later start succeeds", async () => {
    let answer: Record<string, unknown> = failed("Port 8080 is in use.", { retry_in: 5 });
    stubServer(() => answer);
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(await screen.findByText("Port 8080 is in use.")).toBeInTheDocument();
    expect(screen.getByText("Trying again in 5 seconds.")).toBeInTheDocument();

    answer = { phase: "starting", ready: false, version: "0.25.0", error: null, problems: [], held: false, retry_in: null };
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.queryByText("OpenAVC could not start")).not.toBeInTheDocument();
    expect(screen.getByText("Starting again...")).toBeInTheDocument();

    answer = ready("0.25.0");
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await waitFor(() => {
      expect(showSuccess).toHaveBeenCalledWith("Updated to v0.25.0");
    });
  });

  it("reads the version from /api/health on a release too old to name it in its status", async () => {
    // A rollback to an older release: its status says only that it is ready.
    stubServer({ ready: true, error: null }, "0.24.0");
    liveState["system.version"] = "0.25.0";
    render(<UpdatesView />);
    expect(await screen.findByText("Restarting server")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });

    await waitFor(() => {
      expect(showSuccess).toHaveBeenCalledWith("Rolled back to v0.24.0");
    });
  });
});


// The other thing this page has to say: update-helper.sh could not apply a
// staged update and set it aside to retry. Everything else here reads healthy
// on such a box -- the install works, the server answers, the version is a real
// version -- so without this card an appliance stuck on its golden baseline
// looks exactly like one that is up to date.
/** Serve /api/status for updates as an idle, current, self-updating box. */
function statusWith(extra: Record<string, unknown>) {
  vi.mocked(api.getUpdateStatus).mockResolvedValue({
    current_version: "0.24.1",
    deployment_type: "linux_package",
    can_self_update: true,
    update_available: "",
    update_channel: "stable",
    update_status: "idle",
    update_progress: 0,
    update_error: "",
    rollback_available: false,
    rollback_version: "",
    ...extra,
  } as Awaited<ReturnType<typeof api.getUpdateStatus>>);
}

describe("UpdatesView deferred update", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    stubHealth("0.24.1");
  });

  it("says which version has not been installed, and why", async () => {
    statusWith({
      deferred_version: "0.25.0",
      deferred_attempts: 1,
      deferred_reason: "could not download the release's dependencies",
      deferred_final: false,
    });

    render(<UpdatesView />);

    expect(
      await screen.findByText("Update to v0.25.0 has not been installed"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/could not download the release's dependencies/),
    ).toBeInTheDocument();
    expect(screen.getByText(/try again the next time/)).toBeInTheDocument();
  });

  it("says so plainly once nothing will retry it", async () => {
    statusWith({
      deferred_version: "0.25.0",
      deferred_attempts: 3,
      deferred_reason: "could not download the release's dependencies",
      deferred_final: true,
    });

    render(<UpdatesView />);

    expect(
      await screen.findByText("Update to v0.25.0 has not been installed"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Nothing will try again on its own/)).toBeInTheDocument();
    expect(screen.getByText(/stopped 3 times/)).toBeInTheDocument();
  });

  it("says once plainly, for an update tried a single time", async () => {
    // The Windows installer records an update whose service it could not set up this way.
    statusWith({
      deferred_version: "0.25.0",
      deferred_attempts: 1,
      deferred_reason: "could not set up the OpenAVC Windows service",
      deferred_final: true,
    });

    render(<UpdatesView />);

    expect(
      await screen.findByText(
        "It stopped because it could not set up the OpenAVC Windows service. Nothing will try again on its own, so install it again once that is sorted out.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/1 times/)).not.toBeInTheDocument();
  });

  it("does not call the box up to date while an update is sitting undone", async () => {
    statusWith({
      deferred_version: "0.25.0",
      deferred_attempts: 1,
      deferred_reason: "could not rebuild the Python environment",
      deferred_final: false,
    });

    render(<UpdatesView />);

    await screen.findByText("Update to v0.25.0 has not been installed");
    expect(screen.queryByText("You're up to date")).not.toBeInTheDocument();
  });

  it("names each file a start kept because it was changed here, and where the new one is", async () => {
    statusWith({ kept_host_files: ["/etc/motd", "/etc/udev/rules.d/99-streamdeck.rules"] });

    render(<UpdatesView />);

    expect(await screen.findByText("2 files changed on this system were kept")).toBeInTheDocument();
    expect(screen.getByText(/saved beside it, with .new added to the name/)).toBeInTheDocument();
    expect(screen.getByText("/etc/motd")).toBeInTheDocument();
    expect(screen.getByText("/etc/udev/rules.d/99-streamdeck.rules")).toBeInTheDocument();
  });

  it("says a single kept file in the singular", async () => {
    statusWith({ kept_host_files: ["/etc/motd"] });

    render(<UpdatesView />);

    expect(await screen.findByText("A file changed on this system was kept")).toBeInTheDocument();
    expect(screen.getByText(/goes on using it\. OpenAVC's version of it/)).toBeInTheDocument();
    expect(screen.getByText(/delete the .new file to clear this notice/)).toBeInTheDocument();
  });

  it("says nothing when there is nothing deferred", async () => {
    statusWith({});

    render(<UpdatesView />);

    expect(await screen.findByText("You're up to date")).toBeInTheDocument();
    expect(screen.queryByText(/has not been installed/)).not.toBeInTheDocument();
  });
});

describe("UpdatesView older than the last update", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    stubHealth("0.24.1");
  });

  it("names the running version and the one the last update installed", async () => {
    statusWith({ last_update_version: "0.40.0-rc1" });

    render(<UpdatesView />);

    expect(
      await screen.findByText(
        "This system is running v0.24.1, but its last update installed v0.40.0-rc1",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/clears after the next update/)).toBeInTheDocument();
    expect(screen.queryByText("You're up to date")).not.toBeInTheDocument();
  });

  it("says nothing when the version is the one the updater left", async () => {
    statusWith({ last_update_version: "" });

    render(<UpdatesView />);

    expect(await screen.findByText("You're up to date")).toBeInTheDocument();
    expect(screen.queryByText(/its last update installed/)).not.toBeInTheDocument();
  });
});

// A check that cannot reach GitHub answers 200 with an error rather than
// failing, so the stored status still reads "no update available" -- which is
// not the same claim as being current. handleCheck has always drawn that line
// for the toast; these pin the card, which used to say the box was up to date
// directly above the card saying the check never happened.
describe("UpdatesView failed check", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    stubHealth("0.24.1");
    statusWith({});
  });

  /** Press "Check for Updates" and let handleCheck settle. */
  async function pressCheck() {
    const button = await screen.findByRole("button", { name: /Check for Updates/ });
    await act(async () => {
      fireEvent.click(button);
    });
  }

  it("does not call the box up to date when the check could not be made", async () => {
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: "0.24.1",
      channel: "stable",
      error: "Could not reach the update server",
      offline_instructions: "Download the release on a machine with internet access.",
    });

    render(<UpdatesView />);
    expect(await screen.findByText("You're up to date")).toBeInTheDocument();

    await pressCheck();

    expect(await screen.findByText("Could not check for updates")).toBeInTheDocument();
    expect(screen.queryByText("You're up to date")).not.toBeInTheDocument();
  });

  it("still says so when the check succeeds and finds nothing", async () => {
    vi.mocked(api.checkForUpdates).mockResolvedValue({
      update_available: false,
      current_version: "0.24.1",
      channel: "stable",
    });

    render(<UpdatesView />);
    await pressCheck();

    expect(await screen.findByText("You're up to date")).toBeInTheDocument();
    expect(screen.queryByText("Could not check for updates")).not.toBeInTheDocument();
  });
});

describe("UpdatesView Install", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    statusWith({});
  });

  it("names the version the updater says an Install installs", async () => {
    // Not its own pick from the two versions on the page: the updater's.
    liveState["system.update_available"] = "0.25.0";
    liveState["system.update_staged_version"] = "0.26.0";
    liveState["system.update_install_version"] = "0.25.0";
    render(<UpdatesView />);
    expect(await screen.findByRole("button", { name: "Install v0.25.0" })).toBeInTheDocument();
  });

  it("reads it from the status until the live value arrives", async () => {
    statusWith({ staged_version: "0.26.0", install_version: "0.26.0" });
    render(<UpdatesView />);
    expect(await screen.findByRole("button", { name: "Install v0.26.0" })).toBeInTheDocument();
  });

  it("keeps the version Install named in the progress dialog's title", async () => {
    stubHealth("0.24.1");
    liveState["system.update_staged_version"] = "0.26.0";
    liveState["system.update_install_version"] = "0.26.0";
    const { rerender } = render(<UpdatesView />);
    const install = await screen.findByRole("button", { name: "Install v0.26.0" });
    await act(async () => { fireEvent.click(install); });

    // The update applies: the staged version is dropped, and an Install
    // would now install the release the last check found.
    liveState["system.update_status"] = "restarting";
    liveState["system.update_staged_version"] = "";
    liveState["system.update_install_version"] = "0.25.0";
    rerender(<UpdatesView />);

    expect(await screen.findByText("Installing OpenAVC v0.26.0")).toBeInTheDocument();
  });

  it("titles an update started anywhere else without a version", async () => {
    stubHealth("0.24.1");
    liveState["system.update_status"] = "restarting";
    liveState["system.update_available"] = "0.26.0";
    liveState["system.update_install_version"] = "0.26.0";
    render(<UpdatesView />);
    expect(await screen.findByText("Updating OpenAVC")).toBeInTheDocument();
  });
});

// The assistant, on a system behind the release it needs, offers that update
// as one button. The button opens this page with the release asked for, and
// the page runs its own check and its own Install, so the progress dialog and
// its completion are the ones every update gets.
describe("UpdatesView install asked for from another screen", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    vi.mocked(api.applyUpdate).mockClear();
    vi.mocked(api.checkForUpdates).mockClear();
    vi.mocked(api.checkForUpdates).mockResolvedValue({ update_available: true } as never);
  });
  afterEach(() => {
    useNavigationStore.setState({ pendingFocus: null });
  });

  it("checks for updates, then installs the release asked for", async () => {
    statusWith({ update_available: "0.42.0", install_version: "0.42.0" });
    useNavigationStore.getState().navigateTo("updates", { type: "install", id: "0.42.0" });
    render(<UpdatesView />);
    await waitFor(() => expect(api.applyUpdate).toHaveBeenCalledTimes(1));
    expect(api.checkForUpdates).toHaveBeenCalled();
    // Asked once: a second visit to the page is an ordinary visit.
    expect(useNavigationStore.getState().pendingFocus).toBeNull();
  });

  it("says Checking while the check runs", async () => {
    statusWith({ update_available: "0.42.0", install_version: "0.42.0" });
    let answer: (v: unknown) => void = () => {};
    vi.mocked(api.checkForUpdates).mockReturnValue(new Promise((r) => { answer = r; }) as never);
    useNavigationStore.getState().navigateTo("updates", { type: "install", id: "0.42.0" });
    render(<UpdatesView />);
    expect(await screen.findByText("Checking...")).toBeInTheDocument();
    await act(async () => { answer({ update_available: true }); });
    await waitFor(() => expect(api.applyUpdate).toHaveBeenCalledTimes(1));
    expect(screen.queryByText("Checking...")).not.toBeInTheDocument();
  });

  it("says so when the check does not find the release asked for", async () => {
    statusWith({ update_available: "", install_version: "" });
    useNavigationStore.getState().navigateTo("updates", { type: "install", id: "0.42.0" });
    render(<UpdatesView />);
    await waitFor(() => expect(showError).toHaveBeenCalledWith(
      "This system's update check did not find v0.42.0. Check for Updates again later.",
    ));
    expect(api.applyUpdate).not.toHaveBeenCalled();
  });

  it("only shows the page on a system that does not update itself", async () => {
    statusWith({ can_self_update: false, update_available: "0.42.0", install_version: "0.42.0" });
    useNavigationStore.getState().navigateTo("updates", { type: "install", id: "0.42.0" });
    render(<UpdatesView />);
    await waitFor(() => expect(api.checkForUpdates).toHaveBeenCalled());
    await act(async () => { await vi.advanceTimersByTimeAsync(50); });
    expect(api.applyUpdate).not.toHaveBeenCalled();
  });

  it("installs nothing when the page is opened on its own", async () => {
    liveState["system.update_available"] = "0.42.0";
    statusWith({ update_available: "0.42.0", install_version: "0.42.0" });
    render(<UpdatesView />);
    expect(await screen.findByRole("button", { name: "Install v0.42.0" })).toBeInTheDocument();
    expect(api.checkForUpdates).not.toHaveBeenCalled();
    expect(api.applyUpdate).not.toHaveBeenCalled();
  });
});

describe("UpdatesView firmware ownership", () => {
  beforeEach(() => {
    liveState["system.update_status"] = "idle";
    statusWith({});
  });

  it("shows firmware guidance without standalone controls or stale release claims", async () => {
    statusWith({ update_owner: "firmware", firmware_version: "Fixture 1.2",
      update_guidance: "Use the product's firmware update settings.", can_self_update: false });
    liveState["system.update_available"] = "9.9.9";
    render(<UpdatesView />);
    expect(await screen.findByText("Use the product's firmware update settings.")).toBeInTheDocument();
    expect(screen.getByText("Fixture 1.2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check for Updates|Install/ })).not.toBeInTheDocument();
    expect(screen.queryByText("You're up to date")).not.toBeInTheDocument();
    expect(screen.queryByText("v9.9.9")).not.toBeInTheDocument();
  });

  it("waits for update ownership before exposing an action", async () => {
    const status = await api.getUpdateStatus();
    let finish!: (value: typeof status) => void;
    vi.mocked(api.getUpdateStatus).mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    render(<UpdatesView />);
    expect(screen.queryByRole("button", { name: /Check for Updates/ })).not.toBeInTheDocument();
    await act(async () => { finish(status); });
    expect(await screen.findByRole("button", { name: /Check for Updates/ })).toBeInTheDocument();
  });

  it("explains when ownership settings cannot be loaded", async () => {
    vi.mocked(api.getUpdateStatus).mockRejectedValueOnce(new Error("fixture failure"));
    render(<UpdatesView />);
    expect(await screen.findByText("Update settings could not be loaded. Reload this page to try again.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check for Updates/ })).not.toBeInTheDocument();
  });

  it("reads its status again once the update checks start after all", async () => {
    const sentence = "Fixture: updates did not start on this system. Check the server log.";
    liveState["system.service.update_checks.state"] = "failed_to_start";
    vi.mocked(api.getUpdateStatus).mockRejectedValueOnce(new ApiError(503, JSON.stringify({ detail: sentence })));
    const { rerender } = render(<UpdatesView />);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    liveState["system.service.update_checks.state"] = "running";
    rerender(<UpdatesView />);
    expect(await screen.findByRole("button", { name: /Check for Updates/ })).toBeInTheDocument();
    expect(screen.queryByText(sentence)).not.toBeInTheDocument();
    delete liveState["system.service.update_checks.state"];
  });

  it("says the server's own sentence when updates did not start there", async () => {
    const sentence = "Fixture: updates did not start on this system. Check the server log.";
    vi.mocked(api.getUpdateStatus).mockRejectedValueOnce(new ApiError(503, JSON.stringify({ detail: sentence })));
    render(<UpdatesView />);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(screen.queryByText("Update settings could not be loaded. Reload this page to try again.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check for Updates/ })).not.toBeInTheDocument();
  });
});
