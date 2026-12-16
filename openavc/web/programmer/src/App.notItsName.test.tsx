/**
 * @vitest-environment jsdom
 * @vitest-environment-options { "url": "http://rebound.example:8080/programmer/" }
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import App from "./App";

/**
 * A system with no password lets the Programmer in only at one of its own
 * names. Opened at any other, every call would be refused, so the page says
 * where to open it instead of showing the app empty or asking for a password
 * the system does not have.
 */

const MESSAGE =
  "This system has no password, so it opens only at its address, its computer name or a name " +
  "under Settings > Access > Names for this system, not at rebound.example. Open it at one of " +
  "those, or set a password there to open it at any name.";

beforeEach(() => {
  window.fetch = vi.fn(async () =>
    new Response(JSON.stringify({ required: false, state: "not_its_name", message: MESSAGE }), {
      status: 200,
    }),
  ) as typeof window.fetch;
});

describe("the Programmer opened at a name the system does not answer to", () => {
  it("shows the server's sentence and no sign-in form", async () => {
    render(<App />);
    expect(await screen.findByText(MESSAGE)).toBeInTheDocument();
    expect(screen.queryByText(/sign in/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/password/i)).not.toBeInTheDocument();
  });
});
