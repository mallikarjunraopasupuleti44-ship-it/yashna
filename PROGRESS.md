# Development handoff

## Phase 1 foundation

Implemented the FastAPI application factory, read-only health route, environment settings, console lifecycle logging, loopback launcher and automated tests. Package layout is backend/yashna for runtime code and backend/tests for regression coverage. The seven root documents contain the permanent handoff.

Verified on Linux with CPython 3.12.16 in an isolated environment. Nine pytest cases passed. Ruff lint, format and pip dependency checks passed. A separate live process answered GET /health with HTTP 200 at a configured loopback port, omitted a query marker from its logs and completed application shutdown.

The official private repository displayed its empty-repository setup page and identified main as the initial branch. Local Git uses that remote as origin. Publication should be verified against the remote branch tip. The Git CLI initially lacked credentials in the development host.

## Phase 2, milestone 1

Phase 1 was published at 83153a0. The desktop package now contains React chrome, an isolated Chromium WebContentsView, a persistent guest session, address and history controls, a restricted preload API and a managed backend. The new Python desktop entry point leaves the standalone service intact.

Validated on Linux with Node 24 and CPython 3.12. Nine existing backend tests, four desktop tests (URL policy, live backend lifecycle, missing interpreter and React shell controls), TypeScript, the production build, formatting, Ruff and pip checks passed. The Electron binary downloaded. The Playwright browser test attempted to launch Electron and was blocked before window creation because this environment denies Unix sockets. The browser test covers navigation, history, reload, guest isolation and persistent cookie reuse after relaunch.

Windows launch, interactive layout, sandbox behavior, real-site sign-ins and the browser smoke test remain unverified. Run the README desktop steps on a graphical Windows machine. Next implement independent tabs after the single-view smoke test passes. Bookmarks, downloads, private browsing, AI and voice remain pending.

## Phase 2, milestone 2

Started from a409653. Implemented the main-process tab manager, independent Chromium views, explicit tab-ID routing, native shortcuts and tab controls. Closing selects the adjacent tab or opens a fresh blank tab. Each tab reports navigation errors and renderer loss separately.

The existing graphical test was attempted before editing. Electron exited before creating a window because the Linux host denied its process-singleton socket. The expanded Playwright scenario includes background navigation, selection, reorder, native shortcuts, stale-ID rejection, renderer crash/reload and cookie persistence after restart. Windows and native graphical acceptance remain pending. No sandbox settings were relaxed.

Nine Python and six desktop tests pass, including tab lifecycle, ordering, identity, cleanup and shell synchronization. Production TypeScript build, desktop formatting, Ruff and Python dependency checks pass. Next implement saved history and bookmarks and verify persistence across restart.

## Phase 2, milestone 3

Implemented versioned encrypted SQLite storage in the desktop main process, opt-in normal-session history, retention, public-page and site-level privacy rules, and a separate trusted history/bookmark management window. Added search, sorting, date/folder filtering, reopening, deletion and bookmark editing. The standalone backend and its HTTP surface are unchanged.

Validated locally with nine Python and twelve desktop tests. Tests cover reopening a real database, migrating an existing schema, rejecting a newer schema, bookmark conflicts, expiry, private and failed visit exclusion, URL minimization, encrypted payloads, UI commands and IPC sender/frame checks. Four independent writer processes produced one row with the expected 200 visits. TypeScript, production bundles, formatting, Ruff and pip dependency checks passed. The installed Electron binary also loaded node:sqlite in Node mode.

Both native Playwright scenarios failed before window creation on this Linux host because Chromium's process-singleton socket was denied. Windows key wrapping, actual desktop interaction and full graphical restart acceptance remain pending. Unit tests use an injected test key protector. History restores recognized public or explicitly bookmarked pages precisely and other sites at their origin. Next milestone is user-controlled downloads.

## Phase 2, milestone 4

Started at 6c1f203. Implemented Electron DownloadItem handling in the normal profile, per-file native authorization and folder selection, tab/origin-scoped controls, independent progress events, conflict-safe completion and explicit open/reveal. The dedicated Downloads window retains status for this session. The backend and storage schemas are unchanged.

