const TIMEOUT_MS = 5000;

async function getJson(path) {
  const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(TIMEOUT_MS) });
  if (!response.ok) {
    throw new Error(`${path} returned HTTP ${response.status}`);
  }
  return response.json();
}

export const getHealth = () => getJson("/api/health");
export const getDevices = () => getJson("/api/devices");
