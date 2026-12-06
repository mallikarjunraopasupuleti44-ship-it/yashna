# Requirements

| Area | Required behavior | Acceptance evidence |
| --- | --- | --- |
| Foundation | Local CPU-only service, bounded configuration, minimal logs, free runtime | Clean install, health response, invalid configuration fails, automated tests |
| Browser | Standalone Windows Chromium browser with tabs, history, bookmarks, downloads and persistent sessions | Restart retains normal session and bookmarks. Private browsing leaves no behavioral record. |
| Actions | Universal typed actions with site adapters, background execution and verified results | Authorized message reaches the intended chat once. Session expiry pauses and ambiguous outcomes remain explicit. |
| Intelligence | English commands, deterministic fast path, interchangeable local models, validated multistep plans | Unknown or ambiguous commands clarify. Timeout and cancellation stop outstanding work. |
| Voice | Hey Yashna, local STT/TTS, Indian English, noise handling, VAD and visible listening state | Measure recognition in quiet/noisy conditions. Cancel before a side effect. |
| Memory | Authorized short- and long-term context, semantic retrieval, inspection, correction, export and deletion | Editing or deleting a record updates its derived index. Sensitive inputs are excluded before capture. |
| Learning | Opt-in patterns, preferences and user corrections produce suggested reusable workflows | Repeated activity yields an inspectable suggestion. Activation requires user choice. |
| Security | Isolate tools, validate untrusted page content, require scoped authorization, confirm sensitive actions, support emergency stop and pause | Exercise denied, ambiguous, cancelled, private and paused paths before enabling actions. |
| Operations | Local-first, modular, tested and documented. No mandatory paid services. | Each milestone has a reproducible check, status entry and verified upstream commit. |
