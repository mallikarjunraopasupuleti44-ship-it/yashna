# YASHNA

Yashna is a personal, Windows-first Chromium browser project combining independent Chromium tabs, a local FastAPI command coordinator, offline voice controls (`Faster-Whisper`, `Sherpa-ONNX`, `Silero VAD`, `Piper TTS`), local Ollama planning, capability-scoped webpage interaction, background task scheduling, opt-in WhatsApp fixture/messaging safety flows, and opt-in encrypted personal memory. Consent-backed behavioral observation and routine learning are later milestones.

## Launch the desktop on Windows

Use 64-bit Python 3.12 and Node.js 24 with npm. From the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd desktop
npm ci
npm start
```

The initial installation downloads packages and Electron. Enter an HTTPS address or hostname and press Enter. Back, Forward and Reload operate on the selected tab. The sidebar in normal windows connects to the authenticated local command coordinator. The backend indicator shows whether the managed local service answers health checks. If unavailable, browsing remains usable. Check the root virtual environment and relaunch the desktop to restart the service.

Use **Ctrl+T** or **+** to open a tab, **Ctrl+Tab** to cycle in strip order and **Ctrl+W** or **×** to close the selected tab. Click a tab title to select it. The left and right chevrons move it along the strip. Closing the last normal tab opens a blank one. Switching tabs preserves their live pages and independent navigation history. If a page crashes, select that tab and use Reload.

Normal browsing uses a named profile in Electron's per-user application data directory. Persistent cookies and site storage survive restart subject to the site's expiration rules. Popups and site permission prompts are blocked in this milestone, which limits some login flows.

Run `npm test`, `npm run format` and, in a graphical desktop session, `npm run test:browser` from desktop/. The browser test uses a temporary profile and a local HTTP fixture. No real account is needed.

## Browse privately

Choose **New private window** or press **Ctrl+Shift+N**. The purple header identifies the private window. Use **Ctrl+T** inside it to open another tab with the same temporary login. Open a second private window for a separate login, even on the same website. Closing the last tab ends that window's session. Closing the main window ends all sessions.

Private tabs stay out of History, workspace recovery and AI access. **Downloads** in a private window lists only transfers from that window. Each save requires approval and a destination folder. Closing the window cancels unfinished transfers and discards the list. Files you saved remain on disk. Websites, signed-in accounts and network operators can still identify or record visits.

## Restore your workspace

Open **History & bookmarks → Startup settings**. A fresh installation opens one blank tab. To continue where you left off, enable **Save normal tabs for restoration and crash recovery**, choose **Continue previous session**, and save. Alternatively, choose **Open configured websites** and enter one full HTTP(S) homepage or supported public reference URL per line. Configured startup sites work independently of tab collection.

Tab order and selection return at startup. Only the selected tab gets a Chromium view immediately. Inactive restored tabs load when selected or explicitly targeted for navigation. Normal tabs use the existing Chromium login profile. Sites may still require you to sign in again.

Workspace saving strips query strings and fragments, retains supported public MDN and English Wikipedia reference paths, and reduces other accepted pages to their site homepage. Blocked credentials, recognized authentication links and unsafe addresses become blank tabs. Restored tabs start fresh navigation histories. Form input, scroll position and previous actions are outside the saved layout.

After an unexpected exit, **Restore tabs** reopens the last saved layout. **Start blank** discards it. If the recovery run itself crashes, the next launch opens blank automatically. To remove the saved layout and startup-site list, use **Clear saved workspace** and confirm. Clearing also disables saving and resets startup to a new tab. Bookmarks and Chromium login data remain available.

## Downloads

Start a download from a website in a normal tab. Review the initiating site, filename, type warning and available size in the native prompt. Choose a local destination folder and select **Save here**. Cancelling either prompt declines the transfer. A selected destination applies to that file only.

Open **Downloads** in the browser header to see this session's active and finished transfers. The panel shows received and total bytes, progress, speed and estimated time when available. Pause or cancel a running transfer. Resume is available when Chromium reports support. On a terminal failure, start the download again from the site. Completed files have **Open file** and **Show in folder** controls. Opening a flagged type requires an additional confirmation.

Use a local filesystem supporting hard links, such as NTFS. Conflicts receive numbered names. A normal exit cancels unfinished transfers. After an abnormal exit, a temporary .yashna-download-* directory can remain in the chosen folder. The panel starts empty next launch.

## History and bookmarks

Open **History & bookmarks** in the desktop header. Turn on **Save history** to collect successful top-level document loads from normal tabs. Choose a retention period of 1, 7, 30 (default), 90 or 365 days. Disabling collection stops new visits and keeps existing entries until they expire or you delete them. Search by title or address, filter by date, sort by last visit, title or visit count, and click a result to reopen it in the active tab. Clear history requires confirmation.

History deliberately groups unfamiliar pages by site. Public MDN documentation paths, English Wikipedia article paths and explicitly bookmarked addresses can reopen at page level. Other history entries reopen the site homepage. Query strings and fragments are dropped. Page titles from unclassified sites are replaced by the hostname or the user's bookmark label. Same-document changes and failed loads do not create visits.

Under **Bookmarks**, choose **Add bookmark** to review the current address, name it and optionally type a folder name. Edit a bookmark to rename it, change its address or move it to another folder. Folders are one level deep and appear while they contain bookmarks. Clearing history preserves bookmarks.

The desktop keeps browser.sqlite under Electron's per-user app data directory. Its protected fields use a key wrapped by the OS key store. If protected storage is unavailable, the panel reports it and ordinary browsing can continue. The backend does not need network access or a storage password to run.

## Run the standalone backend on Windows

Install 64-bit CPython 3.12. From the repository root in PowerShell run the following. The initial dependency installation needs internet access. Running the service requires only the local machine.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m yashna
```

