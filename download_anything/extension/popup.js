const DEFAULT_EXTENSIONS = [
  "zip", "rar", "7z", "tar", "gz", "xz", "iso",
  "exe", "msi", "msix", "dmg", "deb", "apk",
  "mp4", "mkv", "avi", "mov", "webm",
  "mp3", "flac", "wav", "m4a",
  "pdf", "docx", "xlsx", "pptx"
];

const enabledToggle = document.getElementById("enabledToggle");
const mediaBtnToggle = document.getElementById("mediaBtnToggle");
const portInput = document.getElementById("portInput");
const tokenInput = document.getElementById("tokenInput");
const saveConnBtn = document.getElementById("saveConnBtn");
const sendPageBtn = document.getElementById("sendPageBtn");
const connStatus = document.getElementById("connStatus");
const newExtInput = document.getElementById("newExtInput");
const addExtBtn = document.getElementById("addExtBtn");
const resetExtBtn = document.getElementById("resetExtBtn");
const extList = document.getElementById("extList");

let currentExtensions = [...DEFAULT_EXTENSIONS];

function renderExtensions() {
  extList.innerHTML = "";
  for (const ext of currentExtensions) {
    const item = document.createElement("span");
    item.className = "ext-item";
    item.textContent = `.${ext}`;
    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.textContent = "×";
    removeBtn.title = `Remove .${ext}`;
    removeBtn.addEventListener("click", async () => {
      currentExtensions = currentExtensions.filter((e) => e !== ext);
      await chrome.storage.local.set({ fileTypes: currentExtensions });
      renderExtensions();
    });
    item.appendChild(removeBtn);
    extList.appendChild(item);
  }
}

function testBridge(port) {
  if (!port) {
    connStatus.textContent = "Port required";
    connStatus.className = "status-text err";
    return;
  }
  connStatus.textContent = "Checking...";
  connStatus.className = "status-text";
  chrome.runtime.sendMessage({ type: "DA_TEST_CONNECTION", port }, (resp) => {
    if (resp && resp.ok) {
      connStatus.textContent = "Connected";
      connStatus.className = "status-text ok";
    } else {
      connStatus.textContent = "Offline";
      connStatus.className = "status-text err";
    }
  });
}

async function init() {
  const stored = await chrome.storage.local.get({
    enabled: true,
    showMediaButton: true,
    port: "",
    token: "",
    fileTypes: DEFAULT_EXTENSIONS
  });

  enabledToggle.checked = Boolean(stored.enabled);
  mediaBtnToggle.checked = Boolean(stored.showMediaButton);
  portInput.value = stored.port || "";
  tokenInput.value = stored.token || "";
  currentExtensions = Array.isArray(stored.fileTypes) ? stored.fileTypes : [...DEFAULT_EXTENSIONS];
  renderExtensions();
  if (stored.port) {
    testBridge(stored.port);
  }
}

enabledToggle.addEventListener("change", () => {
  chrome.storage.local.set({ enabled: enabledToggle.checked });
});

mediaBtnToggle.addEventListener("change", () => {
  chrome.storage.local.set({ showMediaButton: mediaBtnToggle.checked });
});

saveConnBtn.addEventListener("click", async () => {
  const port = portInput.value.trim();
  const token = tokenInput.value.trim();
  await chrome.storage.local.set({ port, token });
  testBridge(port);
});

sendPageBtn.addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url) return;
  chrome.runtime.sendMessage(
    { type: "DA_SEND_CURRENT_TAB", url: tab.url, title: tab.title || "" },
    (resp) => {
      if (resp && resp.ok) {
        connStatus.textContent = "Sent to app";
        connStatus.className = "status-text ok";
      } else {
        connStatus.textContent = (resp && resp.error) || "Send failed";
        connStatus.className = "status-text err";
      }
    }
  );
});

addExtBtn.addEventListener("click", async () => {
  const cleaned = newExtInput.value.trim().toLowerCase().replace(/^\./, "");
  if (!cleaned || currentExtensions.includes(cleaned)) return;
  currentExtensions.push(cleaned);
  await chrome.storage.local.set({ fileTypes: currentExtensions });
  newExtInput.value = "";
  renderExtensions();
});

resetExtBtn.addEventListener("click", async () => {
  currentExtensions = [...DEFAULT_EXTENSIONS];
  await chrome.storage.local.set({ fileTypes: currentExtensions });
  renderExtensions();
});

init();