Linux validation includes nine backend tests and eighteen desktop tests, TypeScript, production bundles, Prettier, Ruff and pip checks. Download tests use an event-driven native-item test double with real filesystem operations. They cover denial, simultaneous transfers, cancellation, shutdown, interruption, resume eligibility, conflicts, tampered targets, scoped events, UI commands and IPC rejection. All three sandboxed Playwright scenarios were attempted. The host denied Chromium's process-singleton socket before window creation, including the live HTTP attachment scenario. Native transfer behavior, platform dialogs, Windows NTFS attributes and Explorer actions remain unverified on Windows.

Next milestone is browser session restoration. On a graphical Windows machine first run the README build and browser tests, then exercise the actual system dialogs and Explorer with a harmless text file. Download history and paused transfers are session-only. Abrupt termination can leave staging data in the selected folder.

## Phase 2, milestone 5

Started from bcbd1f1. Implemented atomic encrypted workspace saving, stable workspace and tab identities, authorized recovery, startup preferences and lazy native view creation. Startup settings are in the trusted history/bookmarks window. Normal login sessions continue to use Chromium's managed profile. The backend has no new endpoints.

Nine backend tests and 24 desktop tests passed on Linux. Separate Node processes wrote checkpoints and exited both gracefully and abruptly. Tests reopened the real database, checked selection and order, crash approval and loop suppression, future/corrupt snapshot rejection, private scope exclusions, expiry of restoration grants and deferred view creation. TypeScript, production bundles, formatting, Ruff, npm dependency resolution and pip checks passed.

All four sandboxed native Playwright scenarios were attempted. Chromium's process-singleton socket was denied before window creation. Actual Windows startup, native crash prompts, lazy Chromium view behavior, OS key wrapping and login continuity still require graphical verification. Next milestone is isolated private browsing.

## Phase 2, milestone 6

Started from b3cb19b. Each private window has its own memory-only Chromium guest session, trusted shell session, tab manager and Downloads panel. Users can open one from the toolbar or with Ctrl+Shift+N. Private guests have no history collector or workspace membership. The shared main-process privacy policy denies private and unknown sessions access to AI, memory and observation. The normal browser profile and encrypted storage schema are unchanged.

Nine backend tests and 30 desktop tests passed, including private scope authorization, isolated transfer controls, disposal, file retention, keyboard handling, UI indicators and IPC denial. The production bundles, TypeScript checks, Prettier, Ruff and dependency consistency checks passed. Policy and lifecycle tests use session doubles. Download tests use real temporary files.

All five native Playwright scenarios were attempted with Chromium sandboxing enabled. The Linux host denied the process-singleton socket before a window opened. The new scenario uses a local HTTP site to check same-window cookie and localStorage sharing, cross-window isolation, normal history counts, denied library access and workspace exclusion across restart. These native assertions still need a graphical run. On Windows run the README tests, then confirm real private download approval, cancellation on close and retention of a deliberately saved file using Explorer. OS key-store and native session cleanup also await Windows verification.

Next implement Phase 3's typed command envelope and deterministic read-only routing for an authorized normal tab. The privacy boundary is available for this work. Phase 2 native acceptance remains open.


## Phase 3, milestone 1

Started from f214e32. Implemented the Phase 3 Milestone 1 central AI brain foundation while preserving all Phase 1 and Phase 2 capabilities and privacy boundaries:

- **Typed command envelope & registry**: Added Pydantic command submission/envelope/error/result models (`CommandSubmission`, `CommandEnvelope`, `BrokerActionRequest`, `BrokerActionResult`, `TabTitleOutput`, `CommandResult`) and `ToolRegistry` enforcing read-only Milestone 1 capabilities (`tab.read_title`) and normal-scope constraints.
- **Deterministic routing & policy validation**: Added `IntentRecognizer` for simple English page-title commands with explicit refusal of write/script/shell/cookie/private requests and clarification prompts for ambiguous commands, paired with `CommandValidator` enforcing session identity, scope, capability, deadline, and strict argument schemas outside any language model.
- **Authenticated desktop channel & coordinator**: Added `DesktopChannelAuth` activated over the managed `stdin` pipe from `desktop/src/backend.ts` (`Authorization: Bearer` + `X-Yashna-Session`), locking `/v1/*` routes on unauthenticated or standalone `python -m yashna` launches (`HTTP 403`). Added `CommandCoordinator` with task states (`PENDING`, `ROUTING`, `VALIDATING`, `EXECUTING`, `COMPLETED`, `REJECTED`, `TIMED_OUT`, `CANCELLED`, `FAILED`), SSE streaming (`/v1/commands/{id}/events`), status re-reads, timeouts, and cancellation.
- **Main-process ActionBroker & Assistant sidebar**: Added `ActionBroker` in Electron main verifying window lifecycle, session identity, `PrivacyPolicy`, `TabManager` ownership, and `WebContents.session` before reading sanitized, untrusted `WebContents.getTitle()` text (`untrusted: true`) without JavaScript injection. Connected the React Assistant sidebar in normal windows (`AssistantClient` + `AssistantSidebar`) with Run/Cancel controls while keeping private windows isolated.
- **Local Ollama interface**: Added `LocalModelProvider`, `DisabledLocalModelProvider`, and loopback-restricted `OllamaLocalModelProvider` (`backend/yashna/ai/provider.py`, `LocalAISettings`) with no paid or external runtime dependencies.

