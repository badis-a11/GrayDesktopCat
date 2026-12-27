"""Tests for the single-instance guard and its local IPC channel."""

from __future__ import annotations

import time
import uuid

import pytest

from src.utils import single_instance
from src.utils.single_instance import (
    MESSAGE_QUIT,
    MESSAGE_SHOW,
    SERVER_NAME,
    SingleInstanceGuard,
    notify_running_instance,
)


@pytest.fixture
def server_name():
    name = f"GrayDesktopCatTest-{uuid.uuid4().hex[:10]}"
    yield name
    # Best-effort cleanup in case an assertion failed before guard.close().
    from PyQt6.QtNetwork import QLocalServer

    QLocalServer.removeServer(name)


def _pump(app, condition, attempts: int = 50) -> bool:
    for _ in range(attempts):
        app.processEvents()
        if condition():
            return True
        time.sleep(0.01)  # give the OS time to deliver pipe events
    return condition()


def test_protocol_constants_are_stable():
    from src.main import build_parser

    assert SERVER_NAME == "GrayDesktopCat.Instance.v1"
    assert MESSAGE_SHOW == "SHOW"
    assert MESSAGE_QUIT == "QUIT"
    # --quit is the public entry point the Inno Setup script invokes.
    assert build_parser().parse_args(["--quit"]).quit is True


def test_second_guard_cannot_listen_while_first_is_active(qt_application, server_name):
    first = SingleInstanceGuard(server_name)
    second = SingleInstanceGuard(server_name)
    try:
        assert first.listen() is True
        assert first.is_listening() is True
        assert first.listen() is True  # idempotent

        assert second.listen() is False
        assert second.is_listening() is False

        # Closing the primary releases the name for the next launch.
        first.close()
        assert first.is_listening() is False
        assert second.listen() is True
        assert second.is_listening() is True
    finally:
        first.close()
        second.close()


def test_messages_round_trip_between_processes(qt_application, server_name):
    guard = SingleInstanceGuard(server_name)
    received: list[str] = []
    guard.messageReceived.connect(received.append)
    try:
        assert guard.listen() is True
        assert notify_running_instance(MESSAGE_SHOW, server_name) is True
        assert _pump(qt_application, lambda: received == [MESSAGE_SHOW])

        assert notify_running_instance(MESSAGE_QUIT, server_name) is True
        assert _pump(qt_application, lambda: received == [MESSAGE_SHOW, MESSAGE_QUIT])
    finally:
        guard.close()


def test_notify_returns_false_when_no_instance_is_listening(qt_application, server_name):
    # Never started: nothing is listening on this unique name.
    assert notify_running_instance(MESSAGE_SHOW, server_name, timeout_ms=100) is False


def test_stale_socket_is_recovered_with_reset_and_listen(qt_application, server_name):
    first = SingleInstanceGuard(server_name)
    assert first.listen() is True
    # Simulate a crashed process leaving its socket file behind: release the
    # handle without Qt's normal cleanup path, then try to listen again.
    first._server.close()
    leftover = SingleInstanceGuard(server_name)
    try:
        # Either the OS cleaned up immediately (listen succeeds) or a stale
        # entry remains and reset_and_listen() clears it.
        if not leftover.listen():
            assert notify_running_instance(MESSAGE_SHOW, server_name, timeout_ms=100) is False
            assert leftover.reset_and_listen() is True
        assert leftover.is_listening() is True
    finally:
        leftover.close()


def test_guard_ignores_empty_connections(qt_application, server_name):
    guard = SingleInstanceGuard(server_name)
    received: list[str] = []
    guard.messageReceived.connect(received.append)
    try:
        assert guard.listen() is True
        from PyQt6.QtNetwork import QLocalSocket

        socket = QLocalSocket()
        socket.connectToServer(server_name)
        assert socket.waitForConnected(500)
        socket.disconnectFromServer()
        socket.waitForDisconnected(500)
        qt_application.processEvents()
        assert received == []
        # Channel still works after the empty connection.
        assert notify_running_instance(MESSAGE_SHOW, server_name) is True
        assert _pump(qt_application, lambda: received == [MESSAGE_SHOW])
    finally:
        guard.close()


def test_unix_socket_is_private_to_the_current_user(qt_application, server_name):
    import os
    import stat
    import sys

    guard = SingleInstanceGuard(server_name)
    try:
        assert guard.listen() is True
        if sys.platform != "win32":
            path = guard._server.fullServerName()
            if path and os.path.exists(path):
                assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
            else:  # pragma: no cover - abstract namespace sockets on some platforms
                pytest.skip("socket is not a filesystem path on this platform")
    finally:
        guard.close()


def test_constants_exported_from_module():
    assert single_instance.MESSAGE_SHOW == "SHOW"
    assert single_instance.MESSAGE_QUIT == "QUIT"
    assert callable(single_instance.notify_running_instance)
