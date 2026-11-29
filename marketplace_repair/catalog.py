"""Use the Home Assistant WebSocket API for Marketplace operations."""

from contextlib import contextmanager, nullcontext
import json
import os
from socket import create_connection

from repair import unique_keys


class CoreUnavailable(ValueError):
    """The connection or the outcome of a request could not be confirmed."""


class CommandRejected(ValueError):
    """Core returned an explicit error for a specific request."""

    def __init__(self, code):
        self.code = code
        super().__init__("Marketplace rejected the request.")


def request(socket, request_id, command, *, timeout=10, **fields):
    socket.send(json.dumps({"id": request_id, "type": command, **fields}))
    message = receive(socket, timeout)
    if message.get("type") != "result" or message.get("id") != request_id:
        raise CoreUnavailable("Core returned an unexpected Marketplace response.")
    if message.get("success") is False:
        error = message.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        raise CommandRejected(code if isinstance(code, str) else None)
    if message.get("success") is not True:
        raise CoreUnavailable("Core returned an unexpected Marketplace result.")
    return message.get("result")


def receive(socket, timeout=10):
    try:
        message = json.loads(socket.recv(timeout=timeout), object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as error:
        raise CoreUnavailable("Core returned an unreadable Marketplace response.") from error
    if not isinstance(message, dict):
        raise CoreUnavailable("Core returned an unexpected Marketplace response.")
    return message


@contextmanager
def core_socket(url, token, *, address=None):
    """Open a bounded connection without using system proxies."""
    # The standalone CLI and read-only discovery do not use a WebSocket client.
    try:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
    except ImportError as error:
        raise ValueError("The Marketplace WebSocket client is unavailable. Rebuild the repair app.") from error

    try:
        connection = create_connection(address, timeout=5) if address else nullcontext()
        with connection as raw:
            with connect(
                url, sock=raw, proxy=None, open_timeout=5, close_timeout=2,
                max_size=16 * 1024 * 1024,
            ) as socket:
                if receive(socket).get("type") != "auth_required":
                    raise CoreUnavailable("Core did not accept the Marketplace connection.")
                socket.send(json.dumps({"type": "auth", "access_token": token}))
                if receive(socket).get("type") != "auth_ok":
                    raise ValueError("Core did not authorize the Marketplace connection. Sign in again.")
                yield socket
    except (OSError, WebSocketException) as error:
        raise CoreUnavailable("Could not connect to Marketplace on Core.") from error


def marketplace_info(socket, request_id):
    info = request(socket, request_id, "marketplace/info")
    if not isinstance(info, dict) or info.get("stage") != "running":
        raise CoreUnavailable("Marketplace is still starting. Wait for it to open and try again.")
    return info


def integration_catalog(socket, request_id):
    rows = request(socket, request_id, "marketplace/repositories/list", categories=["integration"])
    if not isinstance(rows, list):
        raise CoreUnavailable("Core returned an unexpected Marketplace repository list.")
    catalog = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(repo_id := row.get("id"), str) or repo_id in catalog:
            raise CoreUnavailable("Core returned an invalid or duplicate Marketplace repository ID.")
        catalog[repo_id] = row
    return catalog


def marketplace_catalog():
    """Return integration summaries after Marketplace finishes initializing."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise ValueError("The Supervisor token is unavailable. Restart the repair app.")
    with core_socket("ws://supervisor/core/websocket", token) as socket:
        marketplace_info(socket, 1)
        catalog = integration_catalog(socket, 2)
    # Default repositories are marked only once the integration catalog is loaded.
    if not any(row.get("category") == "integration" and row.get("custom") is False for row in catalog.values()):
        raise ValueError("Marketplace has no loaded integration catalog. Open Marketplace and preview again.")
    return catalog
