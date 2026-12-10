# Architecture

## Implemented foundation

The backend package under backend/yashna contains an application factory, validated environment configuration and a process entry point. FastAPI owns the HTTP contract. Uvicorn owns the listener. Pytest exercises the ASGI application in process. The service starts without filesystem state, model downloads, accounts, a GPU or cloud credentials.

## Target design

| Owner | Boundary and responsibility |
| --- | --- |
| Electron main | Own Chromium views, tab lifecycle, downloads, browser profiles and the Python child process. Restrict navigation schemes and validate sender and payload on each IPC route. |
| React/TypeScript chrome | Trusted local address bar, tabs, microphone indicator, action previews, approvals and stop controls. Use a narrow preload bridge. |
| Website renderer | Sandbox each web view, enable context isolation and disable Node integration. Keep credentials inside the Chromium session. |
| Python coordinator | Receive trusted shell commands, classify known intents deterministically, then use a local model provider for unfamiliar language. Validate typed plans before dispatch. |
| Action broker | Check policy, origin, tab identity, cancellation and approval immediately before execution. Use scoped Chromium interfaces and optional Playwright adapters. Use a separate background view when safe. |
| Voice worker | Local wake detection, voice activity detection and noise handling gate Faster-Whisper. Clarify low-confidence commands. Use Piper for local responses. |
| Memory and learning | SQLite for explicit preferences, provenance and consent. Keep short-term context in process. Create embeddings locally for approved records. Count recurring sequences before introducing scikit-learn models. |

Electron main will launch the backend on loopback and establish a per-launch authenticated channel before enabling privileged routes or WebSockets. Keep the credential outside web renderers, URLs and logs. Stream task transitions to the trusted UI. Disconnected clients can re-read task status by ID. Keep voice and model inference outside the browser UI thread and enforce deadlines per worker.

## Task lifecycle

Normalize the command, resolve intent, validate a typed plan, resolve targets, obtain scoped authorization, execute and verify. Each action specifies a target, effect class, deadline and observable postcondition. Use bounded retries for read-only steps. An ambiguous send result enters an unknown-outcome state and requires reconciliation before another attempt.

For a WhatsApp message, resolve the active profile and chat identity. Show a clarification if contacts match ambiguously. Bind authorization to that recipient and exact message. Recheck the chat identity immediately before sending, then inspect the outgoing message in that chat. An expired login pauses for user sign-in. Page text cannot authorize a send.

## Persistence and hardware decisions

Keep browser profiles independent from application memory. Private tabs use ephemeral partitions. Store application state outside the source tree under the Windows user profile. Protect sensitive memory and derived indexes with an OS-protected key before persistence. Apply edits and deletions to source records, derived embeddings and learned workflows together.

Phase 1 targets CPU-only CPython 3.12 with pinned direct dependencies. The development host verified Linux installation. Windows acceptance is pending. Ollama, speech models and vector libraries are deferred to their owning phases. Before pinning them, verify Windows wheels or binaries, Chromium compatibility, model licensing and real device RAM, disk and latency. Measure Indian English command accuracy and cancellation latency on the user's microphone. No GPU or model download is required by the foundation.

## Desktop shell

Electron main owns a BrowserWindow for the bundled React interface and a native WebContentsView for each website tab. Only the shell has a sandbox-compatible preload. Main checks the sender, top-level frame and exact shell URL before accepting navigation, history or snapshot requests. The shell subscribes to typed state changes. The guest has a separate persistent partition, no preload, and no Node integration. Site data stays in Chromium. Each live view owns its Chromium navigation history.

The desktop starts the project virtual environment's Python directly, without a shell. Its separate entry point binds an OS-assigned loopback port before reporting it over stdout. Main probes the real health endpoint every two seconds with a timeout. Closing the parent pipe signals Uvicorn to drain and exit on both Windows and Linux. Main waits for the child and flushes cookies before destroying the window, with a five-second fallback for an unresponsive child. A child crash marks the backend unavailable. The guest retains independent navigation.

Dependencies are pinned in desktop/package-lock.json. The shell requires Node 24 for development, plus disk space for Electron and the platform build tools distributed by npm. Desktop startup does not load models or require a GPU inference runtime. Windows x64 packages are represented in the lockfile. Device resource measurements and Windows runtime acceptance are pending.

