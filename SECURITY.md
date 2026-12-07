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
