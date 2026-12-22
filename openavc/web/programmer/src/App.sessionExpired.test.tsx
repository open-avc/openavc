/**
 * @vitest-environment jsdom
 * @vitest-environment-options { "url": "http://localhost:8080/programmer/" }
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act, fireEvent } from "@testing-library/react";
import App from "./App";
import { AUTH_REQUIRED_EVENT, clearSession, setSessionToken } from "./api/auth";
import { useProjectStore } from "./store/projectStore";

/**
 * The 401 that ends a session usually arrives on the autosave, so the sign-in
 * screen is the first thing the user sees after a restart. What it says about
 * their unsaved work is decided at the moment the session ended, not at
 * render, because nothing can change it after the app comes down.
 */

beforeEach(() => {
  window.fetch = vi.fn(async () =>
    new Response('{"state":"required"}', { status: 200 }),
  ) as typeof window.fetch;
  useProjectStore.setState({ dirty: false });
});

afterEach(() => {
  clearSession();
  useProjectStore.setState({ dirty: false });
});

/** Render the app and let the auth probe settle on the sign-in screen. */
async function signInScreen() {
  render(<App />);
  expect(await screen.findByText("Sign in to continue")).toBeInTheDocument();
}

describe("a session that ends while the app is open", () => {
  it("tells the user, instead of showing a bare sign-in form", async () => {
    await signInScreen();

    act(() => {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
    });

    expect(screen.getByText("Your session ended. Sign in to continue.")).toBeInTheDocument();
    expect(screen.queryByText(/unsaved changes/i)).not.toBeInTheDocument();
  });

  it("says the unsaved edit survived it", async () => {
    await signInScreen();
    useProjectStore.setState({ dirty: true });

    act(() => {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
    });

    expect(
      screen.getByText("Your unsaved changes are still open in this tab."),
    ).toBeInTheDocument();
  });
});

describe("a password set while the app is open", () => {
  it("says a password is now required, not that a session ended", async () => {
    await signInScreen();

    act(() => {
      window.dispatchEvent(
        new CustomEvent(AUTH_REQUIRED_EVENT, { detail: { hadSession: false } }),
      );
    });

    expect(screen.getByText("A password is now required. Sign in to continue.")).toBeInTheDocument();
    expect(screen.queryByText(/session ended/i)).not.toBeInTheDocument();
  });
});

describe("several requests refused at once", () => {
  it("keeps saying the session ended, whatever the later refusals carry", async () => {
    await signInScreen();

    act(() => {
      for (const hadSession of [true, false, false]) {
        window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT, { detail: { hadSession } }));
      }
    });

    expect(screen.getByText("Your session ended. Sign in to continue.")).toBeInTheDocument();
  });
});

describe("a password reset on the system while the Programmer is open", () => {
  /** Answer as a system whose password was just cleared: no sign-in works. */
  function passwordCleared() {
    window.fetch = vi.fn(async (url: RequestInfo | URL) =>
      String(url).endsWith("/api/auth/required")
        ? new Response('{"required":false,"state":"setup"}', { status: 200 })
        : new Response('{"detail":"Wrong username or password."}', { status: 401 }),
    ) as typeof window.fetch;
  }

  it("opens setup when the open session is refused", async () => {
    setSessionToken("from-before-the-reset");
    passwordCleared();
    render(<App />);

    act(() => {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
    });

    expect(await screen.findByText("Set up OpenAVC")).toBeInTheDocument();
  });

  it("leaves the setup form alone when a late refusal arrives", async () => {
    passwordCleared();
    render(<App />);
    fireEvent.change(await screen.findByLabelText("New password"), { target: { value: "half-typed" } });

    act(() => {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT, { detail: { hadSession: false } }));
    });

    expect(screen.getByLabelText("New password")).toHaveValue("half-typed");
  });

  it("opens setup when a password is tried on the sign-in screen", async () => {
    await signInScreen();
    passwordCleared();

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "the-old-one" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByText("Set up OpenAVC")).toBeInTheDocument();
  });
});