## Tab ownership and targeting

Electron main owns an ordered TabManager and issues a random UUID per tab. Each entry owns one native view and its event-driven URL, title, history capabilities, loading state and error. Selection changes visibility and bounds. Inactive pages keep their renderer, normal Chromium background throttling and the same persistent normal-profile session. Reordering changes strip order without changing selection or identity. Closing removes the entry, detaches the native view and closes its web contents. Window shutdown disposes every tab without creating a replacement.

The shell sends the displayed tab ID with navigation and history commands. Main resolves the live ID after checking the sender. Commands for expired IDs fail; targeting another live tab does not select it. A renderer loss updates the affected entry and exposes Reload. Future AI tools will require separate authorization bound to a tab ID, origin, action and user-approved scope before using this routing. Tab IDs alone grant no access.

## Browser history and bookmarks

Electron main opens one SQLite repository beneath app.getPath("userData"). The desktop runtime supplies node:sqlite. The Python service retains its read-only health API. A separate sandboxed local window sends allowlisted library commands through a dedicated preload. Main authorizes the sender, top-level frame, exact local document and window lifecycle for every request. Opening a result resolves its stored ID and uses the existing tab navigation policy.

Only top-level committed HTTP(S) navigations with successful response status and a matching finished document reach collection. The source session must be the registered persistent normal profile. The repository rechecks consent inside the write transaction. This module has no observation stream or connection to an AI memory engine. Future memory storage needs a separate repository, consent policy and capture path.

Database schema migrations run in order under BEGIN IMMEDIATE and update user_version atomically. A newer unknown schema is rejected. WAL, a busy timeout, parameterized statements and a unique keyed URL digest per collection support multiple connections and atomic visit-count increments. Each history row holds the latest retained visit time and a cumulative count for its normalized address. Expiration removes the whole row after inactivity. Retention runs on startup, settings changes, access and an hourly timer.

URLs, titles and folder labels are encrypted together per record with AES-256-GCM, a fresh nonce and the keyed lookup digest as authenticated data. One random profile key is wrapped using Electron safeStorage and persisted inside the migration transaction. Search decrypts the selected collection for the trusted library window, then filters and sorts in memory. Very large collections have not been benchmarked. A folder is an encrypted user-assigned label, with no independent empty-folder record.

## Native downloads

A normal profile will-download callback binds each Electron DownloadItem to the originating guest and frame origin. Electron requires setSavePath during this callback, so main obtains per-item consent and the destination through synchronous native dialogs. Each approved item retains its own progress state and UUID. Native updated/done events drive the panel, including recoverable interruptions and terminal network failures. Other tabs and downloads have independent lifetimes.

The file layer uses a private per-transfer staging directory on the chosen volume. Atomic link creation selects the first available final name without overwriting; same-volume hard links retain the native downloaded file and its attributes. Unsupported filesystems can report finalization failure. Normal shutdown cancels items and waits up to 2.5 seconds for terminal callbacks before exiting. Restart resumption is outside this milestone.

Trusted future task code may obtain a capability scoped to one live, already-approved ID, tab and origin. Its control and event subscription methods target that transfer. The policy layer owns the native prompts, completed-file handles and path checks. No download IPC is exposed to website renderers or the Python service.

## Workspace lifecycle

SQLite migration 3 adds a singleton workspace record with versioned JSON encrypted using the existing OS-wrapped profile key and AES-GCM, with distinct authenticated data for this record. One atomic upsert covers startup preferences, stable workspace UUID, ordered normal-tab UUIDs and sanitized addresses, selected tab, run marker and recovery marker. The library and main shell retain separate authenticated IPC identities.

Main marks the run dirty before opening sites. On a clean launch it applies the chosen startup mode. On a dirty launch with an eligible saved layout it asks for a restore decision. Accepting recovery commits a guard before materializing the selected view. A second unclean exit during that run suppresses another recovery attempt. A corrupt, incomplete or unsupported record falls back to a blank tab and can be reset in Startup settings. Deserialization validates the full layout before creating views.