Windows validation results (CPython 3.12.13, Node.js v24.14.1, Electron 45.6.1):

- Python: `pytest -q` passed (`17 passed` covering health, channel auth, registry policy, routing, private/unknown/unauthorized rejection, title sanitization, timeouts, cancellation, live `yashna.desktop` stdin handshake, and loopback Ollama stub filtering). `ruff check .`, `ruff format --check .`, and `pip check` passed.
- Desktop unit/integration (`npm test` in `desktop/`): `33 passed` (`0 failed`), covering `ActionBroker`, real Python `AssistantClient` round-trip/rejection/timeout/cancellation, React Assistant sidebar XSS safety, and all Phase 2 unit tests. `prettier --check --end-of-line auto` passed across all matched files (note: plain `npm run format` flags CRLF checkouts on Windows when `core.autocrlf=true`).
- Windows graphical Playwright (`npm run test:browser` with `ELECTRON_RUN_AS_NODE` unset and `chromiumSandbox: true`): `3 passed, 3 failed`. The new Phase 3 graphical test (`assistant reads the page title of an authorized normal tab and rejects private, closed and disallowed requests`) passed in 3.5s alongside bookmark management (5.9s) and download authorization (2.4s). Three pre-existing Phase 2 tests failed identically to the f214e32 Windows baseline: Playwright `.press("Control+t")` / `.press("Control+Shift+n")` did not trigger Electron `before-input-event` shortcuts in tests 1 and 5, and test 4 hit a strict locator collision between the blank strip tab and `+` button both named `"New tab"`.

Next milestone: expand Phase 3 read-only command capabilities, multi-step typed plan validation, and local Ollama intent/clarification testing before enabling any user-approved write actions.


## Phase 3, milestone 2

Started from f3761cd. Resolved all pre-existing Windows Playwright graphical test failures, expanded read-only normal-tab capabilities, added pre-validated multi-step execution planning, integrated local Ollama model discovery and inference, and upgraded the Assistant sidebar.

- **Graphical test fixes**: Changed blank strip tab labels in `desktop/src/ui.tsx` from `"New tab"` to `"Blank tab"` to resolve a real UI accessibility collision with `<button aria-label="New tab">+</button>`. Updated `desktop/test/browser.spec.ts` to dispatch `Ctrl+T`, `Ctrl+Tab`, `Ctrl+W`, and `Ctrl+Shift+N` through Electron's `webContents.sendInputEvent` (exercising `before-input-event` directly, since Playwright CDP `.press()` bypassed Electron's main-process hook), wait for initial site navigation before creating a second tab in Test 4, and check `BrowserWindow.getAllWindows().length === 1` alongside no `/private.html` pages (since Playwright `app.windows()` includes `WebContentsView` guests).
- **Read-only tool expansion**: Registered `tab.read_title`, `tab.read_url`, `tab.read_text`, `tab.read_headings_links`, `tab.read_metadata`, and `tab.summarize` (`EffectClass.READ_ONLY`, `normal` scope only). Added a fixed parameterless DOM inspector in `desktop/src/guest.ts` that excludes `<input>`, `<textarea>`, `<select>`, `[contenteditable]`, `<script>`, `<style>`, `[hidden]`, `[aria-hidden="true"]`, `display: none`, `visibility: hidden`, zero-opacity nodes, cookies, and web storage; `ActionBroker` strips credentials, queries, fragments, control/bidi chars, and marks all outputs `untrusted: true`.
- **Multi-step planning & revalidation**: Added `ExecutionPlan`, `PlanStep`, `PlanStepResult`, and `CommandValidator.validate_plan()` enforcing unique step IDs, acyclic forward dependencies, read-only capabilities, expected outputs, and authorized tab targets before execution. `CommandCoordinator` revalidates session identity, normal scope, cancellation, deadline, and live tab ownership before every step (including a `tab.read_metadata` check prior to `tab.summarize`). Untrusted webpage text cannot modify plans or permissions.
- **Hardware & local Ollama integration**: Inspected host hardware (`AMD Ryzen AI 7 350`, 8 cores / 16 threads, `23.3 GiB` total RAM / `4.68 GiB` free before model load, integrated `AMD Radeon 860M` Graphics with no CUDA GPU) and Ollama `0.30.7`. Detected existing local models (`llama3.2:latest` 2.0 GB, `qwen:latest` 2.3 GB, `moondream:latest` 1.7 GB) with no downloads required. Added `hardware.py` and `AutoDiscoveryLocalModelProvider` selecting `llama3.2:latest` when Ollama is running on loopback, keeping deterministic fast paths first and never falling back to paid/external APIs.
- **Assistant sidebar**: Displays command interpretation, deterministic vs. local-model source badge, per-step execution progress, clarification prompts, sanitized outputs, failure messages, and **Cancel** controls.

