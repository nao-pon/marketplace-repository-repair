"""Exercise Marketplace lifecycle and installation responses without a live Core."""

from contextlib import nullcontext
import json
from socket import socket as tcp_socket
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from marketplace_repair import catalog, installation
from marketplace_repair.i18n import localize


ENDPOINT = installation.CoreEndpoint(("172.30.32.1", 8123))
CHANGES = (
    SimpleNamespace(target="new/first", target_id="100", domain="first"),
    SimpleNamespace(target="new/second", target_id="200", domain="second"),
)
INFO = {"stage": "running", "warning_accepted": True}


def result(request_id, response=None):
    return {"id": request_id, "type": "result", "success": True, "result": response}


def rejection(request_id, code):
    return {"id": request_id, "type": "result", "success": False, "error": {"code": code}}


def row(change, *, installed=False, status="default", version=""):
    return {
        "id": change.target_id, "full_name": change.target, "category": "integration", "domain": change.domain,
        "installed": installed, "status": status, "installed_version": version,
    }


class Socket:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.sent = []

    def send(self, message):
        self.sent.append(json.loads(message))

    def recv(self, *, timeout):
        message = next(self.responses)
        if isinstance(message, Exception):
            raise message
        return json.dumps(message)


class MarketplaceLifecycleTests(unittest.TestCase):
    @staticmethod
    def entry(state="loaded", disabled_by=None, entry_id="entry"):
        return {"domain": "marketplace", "entry_id": entry_id, "state": state, "disabled_by": disabled_by}

    def test_waits_for_config_entry_transition_and_verifies_the_result(self):
        running = self.entry()
        paused = self.entry("not_loaded", "user")
        for enabled, old, new in ((False, running, paused), (True, paused, running)):
            with self.subTest(enabled=enabled):
                socket = Socket(result(1, [old]), result(2, {"require_restart": False}), result(3, [new]))
                with patch.object(catalog, "supervisor_core_socket", return_value=nullcontext(socket)):
                    catalog.set_marketplace_enabled("entry", enabled=enabled)
                self.assertEqual(socket.sent, [
                    {"id": 1, "type": "config_entries/get", "domain": "marketplace"},
                    {"id": 2, "type": "config_entries/disable", "entry_id": "entry", "disabled_by": new["disabled_by"]},
                    {"id": 3, "type": "config_entries/get", "domain": "marketplace"},
                ])

    def test_rejects_unconfirmed_pause(self):
        for reply, after, error in (
            (result(2, {"require_restart": True}), [], "without restarting Core"),
            (result(2, {}), [], "invalid Marketplace lifecycle response"),
            (result(2, {"require_restart": False}), [result(3, [self.entry("unload_in_progress", "user")])], "finished unloading"),
            (rejection(2, "unauthorized"), [], "rejected the request"),
        ):
            with self.subTest(error=error):
                socket = Socket(result(1, [self.entry()]), reply, *after)
                with patch.object(catalog, "supervisor_core_socket", return_value=nullcontext(socket)):
                    with self.assertRaisesRegex(ValueError, error):
                        catalog.set_marketplace_enabled("entry", enabled=False)

    def test_recovery_leaves_an_already_running_or_different_entry_alone(self):
        for entry, error in (
            (self.entry(), None),
            (self.entry("not_loaded", "user", entry_id="other"), "configuration entry changed"),
            (self.entry("not_loaded", "integration"), "changed state"),
        ):
            with self.subTest(entry=entry):
                socket = Socket(result(1, [entry]))
                with patch.object(catalog, "supervisor_core_socket", return_value=nullcontext(socket)):
                    with self.assertRaisesRegex(ValueError, error) if error else nullcontext():
                        catalog.set_marketplace_enabled("entry", enabled=True)
                self.assertEqual(len(socket.sent), 1)

    def test_initially_disabled_entry_is_not_a_repair_candidate(self):
        socket = Socket(result(1, [self.entry("not_loaded", "user")]))
        with patch.object(catalog, "supervisor_core_socket", return_value=nullcontext(socket)):
            with self.assertRaisesRegex(ValueError, "Enable Marketplace"):
                catalog.active_marketplace_entry()
        self.assertEqual(len(socket.sent), 1)


class CoreConnectionTests(unittest.TestCase):
    def test_tcp_connect_timeout_does_not_limit_the_websocket(self):
        endpoint = ("127.0.0.1", 8123)
        peer = Socket({"type": "auth_required"}, {"type": "auth_ok"})

        def connect(url, *, sock, **options):
            self.assertEqual(url, "ws://home.example:8123/api/websocket")
            self.assertIsNone(sock.gettimeout())
            self.assertEqual(options["open_timeout"], 5)
            return nullcontext(peer)

        modules = {
            "websockets.exceptions": SimpleNamespace(WebSocketException=OSError),
            "websockets.sync.client": SimpleNamespace(connect=connect),
        }
        with tcp_socket() as raw, patch.dict(sys.modules, modules):
            raw.settimeout(5)
            with patch.object(catalog, "create_connection", return_value=nullcontext(raw)) as dial:
                with catalog.core_socket("ws://home.example:8123/api/websocket", "fixture", address=endpoint):
                    self.assertEqual(peer.sent, [{"type": "auth", "access_token": "fixture"}])
            dial.assert_called_once_with(endpoint, timeout=5)