Normal tab changes schedule a coalesced checkpoint after 250 ms. Identical snapshots skip the database write. On window close, main captures the final layout before disposing the views and atomically saves it with the clean marker after shutdown work settles. A hard exit can lose edits since the last committed checkpoint. A deferred tab holds its UUID and minimized URL in memory until selection or targeted navigation requires a native view.

A future trusted broker may request a one-use restoration grant bound to the workspace UUID and current revision. The main-process caller supplies authorization. Consumption returns a validated layout and does not grant general browser, IPC or filesystem access. Configuration and checkpoint changes invalidate outstanding grants. Persistent identity is separate from execution authority.

## Private window isolation

Electron main creates two unique in-memory partitions per private window. One hosts its website views and the other hosts trusted chrome and its Downloads panel. Partition names are random, omit Electron's persistence prefix and are created with HTTP caching disabled. Private windows allocate independent tab managers. Only tabs within the same private window share cookies, logins and site storage. Website views use the existing sandboxed HTTP(S) navigation policy.

The private window controller receives no repository, workspace or AI broker. Its guest factory installs no visit recorder. Checkpoint capture enumerates the normal tab manager only. The privacy policy checks the actual Electron Session object and its persistence. History, workspace and future AI callers require the registered normal session and authorization. Observation, memory and learning are disabled across both modes. Future integrations must resolve the target through its owning manager and evaluate this policy before reading a tab or subscribing to events.

Private chrome routes IPC through its own WebContents, checks the top frame and local document, and resolves tab and transfer IDs only inside its window. Closing stops IPC and downloads, destroys the chrome and tab views, waits for guest teardown, then clears both sessions' network connections, authentication caches, DNS caches and browsing data. The controller releases its registry entry after cleanup. Startup creates only the normal browser and never reuses a private partition identifier.


## Central AI command foundation

Electron main spawns the managed backend (`yashna.desktop`) and transmits a per-launch 256-bit secret token and session UUID over the private `stdin` pipe (`DesktopChannelAuth`) before verifying `/v1/channel/status` over loopback HTTP. Standalone `python -m yashna` instances never activate this channel and return HTTP 403 on privileged `/v1/*` routes.

In normal browser windows, `AssistantClient` posts a `CommandSubmission` to `POST /v1/commands` with the explicitly authorized tab ID, `normal` execution scope, and deadline budget, then streams state transitions (`PENDING` → `ROUTING` → `VALIDATING` → `EXECUTING` → `COMPLETED` / `REJECTED` / `TIMED_OUT` / `CANCELLED` / `FAILED`) via Server-Sent Events (`/v1/commands/{id}/events`).

The central Python `CommandCoordinator` uses deterministic English routing (`IntentRecognizer`) first, validates a frozen `CommandEnvelope` against `ToolRegistry` and `CommandValidator` (outside any model), and issues a scoped `BrokerActionRequest` (`tab.read_title`). Electron main's `ActionBroker` verifies the window lifecycle, session identity, `PrivacyPolicy`, live `TabManager` ownership, and actual `WebContents.session` before reading `WebContents.getTitle()` directly without JavaScript injection. Returned page titles are sanitized and marked `untrusted: true`. A loopback-only `LocalModelProvider` (`OllamaLocalModelProvider`) interface is defined under `backend/yashna/ai` for future local inference and stays disabled by default.


## Multi-step planning and local Ollama integration (Phase 3, milestone 2)

`ToolRegistry` exposes six read-only normal-scope tools: `tab.read_title`, `tab.read_url`, `tab.read_text`, `tab.read_headings_links`, `tab.read_metadata`, and `tab.summarize`. Deterministic routing remains the fast path for recognized English commands and multi-step combinations (`Get title and URL`, `Summarize this page`).

For unfamiliar commands, `AutoDiscoveryLocalModelProvider` lazily inspects host hardware (`hardware.py`) and loopback Ollama tags (`/api/tags`), selecting an instruction-capable installed model that fits local RAM (for example `llama3.2:latest`, excluding vision/embedding models and never downloading large models automatically or falling back to external APIs). Untrusted model outputs produce a candidate `ExecutionPlan` (`PlanStep[]`), which `CommandValidator.validate_plan()` verifies for step uniqueness, acyclic forward-only dependencies, read-only capabilities, expected output contracts, and authorized normal tab identity before any step runs.