In a second PowerShell window run `Invoke-RestMethod http://127.0.0.1:8765/health`. The JSON response is `{"status":"ok"}`. Stop the process with Ctrl+C. On Linux substitute `python3.12` for the launcher and `.venv/bin/python` for the environment interpreter.

## Assistant (Phase 3, milestones 1–3)

In a normal browser window, the right-hand **Assistant** sidebar connects over a per-launch authenticated local channel to the Python command coordinator.

- **Read-only capabilities**:
  - `tab.read_title` — read page title (`What is the page title?`)
  - `tab.read_url` — read sanitized HTTP(S) URL without query or fragment (`Get the current URL`)
  - `tab.read_text` — read bounded visible page text (`Read the visible page text`)
  - `tab.read_headings_links` — extract visible headings and sanitized HTTP(S) links (`Extract headings and links`)
  - `tab.read_metadata` — retrieve permitted tab metadata (`Get tab metadata`)
  - `tab.summarize` — multi-step summarization (`Summarize this page`, reading visible text first then summarizing)
- **User-authorized browser actions** (each pauses in `AWAITING_APPROVAL` and requires clicking **Approve** in the single-use confirmation card):
  - `tab.navigate` — navigate the active normal tab to an explicitly approved HTTP(S) destination (`Open https://example.org`)
  - `tab.open_new` — open a website in a new normal tab (`Open https://example.org in a new tab`)
  - `tab.reload` — reload the authorized normal tab (`Reload this page`)
  - `tab.go_back` / `tab.go_forward` — navigate backward or forward only when history destination is known and safe HTTP(S) (`Go back`, `Go forward`)
  - `tab.switch` — switch focus between authorized normal tabs (`Switch to tab 2`)
  - `tab.activate_link` — propose opening a verified visible HTTP(S) webpage link (`Open the Docs link`)

The sidebar supports multi-turn clarification (for example refining a vague request or disambiguating webpage controls across turns), **Approve** / **Reject** action confirmation, **Cancel**, **Emergency stop**, and **Reset** for temporary in-memory conversation context. Sensitive password/OTP/payment inputs, form submissions, external messaging, purchases, script execution, shell commands, password/cookie inspection, and private windows remain rejected. Private windows omit the Assistant controls and have no AI channel access.

## Universal webpage interaction (Phase 5, milestone 1)

Normal windows support structured DOM inspection and approval-gated interaction inside authorized HTTP(S) tabs via Isolated World (`YASHNA_ISOLATED_WORLD_ID`) and native Chromium input events:

