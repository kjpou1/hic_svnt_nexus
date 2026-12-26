const TIMEOUT_MS = 5000;

/** The backend answered with an error status. */
export class ApiError extends Error {
  constructor(path, status, detail) {
    // Structural validation errors arrive as a list, which is not meant for display.
    super(typeof detail === "string" ? detail : `${path} returned HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request(path, options) {
  const response = await fetch(path, { cache: "no-store", ...options });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(path, response.status, body?.detail);
  }
  return response;
}

async function getJson(path) {
  const response = await request(path, { signal: AbortSignal.timeout(TIMEOUT_MS) });
  return response.json();
}

export const getHealth = () => getJson("/api/health");
export const getDevices = () => getJson("/api/devices");

/** Start a conversation and return its identifier. */
export async function createConversation(signal) {
  const response = await request("/api/conversations", {
    method: "POST",
    signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
  });
  return (await response.json()).id;
}

/** Send a message and yield the events of its run. Aborting cancels the run. */
export async function* sendMessage(conversationId, text, signal) {
  const path = `/api/conversations/${encodeURIComponent(conversationId)}/messages`;
  const response = await request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal,
  });
  yield* readJsonLines(response.body);
}

/** Yield one value per line, however the network divided the bytes. */
export async function* readJsonLines(stream) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (line.trim()) yield JSON.parse(line);
      }
      if (done) break;
    }
    if (buffer.trim()) throw new Error("the stream ended in the middle of a record");
  } finally {
    // Has no effect at the end of the stream; otherwise closes the request.
    reader.cancel().catch(() => {});
  }
}
