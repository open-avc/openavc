/**
 * AI Chat store — manages conversations, messages, streaming state, and undo.
 */

import { create } from "zustand";
import * as cloud from "../api/cloudClient";
import { friendlyAIError } from "../api/aiErrors";
import { parseApiError } from "../api/errors";
import { messagesFromConversation } from "./aiChatHistory";

// Optimistic message ids. Date.now() alone collides when two sends land in
// the same millisecond (the pre-send project snapshot await leaves a window
// where a second Enter isn't blocked) — a collision makes both assistant
// bubbles receive the same stream deltas. The counter keeps every id unique.
let localIdCounter = 0;
const localMessageId = (prefix: string) => `${prefix}_${Date.now()}_${++localIdCounter}`;

export interface LiveToolCall {
  id: string;
  name: string;
  input?: Record<string, unknown>;
  // "stopped": it was still running when the reply ended, so whether it
  // finished is not known.
  status: "running" | "success" | "error" | "stopped";
  summary?: string;
  durationMs?: number;
}

export type ContentBlock =
  | { type: "text"; text: string }
  | { type: "tool"; toolCall: LiveToolCall };

export interface Message {
  id: string;
  role: "user" | "assistant" | "tool_use" | "tool_result";
  content: string;
  toolCalls?: { id: string; name: string; input: Record<string, unknown> }[] | null;
  createdAt: string;
  // Streaming fields
  streaming?: boolean;
  liveToolCalls?: LiveToolCall[];
  contentBlocks?: ContentBlock[];
  inputTokens?: number;
  outputTokens?: number;
  // True when the pre-send project snapshot couldn't be captured, so this
  // response's edits can't be rolled back — surfaced in the message footer.
  undoUnavailable?: boolean;
  // Set on a user message that never reached the assistant, to the reason it
  // didn't. The message stays in the transcript rather than being deleted:
  // what someone typed is theirs, and a prompt that took two minutes to write
  // should not be destroyed by a timeout that took thirty seconds to happen.
  failed?: string;
  // Set on a reply that ended part way, to why. What it did stays drawn, with
  // its Undo: the changes it had made are in the project.
  interrupted?: string;
}

/** What a reply ended by the Stop button says. */
export const STOPPED = "Stopped.";

/** Whether a reply had said or done anything. */
const hasBegun = (m: Message) => (m.contentBlocks?.length ?? 0) > 0;

/** A reply that ended part way, for ``why``, with what it had said and done. */
function endedEarly(m: Message, why: string): Message {
  return {
    ...m,
    streaming: false,
    interrupted: why,
    liveToolCalls: undefined,
    contentBlocks: m.contentBlocks?.map((b) =>
      b.type === "tool" && b.toolCall.status === "running"
        ? { type: "tool" as const, toolCall: { ...b.toolCall, status: "stopped" as const } }
        : b
    ),
  };
}

/** The transcript and undo entries after a send failed with ``message``.
 *
 *  A reply that had begun is kept, marked with why it ended, and its undo
 *  entry with it. One that had not goes, with its undo entry (a phantom one
 *  inflates "Revert all"), and the prompt stays, marked as not sent: the
 *  textarea cleared on send, so it is the only copy left to retry from. */
function afterFailure(
  s: Pick<AIChatStore, "messages" | "undoStack">, userId: string, assistantId: string, message: string,
): Pick<AIChatStore, "messages" | "undoStack"> {
  const reply = s.messages.find((m) => m.id === assistantId);
  if (reply && hasBegun(reply)) {
    return {
      messages: s.messages.map((m) => (m.id === assistantId ? endedEarly(m, message) : m)),
      undoStack: s.undoStack,
    };
  }
  return {
    messages: s.messages
      .filter((m) => m.id !== assistantId)
      .map((m) => (m.id === userId ? { ...m, failed: message } : m)),
    undoStack: s.undoStack.filter((e) => e.messageId !== assistantId),
  };
}

interface AIChatStore {
  // Whether the assistant can actually answer, which is not the same question
  // as whether the cloud connection is up: the assistant can be paused on an
  // account, or past a free account's allowance, over a healthy connection.
  available: boolean;
  unavailableReason: string;
  // What is in the way, so the pane can pick copy without reading the sentence.
  unavailableState: "unpaired" | "disconnected" | "unavailable" | "outdated";
  // The release to install, while `outdated`; "" otherwise.
  neededRelease: string;

  // Conversations
  conversations: cloud.ConversationSummary[];
  activeConversationId: string | null;
  messages: Message[];

