"""Identify repository ownership from local Marketplace and integration files."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
import os
import stat

from marketplace_repair.i18n import Message, UserError, message
from repair import INTEGRATION_DOMAIN, REPOSITORY_NAME, STORE_KEY, unique_keys


class Status(Enum):
    READY = "Ready to switch"
    OWNERSHIP_CONFLICT = "Ownership conflict"
    OWNERSHIP_MISSING = "Ownership missing"
    FILES_MISSING = "Missing integration files"
    INSUFFICIENT_METADATA = "Insufficient metadata"


@dataclass(frozen=True)
class Repository:
    repo_id: str
    name: str
    installed: bool | None
    version: str | None
    commit: str | None


@dataclass(frozen=True)
class IntegrationFiles:
    directory_exists: bool | None
    has_files: bool = False
    manifest_domain: str | None = None
    manifest_version: str | None = None
    problem: str | Message | Exception | None = None
    manifest_digest: bytes | None = None


@dataclass(frozen=True)
class IntegrationGroup:
    domain: str
    repositories: tuple[Repository, ...]
    files: IntegrationFiles
    status: Status
    ownership_conflict: bool | None
    problems: tuple[str | Message | Exception, ...]

    @property
    def can_switch(self):
        return self.status in (Status.READY, Status.OWNERSHIP_CONFLICT)


@dataclass(frozen=True)
class Discovery:
    groups: tuple[IntegrationGroup, ...]
    invalid_domain_count: int


def directory_exists(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(mode):
        raise UserError("{path} is not a directory or is a symbolic link.", path=path.name)
    return True


def read_store(config, key):
    """Read a local Home Assistant storage document and validate its envelope."""
    storage = config / ".storage"
    path = storage / key
    if not directory_exists(storage) or not stat.S_ISREG(path.lstat().st_mode):
        raise UserError("Could not find a regular Marketplace storage file at {path}.", path=path)
    original = path.read_bytes()
    try:
        store = json.loads(original, object_pairs_hook=unique_keys)
    except RecursionError as error:
        raise ValueError("The Marketplace storage file is nested too deeply.") from error
    if (
        not isinstance(store, dict)
        or store.get("key") != key
        or type(store.get("version")) is not int
        or store["version"] != 1
        or type(store.get("minor_version", 1)) is not int
        or store.get("minor_version", 1) != 1
        or not isinstance(store.get("data"), dict)
    ):
        raise UserError("Unsupported Marketplace storage format for {key}. Expected version 1.1.", key=key)
    return original, store


def repository_records(store):
    """Check the repository shape required by the CLI repair engine."""
    records = store["data"]
    for record in records.values():
        if not isinstance(record, dict) or not isinstance(record.get("full_name"), str):
            raise ValueError("Unexpected Marketplace repository record.")
    return records


def optional_text(value):
    return value if isinstance(value, str) and value.strip() else None


def inspect_files(config, domain):
    components = config / "custom_components"
    directory = components / domain
    try:
        if not directory_exists(components) or not directory_exists(directory):
            return IntegrationFiles(directory_exists=False)
    except (OSError, ValueError) as error:
        return IntegrationFiles(directory_exists=None, problem=error)

    path = directory / "manifest.json"
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        problem = "manifest.json is missing."
    except OSError:
        problem = "manifest.json could not be inspected."
    else:
        if stat.S_ISREG(mode):
            try:
                raw = path.read_bytes()
                manifest = json.loads(raw, object_pairs_hook=unique_keys)
            except (OSError, ValueError, RecursionError):
                return IntegrationFiles(True, has_files=True, problem="manifest.json could not be read or parsed.")
            manifest_domain = optional_text(manifest.get("domain")) if isinstance(manifest, dict) else None
            manifest_version = optional_text(manifest.get("version")) if isinstance(manifest, dict) else None
            if manifest_domain != domain:
                problem = message("manifest.json does not confirm the {domain} domain.", domain=domain)
            else:
                problem = None
            return IntegrationFiles(True, True, manifest_domain, manifest_version, problem, sha256(raw).digest())
        problem = "manifest.json is not a regular file."

    # A directory alone does not establish that the integration has files.
    try:
        with os.scandir(directory) as entries:
            has_files = any(entry.is_file(follow_symlinks=False) for entry in entries)
    except OSError:
        has_files = False
    return IntegrationFiles(True, has_files=has_files, problem=problem)


def discover_integrations(config):
    """Return same-domain integration groups with installed metadata or local files."""
    _, store = read_store(config, STORE_KEY)
    return group_integrations(config, repository_records(store))


def group_integrations(config, records, domains=None):
    """Classify validated repository records using their local integration files."""
    names = Counter(record["full_name"].casefold() for record in records.values())
    by_domain = defaultdict(list)
    invalid_domain_count = 0
    for repo_id, record in records.items():
        if record.get("category") != "integration":
            continue
        domain = record.get("domain")
        if not isinstance(domain, str) or not INTEGRATION_DOMAIN.fullmatch(domain):
            invalid_domain_count += 1
            continue
        if domains is not None and domain not in domains:
            continue
        installed = record.get("installed", False)
        by_domain[domain].append(Repository(
            repo_id, record["full_name"],
            installed if type(installed) is bool else None,
            optional_text(record.get("version_installed")),
            optional_text(record.get("installed_commit")),
        ))

    groups = []
    for domain, repositories in sorted(by_domain.items()):
        if len(repositories) < 2:
            continue
        installed_count = sum(repo.installed is True for repo in repositories)
        unknown_count = sum(repo.installed is None for repo in repositories)
        files = inspect_files(config, domain)
        if not installed_count and not files.has_files:
            continue

        problems = []
        if any(not REPOSITORY_NAME.fullmatch(repo.name) for repo in repositories):
            problems.append("A repository name is not in owner/repository form.")
        if any(names[repo.name.casefold()] > 1 for repo in repositories):
            problems.append("More than one Marketplace record has the same repository name.")
        if unknown_count:
            problems.append("A repository has an invalid Marketplace installed flag.")
        if files.problem:
            problems.append(files.problem)

        conflict = installed_count > 1
        if not conflict and installed_count + unknown_count > 1:
            conflict = None
        if problems:
            status = Status.INSUFFICIENT_METADATA
        elif files.directory_exists is False:
            status = Status.FILES_MISSING
        elif conflict:
            status = Status.OWNERSHIP_CONFLICT
        elif not installed_count:
            status = Status.OWNERSHIP_MISSING
        else:
            status = Status.READY
        groups.append(IntegrationGroup(
            domain, tuple(sorted(repositories, key=lambda repo: repo.name.casefold())),
            files, status, conflict, tuple(problems),
        ))
    return Discovery(tuple(groups), invalid_domain_count)