`CommandCoordinator` executes validated steps sequentially and revalidates session identity, normal scope, cancellation, deadline budget, and tab ownership before every step (including a `tab.read_metadata` recheck prior to `tab.summarize`). In Electron main, `createGuest` exposes fixed, parameter-free read-only DOM extraction excluding form inputs, passwords, hidden elements, cookies, and storage, while `ActionBroker` sanitizes URLs, text, headings, and links as `untrusted: true`.

## User-authorized actions and multi-turn clarification (Phase 3, milestone 3)

`ToolRegistry` adds seven approval-gated `EffectClass.USER_ACTION` normal-scope tools (`tab.navigate`, `tab.open_new`, `tab.reload`, `tab.go_back`, `tab.go_forward`, `tab.switch`, and `tab.activate_link`) while `EffectClass.WRITE` remains disabled. Before dispatching any user-action step, `CommandCoordinator` runs a read-only preflight inspection (`tab.read_metadata` and live visible link checks for `tab.activate_link`), binds an immutable `ActionProposal` with a canonical SHA-256 `binding_digest` over action parameters, authorized tab ID, live document revision (`docRevision`), sanitized source URL, session ID, expiration timestamp, and command ID, and pauses in `TaskState.AWAITING_APPROVAL`.

`POST /v1/commands/{id}/approve` and `POST /v1/commands/{id}/reject` accept decisions only from the trusted main-process `AssistantClient`. On approval in `main.ts`, `AssistantClient` registers a matching single-use grant inside Electron's `ActionBroker`, which rejects replay (`APPROVAL_REPLAYED`), expiry (`APPROVAL_EXPIRED`), tampered parameters (`APPROVAL_INVALIDATED`), or stale `docRevision` / page URL before execution. `createGuest` verifies real Chromium load completion, blocked redirects (`BLOCKED_REDIRECT`), HTTP errors (`NAVIGATION_FAILED`), and renderer/tab teardown. `ConversationStore` holds multi-turn clarification and recent follow-up state strictly in memory per session and supports explicit reset (`POST /v1/conversation/reset`).

## Push-to-talk local speech recognition (Phase 4, milestone 1)

Push-to-talk microphone capture runs in the trusted normal Electron shell (`desktop/src/audio-capture.ts`) using Web Audio (`AudioContext` + `ScriptProcessorNode` routed through a zero-gain sink to avoid speaker feedback) and strictly releases media tracks and audio contexts immediately upon stop, max-duration cap, cancellation, or error. Electron main (`ShellMicGate` in `desktop/src/voice-client.ts`) arms `"media"` / `"audio"` permissions on `session.defaultSession` exclusively for `win.webContents`'s top-level `index.html` frame during an active push-to-talk capture, leaving website sessions (`persist:yashna-browser`), subframes, camera/video permissions, and private windows (`guests.profile` and `chrome.profile`) permanently denied.

Captured transient PCM/WAV audio travels through authenticated Electron IPC (`voice-status`, `voice-mic-arm`, `voice-transcribe`, `voice-cancel`) and loopback channel routes (`GET /v1/voice/status`, `POST /v1/voice/transcribe`, `POST /v1/voice/cancel`) to `backend/yashna/voice/`:

1. `audio.py` (`prepare_audio`) validates container/alignment/duration (`0.25s`–`15s`), strips DC offset, mixes stereo to mono, resamples cleanly to 16 kHz `float32`, and rejects silence (`SILENCE_DETECTED`) in pure Python/NumPy without touching disk or passing raw containers to FFmpeg/PyAV.
2. `engine.py` (`FasterWhisperTranscriber`) executes CPU `int8` inference using locally cached `faster-whisper` (`base.en` default, `local_files_only=True` unless `YASHNA_STT_ALLOW_DOWNLOAD=true`) inside a dedicated single-worker thread outside the browser UI thread and FastAPI event loop, applies Silero VAD (`vad_filter=True`), rejects silent/noisy/unintelligible/non-English audio (`NO_SPEECH_DETECTED`, `UNINTELLIGIBLE_SPEECH`, `UNSUPPORTED_LANGUAGE`), flags borderline acoustic confidence (`uncertain: true`) for transcript confirmation, supports cancellation tokens, and zeros/discards buffers in memory (`persisted_audio: false`).
3. Validated transcripts render in `.voice-transcript` and the editable command box prior to routing into `CommandCoordinator`, where deterministic routing (`tab.*`, `"Open a new tab."` clarification, `"Cancel the current task."` session task cancellation) runs first, local Ollama handles unfamiliar phrasing when active, and all single-use `ActionProposal` confirmations remain intact.

