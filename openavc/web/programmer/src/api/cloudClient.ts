/**
 * AI API client — communicates with the local server's AI proxy endpoints.
 *
 * The local server proxies requests to the cloud using system-level HMAC auth
 * (established during pairing). No separate cloud login is needed.
 */

import { aiMessageForStatus } from "./aiErrors";

// Derive API base path so tunneled remote access works.
function getBasePath(): string {
  const pathParts = window.location.pathname.split("/programmer");
  const prefix = pathParts[0] || "";
  return `${prefix}/api/ai`;
}
const AI_BASE = getBasePath();

async function aiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${AI_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`AI API ${res.status}: ${body}`);
  }

  // Handle 204 No Content (e.g., DELETE responses)
  if (res.status === 204) {
    return undefined as T;
  }

  // Handle other non-JSON responses
  const contentType = res.headers.get("content-type");
  if (!contentType || !contentType.includes("application/json")) {
    return undefined as T;
  }
  return res.json();
}

// --- AI status ---

export interface AIStatus {
  available: boolean;
  // What is in the way, so the pane can say the right thing rather than
  // telling somebody who paired an hour ago to pair their system.
  // `outdated`: the system is behind the release the assistant needs, which
  // `needs_release` names.
  state?: "available" | "unpaired" | "disconnected" | "unavailable" | "outdated";
  reason?: string;
  needs_release?: string;
}

export async function getAIStatus(): Promise<AIStatus> {
  return aiRequest<AIStatus>("/status");
}

// --- AI Chat API ---

export interface ChatRequest {
  message: string;
  conversation_id?: string;
  system_id?: string;
}

export interface ChatResponse {
  conversation_id: string;
  message: string;
  input_tokens: number;
  output_tokens: number;
  tool_calls: { id: string; name: string; input: Record<string, unknown> }[] | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  system_id: string | null;
  message_count: number;
  total_input_tokens: number;
  total_output_tokens: number;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  role: string;
  content: string;
  input_tokens: number;
  output_tokens: number;
  tool_calls: Record<string, unknown> | null;
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
}

export interface AIUsage {
  requests_used: number;
  requests_limit: number | null;
  requests_remaining: number | null;
  current_period_start: string;
  current_period_end: string;
}

