import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuditSessionState } from "../../../api/auditClient";
import { ApiError } from "../../../api/errors";
import { useAuditStore } from "../../../store/auditStore";
import { startCheck } from "./networkCheck";

const startNetworkCheck = vi.fn();
vi.mock("../../../api/auditClient", () => ({
  startNetworkCheck: (id: string) => startNetworkCheck(id),
}));

const REFUSED =
  "Lobby Display in this project uses this device and is not paused. Pause it on its device " +
  "page, or finish this audit and start a new one, which pauses it.";

function session(status: "idle" | "running"): AuditSessionState {
  return {
    session_id: "abc123",
    status: "active",
    target: { address: "10.0.0.50", ip: "10.0.0.50" },
    steps: ["target", "network_check"],
    check: { status },
    seq: status === "idle" ? 1 : 2,
  } as unknown as AuditSessionState;
}

describe("starting the network check", () => {
  beforeEach(() => {
    startNetworkCheck.mockReset();
    useAuditStore.getState().closeWizard();
    useAuditStore.getState().setSession(session("idle"));
  });

  it("keeps the server's refusal for the network step, leaving the check to start again", async () => {
    startNetworkCheck.mockRejectedValue(
      new ApiError(409, JSON.stringify({ detail: REFUSED })),
    );
    await startCheck("abc123");
    expect(useAuditStore.getState().checkRefusal).toBe(REFUSED);
    expect(useAuditStore.getState().session?.check?.status).toBe("idle");

    startNetworkCheck.mockResolvedValue({ session: session("running") });
    await startCheck("abc123");
    expect(useAuditStore.getState().checkRefusal).toBe("");
    expect(useAuditStore.getState().session?.check?.status).toBe("running");
  });

  it("forgets a refusal when the wizard opens again", async () => {
    startNetworkCheck.mockRejectedValue(new ApiError(409, JSON.stringify({ detail: REFUSED })));
    await startCheck("abc123");
    useAuditStore.getState().closeWizard();
    useAuditStore.getState().openWizard();
    expect(useAuditStore.getState().checkRefusal).toBe("");
  });
});
