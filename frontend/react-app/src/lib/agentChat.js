// Client for the agent endpoint POST /api/agent/chat (Server-Sent Events).
// Request: schemas/interfaces/chat-request.schema.json
// Events:  schemas/interfaces/sse-events.schema.json
//
// EventSource only supports GET, so the stream is read with fetch().

const AGENT_URL = (
  import.meta.env.VITE_AGENT_URL ?? 'http://localhost:8000'
).replace(/\/$/, '');

export const CHAT_ENDPOINT = `${AGENT_URL}/api/agent/chat`;

// Thrown when the agent cannot be reached (status 0), answers with an HTTP
// error, or the connection drops while streaming.
export class AgentUnavailableError extends Error {
  constructor(status, options) {
    super(`Agent unavailable (status ${status})`, options);
    this.name = 'AgentUnavailableError';
    this.status = status;
  }
}

export function newSessionId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

// The map is not wired to app state yet, so the context describes "no map
// view": the world bbox is what the agent treats as "no area selected".
export function buildContext() {
  return {
    bbox: [-180, -90, 180, 90],
    zoom: 0,
    layers: [],
    datasets: [],
    selected: [],
    filters: {},
    datetime: null,
  };
}

function parseBlock(block) {
  let event = 'message';
  const data = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:'))
      data.push(line.slice(5).replace(/^ /, ''));
  }
  if (data.length === 0) return null;
  try {
    return { event, data: JSON.parse(data.join('\n')) };
  } catch {
    return null;
  }
}

async function* readEvents(body, signal) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      let chunk;
      try {
        chunk = await reader.read();
      } catch (err) {
        if (signal?.aborted) throw err;
        throw new AgentUnavailableError(0, { cause: err });
      }
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      buffer = buffer.replace(/\r\n/g, '\n');
      let end;
      while ((end = buffer.indexOf('\n\n')) !== -1) {
        const parsed = parseBlock(buffer.slice(0, end));
        buffer = buffer.slice(end + 2);
        if (parsed) yield parsed;
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

/**
 * Sends one question and yields the agent's SSE events as { event, data }.
 * Throws AgentUnavailableError if the agent is unreachable or the stream breaks.
 */
export async function* streamAgentChat(
  { sessionId, message, lang = 'de', context = buildContext() },
  signal,
) {
  let response;
  try {
    response = await fetch(CHAT_ENDPOINT, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify({
        session_id: sessionId,
        message,
        lang,
        context,
      }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new AgentUnavailableError(0, { cause: err });
  }
  if (!response.ok || !response.body) {
    throw new AgentUnavailableError(response.status);
  }
  yield* readEvents(response.body, signal);
}