- **Webpage understanding (`page.inspect`) & dynamic wait (`page.wait_for`)**: Inspects visible buttons, links, textboxes, searchboxes, dropdowns (`combobox`), checkboxes, radio buttons, headings, landmarks, and enabled/disabled states bound to opaque single-session `el_*` element IDs (redacting/blocking password, OTP, payment, token, and hidden fields before serialization). Supports bounded polling (`page.wait_for`) for dynamically rendered elements or visible text (`200–15000 ms`, cancellable).
- **Approval-gated DOM interactions**: `page.click`, `page.focus`, `page.type`, `page.clear`, `page.select_option`, `page.toggle_checkbox`, and `page.scroll` execute sequential `Understand → Inspect → Plan → Validate → Obtain authorization → Execute → Verify → Report` pipelines (`ActionProposal.approved_steps`) with anti-clickjacking `elementFromPoint` hit-testing, origin/docRevision/epoch binding, per-step postcondition checks, `TaskState.UNCERTAIN` non-retry halts when postconditions cannot be verified, and one-click **Emergency stop** (`POST /v1/emergency-stop`).
- **Modular website adapters (`backend/yashna/adapters/`)**: Versioned `AdapterRegistry` routing `GenericWebAdapter`, `LocalAcceptancePortalAdapter`, and read-only/scaffold `WhatsAppWebAdapter`, `GmailWebAdapter`, and `CollegePortalAdapter` with login-expiry/CAPTCHA blocking and layout-change detection (live external messaging/submissions remain disabled).

## Voice commands (Phase 4, milestones 1–2)

Normal windows include offline local English speech recognition (`Faster-Whisper`, `base.en` CPU `int8`), opt-in local `"Hey Yashna"` wake-word detection (`Sherpa-ONNX` 3.3M Zipformer KWS + stateful Silero VAD), and local neural speech synthesis (`Piper TTS`, `en_US-amy-medium` 22.05 kHz English female voice with Windows WinRT fallback voices discovered locally — zero cloud speech APIs or paid subscriptions):

- **Push-to-talk & opt-in `"Hey Yashna"` mode**: Continuous `"Hey Yashna"` wake detection is **OFF by default** and activates only when explicitly opted into via **Wake word ("Hey Yashna")** or **Voice settings → Mode**. Push-to-talk (**Push to talk**) remains an independent fallback alongside **Review transcript before running** and **Cancel voice**.
- **Eleven-state voice UI & spoken dialogue**: Real-time states (`Standby`, `Wake word detected`, `Listening`, `Processing`, `Thinking`, `Awaiting clarification`, `Awaiting approval`, `Executing`, `Speaking`, `Completed`, `Failed`), spoken acknowledgements, spoken ambiguous/uncertain clarifications with follow-up capture, verified task results, error announcements, volume/speed sliders, **Mute**, and interruptible **Stop speaking** while still requiring manual **Approve** / **Reject** clicks for browser actions.
- **Privacy & hardware controls**: Normal window header displays a persistent microphone state badge (`Mic: OFF`, `Mic: Standby (Hey Yashna)`, `Mic: Listening`, `Mic: Paused (Speaking)`, `Mic: Disabled`) and a one-click global **Mic off** kill switch. Faster-Whisper never runs continuously on ambient audio, YASHNA mutes wake/VAD input during playback + trailing echo cooldown, raw audio/TTS WAV buffers never persist to disk (`persisted_audio: false`), and guest webpages and private browsing windows have zero microphone permissions or voice UI/IPC.

## Configuration