class InstallationTests(unittest.TestCase):
    def open_socket(self, socket):
        patcher = patch.object(installation, "core_socket", return_value=nullcontext(socket))
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_authorization_can_use_ingress_referrer_when_origin_is_missing(self):
        origin = "https://ha.example:8443"
        path = "/api/hassio_ingress/fixture"
        auth = installation.begin_authorization(None, path, "admin", referrer=origin + path + "/")
        self.assertTrue(auth.url.startswith("/auth/authorize?"))
        self.assertEqual(auth.callback, origin + path + "/oauth-callback")
        with self.assertRaisesRegex(ValueError, "does not match this app"):
            installation.begin_authorization(None, path, "admin", browser_location=origin + "/different")

    def test_install_uses_marketplace_default_version_and_checks_restart_status(self):
        for status in ("installed", "pending-restart"):
            with self.subTest(status=status):
                socket = Socket(
                    result(1, INFO), result(2, {"id": "admin"}),
                    result(3, [row(change) for change in CHANGES]), result(4), result(5),
                    result(6, [
                        row(CHANGES[0], installed=True, status=status, version="v2.0"),
                        row(CHANGES[1], installed=True, status="installed", version="v3.0"),
                    ]),
                )
                with patch.object(installation, "core_socket", return_value=nullcontext(socket)):
                    notes, restart = installation.install_targets(ENDPOINT, "fixture", "admin", CHANGES)
                self.assertEqual(tuple(map(str, notes)), ("new/first: Installed v2.0.", "new/second: Installed v3.0."))
                self.assertEqual(localize(notes[0], "ja"), "new/first：v2.0 をインストールしました。")
                self.assertIs(restart, status == "pending-restart")
                commands = [item for item in socket.sent if item["type"] == "marketplace/repository/install"]
                self.assertEqual(commands, [
                    {"id": 4, "type": "marketplace/repository/install", "repository": "100"},
                    {"id": 5, "type": "marketplace/repository/install", "repository": "200"},
                ])

    def test_temporary_marketplace_startup_error_retries_before_installing(self):
        first = Socket(rejection(1, "not_loaded"))
        second = Socket(result(1, INFO))
        with (
            patch.object(installation, "core_socket", side_effect=[nullcontext(first), nullcontext(second)]),
            patch.object(installation, "sleep") as sleep,
        ):
            with installation.install_socket(ENDPOINT, "fixture", None, wait=True) as connection:
                self.assertIs(connection, second)
        sleep.assert_called_once()

    def test_identity_mismatch_cannot_use_another_users_approval(self):
        socket = Socket(result(1, INFO), result(2, {"id": "another-user"}))
        self.open_socket(socket)
        with self.assertRaisesRegex(ValueError, "same Home Assistant user"):
            with installation.install_socket(ENDPOINT, "fixture", "admin"):
                self.fail("Unexpected authorization")

    def test_rejection_is_reported_without_confirming_replacement_of_a_built_in(self):
        socket = Socket(
            result(1, INFO), result(3, [row(change) for change in CHANGES]),
            rejection(4, "replaces_built_in"), result(5),
            result(6, [row(CHANGES[1], installed=True, status="pending-restart")]),
        )
        self.open_socket(socket)
        notes, restart = installation.install_targets(ENDPOINT, "fixture", None, CHANGES)
        self.assertIn("requires confirmation to replace a built-in integration", str(notes[0]))
        self.assertEqual(str(notes[1]), "new/second: Installed.")
        self.assertTrue(restart)

    def test_unknown_outcome_leaves_remaining_targets_and_restart_to_marketplace(self):
        socket = Socket(
            result(1, INFO), result(3, [row(change) for change in CHANGES]),
            TimeoutError("timed out"),
        )
        self.open_socket(socket)
        notes, restart = installation.install_targets(ENDPOINT, "fixture", None, CHANGES)
        self.assertIn("outcome unknown", str(notes[0]))
        self.assertIn("Automatic installation stopped", str(notes[1]))
        self.assertFalse(restart)
        self.assertEqual([item["id"] for item in socket.sent], [1, 3, 4])

    def test_busy_repository_prevents_automatic_restart_after_other_installation(self):
        socket = Socket(
            result(1, INFO), result(3, [row(change) for change in CHANGES]),
            result(4), rejection(5, "repository_busy"),
            result(6, [row(CHANGES[0], installed=True, status="pending-restart")]),
        )
        self.open_socket(socket)
        notes, restart = installation.install_targets(ENDPOINT, "fixture", None, CHANGES)
        self.assertIn("Restart Core after it finishes", notes[-1])
        self.assertFalse(restart)

    def test_core_address_comes_from_supervisor_for_http_and_tls(self):
        for ssl in (False, True):
            with self.subTest(ssl=ssl):
                info = {"ip_address": "172.30.32.1", "port": 8123, "ssl": ssl}
                endpoint = installation.core_endpoint(info, "https://home.example:8443")
                self.assertEqual(endpoint.address, ("172.30.32.1", 8123))
                self.assertEqual(endpoint.websocket, (
                    "wss://home.example:8123/api/websocket" if ssl else "ws://172.30.32.1:8123/api/websocket"
                ))
        with self.assertRaises(ValueError):
            installation.core_endpoint(info, "http://home.example")
