/**
 * What the AI chat keeps of a reply that ended part way: stopped, or failed.
 */

import type { AIChatStore, Message } from "./aiChatStore";

/** What a reply ended by the Stop button says. */
export const STOPPED = "Stopped.";

type Transcript = Pick<AIChatStore, "messages" | "undoStack">;

/** A send that failed: its prompt, the reply it was getting, and the reason. */
interface FailedSend {
  userId: string;
  assistantId: string;
  why: string;
}

/** Whether a reply had said or done anything. */
const hasBegun = (m: Message) => (m.contentBlocks?.length ?? 0) > 0;

/** A reply that ended part way, for ``why``, with what it had said and done. */
export function endedEarly(m: Message, why: string): Message {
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

/** The transcript and undo entries after a send failed.
 *
 *  A reply that had begun is kept, marked with why it ended, and its undo
 *  entry with it. One that had not goes, with its undo entry (a phantom one
 *  inflates "Revert all"), and the prompt stays, marked as not sent: the
 *  textarea cleared on send, so it is the only copy left to retry from. */
export function afterFailure(s: Transcript, { userId, assistantId, why }: FailedSend): Transcript {
  const reply = s.messages.find((m) => m.id === assistantId);
  if (reply && hasBegun(reply)) {
    return {
      messages: s.messages.map((m) => (m.id === assistantId ? endedEarly(m, why) : m)),
      undoStack: s.undoStack,
    };
  }
  return {
    messages: s.messages
      .filter((m) => m.id !== assistantId)
      .map((m) => (m.id === userId ? { ...m, failed: why } : m)),
    undoStack: s.undoStack.filter((e) => e.messageId !== assistantId),
  };
}
