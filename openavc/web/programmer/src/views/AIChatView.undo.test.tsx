import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { StreamCallbacks } from "../api/cloudClient";

// A copy of the project is kept on the system before each message goes, and
// the reply's Undo puts that copy back. Undo waits for the reply to end: one
// still running would go on changing the project that had just gone back.

const { createUndoPoint, streamChatMessage } = vi.hoisted(() => ({
  createUndoPoint: vi.fn(),
  streamChatMessage: vi.fn(),
}));

vi.mock("../api/restClient", () => ({
  createUndoPoint,
  getCloudStatus: vi.fn(async () => ({ system_id: "sys-1" })),
}));
vi.mock("../api/cloudClient", () => ({
  getAIStatus: vi.fn(async () => ({ available: true, state: "available" })),
  listConversations: vi.fn(async () => []),
  getAIUsage: vi.fn(async () => null),
  streamChatMessage,
}));

const { AIChatView } = await import("./AIChatView");
const { useAIChatStore } = await import("../store/aiChatStore");

let reply: StreamCallbacks;
/** What had been asked of the system when the message went. */
let keptBeforeSending: number;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  createUndoPoint.mockReset().mockResolvedValueOnce({ id: "copy-1" }).mockResolvedValueOnce({ id: "copy-2" });
  streamChatMessage.mockReset().mockImplementation((_request: unknown, callbacks: StreamCallbacks) => {
    keptBeforeSending = createUndoPoint.mock.results.length;
    reply = callbacks;
    return new AbortController();
  });
  useAIChatStore.setState({
    available: true, messages: [], undoStack: [], sending: false, error: null, suggestions: [],
    activeConversationId: null,
  });
});
afterEach(cleanup);

async function send(text: string) {
  const before = streamChatMessage.mock.calls.length;
  const box = screen.getByPlaceholderText(/Describe what you want/);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
  await waitFor(() => expect(streamChatMessage).toHaveBeenCalledTimes(before + 1));
}

const finish = () =>
  waitFor(() => {
    reply.onTextDelta!("Done.");
    reply.onDone!({ conversation_id: "c1", message: "Done." } as Parameters<NonNullable<StreamCallbacks["onDone"]>>[0]);
  });

const undoButtons = () => screen.queryAllByRole("button", { name: "Undo" });

describe("the assistant's Undo in the chat", () => {
  it("keeps a copy of the project before the message goes", async () => {
    render(<AIChatView />);
    await send("Add a projector");
    await finish();

    expect(keptBeforeSending).toBe(1);
    expect(useAIChatStore.getState().undoStack.map((e) => e.point.id)).toEqual(["copy-1"]);
    await waitFor(() => expect(undoButtons()).toHaveLength(1));
  });

  it("sends the message all the same when no copy could be kept, and says it has no Undo", async () => {
    createUndoPoint.mockReset().mockRejectedValue(new Error("The disk is full."));
    render(<AIChatView />);
    await send("Add a projector");
    await finish();

    expect(await screen.findByText("Undo unavailable")).toBeTruthy();
    expect(undoButtons()).toHaveLength(0);
  });

  it("offers no Undo while a later reply is still running", async () => {
    render(<AIChatView />);
    await send("Add a projector");
    await finish();
    await waitFor(() => expect(undoButtons()).toHaveLength(1));
    await send("Now a display");

    expect(undoButtons()).toHaveLength(0);
    expect(screen.queryByText("Revert all")).toBeNull();

    await finish();
    await waitFor(() => expect(undoButtons()).toHaveLength(2));
    expect(screen.getByText("Revert all")).toBeTruthy();
  });
});