  // State
  loading: boolean;
  sending: boolean;
  error: string | null;

  // Streaming
  streamingAbort: AbortController | null;
  streamingPhase: string | null; // "thinking", "writing", tool name, etc.
  currentRound: { current: number; max: number } | null;

  // Suggestions
  suggestions: string[];

  // Undo
  undoStack: { messageId: string; snapshot: unknown }[];

  // Actions
  checkAvailability: () => Promise<void>;
  loadConversations: () => Promise<void>;
  selectConversation: (id: string) => Promise<void>;
  newConversation: () => void;
  deleteConversation: (id: string) => Promise<void>;
  sendMessage: (text: string, systemId?: string, snapshot?: unknown) => void;
  discardMessage: (messageId: string) => void;
  stopGeneration: () => void;
  setError: (error: string | null) => void;
  pushSnapshot: (messageId: string, snapshot: unknown) => void;
  undoMessage: (messageId: string) => Promise<void>;
  revertAll: () => Promise<void>;
}

export const useAIChatStore = create<AIChatStore>((set, get) => ({
  available: false,
  unavailableReason: "Checking...",
  unavailableState: "unpaired",
  neededRelease: "",
  conversations: [],
  activeConversationId: null,
  messages: [],
  loading: false,
  sending: false,
  error: null,
  streamingAbort: null,
  streamingPhase: null,
  currentRound: null,
  suggestions: [],
  undoStack: [],

  checkAvailability: async () => {
    try {
      const status = await cloud.getAIStatus();
      const state = status.state ?? (status.available ? "available" : "unpaired");
      set({
        available: status.available,
        unavailableReason: status.reason || "",
        unavailableState: state === "available" ? "unpaired" : state,
        neededRelease: state === "outdated" ? status.needs_release ?? "" : "",
      });
    } catch {
      set({
        available: false,
        unavailableReason: "Could not check AI status",
        unavailableState: "disconnected",
        neededRelease: "",
      });
    }
  },

  loadConversations: async () => {
    set({ loading: true, error: null });
    try {
      const conversations = await cloud.listConversations();
      set({ conversations, loading: false });
    } catch (e) {
      set({ error: friendlyAIError(e, "Couldn't load conversations."), loading: false });
    }
  },

  selectConversation: async (id: string) => {
    set({ loading: true, error: null, activeConversationId: id, undoStack: [] });
    try {
      const detail = await cloud.getConversation(id);
      set({ messages: messagesFromConversation(detail.messages), loading: false });
    } catch (e) {
      set({ error: friendlyAIError(e, "Couldn't load this conversation."), loading: false });
    }
  },

  newConversation: () => {
    set({ activeConversationId: null, messages: [], undoStack: [] });
  },

  deleteConversation: async (id: string) => {
    try {
      await cloud.deleteConversation(id);
      const { conversations, activeConversationId } = get();
      set({
        conversations: conversations.filter((c) => c.id !== id),
        ...(activeConversationId === id
          ? { activeConversationId: null, messages: [], undoStack: [] }
          : {}),
      });
    } catch (e) {
      set({ error: friendlyAIError(e, "Couldn't delete the conversation.") });
    }
  },

  sendMessage: (text: string, systemId?: string, snapshot?: unknown) => {
    const { activeConversationId: convId, sending } = get();
    // A second send fired during the pre-send snapshot await would race the
    // first (the input only disables once sending flips); drop it here.
    if (sending) return;

    // Add user message optimistically
    const userMsg: Message = {
      id: localMessageId("temp"),
      role: "user",
      content: text,
      createdAt: new Date().toISOString(),
    };

    // Add placeholder assistant message for streaming. handleSend always
    // attempts a project snapshot first; a falsy snapshot here means that
    // capture failed, so this response's edits can't be rolled back — flag
    // it so the footer tells the user instead of silently dropping undo.
    const assistantMsg: Message = {
      id: localMessageId("stream"),
      role: "assistant",
      content: "",
      createdAt: new Date().toISOString(),
      streaming: true,
      liveToolCalls: [],
      undoUnavailable: !snapshot,
    };

    const assistantId = assistantMsg.id;

    set((s) => {
      const undoStack = snapshot
        ? [...s.undoStack, { messageId: assistantId, snapshot }].slice(-10)
        : s.undoStack;
      return {
        messages: [...s.messages, userMsg, assistantMsg],
        sending: true,
        error: null,
        streamingPhase: "thinking",
        currentRound: null,
        suggestions: [],
        undoStack,
      };
    });

    // For new conversations, refresh the sidebar once streaming starts
    // so the conversation appears immediately (not after the full response).
    let refreshedList = !!convId; // Skip if resuming an existing conversation

    const controller = cloud.streamChatMessage(
      {
        message: text,
        conversation_id: convId || undefined,
        system_id: systemId,
      },
      {
        onStatus: (phase, conversationId) => {
          // Known from the reply's start, so a reply that is stopped or fails
          // leaves the next message in the same conversation.
          set(conversationId
            ? { streamingPhase: phase, activeConversationId: conversationId }
            : { streamingPhase: phase });
          // Refresh conversation list on first event for new conversations
          if (!refreshedList) {
            refreshedList = true;
            cloud.listConversations().then((convs) => set({ conversations: convs })).catch(() => {});
          }
        },

        onTextDelta: (deltaText) => {
          set((s) => ({
            streamingPhase: "writing",
            messages: s.messages.map((m) => {
              if (m.id !== assistantId) return m;
              const blocks = [...(m.contentBlocks || [])];
              const last = blocks[blocks.length - 1];
              if (last && last.type === "text") {
                blocks[blocks.length - 1] = { type: "text", text: last.text + deltaText };
              } else {
                blocks.push({ type: "text", text: deltaText });
              }
              return { ...m, content: m.content + deltaText, contentBlocks: blocks };
            }),
          }));
        },

        onToolUseStart: (id, name) => {
          set((s) => ({
            streamingPhase: name,
            messages: s.messages.map((m) => {
              if (m.id !== assistantId) return m;
              const tc: LiveToolCall = { id, name, status: "running" as const };
              const blocks = [...(m.contentBlocks || []), { type: "tool" as const, toolCall: tc }];
              return {
                ...m,
                liveToolCalls: [...(m.liveToolCalls || []), tc],
                contentBlocks: blocks,
              };
            }),
          }));
        },

        onToolResult: (data) => {
          set((s) => ({
            messages: s.messages.map((m) => {
              if (m.id !== assistantId) return m;
              const updateTc = (tc: LiveToolCall): LiveToolCall =>
                tc.id === data.id
                  ? { ...tc, input: data.input, status: (data.success ? "success" : "error") as "success" | "error", summary: data.summary, durationMs: data.duration_ms }
                  : tc;
              return {
                ...m,
                liveToolCalls: (m.liveToolCalls || []).map(updateTc),
                contentBlocks: (m.contentBlocks || []).map((b) =>
                  b.type === "tool" && b.toolCall.id === data.id
                    ? { type: "tool" as const, toolCall: updateTc(b.toolCall) }
                    : b
                ),
              };
            }),
          }));
        },

        onRound: (current, max) => {
          set({ currentRound: { current, max } });
        },

        onDone: (data) => {
          // Finalize the assistant message — keep interleaved content blocks
          set((s) => ({
            sending: false,
            streamingAbort: null,
            streamingPhase: null,
            currentRound: null,
            activeConversationId: data.conversation_id,
            suggestions: data.suggestions || [],
            messages: s.messages.map((m) => {
              if (m.id !== assistantId) return m;
              // Update tool calls in blocks with final data from done event
              let blocks = m.contentBlocks;
              if (blocks && data.tool_calls) {
                const tcMap = new Map(
                  (data.tool_calls as { id: string; name: string; input: Record<string, unknown> }[])
                    .map((tc) => [tc.id, tc])
                );
                blocks = blocks.map((b) => {
                  if (b.type !== "tool") return b;
                  const final = tcMap.get(b.toolCall.id);
                  if (!final) return b;
                  return { type: "tool" as const, toolCall: { ...b.toolCall, input: final.input } };
                });
              }
              return {
                ...m,
                content: data.message || m.content,
                streaming: false,
                liveToolCalls: undefined,
                toolCalls: data.tool_calls,
                contentBlocks: blocks,
                inputTokens: data.input_tokens,
                outputTokens: data.output_tokens,
              };
            }),
          }));

          // Refresh conversation list
          get().loadConversations();
        },

        onError: (message, needsRelease) => {
          set((s) => ({
            ...afterFailure(s, userMsg.id, assistantId, message),
            sending: false,
            streamingAbort: null,
            streamingPhase: null,
            currentRound: null,
          }));
          // Refused for the system's release (one published while the pane
          // was open): the status says so too, and the pane then shows the
          // update in place of the prompt box.
          if (needsRelease) void get().checkAvailability();
        },
      },
    );

    set({ streamingAbort: controller });
  },

  discardMessage: (messageId) => {
    set((s) => ({ messages: s.messages.filter((m) => m.id !== messageId) }));
  },

  stopGeneration: () => {
    const { streamingAbort } = get();
    if (streamingAbort) {
      streamingAbort.abort();
    }

    // Finalize any streaming message
    set((s) => ({
      sending: false,
      streamingAbort: null,
      streamingPhase: null,
      currentRound: null,
      messages: s.messages.map((m) => (m.streaming ? endedEarly(m, STOPPED) : m)),
    }));
  },

  setError: (error) => set({ error }),

  pushSnapshot: (messageId, snapshot) => {
    set((s) => {
      const stack = [...s.undoStack, { messageId, snapshot }];
      // Limit to 10 entries
      if (stack.length > 10) stack.shift();
      return { undoStack: stack };
    });
  },

  undoMessage: async (messageId) => {
    const { undoStack } = get();
    const idx = undoStack.findIndex((e) => e.messageId === messageId);
    if (idx < 0) return;

    const entry = undoStack[idx];
    try {
      if (!(await restoreSnapshot(entry.snapshot))) {
        set({ error: RESTORE_STOPPED_AT_UNSAVED });
        return;
      }
      // Remove this entry and all after it from the stack
      // Remove the user+assistant message pair and everything after
      set((s) => ({
        undoStack: s.undoStack.slice(0, idx),
        messages: s.messages.filter((m) => {
          const mIdx = s.messages.indexOf(m);
          // Find the user message that precedes this assistant message
          const assistantIdx = s.messages.findIndex((msg) => msg.id === messageId);
          const userIdx = assistantIdx > 0 ? assistantIdx - 1 : assistantIdx;
          return mIdx < userIdx;
        }),
        suggestions: [],
        error: null,
      }));
    } catch (e) {
      set({ error: `Undo failed: ${parseApiError(e)}` });
    }
  },

  revertAll: async () => {
    const { undoStack } = get();
    if (undoStack.length === 0) return;

    const oldest = undoStack[0];
    try {
      if (!(await restoreSnapshot(oldest.snapshot))) {
        set({ error: RESTORE_STOPPED_AT_UNSAVED });
        return;
      }
      set({ undoStack: [], messages: [], suggestions: [], error: null });
    } catch (e) {
      set({ error: `Revert failed: ${parseApiError(e)}` });
    }
  },
}));

