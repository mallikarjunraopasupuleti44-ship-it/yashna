# YASHNA

Yashna is a personal, Windows-first Chromium browser project. The desktop shell combines independent Chromium tabs with a local FastAPI health service. Voice, model inference and automation are later milestones.

## Launch the desktop on Windows

Use 64-bit Python 3.12 and Node.js 24 with npm. From the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd desktop
npm ci
npm start
```

The initial installation downloads packages and Electron. Enter an HTTPS address or hostname and press Enter. Back, Forward and Reload operate on the selected tab. The sidebar reserves space for the assistant. The backend indicator shows whether the managed local service answers health checks. If unavailable, browsing remains usable. Check the root virtual environment and relaunch the desktop to restart the service.

Use **Ctrl+T** or **+** to open a tab, **Ctrl+Tab** to cycle in strip order and **Ctrl+W** or **×** to close the selected tab. Click a tab title to select it. The left and right chevrons move it along the strip. Closing the last tab opens a blank one. Switching tabs preserves their live pages and independent navigation history. If a page crashes, select that tab and use Reload.

Normal browsing uses a named profile in Electron's per-user application data directory. Persistent cookies and site storage survive restart subject to the site's expiration rules. Popups, downloads and permission prompts are blocked in this milestone, which limits some login flows.

Run `npm test`, `npm run format` and, in a graphical desktop session, `npm run test:browser` from desktop/. The browser test uses a temporary profile and a local HTTP fixture. No real account is needed.

## Run the standalone backend on Windows

Install 64-bit CPython 3.12. From the repository root in PowerShell run the following. The initial dependency installation needs internet access. Running the service requires only the local machine.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m yashna
```

In a second PowerShell window run `Invoke-RestMethod http://127.0.0.1:8765/health`. The JSON response is `{"status":"ok"}`. Stop the process with Ctrl+C. On Linux substitute `python3.12` for the launcher and `.venv/bin/python` for the environment interpreter.

## Configuration

| Variable | Default | Accepted values |
| --- | --- | --- |
| YASHNA_PORT | 8765 | 1–65535 |
| YASHNA_LOG_LEVEL | INFO | INFO, WARNING, ERROR, CRITICAL |

Set variables in the launching shell, for example `$env:YASHNA_PORT = "8770"`. The launcher binds IPv4 loopback. An occupied port causes startup to fail. Health reports that this process can serve an HTTP request. Future components will have independent readiness checks.

## Validate

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pip check
```

Read PROGRESS.md for the handoff, TASKS.md for acceptance criteria, and ARCHITECTURE.md for module boundaries.
