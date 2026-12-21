import { describe, it, expect, vi, afterEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import { clearSession, setSessionToken } from "../../api/auth";
import { RestartQuestion } from "./RestartDialogs";
import type { Restart } from "./restartFlow";

const asking = { asking: true, stopAsking: vi.fn(), start: vi.fn() } as unknown as Restart;

describe("RestartQuestion", () => {
  afterEach(() => {
    cleanup();
    clearSession();
  });

  it("tells a signed-in tab it will be asked to sign in again: a restart ends every sign-in", () => {
    setSessionToken("session-token");
    render(<RestartQuestion restart={asking} />);
    expect(screen.getByText(/sign in again/)).toBeTruthy();
    expect(screen.queryByText(/reconnect automatically/)).toBeNull();
  });

  it("says nothing of signing in to a Programmer with no password", () => {
    render(<RestartQuestion restart={asking} />);
    expect(screen.getByText(/reconnect automatically/)).toBeTruthy();
    expect(screen.queryByText(/sign in/)).toBeNull();
  });
});
