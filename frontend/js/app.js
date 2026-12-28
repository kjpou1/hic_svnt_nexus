import { getDevices, getHealth } from "./shared/api.js";
import { markDevicesUnknown, renderDevices } from "./overview/devices.js";
import { showLabDevices } from "./lab/lab.js";
import { describe, setStatus, setText } from "./shared/dom.js";

const POLL_INTERVAL_MS = 2000;
const VIEWS = { chat: "Chat", overview: "Overview", activity: "Activity", lab: "Lab", settings: "Settings" };

const sidebar = document.getElementById("sidebar");
const backendStatus = document.getElementById("backend-status");
const backendNotice = document.getElementById("backend-notice");
const summary = document.getElementById("summary");

// Navigation. The address holds the page, so back and reload work.

function showView() {
  const target = location.hash.slice(1);
  const view = target.startsWith("device-") ? "overview" : target in VIEWS ? target : "chat";
  for (const name of Object.keys(VIEWS)) {
    document.getElementById(`view-${name}`).hidden = name !== view;
    const link = document.querySelector(`[data-view-link="${name}"]`);
    if (name === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${VIEWS[view]} · Hic Svnt Nexus`;
  // The browser could not scroll to it while the page was hidden.
  if (view !== target) document.getElementById(target)?.scrollIntoView();
}

const closeSidebar = () => {
  if (sidebar.matches(":popover-open")) sidebar.hidePopover();
};

addEventListener("hashchange", showView);
sidebar.addEventListener("click", ({ target }) => {
  if (target.closest("a, button")) closeSidebar();
});
matchMedia("(min-width: 56rem)").addEventListener("change", closeSidebar);
showView();

// Status

function formatUptime(startedAt) {
  const minutes = Math.floor((Date.now() - new Date(startedAt)) / 60000);
  if (minutes < 1) return "Under 1 min";
  const [days, hours] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24];
  if (days) return `${days} d ${hours} h`;
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}

let renderedSummary = "";

function renderSummary(entries) {
  const serialized = JSON.stringify(entries);
  if (serialized === renderedSummary) return;
  renderedSummary = serialized;
  summary.replaceChildren();
  describe(summary, entries);
}

async function refresh() {
  let health, devices;
  try {
    [health, devices] = await Promise.all([getHealth(), getDevices()]);
  } catch (error) {
    console.warn("Status is unavailable:", error);
    setStatus(backendStatus, "Unavailable", "bad");
    setText(backendNotice, "The Nexus backend cannot be reached. Trying again every few seconds.");
    backendNotice.hidden = false;
    renderSummary([["Backend", "Unavailable"]]);
    markDevicesUnknown();
    showLabDevices(null);
    return;
  }
  setStatus(backendStatus, "Online", "good");
  backendNotice.hidden = true;
  renderSummary([
    ["Backend", "Online"],
    ["Running for", health.started_at ? formatUptime(health.started_at) : "Not started"],
    ["Started", health.started_at ? new Date(health.started_at).toLocaleString() : "Not started"],
    ["Devices online", `${health.devices.connected} of ${health.devices.configured}`],
    ["Version", health.version],
  ]);
  renderDevices(devices);
  showLabDevices(devices);
}

async function poll() {
  await refresh();
  setTimeout(poll, POLL_INTERVAL_MS);
}

poll();
