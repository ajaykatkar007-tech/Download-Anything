(() => {
  const BUTTON_ATTR = "data-da-media-attached";
  let showButtonEnabled = true;

  chrome.storage.local.get({ showMediaButton: true }, (res) => {
    showButtonEnabled = Boolean(res.showMediaButton);
    if (showButtonEnabled) scanMediaElements();
  });

  chrome.storage.onChanged.addListener((changes) => {
    if (changes.showMediaButton) {
      showButtonEnabled = Boolean(changes.showMediaButton.newValue);
      if (showButtonEnabled) {
        scanMediaElements();
      } else {
        document.querySelectorAll(".da-floating-host").forEach((el) => el.remove());
        document.querySelectorAll(`[${BUTTON_ATTR}]`).forEach((el) => el.removeAttribute(BUTTON_ATTR));
      }
    }
  });

  function createFloatingButton(mediaEl) {
    if (!showButtonEnabled || mediaEl.getAttribute(BUTTON_ATTR) === "1") return;
    mediaEl.setAttribute(BUTTON_ATTR, "1");

    const host = document.createElement("div");
    host.className = "da-floating-host";
    host.style.position = "fixed";
    host.style.zIndex = "2147483647";
    host.style.pointerEvents = "auto";
    host.style.display = "none";

    const shadow = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      .da-btn {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 7px 12px;
        border: 1px solid rgba(45, 212, 191, 0.45);
        border-radius: 8px;
        background: rgba(15, 23, 42, 0.92);
        color: #f8fafc;
        font-family: system-ui, -apple-system, Segoe UI, sans-serif;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.35);
        backdrop-filter: blur(6px);
        transition: background 140ms ease, transform 140ms ease;
      }
      .da-btn:hover {
        background: #0f766e;
        transform: translateY(-1px);
      }
      .da-btn svg {
        width: 14px;
        height: 14px;
        flex-shrink: 0;
      }
    `;

    const btn = document.createElement("button");
    btn.className = "da-btn";
    btn.type = "button";
    btn.innerHTML = `
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16"/>
      </svg>
      <span>Download with Download Anything</span>
    `;

    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();

      const rawSrc = mediaEl.currentSrc || mediaEl.src || "";
      const originalText = btn.querySelector("span").textContent;
      btn.querySelector("span").textContent = "Sending...";

      chrome.runtime.sendMessage(
        {
          type: "DA_MEDIA_DOWNLOAD",
          mediaUrl: rawSrc,
          pageUrl: window.location.href,
          title: document.title,
          userAgent: navigator.userAgent
        },
        (response) => {
          btn.querySelector("span").textContent = response && response.ok ? "Queued!" : "Check Extension";
          setTimeout(() => {
            btn.querySelector("span").textContent = originalText;
          }, 1800);
        }
      );
    });

    shadow.appendChild(style);
    shadow.appendChild(btn);
    document.documentElement.appendChild(host);

    const updatePosition = () => {
      if (!document.contains(mediaEl)) {
        host.remove();
        return;
      }
      const rect = mediaEl.getBoundingClientRect();
      const visible = rect.width >= 140 && rect.height >= 40 && rect.bottom > 0 && rect.top < window.innerHeight;
      if (!visible || !showButtonEnabled) {
        host.style.display = "none";
        return;
      }
      host.style.display = "block";
      host.style.top = `${Math.max(8, rect.top + 10)}px`;
      host.style.left = `${Math.max(8, rect.right - 245)}px`;
    };

    const observer = new ResizeObserver(updatePosition);
    observer.observe(mediaEl);
    window.addEventListener("scroll", updatePosition, { passive: true });
    window.addEventListener("resize", updatePosition, { passive: true });
    mediaEl.addEventListener("mouseenter", updatePosition);
    updatePosition();
  }

  function scanMediaElements() {
    if (!showButtonEnabled) return;
    document.querySelectorAll("video, audio").forEach((el) => {
      createFloatingButton(el);
    });
  }

  const domObserver = new MutationObserver(() => {
    if (showButtonEnabled) scanMediaElements();
  });
  domObserver.observe(document.documentElement, { childList: true, subtree: true });
})();
