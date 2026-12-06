# YASHNA

Yashna is a personal, Windows-first Chromium browser project. The first working component is a local FastAPI process with one read-only liveness endpoint. The desktop interface, voice, model inference and automation are planned milestones.

## Run on Windows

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
