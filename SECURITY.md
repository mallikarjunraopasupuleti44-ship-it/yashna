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

The desktop shell applies a local-only content security policy and validates IPC callers. Website renderers have sandboxing and context isolation enabled. The main process restricts navigations and redirects to HTTP(S), rejects embedded credentials in address input, denies new windows and site permissions, and prevents downloads. The guest has no preload bridge. Avoid recording navigation payloads or sign-in data in application logs. Persisted website sessions remain within the user's Chromium profile. Private browsing is pending.

Browser history is opt-in. Data minimization runs before persistence. The collector never reads form fields, request bodies or page text. It discards embedded credentials, strips query strings and fragments, and reduces unclassified addresses and titles to site-level entries. Explicit bookmark creation previews the normalized address and accepts a user-authored label. Common password-reset, invite, session and token link paths are rejected. Users should review bookmark addresses and labels before saving.

A private or unknown Chromium partition must never receive the normal history capability. The collector checks actual session identity and persistence in main. No behavioral records are created. The trusted library window is the only IPC principal allowed to query or modify stored collections. Websites have no storage preload. No HTTP or WebSocket storage endpoints exist. A future privileged backend transport must authenticate each request before exposing one.

Record contents and folder labels are encrypted at rest. SQLite exposes schema, row counts, opaque lookup digests, timestamps, visit counts and retention settings. Encryption protects copied database contents, subject to OS key-store protection. It does not isolate data from code already running with the user's unlocked account privileges. Linux basic_text and unknown key stores are rejected. Database reset or key regeneration is never used to recover an unreadable existing key.