/** What Undo and Revert all say when they stop at an edit the tab has not
 *  saved yet, having written nothing. */
export const RESTORE_STOPPED_AT_UNSAVED =
  "Nothing was undone: the project has a change that is not saved yet. Try again once it has saved.";

/**
 * Write an undo snapshot back as the live project and bring every editor
 * surface along. Answers false, having written nothing, while the tab holds
 * an edit the server does not have yet (store/saveState.ts): the snapshot
 * does not carry it, and the reload after the write would drop it unsaved.
 *
 * The save carries the server's current ETag (fetched just before the write;
 * the editor's own ETag can be stale, since the WS project.reloaded refetch
 * is suppressed while dirty) so a concurrent edit from another session 409s
 * instead of being clobbered. The project store force-reloads after, so the
 * Project editor doesn't keep showing the pre-undo project with a stale
 * ETag. An edit made while the write was on its way is the exception: the
 * reload would drop it, so it is kept, and its own save meets the restored
 * revision as a version conflict, whose banner offers the reload.
 */
async function restoreSnapshot(snapshot: unknown): Promise<boolean> {
  const { getProject, saveProject, reloadProject } = await import("../api/restClient");
  const { useProjectStore } = await import("./projectStore");
  const { holdsUnsavedEdit } = await import("./saveState");
  const current = (await getProject()) as { _etag?: string };
  // Asked after the ETag's read, so an edit made during it stops the write too.
  if (holdsUnsavedEdit(useProjectStore.getState())) return false;
  // Snapshots come from getProject(), which embeds the transport-level
  // _etag marker — don't let it leak into the saved project body.
  const body = { ...(snapshot as Record<string, unknown>) };
  delete body._etag;
  await saveProject(body as unknown as Parameters<typeof saveProject>[0], current._etag);
  await reloadProject();
  if (!holdsUnsavedEdit(useProjectStore.getState())) await useProjectStore.getState().forceReload();
  return true;
}
