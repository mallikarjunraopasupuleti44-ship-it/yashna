# Developing YASHNA

Read README.md, ARCHITECTURE.md, REQUIREMENTS.md, SECURITY.md, PROGRESS.md and TASKS.md before editing. Inspect working tree, upstream, branch and history. Preserve existing work. Implement one testable milestone at a time, keep the runtime local and free, and report only verified capabilities.

Use README.md commands to run tests, lint, formatting and dependency checks. Exercise changed process entry points. Add focused regression tests. Keep dependencies restricted to the current milestone and document Windows and hardware validation status.

After each development task, update PROGRESS.md and any affected requirements, decisions, roadmap or setup instructions. Review the diff and the staged file list, inspect for private data, commit intended changes and push to the configured official upstream. Verify the remote branch hash against local HEAD. Report the hash, checks, changed modules, outstanding issues and the next task. Skip empty commits. Never force-push, rewrite shared history or overwrite unrelated changes. On divergence fetch and inspect both histories before integration. Request owner input for destructive conflicts.

The official repository is https://github.com/mallikarjunraopasupuleti44-ship-it/yashna. Never write credentials to this project or expose them in logs. Follow SECURITY.md when adding tools, storage or observation.
