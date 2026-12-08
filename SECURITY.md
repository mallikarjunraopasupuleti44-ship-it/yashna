# Security and privacy

## Current service

The supported launcher binds to 127.0.0.1, checks the HTTP Host header, disables proxy headers and access logging, and exposes only read-only liveness. Lifecycle messages go to the console. Local processes can query health. Host validation alone provides no caller authentication. Keep privileged endpoints disabled until the desktop channel authenticates each request.

## Required controls for later phases

- Keep the trusted shell, untrusted sites and AI workers in separate processes. Expose narrow typed tools with explicit capabilities. Treat page text, accessibility labels, downloads and model outputs as untrusted data.
- Bind external communication permission to the actual destination and content. Require additional confirmation for ambiguous, financial, destructive or sensitive actions. Respect login, CAPTCHA and site security boundaries.
- Keep security policy outside model and learning outputs. Emergency stop cancels queued work and prevents new effects. Report any effect already dispatched as pending verification.
- Default behavioral observation to off. Pause observation at collection. Private mode disables capture, derived analytics and behavioral logs. Exclude sensitive form fields, password managers, credentials, OTPs, payment data and raw message bodies from observation.
- Use Windows-backed key protection for sensitive persisted data. Limit retention, implement inspection and deletion, and protect derived indexes and exports. Keep action logs limited to redacted event type, outcome and timing.
- Keep secrets, local databases, browser sessions, private communications, audio, model artifacts and logs outside Git. Review staged content for every commit. Report security issues privately to the owner using sanitized reproduction details.

The desktop shell applies a local-only content security policy and validates IPC callers. Website renderers have sandboxing and context isolation enabled. The main process restricts navigations and redirects to HTTP(S), rejects embedded credentials in address input, denies new windows and site permissions, and gates website downloads on explicit per-file authorization. The guest has no preload bridge. Avoid recording navigation payloads or sign-in data in application logs. Persisted website sessions remain within the user's Chromium profile.

Browser history is opt-in. Data minimization runs before persistence. The collector never reads form fields, request bodies or page text. It discards embedded credentials, strips query strings and fragments, and reduces unclassified addresses and titles to site-level entries. Explicit bookmark creation previews the normalized address and accepts a user-authored label. Common password-reset, invite, session and token link paths are rejected. Users should review bookmark addresses and labels before saving.

A private or unknown Chromium partition must never receive the normal history capability. The collector checks actual session identity and persistence in main. No behavioral records are created. The trusted library window is the only IPC principal allowed to query or modify stored collections. Websites have no storage preload. No HTTP or WebSocket storage endpoints exist. A future privileged backend transport must authenticate each request before exposing one.

Record contents and folder labels are encrypted at rest. SQLite exposes schema, row counts, opaque lookup digests, timestamps, visit counts and retention settings. Encryption protects copied database contents, subject to OS key-store protection. It does not isolate data from code already running with the user's unlocked account privileges. Linux basic_text and unknown key stores are rejected. Database reset or key regeneration is never used to recover an unreadable existing key.

## Download security

The native download handler checks the registered guest web contents, live tab ID, session and Chromium-reported initiating origin. Only HTTP(S) resources and same-origin blob downloads from HTTP(S) initiators are eligible. The default shell session denies downloads. Each private window has a separate in-memory transfer registry, and its broker rejects AI download capabilities.

Both approval and folder selection happen in the trusted main process. Web content, task consumers and the Downloads renderer have no path-selection or approval IPC. The panel accepts ID-based controls after verifying the exact sender, frame, document and window lifecycle. Warnings use the filename and reported MIME type. Metadata remains in memory. Runtime filesystem errors returned to the UI are generic.

The engine strips path components, reserved Windows names, alternate-stream separators, control and direction-changing characters. It stages each authorized transfer separately inside the canonical destination. Publication requires a regular file and creates a non-overwriting hard link. Open and reveal recheck parent and file identity, size and modification time. This assumes the user's OS account and chosen folder are trustworthy. Completed files are opened only through a user action. Cleanup targets only the allocated staging file and its expected partial.

## Session restoration

Saving the normal workspace is a separate opt-in preference. Only the explicitly registered normal profile participates. Saved entries require a normal-scope marker, unique UUIDs, valid selection and restorable HTTP(S) addresses. The restore policy removes queries and fragments, rejects embedded credentials and recognized capability links, and stores most pages at origin granularity. Chromium manages cookies in its own profile. Workspace records contain no cookies, headers, titles, form values, POST payloads, download state, AI plans or behavioral observations.

Only the local library window's validated top frame may configure or clear workspace settings. Startup navigates using a new URL load; it does not restore serialized Chromium history or replay inputs. Clearing the workspace rotates its identifier, disables collection and removes the configured site list. The existing encrypted-store failure policy also applies to workspaces. Corrupt workspace data never triggers a reset of the bookmarks database.

## Private browsing boundary

Privacy follows the main process's registered session identity. The renderer cannot select a partition, request a mode change for an existing tab, or use a tab ID from another window. Private website views have no privileged preload. Private chrome cannot invoke the normal library and restore handlers. Deny private and unknown sessions before granting any future AI read, write, observation or memory capability, including background subscriptions.

