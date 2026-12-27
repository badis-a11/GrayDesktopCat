"""Single-instance guard and tiny IPC channel for GrayDesktopCat.

A second launch forwards a request to the instance that is already running and
exits instead of placing a second cat on the desktop.  The installer also uses
the channel: ``GrayDesktopCat.exe --quit`` asks the pet to save its position and
exit cleanly before files are upgraded or removed.

Implemented with Qt Network's local sockets (named pipes on Windows, Unix domain
sockets elsewhere), so no extra dependency is required.
"""

from __future__ import annotations

import os
import sys
import time

from PyQt6.QtCore import QCoreApplication, QEventLoop, QObject, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

#: Logical server name shared by all instances of the application.
SERVER_NAME = "GrayDesktopCat.Instance.v1"

#: Ask the running instance to show its pet window.
MESSAGE_SHOW = "SHOW"
#: Ask the running instance to quit (used by the installer/uninstaller).
MESSAGE_QUIT = "QUIT"


def notify_running_instance(
    message: str,
    server_name: str = SERVER_NAME,
    timeout_ms: int = 500,
) -> bool:
    """Send ``message`` to the running instance.

    Returns True when a server accepted the connection and the message was
    flushed to it, False when no instance is listening.
    """
    socket = QLocalSocket()
    socket.connectToServer(server_name)
    if not socket.waitForConnected(timeout_ms):
        socket.abort()
        return False
    payload = message.encode("utf-8")
    if socket.write(payload) != len(payload):
        socket.abort()
        return False
    socket.flush()

    # On Windows the write is asynchronous and only completes once the event
    # loop runs (and a same-thread receiver has accepted the pipe). Pump events
    # until every byte has been written or the timeout expires; blocking in
    # waitForBytesWritten() would starve a receiver living in this thread.
    app = QCoreApplication.instance()
    if app is None:
        socket.waitForBytesWritten(timeout_ms)
    else:
        deadline = time.monotonic() + max(timeout_ms, 1) / 1000.0
        while socket.bytesToWrite() > 0:
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                break
            app.processEvents(
                QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents,
                min(remaining_ms, 25),
            )
    if socket.bytesToWrite() > 0:
        socket.abort()
        return False

    socket.disconnectFromServer()
    if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        socket.waitForDisconnected(min(timeout_ms, 200))
    return True


class SingleInstanceGuard(QObject):
    """Owns the local server socket that marks the primary instance."""

    messageReceived = pyqtSignal(str)

    def __init__(self, server_name: str = SERVER_NAME, parent: QObject | None = None):
        super().__init__(parent)
        self.server_name = server_name
        self._server = QLocalServer(self)
        # Note: leave the socket options at their defaults.  QLocalServer creates
        # user-only named pipes on Windows, and on Unix we tighten the socket
        # file permissions after listening.  Calling setSocketOptions() here made
        # Qt 6.10 accept duplicate listeners on the same Unix socket name.
        self._server.newConnection.connect(self._on_new_connection)

    # ------------------------------------------------------------------ lifecycle
    def _restrict_socket_permissions(self) -> None:
        """Make the Unix domain socket accessible only to the current user."""
        if sys.platform == "win32":
            return
        path = self._server.fullServerName()
        if not path:
            return
        try:
            os.chmod(path, 0o600)
        except OSError:  # pragma: no cover - unusual filesystems / platforms
            pass

    def listen(self) -> bool:
        """Try to become the primary instance. Returns False when one already exists."""
        if self._server.isListening():
            return True
        # Windows lets several servers share one pipe name, so listen() alone
        # cannot detect a running instance: try to connect to it first.
        probe = QLocalSocket()
        probe.connectToServer(self.server_name)
        if probe.waitForConnected(200):
            probe.disconnectFromServer()
            return False
        probe.abort()
        if self._server.listen(self.server_name):
            self._restrict_socket_permissions()
            return True
        return False

    def reset_and_listen(self) -> bool:
        """Clear a stale socket left by a crashed instance and listen again."""
        self._server.close()
        QLocalServer.removeServer(self.server_name)
        if self._server.listen(self.server_name):
            self._restrict_socket_permissions()
            return True
        return False

    def close(self) -> None:
        if self._server.isListening():
            self._server.close()

    def is_listening(self) -> bool:
        return self._server.isListening()

    # ------------------------------------------------------------------ connections
    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            # Read even if the wait reports failure: the sender may already
            # have disconnected, and empty messages are ignored below.
            if not socket.bytesAvailable():
                socket.waitForReadyRead(250)
            message = bytes(socket.readAll()).decode("utf-8", "replace").strip()
            socket.disconnectFromServer()
            socket.deleteLater()
            if message:
                self.messageReceived.emit(message)
