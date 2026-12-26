const browser = globalThis.browser ?? globalThis.chrome;

const extractBtn = document.getElementById("extract_btn");
const cancelBtn = document.getElementById("cancel_btn");
const copyBtn = document.getElementById("copy_btn");
const statusArea = document.getElementById("status_area");
const outputArea = document.getElementById("output_area");
const authCodeField = document.getElementById("auth_code");
const debugToggle = document.getElementById("debug_toggle");
const debugArea = document.getElementById("debug_area");
const debugLog = document.getElementById("debug_log");

let debugVisible = false;
let debugInterval = null;
let pollInterval = null;

function setStatus(msg, type) {
  statusArea.innerHTML = `<div class="status ${type}">${msg}</div>`;
}

function refreshLogs() {
  browser.runtime.sendMessage({ action: "getLogs" }).then((r) => {
    if (r?.logs?.length) {
      debugLog.textContent = r.logs.join("\n");
      debugArea.scrollTop = debugArea.scrollHeight;
    }
  });
}

debugToggle.addEventListener("click", () => {
  debugVisible = !debugVisible;
  debugArea.style.display = debugVisible ? "block" : "none";
  debugToggle.textContent = (debugVisible ? "▼" : "▶") + " Debug logs";
  if (debugVisible) {
    refreshLogs();
    debugInterval = setInterval(refreshLogs, 500);
  } else {
    clearInterval(debugInterval);
  }
});

function setWaiting(waiting) {
  extractBtn.disabled = waiting;
  extractBtn.textContent = waiting
    ? "Waiting..."
    : "Capture Google Home callback";
  cancelBtn.style.display = waiting ? "block" : "none";
}

function showCallback(callback) {
  stopPolling();
  authCodeField.value = callback;
  outputArea.style.display = "block";
  setWaiting(false);
  setStatus(
    "Callback captured. Copy it and paste it into Home Assistant.",
    "success"
  );
}

function showIdle(message) {
  stopPolling();
  outputArea.style.display = "none";
  setWaiting(false);
  if (message) setStatus(message, "info");
  else statusArea.innerHTML = "";
}

function startPolling() {
  stopPolling();
  pollInterval = setInterval(() => {
    browser.runtime.sendMessage({ action: "getStatus" }).then((r) => {
      if (r?.callback) showCallback(r.callback);
    });
  }, 400);
}

function stopPolling() {
  if (pollInterval) {
    clearInterval(pollInterval);
    pollInterval = null;
  }
}

browser.runtime.sendMessage({ action: "getStatus" }).then((r) => {
  if (r?.callback) {
    showCallback(r.callback);
  } else if (r?.listening) {
    setWaiting(true);
    setStatus(
      "Waiting for the Google Home callback. Open the sign-in link from Home Assistant and finish signing in.",
      "info"
    );
    startPolling();
  }
});

extractBtn.addEventListener("click", () => {
  setWaiting(true);
  outputArea.style.display = "none";

  browser.runtime
    .sendMessage({ action: "reset" })
    .then(() => browser.runtime.sendMessage({ action: "startCapture" }))
    .then(() => {
      setStatus(
        "Listening. Open the Home Assistant sign-in link and finish signing in. The page may stay on loading; that is normal.",
        "info"
      );
      startPolling();
    });
});

cancelBtn.addEventListener("click", () => {
  browser.runtime.sendMessage({ action: "reset" }).then(() => {
    showIdle("Capture cancelled.");
  });
});

copyBtn.addEventListener("click", () => {
  navigator.clipboard.writeText(authCodeField.value).then(() => {
    copyBtn.textContent = "Copied!";
    setTimeout(() => {
      copyBtn.textContent = "Copy Code";
    }, 2000);
  });
});