Validation results (CPython 3.12.13, Node.js v24.14.1, Electron 45.6.1):

- **Python deterministic & stub suite** (`pytest -q`, Ollama daemon stopped): `20 passed, 1 skipped` in `5.09s` (`test_ollama_real.py` skipped when daemon stopped); `ruff check .`, `ruff format --check .`, and `pip check` passed.
- **Real local Ollama tests** (`llama3.2:latest` running on CPU at `127.0.0.1:11434`, `2.6 GB` RAM / 4096 context via `ollama ps`):
  - `backend/tests/test_ollama_real.py` (`YASHNA_REQUIRE_REAL_OLLAMA=1`): `1 passed` in `22.98s` — cold initial load + multi-step plan `12,486 ms`, untrusted summarization `4,324 ms` (total command `8,421 ms`), unsupported rejection `1,652 ms`. (Previously measured warm multi-step planning `3,991 ms`.)
  - `desktop/test/ollama-real.test.mjs` (`YASHNA_REQUIRE_REAL_OLLAMA=1`): `1 passed` in `7.14s` (`6,796 ms` warm E2E plan + execution through `AssistantClient`, FastAPI, and `ActionBroker`; previously measured `15.75s` cold load E2E).
- **Desktop unit & integration tests** (`npm test` in `desktop/`, Ollama stopped): `33 passed, 1 skipped, 0 failed` (`34` tests total; `ollama-real.test.mjs` skipped when daemon stopped); `npx prettier --check --end-of-line auto` passed across all matched files.
- **Windows graphical Playwright suite** (`npm run test:browser` with `ELECTRON_RUN_AS_NODE` unset and `chromiumSandbox: true`): **7 passed** in `31.2s` — all six prior graphical scenarios plus the new Milestone 2 scenario verifying `tab.read_url`, `tab.read_headings_links`, `tab.read_text`, multi-step `tab.summarize`, clarification prompts, and exclusion of passwords, hidden inputs/divs, `javascript:` links, and cookies.

Remaining limitations: `llama3.2:latest` runs CPU-only on this host (`~12–16s` cold load, `~1.6–4.3s` warm inference), `AutoDiscoveryLocalModelProvider` requires the local Ollama service to be started if not already running, and `npm run format` without `--end-of-line auto` flags CRLF working-tree checkouts under `core.autocrlf=true`. Next milestone: explicit user-confirmed browser navigation/interaction proposals and multi-turn clarification workflows before enabling any sensitive write actions.


## Phase 3, milestone 3

Started from a9cb47d. Implemented capability-scoped, user-authorized browser actions, a single-use cryptographic approval engine enforced across Python and Electron main, in-memory multi-turn clarification, real execution verification, and Windows graphical acceptance tests.

