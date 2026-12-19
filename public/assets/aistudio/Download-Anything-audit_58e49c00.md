# Security & Code Audit — `ajaykatkar007-tech/Download-Anything`

**Reviewed:** `main` @ `0c76843` ("feat: add Windows executable build script"), 19 Dec 2026
**Scope:** whole repository — 35 files, ~6,900 lines (Python desktop app, MV3 browser extension, React/Vite site)
**Method:** static review of all source, config and dependency manifests; Python files verified to compile; secret scan across all files
**Verdict:** no critical findings and no committed secrets. Three high-severity issues, all fixable in a day. The core download engine is well built; the weak points are the trust boundary between browser and desktop app, and the total absence of dependency pinning, tests and CI.

| Severity | Count |
|---|---|
| Critical | 0 |
| High | 3 |
| Medium | 7 |
| Low | 12 |

---

## High

### H1. The extension sends every cookie for the target site to a port the user types by hand
`extension/background.js:40-51, 62-80` · `extension/popup.js:90-95`

`sendToDesktopApp` calls `chrome.cookies.getAll({ url })` and posts the whole cookie jar to `http://127.0.0.1:<port>/api/download` over plain HTTP. The port comes from a free-text field in the popup and is never validated, and nothing confirms that whatever is listening is actually Download Anything before the cookies are sent.

**Impact.** If the desktop app is not running, or the user mistypes the port, or another local process holds that port, full session cookies for the download's domain (bank, webmail, anything) are handed to it. The extension holds the `cookies` permission plus `<all_urls>`, so the jar is complete.

**Fix.**
- Call `/api/health` first and require the expected app name and version before sending anything else.
- Better: send cookies only on retry. Post without cookies, and if the app returns 401/403, ask the user before supplying them.
- Filter to the target host (`chrome.cookies.getAll({ domain })`), and skip cookies with `secure` set when the URL is `http://`.

### H2. The local bridge answers any website with `Access-Control-Allow-Origin: *`
`download_anything/server.py:42-52`

`_send_cors_headers` echoes the origin back only for `chrome-extension://` and `edge-extension://`; every other origin gets `*`. The preflight also advertises `X-DA-Token` as an allowed header, so a browser will happily send it on a cross-origin request.

**Impact.** The API token becomes the only control. The app's own UI puts the token on the clipboard (`ui.py:643-645`) and the README tells users to paste it around, so a malicious page that gets the user to paste it — or any process that reads the clipboard or the SQLite DB — can then drive `POST /api/download` to write arbitrary URLs into the user's Downloads folder, and read the download list back out.

**Fix.** Drop the `*` branch entirely. Allowlist the exact extension IDs:

```python
ALLOWED = {"chrome-extension://<your-extension-id>", "edge-extension://<your-extension-id>"}
if origin in ALLOWED:
    self.send_header("Access-Control-Allow-Origin", origin)
    self.send_header("Vary", "Origin")
# otherwise send no CORS headers at all
```

Also remove the version from the unauthenticated `/api/health` response (see L3).

### H3. No lockfiles, and every dependency is an open-ended range
`download_anything/requirements.txt` · `package.json`

`requirements.txt` is six `>=` lines with no upper bound and no hashes. `package.json` has **no lockfile of any kind** (no `package-lock.json`, `pnpm-lock.yaml` or `yarn.lock` in the repo) and uses `^` ranges, including `vite ^8.3.0`, `typescript ^7.0.2` and `@google/genai ^2.4.0`.

**Impact.** Every clone-and-install resolves to whatever was published most recently. For an app that stores browser cookies, Basic Auth passwords and an API token, a compromised transitive release is a direct path to those secrets. Builds are also not reproducible, so "works on my machine" is unfixable by design.

**Fix.** Commit `package-lock.json`. For Python, pin exact versions (`pip freeze` / `uv lock` / `pip-tools`) and add `--require-hashes` in the README's install step. Move `pyinstaller` out of runtime requirements into a `requirements-dev.txt`.

---

## Medium

### M1. Stored credentials are plaintext in SQLite
`download_anything/db.py:89, 194`

`basic_auth_pass`, `cookies_json` and `headers_json` are written as-is into `%LOCALAPPDATA%\DownloadAnything\download_anything.db`, created with default ACLs.

**Impact.** Any process running as the same user — and any other local user on a machine with loose folder permissions — can read every saved credential and session cookie.

**Fix.** Encrypt the password column with Windows DPAPI (`CryptProtectData`) or the `keyring` package, and consider not persisting cookies at all beyond the transfer's lifetime. At minimum, tighten the file ACL on first creation and document the exposure.

### M2. Resume never validates that the remote file is unchanged
`download_anything/engine.py:652-686`

