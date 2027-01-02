const TIMEOUT_MS = 5000;

/** The backend answered with an error status. */
export class ApiError extends Error {
  constructor(path, status, detail) {
    // Structural validation errors arrive as a list, which is not meant for display.
    super(typeof detail === "string" ? detail : `${path} returned HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    /** What the backend said, which may be more than a text. */
    this.detail = detail;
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

async function getJson(path, signals = [], timeout = TIMEOUT_MS) {
  const signal = AbortSignal.any([...signals, AbortSignal.timeout(timeout)]);
  const response = await request(path, { signal });
  return response.json();
}

export const getHealth = () => getJson("/api/health");
export const getDevices = () => getJson("/api/devices");

/** Recent requests; `filters` are the parameters of the API. */
export const getActivity = (filters, signal) =>
  getJson(`/api/activity?${new URLSearchParams(filters)}`, signal ? [signal] : []);

/** What a device just did, latest first. Nothing that was said. */
export const getDeviceEvents = (id) => getJson(`/api/devices/${encodeURIComponent(id)}/events`);

/** The live trace of voice turns. It holds what was said, so do not keep it. */
export const getVoiceTrace = () => getJson("/api/voice/trace");

/** Whether voice turns are stored on the disk, and how much there is. */
export const getDiagnostics = () => getJson("/api/voice/diagnostics");

/** Stored voice turns without what was said; `filters` are the parameters of the API. */
export const getStoredTurns = (filters) =>
  // Nexus may have to read all of them from a slow disk.
  getJson(`/api/voice/turns?${new URLSearchParams(filters)}`, [], TIMEOUT_MS * 3);

/** One stored turn. It holds what was said, so do not keep it. */
export const getStoredTurn = (id) => getJson(`/api/voice/turns/${id}`, [], TIMEOUT_MS * 3);

/** The model calls of one request, with everything that was said. Do not keep it. */
export const getInspectedRun = (id) => getJson(`/api/inference/runs/${id}`, [], TIMEOUT_MS * 3);

export async function clearDiagnostics() {
  // Nexus waits for its disk for up to 10 s.
  const signal = AbortSignal.timeout(TIMEOUT_MS * 3);
  return (await request("/api/voice/diagnostics/clear", { method: "POST", signal })).json();
}

async function changeVoiceTrace(action) {
  const signal = AbortSignal.timeout(TIMEOUT_MS);
  return (await request(`/api/voice/trace/${action}`, { method: "POST", signal })).json();
}

export const startVoiceTrace = () => changeVoiceTrace("start");
export const stopVoiceTrace = () => changeVoiceTrace("stop");

/** The saved and the active settings. Only on the computer that runs Nexus. */
export const getSettings = () => getJson("/api/settings");
export const getVoices = () => getJson("/api/settings/voices");

async function sendSettings(path, method, body, timeout = TIMEOUT_MS * 3) {
  const response = await request(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(timeout),
  });
  return response.json();
}

/** Save `changes`, by path; `file` is the version on which they are based. */
export const saveSettings = (file, changes, reload) =>
  sendSettings("/api/settings", "PATCH", { file, changes, reload });

/** Activate what is saved, as far as that is possible without a restart. */
export const reloadSettings = (file) => sendSettings("/api/settings/reload", "POST", { file });

/** The file that would be written for the last call of a tool. Nothing is written. */
export const previewFixture = (call, name) =>
  sendSettings("/api/lab/fixtures/preview", "POST", { call, name });

/** Write it. `checksum` is that of the content that the person has read. */
export const saveFixture = (call, name, checksum) =>
  sendSettings("/api/lab/fixtures", "POST", { call, name, checksum });

/** The MCP servers that are active, and whether the file says something else. Contacts none. */
export const getMcpServers = () => getJson("/api/mcp");

const mcpServer = (name) => `/api/mcp/servers/${encodeURIComponent(name)}`;

/** In each of these, `file` is the version of the file that the person has seen. */
export const addMcpServer = (file, name, entry) =>
  sendSettings("/api/mcp/servers", "POST", { file, name, ...entry });
export const editMcpServer = (file, name, entry) =>
  sendSettings(mcpServer(name), "PATCH", { file, ...entry });
export const deleteMcpServer = (file, name) => sendSettings(mcpServer(name), "DELETE", { file });

/** `origin` and `variable` are what the person has confirmed, and Nexus compares them. */
export const enableMcpServer = (file, name, origin, variable) =>
  sendSettings(`${mcpServer(name)}/enable`, "POST", { file, origin, api_key_env: variable });
/** Works in every state of the file, so it names no version of it. */
export const disableMcpServer = (name) => sendSettings(`${mcpServer(name)}/disable`, "POST", {});

/** **Contacts the server.** `seconds` are its own time limits; how it went is in the answer. */
export const discoverMcpTools = (name, seconds) =>
  sendSettings(`${mcpServer(name)}/discover`, "POST", {}, seconds * 1000 + TIMEOUT_MS * 2);

/** The tools of the last discovery, with the texts of the server. */
export const getMcpTools = (name) => getJson(`${mcpServer(name)}/tools`, [], TIMEOUT_MS * 3);

/** Permit a tool for an agent, by the fingerprint of what was read. `null` withdraws it, also for the voice. */
export const permitMcpTool = (file, name, tool, fingerprint, voice = false) =>
  sendSettings(`${mcpServer(name)}/permissions`, "POST", { file, tool, fingerprint, voice });

/** What one call of a tool uses. `null`: no longer configured, which is not 0. */
export const setMcpCredits = (file, name, tool, credits) =>
  sendSettings(`${mcpServer(name)}/credits`, "POST", { file, tool, credits });

/** Use the file as an editor has written it. `confirmed` has the associations by server. */
export const activateMcpFile = (file, confirmed) =>
  sendSettings("/api/mcp/activate", "POST", { file, confirmed });

/** Speak a sentence with `voice`, and return the audio. Nothing is saved. */
export async function previewVoice(voice) {
  const response = await request("/api/settings/voice-preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(voice),
    // The time limit of the service is at most 60 s.
    signal: AbortSignal.timeout(65_000),
  });
  return response.arrayBuffer();
}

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

/** **Calls a tool of a server.** `body` is JSON as text, so that no number is changed on the way. */
export async function* runToolCall(body, signal) {
  const response = await request("/api/lab/tool-call", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    signal,
  });
  yield* readJsonLines(response.body);
}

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
