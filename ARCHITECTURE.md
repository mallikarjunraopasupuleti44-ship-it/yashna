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

## Single-view desktop

Electron main owns a BrowserWindow for the bundled React interface and a sibling native WebContentsView for websites. Only the shell has a sandbox-compatible preload. Main checks the sender, top-level frame and exact shell URL before accepting navigation, history or snapshot requests. The shell subscribes to typed state changes. The guest has a separate persistent partition, no preload, and no Node integration. Site data stays in Chromium. Browser history controls currently apply only to the live view.

The desktop starts the project virtual environment's Python directly, without a shell. Its separate entry point binds an OS-assigned loopback port before reporting it over stdout. Main probes the real health endpoint every two seconds with a timeout. Closing the parent pipe signals Uvicorn to drain and exit on both Windows and Linux. Main waits for the child and flushes cookies before destroying the window, with a five-second fallback for an unresponsive child. A child crash marks the backend unavailable. The guest retains independent navigation.

Dependencies are pinned in desktop/package-lock.json. The shell requires Node 24 for development, plus disk space for Electron and the platform build tools distributed by npm. Desktop startup does not load models or require a GPU inference runtime. Windows x64 packages are represented in the lockfile. Device resource measurements and Windows runtime acceptance are pending.
