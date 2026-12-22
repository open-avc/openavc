import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StreamCallbacks } from "../api/cloudClient";

// A reply that ends part way: its changes are already in the project, so what
// it did and its Undo stay, and the next message goes on in its conversation.

const cloud = vi.hoisted(() => ({ streamChatMessage: vi.fn(), listConversations: vi.fn(async () => []) }));
vi.mock("../api/cloudClient", () => cloud);
vi.mock("../api/restClient", () => ({ getProject: vi.fn(), saveProject: vi.fn(), reloadProject: vi.fn() }));

const { useAIChatStore } = await import("./aiChatStore");
const { STOPPED } = await import("./interruptedReply");
const store = () => useAIChatStore.getState();

/** Send a message and hand back its stream's callbacks. */
function send(): StreamCallbacks {
  store().sendMessage("Add a projector", "sys-1", { name: "before" });
  return cloud.streamChatMessage.mock.lastCall![1];
}

function addDevice(stream: StreamCallbacks) {
  stream.onToolUseStart!("t1", "add_device");
  stream.onToolResult!({ id: "t1", name: "add_device", input: {}, success: true, summary: "", duration_ms: 5 });
}

beforeEach(() => {
  cloud.streamChatMessage.mockReset().mockImplementation(() => new AbortController());
  useAIChatStore.setState({ messages: [], sending: false, undoStack: [], activeConversationId: null });
});

describe("a reply that ends part way", () => {
  it("keeps what it did, and its Undo, when it fails", () => {
    const stream = send();
    addDevice(stream);
    stream.onError!("Request timed out.");

    const [asked, reply] = store().messages;
    expect(asked.failed).toBeUndefined();
    expect(reply).toMatchObject({ streaming: false, interrupted: "Request timed out." });
    expect(reply.contentBlocks).toHaveLength(1);
    expect(store().undoStack.map((e) => e.messageId)).toEqual([reply.id]);
    expect(store().sending).toBe(false);
  });

  it("marks the prompt as not sent, with nothing to undo, when it had not begun", () => {
    send().onError!("Request timed out.");
    expect(store().messages).toHaveLength(1);
    expect(store().messages[0]).toMatchObject({ role: "user", failed: "Request timed out." });
    expect(store().undoStack).toEqual([]);
  });

  it("says it was stopped, and that a call still running did not report back", () => {
    const stream = send();
    addDevice(stream);
    stream.onToolUseStart!("t2", "start_discovery_scan");
    store().stopGeneration();

    const reply = store().messages[1];
    expect(reply.interrupted).toBe(STOPPED);
    expect(reply.contentBlocks!.map((b) => b.type === "tool" && b.toolCall.status)).toEqual(["success", "stopped"]);
    expect(store().undoStack).toHaveLength(1);
  });

  it("leaves the next message in the same conversation", () => {
    send().onStatus!("thinking", "conv-1");
    store().stopGeneration();
    send();
    expect(cloud.streamChatMessage.mock.lastCall![0].conversation_id).toBe("conv-1");
  });

  it("starts a new conversation as before when the cloud names none", () => {
    send().onStatus!("thinking");
    expect(store().activeConversationId).toBeNull();
  });
});