- **User-authorized browser capabilities**: Registered seven `EffectClass.USER_ACTION` normal-scope tools (`tab.navigate`, `tab.open_new`, `tab.reload`, `tab.go_back`, `tab.go_forward`, `tab.switch`, and `tab.activate_link`) in `backend/yashna/commands/registry.py` and `desktop/src/action-broker.ts`, while keeping `EffectClass.WRITE` (arbitrary DOM clicks, forms, messaging, purchases, scripts, shell) disabled.
- **Single-use ActionProposal engine**: Added `TaskState.AWAITING_APPROVAL`, canonical SHA-256 `binding_digest` over action parameters, target tab identity, live `docRevision`, source URL, session ID, expiration, and command ID (`validator.py`), `POST /v1/commands/{id}/approve` and `/reject` (`app.py`), and a separate main-process single-use approval registry (`ActionBroker.authorizeApproval`). Rejects unapproved execution (`APPROVAL_REQUIRED`), replays (`APPROVAL_REPLAYED`), expiry (`APPROVAL_EXPIRED`), tampered digests/parameters (`APPROVAL_INVALIDATED`), and live revision or destination changes between proposal and execution.
- **Multi-turn conversational intelligence**: Added volatile in-memory `ConversationStore` (`conversation.py`), follow-up refinement handling without retyping the original verb (including vague portal queries asking for name then exact `http(s)` URL, tab/link index disambiguation, contextual references, cancellation, and `POST /v1/conversation/reset`), plus **Approve**, **Reject**, and **Reset** controls in `desktop/src/ui.tsx`.
- **Execution verification**: Added `docRevision` tracking, `NavigationHistory` entry inspection, blocked redirect capture, HTTP error (`>= 400`) detection, and `navigateVerified` / `reloadVerified` / `goHistoryVerified` in `desktop/src/guest.ts` so failed loads, blocked redirects, closed tabs, and vanished links always report failure instead of false completion.

Validation results (CPython 3.12.13, Node.js v24.14.1, Electron 45.6.1, Windows):

- **Python deterministic & stub suite** (`pytest -q`, Ollama daemon stopped): **23 passed, 2 skipped** in `7.40s` (`test_ollama_real.py` skipped when daemon stopped); `ruff check .`, `ruff format --check .` (`26 files`), and `pip check` passed.
- **Real local Ollama tests** (`llama3.2:latest` on CPU, `127.0.0.1:11434`, `2.6 GB` resident RAM / `4096` context via `ollama ps`, `free_ram_before_mb=5641` -> `free_ram_after_mb=2925`):
  - `backend/tests/test_ollama_real.py` (`YASHNA_REQUIRE_REAL_OLLAMA=1`): **2 passed** in `31.47s` — cold initial load + multi-step read plan `15,522 ms` (`total_ms=15,532`), untrusted summarization `4,524 ms` (`total_ms=9,983`), unsupported booking refusal `2,272 ms`, and unfamiliar action proposal (`tab.reload`) + user approval + execution `2,964 ms` planning (`2,968 ms` total).
  - `desktop/test/ollama-real.test.mjs` (`YASHNA_REQUIRE_REAL_OLLAMA=1`): **1 passed** in `11.81s` (`11,491 ms` end-to-end across `AssistantClient`, FastAPI, `llama3.2:latest`, single-use Approve, and `ActionBroker` for both multi-step reading and `tab.reload`).
- **Desktop unit & integration tests** (`npm test` in `desktop/`, Ollama stopped): **36 passed, 1 skipped, 0 failed** (`37` tests total; `ollama-real.test.mjs` skipped when daemon stopped); `npx prettier --check --end-of-line auto` passed across all matched files.
- **Windows graphical Playwright suite** (`npm run test:browser` with `ELECTRON_RUN_AS_NODE` unset and `chromiumSandbox: true`): **8 passed** in `35.8s` — all seven existing graphical scenarios plus the new Milestone 3 graphical acceptance test verifying multi-turn college portal clarification, `tab.navigate`, `tab.go_back`, `tab.go_forward`, `tab.reload`, `tab.activate_link`, `tab.open_new`, `tab.switch`, **Approve**/**Reject** controls, stale `docRevision` invalidation, blocked `file://` redirect detection, HTTP 500 failure reporting, blocked DOM clicks, and context reset.

Remaining limitations: `llama3.2:latest` runs CPU-only (`~15.5s` cold load, `~2.3–4.5s` warm inference), conversational context is strictly in-memory for the current process, and `AutoDiscoveryLocalModelProvider` requires the local Ollama service to be started manually or externally if not running. Next milestone: **Phase 4 — Voice** (push-to-talk local STT/TTS, VAD, wake detection, and spoken clarification on Indian English samples and background noise).
