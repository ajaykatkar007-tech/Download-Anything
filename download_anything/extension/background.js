const DEFAULT_EXTENSIONS = [
  "zip", "rar", "7z", "tar", "gz", "xz", "iso",
  "exe", "msi", "msix", "dmg", "deb", "apk",
  "mp4", "mkv", "avi", "mov", "webm",
  "mp3", "flac", "wav", "m4a",
  "pdf", "docx", "xlsx", "pptx"
];

const DEFAULT_SETTINGS = {
  enabled: true,
  showMediaButton: true,
  port: "",
  token: "",
  fileTypes: DEFAULT_EXTENSIONS
};

async function getSettings() {
  const stored = await chrome.storage.local.get(DEFAULT_SETTINGS);
  return {
    ...DEFAULT_SETTINGS,
    ...stored,
    fileTypes: Array.isArray(stored.fileTypes) ? stored.fileTypes : DEFAULT_EXTENSIONS
  };
}

function getExtensionFromFilenameOrUrl(filename, url) {
  const target = (filename || "").trim() || (() => {
    try {
      return new URL(url).pathname;
    } catch {
      return "";
    }
  })();
  const clean = target.split("?")[0].split("#")[0];
  const idx = clean.lastIndexOf(".");
  if (idx === -1) return "";
  return clean.slice(idx + 1).toLowerCase();
}

async function collectCookiesForUrl(targetUrl) {
  try {
    const cookies = await chrome.cookies.getAll({ url: targetUrl });
    const cookieMap = {};
    for (const c of cookies) {
      cookieMap[c.name] = c.value;
    }
    return cookieMap;
  } catch {
    return {};
  }
}

async function sendToDesktopApp(payload) {
  const settings = await getSettings();
  const port = String(settings.port || "").trim();
  const token = String(settings.token || "").trim();

  if (!port || !token) {
    return { ok: false, error: "Set Local Bridge Port and API Token in the extension popup." };
  }

  const endpoint = `http://127.0.0.1:${port}/api/download`;
  const cookies = await collectCookiesForUrl(payload.cookieUrl || payload.url);

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-DA-Token": token
      },
      body: JSON.stringify({
        url: payload.url,
        filename: payload.filename || "",
        cookies,
        referer: payload.referer || "",
        user_agent: payload.userAgent || navigator.userAgent,
        is_media_hint: Boolean(payload.isMediaHint)
      })
    });

    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return { ok: false, error: data.error || `HTTP ${res.status}` };
    }
    return { ok: true, data };
  } catch (err) {
    return { ok: false, error: `Desktop app unreachable on 127.0.0.1:${port}` };
  }
}

// Initialize default storage & context menu
chrome.runtime.onInstalled.addListener(async () => {
  const existing = await chrome.storage.local.get(null);
  const toSet = {};
  for (const [k, v] of Object.entries(DEFAULT_SETTINGS)) {
    if (existing[k] === undefined) toSet[k] = v;
  }
  if (Object.keys(toSet).length > 0) {
    await chrome.storage.local.set(toSet);
  }

  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "da-download-link",
      title: "Download with Download Anything",
      contexts: ["link", "video", "audio", "image"]
    });
    chrome.contextMenus.create({
      id: "da-download-page-media",
      title: "Download Page Media with Download Anything",
      contexts: ["page"]
    });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "da-download-link") {
    const targetUrl = info.linkUrl || info.srcUrl;
    if (!targetUrl) return;
    const isMedia = info.mediaType === "video" || info.mediaType === "audio";
    const result = await sendToDesktopApp({
      url: targetUrl,
      referer: info.pageUrl || (tab ? tab.url : ""),
      cookieUrl: targetUrl,
      isMediaHint: isMedia
    });
    notifyResult(result, targetUrl);
  } else if (info.menuItemId === "da-download-page-media" && tab && tab.url) {
    const result = await sendToDesktopApp({
      url: tab.url,
      referer: tab.url,
      cookieUrl: tab.url,
      isMediaHint: true
    });
    notifyResult(result, tab.title || tab.url);
  }
});

function notifyResult(result, label) {
  chrome.notifications.create({
    type: "basic",
    iconUrl: "icons/icon128.png",
    title: result.ok ? "Sent to Download Anything" : "Download Anything Notice",
    message: result.ok ? `Queued: ${label}` : result.error
  });
}

// Intercept browser downloads matching configured file types
chrome.downloads.onDeterminingFilename.addListener((downloadItem, suggest) => {
  (async () => {
    const settings = await getSettings();
    if (!settings.enabled) {
      suggest();
      return;
    }

    const url = downloadItem.finalUrl || downloadItem.url || "";
    if (!url.startsWith("http://") && !url.startsWith("https://")) {
      suggest();
      return;
    }

    const ext = getExtensionFromFilenameOrUrl(downloadItem.filename, url);
    const allowed = settings.fileTypes.map((e) => e.toLowerCase().replace(/^\./, ""));
    if (!ext || !allowed.includes(ext)) {
      suggest();
      return;
    }

    const result = await sendToDesktopApp({
      url,
      filename: downloadItem.filename || "",
      referer: downloadItem.referrer || "",
      cookieUrl: url,
      isMediaHint: false
    });

    if (result.ok) {
      try {
        await chrome.downloads.cancel(downloadItem.id);
        await chrome.downloads.erase({ id: downloadItem.id });
      } catch {
        // Ignore if download already finished
      }
      notifyResult(result, downloadItem.filename || url);
    } else {
      // Fall back to Chrome's native download when desktop app is offline/unpaired
      suggest();
    }
  })();

  // Return true to indicate async suggest()
  return true;
});

// Handle messages from content.js & popup.js
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "DA_MEDIA_DOWNLOAD") {
    const pageUrl = message.pageUrl || (sender.tab ? sender.tab.url : "");
    const targetUrl = message.mediaUrl && !message.mediaUrl.startsWith("blob:")
      ? message.mediaUrl
      : pageUrl;

    sendToDesktopApp({
      url: targetUrl,
      filename: message.suggestedName || "",
      referer: pageUrl,
      cookieUrl: pageUrl || targetUrl,
      userAgent: message.userAgent || navigator.userAgent,
      isMediaHint: true
    }).then((result) => {
      notifyResult(result, message.title || targetUrl);
      sendResponse(result);
    });
    return true;
  }

  if (message.type === "DA_TEST_CONNECTION") {
    (async () => {
      try {
        const res = await fetch(`http://127.0.0.1:${message.port}/api/health`);
        const data = await res.json();
        sendResponse({ ok: res.ok && data.status === "ok", data });
      } catch {
        sendResponse({ ok: false, error: "Could not reach Download Anything desktop app." });
      }
    })();
    return true;
  }

  if (message.type === "DA_SEND_CURRENT_TAB") {
    sendToDesktopApp({
      url: message.url,
      referer: message.url,
      cookieUrl: message.url,
      isMediaHint: true
    }).then((result) => {
      notifyResult(result, message.title || message.url);
      sendResponse(result);
    });
    return true;
  }

  return false;
});