On resume, the engine reuses `total_size` and the stored segment offsets without re-probing (`if not segments or row["total_size"] <= 0`, line 652). No `ETag` or `Last-Modified` is captured at probe time and no `If-Range` is sent on the range requests.

**Impact.** If the remote file changed between sessions, the old prefix is spliced onto new bytes and the result is silently corrupted, then marked complete. This is the classic resume bug and it produces files that look fine until opened.

**Fix.** Store `ETag`/`Last-Modified` in the download row at probe time, send `If-Range: <validator>` with each range request, and on a `200` (instead of `206`) response discard the part file and restart from zero.

### M3. Single-stream downloads restart from zero on every resume or retry
`download_anything/engine.py:996, 1017`

`_run_single_transfer` opens the part file with `"wb"` (truncating it) and resets `state.downloaded_bytes = 0` at the top of each attempt. It never attempts a `Range` request, even against servers that support one.

**Impact.** Pausing and resuming a non-segmented download throws away everything already fetched. A connection drop at 90% restarts from 0%. Pause/resume is the app's headline feature, so this is the most user-visible correctness defect in the codebase.

**Fix.** Keep whatever is on disk, send `Range: bytes=<existing>-` and append, falling back to truncate-and-restart only when the server answers `200` or `416`.

### M4. Media downloads can overwrite each other and report a stale file as complete
`download_anything/media.py:361, 405-407` · `engine.py:728`

HTTP downloads are protected by `resolve_unique_path`, which appends `(1)`, `(2)`. yt-dlp downloads are not: `outtmpl` is `%(title).180B.%(ext)s` with no `nooverwrites`, and the function ends by returning *any* existing path from `final_paths`, including one left by an earlier run.

**Impact.** Two videos with the same title clobber each other. Worse, a failed download can be reported as completed because a file with that name already existed in the folder.

