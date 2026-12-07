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