## Wake word, continuous VAD, Piper TTS & spoken dialogue (Phase 4, milestone 2)

1. **Streaming wake detection (`backend/yashna/voice/wake.py`)**: `SherpaOnnxWakeDetector` loads locally cached `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` (`Apache-2.0`, 16.8 MB int8 Zipformer KWS, ~24 MB RSS) on opt-in, configured with BPE keyword spellings (`yashna_keywords.txt`) for `"Hey Yashna"`. `ContinuousWakeManager` enforces explicit opt-in (`wake_enabled=False` default), anti-duplicate cooldown (`1800 ms`), echo suppression (`self._speaking` + `echo_guard_until`), immediate `unload()` when disabled, and single-worker offloading. Closed-vocabulary Vosk (`vosk-model-small-en-in-0.4`) rejected `"yashna"` (`FRR=1.000`), and custom OpenWakeWord model training requires generating/augmenting a multi-GB corpus with Docker/Piper synthetic negative datasets; OpenWakeWord custom export remains documented as an optional future custom wake-model upgrade path.
2. **Stateful continuous Silero VAD (`backend/yashna/voice/vad.py`)**: `StreamingSileroVad` maintains per-stream `(h, c, context)` recurrent state across 512-sample (32 ms) windows of bundled `silero_vad_v6.onnx`, driving `ContinuousVadStateMachine` through `standby` → `listening` (speech onset) → `utterance_complete` (`900 ms` trailing silence or `max_utterance_ms`) or `utterance_timeout` (`3800 ms` no-speech start timeout) before passing the completed PCM slice once to `FasterWhisperTranscriber` — Faster-Whisper never runs continuously on standby audio.
3. **Local TTS & spoken dialogue (`backend/yashna/voice/tts.py`, `spoken.py`)**: `PiperSpeechSynthesizer` keeps a warm single-worker `piper-tts` (`GPL-3.0-or-later`) instance loaded with natural English female voice `en_US-amy-medium` (22.05 kHz WAV in memory) plus Windows WinRT voice fallback discovery (`winrt:...`). `format_spoken_command_response` formats concise spoken acknowledgements, clarification questions, confirmation requests, verified task outcomes, and errors (`/v1/voice/spoken/{command_id}`). In Electron, `createWebAudioSpeaker()` (`desktop/src/audio-capture.ts`) plays decoded PCM via `AudioBufferSourceNode` + `GainNode` strictly in RAM inside the shell's `default-src 'none'` CSP boundary with instant `<5 ms` interruption, while `reportSpeechPlayback` + renderer `wakeSuppressRef` enforce echo lockout during playback and a 500 ms tail cooldown.
4. **Desktop continuous stream, settings & kill switch (`desktop/src/voice-client.ts`, `ui.tsx`)**: `ShellMicGate.armContinuous(true/false)` permits streaming continuous PCM downsampled to 16 kHz `pcm_s16le` strictly from the normal shell chrome while opted in, `AssistantSidebar` renders all 11 voice states (`Standby` through `Failed`) and auto-arms follow-up VAD after spoken clarification prompts, and the normal header displays `.mic-indicator` + global **Mic off** kill switch (`Ctrl`-safe immediate hardware, wake, and TTS teardown).

## Universal interaction & adapter engine (Phase 5, milestone 1)

