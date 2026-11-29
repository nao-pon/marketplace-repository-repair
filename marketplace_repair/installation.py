"""Authorize a Marketplace installation and run it after Marketplace resumes."""

from base64 import urlsafe_b64encode
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from ipaddress import ip_address
import json
import re
import secrets
from socket import create_connection
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit

from marketplace_repair.catalog import (
    CommandRejected, CoreUnavailable, core_socket, integration_catalog, marketplace_info, request,
)
from marketplace_repair.i18n import Message, message

INGRESS_PATH = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]+/?")
AUTHORIZATION_TTL = 300
MARKETPLACE_START_TIMEOUT = 120
INSTALL_TIMEOUT = 240


@dataclass(frozen=True)
class Authorization:
    origin: str
    callback: str
    state: str
    verifier: str = field(repr=False)
    user_id: str | None
    deadline: float

    @property
    def client_id(self):
        return self.origin + "/"

    @property
    def url(self):
        challenge = urlsafe_b64encode(sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        return "/auth/authorize?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": self.callback,
            "state": self.state, "code_challenge": challenge, "code_challenge_method": "S256",
        })


def parse_browser_url(url):
    if not url or not url.isascii() or any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError("Could not identify the Home Assistant address from the browser.")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
        or not re.fullmatch(r"[A-Za-z0-9.:-]+", parsed.hostname)
        or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        or parsed.query or parsed.fragment
    ):
        raise ValueError("The browser did not provide a valid Home Assistant address.")
    return parsed


def begin_authorization(origin, ingress_path, user_id, *, browser_location=None, referrer=None):
    """Return to the browser's HA origin, even when the proxy reports another host."""
    if not ingress_path or not INGRESS_PATH.fullmatch(ingress_path):
        raise ValueError("Could not identify this app's Ingress path. Open the app from Home Assistant and try again.")
    ingress_path = ingress_path.rstrip("/")
    request_origin = None
    if origin and origin != "null":
        parsed = parse_browser_url(origin)
        if parsed.path:
            raise ValueError("The browser did not provide a valid Home Assistant origin.")
        request_origin = f"{parsed.scheme}://{parsed.netloc}"

    location = browser_location or (referrer if not request_origin else None)
    if location:
        parsed = parse_browser_url(location)
        if parsed.path.rstrip("/") != ingress_path:
            raise ValueError("The browser address does not match this app's Ingress path. Reopen the app and preview again.")
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if request_origin and request_origin.casefold() != origin.casefold():
            raise ValueError("The browser and request origins did not match. Reopen the app and preview again.")
    elif request_origin:
        origin = request_origin
    else:
        raise ValueError("Could not identify the Home Assistant address. Reopen the app from Home Assistant and try again.")

    return Authorization(
        origin, origin + ingress_path + "/oauth-callback",
        secrets.token_urlsafe(), secrets.token_urlsafe(48), user_id, monotonic() + AUTHORIZATION_TTL,
    )


@dataclass(frozen=True)
class CoreEndpoint:
    address: tuple[str, int]
    tls_host: str | None = None

    @property
    def websocket(self):
        host = self.tls_host or self.address[0]
        authority = f"[{host}]" if ":" in host else host
        scheme = "wss" if self.tls_host else "ws"
        return f"{scheme}://{authority}:{self.address[1]}/api/websocket"


def core_endpoint(info, origin):
    try:
        if not isinstance(info["ip_address"], str):
            raise ValueError
        address = ip_address(info["ip_address"])
        port, tls = info["port"], info["ssl"]
        if address.is_unspecified or address.is_multicast or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError
        if type(tls) is not bool or (tls and not origin.startswith("https://")):
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Supervisor could not provide a usable Core connection for automatic installation.") from error
    return CoreEndpoint((str(address), port), urlsplit(origin).hostname if tls else None)


class CoreTLSConnection(HTTPSConnection):
    """Connect to Supervisor's Core address while verifying the browser's hostname."""

    def __init__(self, endpoint):
        super().__init__(endpoint.tls_host, endpoint.address[1], timeout=10)
        self.address = endpoint.address

    def connect(self):
        with ExitStack() as cleanup:
            raw = create_connection(self.address, timeout=self.timeout)
            cleanup.callback(raw.close)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            cleanup.pop_all()


