"""Authenticated local desktop channel for privileged backend routes."""

from __future__ import annotations

import re
import secrets
import threading

_TOKEN_RE = re.compile(r"^[A-Za-z0-9._~+/-]{32,512}$")
_SESSION_RE = re.compile(r"^[A-Za-z0-9-]{8,128}$")


class ChannelError(Exception):
    """Base error for desktop channel authentication."""


class ChannelUnavailableError(ChannelError):
    """Raised when the desktop channel has not been authenticated."""


class ChannelUnauthorizedError(ChannelError):
    """Raised when bearer credentials are missing or invalid."""


class ChannelForbiddenError(ChannelError):
    """Raised when the session identity does not match the launch channel."""


class DesktopChannelAuth:
    """Per-launch shared-secret verifier for Electron main <-> FastAPI."""

    def __init__(
        self,
        token: str | None = None,
        session_id: str | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._token: str | None = None
        self._session_id: str | None = None
        self._activated = False
        if token is not None or session_id is not None:
            if token is None or session_id is None:
                raise ValueError("Both token and session_id are required")
            self.activate(token, session_id)

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._activated

    @property
    def session_id(self) -> str | None:
        with self._lock:
            return self._session_id

    def activate(self, token: str, session_id: str) -> None:
        """Bind the per-launch credential and session identity once."""
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            raise ValueError("Invalid desktop channel token")
        if not isinstance(session_id, str) or not _SESSION_RE.fullmatch(session_id):
            raise ValueError("Invalid desktop session identifier")
        with self._lock:
            if self._activated:
                raise ValueError("Desktop channel is already activated")
            self._token = token
            self._session_id = session_id
            self._activated = True

    def verify(
        self,
        authorization: str | None,
        session_header: str | None,
    ) -> str:
        """Verify request credentials in constant time and return session_id."""
        with self._lock:
            activated = self._activated
            expected_token = self._token
            expected_session = self._session_id

        if not activated or expected_token is None or expected_session is None:
            raise ChannelUnavailableError("Desktop channel unavailable")

        if not isinstance(authorization, str) or not authorization.startswith(
            "Bearer "
        ):
            raise ChannelUnauthorizedError("Unauthorized")

        provided_token = authorization[7:]
        if not provided_token or not secrets.compare_digest(
            provided_token, expected_token
        ):
            raise ChannelUnauthorizedError("Unauthorized")

        if not isinstance(session_header, str) or not secrets.compare_digest(
            session_header, expected_session
        ):
            raise ChannelForbiddenError("Session identity mismatch")

        return expected_session
