const browser = globalThis.browser ?? globalThis.chrome;
const CALLBACK_PREFIX =
  "com.google.sso.498579633514-hhlrn8mcjv1427j0s19dgfoe5cqaba4l:/authCallback";

const debugLogs = [];
function log(msg) {
  const entry = `${new Date().toISOString().substring(11, 23)} ${msg}`;
  console.log("[nest-auth]", msg);
  debugLogs.push(entry);
  if (debugLogs.length > 200) debugLogs.shift();
}

function callbackFrom(value) {
  if (typeof value !== "string" || value.length === 0) return null;
  const decoded = decodeURIComponent(value);
  for (const candidate of [value, decoded]) {
    const start = candidate.indexOf(CALLBACK_PREFIX);
    if (start === -1) continue;
    const match = candidate.slice(start).match(/^[^\s'"<>]+/);
    if (match && /(?:\?|&)(?:authorization_)?code=/.test(match[0])) {
      return match[0];
    }
  }
  return null;
}

async function readState() {
  const stored = await browser.storage.session.get({
    callback: null,
    listening: false,
  });
  return stored;
}

async function saveCallback(callback) {
  log(`callback captured (${callback.length} chars)`);
  await browser.storage.session.set({ callback, listening: false });
  browser.action.setBadgeText({ text: "✓" });
  browser.action.setBadgeBackgroundColor({ color: "#4CAF50" });
}

function captureRedirect(details) {
  const callback = callbackFrom(details.redirectUrl) || callbackFrom(details.url);
  if (callback) saveCallback(callback);
}

function captureLocation(details) {
  const location = (details.responseHeaders || []).find(
    (header) => header.name.toLowerCase() === "location"
  );
  const callback = callbackFrom(location?.value) || callbackFrom(details.url);
  if (callback) saveCallback(callback);
}

function captureFailedNavigation(details) {
  const callback = callbackFrom(details.url);
  if (callback) saveCallback(callback);
}

async function startListening() {
  await browser.storage.session.set({ callback: null, listening: true });
  browser.action.setBadgeText({ text: "..." });
  browser.action.setBadgeBackgroundColor({ color: "#FF9800" });

  if (!browser.webRequest.onBeforeRedirect.hasListener(captureRedirect)) {
    browser.webRequest.onBeforeRedirect.addListener(captureRedirect, {
      urls: ["https://accounts.google.com/*"],
    });
  }
  if (!browser.webRequest.onHeadersReceived.hasListener(captureLocation)) {
    const extra = ["responseHeaders"];
    if (typeof browser.runtime.getBrowserInfo !== "function") {
      extra.push("extraHeaders");
    }
    browser.webRequest.onHeadersReceived.addListener(
      captureLocation,
      { urls: ["https://accounts.google.com/*"] },
      extra
    );
  }
  if (!browser.webNavigation.onErrorOccurred.hasListener(captureFailedNavigation)) {
    browser.webNavigation.onErrorOccurred.addListener(captureFailedNavigation);
  }
  log("listening for Google Home callback");
}

async function stopListening() {
  const state = await readState();
  await browser.storage.session.set({ ...state, listening: false });
  if (browser.webRequest.onBeforeRedirect.hasListener(captureRedirect)) {
    browser.webRequest.onBeforeRedirect.removeListener(captureRedirect);
  }
  if (browser.webRequest.onHeadersReceived.hasListener(captureLocation)) {
    browser.webRequest.onHeadersReceived.removeListener(captureLocation);
  }
  if (browser.webNavigation.onErrorOccurred.hasListener(captureFailedNavigation)) {
    browser.webNavigation.onErrorOccurred.removeListener(captureFailedNavigation);
  }
}

browser.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.action === "getLogs") {
    sendResponse({ logs: debugLogs.slice() });
    return false;
  }

  if (message.action === "startCapture") {
    startListening().then(() => sendResponse({ status: "started" }));
    return true;
  }

  if (message.action === "getStatus") {
    readState().then(sendResponse);
    return true;
  }

  if (message.action === "reset") {
    stopListening()
      .then(() => browser.storage.session.set({ callback: null, listening: false }))
      .then(() => {
        browser.action.setBadgeText({ text: "" });
        sendResponse({ status: "reset" });
      });
    return true;
  }

  return false;
});