| Variable | Default | Accepted values |
| --- | --- | --- |
| YASHNA_PORT | 8765 | 1–65535 |
| YASHNA_LOG_LEVEL | INFO | INFO, WARNING, ERROR, CRITICAL |
| YASHNA_OLLAMA_ENABLED | auto | auto, true, false |
| YASHNA_OLLAMA_URL | http://127.0.0.1:11434 | Loopback HTTP (`127.0.0.1` or `localhost`) |
| YASHNA_OLLAMA_MODEL | (auto-select) | Optional local Ollama model override |
| YASHNA_OLLAMA_TIMEOUT_MS | 20000 | 200-45000 |
| YASHNA_STT_ENABLED | auto | auto, true, false |
| YASHNA_STT_MODEL | base.en | `tiny.en`, `base.en`, `small.en`, `medium.en` |
| YASHNA_STT_COMPUTE_TYPE | int8 | `int8`, `float32`, `int8_float32` |
| YASHNA_STT_CPU_THREADS | 4 | 1–16 |
| YASHNA_STT_MAX_SECONDS | 15 | 1–30 |
| YASHNA_STT_TIMEOUT_MS | 20000 | 1000–45000 |
| YASHNA_STT_ALLOW_DOWNLOAD | false | false, true (explicit consent required if not cached) |
| YASHNA_WAKE_ENABLED | false | false, true (explicit UI/env opt-in required) |
| YASHNA_WAKE_ENGINE | sherpa_onnx | `sherpa_onnx`, `disabled` |
| YASHNA_WAKE_SCORE | 1.8 | 0.5–4.0 |
| YASHNA_WAKE_THRESHOLD | 0.20 | 0.05–0.95 |
| YASHNA_WAKE_COOLDOWN_MS | 1800 | 500–10000 |
| YASHNA_VAD_THRESHOLD | 0.50 | 0.10–0.95 |
| YASHNA_VAD_END_SILENCE_MS | 900 | 300–3000 |
| YASHNA_VAD_START_TIMEOUT_MS | 3800 | 1000–10000 |
| YASHNA_KWS_DIR | `~/.cache/yashna/models/kws/...` | Local Sherpa-ONNX Zipformer KWS model directory |
| YASHNA_TTS_ENABLED | auto | auto, true, false |
| YASHNA_TTS_VOICE | en_US-amy-medium | Cached Piper voice ID or local `winrt:...` voice |
| YASHNA_TTS_RATE | 1.0 | 0.6–1.6 |
| YASHNA_TTS_VOLUME | 0.9 | 0.0–1.0 |
| YASHNA_TTS_MUTED | false | false, true |
| YASHNA_TTS_TIMEOUT_MS | 15000 | 1000–45000 |
| YASHNA_PIPER_DIR | `~/.cache/yashna/models/piper` | Local Piper `.onnx` + `.onnx.json` cache directory |
| YASHNA_MEMORY_ENABLED | false | false, true (opt-in explicit personal memory) |
| YASHNA_MEMORY_RETENTION_DAYS | 90 | 1–3650 |
| YASHNA_MEMORY_MAX_CONTEXT_ITEMS | 3 | 1–5 |

Set variables in the launching shell, for example `$env:YASHNA_PORT = "8770"`. The launcher binds IPv4 loopback. An occupied port causes startup to fail. Health reports that this process can serve an HTTP request. Future components will have independent readiness checks.

## Background tasks, workflows & schedules (Phase 5, milestone 2)

- **Asynchronous Task Scheduler & Resource Manager (`backend/yashna/automation/`)**: Supports foreground and background tasks, priority aging (`-0.15/s`), bounded concurrent execution (`max_concurrent_tasks=3`, `max_concurrent_readonly=3`, `max_concurrent_ollama=1`), per-tab read/write locks (`tab_guard`), step-boundary pause/resume, task dependencies, bounded queue backpressure (`max_queue_size=32`), and real-time `/v1/tasks/stream` SSE events.
- **Background Chromium Execution (`desktop/src/tabs.ts`, `desktop/src/guest.ts`, `desktop/src/action-broker.ts`)**: Allocates task-owned background tabs (`max_background_tabs=4`) at occluded z-index `0` without stealing focus or disrupting active tabs, serializes per-tab DOM writes, protects user-created tabs, and releases background tabs cleanly upon completion, cancellation, or Emergency Stop.
- **Versioned Workflows & Local In-Runtime Schedules**: Runs schema-validated versioned workflows (`local_portal_catalog_read_v1`, `local_portal_catalog_search_v1`, plus the non-sending `whatsapp_session_check_v1` scaffold) and optional local-timezone schedules (`once`, `interval`, `daily`) strictly within the active YASHNA runtime and controlled localhost origins.
- **Opt-In Encrypted Checkpoints & Safe Recovery (`desktop/src/task-store.ts`)**: Disabled by default (`enabled: false`). When enabled in the **Tasks & Schedules** panel, stores sanitized task checkpoints and schedules in an OS-key-protected AES-256-GCM `tasks.sqlite` database (`1–90` day retention), refusing secret fields, Private-window data, tampered rows, and automatic replay of `INTERRUPTED` or `UNCERTAIN` actions across restarts.

