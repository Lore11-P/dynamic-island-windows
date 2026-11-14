const ENDPOINT = "http://127.0.0.1:8765/downloads";
const POLL_MS = 500;
const ALARM = "dynamic-island-tick";

let timer = null;

function toItem(download) {
  const path = download.filename || "";
  const name = path.split(/[\\/]/).pop() || "Download";
  return {
    id: String(download.id),
    name,
    path,
    bytes: Math.max(0, download.bytesReceived || 0),
    total: Math.max(0, download.totalBytes || 0),
    paused: Boolean(download.paused),
  };
}

async function push() {
  let items = [];
  try {
    const list = await chrome.downloads.search({ state: "in_progress" });
    items = list.map(toItem);
  } catch (error) {
    items = [];
  }
  try {
    await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, at: Date.now() }),
    });
  } catch (error) {
    // Dynamic Island is not running; the next tick will retry.
  }
  return items.length;
}

async function tick() {
  const active = await push();
  if (active === 0) {
    stopPolling();
  }
}

function startPolling() {
  if (timer === null) {
    timer = setInterval(tick, POLL_MS);
  }
}

function stopPolling() {
  if (timer !== null) {
    clearInterval(timer);
    timer = null;
  }
}

chrome.downloads.onCreated.addListener(() => {
  startPolling();
  tick();
});

chrome.downloads.onChanged.addListener(() => {
  startPolling();
  tick();
});

chrome.alarms.create(ALARM, { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== ALARM) {
    return;
  }
  startPolling();
  tick();
});

chrome.runtime.onStartup.addListener(() => {
  startPolling();
  tick();
});

chrome.runtime.onInstalled.addListener(() => {
  startPolling();
  tick();
});

startPolling();
tick();