**Fix.** Set `"nooverwrites": True` and `"outtmpl": "... %(title).180B [%(id)s].%(ext)s"`, and only accept paths appended by hooks fired during *this* call (reset `final_paths` at entry, and match against the info dict's `filepath`).

### M5. No tests and no CI anywhere in the repo
Whole repository — no `tests/`, no `pytest.ini`, no `.github/`

**Impact.** The riskiest logic is untested: segment splitting and offset arithmetic, resume state, the token bucket limiter, filename sanitisation, and the bridge's auth check. There is also nothing stopping a broken commit from landing on `main`.

**Fix.** Start with the pure functions, which are easy wins: `sanitize_filename` (including `CON`, `..`, 240-char truncation), `extract_filename_from_cd`, segment splitting in `_run_segmented_transfer`, `TokenBucketRateLimiter`, and `_is_authorized` (missing token, wrong token, correct token). Then add a workflow running `ruff check`, `pytest` and `tsc --noEmit`.

### M6. The extension rescans the entire DOM on every mutation and leaks listeners
`extension/content.js:121-123, 134-137`

The `MutationObserver` watches `childList` on `document.documentElement` with `subtree: true` and calls `scanMediaElements()`, which runs `document.querySelectorAll("video, audio")` across the whole document, on *every* change. Each media element then adds its own `scroll` and `resize` listeners plus a `ResizeObserver`; when the element is detached only the overlay `host` is removed, never the listeners.

**Impact.** On a video-heavy or single-page app this is continuous main-thread work, and listener count grows without bound as the user scrolls an infinite feed.

**Fix.** Debounce the scan (~250 ms) or gate it behind `requestIdleCallback`. In `updatePosition`, when `document.contains(mediaEl)` is false, call `removeEventListener` for both handlers and `observer.disconnect()` before removing the host.

### M7. The browser download is destroyed before the app has actually started downloading
`extension/background.js:179-186`

As soon as `sendToDesktopApp` returns `ok`, the extension calls `chrome.downloads.cancel()` and `chrome.downloads.erase()`. The desktop app only *queues* at that point (`201 accepted`), so a later failure — 403, expired cookies, disk full — leaves the user with nothing.

**Fix.** Have `/api/download` return only after the transfer has begun (probe succeeded, part file created), and cancel the browser copy on that confirmation. Keep the failure notification actionable: a "send back to browser" button that re-issues the original URL.

---

## Low

| # | Finding | Location | Fix |
|---|---|---|---|
| L1 | `update_download(**fields)` interpolates caller-supplied keys into the SQL string. Safe today, but any future caller passing request JSON keys becomes SQL injection. | `db.py:226` | Validate keys against a column allowlist. |
| L2 | Exception text is echoed to HTTP clients (`str(exc)`), leaking local paths and internals to whichever page called. | `server.py:124,136,151` | Return a generic message; log the detail. |
| L3 | `/api/health` is unauthenticated and returns app name, version and port — useful fingerprinting for a page probing localhost. | `server.py:93-103` | Keep the endpoint for discovery, drop `version`. |
| L4 | `dlog` appends full URLs to `debug_timing.log` with no rotation, and debug logging is on in the shipping build. Signed URLs and query-string tokens end up on disk forever. | `utils.py:67-84` | Gate behind a debug flag, redact query strings, add size-based rotation. |
| L5 | `probe_url` builds a fresh `ThreadPoolExecutor` per probe and abandons a timed-out HEAD request, closing its session from a fire-and-forget thread. | `engine.py:203-230` | Use one shared session/pool; set an explicit read timeout and let requests clean up. |
| L6 | A segment failure calls `state.pause_event.clear()` before re-raising, so a user pause racing with a segment error is silently undone. | `engine.py:975` | Track failure separately from the pause event; don't clear a user-set pause. |
| L7 | `resolve_unique_path` is TOCTOU — two parallel downloads with the same filename can resolve to the same path and the second `os.replace` clobbers the first. | `utils.py:148-165` | Reserve the name atomically (`os.open` with `O_CREAT|O_EXCL`) before renaming. |
| L8 | `is_valid_http_url` accepts any host and port, including loopback and link-local addresses, so the bridge can be pointed at internal services. Responses land on disk, so impact is limited. | `utils.py:202` | Reject private/loopback/link-local hosts for bridge-originated requests. |
| L9 | The Vite dev script binds `0.0.0.0`, exposing the dev server to the LAN. | `package.json:7` | Drop `--host=0.0.0.0`, or bind `127.0.0.1`. |
| L10 | Repo hygiene: no `LICENSE` (a public repo is "all rights reserved" by default), no root `README.md` (only `download_anything/README.md`), `.gitignore` misses `__pycache__/`, `*.pyc` and `.venv/`, and `pyinstaller` sits in runtime requirements. | root | Add MIT/Apache-2.0, a root README that links into the app, and the missing ignore patterns. |
| L11 | AI Studio template residue: `package.json` still says `"name": "react-example"`, `version 0.0.0`, and pulls `express`, `dotenv`, `@google/genai`, `esbuild`, `tsx`, `autoprefixer` that nothing imports; `clean` deletes a `server.js` that doesn't exist; `.env.example` advertises `GEMINI_API_KEY`/`APP_URL` the Python app never reads. | `package.json`, `.env.example` | Remove unused deps and the misleading env template; rename the package. |
| L12 | `src/data/projectFiles.ts` embeds a copy of the app source and `metadata.json` duplicates metadata; the embedded copy will silently drift from the real code. | `src/data/` | Generate it at build time or mark it clearly as a frozen demo snapshot. |

---

## What is done well

Worth keeping in mind before rewriting anything:

- **Token handling is correct.** 32 bytes from `secrets.token_urlsafe`, compared with `hmac.compare_digest`, rotatable from the UI, and never written into `server_info.json` (only host and port are).
- **The bridge is well contained.** Bound to `127.0.0.1` on an OS-assigned port, 1 MB body cap, JSON-object type check, and CORS restricted to the extension origin when the `Origin` header is an extension.
- **`sanitize_filename` is genuinely careful** — path separators, control characters, Windows reserved device names (`CON`, `COM1`…), trailing dots and spaces, 240-character cap, and a safe fallback.
- **SQL is parameterised** everywhere except the field-name interpolation in L1.
- **Persistence is thread-safe by design** — per-thread SQLite connections, WAL journaling, an `RLock` around writes, and interrupted rows reset to `paused` on startup.
- **Transfer hygiene** — free-disk check before allocating, sparse-file optimisation via `FSCTL_SET_SPARSE` on Windows, batched segment writes, and a token-bucket limiter that respects pause/cancel events.
- **No dangerous execution primitives** — no `shell=True`, no `os.system`, no `eval`/`exec`/`pickle`. The completion hook is an argv list built with `shlex.split`, not a shell string.
- **TLS verification is never disabled** anywhere in the codebase.
- **DRM is detected and refused, not bypassed** (`media.py:15-23, 100-102, 383-386`). That is the right call both legally and ethically.
- **No committed secrets** — scanned for cloud API keys, GitHub/Slack tokens and private key blocks; clean. `.env*` is gitignored with `.env.example` correctly exempted.

---

## Suggested order of work

1. **H2 + H1 together** — the browser-to-app trust boundary is one design change: allowlist extension origins, verify the listener before sending cookies.
2. **H3** — commit a lockfile and pin Python deps. Cheap, and it protects every future clone.
3. **M3 + M2** — resume correctness. These are what users will actually notice.
4. **M5** — pytest around the pure functions, then a workflow. This is what stops the next round of defects.
5. Everything else by severity.

*Static review only — no code was executed beyond a Python syntax check, and no runtime behaviour was observed. Findings are based on reading the code at the commit above.*