## User-authorized WhatsApp Web messaging (Phase 5, milestone 3)

- **Opt-In by Default (`YASHNA_WHATSAPP_ENABLED=false`)**: Disabled out of the box and excluded completely from Private windows. Disabling integration revokes all pending `MessageProposal` grants and active dispatch locks immediately.
- **Recipient Disambiguation & Single-Use `MessageProposal`**: Deterministic routing handles phrases such as `"Message Sathwika saying hi"`, `"Send hello to Ananya on WhatsApp"`, `"Open WhatsApp"`, and `"Is WhatsApp logged in?"`, preserving exact user message wording, running against an authorized background normal-profile tab without stealing foreground focus, asking clarification on duplicate individual names, rejecting group/broadcast targets, protecting existing unsent drafts unless explicitly confirmed, and requiring single-use SHA-256-bound user approval (`Approve & Send`) before clicking Send once and checking outgoing `.message-out` DOM evidence (`PREPARED → AWAITING_APPROVAL → AUTHORIZED → DISPATCHING → VERIFYING → SENT`, or strict non-retry `UNCERTAIN` on failure).
- **Controlled Local Fixture vs Live Compatibility**: End-to-end Chromium interactions are verified against a dedicated local acceptance fixture (`createWhatsAppFixtureServer()`, explicitly badged `LOCAL TEST FIXTURE`). Live `https://web.whatsapp.com` compatibility inspection verified origin detection and read-only session probing (`Is WhatsApp logged in?` completed in `30 ms`) without UA spoofing or auto-sending, and observed WhatsApp Web returning its browser compatibility gate (`"WhatsApp works with Google Chrome 100+"`) to Electron 45's default user agent (`YASHNA/0.2.0 Chrome/156.0.8078.129 Electron/45.6.1`). Live WhatsApp Web messaging remains recorded as an open compatibility issue.

## Persistent personal memory & consent management (Phase 6, milestone 1)

- **Opt-In Encrypted Storage (`memory.sqlite`)**: Explicit personal memory is **disabled by default** (`enabled: false`, `YASHNA_MEMORY_ENABLED=false`) and stored in a dedicated OS-key-protected AES-256-GCM SQLite database (`memory.sqlite`) under Electron's per-user `userData` directory—completely separate from `browser.sqlite`, `tasks.sqlite`, Chrome cookies, recordings, and model weights.
- **Consent Controls & Memory Center UI**: Normal windows include **Memory Center** with explicit opt-in consent, **Pause memory** / **Resume memory** / **Disable memory** controls (which immediately halt new captures and retrieval while preserving existing encrypted rows on disk), explicit **Clear all memories** permanent erasure, retention policy selection (`1–3650` days, default `90`), search, category filter, manual Add/Edit/Delete, and unencrypted plaintext JSON export with mandatory warning disclosure. Future Phase 6 M2–M4 scopes (**Behavioral observation**, **Routine learning**, and **Proactive suggestions**) remain locked off.
- **Voice & Text Commands + Conflict Resolution**: Supports deterministic commands (`"Remember that I prefer short answers"`, `"Remember that this website is my college portal"`, `"Remember that I prefer C++"`, `"What do you remember about me?"`, `"Update my preference to Python"`, `"Forget Python"`, `"Clear all saved memories"`, `"Disable memory"`, `"Pause memory"`) with conflict detection (`rev N -> rev N+1`), single-use `Confirm personal memory` authorization cards, sensitive secret/password/OTP/cookie rejection, and bounded personalized command retrieval (e.g., `"Open my college portal"` still requires clicking **Approve** before navigating). Private browsing windows exclude Memory Center and fail closed across every layer.

## Validate

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pip check
```

Read PROGRESS.md for the handoff, TASKS.md for acceptance criteria, and ARCHITECTURE.md for module boundaries.