Private download approval explains that the selected file remains on disk. Closing the window discards transfer metadata and cancels pending transfers. An abrupt process exit can leave download partials in the chosen folder. This feature limits YASHNA's local records. Websites and network services can retain their own logs, and operating-system swap, crash dumps, endpoint tools and explicitly saved files are outside the browser's cleanup boundary.


## Central AI and command channel

Privileged `/v1/commands*`, `/v1/channel/status`, and `/v1/capabilities` routes stay disabled (`HTTP 403`) unless the desktop parent process activates the single-use `DesktopChannelAuth` credential over its private `stdin` pipe. Every request must pass constant-time `Authorization: Bearer` token verification, exact `X-Yashna-Session` matching, and loopback `Host` checks. Tokens never appear in CLI arguments, URLs, renderers, or application logs.

Security policy lives outside the language model and runs fail-closed before and after intent routing. Phase 3 Milestone 1 permits only the read-only `tab.read_title` capability against an explicitly authorized normal tab; private scopes, unknown scopes, closed or cross-window tabs, unmaterialized lazy tabs, non-normal sessions, write actions, arbitrary JavaScript execution, shell execution, cookies, and credentials are rejected. Untrusted page titles are stripped of control and directional override characters, capped at 256 characters, tagged `untrusted: true`, and rendered as plain text in React.


In Milestone 2, read-only DOM inspection (`tab.read_text`, `tab.read_headings_links`) runs only a fixed parameterless extractor inside the isolated guest renderer that explicitly skips `<input>`, `<textarea>`, `<select>`, `[contenteditable]`, `<script>`, `<style>`, `[hidden]`, `[aria-hidden="true"]`, `display: none`, `visibility: hidden`, and zero-opacity nodes, and never touches cookies or web storage. URL extraction strips embedded credentials, query parameters, and fragments and discards non-HTTP(S) links. Multi-step `ExecutionPlan` graphs are validated and frozen prior to execution, authorization and tab identity are revalidated before every step, and webpage content marked `untrusted: true` cannot modify plans, invoke capabilities, or cross tab/window boundaries.

In Milestone 3, navigation, tab switching, history navigation, reload, and visible link interaction require an explicit single-use `ActionProposal` confirmed by the user in the trusted shell chrome. Neither language models nor webpage renderers can approve proposals or register execution grants in `ActionBroker`. Approvals bind cryptographically via `binding_digest` to exact parameters, authorized tab ID, live `docRevision`, sanitized page URL, session ID, expiration, and command ID, and are consumed once and invalidated immediately on tab change, revision drift, or mismatch. Arbitrary DOM element clicks, form submissions, external messaging, purchases, script execution, and shell access remain disabled, and multi-turn conversational context stays strictly in volatile process memory.

## Push-to-talk local voice security (Phase 4, milestone 1)

Microphone capture activates strictly upon explicit user push-to-talk action; no wake-word or background ambient listening exists in this milestone. `ShellMicGate` limits Electron `defaultSession` media permission checks and requests solely to `"audio"` inside the live normal shell window's top-level `index.html` frame while actively armed, denying camera/video, subframes, library/download child windows, guest website sessions (`persist:yashna-browser`), and all private window partitions. Private windows omit voice controls, hold zero voice IPC handlers, and fail closed with HTTP `403` on `/v1/voice/transcribe` if `execution_scope` is not `"normal"`.

Audio buffers remain strictly transient in memory (`persisted_audio: false`), are cleared after inference or cancellation, and never touch Git or local sqlite/logs. Speech recognition outputs are untrusted text only—they never act as speaker authentication, grant permissions, or bypass `ActionProposal` user approval. Speech models (`base.en` / `small.en`) load offline (`local_files_only=True`) once cached and require explicit opt-in (`YASHNA_STT_ALLOW_DOWNLOAD=true`) before fetching uncached weights.

## Continuous wake listening, TTS & echo safeguards (Phase 4, milestone 2)

Continuous `"Hey Yashna"` wake listening is disabled by default (`wake_enabled=False`) and starts only after explicit user opt-in in the normal browser window. Toggling wake listening off, closing the window, entering global **Mic off**, or switching to a private browsing window immediately stops Chromium media tracks (`track.stop()`), closes `AudioContext`, disarms `ShellMicGate`, and calls `unload()` on backend Sherpa-ONNX weights while resetting Silero VAD buffers. `FasterWhisperTranscriber` runs strictly on push-to-talk captures or bounded post-wake VAD utterances and never continuously transcribes ambient room audio.

To prevent self-triggering or recursive command loops from speaker output, `ContinuousWakeManager` and the trusted Electron renderer maintain coordinated playback echo suppression (`/v1/voice/tts/playback` plus a `500 ms` trailing echo guard after TTS completes). Even when speech prompts an **Awaiting approval** action or asks for **Awaiting clarification**, spoken replies never approve `ActionProposal` requests — manual user approval in the shell chrome remains mandatory. Synthesized WAV bytes stay transiently in memory (`persisted_audio: false`), play via Web Audio under `default-src 'none'` CSP without touching disk or network, and all `/v1/voice/*` routes (`settings`, `wake/chunk`, `wake/reset`, `tts/synthesize`, `tts/cancel`, `tts/playback`, `spoken/*`) fail closed with HTTP `403` for private or non-normal scopes, while Private windows omit **Mic off**, **Wake word**, **Push to talk**, and TTS settings completely.