def auth_post(endpoint, path, **fields):
    connection = (
        CoreTLSConnection(endpoint) if endpoint.tls_host else HTTPConnection(*endpoint.address, timeout=10)
    )
    try:
        connection.request("POST", path, urlencode(fields), {"Content-Type": "application/x-www-form-urlencoded"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("Home Assistant did not accept the authorization. Sign in again.")
            return response.read(64 * 1024)
    except (OSError, HTTPException) as error:
        raise ValueError("Could not reach Home Assistant's authorization API.") from error
    finally:
        connection.close()


@dataclass
class InstallSession:
    token: str = field(repr=False)
    endpoint: CoreEndpoint
    revoked: bool = False


@contextmanager
def authorized_install(endpoint, authorization, code):
    payload = auth_post(
        endpoint, "/auth/token", grant_type="authorization_code", code=code,
        client_id=authorization.client_id, code_verifier=authorization.verifier,
    )
    try:
        tokens = json.loads(payload)
        token, refresh = tokens["access_token"], tokens["refresh_token"]
        if not isinstance(token, str) or not token or not isinstance(refresh, str) or not refresh:
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Home Assistant returned an invalid authorization response.") from error
    session = InstallSession(token, endpoint)
    try:
        yield session
    finally:
        try:
            auth_post(session.endpoint, "/auth/revoke", token=refresh)
        except ValueError:
            pass
        else:
            session.revoked = True


@contextmanager
def install_socket(endpoint, token, user_id, *, wait=False):
    """Verify the actual admin's warning acceptance without changing it."""
    deadline = monotonic() + (MARKETPLACE_START_TIMEOUT if wait else 0)
    with ExitStack() as connections:
        while True:
            try:
                socket = connections.enter_context(core_socket(endpoint.websocket, token, address=endpoint.address))
                info = marketplace_info(socket, 1)
            except (CoreUnavailable, CommandRejected) as error:
                connections.close()
                if isinstance(error, CommandRejected) and error.code != "not_loaded":
                    raise ValueError("Use a Home Assistant administrator account for automatic installation.") from error
                if not wait or monotonic() >= deadline:
                    raise
                sleep(min(2, max(0, deadline - monotonic())))
            else:
                break
        if info.get("warning_accepted") is not True:
            raise ValueError("This user must accept the Marketplace warning in Home Assistant first.")
        if user_id:
            user = request(socket, 2, "auth/current_user")
            if not isinstance(user, dict) or user.get("id") != user_id:
                raise ValueError("Sign in with the same Home Assistant user that opened this app.")
        yield socket


REJECTION_REASONS = {
    "replaces_built_in": "Marketplace requires confirmation to replace a built-in integration. Check its listing in Marketplace.",
    "warning_not_accepted": "Marketplace requires its warning to be accepted. Check its listing in Marketplace.",
    "github_rate_limited": "GitHub rate limit reached. Check its listing in Marketplace.",
    "repository_busy": "Marketplace is already working on this repository. Check its listing in Marketplace.",
}


def matching_target(row, change):
    name = row.get("full_name")
    return (
        isinstance(name, str) and name.casefold() == change.target.casefold()
        and row.get("category") == "integration" and row.get("domain") == change.domain
    )


def installation_note(name, note):
    return message("{name}: {note}", name=name, note=note if isinstance(note, Message) else message(note))


def install_targets(endpoint, token, user_id, changes):
    """Install selected targets and derive restart need from Marketplace's results."""
    notes = {}
    accepted = []
    pending_restart = False
    safe_to_restart = True
    current_target = None
    try:
        with install_socket(endpoint, token, user_id, wait=True) as socket:
            catalog = integration_catalog(socket, 3)
            # Validate every target before handing its ID back to Marketplace.
            owners = {
                (row.get("domain"), repo_id) for repo_id, row in catalog.items()
                if isinstance(row.get("domain"), str) and row.get("installed") is True
                and row.get("category") == "integration"
            }
            for request_id, change in enumerate(changes, start=4):
                row = catalog.get(change.target_id, {})
                if not matching_target(row, change):
                    notes[change.target] = "Target unavailable after Marketplace resumed. Check its listing in Marketplace."
                    continue
                if any(domain == change.domain and repo_id != change.target_id for domain, repo_id in owners):
                    notes[change.target] = "Another repository owns this domain. Review the switch in Marketplace."
                    continue
                current_target = change.target
                try:
                    request(socket, request_id, "marketplace/repository/install", timeout=INSTALL_TIMEOUT,
                            repository=change.target_id)
                except CommandRejected as error:
                    if error.code == "repository_busy":
                        safe_to_restart = False
                    notes[change.target] = REJECTION_REASONS.get(
                        error.code, "Marketplace could not complete the installation. Check its listing in Marketplace.",
                    )
                else:
                    accepted.append(change)
                current_target = None

            if accepted:
                catalog = integration_catalog(socket, 4 + len(changes))
                verified = True
                for change in accepted:
                    row = catalog.get(change.target_id, {})
                    if (
                        not matching_target(row, change) or row.get("installed") is not True
                        or row.get("status") not in ("installed", "pending-restart", "pending-upgrade")
                    ):
                        notes[change.target] = "Installation acknowledged. Verify the installed files and restart status in Marketplace."
                        verified = False
                        continue
                    version = row.get("installed_version")
                    if isinstance(version, str) and version and version.isprintable():
                        notes[change.target] = message("Installed {version}.", version=version[:100])
                    else:
                        notes[change.target] = "Installed."
                    pending_restart |= row["status"] == "pending-restart"
                pending_restart &= verified
    except (OSError, ValueError) as error:
        pending_restart = False
        for change in accepted:
            notes.setdefault(change.target, "Installation acknowledged. Check its status in Marketplace.")
        if current_target:
            notes[current_target] = "Installation outcome unknown. Check its status in Marketplace before restarting."
        for change in changes:
            notes.setdefault(change.target, "Automatic installation stopped. Open its listing in Marketplace.")
        return tuple(installation_note(change.target, notes[change.target]) for change in changes) + (error,), False

    result = tuple(installation_note(change.target, notes[change.target]) for change in changes)
    if pending_restart and not safe_to_restart:
        result += ("Marketplace is still working on a repository. Restart Core after it finishes.",)
    return result, pending_restart and safe_to_restart
