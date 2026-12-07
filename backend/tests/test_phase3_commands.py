import asyncio
import json
import logging
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from yashna.ai import DisabledLocalModelProvider, OllamaLocalModelProvider
from yashna.app import create_app
from yashna.auth import DesktopChannelAuth
from yashna.commands import (
    BrokerActionRequest,
    BrokerActionResult,
    CapabilityNotAllowedError,
    CommandCoordinator,
    CommandSubmission,
    EffectClass,
    IntentRecognizer,
    TabTitleOutput,
    TaskState,
    ToolDefinition,
    ToolRegistry,
)
from yashna.commands.registry import ReadTitleArgs
from yashna.config import LocalAISettings, validate_loopback_ollama_url


class StubDispatcher:
    def __init__(
        self,
        *,
        title: str = "Example Page",
        delay_seconds: float = 0.0,
        ok: bool = True,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        self.title = title
        self.delay_seconds = delay_seconds
        self.ok = ok
        self.error_code = error_code
        self.error_message = error_message
        self.dispatched: list[BrokerActionRequest] = []
        self.cancelled_ids: list[str] = []

    async def dispatch(
        self, action: BrokerActionRequest, timeout_seconds: float
    ) -> BrokerActionResult:
        self.dispatched.append(action)
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        if not self.ok:
            return BrokerActionResult(
                action_id=action.action_id,
                ok=False,
                error_code=self.error_code or "TAB_UNAVAILABLE",
                error_message=self.error_message or "Tab unavailable.",
            )
        return BrokerActionResult(
            action_id=action.action_id,
            ok=True,
            data={
                "tab_id": action.tab_id,
                "title": self.title,
                "is_blank": not bool(self.title),
                "untrusted": True,
                "source": "normal_browser_tab",
            },
        )

    async def cancel(self, command_id: str) -> None:
        self.cancelled_ids.append(command_id)


def _auth_headers(token: str, session_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-Yashna-Session": session_id,
    }


def test_privileged_routes_disabled_without_desktop_auth():
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/v1/channel/status").status_code == 403
        assert client.get("/v1/capabilities").status_code == 403
        resp = client.post(
            "/v1/commands",
            json={
                "instruction": "What is the page title?",
                "authorized_tab_id": str(uuid4()),
                "execution_scope": "normal",
            },
        )
        assert resp.status_code == 403


def test_desktop_channel_authentication_and_no_secret_logs(caplog):
    token = "a" * 64
    session_id = str(uuid4())
    auth = DesktopChannelAuth(token=token, session_id=session_id)
    with pytest.raises(ValueError, match="already activated"):
        auth.activate("b" * 64, str(uuid4()))

    with (
        caplog.at_level(logging.DEBUG, logger="yashna"),
        TestClient(
            create_app(desktop_auth=auth), base_url="http://127.0.0.1"
        ) as client,
    ):
        assert client.get("/v1/channel/status").status_code == 401
        assert (
            client.get(
                "/v1/channel/status",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/v1/channel/status",
                headers=_auth_headers(token, str(uuid4())),
            ).status_code
            == 403
        )
        ok = client.get(
            "/v1/channel/status",
            headers=_auth_headers(token, session_id),
        )
        assert ok.status_code == 200
        payload = ok.json()
        assert payload["authenticated"] is True
        assert payload["session_id"] == session_id
        assert payload["capabilities"] == ["tab.read_title"]

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert token not in joined_logs
    assert session_id not in joined_logs


def test_tool_registry_blocks_writes_and_private_scope():
    registry = ToolRegistry()
    assert registry.list_names() == ["tab.read_title"]
    with pytest.raises(CapabilityNotAllowedError):
        registry.register(
            ToolDefinition(
                name="tab.submit_form",
                description="Write action",
                effect_class=EffectClass.WRITE,
                allowed_scopes=frozenset({"normal"}),
                requires_authorized_tab=True,
                default_deadline_ms=5000,
                max_deadline_ms=10000,
                input_model=ReadTitleArgs,
                output_model=TabTitleOutput,
            )
        )
    with pytest.raises(CapabilityNotAllowedError):
        registry.register(
            ToolDefinition(
                name="tab.read_private",
                description="Private scope",
                effect_class=EffectClass.READ_ONLY,
                allowed_scopes=frozenset({"normal", "private"}),
                requires_authorized_tab=True,
                default_deadline_ms=5000,
                max_deadline_ms=10000,
                input_model=ReadTitleArgs,
                output_model=TabTitleOutput,
            )
        )


def test_deterministic_routing_and_policy_rejection():
    async def run() -> None:
        session_id = str(uuid4())
        tab_id = str(uuid4())
        dispatcher = StubDispatcher(title="YASHNA Docs")
        coordinator = CommandCoordinator(dispatcher=dispatcher)

        for phrase in [
            "What is the page title?",
            "get page title",
            "Read the tab title please.",
            "Show current website title",
        ]:
            res = await coordinator.execute(
                CommandSubmission(
                    instruction=phrase,
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                ),
                session_id=session_id,
                expected_session_id=session_id,
            )
            assert res.state == TaskState.COMPLETED
            assert res.capability == "tab.read_title"
            assert res.output == {
                "tab_id": tab_id,
                "title": "YASHNA Docs",
                "is_blank": False,
                "untrusted": True,
                "source": "normal_browser_tab",
            }

        assert len(dispatcher.dispatched) == 4

        # Private, unknown scope, and unauthorized session never reach dispatcher.
        for bad_scope, expected_code in [
            ("private", "PRIVATE_TAB_DENIED"),
            ("unknown", "SCOPE_DENIED"),
        ]:
            rejected = await coordinator.execute(
                CommandSubmission(
                    instruction="What is the page title?",
                    authorized_tab_id=tab_id,
                    execution_scope=bad_scope,
                ),
                session_id=session_id,
                expected_session_id=session_id,
            )
            assert rejected.state == TaskState.REJECTED
            assert rejected.error is not None
            assert rejected.error.code == expected_code

        wrong_session = await coordinator.execute(
            CommandSubmission(
                instruction="What is the page title?",
                authorized_tab_id=tab_id,
                execution_scope="normal",
            ),
            session_id=str(uuid4()),
            expected_session_id=session_id,
        )
        assert wrong_session.state == TaskState.REJECTED
        assert wrong_session.error is not None
        assert wrong_session.error.code == "UNAUTHORIZED_SESSION"

        # Unsafe/write instructions and tampered requested_capability are rejected.
        for unsafe in [
            "execute javascript alert(1)",
            "read cookies",
            "run powershell command",
            "send message to friend",
            "submit payment form",
        ]:
            denied = await coordinator.execute(
                CommandSubmission(
                    instruction=unsafe,
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                ),
                session_id=session_id,
                expected_session_id=session_id,
            )
            assert denied.state == TaskState.REJECTED
            assert denied.error is not None
            assert denied.error.code == "CAPABILITY_NOT_ALLOWED"

        tampered = await coordinator.execute(
            CommandSubmission(
                instruction="What is the page title?",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                requested_capability="tab.execute_js",
            ),
            session_id=session_id,
            expected_session_id=session_id,
        )
        assert tampered.state == TaskState.REJECTED
        assert tampered.error is not None
        assert tampered.error.code == "CAPABILITY_NOT_ALLOWED"

        ambiguous = await coordinator.execute(
            CommandSubmission(
                instruction="check this",
                authorized_tab_id=tab_id,
                execution_scope="normal",
            ),
            session_id=session_id,
            expected_session_id=session_id,
        )
        assert ambiguous.state == TaskState.REJECTED
        assert ambiguous.error is not None
        assert ambiguous.error.code == "AMBIGUOUS_INTENT"
        assert ambiguous.clarification is not None
        assert len(dispatcher.dispatched) == 4

    asyncio.run(run())


def test_untrusted_title_sanitization_timeout_and_cancellation():
    async def run() -> None:
        session_id = str(uuid4())
        tab_id = str(uuid4())

        dirty_dispatcher = StubDispatcher(
            title="  <script>x</script>\x00\u202e" + ("A" * 300)
        )
        coord = CommandCoordinator(dispatcher=dirty_dispatcher)
        res = await coord.execute(
            CommandSubmission(
                instruction="Get page title",
                authorized_tab_id=tab_id,
                execution_scope="normal",
            ),
            session_id=session_id,
            expected_session_id=session_id,
        )
        assert res.state == TaskState.COMPLETED
        assert res.output is not None
        assert "\x00" not in res.output["title"]
        assert "\u202e" not in res.output["title"]
        assert len(res.output["title"]) == 256
        assert res.output["untrusted"] is True

        # Timeout test
        slow_dispatcher = StubDispatcher(delay_seconds=1.0)
        slow_coord = CommandCoordinator(dispatcher=slow_dispatcher)
        timed_out = await slow_coord.execute(
            CommandSubmission(
                instruction="Get page title",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                deadline_ms=150,
            ),
            session_id=session_id,
            expected_session_id=session_id,
        )
        assert timed_out.state == TaskState.TIMED_OUT
        assert timed_out.error is not None
        assert timed_out.error.code == "TIMED_OUT"
        assert slow_dispatcher.cancelled_ids == [timed_out.command_id]

        # Cancellation test
        cancel_dispatcher = StubDispatcher(delay_seconds=2.0)
        cancel_coord = CommandCoordinator(dispatcher=cancel_dispatcher)
        initial = cancel_coord.submit(
            CommandSubmission(
                instruction="Get page title",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                deadline_ms=5000,
            ),
            session_id=session_id,
            expected_session_id=session_id,
        )
        await asyncio.sleep(0.05)
        cancelled = await cancel_coord.cancel(initial.command_id)
        assert cancelled.state == TaskState.CANCELLED
        assert cancelled.error is not None
        assert cancelled.error.code == "CANCELLED"
        assert cancel_coord.get(initial.command_id).state == TaskState.CANCELLED
        assert cancel_dispatcher.cancelled_ids == [initial.command_id]

    asyncio.run(run())


def test_http_command_and_broker_roundtrip_and_cancellation():
    token = "t" * 64
    session_id = str(uuid4())
    tab_id = str(uuid4())
    auth = DesktopChannelAuth(token=token, session_id=session_id)
    headers = _auth_headers(token, session_id)

    with TestClient(
        create_app(desktop_auth=auth), base_url="http://127.0.0.1"
    ) as client:
        # Reject extra envelope fields
        bad_env = client.post(
            "/v1/commands",
            headers=headers,
            json={
                "instruction": "What is the page title?",
                "authorized_tab_id": tab_id,
                "execution_scope": "normal",
                "unexpected": True,
            },
        )
        assert bad_env.status_code == 422

        # Submit valid command, wait briefly for EXECUTING pending_action, post broker result
        created = client.post(
            "/v1/commands",
            headers=headers,
            json={
                "instruction": "What is the page title?",
                "authorized_tab_id": tab_id,
                "execution_scope": "normal",
                "deadline_ms": 5000,
            },
        )
        assert created.status_code == 200
        command_id = created.json()["command_id"]

        pending = None
        for _ in range(50):
            snapshot = client.get(f"/v1/commands/{command_id}", headers=headers).json()
            if snapshot["pending_action"] is not None:
                pending = snapshot["pending_action"]
                break
            time.sleep(0.01)
        assert pending is not None
        assert pending["capability"] == "tab.read_title"
        assert pending["tab_id"] == tab_id

        ack = client.post(
            f"/v1/commands/{command_id}/actions/{pending['action_id']}/result",
            headers=headers,
            json={
                "action_id": pending["action_id"],
                "ok": True,
                "data": {
                    "tab_id": tab_id,
                    "title": "Live HTTP Title",
                    "is_blank": False,
                    "untrusted": True,
                    "source": "normal_browser_tab",
                },
            },
        )
        assert ack.status_code == 200

        # SSE stream emits final COMPLETED state
        with client.stream(
            "GET", f"/v1/commands/{command_id}/events", headers=headers
        ) as stream:
            body = "".join(stream.iter_text())
        assert "COMPLETED" in body
        assert "Live HTTP Title" in body

        # Cancel path via HTTP
        c2 = client.post(
            "/v1/commands",
            headers=headers,
            json={
                "instruction": "What is the page title?",
                "authorized_tab_id": tab_id,
                "execution_scope": "normal",
                "deadline_ms": 5000,
            },
        ).json()["command_id"]
        cancelled = client.post(f"/v1/commands/{c2}/cancel", headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] == "CANCELLED"


def test_desktop_process_stdin_handshake_and_shutdown():
    token = "s" * 64
    session_id = str(uuid4())
    proc = subprocess.Popen(
        [sys.executable, "-I", "-m", "yashna.desktop"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        port_line = proc.stdout.readline().strip()
        port = int(port_line)
        base = f"http://127.0.0.1:{port}"

        # Before auth handshake, health works and privileged status is disabled.
        with urllib.request.urlopen(f"{base}/health", timeout=3) as resp:
            assert json.loads(resp.read().decode("utf-8")) == {"status": "ok"}

        req_pre = urllib.request.Request(f"{base}/v1/channel/status")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req_pre, timeout=3)
        assert err.value.code == 403

        # Activate channel over private stdin pipe.
        proc.stdin.write(
            json.dumps(
                {"type": "desktop_auth", "token": token, "session_id": session_id}
            )
            + "\n"
        )
        proc.stdin.flush()

        # Verify authenticated request succeeds.
        ok_data = None
        for _ in range(30):
            try:
                req_ok = urllib.request.Request(
                    f"{base}/v1/channel/status",
                    headers=_auth_headers(token, session_id),
                )
                with urllib.request.urlopen(req_ok, timeout=2) as resp:
                    ok_data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError:
                time.sleep(0.05)
        assert ok_data is not None
        assert ok_data["authenticated"] is True
        assert ok_data["session_id"] == session_id

        # Closing stdin triggers clean server shutdown.
        proc.stdin.close()
        assert proc.wait(timeout=8) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_ollama_provider_loopback_enforcement_and_untrusted_filtering(monkeypatch):
    with pytest.raises(ValueError, match="127.0.0.1"):
        validate_loopback_ollama_url("https://api.openai.com/v1")
    with pytest.raises(ValueError, match="127.0.0.1"):
        validate_loopback_ollama_url("http://user:pass@127.0.0.1:11434")

    monkeypatch.setenv("YASHNA_OLLAMA_ENABLED", "false")
    assert LocalAISettings.from_env().enabled is False
    assert asyncio.run(DisabledLocalModelProvider().health_check()) is False

    # Spin up local loopback stub representing Ollama /api/tags and /api/chat.
    next_content = '{"capability": "tab.read_title", "confidence": 0.92}'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/api/tags":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"models":[]}')
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            body = json.dumps({"message": {"content": next_content}}).encode("utf-8")
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = OllamaLocalModelProvider(
            model="llama3.2:3b",
            base_url=f"http://127.0.0.1:{server.server_port}",
        )
        assert asyncio.run(provider.health_check()) is True

        registry = ToolRegistry()
        recognizer = IntentRecognizer(registry=registry, local_model=provider)
        good = asyncio.run(
            recognizer.resolve("tell me what title this document displays")
        )
        assert good.status == "matched"
        assert good.capability == "tab.read_title"
        assert good.source == "local_model"

        # Untrusted model proposing a disallowed capability is rejected outside the model.
        next_content = '{"capability": "shell.exec", "confidence": 0.99}'
        bad = asyncio.run(
            recognizer.resolve("tell me what title this document displays")
        )
        assert bad.status == "ambiguous"
        assert bad.capability is None
    finally:
        server.shutdown()
        server.server_close()