export async function sendChatMessage(req: ChatRequest): Promise<ChatResponse> {
  return aiRequest<ChatResponse>("/chat", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

// --- SSE streaming chat ---

export interface StreamCallbacks {
  /** The first status of a reply also names the conversation it is in. */
  onStatus?: (phase: string, conversationId?: string) => void;
  onTextDelta?: (text: string) => void;
  onToolUseStart?: (id: string, name: string) => void;
  onToolResult?: (data: {
    id: string;
    name: string;
    input: Record<string, unknown>;
    success: boolean;
    summary: string;
    duration_ms: number;
  }) => void;
  onRound?: (current: number, max: number) => void;
  onDone?: (data: {
    conversation_id: string;
    message: string;
    input_tokens: number;
    output_tokens: number;
    tool_calls: { id: string; name: string; input: Record<string, unknown> }[] | null;
    suggestions?: string[];
    title?: string;
  }) => void;
  /** A refusal for the system's release also names the release to install. */
  onError?: (message: string, needsRelease?: string) => void;
}

/** One SSE message's event name and data line, or null when it lacks either. */
function readSseEvent(part: string): { type: string; data: string } | null {
  let type = "";
  let data = "";
  for (const line of part.split("\n")) {
    if (line.startsWith("event: ")) {
      type = line.slice(7);
    } else if (line.startsWith("data: ")) {
      data = line.slice(6);
    }
  }
  return type && data ? { type, data } : null;
}

/** The events that end the stream. */
const ENDING_EVENTS = new Set(["done", "error"]);

/** Each event's callback, handed the event's parsed JSON. */
// The event's JSON, read per type.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Deliver = (data: any, callbacks: StreamCallbacks) => void;
const DELIVER: Record<string, Deliver> = {
  status: (data, c) => c.onStatus?.(data.phase, textOrNone(data.conversation_id)),
  text_delta: (data, c) => c.onTextDelta?.(data.text),
  tool_use_start: (data, c) => c.onToolUseStart?.(data.id, data.name),
  tool_result: (data, c) => c.onToolResult?.(data),
  round: (data, c) => c.onRound?.(data.current, data.max),
  done: (data, c) => c.onDone?.(data),
  error: (data, c) => c.onError?.(data.message || "Unknown error", textOrNone(data.needs_release)),
};

/** A field an event may leave out (an older cloud does). */
function textOrNone(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

/** Hand one parsed event to its callback; an event no callback takes is skipped. */
function deliverEvent(type: string, data: unknown, callbacks: StreamCallbacks): void {
  if (Object.prototype.hasOwnProperty.call(DELIVER, type)) DELIVER[type](data, callbacks);
}

/**
 * Stream a chat message via SSE. Returns an AbortController to cancel.
 */
export function streamChatMessage(
  req: ChatRequest,
  callbacks: StreamCallbacks,
): AbortController {
  const controller = new AbortController();

  // Inactivity timeout: if no events arrive for 120s, abort the stream.
  // This catches stalled connections where the server stops sending but
  // doesn't close the connection.
  const INACTIVITY_TIMEOUT_MS = 120_000;
  let inactivityTimer: ReturnType<typeof setTimeout> | null = null;

  function resetInactivityTimer() {
    if (inactivityTimer) clearTimeout(inactivityTimer);
    inactivityTimer = setTimeout(() => {
      if (!controller.signal.aborted) {
        controller.abort();
        callbacks.onError?.("Request timed out. The AI assistant did not respond. Please try again.");
      }
    }, INACTIVITY_TIMEOUT_MS);
  }

  function clearInactivityTimer() {
    if (inactivityTimer) {
      clearTimeout(inactivityTimer);
      inactivityTimer = null;
    }
  }

  (async () => {
    let receivedDoneOrError = false;
    resetInactivityTimer();

    try {
      const res = await fetch(`${AI_BASE}/chat?stream=true`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
        },
        body: JSON.stringify(req),
        signal: controller.signal,
      });

      if (!res.ok) {
        clearInactivityTimer();
        const body = await res.text();
        receivedDoneOrError = true;
        callbacks.onError?.(
          aiMessageForStatus(res.status, body, `AI API ${res.status}: ${body}`)
        );
        return;
      }

      // Parse SSE stream
      const reader = res.body?.getReader();
      if (!reader) {
        clearInactivityTimer();
        receivedDoneOrError = true;
        callbacks.onError?.("No response body");
        return;
      }

      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        resetInactivityTimer();
        buffer += decoder.decode(value, { stream: true });

        // Process complete SSE messages (separated by double newlines)
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";

        for (const part of parts) {
          const event = readSseEvent(part);
          if (!event) continue;
          try {
            const data = JSON.parse(event.data);
            if (ENDING_EVENTS.has(event.type)) receivedDoneOrError = true;
            deliverEvent(event.type, data, callbacks);
          } catch {
            // Skip malformed JSON
          }
        }
      }
    } catch (err) {
      clearInactivityTimer();
      if (controller.signal.aborted) return; // User cancelled (or inactivity timeout)
      receivedDoneOrError = true;
      callbacks.onError?.(String(err));
    } finally {
      clearInactivityTimer();
      // Safety net: if the stream ended without a done or error event,
      // fire onError so the UI doesn't stay stuck in "sending" state.
      if (!receivedDoneOrError && !controller.signal.aborted) {
        callbacks.onError?.("Connection lost. Please try again.");
      }
    }
  })();

  return controller;
}

export async function listConversations(): Promise<ConversationSummary[]> {
  return aiRequest<ConversationSummary[]>("/conversations");
}

export async function getConversation(id: string): Promise<ConversationDetail> {
  return aiRequest<ConversationDetail>(`/conversations/${id}`);
}

export async function deleteConversation(id: string): Promise<void> {
  await aiRequest(`/conversations/${id}`, { method: "DELETE" });
}

export async function getAIUsage(): Promise<AIUsage> {
  return aiRequest<AIUsage>("/usage");
}
