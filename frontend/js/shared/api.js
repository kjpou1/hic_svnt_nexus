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

async function getJson(path, signals = []) {
  const signal = AbortSignal.any([...signals, AbortSignal.timeout(TIMEOUT_MS)]);
  const response = await request(path, { signal });
  return response.json();
}

export const getHealth = () => getJson("/api/health");
export const getDevices = () => getJson("/api/devices");

/** Recent requests; `filters` are the parameters of the API. */
export const getActivity = (filters, signal) =>
  getJson(`/api/activity?${new URLSearchParams(filters)}`, [signal]);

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

/** What experiments with speech services offer, and whether each service is configured. */
export const getSpeechExperiments = () => getJson("/api/lab/speech");

/**
 * Run an experiment of the Lab and yield its events. Aborting ends it. Without a device,
 * it is one with a speech service.
 */
export async function* runExperiment(deviceId, experiment, settings, signal) {
  const subject = deviceId === null ? "speech" : `devices/${encodeURIComponent(deviceId)}`;
  const response = await request(`/api/lab/${subject}/${experiment}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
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