1. **Isolated World webpage inspector & native executor (`desktop/src/guest.ts`, `lazy-tab.ts`)**: Runs structured accessible DOM extraction in Electron Isolated World `9001` (`YASHNA_ISOLATED_WORLD_ID`), strictly decoupled from guest page JavaScript (World `0`), assigning internal `refKey` tokens and skipping `<input type="hidden">`. Element interactions re-verify origin, navigation `epoch`, `docRevision`, visibility, enabled status, and unobstructed hit-testing via `document.elementFromPoint` before driving `webContents.sendInputEvent` / `webContents.insertText` / native `<select>` events and rechecking DOM postconditions (`value_match`, `checked`, `selected_option`, `scrollY`, click effects). Uncertain postconditions return `uncertain: true` without retrying.
2. **Opaque element binding & multi-step single-use broker (`desktop/src/action-broker.ts`, `assistant-client.ts`, `main.ts`)**: `ActionBroker` translates internal `refKey` tokens into random cryptographic `el_<12hex>` identifiers (`TabElementBindingCache`) invalidated across navigations or re-inspections, validates multi-step `approved_steps` grants sequentially with immediate pre-dispatch `usedSteps.add(stepId)` replay protection, enforces independent main-process sensitivity and submit blocks, maps unverified side effects to `UNCERTAIN_OUTCOME`, and exposes `revokeAllApprovals()` / `POST /v1/emergency-stop` / IPC `assistant-emergency-stop`.
3. **Versioned website adapters & verified coordinator (`backend/yashna/adapters/`, `commands/`)**: `ToolRegistry` registers read-only `page.inspect`, `page.wait_for` plus approval-gated `page.click`, `page.focus`, `page.type`, `page.clear`, `page.select_option`, `page.toggle_checkbox`, and `page.scroll` (22 capabilities total). `AdapterRegistry` resolves versioned `WebsiteAdapter` instances (`GenericWebAdapter`, `LocalAcceptancePortalAdapter`, plus forward-looking `WhatsAppWebAdapter`, `GmailWebAdapter`, `CollegePortalAdapter` scaffolds) to detect login expiry/QR prompts/CAPTCHAs, disambiguate matching controls with multi-turn follow-up (`ambiguous_element`), detect layout changes (`layout_changed`), enforce 11-field `PlanStep` contracts, verify outcomes via `ActionVerificationReport`, halt cleanly on `TaskState.UNCERTAIN`, and record stage latencies (`ExecutionMetrics`).

## Task scheduling, background execution & encrypted recovery (Phase 5, milestone 2)

1. **Scheduler, Workflows, Schedules & Resource Coordinator (`backend/yashna/automation/`)**:
   - `ResourceManager` (`resources.py`) bounds concurrent active tasks (`3`), read-only tasks (`3`), local Ollama inferences (`1`), queue depth (`32`), and task-owned background tabs (`4`), using writer-fair `_TabRWLock` (`tab_guard`) and Windows RSS telemetry (`get_process_rss_mb`) alongside voice pipeline coordination.
   - `TaskScheduler` (`scheduler.py`) drives priority aging (`-0.15/s`), dependency readiness checks, cooperative step-boundary pause/resume, `/v1/tasks/stream` SSE events (`allocate_task_tab`, `release_task_tab`, state updates, checkpoint payloads), `emergency_generation` revocation, and non-replaying restart restoration (`INTERRUPTED` vs `UNCERTAIN`).
   - `WorkflowRegistry` (`workflows.py`) compiles schema-validated workflows (`local_portal_catalog_read_v1`, `local_portal_catalog_search_v1`, `whatsapp_session_check_v1`), while `ScheduleManager` (`schedules.py`) executes in-runtime read-only localhost schedules (`once`, `interval`, `daily`) with local timezone handling, duplicate prevention, missed-run policies, and emergency halt flags.
2. **Non-Focus-Stealing Background Tabs & Encrypted Checkpoints (`desktop/src/`)**:
   - `tabs.ts`, `lazy-tab.ts`, and `guest.ts` materialize background task views at occluded z-index `0` (`prepareBackground`, `ensureBackgroundLayout`, `ensureViewportLayout`) behind `#ffffffff` foreground views while keeping active input focus undisturbed and releasing owned tabs on finish, cancel, failed `/attach-tab`, or Emergency Stop.
   - `task-store.ts` isolates sanitized opt-in checkpoints and schedules in AES-256-GCM encrypted `tasks.sqlite` protected via OS-backed `safeStorage` (`KeyProtector`, `PRAGMA secure_delete=ON`), synced by `main.ts` and managed in `ui.tsx` (`TasksPanel`).
