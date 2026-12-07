# Ordered roadmap

1. Foundation. Package the local FastAPI service, validate configuration, test health, document boundaries and verify the initial upstream commit.
2. Desktop browser. Milestone 1 single-view implementation and backend lifecycle tests are in place. Verify the graphical smoke test on Windows. Milestone 2 implements independent tabs, targeted navigation, reordering and cleanup. Run its native crash, shortcut and session tests on Windows. Milestone 3 implements encrypted history and bookmark collections. Run the native Windows key-store and restart smoke tests. Milestone 4 implements native, user-authorized downloads and a session-scoped Downloads panel. Verify the native dialogs, Explorer integration and pause/resume on Windows. Milestone 5 adds opt-in encrypted workspace checkpoints, crash recovery and lazy tab restoration. Verify the native recovery prompt and login continuity on Windows. Next implement isolated private browsing and verify that private tabs leave no application history, workspace, download or behavioral records.
3. Central AI. Implement a typed command envelope, deterministic intent routing, a local model provider, plan validation, policy checks, timeouts and cancellation. Test ambiguous instructions and denial before enabling writes.
4. Voice. Deliver push-to-talk first, then local wake detection, VAD, speech synthesis and uncertain-command clarification. Evaluate with Indian English samples and background noise.
5. Automation. Implement capability-scoped navigation, read and interaction tools. Add foreground/background scheduling and verified adapters. Test target changes, interruptions, login expiry and uncertain send outcomes.
6. Memory and learning. Introduce consent, SQLite migrations, protected storage, semantic retrieval, inspect/edit/export/delete, private-mode exclusion, and opt-in routine suggestions.
7. Hardening and performance. Test across process boundaries, verify emergency stop, profile isolation, restart recovery, latency and memory on target hardware. Review dependency risks.
8. Windows release. Produce an installer and validate install, upgrade, uninstall and data retention on a clean Windows machine.

Record actual measurements and acceptance results in PROGRESS.md before advancing each phase.
